"""Sidebar panel registration for the TaskMate admin UI."""

from __future__ import annotations

import inspect
import json
import logging
from pathlib import Path
from typing import Final

from homeassistant.components import frontend, panel_custom
from homeassistant.core import HomeAssistant

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

PANEL_REGISTERED: Final = "panel_registered"
# Whether the registered panel is admin-only right now (#1324).
PANEL_REQUIRE_ADMIN: Final = "panel_require_admin"
# URL slug must NOT collide with the /taskmate/ static-files prefix used by
# frontend.py — a bare GET /taskmate gets caught by the static handler trying
# to serve a directory and returns 403. Sidebar label is unaffected.
PANEL_URL_PATH: Final = "taskmate-admin"
PANEL_WEBCOMPONENT: Final = "taskmate-panel"
PANEL_MODULE_FILE: Final = "taskmate-panel.js"


async def _async_get_version(hass: HomeAssistant) -> str:
    """Read manifest.json version off the executor for cache busting."""
    manifest_path = Path(__file__).parent / "manifest.json"
    try:
        content = await hass.async_add_executor_job(manifest_path.read_text, "utf-8")
        return json.loads(content).get("version", "1.0.0")
    except (OSError, json.JSONDecodeError, AttributeError):
        return "1.0.0"


def panel_requires_admin(storage) -> bool:
    """False only when listed parents may manage chores (#1324).

    Home Assistant shows a panel to admins only or to everyone. With the
    switch on and at least one parent listed it has to be everyone; the panel
    itself then tells anyone else they have no access, and the backend refuses
    their commands.
    """
    if storage is None:
        return True
    return not (storage.get_parents_manage_chores() and storage.get_parent_user_ids())


async def async_update_panel_access(hass: HomeAssistant, storage) -> None:
    """Re-register the panel when who may open it has changed (#1324)."""
    data = hass.data.get(DOMAIN, {})
    if not data.get(PANEL_REGISTERED):
        return
    require_admin = panel_requires_admin(storage)
    if data.get(PANEL_REQUIRE_ADMIN, True) == require_admin:
        return
    frontend.async_remove_panel(hass, PANEL_URL_PATH)
    data[PANEL_REGISTERED] = False
    await async_register_panel(hass, require_admin=require_admin)


async def async_register_panel(hass: HomeAssistant, require_admin: bool = True) -> None:
    """Register the TaskMate sidebar panel.

    Idempotent — running this on a second config-entry setup is a no-op.
    The panel JS is served by frontend.async_register_frontend() out of the
    integration's own www/ directory at /taskmate/. ``require_admin`` is False
    only while listed parents may manage chores (#1324).
    """
    if hass.data.get(DOMAIN, {}).get(PANEL_REGISTERED):
        _LOGGER.debug("TaskMate panel already registered, skipping")
        return

    version = await _async_get_version(hass)
    module_url = f"/taskmate/{PANEL_MODULE_FILE}?v={version}"

    # HA 2026.8+ pads custom panels by the safe-area insets (notch, home
    # indicator) unless the panel opts out. The panel is a 100dvh flex column
    # with its own bottom bar, so that padding pushed the bar off the bottom
    # of an iPhone (#1140); it pads itself instead. Older cores lack the
    # argument and never pad, so only pass it where it exists.
    extra = {}
    if "handle_safe_area" in inspect.signature(panel_custom.async_register_panel).parameters:
        extra["handle_safe_area"] = True

    try:
        await panel_custom.async_register_panel(
            hass,
            webcomponent_name=PANEL_WEBCOMPONENT,
            frontend_url_path=PANEL_URL_PATH,
            sidebar_title="TaskMate",
            sidebar_icon="mdi:checkbox-marked-circle-plus-outline",
            module_url=module_url,
            embed_iframe=False,
            require_admin=require_admin,
            **extra,
        )
    except ValueError as err:
        # async_register_panel raises ValueError if the url_path is taken —
        # treat as already-registered and move on.
        _LOGGER.warning("TaskMate panel registration skipped: %s", err)
        hass.data.setdefault(DOMAIN, {})[PANEL_REGISTERED] = True
        return

    hass.data.setdefault(DOMAIN, {})[PANEL_REGISTERED] = True
    hass.data[DOMAIN][PANEL_REQUIRE_ADMIN] = require_admin
    _LOGGER.info("Registered TaskMate sidebar panel at /%s (module: %s)", PANEL_URL_PATH, module_url)
