"""WebSocket commands for the Insights calendar and the Needs attention report (admin panel, admin-only)."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.components import websocket_api

from .coord_chore_insights import HEATMAP_DAYS, HEATMAP_MAX_DAYS
from .websocket import _admin_only, send_translated_error

WS_REPORT_HEATMAP = "taskmate/reports/heatmap"
WS_REPORT_ATTENTION = "taskmate/reports/needs_attention"
WS_REPORT_ATTENTION_IGNORE = "taskmate/reports/needs_attention/ignore"


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_REPORT_HEATMAP,
        vol.Optional("days", default=HEATMAP_DAYS): vol.All(vol.Coerce(int), vol.Range(min=7, max=HEATMAP_MAX_DAYS)),
    }
)
@websocket_api.async_response
@_admin_only
async def ws_report_heatmap(hass, connection, msg, coordinator):
    connection.send_result(msg["id"], coordinator.heatmap_report(msg["days"]))


@websocket_api.websocket_command({vol.Required("type"): WS_REPORT_ATTENTION})
@websocket_api.async_response
@_admin_only
async def ws_report_attention(hass, connection, msg, coordinator):
    """Chores that are not working. Read-only: it is worked out on request."""
    connection.send_result(msg["id"], coordinator.needs_attention_report())


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_REPORT_ATTENTION_IGNORE,
        vol.Required("chore_id"): str,
        vol.Optional("ignore", default=True): bool,
    }
)
@websocket_api.async_response
@_admin_only
async def ws_report_attention_ignore(hass, connection, msg, coordinator):
    """Hide a chore from the report for 30 days, or bring it back."""
    if not coordinator.storage.get_chore(msg["chore_id"]):
        send_translated_error(connection, msg["id"], "not_found", "chore_not_found", chore_id=msg["chore_id"])
        return
    await coordinator.async_ignore_needs_attention(msg["chore_id"], msg["ignore"])
    connection.send_result(msg["id"], coordinator.needs_attention_report())


CHORE_EXTRA_COMMANDS = (ws_report_heatmap, ws_report_attention, ws_report_attention_ignore)
