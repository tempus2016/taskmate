"""WebSocket API for the TaskMate admin panel.

The panel speaks to the integration via these commands rather than via HA
services — services are intended for automation/templating consumers and
would clutter the service registry with two dozen panel-only entries.

Read:
    taskmate/get_state          — full snapshot

Children:
    taskmate/add_child          — name, avatar?, availability_entity?
    taskmate/update_child       — child_id + any of the above
    taskmate/remove_child       — child_id

Chores:
    taskmate/add_chore          — name + many optional fields
    taskmate/update_chore       — chore_id + any of the above
    taskmate/remove_chore       — chore_id

Rewards:
    taskmate/add_reward         — name + cost + many optional fields
    taskmate/update_reward      — reward_id + any of the above
    taskmate/remove_reward      — reward_id

Penalties / Bonuses (same shape):
    taskmate/add_penalty        — name + points + optional
    taskmate/update_penalty     — penalty_id + any of the above
    taskmate/remove_penalty     — penalty_id
    taskmate/apply_penalty      — penalty_id + child_id (operational, exposed for convenience)
    (and the bonus equivalents)

Task groups:
    taskmate/add_task_group     — name, policy, chore_ids?
    taskmate/update_task_group  — group_id + any of the above
    taskmate/remove_task_group  — group_id

Ordering:
    taskmate/set_chore_order        — child_id + chore_order (per-child)
    taskmate/set_global_chore_order — chore_order (admin panel display order)
    taskmate/sort_chore_orders  — sort_by (+ child_ids): sort every child's order once

Settings:
    taskmate/update_settings    — partial dict of {points_name, points_icon, history_days, streak_reset_mode, ...}

All commands require admin. Mutations write through coordinator methods so
TaskMate's existing business logic (refunds, cleanup, recompute) runs.

The kiosk card's commands (taskmate/kiosk/*) live in kiosk.py and are
registered alongside these; status and verify_pin serve any signed-in user.
"""

from __future__ import annotations

import logging
import re
from datetime import date
from functools import wraps
from typing import Any, Final

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from . import images, photos
from .chore_sort import CHORE_SORT_MODES, CHORE_SORT_PRESETS, CHORE_SORT_SETTING
from .const import (
    AGE_GROUPS,
    ASSIGNMENT_MODES,
    BOUNTY_CLAIM_HOURS_DEFAULT,
    BOUNTY_CLAIM_HOURS_MAX,
    BOUNTY_DESCRIPTION_MAX_LENGTH,
    BOUNTY_POINTS_MAX,
    BOUNTY_TITLE_MAX_LENGTH,
    CELEBRATION_STYLES,
    CHORE_STAGES,
    DEFAULT_NOTIFICATION_GROUP,
    DEFAULT_NOTIFICATION_NAV_URL,
    DEFAULT_TIME_PERIODS,
    DIFFICULTY_TIERS,
    DOMAIN,
    MAX_CHORE_TAGS,
    MAX_POINTS_PER_ACTION,
    MAX_RECURRENCE_INTERVAL_DAYS,
    MAX_TIME_PERIODS,
    MIN_DAYS_BETWEEN_MAX,
    MIN_RECURRENCE_INTERVAL_DAYS,
    REWARD_FULFILMENT_REMINDER_MAX_DAYS,
    ROTATION_EVERY_MAX,
    ROTATION_PERIODS,
    SCHEDULE_MODES,
    SEASON_ORDER,
    SEASON_PACK_CHILDREN_KEY,
    SEASON_PACK_KEYS,
    SEASON_SCHOOL_START_KEY,
    SEASON_THEME_KEYS,
    STAGE_SCOPE_SETTING,
    STAGE_SCOPES,
    TAG_ID_MAX_LENGTH,
    TEAM_POINTS_MODES,
    TEAM_SIZE_MAX,
    TIME_CATEGORY_ICONS,
    is_valid_completion_sound,
    recurrence_interval_days,
)
from .coord_ai_photo_check import AI_CHECK_MAX_DAILY_LIMIT
from .coord_ai_photo_check import SETTING_AUTO_APPROVE as AI_SETTING_AUTO_APPROVE
from .coord_ai_photo_check import SETTING_DAILY_LIMIT as AI_SETTING_DAILY_LIMIT
from .coord_ai_photo_check import SETTING_ENTITY as AI_SETTING_ENTITY
from .coord_auto_approve import AUTO_APPROVE_MAX_HOURS
from .coord_bin_days import BIN_DAY_MAX_CALENDARS, BIN_DAY_MAX_POINTS, BIN_DAY_MODES
from .coord_birthdays import normalize_birthday
from .coord_boosts import BOOST_STACKING_MODES
from .coord_choice_sets import MISS_REVIEW_LOCATIONS
from .coord_combo import COMBO_ENABLED_SETTING, COMBO_INT_SETTINGS
from .coord_duels import DUEL_STAKE_MAX
from .coord_green_bonus import (
    GREEN_DIRECTIONS,
    GREEN_ENTITY_RE,
    GREEN_SOURCE_DIRECTION_KEY,
    GREEN_SOURCE_ENTITY_KEY,
    GREEN_SOURCE_THRESHOLD_KEY,
    GREEN_THRESHOLD_LIMIT,
)
from .coord_house_celebrations import HOUSE_SETTING, validate_house_celebrations
from .coord_inspections import INSPECTION_BONUS_MAX, INSPECTION_FAIL_MODES, INSPECTION_WINDOWS
from .coord_pets import PET_BOOL_SETTINGS, PET_INT_SETTINGS
from .coord_points_expiry import POINTS_EXPIRY_MAX_DAYS, POINTS_EXPIRY_MAX_WARN
from .coord_school_terms import MAX_SCHOOL_HOLIDAYS, SCHOOL_CALENDAR_KEY, SCHOOL_HOLIDAYS_KEY, TERM_MODES
from .coord_screen_time import (
    SCREEN_TIME_DOMAINS,
    SCREEN_TIME_MAX_ALLOWANCE,
    SCREEN_TIME_MAX_DEVICES,
    SCREEN_TIME_MAX_MINUTES,
    SCREEN_TIME_MAX_REWARD,
    SCREEN_TIME_UNUSED_MODES,
)
from .coord_shopping_jobs import SHOPPING_JOB_MAX_POINTS, SHOPPING_JOB_MODES
from .coord_sibling_checks import SIBLING_CHECK_MAX_BONUS
from .coord_teamwork import teamwork_config_error
from .coordinator import TaskMateCoordinator
from .errors import TaskMateError, error_translation, send_translated_error
from .family_goal import include_adults_switched_on, includes_adults, start_family_goal
from .family_style import FAMILY_STYLE_KEY, STYLE_HIDE_SCOPES, note_manual_change, switch_values
from .models import (
    CHORE_ROOM_MAX_LENGTH,
    CHORE_STEP_NAME_MAX_LENGTH,
    CHORE_TIME_NAME_MAX_LENGTH,
    MATCH_PCT_MAX,
    MATCH_POINTS_MAX,
    MAX_CHORE_TIME_POINTS,
    MAX_EARLY_BIRD_POINTS,
    MAX_ESTIMATED_MINUTES,
    MAX_GREEN_BONUS_POINTS,
    MAX_LOAN_POINTS,
    MAX_QUANTITY,
    MAX_TRAINING_TIMES,
    PRAISE_NOTE_MAX,
    QUANTITY_UNIT_MAX_LENGTH,
    REJECT_REASON_MAX,
    REWARD_LIMIT_MAX,
    REWARD_LIMIT_PERIODS,
    SKILL_LEVEL_STEPS,
    BonusSubTask,
    Reward,
    normalize_tag_ids,
    validate_chore_steps,
    validate_chore_times,
)
from .mystery_box import load_prizes, validate_prizes
from .sounds import MAX_NAME_LEN as MAX_SOUND_NAME_LEN

_LOGGER = logging.getLogger(__name__)

WS_REGISTERED: Final = "ws_registered"

# --- command names ---------------------------------------------------------
WS_GET_STATE: Final = "taskmate/get_state"

WS_ADD_CHILD: Final = "taskmate/add_child"
WS_UPDATE_CHILD: Final = "taskmate/update_child"
WS_APPLY_CHILD_STAGE: Final = "taskmate/apply_child_stage"
WS_REMOVE_CHILD: Final = "taskmate/remove_child"
WS_LIST_HA_USERS: Final = "taskmate/list_ha_users"

WS_ADD_CHORE: Final = "taskmate/add_chore"
WS_UPDATE_CHORE: Final = "taskmate/update_chore"
WS_REMOVE_CHORE: Final = "taskmate/remove_chore"

WS_REPORT_FAIRNESS: Final = "taskmate/reports/fairness"
WS_REPORT_FRICTION: Final = "taskmate/reports/friction"
WS_REPORT_PROJECTION: Final = "taskmate/reports/projection"
WS_REPORT_HEALTH: Final = "taskmate/reports/health"
WS_REPORT_QUALITY: Final = "taskmate/reports/quality"
WS_REPORT_MOODS: Final = "taskmate/reports/moods"
# Help & feedback page: the environment half of a GitHub issue.
WS_FEEDBACK_INFO: Final = "taskmate/feedback/info"
WS_SCHEDULED_LIST: Final = "taskmate/scheduled/list"
WS_SCHEDULED_ADD: Final = "taskmate/scheduled/add"
WS_SCHEDULED_REMOVE: Final = "taskmate/scheduled/remove"

# Setup wizard (#980); the handlers live in websocket_setup.py.
WS_SETUP_CATALOGUE: Final = "taskmate/setup_wizard/catalogue"
WS_SETUP_APPLY: Final = "taskmate/setup_wizard/apply"
# 📚 Library: add the chores and rewards picked there in one call.
WS_LIBRARY_ADD: Final = "taskmate/library/add"

WS_ADD_REWARD: Final = "taskmate/add_reward"
WS_UPDATE_REWARD: Final = "taskmate/update_reward"
WS_REMOVE_REWARD: Final = "taskmate/remove_reward"

WS_ADD_PENALTY: Final = "taskmate/add_penalty"
WS_UPDATE_PENALTY: Final = "taskmate/update_penalty"
WS_REMOVE_PENALTY: Final = "taskmate/remove_penalty"
WS_APPLY_PENALTY: Final = "taskmate/apply_penalty"

WS_ADD_BONUS: Final = "taskmate/add_bonus"
WS_UPDATE_BONUS: Final = "taskmate/update_bonus"
WS_REMOVE_BONUS: Final = "taskmate/remove_bonus"
WS_APPLY_BONUS: Final = "taskmate/apply_bonus"

WS_CREATE_QUEST: Final = "taskmate/create_quest"
WS_UPDATE_QUEST: Final = "taskmate/update_quest"
WS_DELETE_QUEST: Final = "taskmate/delete_quest"

WS_UPDATE_AVATAR_CATALOG: Final = "taskmate/update_avatar_catalog"
WS_SET_CHILD_AVATAR: Final = "taskmate/set_child_avatar"

WS_CREATE_CHALLENGE: Final = "taskmate/create_challenge"
WS_UPDATE_CHALLENGE: Final = "taskmate/update_challenge"
WS_DELETE_CHALLENGE: Final = "taskmate/delete_challenge"

WS_BOUNTY_POST: Final = "taskmate/bounty_post"
WS_BOUNTY_UPDATE: Final = "taskmate/bounty_update"
WS_BOUNTY_REMOVE: Final = "taskmate/bounty_remove"
WS_BOUNTY_RELEASE: Final = "taskmate/bounty_release"

WS_ADD_TASK_GROUP: Final = "taskmate/add_task_group"
WS_UPDATE_TASK_GROUP: Final = "taskmate/update_task_group"
WS_REMOVE_TASK_GROUP: Final = "taskmate/remove_task_group"

WS_ADD_CUSTOM_SOUND: Final = "taskmate/add_custom_sound"
WS_RENAME_CUSTOM_SOUND: Final = "taskmate/rename_custom_sound"
WS_REMOVE_CUSTOM_SOUND: Final = "taskmate/remove_custom_sound"

WS_UPDATE_SETTINGS: Final = "taskmate/update_settings"

# Operational
WS_COMPLETE_BONUS_SUBTASK: Final = "taskmate/complete_bonus_subtask"
WS_APPROVE_CHORE: Final = "taskmate/approve_chore"
WS_APPROVE_ALL_CHORES: Final = "taskmate/approve_all_chores"
WS_REJECT_CHORE: Final = "taskmate/reject_chore"
WS_APPROVE_REWARD: Final = "taskmate/approve_reward"
WS_REJECT_REWARD: Final = "taskmate/reject_reward"
WS_SET_CHORE_ORDER: Final = "taskmate/set_chore_order"
WS_SET_GLOBAL_CHORE_ORDER: Final = "taskmate/set_global_chore_order"
WS_SORT_CHORE_ORDERS: Final = "taskmate/sort_chore_orders"
WS_RESTART_CHORE_TRAINING: Final = "taskmate/restart_chore_training"
WS_ADD_CHORES_BULK: Final = "taskmate/add_chores_bulk"
WS_PARENT_COMPLETE_CHORE: Final = "taskmate/parent_complete_chore"
WS_DAY_COMPLETIONS: Final = "taskmate/day_completions"

# Templates
WS_TEMPLATES_LIST: Final = "taskmate/templates/list"
WS_TEMPLATES_GET: Final = "taskmate/templates/get"
WS_TEMPLATES_APPLY: Final = "taskmate/templates/apply"
WS_TEMPLATES_SAVE_FROM: Final = "taskmate/templates/save_from_chores"
WS_TEMPLATES_CREATE: Final = "taskmate/templates/create"
WS_TEMPLATES_UPDATE: Final = "taskmate/templates/update"
WS_TEMPLATES_EXPORT: Final = "taskmate/templates/export"
WS_TEMPLATES_IMPORT: Final = "taskmate/templates/import"
WS_PRINT_CHART: Final = "taskmate/print/weekly_chart"
WS_TEMPLATES_DELETE: Final = "taskmate/templates/delete"

# Notifications
WS_NOTIF_GET_STATE: Final = "taskmate/notifications/get_state"
WS_NOTIF_SET_MASTER: Final = "taskmate/notifications/set_master_enabled"
WS_NOTIF_SET_ROUTE: Final = "taskmate/notifications/set_route"
WS_NOTIF_SET_CHILD_NOTIFY: Final = "taskmate/notifications/set_child_notify"
WS_NOTIF_SET_CHILD_QUIET: Final = "taskmate/notifications/set_child_quiet"
WS_NOTIF_UPSERT_PARENT: Final = "taskmate/notifications/upsert_parent"
WS_NOTIF_DELETE_PARENT: Final = "taskmate/notifications/delete_parent"
WS_NOTIF_UPSERT_CUSTOM: Final = "taskmate/notifications/upsert_custom"
WS_NOTIF_DELETE_CUSTOM: Final = "taskmate/notifications/delete_custom"
WS_NOTIF_LIST_NOTIFY: Final = "taskmate/notifications/list_notify_services"
WS_NOTIF_SET_STREAK_CUTOFF: Final = "taskmate/notifications/set_streak_cutoff"
WS_NOTIF_SET_ESCALATION: Final = "taskmate/notifications/set_escalation"
WS_NOTIF_SET_PRESENCE_ARRIVAL: Final = "taskmate/notifications/set_presence_arrival"
WS_NOTIF_SEND_TEST: Final = "taskmate/notifications/send_test"
WS_NOTIF_SET_NAV_URL: Final = "taskmate/notifications/set_nav_url"
WS_NOTIF_SET_GROUP: Final = "taskmate/notifications/set_group"
WS_NOTIF_SET_PHOTO_APPROVAL: Final = "taskmate/notifications/set_photo_approval"

# Calendar ICS feed (FEAT-10)
WS_CAL_GET_URL: Final = "taskmate/calendar/get_ics_url"
WS_CAL_REGEN_TOKEN: Final = "taskmate/calendar/regenerate_ics_token"

# Admin audit log
WS_AUDIT_LIST: Final = "taskmate/audit/list"
WS_AUDIT_CLEAR: Final = "taskmate/audit/clear"

# Undo / retract
WS_UNDO_TRANSACTION: Final = "taskmate/undo_transaction"

# Clone / duplicate
WS_CLONE_CHORE: Final = "taskmate/clone_chore"

# Bulk chore operations
WS_BULK_CHORE_ACTION: Final = "taskmate/bulk_chore_action"
WS_BULK_EDIT_CHORES: Final = "taskmate/bulk_edit_chores"

# Inter-child gifting
WS_GIFT_POINTS: Final = "taskmate/gift_points"

# Sibling chore swaps
WS_REQUEST_SWAP: Final = "taskmate/request_swap"
WS_APPROVE_SWAP: Final = "taskmate/approve_swap"
WS_REJECT_SWAP: Final = "taskmate/reject_swap"

# Backup / restore
WS_CONFIG_EXPORT: Final = "taskmate/config/export"
WS_CONFIG_IMPORT: Final = "taskmate/config/import"

# Read-only / audit-management commands that should NOT themselves be audited.
# Everything else routed through @_admin_only mutates state and is logged.
_AUDIT_EXCLUDE: Final = {
    # Secret inspections: the dashboard card's read-only list.
    "taskmate/inspection/secret",
    WS_GET_STATE,
    # Chore auctions (#982): the start sheet's read-only occurrence lookup.
    "taskmate/auctions/occurrences",
    # Week planner: the read-only rotation picks for a week.
    "taskmate/planner/week",
    # Family style (#1260): the confirm dialog's read-only diff.
    "taskmate/family_style/preview",
    # Around the house: "Try it" flashes and speaks, it changes nothing.
    "taskmate/house_celebrations/try",
    WS_NOTIF_GET_STATE,
    WS_NOTIF_LIST_NOTIFY,
    WS_TEMPLATES_LIST,
    WS_TEMPLATES_GET,
    WS_TEMPLATES_EXPORT,
    WS_PRINT_CHART,
    "taskmate/print/reward_voucher",
    WS_AUDIT_LIST,
    WS_AUDIT_CLEAR,
    WS_CONFIG_EXPORT,
    WS_SCHEDULED_LIST,
    WS_REPORT_FAIRNESS,
    WS_REPORT_FRICTION,
    WS_REPORT_PROJECTION,
    WS_REPORT_HEALTH,
    WS_REPORT_QUALITY,
    WS_REPORT_MOODS,
    WS_FEEDBACK_INFO,
    WS_SETUP_CATALOGUE,
    # Panel tools: the read-only ones.
    "taskmate/recently_deleted/list",
    "taskmate/reports/economy",
    "taskmate/reports/simulator",
    "taskmate/reports/needs_attention",
    # CSV export: builds a file for the browser, changes nothing.
    "taskmate/export/csv",
    # Outgoing events: reading the config (saving it and sending a test are logged).
    "taskmate/outgoing_events/get",
    # CSV import: the check before the import, which writes nothing.
    "taskmate/import/csv_preview",
    # Lookups the panel makes just by opening a page or dialog.
    WS_LIST_HA_USERS,
    WS_DAY_COMPLETIONS,
    "taskmate/raffles/list",
    "taskmate/bin_days/preview",
    "taskmate/recaps/preview",
}


def _audit_target(coordinator, msg: dict) -> str:
    """Best-effort human-readable target for an admin action from its payload."""
    name = msg.get("name") or msg.get("title")
    if isinstance(name, str) and name.strip():
        return name.strip()
    for key, getter in (
        ("chore_id", coordinator.get_chore),
        ("child_id", coordinator.get_child),
        ("reward_id", coordinator.get_reward),
    ):
        val = msg.get(key)
        if val:
            obj = getter(val)
            return getattr(obj, "name", None) or str(val)
    # A give-jar cause is a stored dict, not a model with a ``name`` attribute.
    cause = coordinator.get_give_cause(msg["cause_id"]) if msg.get("cause_id") else None
    if cause and cause.get("name"):
        return str(cause["name"])
    for key in (
        "cause_id",
        "penalty_id",
        "bonus_id",
        "badge_id",
        "group_id",
        "template_id",
        "completion_id",
        "claim_id",
        "parent_id",
        "custom_id",
        "awarded_badge_id",
        "type_id",
        "transaction_id",
        "bounty_id",
        "auction_id",
        "inspection_id",
        "item_id",
        "purchase_id",
    ):
        if msg.get(key):
            return str(msg[key])
    return ""


def _get_coordinator(hass: HomeAssistant) -> TaskMateCoordinator | None:
    for value in hass.data.get(DOMAIN, {}).values():
        if isinstance(value, TaskMateCoordinator):
            return value
    return None


def _guarded(allow_non_admin):
    """Build a gate: admins always pass, others only if ``allow_non_admin`` says so.

    ``allow_non_admin(user, coordinator)`` must return exactly ``True`` to let a
    non-admin through, so a stray truthy value never opens a command.
    """

    def decorator(handler):
        return _gate(handler, allow_non_admin)

    return decorator


def _admin_only(handler):
    """Enforce admin + coordinator availability + uniform error reporting."""
    return _gate(handler, None)


def _parent_manages_chores(user, coordinator) -> bool:
    """A listed parent, when Settings lets parents manage chores (#1324)."""
    return coordinator.storage.user_manages_chores(getattr(user, "id", "") or "") is True


# Chore editing (#1324): admins, plus listed parents once an admin allows it.
_chore_manager = _guarded(_parent_manages_chores)


def _gate(handler, allow_non_admin):
    @wraps(handler)
    async def wrapper(hass, connection, msg):
        coordinator = _get_coordinator(hass)
        if not connection.user.is_admin and not (
            allow_non_admin is not None and coordinator and allow_non_admin(connection.user, coordinator) is True
        ):
            send_translated_error(connection, msg["id"], websocket_api.const.ERR_UNAUTHORIZED, "admin_only")
            return
        if not coordinator:
            send_translated_error(connection, msg["id"], "no_coordinator", "taskmate_not_initialised")
            return
        try:
            await handler(hass, connection, msg, coordinator)
        except vol.Invalid as err:
            connection.send_error(msg["id"], "invalid_args", str(err), **error_translation(err))
        except ValueError as err:
            connection.send_error(msg["id"], "invalid", str(err), **error_translation(err))
        except Exception as err:  # noqa: BLE001
            _LOGGER.exception("WS handler %s failed", msg.get("type"))
            connection.send_error(msg["id"], "handler_failed", str(err), **error_translation(err))
        else:
            # Record successful mutating commands in the admin audit log.
            mtype = msg.get("type", "")
            if mtype not in _AUDIT_EXCLUDE:
                try:
                    user = connection.user
                    await coordinator.async_record_audit(
                        getattr(user, "id", ""),
                        getattr(user, "name", "") or "",
                        mtype.split("taskmate/", 1)[-1],
                        _audit_target(coordinator, msg),
                    )
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("audit record failed for %s", msg.get("type"), exc_info=True)

    return wrapper


# ---------------------------------------------------------------------------
# Validators / coercers
# ---------------------------------------------------------------------------


# Where a child's picture may come from when it is not an icon: HA's own
# image and media routes, the www folder, HACS resources, an inline image, or
# any https origin. The cards put the value straight into an <img src> /
# <ha-icon>, so a scheme like javascript: or an http:// tracker is refused.
_AVATAR_URL_PREFIXES = ("/api/", "/local/", "/hacsfiles/", "data:image/", "https://")


def validate_avatar(value: Any) -> str:
    """Accept a blank (the default icon), an ``mdi:`` icon, or a safe picture URL.

    Like ``_image_url_or_blank`` this raises rather than returning False —
    voluptuous treats a callable as a coercer, so a falsy return would be
    stored as the value.
    """
    text = str(value or "").strip()
    if not text:
        return ""
    if not photos.has_control_chars(text) and (text.startswith("mdi:") or text.startswith(_AVATAR_URL_PREFIXES)):
        return text
    raise vol.Invalid("avatar must be an mdi: icon or a picture URL")


def _opt_str(v: Any) -> str:
    """Coerce optional string field to stripped str (or empty)."""
    if v is None:
        return ""
    return str(v).strip()


def _validate_presence_entity(value):
    """voluptuous validator: '' (off) or a person.* / device_tracker.* entity id (#926)."""
    value = _opt_str(value)
    if value and not value.startswith(("person.", "device_tracker.")):
        raise vol.Invalid("presence_entity must be a person.* or device_tracker.* entity")
    return value


_HEX_COLOR = re.compile(r"#[0-9a-f]{6}")


def validate_child_color(value):
    """voluptuous validator: '' (palette default) or a "#rrggbb" colour (#1078).

    Strict hex only — the panel drops it straight into a style attribute.
    """
    value = _opt_str(value).lower()
    if value and not _HEX_COLOR.fullmatch(value):
        raise vol.Invalid("color must be a #rrggbb hex colour")
    return value


# ---------------------------------------------------------------------------
# State snapshot
# ---------------------------------------------------------------------------


def _sign_chore_images(hass, chore: dict) -> dict:
    """A chore dict with its pictures signed so the panel's <img> loads.

    Browsers do not send the bearer token on image requests, so a bare URL 401s.
    """
    out = chore
    for key in ("image_url", "reference_image_url"):
        if chore.get(key):
            out = {**out, key: images.sign_image_url(hass, chore[key])}
    return out


def _chore_for_panel(coordinator: TaskMateCoordinator, chore: dict) -> dict:
    """A stored chore as the panel reads it: pictures signed, training progress added.

    ``training_done`` ({child_id: approved goes}) is only on a chore with
    training on that somebody has started.
    """
    out = _sign_chore_images(coordinator.hass, chore)
    if chore.get("training_times"):
        done = coordinator.training_progress(chore.get("id", ""))
        if done:
            out = {**out, "training_done": done}
    return out


def _build_state_snapshot(coordinator: TaskMateCoordinator) -> dict[str, Any]:
    data = coordinator.storage.data
    completions = list(data.get("completions", []))
    # Sign evidence-photo URLs so the admin panel can render thumbnails and
    # open/save the full image — a plain <img>/navigation request carries no
    # bearer token, so the auth-gated serve view would 401. Copy each dict so
    # the expiring signed URL is never written back into storage.
    completions = [
        {**c, "photo_url": photos.sign_photo_url(coordinator.hass, c["photo_url"])} if c.get("photo_url") else c
        for c in completions
    ]
    reward_claims = list(data.get("reward_claims", []))
    transactions = list(data.get("points_transactions", []))

    parent_completable = {}
    for chore_dict in data.get("chores", []):
        chore_id = chore_dict.get("id")
        if not chore_id or not chore_dict.get("enabled", True):
            continue
        if chore_dict.get("schedule_mode", "specific_days") == "one_shot":
            continue
        parent_completable[chore_id] = True

    return {
        "version": "2",
        "children": list(data.get("children", [])),
        # Sign picture URLs so the panel's <img> loads — browsers do not
        # send the bearer token on image requests, so a bare URL 401s.
        "chores": [_chore_for_panel(coordinator, c) for c in data.get("chores", [])],
        "chore_display_order": list(data.get("chore_display_order", [])),
        "scheduled_changes": list(data.get("scheduled_changes", [])),
        "rewards": [
            {**r, "image_url": images.sign_image_url(coordinator.hass, r["image_url"])} if r.get("image_url") else r
            for r in data.get("rewards", [])
        ],
        "penalties": list(data.get("penalties", [])),
        "bonuses": list(data.get("bonuses", [])),
        "task_groups": list(data.get("task_groups", [])),
        "quests": list(data.get("quests", [])),
        # Choice sets (#1259): "do at least N of these".
        "choice_sets": list(data.get("choice_sets", [])),
        "quest_progress": dict(data.get("quest_progress", {}) or {}),
        "avatar_catalog": coordinator.avatar_catalog(),
        "challenges": list(data.get("challenges", [])),
        # Bounty board (#931): every bounty, history included — the panel
        # splits them into Active / Waiting approval / History.
        "bounties": list(data.get("bounties", [])),
        # Chore auctions (#982): every auction with its bids — parents see the
        # amounts, and a won occurrence carries how the chore itself is going.
        "auctions": coordinator.auctions_state(),
        "pool_allocations": list(data.get("pool_allocations", [])),
        "wishes": coordinator.wishlist_state(),  # wishlist (#932), images signed
        "timed_sessions": list(data.get("timed_sessions", [])),
        "templates": coordinator.get_all_templates(),
        # Operational state — used by the panel's Activity tab + approval banner
        "completions": completions,  # all (panel slices for display)
        "pending_completions": [c for c in completions if not c.get("approved")],
        "reward_claims": reward_claims,
        "pending_reward_claims": [c for c in reward_claims if not c.get("approved")],
        "mandatory_misses": coordinator.mandatory_misses_state(),  # missed mandatory chores awaiting review (#532)
        # Handover notes waiting on shared chores; a parent can remove one.
        "handover_notes": coordinator.handover_notes_state(),
        "points_transactions": transactions[-100:],  # most recent 100 for audit log
        "badges": list(data.get("badges", [])),
        "awarded_badges": list(data.get("awarded_badges", [])),
        # Kid onboarding tour: {child_id: {done | skipped, on, migrated}}.
        "kid_tour": coordinator.tour_status_all(),
        # AI photo check: whether this Home Assistant can run it, the AI Task
        # entities to choose from, and why not when it can't.
        "ai_photo_check": coordinator.ai_photo_check_status(),
        "custom_sounds": coordinator.custom_sounds_state(),  # uploaded completion sounds (#856)
        "audit_log": coordinator.storage.get_audit_log()[:100],  # newest 100 for the panel
        "swap_requests": [r for r in coordinator.storage.get_swap_requests() if r.get("status") == "pending"],
        "allowance_payouts": list(reversed(coordinator.storage.get_allowance_payouts()))[:50],  # newest first (FEAT-3)
        "settings": {
            "points_name": data.get("points_name", "Stars"),
            "points_icon": data.get("points_icon", "mdi:star"),
            "card_design": "classic",
            "set_times_layout": "rows",
            # Where missed sets and mandatory chores are reviewed (#1259).
            "miss_review_location": "card",
            STAGE_SCOPE_SETTING: "cards",
            # Family-wide chore order on the cards (#1231).
            CHORE_SORT_SETTING: "manual",
            # Child undo window (#918): off unless a parent opts in.
            "chore_undo_seconds": 0,
            # Difficulty multiplier defaults; overridden by stored values below.
            "difficulty_multiplier_easy": 0.5,
            "difficulty_multiplier_medium": 1.0,
            "difficulty_multiplier_hard": 2.0,
            # Quality-rating multipliers (#927); overridden by stored values.
            "quality_rating_multiplier_1": 0.75,
            "quality_rating_multiplier_2": 1.0,
            "quality_rating_multiplier_3": 1.25,
            **{
                k: v
                for k, v in (data.get("settings", {}) or {}).items()
                if k not in coordinator.storage._EXPORT_SECRET_SETTINGS
            },
        },
        "parent_completable": parent_completable,
        # Kiosk (#930): which children have a PIN — never the hash itself.
        "kiosk_pin_children": coordinator.storage.get_kiosk_pin_child_ids(),
        # Today page (#966): each child's chores today + the last 7 days.
        "today": _today_state(coordinator),
        # Surprise inspections (#981): the kept log, and which approved
        # completions can still be flagged (the magnifier).
        "inspections": coordinator.inspections_state(),
        "inspectable_completions": coordinator.inspectable_completion_ids(),
        "inspection_bed_rule": coordinator.inspection_bed_rule(),
        # Today page: open help requests, who is off sick and today's moods.
        "help_requests": coordinator.open_help_requests(),
        # Reward fulfilment (#1098): redeemed rewards still to be handed over.
        "owed_rewards": coordinator.owed_rewards(),
        # Recently deleted chores, rewards and quests (no payloads).
        "recently_deleted": coordinator.recently_deleted(),
        # Boost windows: live and upcoming boosts, the recurring rules, and
        # the tablets the Settings page can offer to wake.
        "boosts": coordinator.boosts_state(),
        # Co-op boss week: the one boss, or None.
        "boss": coordinator.boss_state(),
        # Appeals waiting for a parent.
        "appeals": coordinator.open_appeals(),
        "boost_rules": [dict(r) for r in coordinator.boost_rules()],
        "boost_wake_candidates": coordinator.boost_wake_candidates(),
        # Screen-time bank: each child's balance, devices and recent changes.
        "screen_time": coordinator.screen_time_state(),
        "sick_today": [c.id for c in coordinator.storage.get_children() if coordinator.is_sick_day(c.id)],
        # Home and away: each child's schedule (only children who have one).
        "home_away": coordinator.home_away_state(),
        "away_today": [c.id for c in coordinator.storage.get_children() if coordinator.is_scheduled_away(c.id)],
        "moods_today": {c.id: m for c in coordinator.storage.get_children() if (m := coordinator.mood_on(c.id))},
        "raffles": coordinator.all_raffles(),
        # Sibling duels still running or waiting, for Settings → Duels.
        "duels": coordinator.open_duels(),
        # Give jar: causes with their totals, and the donations log.
        "give_jar": coordinator.give_jar_admin_state(),
        # Pet shop: the catalogue and purchases waiting for a parent.
        "pet_shop": {"items": coordinator.pet_shop_items(), "pending": coordinator.pet_shop_pending_state()},
        # Settings → Seasons & events: each pack's state, window and contents.
        "season_packs": coordinator.season_packs_state(),
        # Skill tracks: the skills, and {child_id: {skill_id: count}}.
        "skills": coordinator.skills(),
        "skill_progress": coordinator.skill_progress_state(),
        # Real-money ledger: balances and entries, only while it is on.
        **({"money_ledger": ledger} if (ledger := coordinator.money_ledger_state()) is not None else {}),
        # School terms: every holiday TaskMate knows (hand-entered and from
        # the calendar). Left out until the feature is set up.
        **({"school_terms": coordinator.school_terms_state()} if coordinator.school_terms_configured() is True else {}),
    }


def _today_state(coordinator) -> dict | None:
    """Today page data; a failure here must not break the rest of the panel."""
    try:
        return coordinator.daily_progress_state()
    except Exception:  # noqa: BLE001
        _LOGGER.exception("TaskMate: could not build the Today board")
        return None


@websocket_api.websocket_command({vol.Required("type"): WS_GET_STATE})
@websocket_api.async_response
@_chore_manager
async def _ws_get_state(hass, connection, msg, coordinator):
    snapshot = _build_state_snapshot(coordinator)
    if connection.user.is_admin:
        connection.send_result(msg["id"], {**snapshot, "access": "admin"})
        return
    # A parent who may manage chores (#1324) gets the Chores page only: just
    # what that page and the chore editor read, never points, history, the
    # audit log or anything else on the admin pages.
    connection.send_result(msg["id"], _chore_manager_state(snapshot))


# The settings and child fields the Chores page and the chore editor read.
# Anything new stays with admins until it is listed here.
_CHORE_MANAGER_SETTINGS = frozenset(
    {
        "points_name",
        "points_icon",
        "card_design",
        "set_times_layout",
        "chore_sort",
        "stage_scope",
        "time_periods",
        "difficulty_multiplier_easy",
        "difficulty_multiplier_medium",
        "difficulty_multiplier_hard",
        "quality_rating_enabled",
        "skip_confirmation_enabled",
        "green_source_entity",
        "style_hide_scope",
        "family_style",
    }
    | {f"time_{period}_{edge}" for period in ("morning", "afternoon", "evening", "night") for edge in ("start", "end")}
)
_CHORE_MANAGER_CHILD_FIELDS = frozenset(
    {
        "id",
        "name",
        "avatar",
        "picture_entity",
        "color",
        "age_group",
        "is_adult",
        "is_guest",
        "birthday",  # the chore library suggests by age
        "chore_order",
        "chore_stage",
        "availability_entity",
        "availability_inverted",
        "unavailability_entity",
    }
)


def _chore_manager_state(snapshot: dict) -> dict:
    """The part of the snapshot a parent who may manage chores gets (#1324)."""
    out = {k: snapshot[k] for k in _CHORE_MANAGER_STATE_KEYS if k in snapshot}
    if "settings" in out:
        out["settings"] = {k: v for k, v in out["settings"].items() if k in _CHORE_MANAGER_SETTINGS}
    if "children" in out:
        out["children"] = [{k: v for k, v in c.items() if k in _CHORE_MANAGER_CHILD_FIELDS} for c in out["children"]]
    return out | {"access": "chores"}


# What get_state sends a parent who may manage chores (#1324).
_CHORE_MANAGER_STATE_KEYS = (
    "version",
    "children",
    "chores",
    "chore_display_order",
    "task_groups",
    "choice_sets",
    "custom_sounds",
    # Skill tracks: the chore editor's Skill picker (names only, no progress).
    "skills",
    "settings",
    "ai_photo_check",
    "school_terms",
)


# ---------------------------------------------------------------------------
# Children
# ---------------------------------------------------------------------------


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_ADD_CHILD,
        vol.Required("name"): vol.All(str, vol.Length(min=1, max=120)),
        vol.Optional("avatar", default="mdi:account-circle"): validate_avatar,
        vol.Optional("availability_entity", default=""): str,
        vol.Optional("availability_inverted", default=False): bool,
        vol.Optional("unavailability_entity", default=""): str,
        vol.Optional("pause_streak_when_unavailable", default=False): bool,
        vol.Optional("linked_user_id", default=""): str,
        vol.Optional("picture_entity", default=""): str,
        vol.Optional("birthday", default=""): vol.All(str, vol.Length(max=10)),
        vol.Optional("presence_entity", default=""): _validate_presence_entity,
        vol.Optional("age_group", default=""): vol.In(("", *AGE_GROUPS)),
        vol.Optional("is_adult", default=False): bool,
        vol.Optional("color", default=""): validate_child_color,
        vol.Optional("celebration_style", default="confetti"): vol.In(CELEBRATION_STYLES),
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_add_child(hass, connection, msg, coordinator):
    try:
        birthday = normalize_birthday(msg.get("birthday", ""))
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_format", str(err), **error_translation(err))
        return
    child = await coordinator.async_add_child(
        name=msg["name"].strip(),
        avatar=validate_avatar(msg.get("avatar")) or "mdi:account-circle",
        availability_entity=_opt_str(msg.get("availability_entity")),
        availability_inverted=bool(msg.get("availability_inverted", False)),
        unavailability_entity=_opt_str(msg.get("unavailability_entity")),
        pause_streak_when_unavailable=bool(msg.get("pause_streak_when_unavailable", False)),
        linked_user_id=_opt_str(msg.get("linked_user_id")),
        picture_entity=_opt_str(msg.get("picture_entity")),
        birthday=birthday,
        presence_entity=msg.get("presence_entity", ""),
        age_group=msg.get("age_group", ""),
        is_adult=bool(msg.get("is_adult", False)),
        color=msg.get("color", ""),
        celebration_style=msg.get("celebration_style", "confetti"),
    )
    connection.send_result(msg["id"], {"id": child.id})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_UPDATE_CHILD,
        vol.Required("child_id"): str,
        vol.Optional("name"): vol.All(str, vol.Length(min=1, max=120)),
        vol.Optional("avatar"): validate_avatar,
        vol.Optional("availability_entity"): str,
        vol.Optional("availability_inverted"): bool,
        vol.Optional("unavailability_entity"): str,
        vol.Optional("pause_streak_when_unavailable"): bool,
        vol.Optional("linked_user_id"): str,
        vol.Optional("picture_entity"): str,
        vol.Optional("presence_entity"): _validate_presence_entity,
        vol.Optional("is_guest"): bool,
        vol.Optional("guest_expires_on"): str,
        vol.Optional("birthday"): vol.All(str, vol.Length(max=10)),
        vol.Optional("age_group"): vol.In(("", *AGE_GROUPS)),
        vol.Optional("is_adult"): bool,
        vol.Optional("color"): validate_child_color,
        vol.Optional("celebration_style"): vol.In(CELEBRATION_STYLES),
        # Can do / Practising / Later per chore (#1262): the whole map; chores
        # left out are "can do".
        vol.Optional("chore_stage"): vol.All(
            {vol.All(str, vol.Length(min=1, max=64)): vol.In(CHORE_STAGES)}, vol.Length(max=500)
        ),
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_update_child(hass, connection, msg, coordinator):
    existing = coordinator.storage.get_child(msg["child_id"])
    if not existing:
        send_translated_error(connection, msg["id"], "not_found", "child_not_found", child_id=msg["child_id"])
        return
    # Checked up front, and here as well as in the schema, so a refused value
    # leaves the stored child untouched whichever door the message came through.
    avatar = (validate_avatar(msg["avatar"]) or "mdi:account-circle") if "avatar" in msg else None
    if "name" in msg:
        existing.name = msg["name"].strip()
    if avatar is not None:
        existing.avatar = avatar
    if "availability_entity" in msg:
        existing.availability_entity = _opt_str(msg["availability_entity"])
    if "availability_inverted" in msg:
        existing.availability_inverted = bool(msg["availability_inverted"])
    if "unavailability_entity" in msg:
        existing.unavailability_entity = _opt_str(msg["unavailability_entity"])
    if "pause_streak_when_unavailable" in msg:
        existing.pause_streak_when_unavailable = bool(msg["pause_streak_when_unavailable"])
    if "linked_user_id" in msg:
        existing.linked_user_id = _opt_str(msg["linked_user_id"])
    if "picture_entity" in msg:
        existing.picture_entity = _opt_str(msg["picture_entity"])
    if "birthday" in msg:
        try:
            existing.birthday = normalize_birthday(msg["birthday"])
        except ValueError as err:
            connection.send_error(msg["id"], "invalid_format", str(err), **error_translation(err))
            return
    if "presence_entity" in msg:
        existing.presence_entity = msg["presence_entity"]
    if "age_group" in msg:
        existing.age_group = msg["age_group"]
    if "is_adult" in msg:
        existing.is_adult = bool(msg["is_adult"])
    if "color" in msg:
        existing.color = msg["color"]
    if "celebration_style" in msg:
        existing.celebration_style = msg["celebration_style"]
    if "chore_stage" in msg:
        # Only chores that still exist are kept.
        known = {c.id for c in coordinator.storage.get_chores()}
        existing.chore_stage = {k: v for k, v in msg["chore_stage"].items() if k in known}
    if "is_guest" in msg or "guest_expires_on" in msg:
        # Routed through the coordinator so the expiry is validated and an
        # archived guest is un-archived when promoted to a family member.
        try:
            await coordinator.async_set_guest(
                existing.id,
                bool(msg.get("is_guest", existing.is_guest)),
                _opt_str(msg.get("guest_expires_on", existing.guest_expires_on)),
            )
        except ValueError as err:
            connection.send_error(msg["id"], "invalid_format", str(err), **error_translation(err))
            return
        existing = coordinator.storage.get_child(msg["child_id"])
    await coordinator.async_update_child(existing)
    connection.send_result(msg["id"], {"id": existing.id})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_APPLY_CHILD_STAGE,
        vol.Required("child_id"): str,
        vol.Required("stage"): vol.In(("", *AGE_GROUPS)),
        # False: change the stage only. True: also make the stage's chore
        # changes once (only when stage_scope is "all").
        vol.Optional("apply", default=False): bool,
        # True: say what would change and write nothing.
        vol.Optional("preview", default=False): bool,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_apply_child_stage(hass, connection, msg, coordinator):
    """Change a child's stage (#1262); returns what changed."""
    if not coordinator.storage.get_child(msg["child_id"]):
        send_translated_error(connection, msg["id"], "not_found", "child_not_found", child_id=msg["child_id"])
        return
    if msg.get("preview"):
        connection.send_result(msg["id"], coordinator.stage_plan(msg["child_id"], msg["stage"]))
        return
    result = await coordinator.async_apply_child_stage(msg["child_id"], msg["stage"], apply=bool(msg.get("apply")))
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_REMOVE_CHILD,
        vol.Required("child_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_remove_child(hass, connection, msg, coordinator):
    if not coordinator.storage.get_child(msg["child_id"]):
        send_translated_error(connection, msg["id"], "not_found", "child_not_found", child_id=msg["child_id"])
        return
    await coordinator.async_remove_child(msg["child_id"])
    connection.send_result(msg["id"], {"id": msg["child_id"]})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_LIST_HA_USERS,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_list_ha_users(hass, connection, msg, coordinator):
    """Return selectable HA users for linking a child to an account.

    Admin-only — it exposes account names. Excludes system-generated accounts
    (e.g. Supervisor, Home Assistant Content) and inactive users.
    """
    users = await hass.auth.async_get_users()
    result = [
        {"id": u.id, "name": u.name or "(unnamed user)", "is_admin": bool(u.is_admin)}
        for u in users
        if u.is_active and not u.system_generated
    ]
    result.sort(key=lambda x: x["name"].lower())
    connection.send_result(msg["id"], {"users": result})


# ---------------------------------------------------------------------------
# Chores
# ---------------------------------------------------------------------------


def _completion_sound(value):
    """Accept a built-in sound name or a ``custom:<file>`` reference (#856).

    This field was previously an unvalidated ``str``, so a typo'd or stale name
    persisted happily and then played nothing. Like ``_image_url_or_blank``
    below, it raises rather than returning False — voluptuous treats a callable
    as a coercer, so a falsy return would be stored as the value.
    """
    text = str(value or "")
    if is_valid_completion_sound(text):
        return text
    raise vol.Invalid(f"Unknown completion sound: {text}")


def _image_url_or_blank(value):
    """Accept a blank string (clears the picture) or one of our image URLs.

    Returns the *canonical* URL: the panel is handed a signed one for its
    <img> and posts it back verbatim, so the signature is stripped here rather
    than persisted (#827).

    A bare predicate can't be used as a voluptuous validator: voluptuous treats
    a callable as a coercer, so returning False would be a *value*, not a
    rejection. This raises instead.
    """
    text = str(value or "")
    if not text:
        return text
    canonical = images.normalize_taskmate_image_url(text)
    if canonical:
        return canonical
    raise vol.Invalid("image_url must be a TaskMate image URL")


# Fields the panel is allowed to set directly. Anything else (skip_date,
# assignment_current_child_id, publish_calendar_published_dates, etc.) is
# coordinator-managed runtime state and intentionally not exposed.
_CHORE_EDITABLE_FIELDS = {
    "name",
    "description",
    "points",
    "assigned_to",
    "depends_on",
    "requires_approval",
    "time_category",
    "claim_allowance_minutes",
    "daily_limit",
    "weekly_target",
    "weekly_target_bonus",
    "min_days_between",
    "completion_sound",
    "icon",
    "image_url",
    "difficulty",
    "schedule_mode",
    "due_days",
    "recurrence",
    "recurrence_day",
    "recurrence_start",
    "first_occurrence_mode",
    "visibility_entity",
    "visibility_state",
    "visibility_operator",
    "weather_entity",
    "weather_block_conditions",
    "weather_temp_min",
    "weather_temp_max",
    "weather_wind_max",
    "deadline_at",
    "speed_bonus_points",
    "enabled",
    "expires_on",
    "due_time",
    "early_bonus",
    "late_penalty",
    "early_bird_time",
    "early_bird_points",
    "green_bonus_points",
    "require_photo",
    "open_ended",
    "team_size",
    "team_points_mode",
    "team_bonus",
    "mandatory",
    "mandatory_penalty_points",
    "assignment_mode",
    "assignment_rotation_anchor",
    "assignment_rotation_period",
    "assignment_rotation_every",
    "assignment_rotation_weekday",
    "assignment_rotation_month_day",
    "require_availability",
    "handover_notes",
    "publish_calendar_entities",
    "bonus_subtasks",
    "task_type",
    "timed_rate_points",
    "timed_rate_minutes",
    "timed_max_daily_minutes",
    "tag_ids",
    "estimated_minutes",
    "reference_image_url",
    "quantity_unit",
    "quantity_max",
    "times",
    "times_bonus",
    "steps",
    "term_mode",
    "room",
    "training_times",
    "skill_id",
    "skill_level",
    "ai_photo_check",
}


def _recurrence(value):
    """A recurrence name; a custom every_<N>_days interval (#1038) must have N in range."""
    text = str(value)
    if text.startswith("every_") and text.endswith("_days") and recurrence_interval_days(text) is None:
        raise vol.Invalid(
            f"Custom recurrence must be every {MIN_RECURRENCE_INTERVAL_DAYS}-{MAX_RECURRENCE_INTERVAL_DAYS} days"
        )
    return text


def _tag_id_list(value):
    """Validate the NFC / QR tag ids linked to a chore (#923).

    Raises rather than returning a falsy value — voluptuous treats a callable
    as a coercer (see ``_image_url_or_blank``).
    """
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise vol.Invalid("tag_ids must be a list of strings")
    if any(len(v.strip()) > TAG_ID_MAX_LENGTH for v in value):
        raise vol.Invalid(f"Tag ids are limited to {TAG_ID_MAX_LENGTH} characters")
    if len({v.strip() for v in value if v.strip()}) > MAX_CHORE_TAGS:
        raise vol.Invalid(f"A chore can be linked to at most {MAX_CHORE_TAGS} tags")
    return normalize_tag_ids(value)


def _iso_date_or_blank(value):
    """An ISO date (YYYY-MM-DD) or an empty string; raises on anything else."""
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError as err:
        raise vol.Invalid("Use a date in the form YYYY-MM-DD") from err


def _one_off_date(msg: dict, existing=None) -> str | None:
    """The day a one-off chore is for (#1169), or None when it isn't a one-off.

    A one-off is only on the board on its ``created_date`` and is switched off
    the night after. A blank date means today on a new one-off and "keep it" on
    an existing one; a chore just switched to one-off starts today, so it can't
    sit on the board forever with no date. A day already gone is refused
    unless it is the date the chore already has, so an older one-off still
    saves untouched.
    """
    was_one_off = existing is not None and getattr(existing, "schedule_mode", "") == "one_shot"
    mode = msg.get("schedule_mode", getattr(existing, "schedule_mode", "specific_days"))
    if mode != "one_shot":
        return None
    today = dt_util.as_local(dt_util.now()).date()
    stored = (getattr(existing, "created_date", "") or "") if was_one_off else ""
    wanted = msg.get("created_date") or ""
    if not wanted:
        return stored or today.isoformat()
    if wanted != stored and date.fromisoformat(wanted) < today:
        raise TaskMateError("chore_one_off_past_day")
    return wanted


def _validate_hhmm_or_empty(value):
    """voluptuous validator: '' (disabled) or a valid 'HH:MM' string."""
    if value in (None, ""):
        return ""
    if not isinstance(value, str):
        raise vol.Invalid("must be a string")
    parts = value.split(":")
    if len(parts) != 2 or not (parts[0].isdigit() and parts[1].isdigit()):
        raise vol.Invalid("must be HH:MM")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise vol.Invalid("HH:MM out of range")
    return f"{hour:02d}:{minute:02d}"


_CHORE_ROOM = vol.All(str, vol.Strip, vol.Length(max=CHORE_ROOM_MAX_LENGTH))


def _chore_payload_schema(*, require_name: bool):
    """Build a vol.Schema for add/update chore. require_name=True for add."""
    name_field = vol.Required("name") if require_name else vol.Optional("name")
    return {
        name_field: vol.All(str, vol.Length(min=1, max=200)),
        vol.Optional("description"): str,
        vol.Optional("points"): vol.All(int, vol.Range(min=0, max=MAX_POINTS_PER_ACTION)),
        vol.Optional("assigned_to"): [str],
        vol.Optional("depends_on"): [str],
        vol.Optional("requires_approval"): bool,
        vol.Optional("time_category"): str,
        vol.Optional("claim_allowance_minutes"): vol.All(int, vol.Range(min=0)),
        vol.Optional("daily_limit"): vol.All(int, vol.Range(min=1)),
        # Weekly target (#883): 0 = no quota, which is the case for almost
        # every chore, so it has to be a valid value rather than a floor of 1.
        vol.Optional("weekly_target"): vol.All(int, vol.Range(min=0)),
        vol.Optional("weekly_target_bonus"): vol.All(int, vol.Range(min=0)),
        # Minimum days between completions (#1267): 0 = off, capped at a month.
        vol.Optional("min_days_between"): vol.All(int, vol.Range(min=0, max=MIN_DAYS_BETWEEN_MAX)),
        vol.Optional("completion_sound"): _completion_sound,
        vol.Optional("icon"): str,
        vol.Optional("image_url"): _image_url_or_blank,
        vol.Optional("difficulty"): vol.In(DIFFICULTY_TIERS),
        vol.Optional("schedule_mode"): vol.In(SCHEDULE_MODES),
        vol.Optional("due_days"): [str],
        vol.Optional("recurrence"): _recurrence,
        vol.Optional("recurrence_day"): str,
        vol.Optional("recurrence_start"): str,
        vol.Optional("first_occurrence_mode"): str,
        vol.Optional("visibility_entity"): str,
        vol.Optional("visibility_state"): str,
        vol.Optional("visibility_operator"): str,
        vol.Optional("weather_entity"): str,
        # School terms: "" = always, "term" = term time only, "holidays" = holidays only.
        vol.Optional("term_mode"): vol.In(TERM_MODES),
        # "" clears it.
        vol.Optional("room"): _CHORE_ROOM,
        vol.Optional("weather_block_conditions"): [str],
        # None clears the limit — 0 is a real threshold, so it can't double as "off".
        vol.Optional("weather_temp_min"): vol.Any(None, vol.Coerce(float)),
        vol.Optional("weather_temp_max"): vol.Any(None, vol.Coerce(float)),
        vol.Optional("weather_wind_max"): vol.Any(None, vol.All(vol.Coerce(float), vol.Range(min=0))),
        vol.Optional("deadline_at"): str,
        vol.Optional("speed_bonus_points"): vol.All(int, vol.Range(min=0)),
        vol.Optional("enabled"): bool,
        vol.Optional("expires_on"): str,
        # The day a one-off chore is for (#1169); see _one_off_date.
        vol.Optional("created_date"): _iso_date_or_blank,
        vol.Optional("due_time"): str,
        vol.Optional("early_bonus"): vol.All(int, vol.Range(min=0)),
        vol.Optional("late_penalty"): vol.All(int, vol.Range(min=0)),
        # Early-bird bonus: "" / 0 = off.
        vol.Optional("early_bird_time"): _validate_hhmm_or_empty,
        vol.Optional("early_bird_points"): vol.All(int, vol.Range(min=0, max=MAX_EARLY_BIRD_POINTS)),
        # Green bonus: 0 = off.
        vol.Optional("green_bonus_points"): vol.All(int, vol.Range(min=0, max=MAX_GREEN_BONUS_POINTS)),
        vol.Optional("mandatory"): bool,
        vol.Optional("mandatory_penalty_points"): vol.All(int, vol.Range(min=0)),
        vol.Optional("require_photo"): bool,
        vol.Optional("open_ended"): bool,
        # Teamwork chores (#928): 0 = an ordinary chore, otherwise 2..max.
        # The cross-field rules (not first-come, not open-ended) are checked
        # by teamwork_config_error once the whole chore is known.
        vol.Optional("team_size"): vol.All(int, vol.Range(min=0, max=TEAM_SIZE_MAX)),
        vol.Optional("team_points_mode"): vol.In(TEAM_POINTS_MODES),
        vol.Optional("team_bonus"): vol.All(int, vol.Range(min=0)),
        vol.Optional("assignment_mode"): vol.In(ASSIGNMENT_MODES),
        vol.Optional("assignment_rotation_anchor"): str,
        # Rotation period for alternating chores (#1171).
        vol.Optional("assignment_rotation_period"): vol.In(ROTATION_PERIODS),
        vol.Optional("assignment_rotation_every"): vol.All(int, vol.Range(min=1, max=ROTATION_EVERY_MAX)),
        vol.Optional("assignment_rotation_weekday"): vol.In(
            ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
        ),
        vol.Optional("assignment_rotation_month_day"): vol.All(int, vol.Range(min=1, max=31)),
        vol.Optional("require_availability"): bool,
        # Handover notes: the child finishing may leave a note for the next.
        vol.Optional("handover_notes"): bool,
        vol.Optional("publish_calendar_entities"): [str],
        vol.Optional("bonus_subtasks"): [
            {
                vol.Required("name"): vol.All(str, vol.Length(min=1, max=200)),
                vol.Optional("points"): vol.All(int, vol.Range(min=0, max=MAX_POINTS_PER_ACTION)),
                vol.Optional("description"): str,
                vol.Optional("id"): str,
            }
        ],
        vol.Optional("task_type"): vol.In(["standard", "timed"]),
        vol.Optional("timed_rate_points"): vol.All(int, vol.Range(min=1)),
        vol.Optional("timed_rate_minutes"): vol.All(int, vol.Range(min=1)),
        vol.Optional("timed_max_daily_minutes"): vol.All(int, vol.Range(min=0)),
        vol.Optional("tag_ids"): _tag_id_list,
        vol.Optional("estimated_minutes"): vol.All(int, vol.Range(min=0, max=MAX_ESTIMATED_MINUTES)),
        vol.Optional("training_times"): vol.All(int, vol.Range(min=0, max=MAX_TRAINING_TIMES)),
        # Skill tracks: the chore's skill ("" = none) and the level it needs.
        vol.Optional("skill_id"): vol.All(str, vol.Length(max=64)),
        vol.Optional("skill_level"): vol.All(int, vol.Range(min=0, max=len(SKILL_LEVEL_STEPS))),
        vol.Optional("ai_photo_check"): bool,
        vol.Optional("reference_image_url"): _image_url_or_blank,
        vol.Optional("quantity_unit"): vol.All(str, vol.Length(max=QUANTITY_UNIT_MAX_LENGTH)),
        vol.Optional("quantity_max"): vol.All(int, vol.Range(min=0, max=MAX_QUANTITY)),
        # Set times (several times a day). The cross-field rules (at most
        # five, no overlaps, not with timed / open-ended / quantity / team)
        # are checked by validate_chore_times once the whole chore is known.
        vol.Optional("times"): [
            {
                vol.Optional("id"): str,
                vol.Optional("name"): vol.All(str, vol.Length(max=CHORE_TIME_NAME_MAX_LENGTH)),
                vol.Required("start"): str,
                vol.Required("end"): str,
                vol.Optional("points"): vol.All(int, vol.Range(min=0, max=MAX_CHORE_TIME_POINTS)),
            }
        ],
        vol.Optional("times_bonus"): vol.All(int, vol.Range(min=0, max=MAX_CHORE_TIME_POINTS)),
        # Multipart chores (#1253): required steps, in order. The count and
        # the cross-field rules are checked by validate_chore_steps.
        vol.Optional("steps"): [
            {
                vol.Optional("id"): str,
                vol.Required("name"): vol.All(str, vol.Length(max=CHORE_STEP_NAME_MAX_LENGTH)),
            }
        ],
    }


async def _maybe_apply_manual_start(coordinator, chore_id: str, child_id: str | None) -> None:
    """If a manual rotation start was supplied, apply it via the coordinator.

    The coordinator handles the "alternating reorders the pool / random+balanced
    is ephemeral" semantics; we just pass through. Silently ignored for
    'everyone' mode chores (the coordinator raises ValueError).
    """
    if not child_id:
        return
    try:
        await coordinator.async_set_chore_manual_start(chore_id, child_id)
    except ValueError as err:
        _LOGGER.debug("manual start ignored for %s: %s", chore_id, err)


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_ADD_CHORE,
        vol.Optional("manual_start_child_id"): vol.Any(str, None),
        **_chore_payload_schema(require_name=True),
    }
)
@websocket_api.async_response
@_chore_manager
async def _ws_add_chore(hass, connection, msg, coordinator):
    # The chore is created and then updated with the remaining fields, so a bad
    # teamwork combination (#928) has to be refused before the create — the
    # update would reject it only after an ordinary chore already existed.
    team_error = teamwork_config_error(
        msg.get("team_size", 0),
        assignment_mode=msg.get("assignment_mode", "everyone"),
        open_ended=bool(msg.get("open_ended", False)),
        task_type=msg.get("task_type", "standard"),
        team_points_mode=msg.get("team_points_mode", "each"),
    )
    if team_error:
        raise team_error if isinstance(team_error, Exception) else ValueError(team_error)
    # Same for set times: refuse a bad set before an ordinary chore exists.
    validate_chore_times(
        msg.get("times"),
        task_type=msg.get("task_type", "standard"),
        open_ended=bool(msg.get("open_ended", False)),
        quantity_unit=msg.get("quantity_unit", ""),
        team_size=msg.get("team_size", 0),
    )
    # And multipart steps (#1253).
    validate_chore_steps(
        msg.get("steps"),
        task_type=msg.get("task_type", "standard"),
        has_times=bool(msg.get("times")),
    )
    one_off_date = _one_off_date(msg)
    chore = await coordinator.async_add_chore(
        name=msg["name"].strip(),
        points=msg.get("points", 10),
        description=msg.get("description", ""),
        assigned_to=list(msg.get("assigned_to", []) or []),
        requires_approval=msg.get("requires_approval", True),
        time_category=msg.get("time_category", "anytime"),
        claim_allowance_minutes=msg.get("claim_allowance_minutes", 0),
        daily_limit=msg.get("daily_limit", 1),
        completion_sound=msg.get("completion_sound", "coin"),
        schedule_mode=msg.get("schedule_mode", "specific_days"),
        created_date=one_off_date or "",
    )
    extra_fields = (set(msg.keys()) & _CHORE_EDITABLE_FIELDS) - {
        "name",
        "points",
        "description",
        "assigned_to",
        "requires_approval",
        "time_category",
        "claim_allowance_minutes",
        "daily_limit",
        "completion_sound",
        "schedule_mode",
    }
    if extra_fields:
        for f in extra_fields:
            if f == "bonus_subtasks":
                setattr(chore, f, [BonusSubTask.from_dict(b) for b in (msg[f] or [])])
            else:
                setattr(chore, f, msg[f] if not isinstance(msg[f], list) else list(msg[f]))
        await coordinator.async_update_chore(chore)
    await _maybe_apply_manual_start(coordinator, chore.id, msg.get("manual_start_child_id"))
    connection.send_result(msg["id"], {"id": chore.id})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_UPDATE_CHORE,
        vol.Required("chore_id"): str,
        vol.Optional("manual_start_child_id"): vol.Any(str, None),
        **_chore_payload_schema(require_name=False),
    }
)
@websocket_api.async_response
@_chore_manager
async def _ws_update_chore(hass, connection, msg, coordinator):
    existing = coordinator.storage.get_chore(msg["chore_id"])
    if not existing:
        send_translated_error(connection, msg["id"], "not_found", "chore_not_found", chore_id=msg["chore_id"])
        return
    # Set times are checked against the chore as it will be, before anything
    # is written onto the stored record, so a refused edit changes nothing.
    new_times = None
    if "times" in msg:
        new_times = validate_chore_times(
            msg["times"],
            existing=list(getattr(existing, "times", None) or []),
            task_type=msg.get("task_type", getattr(existing, "task_type", "standard")),
            open_ended=bool(msg.get("open_ended", getattr(existing, "open_ended", False))),
            quantity_unit=msg.get("quantity_unit", getattr(existing, "quantity_unit", "")),
            team_size=msg.get("team_size", getattr(existing, "team_size", 0)),
        )
    elif getattr(existing, "times", None):
        validate_chore_times(
            [t.to_dict() for t in existing.times],
            task_type=msg.get("task_type", getattr(existing, "task_type", "standard")),
            open_ended=bool(msg.get("open_ended", getattr(existing, "open_ended", False))),
            quantity_unit=msg.get("quantity_unit", getattr(existing, "quantity_unit", "")),
            team_size=msg.get("team_size", getattr(existing, "team_size", 0)),
        )
    # Worked out from the chore as it was, before the loop below changes it.
    one_off_date = _one_off_date(msg, existing)
    moved_one_off = (
        one_off_date is not None
        and getattr(existing, "schedule_mode", "") == "one_shot"
        and one_off_date != (getattr(existing, "created_date", "") or "")
    )
    for field in _CHORE_EDITABLE_FIELDS:
        if field in msg:
            value = msg[field]
            if field == "times":
                value = new_times or []
            elif field == "bonus_subtasks":
                value = [BonusSubTask.from_dict(b) for b in (value or [])]
            elif isinstance(value, list):
                value = list(value)
            elif field == "name":
                value = value.strip()
            setattr(existing, field, value)
    if one_off_date is not None:
        existing.created_date = one_off_date
    if moved_one_off:
        # A one-off moved to another day is a fresh run on that day: an
        # expired or finished one-off would otherwise stay switched off, or
        # stay done for the children who did it last time.
        existing.enabled = True
        existing.disabled_for = []
    await coordinator.async_update_chore(existing)
    await _maybe_apply_manual_start(coordinator, existing.id, msg.get("manual_start_child_id"))
    connection.send_result(msg["id"], {"id": existing.id})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_REMOVE_CHORE,
        vol.Required("chore_id"): str,
    }
)
@websocket_api.async_response
@_chore_manager
async def _ws_remove_chore(hass, connection, msg, coordinator):
    if not coordinator.storage.get_chore(msg["chore_id"]):
        send_translated_error(connection, msg["id"], "not_found", "chore_not_found", chore_id=msg["chore_id"])
        return
    await coordinator.async_remove_chore(msg["chore_id"])
    connection.send_result(msg["id"], {"id": msg["chore_id"]})


# ---------------------------------------------------------------------------
# Insight reports (#679)
# ---------------------------------------------------------------------------


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_REPORT_FAIRNESS,
        vol.Optional("days"): vol.All(int, vol.Range(min=1, max=90)),
        # Adds the week-ahead load and its suggested moves; off unless asked.
        vol.Optional("suggestions"): bool,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_report_fairness(hass, connection, msg, coordinator):
    connection.send_result(
        msg["id"],
        coordinator.fairness_report(msg.get("days"), suggestions=bool(msg.get("suggestions", False))),
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_REPORT_FRICTION,
        vol.Optional("days"): vol.All(int, vol.Range(min=1, max=90)),
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_report_friction(hass, connection, msg, coordinator):
    connection.send_result(msg["id"], coordinator.friction_report(msg.get("days")))


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_REPORT_PROJECTION,
        vol.Optional("days"): vol.All(int, vol.Range(min=1, max=28)),
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_report_projection(hass, connection, msg, coordinator):
    connection.send_result(msg["id"], coordinator.projection_report(msg.get("days")))


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_TEMPLATES_EXPORT,
        vol.Optional("template_ids"): [str],
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_templates_export(hass, connection, msg, coordinator):
    connection.send_result(msg["id"], coordinator.export_templates(msg.get("template_ids")))


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_TEMPLATES_IMPORT,
        vol.Required("pack"): dict,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_templates_import(hass, connection, msg, coordinator):
    try:
        result = await coordinator.async_import_pack(msg["pack"])
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_format", str(err), **error_translation(err))
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_PRINT_CHART,
        vol.Optional("orientation", default="portrait"): vol.In(["portrait", "landscape"]),
        vol.Optional("week_start"): str,
        vol.Optional("title"): vol.All(str, vol.Length(max=80)),
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_print_chart(hass, connection, msg, coordinator):
    from datetime import date as _date
    from datetime import timedelta as _timedelta

    from homeassistant.util import dt as dt_util

    from . import notify_strings, printable

    raw = msg.get("week_start", "")
    try:
        anchor = _date.fromisoformat(raw) if raw else dt_util.as_local(dt_util.now()).date()
    except (TypeError, ValueError):
        send_translated_error(connection, msg["id"], "invalid_format", "print_chart_bad_week_start")
        return

    data = coordinator.storage.data
    start = printable.week_start(anchor)
    end = start + _timedelta(days=6)
    points_name = coordinator.storage.get_points_name()
    # The page is in HA's language, like the push notifications.
    await notify_strings.async_load(hass)

    def _day_month(day) -> str:
        return f"{day.day} {notify_strings.text(hass, f'month_short_{day.month}')}"

    html = printable.build_chart(
        children=list(data.get("children", [])),
        chores=list(data.get("chores", [])),
        start=start,
        orientation=msg.get("orientation", "portrait"),
        title=msg.get("title") or "This week",
        points_name=points_name,
        day_names=[notify_strings.text(hass, f"weekday_short_{i}") for i in range(1, 8)],
        week_label=notify_strings.render(
            hass, "period_range", {"start": _day_month(start), "end": f"{_day_month(end)} {end.year}"}
        ),
        empty_text=notify_strings.text(hass, "print_chart_empty"),
        footer_text=notify_strings.render(hass, "print_chart_footer", {"points_name": points_name}),
        lang=notify_strings._language(hass),
    )
    connection.send_result(msg["id"], {"html": html})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_REPORT_QUALITY,
        vol.Optional("days"): vol.All(int, vol.Range(min=1, max=90)),
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_report_quality(hass, connection, msg, coordinator):
    connection.send_result(msg["id"], coordinator.quality_report(msg.get("days")))


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_REPORT_MOODS,
        vol.Optional("days"): vol.All(vol.Coerce(int), vol.Range(min=1, max=90)),
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_report_moods(hass, connection, msg, coordinator):
    connection.send_result(msg["id"], coordinator.mood_report(msg.get("days", 14)))


@websocket_api.websocket_command({vol.Required("type"): WS_REPORT_HEALTH})
@websocket_api.async_response
@_admin_only
async def _ws_report_health(hass, connection, msg, coordinator):
    connection.send_result(msg["id"], coordinator.health_report())


@websocket_api.websocket_command({vol.Required("type"): WS_FEEDBACK_INFO})
@websocket_api.async_response
@_admin_only
async def _ws_feedback_info(hass, connection, msg, coordinator):
    # Imported here: feedback.py needs homeassistant.loader, which nothing
    # else on this module's import path does.
    from .feedback import async_feedback_info

    connection.send_result(msg["id"], await async_feedback_info(hass, coordinator))


# ---------------------------------------------------------------------------
# Scheduled config changes (#675)
# ---------------------------------------------------------------------------


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_SCHEDULED_LIST,
        vol.Optional("chore_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_scheduled_list(hass, connection, msg, coordinator):
    changes = coordinator.get_scheduled_changes(msg.get("chore_id", ""))
    connection.send_result(msg["id"], {"changes": [c.to_dict() for c in changes]})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_SCHEDULED_ADD,
        vol.Required("chore_id"): str,
        vol.Required("apply_on"): str,
        vol.Required("changes"): dict,
        vol.Optional("note", default=""): vol.All(str, vol.Length(max=200)),
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_scheduled_add(hass, connection, msg, coordinator):
    try:
        change = await coordinator.async_add_scheduled_change(
            chore_id=msg["chore_id"],
            apply_on=msg["apply_on"],
            changes=msg["changes"],
            note=msg.get("note", ""),
        )
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_format", str(err), **error_translation(err))
        return
    connection.send_result(msg["id"], {"id": change.id})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_SCHEDULED_REMOVE,
        vol.Required("change_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_scheduled_remove(hass, connection, msg, coordinator):
    try:
        await coordinator.async_remove_scheduled_change(msg["change_id"])
    except ValueError as err:
        connection.send_error(msg["id"], "not_found", str(err), **error_translation(err))
        return
    connection.send_result(msg["id"], {"success": True})


# ---------------------------------------------------------------------------
# Rewards
# ---------------------------------------------------------------------------


_REWARD_FIELDS = {
    "name",
    "cost",
    "description",
    "icon",
    "assigned_to",
    "is_jackpot",
    "pool_enabled",
    "quantity",
    "expires_at",
    "restock_enabled",
    "restock_amount",
    "restock_period",
    "unlock_entity",
    "unlock_minutes",
    "time_lock_enabled",
    "available_days",
    "available_from",
    "available_until",
    "streak_freeze",
    "screen_minutes",
    "limit_count",
    "limit_period",
    "image_url",
    "mystery_box",
    "mystery_prizes",
    "mystery_show_odds",
    "mystery_no_repeats",
    "match_pct",
    "match_points",
}


def _mystery_fields(msg, existing=None):
    """The mystery box fields of a reward save, checked; raises ValueError.

    Returns only the fields the message carries. A reward that is (or is
    being made) a mystery box must end up with a valid prize list; one that
    is not keeps whatever prizes it had, unchecked and unused. A save that
    touches neither the switch nor the list is not checked at all.
    """
    out = {key: msg[key] for key in ("mystery_box", "mystery_show_odds", "mystery_no_repeats") if key in msg}
    if "mystery_box" not in msg and "mystery_prizes" not in msg:
        return out
    is_box = msg.get("mystery_box", bool(existing and existing.mystery_box))
    if is_box:
        out["mystery_prizes"] = validate_prizes(
            msg["mystery_prizes"] if "mystery_prizes" in msg else (existing.mystery_prizes if existing else [])
        )
    elif "mystery_prizes" in msg:
        out["mystery_prizes"] = load_prizes(msg["mystery_prizes"])
    return out


def _reward_match_must_fit(name: str, is_jackpot: bool, pool_enabled: bool) -> None:
    """Raise unless a reward of this kind can carry a parent match."""
    if is_jackpot:
        raise TaskMateError("reward_match_not_jackpot", name=name)
    if not pool_enabled:
        raise TaskMateError("reward_match_needs_pool", name=name)


def _reward_payload_schema(*, require_name: bool):
    name_field = vol.Required("name") if require_name else vol.Optional("name")
    cost_field = vol.Required("cost") if require_name else vol.Optional("cost")
    return {
        name_field: vol.All(str, vol.Length(min=1, max=200)),
        cost_field: vol.All(int, vol.Range(min=0)),
        vol.Optional("description"): str,
        vol.Optional("icon"): str,
        vol.Optional("assigned_to"): [str],
        vol.Optional("is_jackpot"): bool,
        vol.Optional("pool_enabled"): bool,
        vol.Optional("quantity"): vol.Any(None, vol.All(int, vol.Range(min=0))),
        vol.Optional("expires_at"): vol.Any(None, str),
        vol.Optional("restock_enabled"): bool,
        vol.Optional("restock_amount"): vol.All(int, vol.Range(min=0, max=10000)),
        vol.Optional("restock_period"): vol.In(["daily", "weekly", "monthly"]),
        vol.Optional("unlock_entity"): str,
        vol.Optional("unlock_minutes"): vol.All(int, vol.Range(min=0, max=1440)),
        vol.Optional("time_lock_enabled"): bool,
        vol.Optional("available_days"): [vol.All(int, vol.Range(min=0, max=6))],
        vol.Optional("available_from"): _validate_hhmm_or_empty,
        vol.Optional("available_until"): _validate_hhmm_or_empty,
        vol.Optional("streak_freeze"): bool,
        vol.Optional("screen_minutes"): vol.All(vol.Coerce(int), vol.Range(min=0, max=SCREEN_TIME_MAX_REWARD)),
        vol.Optional("limit_count"): vol.All(vol.Coerce(int), vol.Range(min=0, max=REWARD_LIMIT_MAX)),
        vol.Optional("limit_period"): vol.In(REWARD_LIMIT_PERIODS),
        vol.Optional("image_url"): _image_url_or_blank,
        # Mystery box: the prize list is checked in _mystery_fields so the
        # refusal can name the real reason.
        vol.Optional("mystery_box"): bool,
        vol.Optional("mystery_prizes"): vol.All([dict], vol.Length(max=50)),
        vol.Optional("mystery_show_odds"): bool,
        vol.Optional("mystery_no_repeats"): bool,
        # Parent match on a savings jar: both 0 (or absent) means none.
        vol.Optional("match_pct"): vol.All(vol.Coerce(int), vol.Range(min=0, max=MATCH_PCT_MAX)),
        vol.Optional("match_points"): vol.All(vol.Coerce(int), vol.Range(min=0, max=MATCH_POINTS_MAX)),
    }


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_ADD_REWARD,
        **_reward_payload_schema(require_name=True),
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_add_reward(hass, connection, msg, coordinator):
    # Timed unlock (#678): refuse an entity that isn't on the parent's
    # allowlist, at save time, with a message the panel can show.
    try:
        unlock_entity, unlock_minutes = coordinator.validate_unlock(
            msg.get("unlock_entity", ""),
            msg.get("unlock_minutes", 0),
        )
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_format", str(err), **error_translation(err))
        return
    try:
        mystery = _mystery_fields(msg)
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_format", str(err), **error_translation(err))
        return

    # Parent match: refused here, with the reason, rather than dropped by the
    # model. It only exists on a child's own savings jar.
    match_pct = msg.get("match_pct", 0)
    match_points = msg.get("match_points", 0)
    if match_pct or match_points:
        _reward_match_must_fit(msg["name"].strip(), msg.get("is_jackpot", False), msg.get("pool_enabled", False))
        coordinator.validate_match(msg["name"].strip(), msg["cost"], match_pct, match_points)

    # coordinator.async_add_reward accepts a subset; build a Reward dataclass
    # to populate every editable field uniformly.
    reward = Reward(
        name=msg["name"].strip(),
        cost=msg["cost"],
        description=msg.get("description", ""),
        icon=msg.get("icon", "mdi:gift"),
        assigned_to=list(msg.get("assigned_to", []) or []),
        is_jackpot=msg.get("is_jackpot", False),
        pool_enabled=msg.get("pool_enabled", False),
        quantity=msg.get("quantity"),
        expires_at=msg.get("expires_at") or None,
        restock_enabled=msg.get("restock_enabled", False),
        restock_amount=msg.get("restock_amount", 0),
        restock_period=msg.get("restock_period", "weekly"),
        unlock_entity=unlock_entity,
        unlock_minutes=unlock_minutes,
        time_lock_enabled=msg.get("time_lock_enabled", False),
        available_days=sorted(set(msg.get("available_days", []) or [])),
        available_from=msg.get("available_from", "") or "",
        available_until=msg.get("available_until", "") or "",
        streak_freeze=msg.get("streak_freeze", False),
        screen_minutes=msg.get("screen_minutes", 0),
        limit_count=msg.get("limit_count", 0),
        limit_period=msg.get("limit_period", "week"),
        image_url=msg.get("image_url", "") or "",
        match_pct=match_pct,
        match_points=match_points,
        **mystery,
    )
    coordinator.storage.add_reward(reward)
    await coordinator.storage.async_save()
    await coordinator.async_refresh()
    connection.send_result(msg["id"], {"id": reward.id})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_UPDATE_REWARD,
        vol.Required("reward_id"): str,
        **_reward_payload_schema(require_name=False),
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_update_reward(hass, connection, msg, coordinator):
    existing = coordinator.storage.get_reward(msg["reward_id"])
    if not existing:
        send_translated_error(connection, msg["id"], "not_found", "reward_not_found", reward_id=msg["reward_id"])
        return
    if "unlock_entity" in msg or "unlock_minutes" in msg:
        try:
            coordinator.validate_unlock(
                msg.get("unlock_entity", existing.unlock_entity),
                msg.get("unlock_minutes", existing.unlock_minutes),
            )
        except ValueError as err:
            connection.send_error(msg["id"], "invalid_format", str(err), **error_translation(err))
            return
    try:
        mystery = _mystery_fields(msg, existing)
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_format", str(err), **error_translation(err))
        return
    msg = {**msg, **mystery}
    # Parent match: asking for one on a reward that can't carry it is refused
    # with the reason. (An edit that only turns the jar off, or into a
    # jackpot, drops a match it already had without a fuss.)
    if msg.get("match_pct") or msg.get("match_points"):
        _reward_match_must_fit(
            msg.get("name", existing.name),
            msg.get("is_jackpot", existing.is_jackpot),
            msg.get("pool_enabled", existing.pool_enabled),
        )
    for field in _REWARD_FIELDS:
        if field in msg:
            value = msg[field]
            if field == "name" and value:
                value = value.strip()
            if field == "expires_at":
                value = value or None
            if field == "available_days":
                value = sorted(set(value or []))
            if isinstance(value, list):
                value = list(value)
            setattr(existing, field, value)
    await coordinator.async_update_reward(existing)
    connection.send_result(msg["id"], {"id": existing.id})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_REMOVE_REWARD,
        vol.Required("reward_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_remove_reward(hass, connection, msg, coordinator):
    if not coordinator.storage.get_reward(msg["reward_id"]):
        send_translated_error(connection, msg["id"], "not_found", "reward_not_found", reward_id=msg["reward_id"])
        return
    await coordinator.async_remove_reward(msg["reward_id"])
    connection.send_result(msg["id"], {"id": msg["reward_id"]})


# ---------------------------------------------------------------------------
# Quests (chore chains)
# ---------------------------------------------------------------------------


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_CREATE_QUEST,
        vol.Required("name"): vol.All(str, vol.Length(min=1, max=200)),
        vol.Optional("description", default=""): str,
        vol.Optional("icon", default="mdi:map-marker-path"): str,
        vol.Required("steps"): vol.All([str], vol.Length(min=1)),
        vol.Optional("bonus_points", default=25): vol.All(int, vol.Range(min=0, max=1000000)),
        vol.Optional("assigned_to", default=[]): [str],
        vol.Optional("repeatable", default=False): bool,
        vol.Optional("active", default=True): bool,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_create_quest(hass, connection, msg, coordinator):
    quest_id = await coordinator.async_create_quest(
        name=msg["name"].strip(),
        description=msg.get("description", ""),
        icon=msg.get("icon", "mdi:map-marker-path"),
        steps=list(msg["steps"]),
        bonus_points=msg.get("bonus_points", 25),
        assigned_to=list(msg.get("assigned_to", []) or []),
        repeatable=msg.get("repeatable", False),
        active=msg.get("active", True),
    )
    connection.send_result(msg["id"], {"id": quest_id})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_UPDATE_QUEST,
        vol.Required("quest_id"): str,
        vol.Optional("name"): vol.All(str, vol.Length(min=1, max=200)),
        vol.Optional("description"): str,
        vol.Optional("icon"): str,
        vol.Optional("steps"): vol.All([str], vol.Length(min=1)),
        vol.Optional("bonus_points"): vol.All(int, vol.Range(min=0, max=1000000)),
        vol.Optional("assigned_to"): [str],
        vol.Optional("repeatable"): bool,
        vol.Optional("active"): bool,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_update_quest(hass, connection, msg, coordinator):
    fields = {k: v for k, v in msg.items() if k not in ("id", "type", "quest_id")}
    if "name" in fields and fields["name"]:
        fields["name"] = fields["name"].strip()
    try:
        await coordinator.async_update_quest(msg["quest_id"], **fields)
    except ValueError as err:
        connection.send_error(msg["id"], "not_found", str(err), **error_translation(err))
        return
    connection.send_result(msg["id"], {"id": msg["quest_id"]})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_DELETE_QUEST,
        vol.Required("quest_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_delete_quest(hass, connection, msg, coordinator):
    try:
        await coordinator.async_delete_quest(msg["quest_id"])
    except ValueError as err:
        connection.send_error(msg["id"], "not_found", str(err), **error_translation(err))
        return
    connection.send_result(msg["id"], {"id": msg["quest_id"]})


# ---------------------------------------------------------------------------
# Avatar unlockables
# ---------------------------------------------------------------------------


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_UPDATE_AVATAR_CATALOG,
        vol.Required("catalog"): [
            {
                vol.Optional("id"): str,
                vol.Optional("label"): str,
                vol.Required("icon"): str,
                vol.Optional("unlock_type"): vol.In(["free", "level", "points", "streak"]),
                vol.Optional("unlock_value"): vol.All(vol.Coerce(int), vol.Range(min=0, max=1000000)),
            }
        ],
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_update_avatar_catalog(hass, connection, msg, coordinator):
    await coordinator.async_update_avatar_catalog(list(msg["catalog"]))
    connection.send_result(msg["id"], {"count": len(msg["catalog"])})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_SET_CHILD_AVATAR,
        vol.Required("child_id"): str,
        vol.Required("icon"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_set_child_avatar(hass, connection, msg, coordinator):
    # Admin (panel) may set any catalogue avatar; unlock gate is for children.
    try:
        await coordinator.async_set_avatar(msg["child_id"], msg["icon"], enforce_unlock=False)
    except ValueError as err:
        connection.send_error(msg["id"], "invalid", str(err), **error_translation(err))
        return
    connection.send_result(msg["id"], {"id": msg["child_id"]})


# ---------------------------------------------------------------------------
# Bounty board (#931)
# ---------------------------------------------------------------------------

_BOUNTY_EDITABLE = {
    vol.Optional("description"): vol.All(str, vol.Length(max=BOUNTY_DESCRIPTION_MAX_LENGTH)),
    vol.Optional("icon"): str,
    # ISO date-time, or null / "" for no expiry.
    vol.Optional("expires_at"): vol.Any(None, str),
    vol.Optional("eligible_child_ids"): [str],
    vol.Optional("claim_hours"): vol.All(int, vol.Range(min=1, max=BOUNTY_CLAIM_HOURS_MAX)),
    vol.Optional("require_photo"): bool,
    vol.Optional("notify_children"): bool,
}
_BOUNTY_FIELDS = (
    "title",
    "points",
    "description",
    "icon",
    "expires_at",
    "eligible_child_ids",
    "claim_hours",
    "require_photo",
    "notify_children",
)


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_BOUNTY_POST,
        vol.Required("title"): vol.All(str, vol.Length(min=1, max=BOUNTY_TITLE_MAX_LENGTH)),
        vol.Required("points"): vol.All(int, vol.Range(min=1, max=BOUNTY_POINTS_MAX)),
        **_BOUNTY_EDITABLE,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_bounty_post(hass, connection, msg, coordinator):
    extra = {k: msg[k] for k in _BOUNTY_FIELDS if k in msg and k not in ("title", "points")}
    extra.setdefault("claim_hours", BOUNTY_CLAIM_HOURS_DEFAULT)
    bounty = await coordinator.async_post_bounty(msg["title"], msg["points"], **extra)
    connection.send_result(msg["id"], {"id": bounty.id})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_BOUNTY_UPDATE,
        vol.Required("bounty_id"): str,
        vol.Optional("title"): vol.All(str, vol.Length(min=1, max=BOUNTY_TITLE_MAX_LENGTH)),
        vol.Optional("points"): vol.All(int, vol.Range(min=1, max=BOUNTY_POINTS_MAX)),
        **_BOUNTY_EDITABLE,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_bounty_update(hass, connection, msg, coordinator):
    changes = {k: msg[k] for k in _BOUNTY_FIELDS if k in msg}
    bounty = await coordinator.async_update_bounty(msg["bounty_id"], **changes)
    connection.send_result(msg["id"], {"id": bounty.id})


@websocket_api.websocket_command({vol.Required("type"): WS_BOUNTY_REMOVE, vol.Required("bounty_id"): str})
@websocket_api.async_response
@_admin_only
async def _ws_bounty_remove(hass, connection, msg, coordinator):
    await coordinator.async_remove_bounty(msg["bounty_id"])
    connection.send_result(msg["id"], {"id": msg["bounty_id"]})


@websocket_api.websocket_command({vol.Required("type"): WS_BOUNTY_RELEASE, vol.Required("bounty_id"): str})
@websocket_api.async_response
@_admin_only
async def _ws_bounty_release(hass, connection, msg, coordinator):
    await coordinator.async_release_bounty(msg["bounty_id"])
    connection.send_result(msg["id"], {"id": msg["bounty_id"]})


# ---------------------------------------------------------------------------
# Challenges (daily / weekly)
# ---------------------------------------------------------------------------


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_CREATE_CHALLENGE,
        vol.Required("name"): vol.All(str, vol.Length(min=1, max=200)),
        vol.Optional("description", default=""): str,
        vol.Optional("icon", default="mdi:trophy-outline"): str,
        vol.Optional("scope", default="daily"): vol.In(["daily", "weekly"]),
        vol.Optional("metric", default="chores"): vol.In(["chores", "points"]),
        vol.Required("target"): vol.All(int, vol.Range(min=1, max=1000000)),
        vol.Optional("bonus_points", default=15): vol.All(int, vol.Range(min=0, max=1000000)),
        vol.Optional("assigned_to", default=[]): [str],
        vol.Optional("active", default=True): bool,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_create_challenge(hass, connection, msg, coordinator):
    challenge_id = await coordinator.async_create_challenge(
        name=msg["name"].strip(),
        description=msg.get("description", ""),
        icon=msg.get("icon", "mdi:trophy-outline"),
        scope=msg.get("scope", "daily"),
        metric=msg.get("metric", "chores"),
        target=msg["target"],
        bonus_points=msg.get("bonus_points", 15),
        assigned_to=list(msg.get("assigned_to", []) or []),
        active=msg.get("active", True),
    )
    connection.send_result(msg["id"], {"id": challenge_id})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_UPDATE_CHALLENGE,
        vol.Required("challenge_id"): str,
        vol.Optional("name"): vol.All(str, vol.Length(min=1, max=200)),
        vol.Optional("description"): str,
        vol.Optional("icon"): str,
        vol.Optional("scope"): vol.In(["daily", "weekly"]),
        vol.Optional("metric"): vol.In(["chores", "points"]),
        vol.Optional("target"): vol.All(int, vol.Range(min=1, max=1000000)),
        vol.Optional("bonus_points"): vol.All(int, vol.Range(min=0, max=1000000)),
        vol.Optional("assigned_to"): [str],
        vol.Optional("active"): bool,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_update_challenge(hass, connection, msg, coordinator):
    fields = {k: v for k, v in msg.items() if k not in ("id", "type", "challenge_id")}
    if "name" in fields and fields["name"]:
        fields["name"] = fields["name"].strip()
    try:
        await coordinator.async_update_challenge(msg["challenge_id"], **fields)
    except ValueError as err:
        connection.send_error(msg["id"], "not_found", str(err), **error_translation(err))
        return
    connection.send_result(msg["id"], {"id": msg["challenge_id"]})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_DELETE_CHALLENGE,
        vol.Required("challenge_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_delete_challenge(hass, connection, msg, coordinator):
    try:
        await coordinator.async_delete_challenge(msg["challenge_id"])
    except ValueError as err:
        connection.send_error(msg["id"], "not_found", str(err), **error_translation(err))
        return
    connection.send_result(msg["id"], {"id": msg["challenge_id"]})


# ---------------------------------------------------------------------------
# Penalties
# ---------------------------------------------------------------------------

# Make it right: the chore that earns a penalty back, how much, and how long for.
# Warning first: a warning before the points go, reset daily or weekly.
_REDEMPTION_FIELDS = ("redemption_chore_id", "redemption_percent", "redemption_days", "warn_first", "warning_reset")
_REDEMPTION_SCHEMA = {
    vol.Optional("redemption_chore_id"): str,
    vol.Optional("redemption_percent"): vol.All(vol.Coerce(int), vol.Range(min=1, max=100)),
    vol.Optional("redemption_days"): vol.All(vol.Coerce(int), vol.Range(min=1, max=7)),
    vol.Optional("warn_first"): bool,
    vol.Optional("warning_reset"): vol.In(("daily", "weekly")),
}


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_ADD_PENALTY,
        vol.Required("name"): vol.All(str, vol.Length(min=1, max=200)),
        vol.Required("points"): vol.All(int, vol.Range(min=1, max=MAX_POINTS_PER_ACTION)),
        vol.Optional("description", default=""): str,
        vol.Optional("icon", default="mdi:alert-circle-outline"): str,
        vol.Optional("assigned_to", default=[]): [str],
        **_REDEMPTION_SCHEMA,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_add_penalty(hass, connection, msg, coordinator):
    pen = await coordinator.async_add_penalty(
        name=msg["name"].strip(),
        points=msg["points"],
        description=msg.get("description", ""),
        icon=msg.get("icon", "mdi:alert-circle-outline"),
        assigned_to=list(msg.get("assigned_to", []) or []),
    )
    if any(k in msg for k in _REDEMPTION_FIELDS):
        for k in _REDEMPTION_FIELDS:
            if k in msg:
                setattr(pen, k, msg[k])
        await coordinator.async_update_penalty(pen)
    connection.send_result(msg["id"], {"id": pen.id})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_UPDATE_PENALTY,
        vol.Required("penalty_id"): str,
        vol.Optional("name"): vol.All(str, vol.Length(min=1, max=200)),
        vol.Optional("points"): vol.All(int, vol.Range(min=1, max=MAX_POINTS_PER_ACTION)),
        vol.Optional("description"): str,
        vol.Optional("icon"): str,
        vol.Optional("assigned_to"): [str],
        **_REDEMPTION_SCHEMA,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_update_penalty(hass, connection, msg, coordinator):
    existing = coordinator.storage.get_penalty(msg["penalty_id"])
    if not existing:
        send_translated_error(connection, msg["id"], "not_found", "penalty_not_found", penalty_id=msg["penalty_id"])
        return
    for k in ("name", "points", "description", "icon", "assigned_to", *_REDEMPTION_FIELDS):
        if k in msg:
            val = msg[k]
            if k == "name" and val:
                val = val.strip()
            if k == "assigned_to":
                val = list(val)
            setattr(existing, k, val)
    await coordinator.async_update_penalty(existing)
    connection.send_result(msg["id"], {"id": existing.id})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_REMOVE_PENALTY,
        vol.Required("penalty_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_remove_penalty(hass, connection, msg, coordinator):
    if not coordinator.storage.get_penalty(msg["penalty_id"]):
        send_translated_error(connection, msg["id"], "not_found", "penalty_not_found", penalty_id=msg["penalty_id"])
        return
    await coordinator.async_remove_penalty(msg["penalty_id"])
    connection.send_result(msg["id"], {"id": msg["penalty_id"]})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_APPLY_PENALTY,
        vol.Required("penalty_id"): str,
        vol.Required("child_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_apply_penalty(hass, connection, msg, coordinator):
    warned = await coordinator.async_apply_penalty(penalty_id=msg["penalty_id"], child_id=msg["child_id"])
    connection.send_result(
        msg["id"],
        {"penalty_id": msg["penalty_id"], "child_id": msg["child_id"], **({"warning": True} if warned else {})},
    )


# ---------------------------------------------------------------------------
# Bonuses (mirror of penalties)
# ---------------------------------------------------------------------------


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_ADD_BONUS,
        vol.Required("name"): vol.All(str, vol.Length(min=1, max=200)),
        vol.Required("points"): vol.All(int, vol.Range(min=1, max=MAX_POINTS_PER_ACTION)),
        vol.Optional("description", default=""): str,
        vol.Optional("icon", default="mdi:star-circle-outline"): str,
        vol.Optional("assigned_to", default=[]): [str],
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_add_bonus(hass, connection, msg, coordinator):
    b = await coordinator.async_add_bonus(
        name=msg["name"].strip(),
        points=msg["points"],
        description=msg.get("description", ""),
        icon=msg.get("icon", "mdi:star-circle-outline"),
        assigned_to=list(msg.get("assigned_to", []) or []),
    )
    connection.send_result(msg["id"], {"id": b.id})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_UPDATE_BONUS,
        vol.Required("bonus_id"): str,
        vol.Optional("name"): vol.All(str, vol.Length(min=1, max=200)),
        vol.Optional("points"): vol.All(int, vol.Range(min=1, max=MAX_POINTS_PER_ACTION)),
        vol.Optional("description"): str,
        vol.Optional("icon"): str,
        vol.Optional("assigned_to"): [str],
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_update_bonus(hass, connection, msg, coordinator):
    existing = coordinator.storage.get_bonus(msg["bonus_id"])
    if not existing:
        send_translated_error(connection, msg["id"], "not_found", "bonus_not_found", bonus_id=msg["bonus_id"])
        return
    for k in ("name", "points", "description", "icon", "assigned_to"):
        if k in msg:
            val = msg[k]
            if k == "name" and val:
                val = val.strip()
            if k == "assigned_to":
                val = list(val)
            setattr(existing, k, val)
    await coordinator.async_update_bonus(existing)
    connection.send_result(msg["id"], {"id": existing.id})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_REMOVE_BONUS,
        vol.Required("bonus_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_remove_bonus(hass, connection, msg, coordinator):
    if not coordinator.storage.get_bonus(msg["bonus_id"]):
        send_translated_error(connection, msg["id"], "not_found", "bonus_not_found", bonus_id=msg["bonus_id"])
        return
    await coordinator.async_remove_bonus(msg["bonus_id"])
    connection.send_result(msg["id"], {"id": msg["bonus_id"]})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_APPLY_BONUS,
        vol.Required("bonus_id"): str,
        vol.Required("child_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_apply_bonus(hass, connection, msg, coordinator):
    await coordinator.async_apply_bonus(bonus_id=msg["bonus_id"], child_id=msg["child_id"])
    connection.send_result(msg["id"], {"bonus_id": msg["bonus_id"], "child_id": msg["child_id"]})


# ---------------------------------------------------------------------------
# Task groups
# ---------------------------------------------------------------------------


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_ADD_TASK_GROUP,
        vol.Required("name"): vol.All(str, vol.Length(min=1, max=200)),
        vol.Required("policy"): vol.In(["sticky", "spread"]),
        vol.Optional("chore_ids", default=[]): [str],
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_add_task_group(hass, connection, msg, coordinator):
    g = await coordinator.async_add_task_group(
        name=msg["name"].strip(),
        policy=msg["policy"],
        chore_ids=list(msg.get("chore_ids", []) or []),
    )
    connection.send_result(msg["id"], {"id": g.id})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_UPDATE_TASK_GROUP,
        vol.Required("group_id"): str,
        vol.Optional("name"): vol.All(str, vol.Length(min=1, max=200)),
        vol.Optional("policy"): vol.In(["sticky", "spread"]),
        vol.Optional("chore_ids"): [str],
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_update_task_group(hass, connection, msg, coordinator):
    g = await coordinator.async_update_task_group(
        group_id=msg["group_id"],
        name=msg["name"].strip() if "name" in msg else None,
        policy=msg.get("policy"),
        chore_ids=list(msg["chore_ids"]) if "chore_ids" in msg else None,
    )
    connection.send_result(msg["id"], {"id": g.id if g else msg["group_id"]})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_REMOVE_TASK_GROUP,
        vol.Required("group_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_remove_task_group(hass, connection, msg, coordinator):
    if not coordinator.storage.get_task_group(msg["group_id"]):
        send_translated_error(connection, msg["id"], "not_found", "group_not_found", group_id=msg["group_id"])
        return
    await coordinator.async_remove_task_group(msg["group_id"])
    connection.send_result(msg["id"], {"id": msg["group_id"]})


# ---------------------------------------------------------------------------
# Custom completion sounds (#856)
#
# The audio file is uploaded separately to the admin-only HTTP view in
# http_sounds.py, which returns its generated filename. These commands manage
# the registry entry that gives that file a display name and makes it
# selectable. All three are admin-only, matching the upload view.
# ---------------------------------------------------------------------------


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_ADD_CUSTOM_SOUND,
        vol.Required("file"): str,
        vol.Required("name"): vol.All(str, vol.Length(min=1, max=MAX_SOUND_NAME_LEN)),
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_add_custom_sound(hass, connection, msg, coordinator):
    try:
        sound = await coordinator.async_add_custom_sound(msg["file"], msg["name"])
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_sound", str(err), **error_translation(err))
        return
    connection.send_result(msg["id"], {"file": sound.file, "name": sound.name})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_RENAME_CUSTOM_SOUND,
        vol.Required("file"): str,
        vol.Required("name"): vol.All(str, vol.Length(min=1, max=MAX_SOUND_NAME_LEN)),
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_rename_custom_sound(hass, connection, msg, coordinator):
    try:
        sound = await coordinator.async_rename_custom_sound(msg["file"], msg["name"])
    except ValueError as err:
        connection.send_error(msg["id"], "not_found", str(err), **error_translation(err))
        return
    connection.send_result(msg["id"], {"file": sound.file, "name": sound.name})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_REMOVE_CUSTOM_SOUND,
        vol.Required("file"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_remove_custom_sound(hass, connection, msg, coordinator):
    try:
        reset = await coordinator.async_remove_custom_sound(msg["file"])
    except ValueError as err:
        connection.send_error(msg["id"], "not_found", str(err), **error_translation(err))
        return
    connection.send_result(msg["id"], {"file": msg["file"], "chores_reset": reset})


# ---------------------------------------------------------------------------
# Settings — partial update of currency + the "settings" subkey
# ---------------------------------------------------------------------------

# Top-level fields stored at storage._data root
_TOP_LEVEL_SETTINGS = {"points_name", "points_icon"}
# Allowed values for the global default card-design style (per-card design styles).
_ALLOWED_CARD_DESIGNS = {"classic", "playroom", "console", "cleanpro", "accessible", "graphite"}
# Settings stored under storage._data["settings"][key]
_SUBKEY_SETTINGS = {
    CHORE_SORT_SETTING,
    "parents_manage_chores",
    "require_linked_child",
    "chore_undo_seconds",
    "auto_approve_hours",
    AI_SETTING_ENTITY,
    AI_SETTING_AUTO_APPROVE,
    AI_SETTING_DAILY_LIMIT,
    "weekly_goal_enabled",
    "weekly_goal_bonus",
    "reward_fulfilment_enabled",
    "reward_fulfilment_reminder_days",
    "boost_stacking",
    "appeals_enabled",
    "boost_wake_screens",
    "boost_wake_devices",
    "pets_enabled",
    *PET_INT_SETTINGS,
    *PET_BOOL_SETTINGS,
    "history_days",
    # Recaps (#929)
    "recap_frequencies",
    "recap_child_frequencies",
    "recap_notify_children",
    "recap_notify_parents",
    "recap_send_time",
    "recap_retention",
    "recap_compare",
    "streak_reset_mode",
    "card_design",
    "set_times_layout",
    "miss_review_location",
    # Per-child stage (#1262): may a stage change touch chores too.
    STAGE_SCOPE_SETTING,
    # Seasons & events: each season's theme (the card look) and its event
    # pack (the content), all off by default; the first school day for Back
    # to school; and who each pack is for.
    *SEASON_THEME_KEYS.values(),
    *SEASON_PACK_KEYS.values(),
    SEASON_SCHOOL_START_KEY,
    SEASON_PACK_CHILDREN_KEY,
    "weekend_multiplier",
    "birthday_points_multiplier",
    "birthday_chores_off",
    "streak_milestones_enabled",
    "perfect_week_enabled",
    "perfect_week_bonus",
    "streak_milestones",
    "quick_point_amounts",
    "streak_requires_all_chores",
    "perfect_week_requires_all_chores",
    "streak_freeze_max",
    "streak_freeze_earn_every",
    "difficulty_multiplier_easy",
    "difficulty_multiplier_medium",
    "difficulty_multiplier_hard",
    "quality_rating_enabled",
    "quality_rating_multiplier_1",
    "quality_rating_multiplier_2",
    "quality_rating_multiplier_3",
    "unlock_allowlist",
    "screen_time_enabled",
    "points_expiry_enabled",
    "points_expiry_days",
    "points_expiry_warn_days",
    "reward_gifting_enabled",
    "screen_time_warn_minutes",
    "screen_time_stop_at_zero",
    "screen_time_devices",
    "screen_time_allowance_school",
    "screen_time_allowance_weekend",
    "screen_time_allowance_unused",
    "screen_time_jar_enabled",
    "screen_time_jar_cap",
    "screen_time_jar_open_day",
    "screen_time_jar_open_time",
    "shopping_jobs_enabled",
    "shopping_jobs_entity",
    "shopping_jobs_tag",
    "shopping_jobs_points",
    "shopping_jobs_children",
    "shopping_jobs_mode",
    "bin_day_enabled",
    "bin_day_calendars",
    "bin_day_put_out_time",
    "bin_day_children",
    "bin_day_mode",
    "bin_day_points",
    "bin_day_bring_in",
    "bin_day_bring_in_time",
    # Green bonus: the family-wide "green now" source ("" = feature off).
    GREEN_SOURCE_ENTITY_KEY,
    GREEN_SOURCE_DIRECTION_KEY,
    GREEN_SOURCE_THRESHOLD_KEY,
    "sibling_check_enabled",
    "sibling_check_pairs",
    "sibling_check_bonus",
    "chore_reminders_enabled",
    "chore_reminders_earliest",
    "chore_reminders_latest",
    "parent_routing",
    "read_aloud_media_player",
    "read_aloud_tts_entity",
    "read_aloud_template",
    "read_aloud_one_template",
    "read_aloud_done_template",
    "read_aloud_joiner",
    # Around the house: light and speaker celebrations.
    HOUSE_SETTING,
    # Kid onboarding tour
    "tour_enabled",
    "tour_auto_read",
    "roulette_enabled",
    "roulette_multiplier",
    "roulette_daily_spins",
    # Combo chain: off by default.
    COMBO_ENABLED_SETTING,
    *COMBO_INT_SETTINGS,
    "surprise_bonus_enabled",
    "surprise_bonus_chance",
    "surprise_bonus_min",
    "surprise_bonus_max",
    # Surprise inspections (#981)
    "inspections_enabled",
    "inspection_bonus",
    "inspection_window",
    "inspection_bedtime",
    "inspection_fail_mode",
    "inspection_tell_child",
    "inspection_pick_enabled",
    "inspection_pick_time",
    "inspection_pick_chance",
    "inspection_pick_children",
    "points_decay_enabled",
    "points_decay_period",
    "points_decay_percent",
    "level_xp_step",
    "spend_cap_enabled",
    "spend_cap_period",
    "spend_cap_amount",
    "interest_enabled",
    "interest_period",
    "interest_percent",
    # Points loans
    "loans_enabled",
    "loan_max",
    "loan_repay_percent",
    # Give jar: off until a parent switches it on.
    "give_jar_enabled",
    "give_jar_match_percent",
    "celebration_notify",
    "celebration_notify_min_tier",
    "allow_negative_balance",
    "allowance_enabled",
    "allowance_rate",
    "allowance_currency",
    "money_ledger_enabled",
    "family_goal_enabled",
    "family_goal_name",
    "family_goal_target",
    "family_goal_reward",
    "family_goal_include_adults",
    # Family style (#1260): the switches a style covers that had none before,
    # and whether a switched-off feature also leaves the admin panel.
    # family_style itself is only set by taskmate/apply_family_style.
    "leaderboard_enabled",
    "penalties_enabled",
    "raffles_enabled",
    # Sibling duels: off by default.
    "duels_enabled",
    "duel_max_stake",
    "duel_parent_approval",
    "style_hide_scope",
    "notify_service",
    "calendar_projection_days",
    "skip_confirmation_enabled",
    "vacation_calendar",
    SCHOOL_CALENDAR_KEY,
    "time_morning_start",
    "time_morning_end",
    "time_afternoon_start",
    "time_afternoon_end",
    "time_evening_start",
    "time_evening_end",
    "time_night_start",
    "time_night_end",
}


def _slugify_period_id(label: str, taken: set[str]) -> str:
    """Derive a stable, unique slug id from a period label."""
    base = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_") or "period"
    if base == "anytime":
        base = "period"
    slug = base
    n = 2
    while slug in taken:
        slug = f"{base}_{n}"
        n += 1
    return slug


def _validate_time_periods(raw: list, coordinator) -> tuple[list[dict] | None, TaskMateError | None]:
    """Normalize and validate a time_periods payload.

    Returns (periods, None) on success or (None, error) on failure, the error
    a translated ``TaskMateError`` (``str(error)`` is the English message).
    Enforces: HH:MM times, start < end, non-empty labels for custom periods,
    unique ids, non-overlapping when sorted by start, and block-on-delete for
    periods still referenced by chores.
    """
    if not isinstance(raw, list) or not raw:
        return None, TaskMateError("time_periods_empty")
    if len(raw) > MAX_TIME_PERIODS:
        return None, TaskMateError("time_periods_too_many", max=MAX_TIME_PERIODS)

    builtin_ids = {p["id"] for p in DEFAULT_TIME_PERIODS}
    time_re = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
    periods: list[dict] = []
    ids: set[str] = {"anytime"}

    for entry in raw:
        if not isinstance(entry, dict):
            return None, TaskMateError("time_periods_not_object")
        label = str(entry.get("label") or "").strip()[:60]
        pid = str(entry.get("id") or "").strip()
        if pid and pid != "anytime" and pid in ids:
            return None, TaskMateError("time_periods_duplicate_id", period_id=pid)
        if not pid or pid == "anytime":
            pid = _slugify_period_id(label, ids)
        if not label and pid not in builtin_ids:
            return None, TaskMateError("time_periods_needs_name")
        start = str(entry.get("start") or "")
        end = str(entry.get("end") or "")
        if not time_re.match(start) or not time_re.match(end):
            return None, TaskMateError("time_periods_invalid_time", name=label or pid)
        if start >= end:
            return None, TaskMateError("time_periods_start_after_end", name=label or pid)
        ids.add(pid)
        periods.append(
            {
                "id": pid,
                "label": label,
                "start": start,
                "end": end,
                "icon": str(entry.get("icon") or "").strip()[:120] or TIME_CATEGORY_ICONS.get(pid, "mdi:clock-outline"),
            }
        )

    periods.sort(key=lambda p: p["start"])
    for prev, cur in zip(periods, periods[1:], strict=False):
        if cur["start"] < prev["end"]:
            return None, TaskMateError(
                "time_periods_overlap",
                name=cur["label"] or cur["id"],
                other=prev["label"] or prev["id"],
            )

    removed = {p["id"] for p in coordinator.get_time_periods()} - {p["id"] for p in periods}
    if removed:
        in_use = sorted(
            {chore.name or chore.id for chore in coordinator.storage.get_chores() if chore.time_category in removed}
        )
        if in_use:
            return None, TaskMateError(
                "time_periods_in_use",
                chores=", ".join(in_use[:10]) + ("…" if len(in_use) > 10 else ""),
            )

    return periods, None


MAX_VACATION_PERIODS: Final = 50


def _school_calendar(value):
    """A ``calendar.*`` entity id, or blank for none."""
    text = str(value or "").strip()
    if text and not (text.startswith("calendar.") and len(text) <= 255):
        raise vol.Invalid("school_calendar must be a calendar entity")
    return text


# School holidays are real dates in the years ahead; nothing past this one.
SCHOOL_HOLIDAY_LAST_DAY = date(2100, 12, 31)


def _validate_school_holidays(raw: list) -> tuple[list[dict] | None, TaskMateError | None]:
    """Normalise a school_holidays payload, the same way as vacation periods.

    An empty list is valid (no hand-entered holidays). Bounds are swapped if
    reversed; ids are generated when missing; sorted by start.
    """
    if not isinstance(raw, list) or any(not isinstance(e, dict) for e in raw):
        return None, TaskMateError("school_holidays_bad_dates")
    if len(raw) > MAX_SCHOOL_HOLIDAYS:
        return None, TaskMateError("school_holidays_too_many", max=MAX_SCHOOL_HOLIDAYS)
    holidays: list[dict] = []
    taken: set[str] = set()
    for entry in raw:
        try:
            start = date.fromisoformat(str(entry.get("start")))
            end = date.fromisoformat(str(entry.get("end")))
        except (TypeError, ValueError):
            return None, TaskMateError("school_holidays_bad_dates")
        if max(start, end) > SCHOOL_HOLIDAY_LAST_DAY:
            return None, TaskMateError("school_holidays_bad_dates")
        if end < start:
            start, end = end, start
        hid = str(entry.get("id") or "").strip()[:64]
        if not hid or hid in taken:
            hid = f"{start.isoformat()}_{len(holidays)}"
        taken.add(hid)
        holidays.append(
            {
                "id": hid,
                "name": str(entry.get("name") or "").strip()[:60],
                "start": start.isoformat(),
                "end": end.isoformat(),
            }
        )
    return sorted(holidays, key=lambda p: p["start"]), None


def _validate_vacation_periods(raw: list) -> tuple[list[dict] | None, TaskMateError | None]:
    """Normalise and validate a vacation_periods payload.

    Returns (periods, None) on success or (None, error) on failure, the error
    a translated ``TaskMateError``. An empty list is valid (clears all
    vacations). Each entry needs valid ISO start/end dates; start/end are
    swapped if reversed; ids are generated when missing. Returns periods
    sorted by start.
    """
    if not isinstance(raw, list):
        return None, TaskMateError("vacation_periods_not_list")
    if len(raw) > MAX_VACATION_PERIODS:
        return None, TaskMateError("vacation_periods_too_many", max=MAX_VACATION_PERIODS)
    periods: list[dict] = []
    taken: set[str] = set()
    for entry in raw:
        if not isinstance(entry, dict):
            return None, TaskMateError("vacation_periods_not_object")
        try:
            start = date.fromisoformat(str(entry.get("start")))
            end = date.fromisoformat(str(entry.get("end")))
        except (TypeError, ValueError):
            return None, TaskMateError("vacation_periods_bad_dates")
        if end < start:
            start, end = end, start
        pid = str(entry.get("id") or "").strip()
        if not pid or pid in taken:
            pid = f"{start.isoformat()}_{len(periods)}"
        taken.add(pid)
        periods.append(
            {
                "id": pid,
                "name": str(entry.get("name") or "").strip(),
                "start": start.isoformat(),
                "end": end.isoformat(),
            }
        )
    return sorted(periods, key=lambda p: p["start"]), None


def _validate_recap_child_frequencies(value: Any) -> dict[str, list[str]]:
    """Per-child recap overrides (#929): {child_id: [frequency, ...]}.

    A child present here is on "Custom" (an empty list = recaps off); a child
    absent inherits the family default.
    """
    from .coord_recaps import RECAP_FREQUENCIES

    if not isinstance(value, dict) or len(value) > 100:
        raise vol.Invalid("recap_child_frequencies must be an object of child id -> frequencies")
    out: dict[str, list[str]] = {}
    for child_id, freqs in value.items():
        if not isinstance(child_id, str) or not isinstance(freqs, list):
            raise vol.Invalid("recap_child_frequencies must map child ids to lists")
        bad = [f for f in freqs if f not in RECAP_FREQUENCIES]
        if bad:
            raise vol.Invalid(f"unknown recap frequency: {bad[0]}")
        out[child_id] = [f for f in RECAP_FREQUENCIES if f in freqs]
    return out


def _validate_recap_frequencies(value: Any) -> list[str]:
    from .coord_recaps import RECAP_FREQUENCIES

    if not isinstance(value, list) or any(f not in RECAP_FREQUENCIES for f in value):
        raise vol.Invalid("recap_frequencies must be a list of recap frequencies")
    return [f for f in RECAP_FREQUENCIES if f in value]


def _validate_chore_undo_seconds(value: Any) -> int:
    """A whole number of seconds from 0 to 3600 (#918). Booleans are refused."""
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 3600:
        raise vol.Invalid("chore_undo_seconds must be a whole number from 0 to 3600")
    return value


_SCREEN_TIME_ENTITY_RE = re.compile(rf"^({'|'.join(SCREEN_TIME_DOMAINS)})\.[a-z0-9_]+$")


def _validate_screen_time_devices(value):
    """``{child_id: [entity_id, ...]}`` — a few devices per child, known domains only."""
    if not isinstance(value, dict) or len(value) > 50:
        raise vol.Invalid("expected a map of child id to devices")
    out = {}
    for child_id, devices in value.items():
        if not isinstance(child_id, str) or not isinstance(devices, list):
            raise vol.Invalid("expected a map of child id to devices")
        if len(devices) > SCREEN_TIME_MAX_DEVICES:
            raise vol.Invalid(f"at most {SCREEN_TIME_MAX_DEVICES} devices per child")
        cleaned = []
        for entity_id in devices:
            if not isinstance(entity_id, str) or not _SCREEN_TIME_ENTITY_RE.match(entity_id):
                raise vol.Invalid(f"'{entity_id}' can't be a screen-time device")
            if entity_id not in cleaned:
                cleaned.append(entity_id)
        out[child_id] = cleaned
    return out


def _validate_school_start(value):
    """The first school day: "" (not set) or an ISO date."""
    if value in ("", None):
        return ""
    if not isinstance(value, str) or len(value) != 10:
        raise vol.Invalid("expected a date like 2026-08-19")
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as err:
        raise vol.Invalid("expected a date like 2026-08-19") from err


def _validate_season_pack_children(value):
    """``{season: [child_id, ...]}`` — who each season pack is for (empty = every child)."""
    if not isinstance(value, dict):
        raise vol.Invalid("expected a map of season to children")
    out = {}
    for season, kids in value.items():
        if season not in SEASON_ORDER or not isinstance(kids, list) or len(kids) > 50:
            raise vol.Invalid("expected a map of season to children")
        if not all(isinstance(k, str) and 0 < len(k) <= 64 for k in kids):
            raise vol.Invalid("expected a map of season to children")
        out[season] = list(dict.fromkeys(kids))
    return out


def _validate_sibling_check_pairs(value):
    """``{checker_id: [child_id, ...]}`` — who may check whom; never themselves."""
    if not isinstance(value, dict) or len(value) > 50:
        raise vol.Invalid("expected a map of child id to children")
    out = {}
    for checker, checkees in value.items():
        if not isinstance(checker, str) or not isinstance(checkees, list) or len(checkees) > 50:
            raise vol.Invalid("expected a map of child id to children")
        if not all(isinstance(c, str) for c in checkees):
            raise vol.Invalid("expected a map of child id to children")
        cleaned = [c for c in dict.fromkeys(checkees) if c != checker]
        if cleaned:
            out[checker] = cleaned
    return out


# Extracted to a module constant so the accepted settings keys can be unit-tested
# (the websocket_command decorator does not expose the compiled schema). Every key
# accepted here must also be routed in _ws_update_settings below.
_UPDATE_SETTINGS_SCHEMA = {
    vol.Required("type"): WS_UPDATE_SETTINGS,
    vol.Optional("points_name"): vol.All(str, vol.Length(min=1, max=120)),
    vol.Optional("points_icon"): str,
    vol.Optional("card_design"): vol.In(_ALLOWED_CARD_DESIGNS),
    vol.Optional("set_times_layout"): vol.In(["rows", "pills"]),
    vol.Optional("miss_review_location"): vol.In(MISS_REVIEW_LOCATIONS),
    vol.Optional(STAGE_SCOPE_SETTING): vol.In(STAGE_SCOPES),
    vol.Optional(CHORE_SORT_SETTING): vol.In(CHORE_SORT_MODES),
    **{vol.Optional(key): bool for key in SEASON_THEME_KEYS.values()},
    **{vol.Optional(key): bool for key in SEASON_PACK_KEYS.values()},
    vol.Optional(SEASON_SCHOOL_START_KEY): _validate_school_start,
    vol.Optional(SEASON_PACK_CHILDREN_KEY): _validate_season_pack_children,
    vol.Optional("history_days"): vol.All(int, vol.Range(min=30, max=365)),
    vol.Optional("streak_reset_mode"): vol.In(["reset", "pause"]),
    vol.Optional("weekend_multiplier"): vol.All(vol.Coerce(float), vol.Range(min=1.0, max=5.0)),
    vol.Optional("birthday_points_multiplier"): vol.All(vol.Coerce(float), vol.Range(min=1.0, max=5.0)),
    vol.Optional("birthday_chores_off"): bool,
    vol.Optional("streak_milestones_enabled"): bool,
    vol.Optional("perfect_week_enabled"): bool,
    vol.Optional("perfect_week_bonus"): vol.All(int, vol.Range(min=0)),
    vol.Optional("streak_requires_all_chores"): bool,
    vol.Optional("perfect_week_requires_all_chores"): bool,
    vol.Optional("streak_freeze_max"): vol.All(vol.Coerce(int), vol.Range(min=0, max=10)),
    vol.Optional("streak_freeze_earn_every"): vol.All(vol.Coerce(int), vol.Range(min=0, max=365)),
    vol.Optional("difficulty_multiplier_easy"): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=10.0)),
    vol.Optional("difficulty_multiplier_medium"): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=10.0)),
    vol.Optional("difficulty_multiplier_hard"): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=10.0)),
    vol.Optional("quality_rating_enabled"): bool,
    vol.Optional("quality_rating_multiplier_1"): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=5.0)),
    vol.Optional("quality_rating_multiplier_2"): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=5.0)),
    vol.Optional("quality_rating_multiplier_3"): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=5.0)),
    vol.Optional("unlock_allowlist"): [str],
    vol.Optional("require_linked_child"): bool,
    vol.Optional("chore_undo_seconds"): _validate_chore_undo_seconds,
    vol.Optional("auto_approve_hours"): vol.All(vol.Coerce(int), vol.Range(min=0, max=AUTO_APPROVE_MAX_HOURS)),
    # AI photo check: "" switches it off.
    vol.Optional(AI_SETTING_ENTITY): vol.Any("", vol.All(str, vol.Match(r"^ai_task\.[a-z0-9_]{1,200}$"))),
    vol.Optional(AI_SETTING_AUTO_APPROVE): bool,
    vol.Optional(AI_SETTING_DAILY_LIMIT): vol.All(vol.Coerce(int), vol.Range(min=1, max=AI_CHECK_MAX_DAILY_LIMIT)),
    vol.Optional("weekly_goal_enabled"): bool,
    vol.Optional("pets_enabled"): bool,
    **{
        vol.Optional(key): vol.All(vol.Coerce(int), vol.Range(min=low, max=high))
        for key, (_d, low, high) in PET_INT_SETTINGS.items()
    },
    **{vol.Optional(key): bool for key in PET_BOOL_SETTINGS},
    vol.Optional("weekly_goal_bonus"): vol.All(vol.Coerce(int), vol.Range(min=0, max=100000)),
    vol.Optional("reward_fulfilment_enabled"): bool,
    vol.Optional("boost_stacking"): vol.In(BOOST_STACKING_MODES),
    vol.Optional("appeals_enabled"): bool,
    vol.Optional("screen_time_enabled"): bool,
    vol.Optional("points_expiry_enabled"): bool,
    vol.Optional("points_expiry_days"): vol.All(vol.Coerce(int), vol.Range(min=1, max=POINTS_EXPIRY_MAX_DAYS)),
    vol.Optional("points_expiry_warn_days"): vol.All(vol.Coerce(int), vol.Range(min=0, max=POINTS_EXPIRY_MAX_WARN)),
    vol.Optional("reward_gifting_enabled"): bool,
    vol.Optional("screen_time_warn_minutes"): vol.All(vol.Coerce(int), vol.Range(min=0, max=120)),
    vol.Optional("screen_time_stop_at_zero"): bool,
    vol.Optional("screen_time_devices"): _validate_screen_time_devices,
    vol.Optional("screen_time_allowance_school"): vol.All(
        vol.Coerce(int), vol.Range(min=0, max=SCREEN_TIME_MAX_ALLOWANCE)
    ),
    vol.Optional("screen_time_allowance_weekend"): vol.All(
        vol.Coerce(int), vol.Range(min=0, max=SCREEN_TIME_MAX_ALLOWANCE)
    ),
    vol.Optional("screen_time_allowance_unused"): vol.In(SCREEN_TIME_UNUSED_MODES),
    vol.Optional("screen_time_jar_enabled"): bool,
    vol.Optional("screen_time_jar_cap"): vol.All(vol.Coerce(int), vol.Range(min=1, max=SCREEN_TIME_MAX_MINUTES)),
    vol.Optional("screen_time_jar_open_day"): vol.All(vol.Coerce(int), vol.Range(min=0, max=6)),
    vol.Optional("screen_time_jar_open_time"): vol.Match(r"^([01]\d|2[0-3]):[0-5]\d$"),
    vol.Optional("shopping_jobs_enabled"): bool,
    vol.Optional("shopping_jobs_entity"): vol.Any("", vol.Match(r"^todo\.[a-z0-9_]+$")),
    vol.Optional("shopping_jobs_tag"): vol.All(str, vol.Strip, vol.Length(max=20), vol.Match(r"^\S*$")),
    vol.Optional("shopping_jobs_points"): vol.All(vol.Coerce(int), vol.Range(min=0, max=SHOPPING_JOB_MAX_POINTS)),
    vol.Optional("shopping_jobs_children"): vol.All([str], vol.Length(max=50)),
    vol.Optional("shopping_jobs_mode"): vol.In(SHOPPING_JOB_MODES),
    vol.Optional("bin_day_enabled"): bool,
    vol.Optional("bin_day_calendars"): vol.All(
        [vol.All(str, vol.Match(r"^calendar\.[a-z0-9_]+$"))], vol.Length(max=BIN_DAY_MAX_CALENDARS)
    ),
    vol.Optional("bin_day_put_out_time"): vol.Match(r"^([01]\d|2[0-3]):[0-5]\d$"),
    vol.Optional("bin_day_children"): vol.All([str], vol.Length(max=50)),
    vol.Optional("bin_day_mode"): vol.In(BIN_DAY_MODES),
    vol.Optional("bin_day_points"): vol.All(vol.Coerce(int), vol.Range(min=0, max=BIN_DAY_MAX_POINTS)),
    vol.Optional("bin_day_bring_in"): bool,
    vol.Optional("bin_day_bring_in_time"): vol.Match(r"^([01]\d|2[0-3]):[0-5]\d$"),
    vol.Optional(GREEN_SOURCE_ENTITY_KEY): vol.Any("", vol.All(str, vol.Match(GREEN_ENTITY_RE))),
    vol.Optional(GREEN_SOURCE_DIRECTION_KEY): vol.In(GREEN_DIRECTIONS),
    vol.Optional(GREEN_SOURCE_THRESHOLD_KEY): vol.All(
        vol.Coerce(float), vol.Range(min=-GREEN_THRESHOLD_LIMIT, max=GREEN_THRESHOLD_LIMIT)
    ),
    vol.Optional("sibling_check_enabled"): bool,
    vol.Optional("sibling_check_pairs"): _validate_sibling_check_pairs,
    vol.Optional("sibling_check_bonus"): vol.All(vol.Coerce(int), vol.Range(min=0, max=SIBLING_CHECK_MAX_BONUS)),
    vol.Optional("chore_reminders_enabled"): bool,
    vol.Optional("chore_reminders_earliest"): vol.Match(r"^([01]\d|2[0-3]):[0-5]\d$"),
    vol.Optional("chore_reminders_latest"): vol.Match(r"^([01]\d|2[0-3]):[0-5]\d$"),
    vol.Optional("boost_wake_screens"): vol.All([vol.All(str, vol.Match(r"^switch\.[a-z0-9_]+$"))], vol.Length(max=10)),
    vol.Optional("boost_wake_devices"): vol.All(
        [vol.All(str, vol.Match(r"^mobile_app_[a-z0-9_]+$"))], vol.Length(max=10)
    ),
    vol.Optional("reward_fulfilment_reminder_days"): vol.All(
        vol.Coerce(int), vol.Range(min=0, max=REWARD_FULFILMENT_REMINDER_MAX_DAYS)
    ),
    vol.Optional("recap_frequencies"): _validate_recap_frequencies,
    vol.Optional("recap_child_frequencies"): _validate_recap_child_frequencies,
    vol.Optional("recap_notify_children"): bool,
    vol.Optional("recap_notify_parents"): bool,
    vol.Optional("recap_send_time"): vol.Match(r"^([01]\d|2[0-3]):[0-5]\d$"),
    vol.Optional("recap_retention"): vol.In(["1y", "2y", "forever"]),
    vol.Optional("recap_compare"): bool,
    vol.Optional("parent_routing"): vol.In(["all", "home", "round_robin"]),
    vol.Optional("read_aloud_media_player"): str,
    vol.Optional("read_aloud_tts_entity"): str,
    vol.Optional("read_aloud_template"): vol.All(str, vol.Length(max=300)),
    vol.Optional("read_aloud_one_template"): vol.All(str, vol.Length(max=300)),
    vol.Optional("read_aloud_done_template"): vol.All(str, vol.Length(max=300)),
    vol.Optional("read_aloud_joiner"): vol.All(str, vol.Length(max=20)),
    # Around the house: only light.* and media_player.* entities get through.
    vol.Optional(HOUSE_SETTING): validate_house_celebrations,
    vol.Optional("tour_enabled"): bool,
    vol.Optional("tour_auto_read"): bool,
    vol.Optional("roulette_enabled"): bool,
    vol.Optional("roulette_multiplier"): vol.All(vol.Coerce(float), vol.Range(min=1.0, max=5.0)),
    vol.Optional("roulette_daily_spins"): vol.All(int, vol.Range(min=1, max=10)),
    vol.Optional("surprise_bonus_enabled"): bool,
    vol.Optional(COMBO_ENABLED_SETTING): bool,
    **{
        vol.Optional(key): vol.All(vol.Coerce(int), vol.Range(min=low, max=high))
        for key, (_d, low, high) in COMBO_INT_SETTINGS.items()
    },
    vol.Optional("surprise_bonus_chance"): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=100.0)),
    vol.Optional("surprise_bonus_min"): vol.All(int, vol.Range(min=0, max=10000)),
    vol.Optional("surprise_bonus_max"): vol.All(int, vol.Range(min=0, max=10000)),
    vol.Optional("inspections_enabled"): bool,
    vol.Optional("inspection_bonus"): vol.All(vol.Coerce(int), vol.Range(min=0, max=INSPECTION_BONUS_MAX)),
    vol.Optional("inspection_window"): vol.In(INSPECTION_WINDOWS),
    vol.Optional("inspection_bedtime"): vol.Match(r"^([01]\d|2[0-3]):[0-5]\d$"),
    vol.Optional("inspection_fail_mode"): vol.In(INSPECTION_FAIL_MODES),
    vol.Optional("inspection_tell_child"): bool,
    vol.Optional("inspection_pick_enabled"): bool,
    vol.Optional("inspection_pick_time"): vol.Match(r"^([01]\d|2[0-3]):[0-5]\d$"),
    vol.Optional("inspection_pick_chance"): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
    vol.Optional("inspection_pick_children"): vol.All([str], vol.Length(max=100)),
    vol.Optional("points_decay_enabled"): bool,
    vol.Optional("points_decay_period"): vol.In(["weekly", "monthly"]),
    vol.Optional("points_decay_percent"): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=100.0)),
    vol.Optional("level_xp_step"): vol.All(int, vol.Range(min=1, max=100000)),
    vol.Optional("spend_cap_enabled"): bool,
    vol.Optional("spend_cap_period"): vol.In(["weekly", "monthly"]),
    vol.Optional("spend_cap_amount"): vol.All(int, vol.Range(min=0, max=1000000)),
    vol.Optional("interest_enabled"): bool,
    vol.Optional("interest_period"): vol.In(["weekly", "monthly"]),
    vol.Optional("interest_percent"): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=100.0)),
    vol.Optional("loans_enabled"): bool,
    vol.Optional("loan_max"): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_LOAN_POINTS)),
    vol.Optional("loan_repay_percent"): vol.All(vol.Coerce(int), vol.Range(min=1, max=100)),
    vol.Optional("give_jar_enabled"): bool,
    vol.Optional("give_jar_match_percent"): vol.All(vol.Coerce(int), vol.Range(min=0, max=200)),
    vol.Optional("celebration_notify"): bool,
    vol.Optional("celebration_notify_min_tier"): vol.All(vol.Coerce(int), vol.Range(min=1, max=3)),
    vol.Optional("skip_confirmation_enabled"): bool,
    vol.Optional("allow_negative_balance"): bool,
    vol.Optional("allowance_enabled"): bool,
    vol.Optional("allowance_rate"): vol.All(vol.Coerce(int), vol.Range(min=1, max=100000)),
    vol.Optional("allowance_currency"): vol.All(str, vol.Length(max=8)),
    vol.Optional("money_ledger_enabled"): bool,
    vol.Optional("family_goal_enabled"): bool,
    vol.Optional("family_goal_name"): vol.All(str, vol.Length(max=120)),
    vol.Optional("family_goal_target"): vol.All(vol.Coerce(int), vol.Range(min=1, max=10000000)),
    vol.Optional("family_goal_reward"): vol.All(str, vol.Length(max=200)),
    vol.Optional("family_goal_include_adults"): bool,
    vol.Optional("leaderboard_enabled"): bool,
    vol.Optional("penalties_enabled"): bool,
    vol.Optional("raffles_enabled"): bool,
    vol.Optional("duels_enabled"): bool,
    vol.Optional("duel_max_stake"): vol.All(vol.Coerce(int), vol.Range(min=0, max=DUEL_STAKE_MAX)),
    vol.Optional("duel_parent_approval"): bool,
    vol.Optional("style_hide_scope"): vol.In(STYLE_HIDE_SCOPES),
    vol.Optional("streak_milestones"): str,
    # Comma-separated quick point-adjust amounts, e.g. "5, 10, 20" (#746). Kept a
    # string like streak_milestones so the panel's generic settings collector can
    # round-trip it as a plain text input; the panel parses and bounds it.
    vol.Optional("quick_point_amounts"): vol.All(str, vol.Length(max=60)),
    vol.Optional("notify_service"): str,
    vol.Optional("calendar_projection_days"): vol.All(int, vol.Range(min=1, max=90)),
    vol.Optional("vacation_calendar"): str,
    vol.Optional("time_morning_start"): vol.Match(r"^\d{2}:\d{2}$"),
    vol.Optional("time_morning_end"): vol.Match(r"^\d{2}:\d{2}$"),
    vol.Optional("time_afternoon_start"): vol.Match(r"^\d{2}:\d{2}$"),
    vol.Optional("time_afternoon_end"): vol.Match(r"^\d{2}:\d{2}$"),
    vol.Optional("time_evening_start"): vol.Match(r"^\d{2}:\d{2}$"),
    vol.Optional("time_evening_end"): vol.Match(r"^\d{2}:\d{2}$"),
    vol.Optional("time_night_start"): vol.Match(r"^\d{2}:\d{2}$"),
    vol.Optional("time_night_end"): vol.Match(r"^\d{2}:\d{2}$"),
    vol.Optional("time_periods"): list,
    vol.Optional("vacation_periods"): list,
    # School terms: the hand-entered holidays, and/or a calendar to read them from.
    vol.Optional(SCHOOL_HOLIDAYS_KEY): list,
    vol.Optional(SCHOOL_CALENDAR_KEY): _school_calendar,
    vol.Optional("parent_user_ids"): [str],
    # Listed parents may add and edit chores in the panel (#1324).
    vol.Optional("parents_manage_chores"): bool,
}


@websocket_api.websocket_command(_UPDATE_SETTINGS_SCHEMA)
@websocket_api.async_response
@_admin_only
async def _ws_update_settings(hass, connection, msg, coordinator):
    storage = coordinator.storage
    changed = []
    if "time_periods" in msg:
        periods, err = _validate_time_periods(msg["time_periods"], coordinator)
        if err:
            connection.send_error(msg["id"], "invalid_time_periods", str(err), **error_translation(err))
            return
        storage.set_setting("time_periods", periods)
        changed.append("time_periods")
    if "vacation_periods" in msg:
        vacations, verr = _validate_vacation_periods(msg["vacation_periods"])
        if verr:
            connection.send_error(msg["id"], "invalid_vacation_periods", str(verr), **error_translation(verr))
            return
        storage.set_setting("vacation_periods", vacations)
        changed.append("vacation_periods")
    if SCHOOL_HOLIDAYS_KEY in msg:
        holidays, herr = _validate_school_holidays(msg[SCHOOL_HOLIDAYS_KEY])
        if herr:
            connection.send_error(msg["id"], "invalid_school_holidays", str(herr), **error_translation(herr))
            return
        storage.set_setting(SCHOOL_HOLIDAYS_KEY, holidays)
        changed.append(SCHOOL_HOLIDAYS_KEY)
    if "parent_user_ids" in msg:
        # Non-admin parent role (#661). Admin-gated write (this whole handler is
        # @_admin_only) so a parent can never grant/escalate the role.
        storage.set_parent_user_ids(list(msg["parent_user_ids"]))
        changed.append("parent_user_ids")
    old_pack_children = dict(storage.get_setting(SEASON_PACK_CHILDREN_KEY, {}) or {})
    goal_was_on = storage.get_setting("family_goal_enabled", False) in (True, "true")
    adults_were_in = includes_adults(storage)
    # Family style (#1260): a covered switch changed by hand makes it Custom.
    style_switches_before = switch_values(storage.get_settings())
    for k, v in msg.items():
        if k in {"id", "type", "time_periods", "vacation_periods", SCHOOL_HOLIDAYS_KEY, "parent_user_ids"}:
            continue
        if k == "points_name":
            storage.set_points_name(v.strip())
            changed.append(k)
        elif k == "points_icon":
            storage.set_points_icon(v or "mdi:star")
            changed.append(k)
        elif k in _SUBKEY_SETTINGS:
            if k == "card_design" and v not in _ALLOWED_CARD_DESIGNS:
                continue
            storage.set_setting(k, v)
            changed.append(k)
    # Re-arm a family goal when its target/enabled changes (FEAT-4). Switching
    # it on starts it again at 0 (#1282); a new target keeps the progress.
    if "family_goal_target" in changed or "family_goal_enabled" in changed:
        storage.set_setting("family_goal_achieved", False)
    if not goal_was_on and storage.get_setting("family_goal_enabled", False) in (True, "true"):
        start_family_goal(storage)
    elif not adults_were_in and includes_adults(storage):
        include_adults_switched_on(storage)
    if note_manual_change(storage, style_switches_before):
        changed.append(FAMILY_STYLE_KEY)
    if changed:
        await storage.async_save()
        # Period boundaries moved → re-arm the mandatory-chore end-of-period checks (#532)
        if "time_periods" in changed:
            await coordinator.async_rearm_mandatory_schedules()
        # Who sees the panel in the sidebar follows the chore-manager switch
        # and the parent list (#1324).
        if "parents_manage_chores" in changed or "parent_user_ids" in changed:
            from .panel import async_update_panel_access

            await async_update_panel_access(hass, coordinator.storage)
        # Recaps (#929): note when a frequency was switched on, re-arm the send time.
        if any(k.startswith("recap_") for k in changed):
            await coordinator.async_recap_settings_changed()
        # Surprise inspections (#981): move the daily pick to its new time.
        if "inspection_pick_time" in changed:
            await coordinator.async_inspection_settings_changed()
        # Season event packs: a pack switched on mid-season installs now, one
        # switched off is hidden now, and new assignees take over its items.
        if SEASON_PACK_CHILDREN_KEY in changed:
            new_pack_children = msg[SEASON_PACK_CHILDREN_KEY]
            for season in set(old_pack_children) | set(new_pack_children):
                if (old_pack_children.get(season) or []) != (new_pack_children.get(season) or []):
                    await coordinator.async_set_season_pack_children(season)
        if any(k.startswith("season") for k in changed):
            await coordinator.async_sync_season_packs(refresh=False)
        # School terms: read a newly chosen calendar now (it never raises),
        # or drop the copy of one that was taken away.
        if SCHOOL_CALENDAR_KEY in changed:
            if coordinator.school_calendar_entity():
                await coordinator.async_read_school_calendar()
            else:
                await coordinator.async_check_school_calendar()
        await coordinator.async_refresh()
    connection.send_result(msg["id"], {"updated": changed})


# ---------------------------------------------------------------------------
# Operational — approval / rejection / reorder / bulk add
# ---------------------------------------------------------------------------


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_COMPLETE_BONUS_SUBTASK,
        vol.Required("chore_id"): str,
        vol.Required("bonus_subtask_id"): str,
        vol.Required("child_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_complete_bonus_subtask(hass, connection, msg, coordinator):
    # Ticked from the admin panel, so not the child's to undo (#918).
    completion = await coordinator.async_complete_bonus_subtask(
        msg["chore_id"], msg["bonus_subtask_id"], msg["child_id"], by_child=False
    )
    connection.send_result(msg["id"], {"id": completion.id})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_APPROVE_CHORE,
        vol.Required("completion_id"): str,
        # Optional per-approval award (#832) — replaces the chore's own points.
        vol.Optional("points"): vol.All(vol.Coerce(int), vol.Range(min=0, max=MAX_POINTS_PER_ACTION)),
        # Optional 1-3 star quality rating (#927).
        vol.Optional("rating"): vol.All(vol.Coerce(int), vol.Range(min=1, max=3)),
        # Optional praise note the child sees on their card.
        vol.Optional("note", default=""): vol.All(str, vol.Length(max=PRAISE_NOTE_MAX)),
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_approve_chore(hass, connection, msg, coordinator):
    # The praise note is signed with the approving grown-up's HA name.
    note = msg.get("note", "")
    praise = {"note": note, "note_by": getattr(connection.user, "name", "") or ""} if note else {}
    await coordinator.async_approve_chore(
        msg["completion_id"], points=msg.get("points"), rating=msg.get("rating"), **praise
    )
    connection.send_result(msg["id"], {"completion_id": msg["completion_id"]})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_APPROVE_ALL_CHORES,
        vol.Optional("completion_ids"): [str],
        vol.Optional("rating"): vol.All(vol.Coerce(int), vol.Range(min=1, max=3)),
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_approve_all_chores(hass, connection, msg, coordinator):
    count = await coordinator.async_approve_chores_bulk(msg.get("completion_ids"), rating=msg.get("rating"))
    connection.send_result(msg["id"], {"count": count})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_REJECT_CHORE,
        vol.Required("completion_id"): str,
        vol.Optional("reason", default=""): vol.All(str, vol.Length(max=REJECT_REASON_MAX)),
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_reject_chore(hass, connection, msg, coordinator):
    await coordinator.async_reject_chore(msg["completion_id"], reason=msg.get("reason", ""))
    connection.send_result(msg["id"], {"completion_id": msg["completion_id"]})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_APPROVE_REWARD,
        vol.Required("claim_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_approve_reward(hass, connection, msg, coordinator):
    await coordinator.async_approve_reward(msg["claim_id"])
    connection.send_result(msg["id"], {"claim_id": msg["claim_id"]})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_REJECT_REWARD,
        vol.Required("claim_id"): str,
        vol.Optional("reason", default=""): vol.All(str, vol.Length(max=REJECT_REASON_MAX)),
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_reject_reward(hass, connection, msg, coordinator):
    await coordinator.async_reject_reward(msg["claim_id"], reason=msg.get("reason", ""))
    connection.send_result(msg["id"], {"claim_id": msg["claim_id"]})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_PARENT_COMPLETE_CHORE,
        vol.Required("chore_id"): str,
        # Done for this one child only (#1096); omitted = everyone assigned.
        vol.Optional("child_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_parent_complete_chore(hass, connection, msg, coordinator):
    await coordinator.async_parent_complete_chore(msg["chore_id"], msg.get("child_id") or None)
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_DAY_COMPLETIONS,
        vol.Required("date"): vol.All(str, vol.Coerce(date.fromisoformat)),
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_day_completions(hass, connection, msg, coordinator):
    """What was done on one day — for logging past jobs from the panel."""
    connection.send_result(
        msg["id"],
        {
            "completions": coordinator.completions_on_date(msg["date"]),
            "week_progress": coordinator.week_progress_on(msg["date"]),
            "loggable": coordinator.loggable_on(msg["date"]),
        },
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_SET_CHORE_ORDER,
        vol.Required("child_id"): str,
        vol.Required("chore_order"): [str],
    }
)
@websocket_api.async_response
@_chore_manager
async def _ws_set_chore_order(hass, connection, msg, coordinator):
    await coordinator.async_set_chore_order(msg["child_id"], list(msg["chore_order"]))
    connection.send_result(msg["id"], {"child_id": msg["child_id"]})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_SORT_CHORE_ORDERS,
        vol.Required("sort_by"): vol.In(CHORE_SORT_PRESETS),
        vol.Optional("child_ids"): vol.All([str], vol.Length(max=100)),
    }
)
@websocket_api.async_response
@_chore_manager
async def _ws_sort_chore_orders(hass, connection, msg, coordinator):
    count = await coordinator.async_sort_chore_orders(msg["sort_by"], msg.get("child_ids"))
    connection.send_result(msg["id"], {"count": count})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_RESTART_CHORE_TRAINING,
        vol.Required("chore_id"): str,
        vol.Optional("child_id", default=""): str,
    }
)
@websocket_api.async_response
@_chore_manager
async def _ws_restart_chore_training(hass, connection, msg, coordinator):
    count = await coordinator.async_restart_training(msg["chore_id"], msg["child_id"])
    connection.send_result(msg["id"], {"count": count})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_SET_GLOBAL_CHORE_ORDER,
        vol.Required("chore_order"): [str],
    }
)
@websocket_api.async_response
@_chore_manager
async def _ws_set_global_chore_order(hass, connection, msg, coordinator):
    await coordinator.async_set_global_chore_order(list(msg["chore_order"]))
    connection.send_result(msg["id"], {"ok": True})


_ADD_CHORES_BULK_SCHEMA = {
    vol.Required("type"): WS_ADD_CHORES_BULK,
    vol.Required("chore_names"): [str],
    vol.Optional("points"): vol.All(int, vol.Range(min=0, max=MAX_POINTS_PER_ACTION)),
    vol.Optional("assigned_to"): [str],
    vol.Optional("requires_approval"): bool,
    vol.Optional("time_category"): str,
    vol.Optional("schedule_mode"): vol.In(SCHEDULE_MODES),
    vol.Optional("due_days"): [str],
    vol.Optional("daily_limit"): vol.All(int, vol.Range(min=1)),
    vol.Optional("completion_sound"): _completion_sound,
    # Same validators as the single-chore editor (_chore_payload_schema).
    vol.Optional("depends_on"): [str],
    vol.Optional("icon"): str,
    vol.Optional("difficulty"): vol.In(DIFFICULTY_TIERS),
    vol.Optional("expires_on"): str,
    vol.Optional("due_time"): str,
    vol.Optional("early_bonus"): vol.All(int, vol.Range(min=0)),
    vol.Optional("late_penalty"): vol.All(int, vol.Range(min=0)),
    vol.Optional("require_photo"): bool,
    vol.Optional("room"): _CHORE_ROOM,
}


@websocket_api.websocket_command(_ADD_CHORES_BULK_SCHEMA)
@websocket_api.async_response
@_chore_manager
async def _ws_add_chores_bulk(hass, connection, msg, coordinator):
    chore_names = [n.strip() for n in msg.get("chore_names", []) if n and n.strip()]
    if not chore_names:
        send_translated_error(connection, msg["id"], "no_names", "chores_bulk_no_names")
        return
    chores = await coordinator.async_add_chores_bulk(
        chore_names=chore_names,
        points=msg.get("points", 10),
        due_days=list(msg.get("due_days", []) or []),
        assigned_to=list(msg.get("assigned_to", []) or []),
        requires_approval=msg.get("requires_approval", True),
        time_category=msg.get("time_category", "anytime"),
        daily_limit=msg.get("daily_limit", 1),
        schedule_mode=msg.get("schedule_mode", "specific_days"),
        completion_sound=msg.get("completion_sound", "coin"),
        icon=msg.get("icon", ""),
        depends_on=list(msg.get("depends_on", []) or []),
        difficulty=msg.get("difficulty", "medium"),
        expires_on=msg.get("expires_on", ""),
        due_time=msg.get("due_time", ""),
        early_bonus=msg.get("early_bonus", 0),
        late_penalty=msg.get("late_penalty", 0),
        require_photo=msg.get("require_photo", False),
        room=msg.get("room", ""),
    )
    connection.send_result(msg["id"], {"created": [c.id for c in chores], "count": len(chores)})


# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------


@websocket_api.websocket_command({vol.Required("type"): WS_TEMPLATES_LIST})
@websocket_api.async_response
@_admin_only
async def _ws_templates_list(hass, connection, msg, coordinator):
    connection.send_result(msg["id"], {"templates": coordinator.get_all_templates()})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_TEMPLATES_GET,
        vol.Required("template_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_templates_get(hass, connection, msg, coordinator):
    tpl = coordinator.get_template(msg["template_id"])
    if tpl is None:
        send_translated_error(connection, msg["id"], "not_found", "template_not_found", template_id=msg["template_id"])
        return
    connection.send_result(msg["id"], tpl)


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_TEMPLATES_APPLY,
        vol.Required("chores"): [
            {
                vol.Required("name"): vol.All(str, vol.Length(min=1, max=200)),
                vol.Optional("points"): vol.All(int, vol.Range(min=0, max=MAX_POINTS_PER_ACTION)),
                vol.Optional("description"): str,
                vol.Optional("assigned_to"): [str],
                vol.Optional("requires_approval"): bool,
                vol.Optional("time_category"): str,
                vol.Optional("daily_limit"): vol.All(int, vol.Range(min=1)),
                vol.Optional("completion_sound"): _completion_sound,
                vol.Optional("schedule_mode"): vol.In(SCHEDULE_MODES),
                vol.Optional("due_days"): [str],
                vol.Optional("recurrence"): _recurrence,
                vol.Optional("recurrence_day"): str,
                vol.Optional("recurrence_start"): str,
                vol.Optional("first_occurrence_mode"): str,
                vol.Optional("assignment_mode"): vol.In(ASSIGNMENT_MODES),
                vol.Optional("require_availability"): bool,
                vol.Optional("visibility_entity"): str,
                vol.Optional("visibility_state"): str,
                vol.Optional("visibility_operator"): str,
                vol.Optional("task_type"): vol.In(["standard", "timed"]),
                vol.Optional("timed_rate_points"): vol.All(int, vol.Range(min=1)),
                vol.Optional("timed_rate_minutes"): vol.All(int, vol.Range(min=1)),
                vol.Optional("timed_max_daily_minutes"): vol.All(int, vol.Range(min=0)),
            }
        ],
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_templates_apply(hass, connection, msg, coordinator):
    created_ids = await coordinator.async_apply_template(list(msg["chores"]))
    connection.send_result(msg["id"], {"created_ids": created_ids})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_TEMPLATES_SAVE_FROM,
        vol.Required("chore_ids"): vol.All([str], vol.Length(min=1)),
        vol.Required("name"): vol.All(str, vol.Length(min=1, max=200)),
        vol.Optional("icon", default="mdi:clipboard-list"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_templates_save_from(hass, connection, msg, coordinator):
    tpl_id = await coordinator.async_save_template_from_chores(
        chore_ids=list(msg["chore_ids"]),
        name=msg["name"],
        icon=msg.get("icon", "mdi:clipboard-list"),
    )
    connection.send_result(msg["id"], {"template_id": tpl_id})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_TEMPLATES_CREATE,
        vol.Required("name"): vol.All(str, vol.Length(min=1, max=200)),
        vol.Optional("icon", default="mdi:clipboard-list"): str,
        vol.Required("chores"): vol.All(list, vol.Length(min=1)),
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_templates_create(hass, connection, msg, coordinator):
    tpl_id = await coordinator.async_create_template(
        name=msg["name"],
        icon=msg.get("icon", "mdi:clipboard-list"),
        chores=list(msg["chores"]),
    )
    connection.send_result(msg["id"], {"template_id": tpl_id})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_TEMPLATES_UPDATE,
        vol.Required("template_id"): str,
        vol.Optional("name"): vol.All(str, vol.Length(min=1, max=200)),
        vol.Optional("icon"): str,
        vol.Optional("chores"): vol.All(list, vol.Length(min=1)),
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_templates_update(hass, connection, msg, coordinator):
    await coordinator.async_update_template(
        msg["template_id"],
        name=msg.get("name"),
        icon=msg.get("icon"),
        chores=msg.get("chores"),
    )
    connection.send_result(msg["id"], {"success": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_TEMPLATES_DELETE,
        vol.Required("template_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_templates_delete(hass, connection, msg, coordinator):
    await coordinator.async_delete_template(msg["template_id"])
    connection.send_result(msg["id"], {"success": True})


# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------


@websocket_api.websocket_command({vol.Required("type"): WS_NOTIF_GET_STATE})
@websocket_api.async_response
@_admin_only
async def ws_notif_get_state(hass, connection, msg, coordinator):
    from .coord_notifications import NOTIFICATION_TYPES

    c = coordinator
    state = {
        "recipients": {
            "children": [
                {
                    "id": f"child:{ch.id}",
                    "name": ch.name,
                    "notify_service": ch.notify_service,
                    "quiet_hours_start": ch.quiet_hours_start,
                    "quiet_hours_end": ch.quiet_hours_end,
                }
                for ch in c.storage.get_children()
            ],
            "parents": [p.to_dict() for p in c.storage.get_parent_recipients()],
        },
        "types": [
            {
                "id": t.id,
                "audience": t.audience,
                "time_gated": t.time_gated,
                "per_recipient_time": t.per_recipient_time,
                "actionable": t.actionable,
                "default_enabled": t.default_enabled,
            }
            for t in NOTIFICATION_TYPES
        ],
        "config": {tid: cfg.to_dict() for tid, cfg in c.storage.get_all_notification_configs().items()},
        "custom": [n.to_dict() for n in c.storage.get_custom_notifications()],
        "settings": {
            "streak_at_risk_cutoff_time": c.storage.get_streak_at_risk_cutoff(),
            "mandatory_escalation_reminder_minutes": c.storage.get_escalation_reminder_minutes(),
            "mandatory_escalation_parent_minutes": c.storage.get_escalation_parent_minutes(),
            "presence_arrival_min_away": c.storage.get_presence_arrival_min_away(),
            "notification_nav_url": c.storage.get_setting("notification_nav_url", DEFAULT_NOTIFICATION_NAV_URL),
            "notification_group": c.storage.get_setting("notification_group", DEFAULT_NOTIFICATION_GROUP),
            "notification_photo_approval": c.notifications.photo_approval_enabled(),
        },
    }
    connection.send_result(msg["id"], state)


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_NOTIF_SET_MASTER,
        vol.Required("type_id"): str,
        vol.Required("enabled"): bool,
    }
)
@websocket_api.async_response
@_admin_only
async def ws_notif_set_master(hass, connection, msg, coordinator):
    await coordinator.notifications.set_master_enabled(msg["type_id"], msg["enabled"])
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_NOTIF_SET_ROUTE,
        vol.Required("type_id"): str,
        vol.Required("recipient_id"): str,
        vol.Required("enabled"): bool,
        vol.Optional("time"): vol.Any(str, None),
    }
)
@websocket_api.async_response
@_admin_only
async def ws_notif_set_route(hass, connection, msg, coordinator):
    from .models import NotificationRoute

    route = NotificationRoute(enabled=msg["enabled"], time=msg.get("time"))
    await coordinator.notifications.set_route(msg["type_id"], msg["recipient_id"], route)
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_NOTIF_SET_CHILD_NOTIFY,
        vol.Required("child_id"): str,
        vol.Required("notify_service"): vol.Any(str, None),
    }
)
@websocket_api.async_response
@_admin_only
async def ws_notif_set_child_notify(hass, connection, msg, coordinator):
    c = coordinator
    child = c.storage.get_child(msg["child_id"])
    if child is None:
        send_translated_error(connection, msg["id"], "not_found", "notif_child_not_found")
        return
    child.notify_service = msg["notify_service"] or None
    c.storage.update_child(child)
    await c.storage.async_save()
    await c.notifications.async_setup_schedules()
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_NOTIF_SET_CHILD_QUIET,
        vol.Required("child_id"): str,
        vol.Required("quiet_hours_start"): _validate_hhmm_or_empty,
        vol.Required("quiet_hours_end"): _validate_hhmm_or_empty,
    }
)
@websocket_api.async_response
@_admin_only
async def ws_notif_set_child_quiet(hass, connection, msg, coordinator):
    c = coordinator
    child = c.storage.get_child(msg["child_id"])
    if child is None:
        send_translated_error(connection, msg["id"], "not_found", "notif_child_not_found")
        return
    child.quiet_hours_start = msg["quiet_hours_start"]
    child.quiet_hours_end = msg["quiet_hours_end"]
    c.storage.update_child(child)
    await c.storage.async_save()
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_NOTIF_UPSERT_PARENT,
        vol.Optional("parent_id"): str,
        vol.Required("name"): str,
        vol.Required("notify_service"): str,
        vol.Optional("enabled", default=True): bool,
        vol.Optional("presence_entity", default=""): str,
    }
)
@websocket_api.async_response
@_admin_only
async def ws_notif_upsert_parent(hass, connection, msg, coordinator):
    from .models import ParentRecipient

    c = coordinator
    p_id = msg.get("parent_id")
    if p_id:
        existing = next((p for p in c.storage.get_parent_recipients() if p.id == p_id), None)
        if existing is None:
            send_translated_error(connection, msg["id"], "not_found", "notif_parent_not_found")
            return
        existing.name = msg["name"]
        existing.notify_service = msg["notify_service"]
        existing.enabled = msg["enabled"]
        existing.presence_entity = msg.get("presence_entity", "")
        await c.notifications.upsert_parent(existing)
        connection.send_result(msg["id"], existing.to_dict())
    else:
        p = ParentRecipient(
            name=msg["name"],
            notify_service=msg["notify_service"],
            enabled=msg["enabled"],
            presence_entity=msg.get("presence_entity", ""),
        )
        await c.notifications.upsert_parent(p)
        connection.send_result(msg["id"], p.to_dict())


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_NOTIF_DELETE_PARENT,
        vol.Required("parent_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def ws_notif_delete_parent(hass, connection, msg, coordinator):
    await coordinator.notifications.delete_parent(msg["parent_id"])
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_NOTIF_UPSERT_CUSTOM,
        vol.Optional("custom_id"): str,
        vol.Required("name"): str,
        vol.Required("message_template"): str,
        vol.Required("time"): str,
        vol.Optional("day_mask", default=0b1111111): int,
        vol.Optional("recipient_ids", default=list): list,
        vol.Optional("enabled", default=True): bool,
    }
)
@websocket_api.async_response
@_admin_only
async def ws_notif_upsert_custom(hass, connection, msg, coordinator):
    from .models import CustomNotification

    c = coordinator
    n = CustomNotification.from_dict(
        {
            "id": msg.get("custom_id"),
            "name": msg["name"],
            "message_template": msg["message_template"],
            "time": msg["time"],
            "day_mask": int(msg["day_mask"]),
            "recipient_ids": list(msg["recipient_ids"]),
            "enabled": bool(msg["enabled"]),
        }
    )
    await c.notifications.upsert_custom(n)
    connection.send_result(msg["id"], n.to_dict())


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_NOTIF_DELETE_CUSTOM,
        vol.Required("custom_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def ws_notif_delete_custom(hass, connection, msg, coordinator):
    await coordinator.notifications.delete_custom(msg["custom_id"])
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command({vol.Required("type"): WS_NOTIF_LIST_NOTIFY})
@websocket_api.async_response
@_admin_only
async def ws_notif_list_notify(hass, connection, msg, coordinator):
    services = [f"notify.{name}" for name in hass.services.async_services().get("notify", {})]
    services.sort()
    connection.send_result(msg["id"], services)


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_NOTIF_SET_STREAK_CUTOFF,
        vol.Required("time"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def ws_notif_set_streak_cutoff(hass, connection, msg, coordinator):
    await coordinator.notifications.set_streak_cutoff(msg["time"])
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_NOTIF_SET_ESCALATION,
        vol.Required("reminder_minutes"): vol.All(vol.Coerce(int), vol.Range(min=1, max=1440)),
        vol.Required("parent_minutes"): vol.All(vol.Coerce(int), vol.Range(min=1, max=1440)),
    }
)
@websocket_api.async_response
@_admin_only
async def ws_notif_set_escalation(hass, connection, msg, coordinator):
    coordinator.storage.set_escalation_minutes(msg["reminder_minutes"], msg["parent_minutes"])
    await coordinator.storage.async_save()
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_NOTIF_SET_PRESENCE_ARRIVAL,
        vol.Required("min_away_minutes"): vol.All(vol.Coerce(int), vol.Range(min=0, max=1440)),
    }
)
@websocket_api.async_response
@_admin_only
async def ws_notif_set_presence_arrival(hass, connection, msg, coordinator):
    await coordinator.notifications.set_presence_arrival_min_away(msg["min_away_minutes"])
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_NOTIF_SET_PHOTO_APPROVAL,
        vol.Required("enabled"): bool,
    }
)
@websocket_api.async_response
@_admin_only
async def ws_notif_set_photo_approval(hass, connection, msg, coordinator):
    await coordinator.notifications.set_photo_approval(msg["enabled"])
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_NOTIF_SEND_TEST,
        vol.Required("type_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def ws_notif_send_test(hass, connection, msg, coordinator):
    sent = await coordinator.notifications.send_test(msg["type_id"])
    connection.send_result(msg["id"], {"sent": sent})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_NOTIF_SET_NAV_URL,
        vol.Optional("type_id"): vol.Any(str, None),
        vol.Required("nav_url"): vol.All(str, vol.Length(max=200)),
    }
)
@websocket_api.async_response
@_admin_only
async def ws_notif_set_nav_url(hass, connection, msg, coordinator):
    await coordinator.notifications.set_nav_url(msg.get("type_id"), msg["nav_url"])
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_NOTIF_SET_GROUP,
        vol.Optional("type_id"): vol.Any(str, None),
        vol.Required("group"): vol.All(str, vol.Length(max=64)),
    }
)
@websocket_api.async_response
@_admin_only
async def ws_notif_set_group(hass, connection, msg, coordinator):
    await coordinator.notifications.set_group(msg.get("type_id"), msg["group"])
    connection.send_result(msg["id"], {"ok": True})


# ---------------------------------------------------------------------------
# Calendar ICS feed (FEAT-10)
# ---------------------------------------------------------------------------


def _build_ics_url(hass, token: str) -> str:
    from .http_calendar import CALENDAR_URL

    base = ""
    try:
        from homeassistant.helpers.network import get_url

        base = get_url(hass, prefer_external=True)
    except Exception:  # noqa: BLE001 - no configured URL yet
        base = ""
    return f"{base}{CALENDAR_URL}?token={token}"


@websocket_api.websocket_command({vol.Required("type"): WS_CAL_GET_URL})
@websocket_api.async_response
@_admin_only
async def ws_cal_get_url(hass, connection, msg, coordinator):
    token = await coordinator.async_get_or_create_ics_token()
    connection.send_result(msg["id"], {"token": token, "url": _build_ics_url(hass, token)})


@websocket_api.websocket_command({vol.Required("type"): WS_CAL_REGEN_TOKEN})
@websocket_api.async_response
@_admin_only
async def ws_cal_regen_token(hass, connection, msg, coordinator):
    token = await coordinator.async_regenerate_ics_token()
    connection.send_result(msg["id"], {"token": token, "url": _build_ics_url(hass, token)})


# ---------------------------------------------------------------------------
# Admin audit log
# ---------------------------------------------------------------------------


@websocket_api.websocket_command({vol.Required("type"): WS_AUDIT_LIST})
@websocket_api.async_response
@_admin_only
async def _ws_audit_list(hass, connection, msg, coordinator):
    connection.send_result(
        msg["id"],
        {
            "entries": coordinator.storage.get_audit_log(),
            # Non-zero means older entries have aged out of the capped log.
            "dropped": coordinator.storage.get_audit_dropped_count(),
        },
    )


@websocket_api.websocket_command({vol.Required("type"): WS_AUDIT_CLEAR})
@websocket_api.async_response
@_admin_only
async def _ws_audit_clear(hass, connection, msg, coordinator):
    coordinator.storage.clear_audit_log()
    await coordinator.storage.async_save()
    connection.send_result(msg["id"], {"cleared": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_UNDO_TRANSACTION,
        vol.Required("transaction_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_undo_transaction(hass, connection, msg, coordinator):
    await coordinator.async_undo_transaction(msg["transaction_id"])
    connection.send_result(msg["id"], {"undone": msg["transaction_id"]})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_CLONE_CHORE,
        vol.Required("chore_id"): str,
    }
)
@websocket_api.async_response
@_chore_manager
async def _ws_clone_chore(hass, connection, msg, coordinator):
    clone = await coordinator.async_clone_chore(msg["chore_id"])
    connection.send_result(msg["id"], {"id": clone.id})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_BULK_CHORE_ACTION,
        vol.Required("action"): vol.In(["delete", "enable", "disable", "reassign"]),
        vol.Required("chore_ids"): [str],
        vol.Optional("assigned_to"): [str],
    }
)
@websocket_api.async_response
@_chore_manager
async def _ws_bulk_chore_action(hass, connection, msg, coordinator):
    count = await coordinator.async_bulk_chore_action(
        msg["action"],
        msg["chore_ids"],
        msg.get("assigned_to"),
    )
    connection.send_result(msg["id"], {"count": count})


_WEEKDAY_NAMES = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

# "Edit selected" on the Earn page (#1174): only the keys sent are changed.
_BULK_EDIT_CHANGES_SCHEMA = vol.Schema(
    {
        vol.Optional("points"): vol.All(int, vol.Range(min=0, max=1000000)),
        vol.Optional("assigned_to"): vol.All([str], vol.Length(max=100)),
        vol.Optional("requires_approval"): bool,
        vol.Optional("time_category"): vol.All(str, vol.Length(min=1, max=64)),
        # One-offs need a date, so they stay a one-at-a-time edit.
        vol.Optional("schedule_mode"): vol.In(["specific_days", "recurring"]),
        vol.Optional("due_days"): vol.All([vol.In(_WEEKDAY_NAMES)], vol.Length(max=7)),
        vol.Optional("recurrence"): _recurrence,
        vol.Optional("recurrence_day"): vol.All(str, vol.Length(max=20)),
        vol.Optional("room"): _CHORE_ROOM,
    }
)


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_BULK_EDIT_CHORES,
        vol.Required("chore_ids"): vol.All([str], vol.Length(min=1, max=500)),
        vol.Required("changes"): _BULK_EDIT_CHANGES_SCHEMA,
    }
)
@websocket_api.async_response
@_chore_manager
async def _ws_bulk_edit_chores(hass, connection, msg, coordinator):
    try:
        result = await coordinator.async_bulk_edit_chores(msg["chore_ids"], dict(msg["changes"]))
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_format", str(err), **error_translation(err))
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_GIFT_POINTS,
        vol.Required("from_child_id"): str,
        vol.Required("to_child_id"): str,
        vol.Required("points"): vol.All(int, vol.Range(min=1, max=MAX_POINTS_PER_ACTION)),
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_gift_points(hass, connection, msg, coordinator):
    await coordinator.async_gift_points(msg["from_child_id"], msg["to_child_id"], msg["points"])
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_REQUEST_SWAP,
        vol.Required("chore_id"): str,
        vol.Required("requester_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_request_swap(hass, connection, msg, coordinator):
    rid = await coordinator.async_request_swap(msg["chore_id"], msg["requester_id"])
    connection.send_result(msg["id"], {"id": rid})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_APPROVE_SWAP,
        vol.Required("request_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_approve_swap(hass, connection, msg, coordinator):
    await coordinator.async_approve_swap(msg["request_id"])
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_REJECT_SWAP,
        vol.Required("request_id"): str,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_reject_swap(hass, connection, msg, coordinator):
    await coordinator.async_reject_swap(msg["request_id"])
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command({vol.Required("type"): WS_CONFIG_EXPORT})
@websocket_api.async_response
@_admin_only
async def _ws_config_export(hass, connection, msg, coordinator):
    connection.send_result(msg["id"], coordinator.export_config())


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_CONFIG_IMPORT,
        vol.Required("payload"): dict,
    }
)
@websocket_api.async_response
@_admin_only
async def _ws_config_import(hass, connection, msg, coordinator):
    await coordinator.async_import_config(msg["payload"])
    connection.send_result(msg["id"], {"imported": True})


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

_COMMANDS = (
    _ws_get_state,
    _ws_audit_list,
    _ws_audit_clear,
    _ws_undo_transaction,
    _ws_add_child,
    _ws_update_child,
    _ws_apply_child_stage,
    _ws_remove_child,
    _ws_list_ha_users,
    _ws_add_chore,
    _ws_update_chore,
    _ws_remove_chore,
    _ws_clone_chore,
    _ws_scheduled_list,
    _ws_scheduled_add,
    _ws_scheduled_remove,
    _ws_report_fairness,
    _ws_report_friction,
    _ws_report_projection,
    _ws_report_health,
    _ws_feedback_info,
    _ws_report_quality,
    _ws_report_moods,
    _ws_templates_export,
    _ws_templates_import,
    _ws_print_chart,
    _ws_bulk_chore_action,
    _ws_bulk_edit_chores,
    _ws_gift_points,
    _ws_request_swap,
    _ws_approve_swap,
    _ws_reject_swap,
    _ws_config_export,
    _ws_config_import,
    _ws_add_reward,
    _ws_update_reward,
    _ws_remove_reward,
    _ws_create_quest,
    _ws_update_quest,
    _ws_delete_quest,
    _ws_update_avatar_catalog,
    _ws_set_child_avatar,
    _ws_create_challenge,
    _ws_bounty_post,
    _ws_bounty_update,
    _ws_bounty_remove,
    _ws_bounty_release,
    _ws_update_challenge,
    _ws_delete_challenge,
    _ws_add_penalty,
    _ws_update_penalty,
    _ws_remove_penalty,
    _ws_apply_penalty,
    _ws_add_bonus,
    _ws_update_bonus,
    _ws_remove_bonus,
    _ws_apply_bonus,
    _ws_add_task_group,
    _ws_update_task_group,
    _ws_remove_task_group,
    _ws_add_custom_sound,
    _ws_rename_custom_sound,
    _ws_remove_custom_sound,
    _ws_update_settings,
    _ws_complete_bonus_subtask,
    _ws_approve_chore,
    _ws_approve_all_chores,
    _ws_reject_chore,
    _ws_approve_reward,
    _ws_reject_reward,
    _ws_parent_complete_chore,
    _ws_day_completions,
    _ws_set_chore_order,
    _ws_set_global_chore_order,
    _ws_restart_chore_training,
    _ws_sort_chore_orders,
    _ws_add_chores_bulk,
    _ws_templates_list,
    _ws_templates_get,
    _ws_templates_apply,
    _ws_templates_save_from,
    _ws_templates_create,
    _ws_templates_update,
    _ws_templates_delete,
    ws_notif_get_state,
    ws_notif_set_master,
    ws_notif_set_route,
    ws_notif_set_child_notify,
    ws_notif_set_child_quiet,
    ws_notif_upsert_parent,
    ws_notif_delete_parent,
    ws_notif_upsert_custom,
    ws_notif_delete_custom,
    ws_notif_list_notify,
    ws_notif_set_streak_cutoff,
    ws_notif_send_test,
    ws_notif_set_escalation,
    ws_notif_set_presence_arrival,
    ws_notif_set_nav_url,
    ws_notif_set_group,
    ws_notif_set_photo_approval,
    ws_cal_get_url,
    ws_cal_regen_token,
)


def async_register_websocket_commands(hass: HomeAssistant) -> None:
    """Register all TaskMate WebSocket commands. Idempotent."""
    if hass.data.get(DOMAIN, {}).get(WS_REGISTERED):
        _LOGGER.debug("TaskMate WS commands already registered, skipping")
        return
    # Imported here: kiosk.py, websocket_recaps.py and websocket_auctions.py
    # build on this module's _admin_only / _get_coordinator helpers.
    from .kiosk import KIOSK_COMMANDS
    from .websocket_auctions import AUCTION_COMMANDS
    from .websocket_boosts import BOOST_COMMANDS
    from .websocket_boss import BOSS_COMMANDS
    from .websocket_choice_sets import CHOICE_SET_COMMANDS
    from .websocket_chore_extras import CHORE_EXTRA_COMMANDS
    from .websocket_family_style import FAMILY_STYLE_COMMANDS
    from .websocket_give_jar import GIVE_JAR_COMMANDS
    from .websocket_home_away import HOME_AWAY_COMMANDS
    from .websocket_house_celebrations import HOUSE_CELEBRATION_COMMANDS
    from .websocket_household import HOUSEHOLD_COMMANDS
    from .websocket_inspections import INSPECTION_COMMANDS
    from .websocket_panel_tools import PANEL_TOOL_COMMANDS
    from .websocket_pet_shop import PET_SHOP_COMMANDS
    from .websocket_planner import PLANNER_COMMANDS
    from .websocket_raffles import RAFFLE_COMMANDS
    from .websocket_recaps import RECAP_COMMANDS
    from .websocket_rewards_extra import REWARD_EXTRA_COMMANDS
    from .websocket_setup import SETUP_COMMANDS
    from .websocket_skills import SKILL_COMMANDS
    from .websocket_tour import TOUR_COMMANDS

    extra = (
        *KIOSK_COMMANDS,
        *RECAP_COMMANDS,
        *INSPECTION_COMMANDS,
        *SETUP_COMMANDS,
        *AUCTION_COMMANDS,
        *RAFFLE_COMMANDS,
        *GIVE_JAR_COMMANDS,
        *BOOST_COMMANDS,
        *BOSS_COMMANDS,
        *HOUSEHOLD_COMMANDS,
        *PANEL_TOOL_COMMANDS,
        *REWARD_EXTRA_COMMANDS,
        *CHORE_EXTRA_COMMANDS,
        *CHOICE_SET_COMMANDS,
        *PET_SHOP_COMMANDS,
        *PLANNER_COMMANDS,
        *HOME_AWAY_COMMANDS,
        *TOUR_COMMANDS,
        *FAMILY_STYLE_COMMANDS,
        *SKILL_COMMANDS,
        *HOUSE_CELEBRATION_COMMANDS,
    )
    for cmd in (*_COMMANDS, *extra):
        websocket_api.async_register_command(hass, cmd)
    hass.data.setdefault(DOMAIN, {})[WS_REGISTERED] = True
    _LOGGER.info("Registered %d TaskMate WebSocket commands", len(_COMMANDS) + len(extra))
