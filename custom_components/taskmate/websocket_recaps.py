"""WebSocket commands for recaps (#929).

Unlike the panel's commands these are not all admin-only: the recap card runs
on a child's own dashboard. Reading a child's recaps follows the linked-child
rule the services use (``authz.async_context_allows_child``), so a child linked
to one HA user can't read a sibling's. Recap content is fetched on demand
rather than carried on a sensor attribute — a year of recaps would blow the
16 KB attribute cap many times over. The year in review is read the same way.
"""

from __future__ import annotations

import logging
from functools import wraps
from types import SimpleNamespace

import voluptuous as vol
from homeassistant.components import websocket_api

from . import authz
from .coord_recaps import YEAR_FAMILY
from .errors import send_translated_error
from .websocket import _admin_only, _get_coordinator

_LOGGER = logging.getLogger(__name__)

WS_RECAPS_LIST = "taskmate/recaps/list"
WS_RECAPS_GET = "taskmate/recaps/get"
WS_RECAPS_SCHEDULE = "taskmate/recaps/schedule"
WS_RECAPS_PREVIEW = "taskmate/recaps/preview"
WS_RECAPS_YEARS = "taskmate/recaps/years"
WS_RECAPS_YEAR = "taskmate/recaps/year"


def _reader(check_child: bool):
    """Any signed-in user (optionally gated on the linked-child rule)."""

    def decorate(handler):
        @wraps(handler)
        async def wrapper(hass, connection, msg):
            coordinator = _get_coordinator(hass)
            if not coordinator:
                send_translated_error(connection, msg["id"], "no_coordinator", "taskmate_not_initialised")
                return
            # The year commands leave child_id out to ask for the family.
            if check_child and "child_id" in msg:
                child_id = msg["child_id"]
                if coordinator.get_child(child_id) is None:
                    send_translated_error(connection, msg["id"], "not_found", "child_not_found", child_id=child_id)
                    return
                user = connection.user
                context = SimpleNamespace(user_id=getattr(user, "id", "") or "")
                if not getattr(user, "is_admin", False) and not await authz.async_context_allows_child(
                    hass, coordinator, context, child_id
                ):
                    send_translated_error(connection, msg["id"], websocket_api.const.ERR_UNAUTHORIZED, "not_allowed")
                    return
            try:
                await handler(hass, connection, msg, coordinator)
            except Exception:  # noqa: BLE001
                _LOGGER.exception("WS handler %s failed", msg.get("type"))
                send_translated_error(connection, msg["id"], "handler_failed", "handler_failed")

        return wrapper

    return decorate


def _for_display(coordinator, recap: dict) -> dict:
    """A stored recap as the card should see it (comparison honours the toggle)."""
    out = dict(recap)
    out.pop("notified", None)
    if not coordinator.recap_compare_enabled():
        out["previous"] = None
    return out


@websocket_api.websocket_command({vol.Required("type"): WS_RECAPS_LIST, vol.Required("child_id"): str})
@websocket_api.async_response
@_reader(check_child=True)
async def ws_recaps_list(hass, connection, msg, coordinator):
    child_id = msg["child_id"]
    connection.send_result(
        msg["id"],
        {
            "recaps": [coordinator.recap_summary(r) for r in coordinator.recaps_for_child(child_id)],
            "upcoming": coordinator.recap_upcoming(child_id),
            "frequencies": coordinator.recap_frequencies_for(child_id),
        },
    )


@websocket_api.websocket_command(
    {vol.Required("type"): WS_RECAPS_GET, vol.Required("child_id"): str, vol.Required("recap_id"): str}
)
@websocket_api.async_response
@_reader(check_child=True)
async def ws_recaps_get(hass, connection, msg, coordinator):
    recap = next((r for r in coordinator.recaps_for_child(msg["child_id"]) if r.get("id") == msg["recap_id"]), None)
    if recap is None:
        send_translated_error(connection, msg["id"], "not_found", "recap_not_found")
        return
    connection.send_result(msg["id"], {"recap": _for_display(coordinator, recap)})


@websocket_api.websocket_command({vol.Required("type"): WS_RECAPS_SCHEDULE})
@websocket_api.async_response
@_reader(check_child=False)
async def ws_recaps_schedule(hass, connection, msg, coordinator):
    connection.send_result(msg["id"], coordinator.recap_schedule())


@websocket_api.websocket_command({vol.Required("type"): WS_RECAPS_PREVIEW, vol.Required("child_id"): str})
@websocket_api.async_response
@_admin_only
async def ws_recaps_preview(hass, connection, msg, coordinator):
    recap = await coordinator.async_build_recap_preview(msg["child_id"])
    connection.send_result(msg["id"], {"recap": coordinator.recap_summary(recap)})


@websocket_api.websocket_command({vol.Required("type"): WS_RECAPS_YEARS, vol.Optional("child_id"): str})
@websocket_api.async_response
@_reader(check_child=True)
async def ws_recaps_years(hass, connection, msg, coordinator):
    """The years a year in review can be opened for (no child_id = the family)."""
    who = msg.get("child_id") or YEAR_FAMILY
    connection.send_result(msg["id"], {"years": coordinator.year_review_years(who)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_RECAPS_YEAR,
        vol.Optional("child_id"): str,
        vol.Required("year"): vol.All(int, vol.Range(min=2000, max=9999)),
    }
)
@websocket_api.async_response
@_reader(check_child=True)
async def ws_recaps_year(hass, connection, msg, coordinator):
    """One year in review, worked out from the ledger (no child_id = the family).

    The family review holds totals only, the figures every dashboard already
    shows, so any signed-in user may read it.
    """
    review = coordinator.year_review(msg.get("child_id") or YEAR_FAMILY, msg["year"])
    if review is None:
        send_translated_error(connection, msg["id"], "not_found", "recap_not_found")
        return
    connection.send_result(msg["id"], {"review": review})


RECAP_COMMANDS = (
    ws_recaps_list,
    ws_recaps_get,
    ws_recaps_schedule,
    ws_recaps_preview,
    ws_recaps_years,
    ws_recaps_year,
)
