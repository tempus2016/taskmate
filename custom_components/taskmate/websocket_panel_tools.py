"""WebSocket commands for admin-panel tools (admin-only, like every panel command).

Recently deleted (list + restore), the parent's reward order, the
Economy insight, removing a season event pack, the CSV export, and the
outgoing-events (MQTT / webhook) config.
"""

from __future__ import annotations

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.helpers import config_validation as cv

from .const import SEASON_ORDER
from .coord_trash import TRASH_KINDS
from .csv_export import EXPORT_KINDS, build_export
from .errors import send_translated_error
from .outgoing_events import (
    MAX_PREFIX_LENGTH,
    MAX_SECRET_LENGTH,
    MAX_URL_LENGTH,
    OUTGOING_EVENTS,
    get_outgoing_events,
)
from .websocket import _admin_only, _chore_manager

WS_TRASH_LIST = "taskmate/recently_deleted/list"
WS_TRASH_RESTORE = "taskmate/recently_deleted/restore"
WS_REWARD_ORDER = "taskmate/rewards/set_order"
WS_REPORT_ECONOMY = "taskmate/reports/economy"
WS_SEASON_PACK_REMOVE = "taskmate/season_packs/remove"
WS_EXPORT_CSV = "taskmate/export/csv"
WS_OUTGOING_GET = "taskmate/outgoing_events/get"
WS_OUTGOING_SET = "taskmate/outgoing_events/set"
WS_OUTGOING_TEST = "taskmate/outgoing_events/test"


@websocket_api.websocket_command({vol.Required("type"): WS_TRASH_LIST})
@websocket_api.async_response
@_admin_only
async def ws_trash_list(hass, connection, msg, coordinator):
    connection.send_result(msg["id"], {"items": coordinator.recently_deleted()})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_TRASH_RESTORE,
        vol.Required("kind"): vol.In(TRASH_KINDS),
        vol.Required("item_id"): str,
    }
)
@websocket_api.async_response
@_chore_manager
async def ws_trash_restore(hass, connection, msg, coordinator):
    # A parent who may manage chores (#1324) can undo a chore delete, nothing else.
    if msg["kind"] != "chore" and not connection.user.is_admin:
        send_translated_error(connection, msg["id"], websocket_api.const.ERR_UNAUTHORIZED, "admin_only")
        return
    restored = await coordinator.async_restore_deleted(msg["kind"], msg["item_id"])
    connection.send_result(msg["id"], restored)


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_REWARD_ORDER,
        vol.Required("reward_order"): vol.All([str], vol.Length(max=1000)),
    }
)
@websocket_api.async_response
@_admin_only
async def ws_reward_order(hass, connection, msg, coordinator):
    await coordinator.async_set_reward_order(msg["reward_order"])
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command({vol.Required("type"): WS_REPORT_ECONOMY})
@websocket_api.async_response
@_admin_only
async def ws_report_economy(hass, connection, msg, coordinator):
    connection.send_result(msg["id"], coordinator.economy_report())


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_SEASON_PACK_REMOVE,
        vol.Required("season"): vol.In(SEASON_ORDER),
    }
)
@websocket_api.async_response
@_admin_only
async def ws_season_pack_remove(hass, connection, msg, coordinator):
    removed = await coordinator.async_remove_season_pack(msg["season"])
    connection.send_result(msg["id"], {"removed": removed})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_EXPORT_CSV,
        vol.Required("kind"): vol.In(EXPORT_KINDS),
        vol.Optional("start_date"): vol.Any(None, cv.date),
        vol.Optional("end_date"): vol.Any(None, cv.date),
        vol.Optional("child_id"): vol.Any(None, str),
    }
)
@websocket_api.async_response
@_admin_only
async def ws_export_csv(hass, connection, msg, coordinator):
    """Build a CSV file for the panel to download. Reads only; writes no file."""
    connection.send_result(
        msg["id"],
        build_export(
            coordinator,
            msg["kind"],
            start=msg.get("start_date"),
            end=msg.get("end_date"),
            child_id=msg.get("child_id") or "",
        ),
    )


@websocket_api.websocket_command({vol.Required("type"): WS_OUTGOING_GET})
@websocket_api.async_response
@_admin_only
async def ws_outgoing_get(hass, connection, msg, coordinator):
    """The outgoing-events config for the panel. Says whether a secret is set, never what it is."""
    connection.send_result(msg["id"], get_outgoing_events(hass, coordinator).public_state())


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_OUTGOING_SET,
        vol.Optional("mqtt_enabled"): bool,
        vol.Optional("mqtt_prefix"): vol.All(str, vol.Length(max=MAX_PREFIX_LENGTH)),
        vol.Optional("webhook_enabled"): bool,
        vol.Optional("webhook_url"): vol.All(str, vol.Length(max=MAX_URL_LENGTH)),
        # Write-only: a new secret replaces the stored one, leaving it out keeps it.
        vol.Optional("webhook_secret"): vol.All(str, vol.Length(max=MAX_SECRET_LENGTH)),
        vol.Optional("clear_secret"): bool,
        vol.Optional("events"): vol.All([vol.In(list(OUTGOING_EVENTS))], vol.Length(max=len(OUTGOING_EVENTS))),
    }
)
@websocket_api.async_response
@_admin_only
async def ws_outgoing_set(hass, connection, msg, coordinator):
    changes = {k: v for k, v in msg.items() if k not in ("id", "type")}
    connection.send_result(msg["id"], await get_outgoing_events(hass, coordinator).async_update(changes))


@websocket_api.websocket_command({vol.Required("type"): WS_OUTGOING_TEST})
@websocket_api.async_response
@_admin_only
async def ws_outgoing_test(hass, connection, msg, coordinator):
    connection.send_result(msg["id"], await get_outgoing_events(hass, coordinator).async_send_test())


PANEL_TOOL_COMMANDS = (
    ws_trash_list,
    ws_trash_restore,
    ws_reward_order,
    ws_report_economy,
    ws_season_pack_remove,
    ws_export_csv,
    ws_outgoing_get,
    ws_outgoing_set,
    ws_outgoing_test,
)
