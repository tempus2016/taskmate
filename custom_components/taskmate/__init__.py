"""TaskMate - Family Chore Manager for Home Assistant."""

from __future__ import annotations

import copy
import logging
from datetime import timedelta
from functools import wraps
from pathlib import Path

import voluptuous as vol
import yaml
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_set_service_schema
from homeassistant.util import dt as dt_util

from . import authz, photos
from .chore_services import CHORE_SERVICES, async_register_chore_services, resolve_children
from .chore_services import ROTATION_FIELDS as CHORE_ROTATION_FIELDS
from .chore_services import SCHEDULE_FIELDS as CHORE_SCHEDULE_FIELDS
from .const import (
    ATTR_AS_PARENT,
    ATTR_AWARDED_BADGE_ID,
    ATTR_BADGE_ASSIGNED_TO,
    ATTR_BADGE_COMBINATOR,
    ATTR_BADGE_CRITERIA,
    ATTR_BADGE_DESCRIPTION,
    ATTR_BADGE_ENABLED,
    ATTR_BADGE_ICON,
    ATTR_BADGE_ID,
    ATTR_BADGE_NAME,
    ATTR_BADGE_NOTIFY_ON_EARN,
    ATTR_BADGE_POINT_BONUS,
    ATTR_BADGE_TIER,
    ATTR_BONUS_ASSIGNED_TO,
    ATTR_BONUS_DESCRIPTION,
    ATTR_BONUS_ICON,
    ATTR_BONUS_ID,
    ATTR_BONUS_NAME,
    ATTR_BONUS_POINTS,
    ATTR_BONUS_SUBTASK_ID,
    ATTR_CHILD_ID,
    ATTR_CHORE_ASSIGNED_TO,
    ATTR_CHORE_DESCRIPTION,
    ATTR_CHORE_EXPIRES_IN_MINUTES,
    ATTR_CHORE_ID,
    ATTR_CHORE_NAME,
    ATTR_CHORE_ONE_SHOT,
    ATTR_CHORE_ORDER,
    ATTR_CHORE_POINTS,
    ATTR_CHORE_REQUIRES_APPROVAL,
    ATTR_CHORE_SPEED_BONUS_POINTS,
    ATTR_CHORE_TIME_CATEGORY,
    ATTR_PENALTY_ASSIGNED_TO,
    ATTR_PENALTY_DESCRIPTION,
    ATTR_PENALTY_ICON,
    ATTR_PENALTY_ID,
    ATTR_PENALTY_NAME,
    ATTR_PENALTY_POINTS,
    ATTR_POINTS,
    ATTR_REASON,
    ATTR_REWARD_ID,
    ATTR_SOUND,
    BADGE_TIERS,
    BOUNTY_CLAIM_HOURS_MAX,
    BOUNTY_DESCRIPTION_MAX_LENGTH,
    BOUNTY_POINTS_MAX,
    BOUNTY_TITLE_MAX_LENGTH,
    CHORE_SUGGESTED_POINTS_MAX,
    CONF_TASK_GROUP_CHORE_IDS,
    CONF_TASK_GROUP_ID,
    CONF_TASK_GROUP_NAME,
    CONF_TASK_GROUP_POLICY,
    DEFAULT_DIFFICULTY,
    DIFFICULTY_TIERS,
    DOMAIN,
    EVENT_PREVIEW_SOUND,
    MAX_POINTS_PER_ACTION,
    SERVICE_ADD_BONUS,
    SERVICE_ADD_CHORE,
    SERVICE_ADD_PENALTY,
    SERVICE_ADD_POINTS,
    SERVICE_ADD_TASK_GROUP,
    SERVICE_ADJUST_STREAK_FREEZES,
    SERVICE_ALLOCATE_POINTS_TO_POOL,
    SERVICE_APPLY_BONUS,
    SERVICE_APPLY_MANDATORY_PENALTY,
    SERVICE_APPLY_PENALTY,
    SERVICE_APPROVE_ALL_CHORES,
    SERVICE_APPROVE_CHORE,
    SERVICE_APPROVE_REWARD,
    SERVICE_APPROVE_SWAP,
    SERVICE_CHOOSE_AVATAR,
    SERVICE_CLAIM_BOUNTY,
    SERVICE_CLAIM_REWARD,
    SERVICE_CLEAR_HANDOVER_NOTE,
    SERVICE_COMPLETE_BONUS_SUBTASK,
    SERVICE_COMPLETE_BOUNTY,
    SERVICE_COMPLETE_CHORE,
    SERVICE_COMPLETE_NEXT_CHORE,
    SERVICE_DISMISS_ALL_MANDATORY_CHORES,
    SERVICE_DISMISS_MANDATORY_CHORE,
    SERVICE_GIFT_POINTS,
    SERVICE_GIVE_BACK_BOUNTY,
    SERVICE_GIVE_CHORE_AGAIN,
    SERVICE_LEAVE_TEAM_CHORE,
    SERVICE_PAUSE_TIMED_TASK,
    SERVICE_POST_BOUNTY,
    SERVICE_POSTPONE_MANDATORY_CHORE,
    SERVICE_PREVIEW_SOUND,
    SERVICE_READ_ALOUD,
    SERVICE_RECORD_ALLOWANCE_PAYOUT,
    SERVICE_RECORD_MONEY_ENTRY,
    SERVICE_REJECT_CHORE,
    SERVICE_REJECT_REWARD,
    SERVICE_REJECT_SWAP,
    SERVICE_REMOVE_BONUS,
    SERVICE_REMOVE_BOUNTY,
    SERVICE_REMOVE_PENALTY,
    SERVICE_REMOVE_POINTS,
    SERVICE_REMOVE_TASK_GROUP,
    SERVICE_REQUEST_SWAP,
    SERVICE_SET_CHORE_MANUAL_START,
    SERVICE_SET_CHORE_ORDER,
    SERVICE_SET_CHORE_STEP,
    SERVICE_SKIP_CHORE,
    SERVICE_SPIN_ROULETTE,
    SERVICE_START_TIMED_TASK,
    SERVICE_STOP_TIMED_TASK,
    SERVICE_TEST_NOTIFICATION,
    SERVICE_UNDO_CHORE,
    SERVICE_UNDO_CHORE_APPROVAL,
    SERVICE_UNDO_TRANSACTION,
    SERVICE_UPDATE_BONUS,
    SERVICE_UPDATE_BOUNTY,
    SERVICE_UPDATE_PENALTY,
    SERVICE_UPDATE_TASK_GROUP,
    TASK_GROUP_POLICIES,
    TEAM_POINTS_MODES,
    TEAM_SIZE_MAX,
    TIME_CATEGORIES,
)
from .coordinator import TaskMateCoordinator
from .errors import TaskMateError
from .frontend import async_register_cards, async_register_frontend
from .models import (
    CHORE_ROOM_MAX_LENGTH,
    PRAISE_NOTE_MAX,
    REJECT_REASON_MAX,
    Badge,
    BadgeCriterion,
    validate_chore_times,
)
from .panel import async_register_panel, panel_requires_admin
from .websocket import async_register_websocket_commands

_LOGGER = logging.getLogger(__name__)

# A points amount or a price in a service call.
_POINTS = vol.All(cv.positive_int, vol.Range(max=MAX_POINTS_PER_ACTION))

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BUTTON,
    Platform.BINARY_SENSOR,
    Platform.CALENDAR,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.TODO,
    Platform.EVENT,
]

# Track if services are registered
SERVICES_REGISTERED = "services_registered"


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up TaskMate from a config entry."""
    hass.data.setdefault(DOMAIN, {})

    coordinator = TaskMateCoordinator(hass, entry.entry_id)
    await coordinator.async_initialize()

    # Store initial settings from config entry only on first setup
    # (when storage has never been written yet). Once storage exists, the user
    # controls these values via Settings — never overwrite on restart.
    if not coordinator.storage.is_initial_setup_done():
        if entry.data.get("points_name"):
            coordinator.storage.set_points_name(entry.data["points_name"])
        if entry.data.get("points_icon"):
            coordinator.storage.set_points_icon(entry.data["points_icon"])
        coordinator.storage.mark_initial_setup_done()
    await coordinator.storage.async_save()

    hass.data[DOMAIN][entry.entry_id] = coordinator

    @callback
    def _on_mobile_action(event):
        hass.async_create_task(coordinator.notifications.handle_mobile_action(event))

    coordinator._unsub_mobile_action = hass.bus.async_listen(
        "mobile_app_notification_action",
        _on_mobile_action,
    )

    # Register frontend static paths
    await async_register_frontend(hass)

    # Register and version-update Lovelace resources on every startup.
    # Only TaskMate's own resources (/taskmate/*) are ever touched.
    await async_register_cards(hass)

    # Register the standalone admin panel (sidebar entry at /taskmate)
    # and the WebSocket commands it talks to.
    await async_register_panel(hass, require_admin=panel_requires_admin(coordinator.storage))
    async_register_websocket_commands(hass)

    # Conversation/voice intents (FEAT-12). Lazy import so a missing conversation
    # stack never blocks setup.
    try:
        from .intents import async_setup_intents

        async_setup_intents(hass)
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("TaskMate intents not registered: %s", err)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Outgoing events (MQTT / webhook). Listens to nothing until an admin
    # switches it on; never let it block setup.
    try:
        from .outgoing_events import async_setup_outgoing_events

        async_setup_outgoing_events(hass, entry.entry_id, coordinator)
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Could not start outgoing events")

    # Entities of children deleted before #946 stayed in the registry. Never
    # let the sweep block setup.
    try:
        coordinator.async_prune_orphan_child_entities()
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Could not prune entities of deleted children")
    # Likewise the buttons of chores/rewards deleted before #960.
    try:
        coordinator.async_prune_orphan_button_entities()
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Could not prune buttons of deleted chores or rewards")

    # Register services (only once)
    if not hass.data[DOMAIN].get(SERVICES_REGISTERED):
        await _async_register_services(hass)
        hass.data[DOMAIN][SERVICES_REGISTERED] = True

    # Pre-load services.yaml off the event loop so the @callback below
    # never has to do blocking disk I/O.
    await hass.async_add_executor_job(_load_base_descriptions)

    _async_update_service_descriptions(hass)
    coordinator.async_add_listener(lambda: _async_update_service_descriptions(hass))

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    coordinator = hass.data[DOMAIN].get(entry.entry_id)
    from .outgoing_events import async_unload_outgoing_events

    async_unload_outgoing_events(hass, entry.entry_id)
    if coordinator:
        if hasattr(coordinator, "_unsub_mobile_action") and coordinator._unsub_mobile_action:
            coordinator._unsub_mobile_action()
        await coordinator.async_shutdown()

    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        hass.data[DOMAIN].pop(entry.entry_id)

        # If no more entries, unregister services. Count only coordinator
        # instances — hass.data[DOMAIN] also holds bookkeeping flags.
        remaining_entries = [value for value in hass.data[DOMAIN].values() if isinstance(value, TaskMateCoordinator)]
        if not remaining_entries:
            _async_unregister_services(hass)
            hass.data[DOMAIN][SERVICES_REGISTERED] = False

    return unload_ok


def _get_coordinator(hass: HomeAssistant) -> TaskMateCoordinator | None:
    """Get the first available coordinator."""
    for key, value in hass.data.get(DOMAIN, {}).items():
        if key != SERVICES_REGISTERED and isinstance(value, TaskMateCoordinator):
            return value
    return None


_DYNAMIC_SELECTOR_FIELDS: dict[str, str] = {
    "child_id": "get_children",
    "chore_id": "get_chores",
    "reward_id": "get_rewards",
    "penalty_id": "get_penalties",
    "bonus_id": "get_bonuses",
    "group_id": "get_task_groups",
    "wish_id": "get_wishes",
}

_BASE_SERVICE_DESCRIPTIONS: dict | None = None


def _load_base_descriptions() -> dict:
    """Load and cache the static services.yaml descriptions."""
    global _BASE_SERVICE_DESCRIPTIONS
    if _BASE_SERVICE_DESCRIPTIONS is None:
        path = Path(__file__).parent / "services.yaml"
        with open(path, encoding="utf-8") as fh:
            _BASE_SERVICE_DESCRIPTIONS = yaml.safe_load(fh) or {}
    return _BASE_SERVICE_DESCRIPTIONS


@callback
def _async_update_service_descriptions(hass: HomeAssistant) -> None:
    """Patch service descriptions with dynamic select options from storage."""
    coordinator = _get_coordinator(hass)
    if not coordinator:
        return

    # PERF-4: the dynamic selectors mirror children/chores/rewards/etc., which
    # only change via a save (bumping storage.data_version). Use that as the
    # fingerprint and short-circuit BEFORE hydrating every entity from its dict
    # + repr()-ing them — both of which previously ran on every listener fire.
    fingerprint = coordinator.storage.data_version
    domain_data = hass.data.setdefault(DOMAIN, {})
    if domain_data.get("_service_desc_fingerprint") == fingerprint:
        return
    domain_data["_service_desc_fingerprint"] = fingerprint

    options: dict[str, list[dict[str, str]]] = {}
    for field, getter in _DYNAMIC_SELECTOR_FIELDS.items():
        entities = getattr(coordinator.storage, getter)()
        options[field] = [{"label": e.name, "value": e.id} for e in entities]

    base = _load_base_descriptions()

    for service_name, service_desc in base.items():
        fields = service_desc.get("fields", {})
        if not any(f in _DYNAMIC_SELECTOR_FIELDS for f in fields):
            continue

        patched = copy.deepcopy(service_desc)
        for field_name, field_desc in patched.get("fields", {}).items():
            if field_name in options and options[field_name]:
                field_desc["selector"] = {
                    "select": {
                        "options": options[field_name],
                        "custom_value": True,
                    }
                }

        async_set_service_schema(hass, DOMAIN, service_name, patched)


async def _async_require_admin(hass: HomeAssistant, call: ServiceCall) -> None:
    """Reject user-initiated service calls that aren't from an admin.

    Calls without a user context (automations, scripts, schedules) pass
    through; user-initiated calls must come from an admin, matching the
    admin gate on the panel's WebSocket commands.
    """
    if call.context.user_id:
        user = await hass.auth.async_get_user(call.context.user_id)
        if user is None or not user.is_admin:
            raise Unauthorized(context=call.context)


async def _async_require_parent(hass: HomeAssistant, call: ServiceCall) -> None:
    """Reject user-initiated calls that aren't from an admin or a TaskMate parent.

    Day-to-day parent actions (approve/reject, gift/adjust points, apply a
    bonus or penalty, confirm rewards/allowance, award badges,
    complete-as-parent) accept non-admin HA users listed in ``parent_user_ids``
    (issue #661). Context-less calls (automations, scripts) pass. Structural
    config — including *defining* bonuses and penalties — stays on
    ``_async_require_admin``; only applying an existing one is a parent action
    (issue #749).
    """
    if not call.context.user_id:
        return
    user = await hass.auth.async_get_user(call.context.user_id)
    if user is None:
        raise Unauthorized(context=call.context)
    if user.is_admin:
        return
    coordinator = _get_coordinator(hass)
    parent_ids = coordinator.storage.get_parent_user_ids() if coordinator else []
    if call.context.user_id in parent_ids:
        return
    raise Unauthorized(context=call.context)


# A child's account may drive this many child-facing service calls a minute.
# Nobody taps that fast; a script hammering complete_chore / request_help /
# choose_avatar does, and every one of those calls refreshes the coordinator
# and may push a parent's phone. Parents, admins and automations are exempt.
CHILD_SERVICE_RATE_LIMIT = 120
CHILD_SERVICE_RATE_WINDOW_SECONDS = 60

_AUDIT_TARGET_KEYS = (
    "chore_id",
    "reward_id",
    "penalty_id",
    "bonus_id",
    "badge_id",
    "task_group_id",
    "miss_id",
    "claim_id",
    "transaction_id",
    "type_id",
    "wish_id",
    "bounty_id",
    "inspection_id",
)


async def _async_record_service_audit(hass: HomeAssistant, call: ServiceCall, *, denied: bool = False) -> None:
    """Record a mutating service call in the admin audit log (SEC-3).

    The panel's WebSocket path audits every config change; the equivalent
    ``taskmate.*`` services did not, so point/penalty/chore mutations made via
    Dev Tools or automations left no trail. Best-effort: never block the action.
    ``denied`` records a call the authorisation gate refused — a child's
    account trying a parent action is exactly what the log is for.
    """
    coordinator = _get_coordinator(hass)
    if not coordinator:
        return
    user_id = call.context.user_id or ""
    user_name = ""
    if user_id:
        try:
            user = await hass.auth.async_get_user(user_id)
            user_name = user.name if user else ""
        except Exception:  # noqa: BLE001 - audit must never break the action
            user_name = ""
    target = ""
    cid = call.data.get(ATTR_CHILD_ID) or call.data.get("child_id") or call.data.get("to_child_id")
    if cid:
        child = coordinator.get_child(cid)
        target = getattr(child, "name", "") or str(cid)
    else:
        for key in _AUDIT_TARGET_KEYS:
            if call.data.get(key):
                target = f"{key}={call.data[key]}"
                break
    action = f"service.{call.service}" + (" (denied)" if denied else "")
    try:
        await coordinator.async_record_audit(user_id, user_name, action, target)
    except Exception:  # noqa: BLE001 - audit must never break the action
        _LOGGER.debug("Failed to record service audit for %s", call.service, exc_info=True)


def _valid_sound(value: str) -> str:
    """Validate a preview_sound name: a built-in, or an uploaded custom sound (#856).

    Replaces a plain ``vol.In(COMPLETION_SOUND_OPTIONS)``, which could not see
    custom sounds because they are created at runtime.
    """
    from .const import is_valid_completion_sound

    if is_valid_completion_sound(value):
        return value
    raise vol.Invalid(f"Unknown completion sound: {value}")


def _safe(handler):
    """Surface coordinator validation errors as clean service errors.

    Coordinator methods raise ``ValueError`` for bad or rejected input (unknown
    id, locked avatar, insufficient balance, swap not allowed, ...). Left
    unhandled those reach the caller as an unhandled error + a full traceback in
    the log. Re-raise as ``ServiceValidationError`` so a frontend/WebSocket
    caller (the cards, the admin panel, Dev Tools) gets a clean failure result
    with the human-readable message and no traceback is logged.
    ``ServiceValidationError`` is not a ``ValueError``, so a handler that already
    raises it (e.g. complete_chore) passes through untouched.
    """

    @wraps(handler)
    async def wrapped(call: ServiceCall) -> None:
        try:
            await handler(call)
        except ValueError as err:
            # A TaskMateError is already a translated ServiceValidationError.
            if isinstance(err, ServiceValidationError):
                raise
            raise ServiceValidationError(str(err)) from err

    return wrapped


async def _async_require_linked_child(hass: HomeAssistant, call: ServiceCall, coordinator, child_id: str) -> None:
    """Restrict a child's self-service call to that child's linked HA user.

    Opt-in: only enforced when the child has a ``linked_user_id`` set. Children
    with no link keep the default open/kiosk behaviour (any user, e.g. a shared
    tablet). Admins, TaskMate parents and context-less calls (automations,
    scripts) always pass.
    """
    user_id = call.context.user_id
    if not user_id:
        return
    child = coordinator.get_child(child_id)
    linked = getattr(child, "linked_user_id", "") if child else ""
    if linked == user_id:
        return
    user = await hass.auth.async_get_user(user_id)
    if user is not None and user.is_admin:
        return
    # A configured TaskMate parent may act for any child, linked or not (#1291).
    if user_id in (coordinator.storage.get_parent_user_ids() or []):
        return
    if linked:
        # Target child is linked to a different user and caller isn't admin or parent.
        raise Unauthorized(context=call.context)
    # Target child is unlinked (kiosk). A user who is themselves linked to a
    # *different* child must not act through an unlinked child (SEC-4); truly
    # unlinked/anonymous callers keep the open kiosk behaviour.
    others = coordinator.storage.get_children() or []
    if any(getattr(c, "linked_user_id", "") == user_id for c in others):
        raise Unauthorized(context=call.context)
    # Strict mode: households where every child has their own HA login can
    # require a link, so an unlinked child profile is no longer an open door
    # for any authenticated user. Parents already passed above.
    if coordinator.storage.get_require_linked_child():
        raise Unauthorized(context=call.context)


async def _async_register_services(hass: HomeAssistant) -> None:
    """Register TaskMate services."""

    def _admin(handler):
        """Wrap a service handler so only admins (or context-less calls) run it."""

        @wraps(handler)
        async def wrapped(call: ServiceCall) -> None:
            try:
                await _async_require_admin(hass, call)
                await handler(call)
            except Unauthorized:
                await _async_record_service_audit(hass, call, denied=True)
                raise
            await _async_record_service_audit(hass, call)

        # Compose with _safe so admin handlers also convert coordinator
        # ValueErrors into clean validation errors. The admin gate raises
        # Unauthorized (not ValueError), so it is unaffected and still 401s.
        return _safe(wrapped)

    # The same sliding window the photo upload uses, keyed by HA user id.
    child_calls = photos.UploadRateLimiter(CHILD_SERVICE_RATE_LIMIT, CHILD_SERVICE_RATE_WINDOW_SECONDS)

    async def _async_check_child_rate(call: ServiceCall) -> None:
        """Refuse (and record) a user account's call once it is over the window."""
        user_id = call.context.user_id
        if not user_id or not child_calls.check(user_id):
            return
        # Over the cap. A parent or admin driving a bulk script is not what
        # the brake is for; only a non-parent account is slowed.
        if await authz.async_context_is_parent(hass, _get_coordinator(hass), call.context):
            return
        await _async_record_service_audit(hass, call, denied=True)
        raise TaskMateError("rate_limited")

    def _audited(handler):
        """Wrap a child-facing handler so its mutation is recorded too.

        Only the admin and parent wrappers used to audit. Everything a child
        can drive — completing a chore, claiming a reward, allocating points —
        therefore left no trail at all, which is exactly the set of actions
        worth being able to review. The guards stay inside each handler; this
        only adds the record, and the per-account brake above it.
        """

        @wraps(handler)
        async def wrapped(call: ServiceCall) -> None:
            await _async_check_child_rate(call)
            try:
                await handler(call)
            except Unauthorized:
                await _async_record_service_audit(hass, call, denied=True)
                raise
            await _async_record_service_audit(hass, call)

        return _safe(wrapped)

    def _parent(handler):
        """Like _admin, but also allows non-admin users in parent_user_ids (#661).

        Used for day-to-day parent actions. Structural config keeps _admin.
        """

        @wraps(handler)
        async def wrapped(call: ServiceCall) -> None:
            try:
                await _async_require_parent(hass, call)
                await handler(call)
            except Unauthorized:
                await _async_record_service_audit(hass, call, denied=True)
                raise
            await _async_record_service_audit(hass, call)

        return _safe(wrapped)

    def _chore_admin(handler):
        """Like _admin, but also allows listed parents when Settings lets
        parents manage chores (#1324). Used for adding, editing and deleting
        chores; every other definition keeps _admin.
        """

        @wraps(handler)
        async def wrapped(call: ServiceCall) -> None:
            try:
                if not await authz.async_context_manages_chores(hass, _get_coordinator(hass), call.context):
                    raise Unauthorized(context=call.context)
                await handler(call)
            except Unauthorized:
                await _async_record_service_audit(hass, call, denied=True)
                raise
            await _async_record_service_audit(hass, call)

        return _safe(wrapped)

    async def handle_complete_chore(call: ServiceCall) -> None:
        """Handle the complete_chore service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        chore_id = call.data[ATTR_CHORE_ID]
        child_id = call.data[ATTR_CHILD_ID]
        as_parent = call.data.get(ATTR_AS_PARENT, False)
        completed_date = call.data.get("completed_date")
        if completed_date is not None:
            # Logging a job for an earlier day is a grown-up's correction, never
            # a child's: it is always parent-gated and always approved.
            await _async_require_parent(hass, call)
            try:
                await coordinator.async_complete_chore_on_date(chore_id, child_id, completed_date)
            except ValueError as err:
                if isinstance(err, ServiceValidationError):
                    raise
                raise ServiceValidationError(str(err)) from err
            return
        if as_parent:
            # Completing on behalf of a child (auto-approve + instant award) is a
            # parent privilege. Enforce it on the backend, not just by hiding the
            # control in the UI — the service is callable by any authenticated
            # user. Admins and listed non-admin parents (#661) may do this;
            # normal child self-completion (as_parent omitted) stays open.
            await _async_require_parent(hass, call)
        else:
            await _async_require_linked_child(hass, call, coordinator, child_id)
        try:
            await coordinator.async_complete_chore(
                chore_id,
                child_id,
                as_parent=as_parent,
                photo_url=call.data.get("photo_url", ""),
                note=call.data.get("note", ""),
                suggested_points=call.data.get("suggested_points", 0),
                quantity=call.data.get("quantity", 0),
                time_id=call.data.get("time_id", ""),
                handover_note=call.data.get("handover_note", ""),
            )
        except ValueError as err:
            # Only genuinely bad input (unknown chore/child) raises now — expected
            # soft rejections (daily limit, race lost, not-your-turn) are silent
            # no-ops inside the coordinator. Surface real errors as a clean
            # validation error rather than an unhandled 500 + traceback.
            if isinstance(err, ServiceValidationError):
                raise
            raise ServiceValidationError(str(err)) from err

    async def handle_complete_next_chore(call: ServiceCall) -> None:
        """Complete the child's next outstanding chore (#978), e.g. from a watch.

        "Next" is the child card's order (see watch.next_chore_for_child); chores
        that need a photo, a note, a timer or a team are skipped. The completion
        goes through the normal path, so approval rules apply exactly as if the
        child had tapped it. Nothing left to do is a quiet no-op, not an error —
        a watch button pressed once too often shouldn't raise an alert.
        """
        from .watch import next_chore_for_child

        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        child_id = call.data[ATTR_CHILD_ID]
        # The same gate as a child completing a chore for themselves.
        await _async_require_linked_child(hass, call, coordinator, child_id)
        if coordinator.get_child(child_id) is None:
            raise TaskMateError("child_not_found", child_id=child_id)
        chore = next_chore_for_child(coordinator, child_id)
        if chore is None:
            _LOGGER.debug("complete_next_chore: nothing left to complete for %s", child_id)
            return
        await coordinator.async_complete_chore(chore.id, child_id)

    async def handle_leave_team_chore(call: ServiceCall) -> None:
        """Take a child back out of a teamwork chore they joined (#928)."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        child_id = call.data[ATTR_CHILD_ID]
        # Same gate as completing: a child acts for themselves, parents for anyone.
        await _async_require_linked_child(hass, call, coordinator, child_id)
        await coordinator.async_leave_team_chore(call.data[ATTR_CHORE_ID], child_id)

    async def handle_set_chore_step(call: ServiceCall) -> None:
        """Tick or untick one step of a multipart chore for today (#1253)."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        child_id = call.data[ATTR_CHILD_ID]
        # Same gate as completing: a child acts for themselves, parents for anyone.
        await _async_require_linked_child(hass, call, coordinator, child_id)
        await coordinator.async_set_chore_step(
            call.data[ATTR_CHORE_ID], child_id, call.data["step_id"], call.data.get("done", True)
        )

    # ── Bounty board (#931) ───────────────────────────────────────────────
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

    async def handle_post_bounty(call: ServiceCall) -> None:
        """A parent posts a one-off job to the bounty board."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        extra = {k: call.data[k] for k in _BOUNTY_FIELDS if k in call.data and k not in ("title", "points")}
        await coordinator.async_post_bounty(call.data["title"], call.data["points"], **extra)

    async def handle_update_bounty(call: ServiceCall) -> None:
        """A parent edits a bounty (only points and expiry once it's claimed)."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        changes = {k: call.data[k] for k in _BOUNTY_FIELDS if k in call.data}
        await coordinator.async_update_bounty(call.data["bounty_id"], **changes)

    async def handle_remove_bounty(call: ServiceCall) -> None:
        """A parent takes a bounty off the board."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_remove_bounty(call.data["bounty_id"])

    async def handle_claim_bounty(call: ServiceCall) -> None:
        """A child claims a bounty — same linked-child gate as completing a chore."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        child_id = call.data[ATTR_CHILD_ID]
        await _async_require_linked_child(hass, call, coordinator, child_id)
        await coordinator.async_claim_bounty(call.data["bounty_id"], child_id)

    async def handle_give_back_bounty(call: ServiceCall) -> None:
        """The claimer hands a bounty back to the board."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        child_id = call.data[ATTR_CHILD_ID]
        await _async_require_linked_child(hass, call, coordinator, child_id)
        await coordinator.async_give_back_bounty(call.data["bounty_id"], child_id)

    async def handle_complete_bounty(call: ServiceCall) -> None:
        """The claimer marks their bounty done — it goes to the approval queue."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        child_id = call.data[ATTR_CHILD_ID]
        await _async_require_linked_child(hass, call, coordinator, child_id)
        await coordinator.async_complete_bounty(
            call.data["bounty_id"], child_id, photo_url=call.data.get("photo_url", "")
        )

    async def handle_complete_bonus_subtask(call: ServiceCall) -> None:
        """Handle the complete_bonus_subtask service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        chore_id = call.data[ATTR_CHORE_ID]
        bonus_subtask_id = call.data[ATTR_BONUS_SUBTASK_ID]
        child_id = call.data[ATTR_CHILD_ID]
        await _async_require_linked_child(hass, call, coordinator, child_id)
        await coordinator.async_complete_bonus_subtask(chore_id, bonus_subtask_id, child_id)

    async def handle_start_timed_task(call: ServiceCall) -> None:
        """Handle the start_timed_task service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await _async_require_linked_child(hass, call, coordinator, call.data[ATTR_CHILD_ID])
        await coordinator.async_start_timed_task(call.data[ATTR_CHORE_ID], call.data[ATTR_CHILD_ID])

    async def handle_pause_timed_task(call: ServiceCall) -> None:
        """Handle the pause_timed_task service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await _async_require_linked_child(hass, call, coordinator, call.data[ATTR_CHILD_ID])
        await coordinator.async_pause_timed_task(call.data[ATTR_CHORE_ID], call.data[ATTR_CHILD_ID])

    async def handle_stop_timed_task(call: ServiceCall) -> None:
        """Handle the stop_timed_task service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await _async_require_linked_child(hass, call, coordinator, call.data[ATTR_CHILD_ID])
        await coordinator.async_stop_timed_task(call.data[ATTR_CHORE_ID], call.data[ATTR_CHILD_ID])

    async def handle_approve_chore(call: ServiceCall) -> None:
        """Handle the approve_chore service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        completion_id = call.data["completion_id"]
        praise = {}
        if note := call.data.get("note", ""):
            # The praise is signed with the approving grown-up's HA name.
            user = await hass.auth.async_get_user(call.context.user_id) if call.context.user_id else None
            praise = {"note": note, "note_by": getattr(user, "name", "") or ""}
        await coordinator.async_approve_chore(
            completion_id, points=call.data.get("points"), rating=call.data.get("rating"), **praise
        )

    async def handle_approve_all_chores(call: ServiceCall) -> None:
        """Handle the approve_all_chores service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_approve_chores_bulk(call.data.get("completion_ids"), rating=call.data.get("rating"))

    async def handle_reject_chore(call: ServiceCall) -> None:
        """Handle the reject_chore service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        completion_id = call.data["completion_id"]
        await coordinator.async_reject_chore(completion_id, reason=call.data.get("reason", ""))

    async def handle_undo_chore(call: ServiceCall) -> None:
        """A child takes back their own chore inside the undo window (#918).

        The child is read from the stored completion, never from the call, and
        the linked-child rule is applied to that child — so one child can't
        undo a sibling's chore. The window and parent-review checks live in the
        coordinator. Parents keep reject_chore / undo_chore_approval.
        """
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        completion_id = call.data["completion_id"]
        completion = next((c for c in coordinator.storage.get_completions() if c.id == completion_id), None)
        if completion is None:
            raise TaskMateError("undo_already_undone")
        await _async_require_linked_child(hass, call, coordinator, completion.child_id)
        await coordinator.async_undo_chore(completion_id)

    async def handle_apply_mandatory_penalty(call: ServiceCall) -> None:
        """Handle apply_mandatory_penalty (deduct penalty for a missed mandatory chore)."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_apply_mandatory_penalty(call.data["miss_id"])

    async def handle_postpone_mandatory_chore(call: ServiceCall) -> None:
        """Handle postpone_mandatory_chore (give a missed mandatory chore another period)."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_postpone_mandatory_chore(call.data["miss_id"])

    async def handle_give_chore_again(call: ServiceCall) -> None:
        """Handle give_chore_again (one extra go at a chore for one child, #1429)."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_give_chore_again(
            call.data["chore_id"], call.data["child_id"], call.data.get("date"), mandatory=call.data["mandatory"]
        )

    async def handle_dismiss_mandatory_chore(call: ServiceCall) -> None:
        """Handle dismiss_mandatory_chore (clear a missed mandatory chore, no penalty)."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_dismiss_mandatory_chore(call.data["miss_id"])

    async def handle_dismiss_all_mandatory_chores(call: ServiceCall) -> None:
        """Handle dismiss_all_mandatory_chores (clear many misses at once, no penalty)."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_dismiss_all_mandatory_chores(call.data.get("miss_ids"))

    async def handle_clear_handover_note(call: ServiceCall) -> None:
        """Handle clear_handover_note (a parent removes the note left on a chore)."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_clear_handover_note(call.data[ATTR_CHORE_ID])

    async def handle_undo_transaction(call: ServiceCall) -> None:
        """Handle undo_transaction (reverse a penalty/bonus/manual/gift)."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_undo_transaction(call.data["transaction_id"])

    async def handle_undo_chore_approval(call: ServiceCall) -> None:
        """Handle undo_chore_approval (revert an approved completion to pending)."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_undo_chore_approval(call.data["completion_id"])

    async def handle_test_notification(call: ServiceCall) -> None:
        """Send a sample notification of the given type to its enabled routes."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.notifications.send_test(call.data["type_id"])

    async def handle_gift_points(call: ServiceCall) -> None:
        """Transfer spendable points from one child to another."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_gift_points(
            call.data["from_child_id"],
            call.data["to_child_id"],
            call.data["points"],
        )

    async def handle_adjust_streak_freezes(call: ServiceCall) -> None:
        """Grant (positive amount) or remove (negative) streak-freeze tokens (#925)."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_adjust_streak_freezes(call.data[ATTR_CHILD_ID], call.data["amount"])

    async def handle_record_allowance_payout(call: ServiceCall) -> None:
        """Record a parent-confirmed allowance payout (deduct points, log cash)."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_record_allowance_payout(
            call.data["child_id"],
            call.data["points"],
        )

    async def handle_record_money_entry(call: ServiceCall) -> None:
        """Real-money ledger: money handed over, or a manual plus or minus."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_record_money_entry(
            call.data["child_id"],
            call.data["type"],
            call.data["amount"],
            method=call.data.get("method", ""),
            note=call.data.get("note", ""),
            day=call.data.get("date"),
        )

    async def handle_request_swap(call: ServiceCall) -> None:
        """A child requests to take over today's rotation assignment of a chore."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        requester_id = call.data["requester_id"]
        # A parent may ask on a child's behalf (#1275), the same way they can
        # complete a chore for one. Everyone else goes through the linked-child
        # rule, so a child still can't request in a sibling's name.
        if not await authz.async_context_is_parent(hass, coordinator, call.context):
            await _async_require_linked_child(hass, call, coordinator, requester_id)
        await coordinator.async_request_swap(call.data["chore_id"], requester_id)

    async def handle_approve_swap(call: ServiceCall) -> None:
        """A parent approves a pending chore swap request (#1275)."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_approve_swap(call.data["request_id"])

    async def handle_reject_swap(call: ServiceCall) -> None:
        """A parent turns down a pending chore swap request (#1275)."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_reject_swap(call.data["request_id"])

    async def handle_read_aloud(call: ServiceCall) -> None:
        """Speak a child's outstanding chores to a media player (#684)."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await _async_require_linked_child(hass, call, coordinator, call.data[ATTR_CHILD_ID])
        # A child may have their own chore list read out; choosing the words is
        # a parent action. Otherwise any account that can act as a child could
        # make a speaker in the house say anything, at any hour.
        message = call.data.get("message", "")
        if message and not await authz.async_context_is_parent(hass, coordinator, call.context):
            _LOGGER.warning("Ignoring caller-supplied read_aloud message from a non-parent user")
            message = ""
        try:
            await coordinator.async_read_aloud(
                child_id=call.data[ATTR_CHILD_ID],
                media_player=call.data.get("media_player", ""),
                tts_entity=call.data.get("tts_entity", ""),
                message=message,
                context=call.context,
            )
        except ValueError as err:
            if isinstance(err, ServiceValidationError):
                raise
            raise ServiceValidationError(str(err)) from err

    async def handle_spin_roulette(call: ServiceCall) -> None:
        """A child spins for a random chore at a multiplier (#677)."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        child_id = call.data[ATTR_CHILD_ID]
        await _async_require_linked_child(hass, call, coordinator, child_id)
        try:
            await coordinator.async_spin_roulette(child_id)
        except ValueError as err:
            # Roulette off, no spins left, nothing to spin for — all normal
            # states the child should be told about, not server errors.
            if isinstance(err, ServiceValidationError):
                raise
            raise ServiceValidationError(str(err)) from err

    async def handle_choose_avatar(call: ServiceCall) -> None:
        """A child switches to an avatar they've unlocked."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        child_id = call.data[ATTR_CHILD_ID]
        await _async_require_linked_child(hass, call, coordinator, child_id)
        await coordinator.async_set_avatar(child_id, call.data["icon"], enforce_unlock=True)

    async def handle_reject_reward(call: ServiceCall) -> None:
        """Handle the reject_reward service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        claim_id = call.data["claim_id"]
        await coordinator.async_reject_reward(claim_id, reason=call.data.get("reason", ""))

    async def handle_claim_reward(call: ServiceCall) -> None:
        """Handle the claim_reward service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        reward_id = call.data[ATTR_REWARD_ID]
        child_id = call.data[ATTR_CHILD_ID]
        await _async_require_linked_child(hass, call, coordinator, child_id)
        # A gift for a sibling: the caller acts as the buyer, who pays.
        await coordinator.async_claim_reward(reward_id, child_id, call.data.get("recipient_id", "") or "")

    async def handle_approve_reward(call: ServiceCall) -> None:
        """Handle the approve_reward service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        claim_id = call.data["claim_id"]
        await coordinator.async_approve_reward(claim_id)

    async def handle_allocate_points_to_pool(call: ServiceCall) -> None:
        """Handle the allocate_points_to_pool service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        child_id = call.data[ATTR_CHILD_ID]
        reward_id = call.data[ATTR_REWARD_ID]
        points = call.data[ATTR_POINTS]
        await _async_require_linked_child(hass, call, coordinator, child_id)
        await coordinator.async_allocate_points_to_pool(child_id, reward_id, points)

    async def handle_add_points(call: ServiceCall) -> None:
        """Handle the add_points service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        child_id = call.data[ATTR_CHILD_ID]
        points = call.data[ATTR_POINTS]
        reason = call.data.get(ATTR_REASON, "")
        await coordinator.async_add_points(child_id, points, reason)

    async def handle_remove_points(call: ServiceCall) -> None:
        """Handle the remove_points service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        child_id = call.data[ATTR_CHILD_ID]
        points = call.data[ATTR_POINTS]
        reason = call.data.get(ATTR_REASON, "")
        await coordinator.async_remove_points(child_id, points, reason)

    async def handle_preview_sound(call: ServiceCall) -> None:
        """Handle the preview_sound service call — fires a browser event for the config-sounds card.

        Admin-gated like the rest of the sound configuration: the event plays
        on every open TaskMate browser, so it is a parent's button, not a
        child's.
        """
        sound = call.data.get(ATTR_SOUND, "coin")
        hass.bus.async_fire(EVENT_PREVIEW_SOUND, {"sound": sound})

    async def handle_set_chore_order(call: ServiceCall) -> None:
        """Handle the set_chore_order service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        child_id = call.data[ATTR_CHILD_ID]
        chore_order = call.data[ATTR_CHORE_ORDER]
        await coordinator.async_set_chore_order(child_id, chore_order)

    async def handle_add_penalty(call: ServiceCall) -> None:
        """Handle the add_penalty service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_add_penalty(
            name=call.data[ATTR_PENALTY_NAME],
            points=call.data[ATTR_PENALTY_POINTS],
            description=call.data.get(ATTR_PENALTY_DESCRIPTION, ""),
            icon=call.data.get(ATTR_PENALTY_ICON, "mdi:alert-circle-outline"),
            assigned_to=call.data.get(ATTR_PENALTY_ASSIGNED_TO, []),
        )

    async def handle_update_penalty(call: ServiceCall) -> None:
        """Handle the update_penalty service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        penalty_id = call.data[ATTR_PENALTY_ID]
        existing = coordinator.storage.get_penalty(penalty_id)
        if not existing:
            _LOGGER.error("Penalty %s not found", penalty_id)
            return
        existing.name = call.data.get(ATTR_PENALTY_NAME, existing.name)
        existing.points = call.data.get(ATTR_PENALTY_POINTS, existing.points)
        existing.description = call.data.get(ATTR_PENALTY_DESCRIPTION, existing.description)
        existing.icon = call.data.get(ATTR_PENALTY_ICON, existing.icon)
        existing.assigned_to = call.data.get(ATTR_PENALTY_ASSIGNED_TO, existing.assigned_to)
        await coordinator.async_update_penalty(existing)

    async def handle_remove_penalty(call: ServiceCall) -> None:
        """Handle the remove_penalty service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_remove_penalty(call.data[ATTR_PENALTY_ID])

    async def handle_apply_penalty(call: ServiceCall) -> None:
        """Handle the apply_penalty service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_apply_penalty(
            penalty_id=call.data[ATTR_PENALTY_ID],
            child_id=call.data[ATTR_CHILD_ID],
        )

    async def handle_add_bonus(call: ServiceCall) -> None:
        """Handle the add_bonus service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_add_bonus(
            name=call.data[ATTR_BONUS_NAME],
            points=call.data[ATTR_BONUS_POINTS],
            description=call.data.get(ATTR_BONUS_DESCRIPTION, ""),
            icon=call.data.get(ATTR_BONUS_ICON, "mdi:star-circle-outline"),
            assigned_to=call.data.get(ATTR_BONUS_ASSIGNED_TO, []),
        )

    async def handle_update_bonus(call: ServiceCall) -> None:
        """Handle the update_bonus service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        bonus_id = call.data[ATTR_BONUS_ID]
        existing = coordinator.storage.get_bonus(bonus_id)
        if not existing:
            _LOGGER.error("Bonus %s not found", bonus_id)
            return
        existing.name = call.data.get(ATTR_BONUS_NAME, existing.name)
        existing.points = call.data.get(ATTR_BONUS_POINTS, existing.points)
        existing.description = call.data.get(ATTR_BONUS_DESCRIPTION, existing.description)
        existing.icon = call.data.get(ATTR_BONUS_ICON, existing.icon)
        existing.assigned_to = call.data.get(ATTR_BONUS_ASSIGNED_TO, existing.assigned_to)
        await coordinator.async_update_bonus(existing)

    async def handle_remove_bonus(call: ServiceCall) -> None:
        """Handle the remove_bonus service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_remove_bonus(call.data[ATTR_BONUS_ID])

    async def handle_apply_bonus(call: ServiceCall) -> None:
        """Handle the apply_bonus service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_apply_bonus(
            bonus_id=call.data[ATTR_BONUS_ID],
            child_id=call.data[ATTR_CHILD_ID],
        )

    async def handle_skip_chore(call: ServiceCall) -> None:
        """Handle the skip_chore service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        try:
            await coordinator.async_skip_chore(call.data[ATTR_CHORE_ID])
        except ValueError as err:
            _LOGGER.warning("skip_chore rejected: %s", err)
            raise

    async def handle_set_chore_manual_start(call: ServiceCall) -> None:
        """Handle the set_chore_manual_start service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        try:
            await coordinator.async_set_chore_manual_start(call.data[ATTR_CHORE_ID], call.data[ATTR_CHILD_ID])
        except ValueError as err:
            _LOGGER.warning("set_chore_manual_start rejected: %s", err)
            raise

    async def handle_add_task_group(call: ServiceCall) -> None:
        """Handle the add_task_group service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        try:
            await coordinator.async_add_task_group(
                name=call.data[CONF_TASK_GROUP_NAME],
                policy=call.data[CONF_TASK_GROUP_POLICY],
                chore_ids=call.data.get(CONF_TASK_GROUP_CHORE_IDS, []),
            )
        except ValueError as err:
            _LOGGER.warning("add_task_group rejected: %s", err)
            raise

    async def handle_update_task_group(call: ServiceCall) -> None:
        """Handle the update_task_group service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        try:
            await coordinator.async_update_task_group(
                group_id=call.data[CONF_TASK_GROUP_ID],
                name=call.data.get(CONF_TASK_GROUP_NAME),
                policy=call.data.get(CONF_TASK_GROUP_POLICY),
                chore_ids=call.data.get(CONF_TASK_GROUP_CHORE_IDS),
            )
        except ValueError as err:
            _LOGGER.warning("update_task_group rejected: %s", err)
            raise

    async def handle_remove_task_group(call: ServiceCall) -> None:
        """Handle the remove_task_group service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.async_remove_task_group(call.data[CONF_TASK_GROUP_ID])

    async def handle_add_chore(call: ServiceCall) -> None:
        """Handle the add_chore service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        expires_in = call.data.get(ATTR_CHORE_EXPIRES_IN_MINUTES, 0) or 0
        # A chore with a deadline is inherently a one-off — it exists to be done
        # now, so it should never linger into tomorrow.
        one_shot = call.data.get(ATTR_CHORE_ONE_SHOT, False) or bool(expires_in)
        schedule_mode = "one_shot" if one_shot else "specific_days"
        deadline_at = ""
        if expires_in:
            deadline_at = (dt_util.now() + timedelta(minutes=expires_in)).isoformat()
        # Set times are checked before the chore exists, so a bad set refuses
        # the whole call rather than leaving an ordinary chore behind.
        try:
            times = validate_chore_times(call.data.get("times"), team_size=call.data.get("team_size", 0))
        except ValueError as err:
            if isinstance(err, ServiceValidationError):
                raise
            raise ServiceValidationError(str(err)) from err
        # Scheduling and assignment (#1156): only the fields the call names,
        # so everything else keeps the coordinator's defaults.
        schedule = {
            key: call.data[key]
            for key in ("assignment_mode", "due_days", "recurrence", "recurrence_start", "due_time", "daily_limit")
            if key in call.data
        }
        if call.data.get("recurrence_day"):
            schedule["recurrence_day"] = call.data["recurrence_day"]
        # one_shot / expires_in_minutes keep their old meaning and win.
        if not one_shot and call.data.get("schedule_mode"):
            schedule_mode = call.data["schedule_mode"]
        chore = await coordinator.async_add_chore(
            name=call.data[ATTR_CHORE_NAME],
            description=call.data.get(ATTR_CHORE_DESCRIPTION, ""),
            points=call.data.get(ATTR_CHORE_POINTS, 10),
            # Names as well as ids (#1156); an unknown or ambiguous name refuses the call.
            assigned_to=resolve_children(coordinator, call.data.get(ATTR_CHORE_ASSIGNED_TO, [])),
            time_category=call.data.get(ATTR_CHORE_TIME_CATEGORY, "anytime"),
            requires_approval=call.data.get(ATTR_CHORE_REQUIRES_APPROVAL, True),
            difficulty=call.data.get("difficulty", "medium"),
            schedule_mode=schedule_mode,
            deadline_at=deadline_at,
            speed_bonus_points=call.data.get(ATTR_CHORE_SPEED_BONUS_POINTS, 0),
            team_size=call.data.get("team_size", 0),
            team_points_mode=call.data.get("team_points_mode", "each"),
            team_bonus=call.data.get("team_bonus", 0),
            room=call.data.get("room", ""),
            **schedule,
        )
        rotation = {key: call.data[key] for key in CHORE_ROTATION_FIELDS if key in call.data}
        if times or rotation:
            if times:
                chore.times = times
                chore.times_bonus = call.data.get("times_bonus", 0)
            for key, value in rotation.items():
                setattr(chore, key, value)
            await coordinator.async_update_chore(chore)

    async def handle_add_badge(call: ServiceCall) -> None:
        """Handle the add_badge service call (custom only)."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        criteria_data = call.data.get(ATTR_BADGE_CRITERIA, []) or []
        criteria = [BadgeCriterion.from_dict(c) for c in criteria_data]
        badge = Badge(
            name=call.data[ATTR_BADGE_NAME],
            description=call.data.get(ATTR_BADGE_DESCRIPTION, ""),
            icon=call.data.get(ATTR_BADGE_ICON, "mdi:trophy"),
            tier=call.data.get(ATTR_BADGE_TIER, "bronze"),
            point_bonus=int(call.data.get(ATTR_BADGE_POINT_BONUS, 0) or 0),
            criteria=criteria,
            combinator="OR" if str(call.data.get(ATTR_BADGE_COMBINATOR, "AND")).upper() == "OR" else "AND",
            assigned_to=list(call.data.get(ATTR_BADGE_ASSIGNED_TO, []) or []),
            notify_on_earn=bool(call.data.get(ATTR_BADGE_NOTIFY_ON_EARN, True)),
            builtin=False,
        )
        coordinator.storage.add_badge(badge)
        await coordinator.storage.async_save()
        await coordinator.async_refresh()

    async def handle_update_badge(call: ServiceCall) -> None:
        """Handle the update_badge service call.

        Built-ins: only point_bonus / tier / assigned_to / enabled / notify_on_earn editable.
        Custom: all fields editable.
        """
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        badge_id = call.data[ATTR_BADGE_ID]
        existing = coordinator.storage.get_badge(badge_id)
        if not existing:
            _LOGGER.error("Badge %s not found", badge_id)
            return

        if existing.builtin:
            existing.point_bonus = int(call.data.get(ATTR_BADGE_POINT_BONUS, existing.point_bonus) or 0)
            existing.tier = call.data.get(ATTR_BADGE_TIER, existing.tier)
            existing.assigned_to = list(call.data.get(ATTR_BADGE_ASSIGNED_TO, existing.assigned_to) or [])
            existing.enabled = bool(call.data.get(ATTR_BADGE_ENABLED, existing.enabled))
            existing.notify_on_earn = bool(call.data.get(ATTR_BADGE_NOTIFY_ON_EARN, existing.notify_on_earn))
        else:
            existing.name = call.data.get(ATTR_BADGE_NAME, existing.name)
            existing.description = call.data.get(ATTR_BADGE_DESCRIPTION, existing.description)
            existing.icon = call.data.get(ATTR_BADGE_ICON, existing.icon)
            existing.tier = call.data.get(ATTR_BADGE_TIER, existing.tier)
            existing.point_bonus = int(call.data.get(ATTR_BADGE_POINT_BONUS, existing.point_bonus) or 0)
            if ATTR_BADGE_CRITERIA in call.data:
                existing.criteria = [BadgeCriterion.from_dict(c) for c in (call.data[ATTR_BADGE_CRITERIA] or [])]
            if ATTR_BADGE_COMBINATOR in call.data:
                existing.combinator = "OR" if str(call.data[ATTR_BADGE_COMBINATOR]).upper() == "OR" else "AND"
            existing.assigned_to = list(call.data.get(ATTR_BADGE_ASSIGNED_TO, existing.assigned_to) or [])
            existing.enabled = bool(call.data.get(ATTR_BADGE_ENABLED, existing.enabled))
            existing.notify_on_earn = bool(call.data.get(ATTR_BADGE_NOTIFY_ON_EARN, existing.notify_on_earn))

        coordinator.storage.update_badge(existing)
        await coordinator.storage.async_save()
        await coordinator.async_refresh()

    async def handle_remove_badge(call: ServiceCall) -> None:
        """Handle the remove_badge service call (custom only — built-ins protected)."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        badge_id = call.data[ATTR_BADGE_ID]
        existing = coordinator.storage.get_badge(badge_id)
        if not existing:
            _LOGGER.error("Badge %s not found", badge_id)
            return
        if existing.builtin:
            _LOGGER.warning("Refusing to remove built-in badge %s", badge_id)
            return
        coordinator.storage.remove_badge(badge_id)
        await coordinator.storage.async_save()
        await coordinator.async_refresh()

    async def handle_award_badge_manually(call: ServiceCall) -> None:
        """Handle the award_badge_manually service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.badges.award_manually(
            call.data[ATTR_CHILD_ID],
            call.data[ATTR_BADGE_ID],
        )
        await coordinator.async_refresh()

    async def handle_revoke_badge(call: ServiceCall) -> None:
        """Handle the revoke_badge service call."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        await coordinator.badges.revoke(call.data[ATTR_AWARDED_BADGE_ID])
        await coordinator.async_refresh()

    async def handle_rebuild_badges(call: ServiceCall) -> None:
        """Handle the rebuild_badges service call (silent retroactive sweep)."""
        coordinator = _get_coordinator(hass)
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        count = await coordinator.badges.rebuild_all()
        _LOGGER.info("rebuild_badges awarded %d retroactive badges", count)
        await coordinator.async_refresh()

    # Register all services
    hass.services.async_register(
        DOMAIN,
        SERVICE_COMPLETE_CHORE,
        _audited(handle_complete_chore),
        schema=vol.Schema(
            {
                vol.Required(ATTR_CHORE_ID): cv.string,
                vol.Required(ATTR_CHILD_ID): cv.string,
                vol.Optional(ATTR_AS_PARENT, default=False): cv.boolean,
                vol.Optional("photo_url"): cv.string,
                vol.Optional("completed_date"): cv.date,
                vol.Optional("note"): cv.string,
                vol.Optional("suggested_points"): vol.All(
                    vol.Coerce(int), vol.Range(min=0, max=CHORE_SUGGESTED_POINTS_MAX)
                ),
                # Quantity chores: how many units the child did.
                vol.Optional("quantity"): vol.All(vol.Coerce(int), vol.Range(min=0, max=10000)),
                # Which set time this ticks off; blank = the one open now.
                vol.Optional("time_id"): cv.string,
                # A note for whoever has the chore next; cut to length and
                # flattened to plain text by the coordinator, never refused.
                vol.Optional("handover_note"): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_COMPLETE_NEXT_CHORE,
        _audited(handle_complete_next_chore),
        schema=vol.Schema({vol.Required(ATTR_CHILD_ID): cv.string}),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_COMPLETE_BONUS_SUBTASK,
        _audited(handle_complete_bonus_subtask),
        schema=vol.Schema(
            {
                vol.Required(ATTR_CHORE_ID): cv.string,
                vol.Required(ATTR_BONUS_SUBTASK_ID): cv.string,
                vol.Required(ATTR_CHILD_ID): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_LEAVE_TEAM_CHORE,
        _audited(handle_leave_team_chore),
        schema=vol.Schema(
            {
                vol.Required(ATTR_CHORE_ID): cv.string,
                vol.Required(ATTR_CHILD_ID): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_CHORE_STEP,
        _audited(handle_set_chore_step),
        schema=vol.Schema(
            {
                vol.Required(ATTR_CHORE_ID): cv.string,
                vol.Required(ATTR_CHILD_ID): cv.string,
                vol.Required("step_id"): cv.string,
                vol.Optional("done", default=True): cv.boolean,
            }
        ),
    )

    _bounty_editable = {
        vol.Optional("description"): vol.All(cv.string, vol.Length(max=BOUNTY_DESCRIPTION_MAX_LENGTH)),
        vol.Optional("icon"): cv.string,
        # ISO date-time; "" clears it. A naive time is read as local time.
        vol.Optional("expires_at"): vol.Any(None, cv.string),
        vol.Optional("eligible_child_ids"): vol.All(cv.ensure_list, [cv.string]),
        vol.Optional("claim_hours"): vol.All(vol.Coerce(int), vol.Range(min=1, max=BOUNTY_CLAIM_HOURS_MAX)),
        vol.Optional("require_photo"): cv.boolean,
        vol.Optional("notify_children"): cv.boolean,
    }
    hass.services.async_register(
        DOMAIN,
        SERVICE_POST_BOUNTY,
        _parent(handle_post_bounty),
        schema=vol.Schema(
            {
                vol.Required("title"): vol.All(cv.string, vol.Length(min=1, max=BOUNTY_TITLE_MAX_LENGTH)),
                vol.Required("points"): vol.All(vol.Coerce(int), vol.Range(min=1, max=BOUNTY_POINTS_MAX)),
                **_bounty_editable,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_UPDATE_BOUNTY,
        _parent(handle_update_bounty),
        schema=vol.Schema(
            {
                vol.Required("bounty_id"): cv.string,
                vol.Optional("title"): vol.All(cv.string, vol.Length(min=1, max=BOUNTY_TITLE_MAX_LENGTH)),
                vol.Optional("points"): vol.All(vol.Coerce(int), vol.Range(min=1, max=BOUNTY_POINTS_MAX)),
                **_bounty_editable,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_REMOVE_BOUNTY,
        _parent(handle_remove_bounty),
        schema=vol.Schema({vol.Required("bounty_id"): cv.string}),
    )
    _bounty_child_schema = vol.Schema({vol.Required("bounty_id"): cv.string, vol.Required(ATTR_CHILD_ID): cv.string})
    hass.services.async_register(
        DOMAIN, SERVICE_CLAIM_BOUNTY, _audited(handle_claim_bounty), schema=_bounty_child_schema
    )
    hass.services.async_register(
        DOMAIN, SERVICE_GIVE_BACK_BOUNTY, _audited(handle_give_back_bounty), schema=_bounty_child_schema
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_COMPLETE_BOUNTY,
        _audited(handle_complete_bounty),
        schema=vol.Schema(
            {
                vol.Required("bounty_id"): cv.string,
                vol.Required(ATTR_CHILD_ID): cv.string,
                vol.Optional("photo_url"): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_START_TIMED_TASK,
        _audited(handle_start_timed_task),
        schema=vol.Schema(
            {
                vol.Required(ATTR_CHORE_ID): cv.string,
                vol.Required(ATTR_CHILD_ID): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_PAUSE_TIMED_TASK,
        _audited(handle_pause_timed_task),
        schema=vol.Schema(
            {
                vol.Required(ATTR_CHORE_ID): cv.string,
                vol.Required(ATTR_CHILD_ID): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_STOP_TIMED_TASK,
        _audited(handle_stop_timed_task),
        schema=vol.Schema(
            {
                vol.Required(ATTR_CHORE_ID): cv.string,
                vol.Required(ATTR_CHILD_ID): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_APPROVE_CHORE,
        _parent(handle_approve_chore),
        schema=vol.Schema(
            {
                vol.Required("completion_id"): cv.string,
                vol.Optional("points"): vol.All(vol.Coerce(int), vol.Range(min=0, max=MAX_POINTS_PER_ACTION)),
                # 1-3 star quality rating (#927); ignored while the feature is off.
                vol.Optional("rating"): vol.All(vol.Coerce(int), vol.Range(min=1, max=3)),
                # A short praise note the child sees on their card.
                vol.Optional("note", default=""): vol.All(cv.string, vol.Length(max=PRAISE_NOTE_MAX)),
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_APPROVE_ALL_CHORES,
        _parent(handle_approve_all_chores),
        schema=vol.Schema(
            {
                vol.Optional("completion_ids"): [cv.string],
                vol.Optional("rating"): vol.All(vol.Coerce(int), vol.Range(min=1, max=3)),
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_REJECT_CHORE,
        _parent(handle_reject_chore),
        schema=vol.Schema(
            {
                vol.Required("completion_id"): cv.string,
                vol.Optional("reason", default=""): vol.All(cv.string, vol.Length(max=REJECT_REASON_MAX)),
            }
        ),
    )

    # Child-facing: gated on the stored child's linked user, not on parent.
    hass.services.async_register(
        DOMAIN,
        SERVICE_UNDO_CHORE,
        _audited(handle_undo_chore),
        schema=vol.Schema({vol.Required("completion_id"): cv.string}),
    )

    _miss_schema = vol.Schema({vol.Required("miss_id"): cv.string})
    hass.services.async_register(
        DOMAIN,
        SERVICE_APPLY_MANDATORY_PENALTY,
        _parent(handle_apply_mandatory_penalty),
        schema=_miss_schema,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_POSTPONE_MANDATORY_CHORE,
        _parent(handle_postpone_mandatory_chore),
        schema=_miss_schema,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_GIVE_CHORE_AGAIN,
        _parent(handle_give_chore_again),
        schema=vol.Schema(
            {
                vol.Required("chore_id"): cv.string,
                vol.Required("child_id"): cv.string,
                vol.Optional("date"): cv.date,
                vol.Optional("mandatory", default=True): cv.boolean,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_DISMISS_MANDATORY_CHORE,
        _parent(handle_dismiss_mandatory_chore),
        schema=_miss_schema,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_DISMISS_ALL_MANDATORY_CHORES,
        _parent(handle_dismiss_all_mandatory_chores),
        schema=vol.Schema({vol.Optional("miss_ids"): [cv.string]}),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_CLEAR_HANDOVER_NOTE,
        _parent(handle_clear_handover_note),
        schema=vol.Schema({vol.Required(ATTR_CHORE_ID): cv.string}),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_UNDO_TRANSACTION,
        _parent(handle_undo_transaction),
        schema=vol.Schema(
            {
                vol.Required("transaction_id"): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_UNDO_CHORE_APPROVAL,
        _parent(handle_undo_chore_approval),
        schema=vol.Schema(
            {
                vol.Required("completion_id"): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_TEST_NOTIFICATION,
        _admin(handle_test_notification),
        schema=vol.Schema(
            {
                vol.Required("type_id"): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_GIFT_POINTS,
        _parent(handle_gift_points),
        schema=vol.Schema(
            {
                vol.Required("from_child_id"): cv.string,
                vol.Required("to_child_id"): cv.string,
                vol.Required("points"): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_POINTS_PER_ACTION)),
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_ADJUST_STREAK_FREEZES,
        _parent(handle_adjust_streak_freezes),
        schema=vol.Schema(
            {
                vol.Required(ATTR_CHILD_ID): cv.string,
                vol.Required("amount"): vol.All(vol.Coerce(int), vol.Range(min=-10, max=10), vol.NotIn([0])),
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_RECORD_ALLOWANCE_PAYOUT,
        _parent(handle_record_allowance_payout),
        schema=vol.Schema(
            {
                vol.Required("child_id"): cv.string,
                vol.Required("points"): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_POINTS_PER_ACTION)),
            }
        ),
    )

    # Real-money ledger: admin only, unlike the payout itself.
    from .coord_money import MONEY_ENTRY_TYPES, MONEY_METHODS, MONEY_NOTE_MAX

    hass.services.async_register(
        DOMAIN,
        SERVICE_RECORD_MONEY_ENTRY,
        _admin(handle_record_money_entry),
        schema=vol.Schema(
            {
                vol.Required("child_id"): cv.string,
                vol.Required("type"): vol.In(MONEY_ENTRY_TYPES),
                # Text or a number; the coordinator reads it as a decimal.
                vol.Required("amount"): vol.Any(vol.Coerce(float), cv.string),
                vol.Optional("method"): vol.In(MONEY_METHODS),
                vol.Optional("note"): vol.All(cv.string, vol.Length(max=MONEY_NOTE_MAX)),
                vol.Optional("date"): cv.date,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_REQUEST_SWAP,
        _audited(handle_request_swap),
        schema=vol.Schema(
            {
                vol.Required("chore_id"): cv.string,
                vol.Required("requester_id"): cv.string,
            }
        ),
    )

    # Approving or turning down a swap is a day-to-day parent action (#1275),
    # like approving a chore, so non-admin parents can do it from the cards.
    for service, handler in (
        (SERVICE_APPROVE_SWAP, handle_approve_swap),
        (SERVICE_REJECT_SWAP, handle_reject_swap),
    ):
        hass.services.async_register(
            DOMAIN,
            service,
            _parent(handler),
            schema=vol.Schema({vol.Required("request_id"): cv.string}),
        )

    hass.services.async_register(
        DOMAIN,
        SERVICE_READ_ALOUD,
        _audited(handle_read_aloud),
        schema=vol.Schema(
            {
                vol.Required(ATTR_CHILD_ID): cv.string,
                # Blank means "use the configured default"; anything else has to
                # be an entity in the right domain, not an arbitrary string.
                vol.Optional("media_player", default=""): vol.Any("", cv.entity_domain("media_player")),
                vol.Optional("tts_entity", default=""): vol.Any("", cv.entity_domain("tts")),
                vol.Optional("message", default=""): vol.All(cv.string, vol.Length(max=500)),
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_SPIN_ROULETTE,
        _audited(handle_spin_roulette),
        schema=vol.Schema({vol.Required(ATTR_CHILD_ID): cv.string}),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_CHOOSE_AVATAR,
        _audited(handle_choose_avatar),
        schema=vol.Schema(
            {
                vol.Required(ATTR_CHILD_ID): cv.string,
                vol.Required("icon"): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_CLAIM_REWARD,
        _audited(handle_claim_reward),
        schema=vol.Schema(
            {
                vol.Required(ATTR_REWARD_ID): cv.string,
                vol.Required(ATTR_CHILD_ID): cv.string,
                vol.Optional("recipient_id"): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_REJECT_REWARD,
        _parent(handle_reject_reward),
        schema=vol.Schema(
            {
                vol.Required("claim_id"): cv.string,
                vol.Optional("reason", default=""): vol.All(cv.string, vol.Length(max=REJECT_REASON_MAX)),
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_APPROVE_REWARD,
        _parent(handle_approve_reward),
        schema=vol.Schema(
            {
                vol.Required("claim_id"): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_ALLOCATE_POINTS_TO_POOL,
        _audited(handle_allocate_points_to_pool),
        schema=vol.Schema(
            {
                vol.Required(ATTR_CHILD_ID): cv.string,
                vol.Required(ATTR_REWARD_ID): cv.string,
                vol.Required(ATTR_POINTS): _POINTS,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_ADD_POINTS,
        _parent(handle_add_points),
        schema=vol.Schema(
            {
                vol.Required(ATTR_CHILD_ID): cv.string,
                vol.Required(ATTR_POINTS): _POINTS,
                vol.Optional(ATTR_REASON, default=""): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_REMOVE_POINTS,
        _parent(handle_remove_points),
        schema=vol.Schema(
            {
                vol.Required(ATTR_CHILD_ID): cv.string,
                vol.Required(ATTR_POINTS): _POINTS,
                vol.Optional(ATTR_REASON, default=""): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_PREVIEW_SOUND,
        _admin(handle_preview_sound),
        schema=vol.Schema(
            {
                vol.Required(ATTR_SOUND): vol.All(str, _valid_sound),
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_CHORE_ORDER,
        _admin(handle_set_chore_order),
        schema=vol.Schema(
            {
                vol.Required(ATTR_CHILD_ID): cv.string,
                vol.Required(ATTR_CHORE_ORDER): vol.All(cv.ensure_list, [cv.string]),
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_ADD_PENALTY,
        _admin(handle_add_penalty),
        schema=vol.Schema(
            {
                vol.Required(ATTR_PENALTY_NAME): cv.string,
                vol.Required(ATTR_PENALTY_POINTS): _POINTS,
                vol.Optional(ATTR_PENALTY_DESCRIPTION, default=""): cv.string,
                vol.Optional(ATTR_PENALTY_ICON, default="mdi:alert-circle-outline"): cv.string,
                vol.Optional(ATTR_PENALTY_ASSIGNED_TO, default=[]): vol.All(cv.ensure_list, [cv.string]),
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_UPDATE_PENALTY,
        _admin(handle_update_penalty),
        schema=vol.Schema(
            {
                vol.Required(ATTR_PENALTY_ID): cv.string,
                vol.Optional(ATTR_PENALTY_NAME): cv.string,
                vol.Optional(ATTR_PENALTY_POINTS): _POINTS,
                vol.Optional(ATTR_PENALTY_DESCRIPTION): cv.string,
                vol.Optional(ATTR_PENALTY_ICON): cv.string,
                vol.Optional(ATTR_PENALTY_ASSIGNED_TO): vol.All(cv.ensure_list, [cv.string]),
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_REMOVE_PENALTY,
        _admin(handle_remove_penalty),
        schema=vol.Schema({vol.Required(ATTR_PENALTY_ID): cv.string}),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_APPLY_PENALTY,
        _parent(handle_apply_penalty),
        schema=vol.Schema(
            {
                vol.Required(ATTR_PENALTY_ID): cv.string,
                vol.Required(ATTR_CHILD_ID): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_ADD_BONUS,
        _admin(handle_add_bonus),
        schema=vol.Schema(
            {
                vol.Required(ATTR_BONUS_NAME): cv.string,
                vol.Required(ATTR_BONUS_POINTS): _POINTS,
                vol.Optional(ATTR_BONUS_DESCRIPTION, default=""): cv.string,
                vol.Optional(ATTR_BONUS_ICON, default="mdi:star-circle-outline"): cv.string,
                vol.Optional(ATTR_BONUS_ASSIGNED_TO, default=[]): vol.All(cv.ensure_list, [cv.string]),
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_UPDATE_BONUS,
        _admin(handle_update_bonus),
        schema=vol.Schema(
            {
                vol.Required(ATTR_BONUS_ID): cv.string,
                vol.Optional(ATTR_BONUS_NAME): cv.string,
                vol.Optional(ATTR_BONUS_POINTS): _POINTS,
                vol.Optional(ATTR_BONUS_DESCRIPTION): cv.string,
                vol.Optional(ATTR_BONUS_ICON): cv.string,
                vol.Optional(ATTR_BONUS_ASSIGNED_TO): vol.All(cv.ensure_list, [cv.string]),
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_REMOVE_BONUS,
        _admin(handle_remove_bonus),
        schema=vol.Schema({vol.Required(ATTR_BONUS_ID): cv.string}),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_APPLY_BONUS,
        _parent(handle_apply_bonus),
        schema=vol.Schema(
            {
                vol.Required(ATTR_BONUS_ID): cv.string,
                vol.Required(ATTR_CHILD_ID): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_ADD_CHORE,
        _chore_admin(handle_add_chore),
        schema=vol.Schema(
            {
                vol.Required(ATTR_CHORE_NAME): cv.string,
                vol.Optional(ATTR_CHORE_DESCRIPTION, default=""): cv.string,
                vol.Optional(ATTR_CHORE_POINTS, default=10): _POINTS,
                vol.Optional(ATTR_CHORE_ASSIGNED_TO, default=[]): vol.All(cv.ensure_list, [cv.string]),
                vol.Optional(ATTR_CHORE_TIME_CATEGORY, default="anytime"): vol.In(TIME_CATEGORIES),
                vol.Optional("difficulty", default=DEFAULT_DIFFICULTY): vol.In(DIFFICULTY_TIERS),
                vol.Optional(ATTR_CHORE_ONE_SHOT, default=False): cv.boolean,
                vol.Optional(ATTR_CHORE_REQUIRES_APPROVAL, default=True): cv.boolean,
                vol.Optional(ATTR_CHORE_EXPIRES_IN_MINUTES, default=0): vol.All(cv.positive_int, vol.Range(max=10080)),
                vol.Optional(ATTR_CHORE_SPEED_BONUS_POINTS, default=0): _POINTS,
                # Teamwork (#928). The service creates "everyone" chores, so the
                # only cross-field rule left to check is the size range, which
                # async_add_chore enforces.
                vol.Optional("team_size", default=0): vol.All(vol.Coerce(int), vol.Range(min=0, max=TEAM_SIZE_MAX)),
                vol.Optional("team_points_mode", default="each"): vol.In(TEAM_POINTS_MODES),
                vol.Optional("team_bonus", default=0): _POINTS,
                # Set times (several times a day): a list of
                # {name, start "HH:MM", end "HH:MM", points}.
                vol.Optional("times"): vol.All(cv.ensure_list, [dict]),
                vol.Optional("times_bonus", default=0): vol.All(vol.Coerce(int), vol.Range(min=0, max=1000)),
                vol.Optional("room", default=""): vol.All(cv.string, vol.Strip, vol.Length(max=CHORE_ROOM_MAX_LENGTH)),
                # Scheduling and assignment (#1156), shared with update_chore.
                **CHORE_SCHEDULE_FIELDS,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_SKIP_CHORE,
        _parent(handle_skip_chore),
        schema=vol.Schema({vol.Required(ATTR_CHORE_ID): cv.string}),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_CHORE_MANUAL_START,
        _admin(handle_set_chore_manual_start),
        schema=vol.Schema(
            {
                vol.Required(ATTR_CHORE_ID): cv.string,
                vol.Required(ATTR_CHILD_ID): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_ADD_TASK_GROUP,
        _admin(handle_add_task_group),
        schema=vol.Schema(
            {
                vol.Required(CONF_TASK_GROUP_NAME): cv.string,
                vol.Required(CONF_TASK_GROUP_POLICY): vol.In(TASK_GROUP_POLICIES),
                vol.Optional(CONF_TASK_GROUP_CHORE_IDS, default=[]): vol.All(cv.ensure_list, [cv.string]),
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_UPDATE_TASK_GROUP,
        _admin(handle_update_task_group),
        schema=vol.Schema(
            {
                vol.Required(CONF_TASK_GROUP_ID): cv.string,
                vol.Optional(CONF_TASK_GROUP_NAME): cv.string,
                vol.Optional(CONF_TASK_GROUP_POLICY): vol.In(TASK_GROUP_POLICIES),
                vol.Optional(CONF_TASK_GROUP_CHORE_IDS): vol.All(cv.ensure_list, [cv.string]),
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_REMOVE_TASK_GROUP,
        _admin(handle_remove_task_group),
        schema=vol.Schema({vol.Required(CONF_TASK_GROUP_ID): cv.string}),
    )

    hass.services.async_register(
        DOMAIN,
        "add_badge",
        _admin(handle_add_badge),
        schema=vol.Schema(
            {
                vol.Required(ATTR_BADGE_NAME): cv.string,
                vol.Optional(ATTR_BADGE_DESCRIPTION, default=""): cv.string,
                vol.Optional(ATTR_BADGE_ICON, default="mdi:trophy"): cv.string,
                vol.Optional(ATTR_BADGE_TIER, default="bronze"): vol.In(BADGE_TIERS),
                vol.Optional(ATTR_BADGE_POINT_BONUS, default=0): vol.All(
                    vol.Coerce(int), vol.Range(min=-MAX_POINTS_PER_ACTION, max=MAX_POINTS_PER_ACTION)
                ),
                vol.Optional(ATTR_BADGE_CRITERIA, default=[]): list,
                vol.Optional(ATTR_BADGE_COMBINATOR, default="AND"): cv.string,
                vol.Optional(ATTR_BADGE_ASSIGNED_TO, default=[]): vol.All(cv.ensure_list, [cv.string]),
                vol.Optional(ATTR_BADGE_NOTIFY_ON_EARN, default=True): cv.boolean,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        "update_badge",
        _admin(handle_update_badge),
        schema=vol.Schema(
            {
                vol.Required(ATTR_BADGE_ID): cv.string,
                vol.Optional(ATTR_BADGE_NAME): cv.string,
                vol.Optional(ATTR_BADGE_DESCRIPTION): cv.string,
                vol.Optional(ATTR_BADGE_ICON): cv.string,
                vol.Optional(ATTR_BADGE_TIER): vol.In(BADGE_TIERS),
                vol.Optional(ATTR_BADGE_POINT_BONUS): vol.All(
                    vol.Coerce(int), vol.Range(min=-MAX_POINTS_PER_ACTION, max=MAX_POINTS_PER_ACTION)
                ),
                vol.Optional(ATTR_BADGE_CRITERIA): list,
                vol.Optional(ATTR_BADGE_COMBINATOR): cv.string,
                vol.Optional(ATTR_BADGE_ASSIGNED_TO): vol.All(cv.ensure_list, [cv.string]),
                vol.Optional(ATTR_BADGE_ENABLED): cv.boolean,
                vol.Optional(ATTR_BADGE_NOTIFY_ON_EARN): cv.boolean,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        "remove_badge",
        _admin(handle_remove_badge),
        schema=vol.Schema({vol.Required(ATTR_BADGE_ID): cv.string}),
    )

    hass.services.async_register(
        DOMAIN,
        "award_badge_manually",
        _parent(handle_award_badge_manually),
        schema=vol.Schema(
            {
                vol.Required(ATTR_BADGE_ID): cv.string,
                vol.Required(ATTR_CHILD_ID): cv.string,
            }
        ),
    )

    hass.services.async_register(
        DOMAIN,
        "revoke_badge",
        _admin(handle_revoke_badge),
        schema=vol.Schema({vol.Required(ATTR_AWARDED_BADGE_ID): cv.string}),
    )

    hass.services.async_register(
        DOMAIN,
        "rebuild_badges",
        _admin(handle_rebuild_badges),
        schema=vol.Schema({}),
    )

    # Wishlist (#932): registered from its own module, through these same gates.
    from .wishlist_services import async_register_wishlist_services

    async_register_wishlist_services(
        hass,
        child_action=_audited,
        parent_action=_parent,
        get_coordinator=lambda: _get_coordinator(hass),
        require_linked_child=lambda *args: _async_require_linked_child(*args),
    )

    # Surprise inspections (#981): parent actions, same gate and audit trail.
    from .inspection_services import async_register_inspection_services

    async_register_inspection_services(
        hass,
        parent_action=_parent,
        get_coordinator=lambda: _get_coordinator(hass),
    )

    # Editing and deleting chores (#1156): admin actions, like add_chore, and
    # listed parents' too once an admin allows it (#1324).
    async_register_chore_services(
        hass,
        admin_action=_chore_admin,
        get_coordinator=lambda: _get_coordinator(hass),
    )

    # Choice sets (#1259): structural config, admin actions like task groups.
    from .choice_set_services import async_register_choice_set_services

    async_register_choice_set_services(
        hass,
        admin_action=_admin,
        get_coordinator=lambda: _get_coordinator(hass),
    )

    # Help requests, moods, sick days, weekly goals and raffles.
    from .family_services import async_register_family_services

    async_register_family_services(
        hass,
        child_action=_audited,
        parent_action=_parent,
        get_coordinator=lambda: _get_coordinator(hass),
        require_linked_child=lambda *args: _async_require_linked_child(*args),
        require_parent=lambda *args: _async_require_parent(*args),
    )

    # CSV export: an admin action that hands back the file's path.
    from .csv_export import async_register_export_service

    async_register_export_service(
        hass,
        require_admin=lambda call: _async_require_admin(hass, call),
        record_audit=lambda call, denied=False: _async_record_service_audit(hass, call, denied=denied),
        get_coordinator=lambda: _get_coordinator(hass),
    )


def _async_unregister_services(hass: HomeAssistant) -> None:
    """Unregister TaskMate services."""
    services = [
        SERVICE_COMPLETE_CHORE,
        SERVICE_COMPLETE_NEXT_CHORE,
        SERVICE_COMPLETE_BONUS_SUBTASK,
        SERVICE_APPROVE_CHORE,
        SERVICE_APPROVE_ALL_CHORES,
        SERVICE_REJECT_CHORE,
        SERVICE_UNDO_TRANSACTION,
        SERVICE_UNDO_CHORE,
        SERVICE_UNDO_CHORE_APPROVAL,
        SERVICE_TEST_NOTIFICATION,
        SERVICE_GIFT_POINTS,
        SERVICE_RECORD_ALLOWANCE_PAYOUT,
        SERVICE_RECORD_MONEY_ENTRY,
        SERVICE_REQUEST_SWAP,
        SERVICE_APPROVE_SWAP,
        SERVICE_REJECT_SWAP,
        SERVICE_CHOOSE_AVATAR,
        SERVICE_CLAIM_REWARD,
        SERVICE_APPROVE_REWARD,
        SERVICE_REJECT_REWARD,
        SERVICE_ALLOCATE_POINTS_TO_POOL,
        SERVICE_ADD_POINTS,
        SERVICE_REMOVE_POINTS,
        SERVICE_SET_CHORE_ORDER,
        SERVICE_PREVIEW_SOUND,
        SERVICE_ADD_PENALTY,
        SERVICE_UPDATE_PENALTY,
        SERVICE_REMOVE_PENALTY,
        SERVICE_APPLY_PENALTY,
        SERVICE_ADD_BONUS,
        SERVICE_UPDATE_BONUS,
        SERVICE_REMOVE_BONUS,
        SERVICE_APPLY_BONUS,
        SERVICE_ADD_CHORE,
        SERVICE_SKIP_CHORE,
        SERVICE_SET_CHORE_MANUAL_START,
        SERVICE_ADD_TASK_GROUP,
        SERVICE_UPDATE_TASK_GROUP,
        SERVICE_REMOVE_TASK_GROUP,
        SERVICE_LEAVE_TEAM_CHORE,
        SERVICE_SET_CHORE_STEP,
        SERVICE_POST_BOUNTY,
        SERVICE_UPDATE_BOUNTY,
        SERVICE_REMOVE_BOUNTY,
        SERVICE_CLAIM_BOUNTY,
        SERVICE_GIVE_BACK_BOUNTY,
        SERVICE_COMPLETE_BOUNTY,
        SERVICE_START_TIMED_TASK,
        SERVICE_PAUSE_TIMED_TASK,
        SERVICE_STOP_TIMED_TASK,
        SERVICE_APPLY_MANDATORY_PENALTY,
        SERVICE_POSTPONE_MANDATORY_CHORE,
        SERVICE_GIVE_CHORE_AGAIN,
        SERVICE_DISMISS_ALL_MANDATORY_CHORES,
        SERVICE_DISMISS_MANDATORY_CHORE,
        SERVICE_CLEAR_HANDOVER_NOTE,
        SERVICE_ADJUST_STREAK_FREEZES,
        SERVICE_READ_ALOUD,
        SERVICE_SPIN_ROULETTE,
        "add_badge",
        "update_badge",
        "remove_badge",
        "award_badge_manually",
        "revoke_badge",
        "rebuild_badges",
    ]
    from .choice_set_services import CHOICE_SET_SERVICES
    from .csv_export import SERVICE_EXPORT_CSV
    from .family_services import FAMILY_SERVICES
    from .inspection_services import INSPECTION_SERVICES
    from .wishlist_services import WISHLIST_SERVICES

    services.extend(CHOICE_SET_SERVICES)
    services.extend(WISHLIST_SERVICES)
    services.extend(INSPECTION_SERVICES)
    services.extend(FAMILY_SERVICES)
    services.extend(CHORE_SERVICES)
    services.append(SERVICE_EXPORT_CSV)
    for service in services:
        hass.services.async_remove(DOMAIN, service)
