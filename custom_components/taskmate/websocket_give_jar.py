"""WebSocket commands for the give jar: the admin panel's, admin-only like every panel command.

Children give through the ``give_points`` service (linked-child gate) and the
give-jar card reads the jar from the overview sensor's ``give_jar`` attribute.
The panel reads causes and the donations log from ``taskmate/get_state``.
"""

from __future__ import annotations

import voluptuous as vol
from homeassistant.components import websocket_api

from .coord_give_jar import GIVE_CAUSE_ICON_MAX, GIVE_CAUSE_NAME_MAX, GIVE_TARGET_MAX
from .websocket import _admin_only

WS_GIVE_JAR_SAVE_CAUSE = "taskmate/give_jar/save_cause"
WS_GIVE_JAR_REMOVE_CAUSE = "taskmate/give_jar/remove_cause"
WS_GIVE_JAR_MARK_DONATED = "taskmate/give_jar/mark_donated"


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_GIVE_JAR_SAVE_CAUSE,
        vol.Optional("cause_id"): str,
        vol.Required("name"): vol.All(str, vol.Length(min=1, max=GIVE_CAUSE_NAME_MAX)),
        vol.Optional("icon", default=""): vol.All(str, vol.Length(max=GIVE_CAUSE_ICON_MAX)),
        vol.Optional("target", default=0): vol.All(vol.Coerce(int), vol.Range(min=0, max=GIVE_TARGET_MAX)),
    }
)
@websocket_api.async_response
@_admin_only
async def ws_give_jar_save_cause(hass, connection, msg, coordinator):
    cause = await coordinator.async_save_give_cause(
        msg.get("cause_id"), name=msg["name"], icon=msg["icon"], target=msg["target"]
    )
    connection.send_result(msg["id"], {"id": cause["id"]})


@websocket_api.websocket_command({vol.Required("type"): WS_GIVE_JAR_REMOVE_CAUSE, vol.Required("cause_id"): str})
@websocket_api.async_response
@_admin_only
async def ws_give_jar_remove_cause(hass, connection, msg, coordinator):
    await coordinator.async_remove_give_cause(msg["cause_id"])
    connection.send_result(msg["id"], {"id": msg["cause_id"]})


@websocket_api.websocket_command({vol.Required("type"): WS_GIVE_JAR_MARK_DONATED, vol.Required("cause_id"): str})
@websocket_api.async_response
@_admin_only
async def ws_give_jar_mark_donated(hass, connection, msg, coordinator):
    entry = await coordinator.async_mark_cause_donated(msg["cause_id"])
    connection.send_result(msg["id"], {"id": msg["cause_id"], "points": entry["points"], "matched": entry["matched"]})


GIVE_JAR_COMMANDS = (
    ws_give_jar_save_cause,
    ws_give_jar_remove_cause,
    ws_give_jar_mark_donated,
)
