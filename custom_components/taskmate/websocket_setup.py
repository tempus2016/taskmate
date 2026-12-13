"""WebSocket commands for the setup wizard (#980) and the 📚 library.

``taskmate/setup_wizard/catalogue`` hands the panel the age-grouped chore
suggestions and starter rewards, plus the whole library (setup_catalogue.py);
the names are in the panel's locale files. ``taskmate/setup_wizard/apply``
creates what the parent picked in a single call and a single refresh
(coord_setup.py); ``taskmate/library/add`` is the same create for the
library's chores and rewards, logged as a library add. All are admin-only,
like the rest of the panel's commands.
"""

from __future__ import annotations

import voluptuous as vol
from homeassistant.components import websocket_api

from .const import AGE_GROUPS, SCHEDULE_MODES
from .coord_birthdays import normalize_birthday, parse_birthday
from .errors import TaskMateError, error_translation, send_translated_error
from .family_style import FAMILY_STYLES, apply_family_style
from .setup_catalogue import setup_catalogue
from .websocket import (
    WS_LIBRARY_ADD,
    WS_SETUP_APPLY,
    WS_SETUP_CATALOGUE,
    _admin_only,
    _chore_manager,
    validate_child_color,
)

# Generous ceilings: a wizard run is a handful of children and a few dozen
# chores; these only stop a runaway payload.
MAX_CHILDREN = 20
MAX_CHORES = 200
MAX_REWARDS = 50

_AGE_GROUP = vol.In(("", *AGE_GROUPS))
_NAME = vol.All(str, vol.Length(min=1, max=200))
# The library entry a chore or reward comes from (models.clean_template_id).
_TEMPLATE_ID = vol.All(str, vol.Length(max=80))

_CHILD_SCHEMA = {
    vol.Required("ref"): vol.All(str, vol.Length(min=1, max=40)),
    vol.Required("name"): vol.All(str, vol.Length(min=1, max=120)),
    vol.Optional("avatar", default="mdi:account-circle"): vol.All(str, vol.Length(max=80)),
    vol.Optional("birthday", default=""): vol.All(str, vol.Length(max=10)),
    vol.Optional("age_group", default=""): _AGE_GROUP,
    vol.Optional("color", default=""): validate_child_color,
}

_CHILD_UPDATE_SCHEMA = {
    vol.Required("child_id"): str,
    vol.Optional("birthday", default=""): vol.All(str, vol.Length(max=10)),
    vol.Optional("age_group", default=""): _AGE_GROUP,
}

_CHORE_SCHEMA = {
    vol.Required("name"): _NAME,
    vol.Optional("points"): vol.All(int, vol.Range(min=0, max=10000)),
    vol.Optional("description"): vol.All(str, vol.Length(max=500)),
    vol.Optional("icon"): vol.All(str, vol.Length(max=80)),
    vol.Optional("assigned_to"): [str],
    vol.Optional("requires_approval"): bool,
    vol.Optional("time_category"): str,
    vol.Optional("daily_limit"): vol.All(int, vol.Range(min=1)),
    vol.Optional("schedule_mode"): vol.In(SCHEDULE_MODES),
    vol.Optional("due_days"): [str],
    vol.Optional("recurrence"): str,
    vol.Optional("recurrence_day"): str,
    vol.Optional("template_id"): _TEMPLATE_ID,
}

_REWARD_SCHEMA = {
    vol.Required("name"): _NAME,
    # A fixed cost, like every reward.
    vol.Required("cost"): vol.All(int, vol.Range(min=0, max=1000000)),
    vol.Optional("description"): vol.All(str, vol.Length(max=500)),
    vol.Optional("icon"): vol.All(str, vol.Length(max=80)),
    vol.Optional("template_id"): _TEMPLATE_ID,
}


def _birthday_error(msg) -> tuple[str, TaskMateError] | None:
    """(code, translated error) for the first birthday that can't be stored, or None.

    Checked here so the panel gets a code it can show in the parent's own
    language, rather than Python's "month must be in 1..12".
    """
    for spec in (*msg.get("children", []), *msg.get("child_updates", [])):
        value = (spec.get("birthday") or "").strip()
        if not value:
            continue
        try:
            parse_birthday(value)
        except ValueError:
            return "invalid_birthday", TaskMateError("setup_invalid_birthday", value=value)
        try:
            normalize_birthday(value)
        except ValueError:
            return "future_birthday", TaskMateError("birthday_in_future")
    return None


@websocket_api.websocket_command({vol.Required("type"): WS_SETUP_CATALOGUE})
@websocket_api.async_response
# Read-only; the chore library reads it too, so chore managers may (#1324).
@_chore_manager
async def ws_setup_catalogue(hass, connection, msg, coordinator):
    connection.send_result(msg["id"], setup_catalogue())


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_SETUP_APPLY,
        vol.Optional("children", default=[]): vol.All([_CHILD_SCHEMA], vol.Length(max=MAX_CHILDREN)),
        vol.Optional("child_updates", default=[]): vol.All([_CHILD_UPDATE_SCHEMA], vol.Length(max=MAX_CHILDREN)),
        vol.Optional("chores", default=[]): vol.All([_CHORE_SCHEMA], vol.Length(max=MAX_CHORES)),
        vol.Optional("rewards", default=[]): vol.All([_REWARD_SCHEMA], vol.Length(max=MAX_REWARDS)),
        # The wizard's optional Style page (#1260); sent only when it changes.
        vol.Optional("family_style"): vol.In(FAMILY_STYLES),
    }
)
@websocket_api.async_response
@_admin_only
async def ws_setup_apply(hass, connection, msg, coordinator):
    error = _birthday_error(msg)
    if error:
        code, err = error
        connection.send_error(msg["id"], code, str(err), **error_translation(err))
        return
    result = await coordinator.async_apply_setup_wizard(
        children=msg.get("children"),
        child_updates=msg.get("child_updates"),
        chores=msg.get("chores"),
        rewards=msg.get("rewards"),
    )
    if msg.get("family_style"):
        result["family_style"] = apply_family_style(coordinator.storage, msg["family_style"])
        await coordinator.storage.async_save()
        await coordinator.async_refresh()
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_LIBRARY_ADD,
        vol.Optional("chores", default=[]): vol.All([_CHORE_SCHEMA], vol.Length(max=MAX_CHORES)),
        vol.Optional("rewards", default=[]): vol.All([_REWARD_SCHEMA], vol.Length(max=MAX_REWARDS)),
    }
)
@websocket_api.async_response
@_chore_manager
async def ws_library_add(hass, connection, msg, coordinator):
    # A parent who may manage chores (#1324) adds chores only: rewards stay
    # admin config.
    if msg.get("rewards") and not connection.user.is_admin:
        send_translated_error(connection, msg["id"], websocket_api.const.ERR_UNAUTHORIZED, "admin_only")
        return
    # The wizard's create: add-only, one refresh, already-there items skipped.
    result = await coordinator.async_apply_setup_wizard(chores=msg.get("chores"), rewards=msg.get("rewards"))
    connection.send_result(msg["id"], result)


SETUP_COMMANDS = (ws_setup_catalogue, ws_setup_apply, ws_library_add)
