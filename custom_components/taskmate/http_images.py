"""aiohttp views for chore images (#750).

Mirrors ``http_photos.py``. The one deliberate difference is that **upload is
limited to whoever may edit chores**: admins, plus listed parents once Settings
lets parents manage chores (#1324), the same rule as the chore commands in
websocket.py. Only the panel uploads, so allowing any authenticated household
member to write files to disk would weaken the existing posture for no
benefit. Serving stays plain-authenticated, matching photos.
"""

from __future__ import annotations

import logging
import uuid
from http import HTTPStatus

from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant

from . import images
from .const import DOMAIN
from .errors import error_body

_LOGGER = logging.getLogger(__name__)

IMAGE_HTTP_VIEWS_REGISTERED = "image_http_registered"


def _manages_chores(hass: HomeAssistant, user_id: str) -> bool:
    """True if a non-admin user is a parent allowed to manage chores (#1324)."""
    for value in hass.data.get(DOMAIN, {}).values():
        storage = getattr(value, "storage", None)
        if storage is not None and hasattr(storage, "user_manages_chores"):
            return storage.user_manages_chores(user_id) is True
    return False


class TaskMateImageUploadView(HomeAssistantView):
    """Receive a multipart image upload and store it under the config dir."""

    url = images.URL_PREFIX
    name = "api:taskmate:image:upload"

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def post(self, request: web.Request) -> web.Response:
        # This writes files and is only ever called by the panel: admins, or a
        # parent allowed to manage chores (#1324).
        user = request.get("hass_user")
        if user is None or not (user.is_admin or _manages_chores(self.hass, user.id)):
            return self.json(error_body("upload_admin_required"), HTTPStatus.FORBIDDEN)

        # Cheap pre-check on the declared length before reading the body.
        if request.content_length and request.content_length > images.MAX_UPLOAD_BYTES:
            return self.json(error_body("upload_file_too_large"), HTTPStatus.REQUEST_ENTITY_TOO_LARGE)

        try:
            reader = await request.multipart()
        except (ValueError, AssertionError):
            return self.json(error_body("upload_expected_multipart"), HTTPStatus.BAD_REQUEST)

        # Bound the scan so a stream of endlessly-named non-"file" parts can't
        # hold the handler open indefinitely (mirrors the photo upload).
        field = await reader.next()
        parts_scanned = 0
        while field is not None and field.name != "file":
            parts_scanned += 1
            if parts_scanned > 16:
                return self.json(error_body("upload_too_many_parts"), HTTPStatus.BAD_REQUEST)
            field = await reader.next()
        if field is None:
            return self.json(error_body("upload_no_file"), HTTPStatus.BAD_REQUEST)

        # Stream the part, enforcing the size cap as we go.
        data = bytearray()
        while True:
            chunk = await field.read_chunk()
            if not chunk:
                break
            data.extend(chunk)
            if len(data) > images.MAX_UPLOAD_BYTES:
                return self.json(error_body("upload_file_too_large"), HTTPStatus.REQUEST_ENTITY_TOO_LARGE)

        ext = images.detect_allowed_ext(bytes(data))
        if ext is None:
            return self.json(error_body("upload_image_unsupported"), HTTPStatus.BAD_REQUEST)

        used = await self.hass.async_add_executor_job(images.total_images_bytes, self.hass)
        if used + len(data) > images.MAX_TOTAL_BYTES:
            return self.json(error_body("upload_image_storage_full"), HTTPStatus.INSUFFICIENT_STORAGE)

        name = f"{uuid.uuid4().hex}.{ext}"
        directory = images.images_path(self.hass)
        payload = bytes(data)

        def _write() -> None:
            directory.mkdir(parents=True, exist_ok=True)
            (directory / name).write_bytes(payload)

        try:
            await self.hass.async_add_executor_job(_write)
        except OSError as err:
            _LOGGER.error("Failed to store chore image: %s", err)
            return self.json(error_body("upload_image_store_failed"), HTTPStatus.INTERNAL_SERVER_ERROR)

        # Signed, like every image URL the panel gets from state: the editor
        # previews it in an <img>, which can't send the bearer token, so a bare
        # URL 401s and HA logs a failed login (#970). Saving strips the
        # signature again (normalize_taskmate_image_url, #827).
        return self.json({"image_url": images.sign_image_url(self.hass, f"{images.URL_PREFIX}/{name}")})


class TaskMateImageServeView(HomeAssistantView):
    """Serve a stored chore image by its generated filename."""

    url = images.URL_PREFIX + "/{filename}"
    name = "api:taskmate:image:serve"

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: web.Request, filename: str) -> web.Response:
        if not images.FILENAME_RE.fullmatch(filename):
            return web.Response(status=HTTPStatus.NOT_FOUND)

        path = images.images_path(self.hass) / filename

        def _read() -> bytes | None:
            try:
                return path.read_bytes()
            except (FileNotFoundError, OSError):
                return None

        data = await self.hass.async_add_executor_job(_read)
        if data is None:
            return web.Response(status=HTTPStatus.NOT_FOUND)

        return web.Response(
            body=data,
            content_type=images.content_type_for(filename),
            headers={
                "Cache-Control": "private, max-age=31536000",
                # Same as the photo view: these files are user-supplied, so
                # don't let a browser content-sniff them into something
                # executable on the Home Assistant origin.
                "X-Content-Type-Options": "nosniff",
                "Content-Disposition": "inline",
            },
        )


def async_register_image_views(hass: HomeAssistant) -> None:
    """Register the upload + serve views once."""
    from .const import DOMAIN

    if hass.data.get(DOMAIN, {}).get(IMAGE_HTTP_VIEWS_REGISTERED):
        return
    hass.http.register_view(TaskMateImageUploadView(hass))
    hass.http.register_view(TaskMateImageServeView(hass))
    hass.data.setdefault(DOMAIN, {})[IMAGE_HTTP_VIEWS_REGISTERED] = True
    _LOGGER.debug("Registered TaskMate image HTTP views")
