"""Pure storage/validation helpers for chore evidence photos.

This module deliberately has NO Home Assistant HTTP / aiohttp imports so it can
be imported from the coordinator modules (for cleanup) and unit-tested without a
real HA install. The aiohttp views live in ``http_photos.py``.

Photos are stored as ``<32 hex>.<ext>`` under ``<config>/taskmate_photos`` and
served (auth-gated) at ``/api/taskmate/photo/<name>``.
"""

from __future__ import annotations

import contextlib
import logging
import re
import time
from pathlib import Path

_LOGGER = logging.getLogger(__name__)

# Directory under the HA config dir (survives integration upgrades).
PHOTOS_DIR = "taskmate_photos"

# Public URL prefix for upload (POST) and serve (GET /<name>).
URL_PREFIX = "/api/taskmate/photo"

# Defensive cap. The child card downscales + JPEG-compresses before upload, so a
# legitimate evidence photo is well under this; the cap only catches abuse/bugs.
MAX_UPLOAD_BYTES = 8 * 1024 * 1024  # 8 MB

# Total disk budget for all stored evidence photos. Each photo is small (the
# card downscales + JPEG-compresses before upload), so this is generous — it
# only caps runaway/abusive uploads (SEC-2).
MAX_TOTAL_BYTES = 512 * 1024 * 1024  # 512 MB

# Stored filenames are always a generated uuid4().hex + a known image extension.
# Anything else is rejected before any filesystem access (path-traversal safety).
# Always matched with ``fullmatch``: ``$`` alone still accepts a trailing
# newline, so ``<name>.jpg\n`` would pass the check and then miss the file.
FILENAME_RE = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp|heic)$")

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")


def has_control_chars(text: str) -> bool:
    """True when ``text`` carries a control character (newline, NUL, ...).

    None of our URLs, filenames or sound values ever legitimately contain one;
    a stray ``\\r`` or ``\\n`` is either an injection attempt or a bug, and either
    way must fail closed before any prefix/regex check can be talked around.
    """
    return bool(_CONTROL_CHARS_RE.search(text or ""))


CONTENT_TYPES = {
    "jpg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "heic": "image/heic",
}


class UploadRateLimiter:
    """Sliding-window upload cap, keyed by HA user id.

    The evidence-photo upload is the one upload path open to any authenticated
    user (a child has to be able to post their own proof), so it needs a brake
    that the admin-only uploads don't. Kept here, free of aiohttp, so it can be
    unit-tested directly.
    """

    def __init__(self, max_per_window: int = 20, window_seconds: float = 60.0) -> None:
        self.max_per_window = max_per_window
        self.window_seconds = window_seconds
        self._seen: dict[str, list[float]] = {}

    def check(self, user_id: str, now: float | None = None) -> bool:
        """Record an attempt. True when the caller is over its cap."""
        now = time.monotonic() if now is None else now
        cutoff = now - self.window_seconds
        for uid in [u for u, stamps in list(self._seen.items()) if not any(t > cutoff for t in stamps)]:
            self._seen.pop(uid, None)
        stamps = [t for t in self._seen.get(user_id, []) if t > cutoff]
        if len(stamps) >= self.max_per_window:
            self._seen[user_id] = stamps
            return True
        stamps.append(now)
        self._seen[user_id] = stamps
        return False

    @property
    def tracked_users(self) -> int:
        """How many users currently hold state (for leak checks)."""
        return len(self._seen)


class UploadOwners:
    """Which HA user uploaded each evidence photo that is not yet attached.

    An upload is anonymous on disk — the name is a random hex — so without
    this the only budget is the household-wide one, and one account can fill
    it for everyone. Owners are remembered in memory: a file that gets
    attached to a completion stops counting, a file that is gone is
    forgotten, and after a restart the hourly orphan sweep still bounds what
    an unowned pile can cost.
    """

    def __init__(self) -> None:
        self._owner_by_name: dict[str, str] = {}

    def record(self, filename: str, user_id: str) -> None:
        self._owner_by_name[filename] = user_id

    def forget(self, filename: str) -> None:
        self._owner_by_name.pop(filename, None)

    def files_for(self, user_id: str) -> list[str]:
        return [name for name, owner in self._owner_by_name.items() if owner == user_id]

    def unattached_for(self, user_id: str, referenced_urls) -> list[str]:
        """This user's uploads no record points at (and forget the attached ones)."""
        attached = {url[len(URL_PREFIX) + 1 :] for url in referenced_urls if url and url.startswith(URL_PREFIX + "/")}
        out = []
        for name in self.files_for(user_id):
            if name in attached:
                self.forget(name)
            else:
                out.append(name)
        return out


def files_bytes(directory: Path, names) -> tuple[int, list[str]]:
    """Total size of the named files in ``directory``, plus the names no longer there."""
    total = 0
    missing = []
    for name in names:
        try:
            total += (directory / name).stat().st_size
        except OSError:
            missing.append(name)
    return total, missing


def detect_image_ext(data: bytes) -> str | None:
    """Return a file extension for known image magic bytes, else None.

    Sniffs the actual bytes rather than trusting any client-declared type. The
    card always sends JPEG; PNG/WebP/HEIC are accepted defensively for direct
    API callers.
    """
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    # ISO-BMFF: "....ftyp<brand>"; HEIC brands start the major-brand field.
    if data[4:8] == b"ftyp" and data[8:12] in (b"heic", b"heix", b"mif1", b"heif"):
        return "heic"
    return None


def content_type_for(filename: str) -> str:
    """Map a stored filename to its Content-Type (defaults to image/jpeg)."""
    ext = filename.rsplit(".", 1)[-1].lower()
    return CONTENT_TYPES.get(ext, "image/jpeg")


def photos_path(hass) -> Path:
    """Absolute path to the evidence-photos directory."""
    return Path(hass.config.path(PHOTOS_DIR))


def is_taskmate_photo_url(photo_url: str) -> bool:
    """True only for a well-formed ``/api/taskmate/photo/<name>`` URL of ours.

    Pure (no hass / no filesystem) so it can guard untrusted ``photo_url`` input
    at the service/coordinator boundary. Rejects blanks, foreign URLs and any
    dangerous scheme (``javascript:``, external ``http(s):``) and anything whose
    name fails the strict filename pattern.
    """
    if not photo_url or has_control_chars(photo_url):
        return False
    prefix = URL_PREFIX + "/"
    if not photo_url.startswith(prefix):
        return False
    return bool(FILENAME_RE.fullmatch(photo_url[len(prefix) :]))


def photo_file_for_url(hass, photo_url: str) -> Path | None:
    """Map a ``/api/taskmate/photo/<name>`` URL to its file path.

    Returns None for anything that isn't one of our photo URLs or whose name
    fails the strict filename pattern (rejects traversal, sub-paths, foreign
    URLs). Never touches the filesystem.
    """
    if not is_taskmate_photo_url(photo_url):
        return None
    name = photo_url[len(URL_PREFIX) + 1 :]
    return photos_path(hass) / name


def sign_photo_url(hass, photo_url: str, expiration_hours: int = 24) -> str:
    """Return a self-authenticating signed URL for one of our photo URLs.

    Browsers don't send the HA bearer token on plain ``<img>`` / top-level
    navigation requests, so the auth-gated serve view returns 401 on a bare
    URL. ``async_sign_path`` appends an ``?authSig=`` token the HTTP auth
    middleware accepts, so the admin panel can render thumbnails and open/save
    the full photo. Foreign/blank URLs are returned unchanged.

    The HA imports are local so this module stays importable without a real HA
    install (the pure helpers above are unit-tested).
    """
    if not photo_url or not photo_url.startswith(URL_PREFIX + "/"):
        return photo_url
    from datetime import timedelta

    try:
        # Import inside the try: this is called on the completion path now
        # (#686 signs the evidence photo for the approval push), and an
        # ImportError escaping here would fail the completion itself — which
        # is exactly what "never break delivery over a signing hiccup" is
        # meant to prevent.
        from homeassistant.components.http.auth import async_sign_path

        return async_sign_path(hass, photo_url, timedelta(hours=expiration_hours))
    except Exception:  # noqa: BLE001 - never break state delivery over a signing hiccup
        _LOGGER.debug("Could not sign photo URL %s", photo_url, exc_info=True)
        return photo_url


def referenced_photo_urls(storage, completions=None) -> set[str]:
    """Every evidence-photo URL some stored record still points at.

    Completions own most of them; a half-formed team (joined but not yet
    full, #928) holds its members' photos too until the team completes or
    the day rolls over. ``completions`` overrides the stored list for a
    caller that has just replaced it.
    """
    if completions is None:
        completions = storage.get_completions()
    urls = {getattr(c, "photo_url", "") for c in completions}
    raw = getattr(storage, "_data", None)
    joins = (raw.get("team_joins", {}) or {}) if isinstance(raw, dict) else {}
    for entry in joins.values():
        if not isinstance(entry, dict):
            continue
        for join in entry.get("joined", []) or []:
            if isinstance(join, dict) and join.get("photo_url"):
                urls.add(join["photo_url"])
    # A deleted chore can come back for 7 days with its completions, and they
    # keep their photos until then.
    for kept in (raw.get("recently_deleted") or []) if isinstance(raw, dict) else []:
        extra = kept.get("extra") if isinstance(kept, dict) else None
        for comp in (extra.get("completions") or []) if isinstance(extra, dict) else []:
            if isinstance(comp, dict) and comp.get("photo_url"):
                urls.add(comp["photo_url"])
    urls.discard("")
    urls.discard(None)
    return urls


def is_photo_in_use(storage, photo_url: str) -> bool:
    """True when another record already claims ``photo_url`` as its evidence.

    A photo is one submission's proof. The upload names are unguessable, so
    the only way to hand in a URL that is already attached is to have read
    it off another record — a sibling's completion, say — and that must not
    make it this child's evidence (nor open it to them, nor let their undo
    delete it).
    """
    return bool(photo_url) and photo_url in referenced_photo_urls(storage)


async def async_delete_photo_if_unreferenced(hass, storage, photo_url: str, completions=None) -> bool:
    """Delete the file behind ``photo_url`` unless a record still points at it."""
    if not photo_url or photo_url in referenced_photo_urls(storage, completions):
        return False
    await async_delete_photo(hass, photo_url)
    return True


async def async_delete_photos_if_unreferenced(hass, storage, photo_urls) -> None:
    """Delete each file no record points at, once its completions are gone.

    Left behind, a photo somebody has already seen could be handed in again as
    proof of another chore until the daily sweep.
    """
    left = {url for url in photo_urls if url and is_taskmate_photo_url(url)} - referenced_photo_urls(storage)
    for url in left:
        await async_delete_photo(hass, url)


async def async_delete_photo(hass, photo_url: str) -> None:
    """Best-effort delete of the file backing a photo URL.

    No-op for foreign URLs or a missing file; logs other OS errors at debug.
    """
    path = photo_file_for_url(hass, photo_url)
    if path is None:
        return

    def _unlink() -> None:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError as err:  # pragma: no cover - defensive
            _LOGGER.debug("Could not delete evidence photo %s: %s", path, err)

    await hass.async_add_executor_job(_unlink)


def matching_files_bytes(directory: Path, filename_re: re.Pattern[str]) -> int:
    """Sum sizes of files in ``directory`` matching ``filename_re`` (0 if absent)."""
    if not directory.is_dir():
        return 0
    total = 0
    for p in directory.iterdir():
        if p.is_file() and filename_re.fullmatch(p.name):
            with contextlib.suppress(OSError):  # pragma: no cover - defensive
                total += p.stat().st_size
    return total


def total_photos_bytes(hass) -> int:
    """Sum of all stored evidence-photo file sizes (0 if the dir is absent)."""
    return matching_files_bytes(photos_path(hass), FILENAME_RE)


async def async_sweep_orphan_photos(hass, referenced_urls, max_age_hours: int = 24) -> int:
    """Delete stored photos not referenced by any completion (SEC-2).

    Covers photos orphaned by history pruning and uploads that were never
    attached to a completion. Files younger than ``max_age_hours`` are kept so
    an in-flight upload (uploaded but not yet submitted) is not removed.
    Returns the number of files deleted.
    """
    prefix = URL_PREFIX + "/"
    referenced = {url[len(prefix) :] for url in referenced_urls if url and url.startswith(prefix)}
    directory = photos_path(hass)

    def _sweep() -> int:
        if not directory.is_dir():
            return 0
        cutoff = time.time() - max_age_hours * 3600
        removed = 0
        for p in directory.iterdir():
            if not (p.is_file() and FILENAME_RE.fullmatch(p.name)):
                continue
            if p.name in referenced:
                continue
            try:
                if p.stat().st_mtime < cutoff:
                    p.unlink()
                    removed += 1
            except OSError:  # pragma: no cover - defensive
                pass
        return removed

    return await hass.async_add_executor_job(_sweep)
