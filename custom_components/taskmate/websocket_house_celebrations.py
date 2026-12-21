"""WebSocket command for the "Around the house" celebrations (admin panel, admin-only).

The settings themselves are saved through ``taskmate/update_settings``. This
is only the "Try it" button: it runs one celebration through the same code a
real one uses, so what the parent sees is what the family will get.
"""

from __future__ import annotations

import voluptuous as vol
from homeassistant.components import websocket_api

from .coord_house_celebrations import HOUSE_EVENTS
from .websocket import _admin_only

WS_HOUSE_CELEBRATION_TRY = "taskmate/house_celebrations/try"


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_HOUSE_CELEBRATION_TRY,
        # Which moment to try; left out, it is the first one switched on.
        vol.Optional("event", default=""): vol.In(("", *HOUSE_EVENTS)),
    }
)
@websocket_api.async_response
@_admin_only
async def ws_house_celebration_try(hass, connection, msg, coordinator):
    result = await coordinator.async_try_house_celebration(msg.get("event", ""))
    connection.send_result(msg["id"], result)


HOUSE_CELEBRATION_COMMANDS = (ws_house_celebration_try,)
