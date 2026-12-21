"""WebSocket command for the admin panel's "Home and away" editor: admin-only like every panel command.

``taskmate/home_away/set`` saves one child's whole schedule (the repeating
pattern, the Monday week 1 starts on and the one-off swaps) in one go.
"""

from __future__ import annotations

from datetime import date

import voluptuous as vol
from homeassistant.components import websocket_api

from .coord_home_away import HOME_AWAY_MAX_SWAPS, HOME_AWAY_MAX_WEEKS, SWAP_STATES
from .websocket import _admin_only
from .websocket_planner import _iso_date

WS_HOME_AWAY_SET = "taskmate/home_away/set"

_WEEK = vol.All([vol.All(int, vol.Range(min=0, max=6))], vol.Length(max=7))


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_HOME_AWAY_SET,
        vol.Required("child_id"): vol.All(str, vol.Length(min=1, max=64)),
        vol.Required("enabled"): bool,
        vol.Optional("start"): _iso_date,
        vol.Optional("away"): vol.All([_WEEK], vol.Length(min=1, max=HOME_AWAY_MAX_WEEKS)),
        vol.Optional("swaps"): vol.All({_iso_date: vol.In(SWAP_STATES)}, vol.Length(max=HOME_AWAY_MAX_SWAPS)),
    }
)
@websocket_api.async_response
@_admin_only
async def ws_home_away_set(hass, connection, msg, coordinator):
    record = await coordinator.async_set_home_away(
        msg["child_id"],
        enabled=msg["enabled"],
        start=date.fromisoformat(msg["start"]) if msg.get("start") else None,
        away=msg.get("away"),
        swaps=msg.get("swaps"),
    )
    connection.send_result(msg["id"], {"child_id": msg["child_id"], "home_away": record})


HOME_AWAY_COMMANDS = (ws_home_away_set,)
