"""WebSocket commands for skill tracks: the admin panel's, admin-only like every Settings command.

Putting a chore on a skill is part of saving the chore (``skill_id`` and
``skill_level`` on ``taskmate/add_chore`` / ``taskmate/update_chore``). These
commands cover Settings → Skills: making, renaming and deleting a skill, and
setting a child's level by hand.
"""

from __future__ import annotations

import voluptuous as vol
from homeassistant.components import websocket_api

from .models import SKILL_ICON_MAX, SKILL_LEVEL_STEPS, SKILL_NAME_MAX
from .websocket import _admin_only

WS_SKILL_SAVE = "taskmate/skills/save"
WS_SKILL_DELETE = "taskmate/skills/delete"
WS_SKILL_SET_LEVEL = "taskmate/skills/set_level"


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_SKILL_SAVE,
        vol.Optional("skill_id", default=""): str,
        vol.Required("name"): vol.All(str, vol.Length(max=SKILL_NAME_MAX)),
        vol.Optional("icon", default=""): vol.All(str, vol.Length(max=SKILL_ICON_MAX)),
    }
)
@websocket_api.async_response
@_admin_only
async def ws_skill_save(hass, connection, msg, coordinator):
    skill = await coordinator.async_save_skill(msg["name"], msg["icon"], msg["skill_id"])
    connection.send_result(msg["id"], {"skill": skill})


@websocket_api.websocket_command({vol.Required("type"): WS_SKILL_DELETE, vol.Required("skill_id"): str})
@websocket_api.async_response
@_admin_only
async def ws_skill_delete(hass, connection, msg, coordinator):
    cleared = await coordinator.async_delete_skill(msg["skill_id"])
    connection.send_result(msg["id"], {"chores_cleared": cleared})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_SKILL_SET_LEVEL,
        vol.Required("child_id"): str,
        vol.Required("skill_id"): str,
        vol.Required("level"): vol.All(int, vol.Range(min=0, max=len(SKILL_LEVEL_STEPS))),
    }
)
@websocket_api.async_response
@_admin_only
async def ws_skill_set_level(hass, connection, msg, coordinator):
    count = await coordinator.async_set_skill_level(msg["child_id"], msg["skill_id"], msg["level"])
    connection.send_result(msg["id"], {"count": count})


SKILL_COMMANDS = (ws_skill_save, ws_skill_delete, ws_skill_set_level)
