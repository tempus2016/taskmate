"""WebSocket commands for admin-panel tools (admin-only, like every panel command).

Recently deleted (list + restore), the parent's reward order, the
Economy and Simulator insights, removing a season event pack, and the CSV
export.
Economy insight, removing a season event pack, the CSV export, and the
CSV import of chores and rewards.
"""

from __future__ import annotations

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.helpers import config_validation as cv

from .const import SEASON_ORDER
from .coord_trash import TRASH_KINDS
from .csv_export import EXPORT_KINDS, build_export
from .csv_import import FIELDS as IMPORT_FIELDS
from .csv_import import IMPORT_KINDS, MAX_COLUMNS, async_import_csv, plan_import, public_plan
from .errors import send_translated_error
from .websocket import _admin_only, _chore_manager

WS_TRASH_LIST = "taskmate/recently_deleted/list"
WS_TRASH_RESTORE = "taskmate/recently_deleted/restore"
WS_REWARD_ORDER = "taskmate/rewards/set_order"
WS_REPORT_ECONOMY = "taskmate/reports/economy"
WS_REPORT_SIMULATOR = "taskmate/reports/simulator"
WS_SEASON_PACK_REMOVE = "taskmate/season_packs/remove"
WS_EXPORT_CSV = "taskmate/export/csv"
WS_IMPORT_CSV_PREVIEW = "taskmate/import/csv_preview"
WS_IMPORT_CSV = "taskmate/import/csv"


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


@websocket_api.websocket_command({vol.Required("type"): WS_REPORT_SIMULATOR})
@websocket_api.async_response
@_admin_only
async def ws_report_simulator(hass, connection, msg, coordinator):
    """Base figures for the what-if simulator. Reads only; the panel does the sums."""
    connection.send_result(msg["id"], coordinator.simulator_report())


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


# The file's text and which column is which. The text is checked for size and
# rows in csv_import, which answers with a reason the panel can show; the
# column choices are limited here to known field names and small numbers.
_IMPORT_FIELD_NAMES = sorted({field for fields in IMPORT_FIELDS.values() for field in fields})
_IMPORT_PAYLOAD = {
    vol.Required("kind"): vol.In(IMPORT_KINDS),
    vol.Required("content"): str,
    vol.Optional("mapping"): vol.Any(
        None, {vol.In(_IMPORT_FIELD_NAMES): vol.All(int, vol.Range(min=-1, max=MAX_COLUMNS - 1))}
    ),
}


@websocket_api.websocket_command({vol.Required("type"): WS_IMPORT_CSV_PREVIEW, **_IMPORT_PAYLOAD})
@websocket_api.async_response
@_admin_only
async def ws_import_csv_preview(hass, connection, msg, coordinator):
    """Check a CSV file of chores or rewards and say what importing it would do. Writes nothing."""
    plan = plan_import(coordinator, msg["kind"], msg["content"], msg.get("mapping"))
    connection.send_result(msg["id"], public_plan(plan))


@websocket_api.websocket_command({vol.Required("type"): WS_IMPORT_CSV, **_IMPORT_PAYLOAD})
@websocket_api.async_response
@_admin_only
async def ws_import_csv(hass, connection, msg, coordinator):
    """Import a CSV file of chores or rewards: every row is checked again here."""
    connection.send_result(
        msg["id"], await async_import_csv(coordinator, msg["kind"], msg["content"], msg.get("mapping"))
    )


PANEL_TOOL_COMMANDS = (
    ws_trash_list,
    ws_trash_restore,
    ws_reward_order,
    ws_report_economy,
    ws_report_simulator,
    ws_season_pack_remove,
    ws_export_csv,
    ws_import_csv_preview,
    ws_import_csv,
)
