"""WebSocket commands for the co-op boss week — the admin panel's, admin-only like every panel command."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.components import websocket_api

from .coord_boss import BOSS_EMOJI_MAX, BOSS_MAX_HEALTH, BOSS_MAX_PRIZE_POINTS, BOSS_NAME_MAX, BOSS_PRIZE_TEXT_MAX
from .websocket import _admin_only

WS_BOSS_SAVE = "taskmate/boss/save"
WS_BOSS_CLEAR = "taskmate/boss/clear"

_DAY = vol.Match(r"^\d{4}-\d{2}-\d{2}$")


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_BOSS_SAVE,
        # Given to change the boss being fought; left out to start one.
        vol.Optional("boss_id"): str,
        vol.Required("name"): vol.All(str, vol.Length(min=1, max=BOSS_NAME_MAX)),
        vol.Optional("emoji", default=""): vol.All(str, vol.Length(max=BOSS_EMOJI_MAX)),
        vol.Required("health"): vol.All(vol.Coerce(int), vol.Range(min=1, max=BOSS_MAX_HEALTH)),
        # First day; left out means today. Fixed once the fight has begun.
        vol.Optional("start"): _DAY,
        # Last day: the boss escapes at the midnight after it.
        vol.Required("end"): _DAY,
        vol.Optional("prize_points", default=0): vol.All(vol.Coerce(int), vol.Range(min=0, max=BOSS_MAX_PRIZE_POINTS)),
        vol.Optional("prize_text", default=""): vol.All(str, vol.Length(max=BOSS_PRIZE_TEXT_MAX)),
        vol.Optional("include_adults", default=False): bool,
    }
)
@websocket_api.async_response
@_admin_only
async def ws_boss_save(hass, connection, msg, coordinator):
    data = {k: v for k, v in msg.items() if k not in ("id", "type")}
    boss = await coordinator.async_save_boss(data)
    connection.send_result(msg["id"], {"boss": boss})


@websocket_api.websocket_command({vol.Required("type"): WS_BOSS_CLEAR})
@websocket_api.async_response
@_admin_only
async def ws_boss_clear(hass, connection, msg, coordinator):
    await coordinator.async_clear_boss()
    connection.send_result(msg["id"], {})


BOSS_COMMANDS = (ws_boss_save, ws_boss_clear)
