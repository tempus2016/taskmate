"""Storage management for TaskMate integration."""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DEFAULT_NOTIFICATION_NAV_URL, DEFAULT_PRESENCE_ARRIVAL_MIN_AWAY, DOMAIN
from .errors import TaskMateError
from .family_goal import seed_family_goal_baseline
from .models import (
    Auction,
    AwardedBadge,
    Badge,
    Bonus,
    Bounty,
    Challenge,
    Child,
    ChoiceSet,
    Chore,
    ChoreCompletion,
    CustomNotification,
    CustomSound,
    MandatoryMiss,
    NotificationConfig,
    NotificationRoute,
    ParentRecipient,
    Penalty,
    PointsTransaction,
    PoolAllocation,
    Quest,
    Reward,
    RewardClaim,
    ScheduledChange,
    TaskGroup,
    TimedSession,
    Wish,
    parse_datetime,
)

_LOGGER = logging.getLogger(__name__)


def _within_seconds(earlier, later, seconds: int) -> bool:
    """True when two ISO timestamps are at most ``seconds`` apart (False if unparseable)."""
    a = parse_datetime(str(earlier or ""))
    b = parse_datetime(str(later or ""))
    if a is None or b is None:
        return False
    try:
        return 0 <= (b - a).total_seconds() <= seconds
    except TypeError:
        return False


# How many audit entries are kept; the service and panel gates write the
# "(denied)" marker that keeps a refused attempt in the log past the cap.
AUDIT_LOG_CAP = 500
# Of those, how many may be refusals. Past this the oldest refusal goes first,
# so neither kind of line can push the other out of the log.
AUDIT_DENIED_KEEP = 200
# Enough for any name or id the panel shows; a caller can send far more.
AUDIT_TEXT_MAX = 120
_AUDIT_DENIED_MARKER = "(denied)"


def _is_denied_audit_entry(entry: Any) -> bool:
    """True for an audit line the authorisation gate wrote for a refused call."""
    return isinstance(entry, dict) and str(entry.get("action", "")).endswith(_AUDIT_DENIED_MARKER)


def _finite_number(value: Any, default: int | float) -> int | float:
    """Coerce an imported value to a real, finite number.

    Returns ``default`` for anything that isn't usable — a string that doesn't
    parse, a bool, a dict, or inf/NaN. Booleans are excluded deliberately:
    ``float(True)`` is 1.0, which would silently turn a flag into a score.
    """
    if isinstance(value, bool) or isinstance(value, (dict, list)):
        return default
    try:
        num = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if num != num or num in (float("inf"), float("-inf")):
        return default
    return int(num) if float(num).is_integer() else num


# What an imported section must look like. Sections of records keep only the
# entries that are objects; a map's second value is what each entry must be.
_LIST_SECTIONS = ("chore_display_order", "mandatory_handled", "season_champions", "custom_sounds")
_RECORD_LIST_SECTIONS = (
    "templates",
    "recently_deleted",
    "raffles",
    "duels",
    "appeals",
    "boosts",
    "boost_rules",
    "help_requests",
    "custom_notifications",
    "scheduled_changes",
    "swap_requests",
    "allowance_payouts",
    "penalty_redemptions",
    "sibling_checks",
)
_MAP_SECTIONS: dict[str, type | None] = {
    "last_completed": dict,
    "chore_steps": dict,
    "chore_training": dict,
    "career_score_history": list,
    "season_points": dict,
    "daily_progress": dict,
    "skill_progress": dict,
    "notification_config": dict,
    "team_joins": dict,
    "all_done_flags": None,
}
_TRASH_BUCKETS = {"chore": "chores", "reward": "rewards", "quest": "quests"}
_TRASH_EXTRA_BUCKETS = {
    "completions": "completions",
    "claims": "reward_claims",
    "pool_allocations": "pool_allocations",
}
_TRASH_EXTRA_SHAPES: dict[str, type] = {
    "completions": list,
    "claims": list,
    "pool_allocations": list,
    "last_completed": dict,
    "weekly_target_bonuses": dict,
    "scheduled_changes": list,
    "task_groups": list,
    "chore_order": dict,
    "progress": dict,
}

STORAGE_VERSION = 1
STORAGE_KEY = f"{DOMAIN}.storage"

# Debounce window for coalescing the 2-4 saves a single operation can trigger
# into one disk write (PERF-3). Small enough that a crash loses at most this
# much; HA flushes pending delayed saves on shutdown.
_SAVE_DEBOUNCE_SECONDS = 1.0


def swap_request_day(req: dict) -> str:
    """The local ISO date a swap request was made on, or "" if unreadable.

    A swap covers only the day it was asked for (#1275), so this is the day
    the request is valid on. An unreadable ``created_at`` yields "", which
    never matches a real day, so such a request is treated as stale.
    """
    parsed = parse_datetime(str(req.get("created_at") or ""))
    if parsed is None:
        return ""
    return dt_util.as_local(parsed).date().isoformat()


class TaskMateStorage:
    """Manage TaskMate data storage."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Initialize storage."""
        self.hass = hass
        self.entry_id = entry_id
        self._store = Store(hass, STORAGE_VERSION, f"{STORAGE_KEY}.{entry_id}")
        self._data: dict[str, Any] = {}
        # Monotonic counter bumped on every persisted mutation (PERF-2). Lets the
        # coordinator skip rebuilding its data snapshot when nothing has changed.
        self._data_version = 0

    async def async_load(self) -> dict[str, Any]:
        """Load data from storage."""
        data = await self._store.async_load()
        is_fresh = data is None
        if is_fresh:
            data = {
                "children": [],
                "chores": [],
                "rewards": [],
                "completions": [],
                "mandatory_misses": [],
                "reward_claims": [],
                "points_transactions": [],
                "pool_allocations": [],
                "task_groups": [],
                "badges": [],
                "awarded_badges": [],
                "points_name": "Stars",
                "points_icon": "mdi:star",
                "last_completed": {},
            }
        self._data = data

        # Ensure last_completed store exists (migration for existing installs)
        if "last_completed" not in self._data:
            self._data["last_completed"] = {}

        # Ensure pool_allocations store exists (migration for v3.0 pool mode)
        if "pool_allocations" not in self._data:
            self._data["pool_allocations"] = []

        # Ensure task_groups store exists (migration for existing installs)
        if "task_groups" not in self._data:
            self._data["task_groups"] = []

        # Ensure timed_sessions store exists (migration for timed tasks feature)
        if "timed_sessions" not in self._data:
            self._data["timed_sessions"] = []

        # Ensure career_score_history store exists
        if "career_score_history" not in self._data:
            self._data["career_score_history"] = {}

        # Per-child daily done/total for the admin panel's Today page (#966)
        if "daily_progress" not in self._data:
            self._data["daily_progress"] = {}

        # Ensure templates store exists
        if "templates" not in self._data:
            self._data["templates"] = []

        # Ensure badges store exists (migration for achievement badges feature)
        if "badges" not in self._data:
            self._data["badges"] = []

        # Ensure awarded_badges store exists (migration for achievement badges feature)
        if "awarded_badges" not in self._data:
            self._data["awarded_badges"] = []

        # Ensure chore_display_order store exists (global admin ordering)
        if "chore_display_order" not in self._data:
            self._data["chore_display_order"] = []

        # Ensure custom_sounds store exists (migration for custom sounds, #856)
        if "custom_sounds" not in self._data:
            self._data["custom_sounds"] = []

        # Ensure scheduled_changes store exists (#675)
        if "scheduled_changes" not in self._data:
            self._data["scheduled_changes"] = []

        # Drop settled swap requests (#783) and ones pointing at a chore or child
        # that no longer exists (#785). Approval used to only flip a status flag,
        # and deletes did not cascade, so existing installs carry both kinds —
        # the orphans surface in the parent's approval queue as an unclearable
        # "? wants to swap ?" row. Runs on every load rather than behind a
        # one-shot flag: it is a cheap list filter, and it also sweeps up records
        # left by a downgrade to a version without the cascades.
        self._drop_dead_swap_requests()

        # Choice sets (#1259) saved before created_on existed: stamp today,
        # once, so the end-of-day check never backfills days before it.
        self._stamp_choice_set_dates()

        # Notifications overhaul (v3.9.0)
        if "parent_recipients" not in self._data:
            self._data["parent_recipients"] = []
        if "notification_config" not in self._data:
            self._data["notification_config"] = {}
        if "custom_notifications" not in self._data:
            self._data["custom_notifications"] = []
        if "notifications_migration_done" not in self._data:
            self._run_notifications_migration()
            self._data["notifications_migration_done"] = True

        self._migrate_nav_url_default()

        # Deleting a child or parent used to leave their notification routes
        # and missed-mandatory records behind (#946). Sweep up what existing
        # installs already carry; like the swap-request prune above it is a
        # cheap filter, so it runs on every load.
        self._drop_dead_recipient_records()

        # Badge migration / seeding
        self._seed_builtin_badges(is_fresh=is_fresh)

        # Run data migrations
        await self._migrate_assigned_to_child_ids()
        await self._migrate_pool_allocations_v2()
        await self._migrate_career_score()
        await self._migrate_first_come_daily_limit()
        self._migrate_kid_tour(is_fresh)
        # Family goal counts points earned since it started (#1282); an existing
        # goal keeps the number it showed before the upgrade.
        if seed_family_goal_baseline(self):
            await self.async_save()

        return data

    def _migrate_kid_tour(self, is_fresh: bool) -> None:
        """Kid onboarding tour: don't greet children who already use TaskMate.

        Runs once, on the first load of a version with the tour. A child who
        has done a chore before is no newcomer, so their tour is recorded as
        done (``migrated``); children added afterwards start with no record
        and see it. Not saved here: the next save carries it, and if none
        comes the rerun on the next load gives the same answer.
        """
        if self._data.get("_kid_tour_migrated"):
            return
        self._data["_kid_tour_migrated"] = True
        section = self._data.get("kid_tour")
        if not isinstance(section, dict):
            section = {}
            self._data["kid_tour"] = section
        if is_fresh:
            return
        today = dt_util.as_local(dt_util.now()).date().isoformat()
        for child in self._data.get("children", []) or []:
            if not isinstance(child, dict) or child.get("is_adult") or not child.get("id"):
                continue
            used = (
                int(child.get("total_chores_completed", 0) or 0) > 0
                or int(child.get("total_points_earned", 0) or 0) > 0
            )
            if used:
                section.setdefault(child["id"], {"done": today, "migrated": True})

    async def _migrate_pool_allocations_v2(self) -> None:
        """Migrate beta1 pool allocations to beta2 semantics.

        In v3.0.0-beta1, pool allocations did NOT deduct from child.points (the points
        stayed in the gross balance until redeem). From beta2 onward, allocations deduct
        immediately so the visible balance reflects commitment.

        For existing installs: subtract each allocation's allocated_points from the
        corresponding child's points, once. Guarded by a version flag so it runs only
        on the first beta2 load.
        """
        if self._data.get("_pool_semantics_version", 1) >= 2:
            return

        allocations = self._data.get("pool_allocations", [])
        children = self._data.get("children", [])
        if not allocations or not children:
            # Mark as migrated even if nothing to do
            self._data["_pool_semantics_version"] = 2
            await self.async_save()
            return

        # Build child lookup keyed by id
        children_by_id = {c.get("id"): c for c in children}
        adjusted = 0
        for alloc in allocations:
            child_data = children_by_id.get(alloc.get("child_id"))
            if not child_data:
                continue
            allocated = int(alloc.get("allocated_points", 0) or 0)
            if allocated <= 0:
                continue
            current_points = int(child_data.get("points", 0) or 0)
            child_data["points"] = max(0, current_points - allocated)
            adjusted += 1

        self._data["_pool_semantics_version"] = 2
        if adjusted:
            _LOGGER.info(
                "TaskMate: migrated %d pool allocation(s) to beta2 semantics (points now deducted at allocation time)",
                adjusted,
            )
        await self.async_save()

    async def _migrate_assigned_to_child_ids(self) -> None:
        """Migrate chore assigned_to from child names to child IDs if needed.

        This handles legacy data where assigned_to might contain child names
        instead of child IDs.
        """
        children = self._data.get("children", [])
        chores = self._data.get("chores", [])

        if not children or not chores:
            return

        # Build a map of child name -> child ID for migration
        name_to_id = {}
        valid_ids = set()
        for child in children:
            child_id = child.get("id", "")
            child_name = child.get("name", "")
            if child_id:
                valid_ids.add(child_id)
            if child_name and child_id:
                name_to_id[child_name] = child_id

        # Check and migrate each chore's assigned_to
        data_modified = False
        for chore in chores:
            assigned_to = chore.get("assigned_to", [])
            if not assigned_to:
                continue

            new_assigned_to = []
            chore_modified = False

            for assignment in assigned_to:
                if assignment in valid_ids:
                    # Already a valid child ID
                    new_assigned_to.append(assignment)
                elif assignment in name_to_id:
                    # This is a child name, convert to ID
                    new_assigned_to.append(name_to_id[assignment])
                    chore_modified = True
                    _LOGGER.warning(
                        "Migrating chore '%s' assigned_to: '%s' -> '%s' (name to ID)",
                        chore.get("name", "unknown"),
                        assignment,
                        name_to_id[assignment],
                    )
                else:
                    # Unknown value, keep it but log a warning
                    new_assigned_to.append(assignment)
                    _LOGGER.warning(
                        "Chore '%s' has unknown assigned_to value: '%s'", chore.get("name", "unknown"), assignment
                    )

            if chore_modified:
                chore["assigned_to"] = new_assigned_to
                data_modified = True

        if data_modified:
            _LOGGER.info("Data migration completed: converted child names to IDs in assigned_to")
            await self.async_save()

    async def _migrate_first_come_daily_limit(self) -> None:
        """Reset first_come chores to a daily limit of 1, once (#1159).

        first_come used to ignore daily_limit and always close after one
        completion, so a value above 1 could sit unseen on the chore (the panel
        hid the field). Now the pool shares that limit, so honouring a stale
        one would quietly turn a single-winner race into a multi-completion
        chore. Guarded by a flag: a limit set after the upgrade is kept.
        """
        if self._data.get("_first_come_limit_reset"):
            return

        reset = 0
        for chore in self._data.get("chores", []):
            if chore.get("assignment_mode") != "first_come":
                continue
            try:
                limit = int(chore.get("daily_limit", 1) or 1)
            except (TypeError, ValueError):
                limit = 1
            if limit != 1:
                chore["daily_limit"] = 1
                reset += 1

        self._data["_first_come_limit_reset"] = True
        if reset:
            _LOGGER.info("TaskMate: reset the daily limit of %d first-come chore(s) to 1", reset)
        await self.async_save()

    async def _migrate_career_score(self) -> None:
        """Initialize career_score for existing installations.

        Sets career_score = total_points_earned for each child (we cannot
        retroactively determine penalty totals from the pruned transaction
        buffer).  Runs once, guarded by _career_score_initialized flag.
        """
        if self._data.get("_career_score_initialized"):
            return

        children = self._data.get("children", [])
        for child_data in children:
            earned = int(child_data.get("total_points_earned", 0) or 0)
            child_data.setdefault("career_score", earned)
            child_data.setdefault("total_penalties_received", 0)

        self._data["_career_score_initialized"] = True
        if children:
            _LOGGER.info("TaskMate: initialized career_score for %d child(ren) from total_points_earned", len(children))
        await self.async_save()

    async def async_save(self) -> None:
        """Persist data, debounced (PERF-3).

        A single TaskMate operation often calls this 2-4× (e.g. mutate a record,
        award points, refresh). ``Store.async_delay_save`` coalesces all of them
        into one disk write after a short delay, instead of serialising the whole
        ``_data`` blob each time. HA flushes any pending delayed write on
        shutdown; ``async_shutdown`` also forces a flush via ``async_save_now``.
        Use ``async_save_now`` when an immediate on-disk write is required.
        """
        # Bump synchronously, before any await: a mutation method calls this with
        # no interleaving await after touching _data, so the new version is
        # visible the instant anything else (e.g. the 30 s poll) can run.
        self._data_version = getattr(self, "_data_version", 0) + 1
        self._store.async_delay_save(lambda: self._data, _SAVE_DEBOUNCE_SECONDS)

    async def async_save_now(self) -> None:
        """Persist data immediately, bypassing the debounce (shutdown/flush)."""
        self._data_version = getattr(self, "_data_version", 0) + 1
        await self._store.async_save(self._data)

    @property
    def data_version(self) -> int:
        """Monotonic version of the in-memory data; bumped on each save."""
        return getattr(self, "_data_version", 0)

    @property
    def data(self) -> dict[str, Any]:
        """Return current data."""
        return self._data

    # Children management
    def get_children(self) -> list[Child]:
        """Get all children."""
        return [Child.from_dict(c) for c in self._data.get("children", [])]

    def get_child(self, child_id: str) -> Child | None:
        """Get a child by ID."""
        for child_data in self._data.get("children", []):
            if child_data.get("id") == child_id:
                return Child.from_dict(child_data)
        return None

    def add_child(self, child: Child) -> None:
        """Add a child."""
        if "children" not in self._data:
            self._data["children"] = []
        self._data["children"].append(child.to_dict())

    def update_child(self, child: Child) -> None:
        """Update a child."""
        children = self._data.get("children", [])
        for i, c in enumerate(children):
            if c.get("id") == child.id:
                children[i] = child.to_dict()
                return
        # If not found, add it
        self.add_child(child)

    def remove_child(self, child_id: str) -> None:
        """Remove a child and cascade-delete their awarded badges."""
        self._data["children"] = [c for c in self._data.get("children", []) if c.get("id") != child_id]
        self.remove_awards_for_child(child_id)
        self.set_kiosk_pin_hash(child_id, "")
        if self._data.get("rejections"):
            self._data["rejections"] = [r for r in self.get_rejections() if r.get("child_id") != child_id]
        if self.get_inspections():
            self.set_inspections([i for i in self.get_inspections() if i.get("child_id") != child_id])
        if self.get_attention_rejections():
            self.set_attention_rejections([r for r in self.get_attention_rejections() if r.get("k") != child_id])
        # Per-child maps kept in settings (#946): the birthday guard and a
        # Custom recap schedule would otherwise outlive the child.
        settings = self._data.get("settings", {})
        for key in ("birthday_celebrated", "recap_child_frequencies"):
            value = settings.get(key)
            if isinstance(value, dict) and child_id in value:
                settings[key] = {k: v for k, v in value.items() if k != child_id}

    # Kiosk PINs (#930): {child_id: salted hash}. Kept apart from the child
    # records so the hash never rides along wherever children are serialised
    # (get_state, sensor attributes). A missing or malformed map reads as empty.
    def _kiosk_pins(self) -> dict:
        pins = self._data.get("kiosk_pins")
        return pins if isinstance(pins, dict) else {}

    def get_kiosk_pin_hash(self, child_id: str) -> str:
        value = self._kiosk_pins().get(child_id, "")
        return value if isinstance(value, str) else ""

    def get_kiosk_pin_child_ids(self) -> list[str]:
        return [cid for cid, value in self._kiosk_pins().items() if isinstance(value, str) and value]

    def set_kiosk_pin_hash(self, child_id: str, value: str) -> None:
        """Store a child's PIN hash; an empty value removes it."""
        pins = dict(self._kiosk_pins())
        if value:
            pins[child_id] = value
        else:
            pins.pop(child_id, None)
        if pins:
            self._data["kiosk_pins"] = pins
        else:
            self._data.pop("kiosk_pins", None)

    # Outgoing events: MQTT / webhook forwarding. Kept apart from "settings"
    # because the settings dict rides along in get_state and the diagnostics
    # download, and this holds a webhook address and its signing secret. A
    # missing or malformed value reads as empty (the feature is off).
    def get_outgoing_events(self) -> dict:
        value = self._data.get("outgoing_events")
        return dict(value) if isinstance(value, dict) else {}

    def set_outgoing_events(self, value: dict) -> None:
        """Store the outgoing-events config; an empty one removes the key."""
        if value:
            self._data["outgoing_events"] = dict(value)
        else:
            self._data.pop("outgoing_events", None)

    # Chores management
    def get_chores(self) -> list[Chore]:
        """Get all chores."""
        return [Chore.from_dict(c) for c in self._data.get("chores", [])]

    def get_chore(self, chore_id: str) -> Chore | None:
        """Get a chore by ID."""
        for chore_data in self._data.get("chores", []):
            if chore_data.get("id") == chore_id:
                return Chore.from_dict(chore_data)
        return None

    def add_chore(self, chore: Chore) -> None:
        """Add a chore."""
        if "chores" not in self._data:
            self._data["chores"] = []
        self._data["chores"].append(chore.to_dict())
        # The day it joined the list, so the Needs attention report judges a
        # new chore from then and not over the whole 30 days.
        added = self._attention_section().setdefault("added", {})
        if isinstance(added, dict):
            added[chore.id] = dt_util.as_local(dt_util.now()).date().isoformat()

    def update_chore(self, chore: Chore) -> None:
        """Update a chore."""
        chores = self._data.get("chores", [])
        for i, c in enumerate(chores):
            if c.get("id") == chore.id:
                chores[i] = chore.to_dict()
                return
        self.add_chore(chore)

    def remove_chore(self, chore_id: str) -> None:
        """Remove a chore."""
        self._data["chores"] = [c for c in self._data.get("chores", []) if c.get("id") != chore_id]
        order = self._data.get("chore_display_order", [])
        if chore_id in order:
            order.remove(chore_id)
        # Choice sets (#1259) forget it too.
        for cs in self._data.get("choice_sets", []) or []:
            if isinstance(cs, dict) and chore_id in (cs.get("chore_ids") or []):
                cs["chore_ids"] = [c for c in cs["chore_ids"] if c != chore_id]
        # So does the Needs attention report.
        attention = self._data.get("needs_attention")
        if isinstance(attention, dict):
            for key in ("added", "ignored"):
                if isinstance(attention.get(key), dict):
                    attention[key].pop(chore_id, None)

    def set_chore_display_order(self, order: list[str]) -> None:
        """Set the global chore display order."""
        self._data["chore_display_order"] = list(order)

    # Rewards management
    def get_rewards(self) -> list[Reward]:
        """Get all rewards."""
        return [Reward.from_dict(r) for r in self._data.get("rewards", [])]

    def get_reward(self, reward_id: str) -> Reward | None:
        """Get a reward by ID."""
        for reward_data in self._data.get("rewards", []):
            if reward_data.get("id") == reward_id:
                return Reward.from_dict(reward_data)
        return None

    def add_reward(self, reward: Reward) -> None:
        """Add a reward."""
        if "rewards" not in self._data:
            self._data["rewards"] = []
        self._data["rewards"].append(reward.to_dict())

    def update_reward(self, reward: Reward) -> None:
        """Update a reward."""
        rewards = self._data.get("rewards", [])
        for i, r in enumerate(rewards):
            if r.get("id") == reward.id:
                rewards[i] = reward.to_dict()
                return
        self.add_reward(reward)

    def set_reward_order(self, order: list[str]) -> None:
        """Put the rewards in the parent's order; any not listed keep theirs, last."""
        position = {rid: i for i, rid in enumerate(order)}
        # sort() is stable, so unlisted rewards stay in their existing order.
        self._data.setdefault("rewards", []).sort(key=lambda r: position.get(r.get("id"), len(position)))
        self._data["reward_order_custom"] = True

    def has_reward_order(self) -> bool:
        """Whether a parent has put the rewards in an order of their own."""
        return bool(self._data.get("reward_order_custom"))

    def remove_reward(self, reward_id: str) -> None:
        """Remove a reward."""
        self._data["rewards"] = [r for r in self._data.get("rewards", []) if r.get("id") != reward_id]

    # Completions management
    def get_completions(self) -> list[ChoreCompletion]:
        """Get all chore completions."""
        return [ChoreCompletion.from_dict(c) for c in self._data.get("completions", [])]

    def get_pending_completions(self) -> list[ChoreCompletion]:
        """Get pending (unapproved) completions."""
        return [c for c in self.get_completions() if not c.approved]

    def add_completion(self, completion: ChoreCompletion) -> None:
        """Add a completion record."""
        if "completions" not in self._data:
            self._data["completions"] = []
        self._data["completions"].append(completion.to_dict())

    def update_completion(self, completion: ChoreCompletion) -> None:
        """Update a completion record."""
        completions = self._data.get("completions", [])
        for i, c in enumerate(completions):
            if c.get("id") == completion.id:
                completions[i] = completion.to_dict()
                return
        _LOGGER.warning(
            "update_completion: completion %s not found (possibly pruned mid-update)",
            completion.id,
        )

    def remove_completion(self, completion_id: str) -> None:
        """Remove a completion record."""
        self._data["completions"] = [c for c in self._data.get("completions", []) if c.get("id") != completion_id]

    # Mandatory-miss management (#532)
    def get_mandatory_misses(self) -> list[MandatoryMiss]:
        """Get all pending mandatory-miss review items."""
        return [MandatoryMiss.from_dict(m) for m in self._data.get("mandatory_misses", [])]

    def add_mandatory_miss(self, miss: MandatoryMiss) -> None:
        """Add a mandatory-miss item."""
        self._data.setdefault("mandatory_misses", []).append(miss.to_dict())

    def update_mandatory_miss(self, miss: MandatoryMiss) -> None:
        """Replace a mandatory-miss item by id."""
        items = self._data.get("mandatory_misses", [])
        for i, m in enumerate(items):
            if m.get("id") == miss.id:
                items[i] = miss.to_dict()
                return

    def remove_mandatory_miss(self, miss_id: str) -> None:
        """Remove a mandatory-miss item by id."""
        self._data["mandatory_misses"] = [m for m in self._data.get("mandatory_misses", []) if m.get("id") != miss_id]

    def remove_mandatory_misses_for_child(self, child_id: str) -> None:
        """Drop a deleted child's mandatory-miss review items (#946)."""
        self._data["mandatory_misses"] = [
            m for m in self._data.get("mandatory_misses", []) if m.get("child_id") != child_id
        ]

    def get_handled_mandatory_keys(self) -> set[str]:
        """Keys of misses a parent already dealt with (#1161), see add_handled_mandatory."""
        return {h.get("key", "") for h in self._data.get("mandatory_handled", [])}

    def add_handled_mandatory(self, key: str, due_date: str) -> None:
        """Remember a dismissed / penalised miss so the detectors never raise it again.

        The detectors are idempotent only while the miss is still stored, and
        every parent action removes it — so without this the 5-minute set-time
        check (and the startup catch-up) raised the same miss again (#1161).
        Only today's and yesterday's misses can be re-detected, so older keys
        are pruned on the way in.
        """
        try:
            cutoff = (date.fromisoformat(due_date) - timedelta(days=2)).isoformat()
        except (TypeError, ValueError):
            cutoff = ""
        kept = [
            h for h in self._data.get("mandatory_handled", []) if h.get("date", "") >= cutoff and h.get("key") != key
        ]
        kept.append({"key": key, "date": due_date})
        self._data["mandatory_handled"] = kept

    def replace_mandatory_misses(self, misses: list[MandatoryMiss]) -> None:
        """Replace the whole mandatory-miss collection."""
        self._data["mandatory_misses"] = [m.to_dict() for m in misses]

    # Reward claims management
    def get_reward_claims(self) -> list[RewardClaim]:
        """Get all reward claims."""
        return [RewardClaim.from_dict(r) for r in self._data.get("reward_claims", [])]

    def get_pending_reward_claims(self) -> list[RewardClaim]:
        """Get pending (unapproved) reward claims."""
        return [c for c in self.get_reward_claims() if not c.approved]

    def add_reward_claim(self, claim: RewardClaim) -> None:
        """Add a reward claim."""
        if "reward_claims" not in self._data:
            self._data["reward_claims"] = []
        self._data["reward_claims"].append(claim.to_dict())

    def update_reward_claim(self, claim: RewardClaim) -> None:
        """Update a reward claim."""
        claims = self._data.get("reward_claims", [])
        for i, c in enumerate(claims):
            if c.get("id") == claim.id:
                claims[i] = claim.to_dict()
                return
        _LOGGER.warning(
            "update_reward_claim: claim %s not found (possibly removed mid-update)",
            claim.id,
        )

    def remove_reward_claim(self, claim_id: str) -> None:
        """Remove a reward claim."""
        self._data["reward_claims"] = [c for c in self._data.get("reward_claims", []) if c.get("id") != claim_id]

    # Penalties management
    def get_penalties(self) -> list[Penalty]:
        """Get all penalties."""
        return [Penalty.from_dict(p) for p in self._data.get("penalties", [])]

    def get_penalty(self, penalty_id: str) -> Penalty | None:
        """Get a penalty by ID."""
        for p in self._data.get("penalties", []):
            if p.get("id") == penalty_id:
                return Penalty.from_dict(p)
        return None

    def add_penalty(self, penalty) -> None:
        """Add a new penalty."""
        self._data.setdefault("penalties", []).append(penalty.to_dict())

    def update_penalty(self, penalty) -> None:
        """Update an existing penalty."""
        penalties = self._data.get("penalties", [])
        for i, p in enumerate(penalties):
            if p.get("id") == penalty.id:
                penalties[i] = penalty.to_dict()
                return
        penalties.append(penalty.to_dict())

    def remove_penalty(self, penalty_id: str) -> None:
        """Remove a penalty."""
        self._data["penalties"] = [p for p in self._data.get("penalties", []) if p.get("id") != penalty_id]

    # Bonuses management
    def get_bonuses(self) -> list[Bonus]:
        """Get all bonuses."""
        return [Bonus.from_dict(b) for b in self._data.get("bonuses", [])]

    def get_bonus(self, bonus_id: str) -> Bonus | None:
        """Get a bonus by ID."""
        for b in self._data.get("bonuses", []):
            if b.get("id") == bonus_id:
                return Bonus.from_dict(b)
        return None

    def add_bonus(self, bonus) -> None:
        """Add a new bonus."""
        self._data.setdefault("bonuses", []).append(bonus.to_dict())

    def update_bonus(self, bonus) -> None:
        """Update an existing bonus."""
        bonuses = self._data.get("bonuses", [])
        for i, b in enumerate(bonuses):
            if b.get("id") == bonus.id:
                bonuses[i] = bonus.to_dict()
                return
        bonuses.append(bonus.to_dict())

    def remove_bonus(self, bonus_id: str) -> None:
        """Remove a bonus."""
        self._data["bonuses"] = [b for b in self._data.get("bonuses", []) if b.get("id") != bonus_id]

    # Custom sounds management (#856)
    def get_custom_sounds(self) -> list[CustomSound]:
        """Get all uploaded custom completion sounds."""
        return [CustomSound.from_dict(s) for s in self._data.get("custom_sounds", [])]

    def get_custom_sound(self, file: str) -> CustomSound | None:
        """Get a custom sound by its stored filename."""
        for s in self._data.get("custom_sounds", []):
            if s.get("file") == file:
                return CustomSound.from_dict(s)
        return None

    def add_custom_sound(self, sound: CustomSound) -> None:
        """Register an uploaded custom sound."""
        self._data.setdefault("custom_sounds", []).append(sound.to_dict())

    def rename_custom_sound(self, file: str, name: str) -> bool:
        """Rename a custom sound. Returns False if it isn't registered."""
        for s in self._data.get("custom_sounds", []):
            if s.get("file") == file:
                s["name"] = name
                return True
        return False

    def remove_custom_sound(self, file: str) -> None:
        """Deregister a custom sound (the file itself is deleted by the caller)."""
        self._data["custom_sounds"] = [s for s in self._data.get("custom_sounds", []) if s.get("file") != file]

    def reset_chores_using_sound(self, sound_value: str, fallback: str = "coin") -> int:
        """Point any chore using ``sound_value`` back at ``fallback``.

        Called when a custom sound is deleted. Without this the chore keeps a
        dangling ``custom:`` reference and silently plays nothing on completion.
        Returns the number of chores rewritten.
        """
        changed = 0
        for c in self._data.get("chores", []):
            if c.get("completion_sound") == sound_value:
                c["completion_sound"] = fallback
                changed += 1
        return changed

    # Badges management
    def get_badges(self) -> list[Badge]:
        """Get all badges."""
        return [Badge.from_dict(b) for b in self._data.get("badges", [])]

    def get_badge(self, badge_id: str) -> Badge | None:
        """Get a badge by ID."""
        for b in self._data.get("badges", []):
            if b.get("id") == badge_id:
                return Badge.from_dict(b)
        return None

    def add_badge(self, badge: Badge) -> None:
        """Add a new badge."""
        self._data.setdefault("badges", []).append(badge.to_dict())

    def update_badge(self, badge: Badge) -> None:
        """Update an existing badge."""
        badges = self._data.get("badges", [])
        for i, b in enumerate(badges):
            if b.get("id") == badge.id:
                badges[i] = badge.to_dict()
                return
        badges.append(badge.to_dict())

    def remove_badge(self, badge_id: str) -> None:
        """Remove a badge and cascade-delete its awards."""
        self._data["badges"] = [b for b in self._data.get("badges", []) if b.get("id") != badge_id]
        self.remove_awards_for_badge(badge_id)

    # Awarded badges management
    def get_awarded_badges(self) -> list[AwardedBadge]:
        """Get all awarded badges."""
        return [AwardedBadge.from_dict(a) for a in self._data.get("awarded_badges", [])]

    def get_awarded_badges_for_child(self, child_id: str) -> list[AwardedBadge]:
        """Get awarded badges for a specific child."""
        return [a for a in self.get_awarded_badges() if a.child_id == child_id]

    def add_awarded_badge(self, awarded: AwardedBadge) -> None:
        """Add an awarded-badge record."""
        self._data.setdefault("awarded_badges", []).append(awarded.to_dict())

    def remove_awarded_badge(self, awarded_id: str) -> None:
        """Remove an awarded-badge record by id."""
        self._data["awarded_badges"] = [a for a in self._data.get("awarded_badges", []) if a.get("id") != awarded_id]

    def remove_awards_for_badge(self, badge_id: str) -> None:
        """Cascade-delete all awards referencing a badge id."""
        self._data["awarded_badges"] = [
            a for a in self._data.get("awarded_badges", []) if a.get("badge_id") != badge_id
        ]

    def remove_awards_for_child(self, child_id: str) -> None:
        """Cascade-delete all awards for a child id."""
        self._data["awarded_badges"] = [
            a for a in self._data.get("awarded_badges", []) if a.get("child_id") != child_id
        ]

    def has_awarded(self, child_id: str, badge_id: str) -> bool:
        """Check whether the child has already earned this badge."""
        for a in self._data.get("awarded_badges", []):
            if a.get("child_id") == child_id and a.get("badge_id") == badge_id:
                return True
        return False

    def _seed_builtin_badges(self, *, is_fresh: bool) -> None:
        """Seed the built-in badge catalogue.

        On fresh install (is_fresh=True): add all built-ins and set the
        backfill_pending flag so existing kid state can be retro-awarded silently.
        On existing install (is_fresh=False): add only built-ins missing from
        storage; preserve parent customisations; do not set backfill flag.
        Idempotent.
        """
        from .coord_badges import BUILTIN_CATALOGUE

        existing = self._data.get("badges", [])
        existing_ids = {b.get("id") for b in existing}

        for builtin in BUILTIN_CATALOGUE:
            if builtin.id not in existing_ids:
                existing.append(builtin.to_dict())

        self._data["badges"] = existing

        if is_fresh:
            self._data["badges_backfill_pending"] = True

    def _migrate_nav_url_default(self) -> None:
        """Rewrite the broken v5.0.2 notification tap target.

        v5.0.2 shipped "/taskmate" as the default, but the panel lives at
        /taskmate-admin (/taskmate is the static-files prefix and 403s), so a
        persisted "/taskmate" is broken for every install. Idempotent.
        """
        settings = self._data.get("settings", {}) or {}
        if settings.get("notification_nav_url") == "/taskmate":
            settings["notification_nav_url"] = DEFAULT_NOTIFICATION_NAV_URL
        for cfg in (self._data.get("notification_config", {}) or {}).values():
            if isinstance(cfg, dict) and cfg.get("nav_url") == "/taskmate":
                cfg["nav_url"] = DEFAULT_NOTIFICATION_NAV_URL

    def _run_notifications_migration(self) -> None:
        """Seed parent_recipients + notification_config from legacy notify_service.

        Idempotent: a guard flag is written by the caller in async_load.
        """
        legacy = (self._data.get("settings", {}) or {}).get("notify_service", "")
        parents: list[dict] = []
        existing_parents = self._data.setdefault("parent_recipients", [])
        existing_services = {r.get("notify_service") for r in existing_parents}
        if legacy and legacy not in existing_services:
            seeded = ParentRecipient(name="Parent", notify_service=legacy)
            parents.append(seeded.to_dict())
        existing_parents.extend(parents)

        # Defaults: previously-active types ON (preserves existing behaviour);
        # new types OFF (no surprise pings on upgrade).
        defaults_on = {"pending_chore_approval", "pending_reward_claim", "badge_earned"}
        defaults_off = {"bedtime_reminder", "streak_at_risk", "all_chores_done"}
        nc = self._data.setdefault("notification_config", {})
        seeded_parent_id = parents[0]["id"] if parents else None

        for tid in defaults_on:
            cfg = NotificationConfig(
                type_id=tid,
                master_enabled=True,
                routes={seeded_parent_id: NotificationRoute(enabled=True)} if seeded_parent_id else {},
            )
            nc[tid] = cfg.to_dict()

        for tid in defaults_off:
            nc[tid] = NotificationConfig(type_id=tid, master_enabled=False).to_dict()

    # --- parent recipients ---
    def get_parent_recipients(self) -> list[ParentRecipient]:
        return [ParentRecipient.from_dict(d) for d in self._data.get("parent_recipients", [])]

    def upsert_parent_recipient(self, p: ParentRecipient) -> None:
        rows = self._data.setdefault("parent_recipients", [])
        for i, row in enumerate(rows):
            if row.get("id") == p.id:
                rows[i] = p.to_dict()
                return
        rows.append(p.to_dict())

    def remove_notification_recipient(self, recipient_id: str) -> bool:
        """Drop a recipient from every notification route and custom reminder.

        ``recipient_id`` is the prefixed id (``child:<id>`` / ``parent:<id>``).
        Returns True if anything changed.
        """
        changed = False
        for raw in (self._data.get("notification_config", {}) or {}).values():
            routes = raw.get("routes") if isinstance(raw, dict) else None
            if isinstance(routes, dict) and recipient_id in routes:
                routes.pop(recipient_id)
                changed = True
        for row in self._data.get("custom_notifications", []) or []:
            ids = row.get("recipient_ids") if isinstance(row, dict) else None
            if isinstance(ids, list) and recipient_id in ids:
                row["recipient_ids"] = [r for r in ids if r != recipient_id]
                changed = True
        return changed

    def _drop_dead_recipient_records(self) -> None:
        """Prune routes, reminders and misses naming a deleted child or parent (#946).

        Called from ``async_load``. Only ``child:``/``parent:`` recipient ids
        are judged — anything else is left alone.
        """
        child_ids = {c.get("id") for c in self._data.get("children", [])}
        parent_ids = {p.get("id") for p in self._data.get("parent_recipients", [])}

        def _dead(rid: str) -> bool:
            if rid.startswith("child:"):
                return rid.split(":", 1)[1] not in child_ids
            if rid.startswith("parent:"):
                return rid not in parent_ids
            return False

        dead: set[str] = set()
        for raw in (self._data.get("notification_config", {}) or {}).values():
            routes = raw.get("routes") if isinstance(raw, dict) else None
            if isinstance(routes, dict):
                dead.update(rid for rid in routes if isinstance(rid, str) and _dead(rid))
        for row in self._data.get("custom_notifications", []) or []:
            ids = row.get("recipient_ids") if isinstance(row, dict) else None
            if isinstance(ids, list):
                dead.update(rid for rid in ids if isinstance(rid, str) and _dead(rid))
        for rid in dead:
            self.remove_notification_recipient(rid)

        misses = self._data.get("mandatory_misses")
        kept = [m for m in misses or [] if m.get("child_id") in child_ids]
        if misses and len(kept) != len(misses):
            self._data["mandatory_misses"] = kept

        if dead or (misses and len(kept) != len(misses)):
            _LOGGER.debug(
                "Dropped %d orphaned notification recipient(s) and %d orphaned mandatory miss(es)",
                len(dead),
                len(misses or []) - len(kept),
            )

    def delete_parent_recipient(self, parent_id: str) -> None:
        self._data["parent_recipients"] = [
            r for r in self._data.get("parent_recipients", []) if r.get("id") != parent_id
        ]

    # --- notification config ---
    def get_notification_config(self, type_id: str) -> NotificationConfig:
        raw = (self._data.get("notification_config", {}) or {}).get(type_id)
        if not raw:
            return NotificationConfig(type_id=type_id)
        return NotificationConfig.from_dict(raw)

    def set_notification_master(self, type_id: str, enabled: bool) -> None:
        cfg = self.get_notification_config(type_id)
        cfg.master_enabled = enabled
        self._data.setdefault("notification_config", {})[type_id] = cfg.to_dict()

    def set_notification_nav_url(self, type_id: str, nav_url: str) -> None:
        cfg = self.get_notification_config(type_id)
        cfg.nav_url = nav_url
        self._data.setdefault("notification_config", {})[type_id] = cfg.to_dict()

    def set_notification_group(self, type_id: str, group: str) -> None:
        cfg = self.get_notification_config(type_id)
        cfg.group = group
        self._data.setdefault("notification_config", {})[type_id] = cfg.to_dict()

    def set_notification_route(self, type_id: str, recipient_id: str, route: NotificationRoute) -> None:
        cfg = self.get_notification_config(type_id)
        cfg.routes[recipient_id] = route
        self._data.setdefault("notification_config", {})[type_id] = cfg.to_dict()

    def get_all_notification_configs(self) -> dict[str, NotificationConfig]:
        return {
            tid: NotificationConfig.from_dict(raw)
            for tid, raw in (self._data.get("notification_config", {}) or {}).items()
        }

    # --- custom notifications ---
    def get_custom_notifications(self) -> list[CustomNotification]:
        return [CustomNotification.from_dict(d) for d in self._data.get("custom_notifications", [])]

    def upsert_custom_notification(self, n: CustomNotification) -> None:
        rows = self._data.setdefault("custom_notifications", [])
        for i, row in enumerate(rows):
            if row.get("id") == n.id:
                rows[i] = n.to_dict()
                return
        rows.append(n.to_dict())

    def delete_custom_notification(self, custom_id: str) -> None:
        self._data["custom_notifications"] = [
            r for r in self._data.get("custom_notifications", []) if r.get("id") != custom_id
        ]

    # --- streak-at-risk cutoff ---
    def get_streak_at_risk_cutoff(self) -> str:
        return (self._data.get("settings", {}) or {}).get("streak_at_risk_cutoff_time", "20:00")

    def set_streak_at_risk_cutoff(self, hhmm: str) -> None:
        self._data.setdefault("settings", {})["streak_at_risk_cutoff_time"] = hhmm

    def get_parent_user_ids(self) -> list[str]:
        """HA user IDs granted the non-admin TaskMate parent role (#661)."""
        raw = (self._data.get("settings", {}) or {}).get("parent_user_ids", [])
        if not isinstance(raw, list):
            return []
        return [x for x in raw if isinstance(x, str) and x]

    def get_parents_manage_chores(self) -> bool:
        """True when listed non-admin parents may add and edit chores (#1324).

        Off by default: chore definitions stay admin-only unless an admin
        switches this on in Settings.
        """
        return (self._data.get("settings", {}) or {}).get("parents_manage_chores", False) is True

    def user_manages_chores(self, user_id: str) -> bool:
        """True if a non-admin ``user_id`` may manage chores (#1324).

        Callers check admin rights first; this only covers the parent route.
        """
        return bool(user_id) and self.get_parents_manage_chores() and user_id in self.get_parent_user_ids()

    def get_chore_undo_seconds(self) -> int:
        """Seconds a child has to undo their own auto-approved chore (#918).

        0 (the default) switches child undo off entirely. Anything stored that
        isn't a whole number reads as 0, and the value is clamped to 0..3600.
        """
        value = (self._data.get("settings", {}) or {}).get("chore_undo_seconds", 0)
        if isinstance(value, bool):
            return 0
        try:
            return max(0, min(3600, int(value)))
        except (TypeError, ValueError, OverflowError):
            return 0

    def get_require_linked_child(self) -> bool:
        """True when acting *as* a child requires that child to be linked.

        Off by default: the shared-tablet/kiosk setup (nobody linked, one
        household account drives every child) is the common deployment and
        must keep working on upgrade. Households where each child has their
        own Home Assistant login can switch this on to stop one child acting
        through another's profile.
        """
        return bool((self._data.get("settings", {}) or {}).get("require_linked_child", False))

    def set_parent_user_ids(self, ids: list[str]) -> None:
        """Replace the parent role list (deduped, order-preserving, strings only)."""
        seen: list[str] = []
        for x in ids or []:
            if isinstance(x, str) and x and x not in seen:
                seen.append(x)
        self._data.setdefault("settings", {})["parent_user_ids"] = seen

    # --- mandatory reminder escalation (FEAT-6) ---
    def get_escalation_reminder_minutes(self) -> int:
        """Minutes after a mandatory miss before the child reminder escalates."""
        try:
            return max(1, int((self._data.get("settings", {}) or {}).get("mandatory_escalation_reminder_minutes", 30)))
        except (TypeError, ValueError):
            return 30

    def get_escalation_parent_minutes(self) -> int:
        """Minutes after a mandatory miss before the parent alert escalates."""
        try:
            return max(1, int((self._data.get("settings", {}) or {}).get("mandatory_escalation_parent_minutes", 120)))
        except (TypeError, ValueError):
            return 120

    def set_escalation_minutes(self, reminder_minutes: int, parent_minutes: int) -> None:
        s = self._data.setdefault("settings", {})
        s["mandatory_escalation_reminder_minutes"] = max(1, int(reminder_minutes))
        s["mandatory_escalation_parent_minutes"] = max(1, int(parent_minutes))

    # --- presence-aware reminders (#926) ---
    def get_presence_arrival_min_away(self) -> int:
        """Minutes a child must have been away for their arrival to earn a nudge."""
        try:
            value = (self._data.get("settings", {}) or {}).get(
                "presence_arrival_min_away", DEFAULT_PRESENCE_ARRIVAL_MIN_AWAY
            )
            return max(0, int(value))
        except (TypeError, ValueError):
            return DEFAULT_PRESENCE_ARRIVAL_MIN_AWAY

    def set_presence_arrival_min_away(self, minutes: int) -> None:
        self._data.setdefault("settings", {})["presence_arrival_min_away"] = max(0, int(minutes))

    # Task groups management
    def get_task_groups(self) -> list[TaskGroup]:
        """Get all task groups."""
        return [TaskGroup.from_dict(g) for g in self._data.get("task_groups", [])]

    def get_task_group(self, group_id: str) -> TaskGroup | None:
        """Get a task group by ID."""
        for g in self._data.get("task_groups", []):
            if g.get("id") == group_id:
                return TaskGroup.from_dict(g)
        return None

    def get_task_group_for_chore(self, chore_id: str) -> TaskGroup | None:
        """Return the group that contains this chore, or None."""
        for g in self._data.get("task_groups", []):
            if chore_id in g.get("chore_ids", []):
                return TaskGroup.from_dict(g)
        return None

    def add_task_group(self, group: TaskGroup) -> None:
        """Add a task group."""
        self._data.setdefault("task_groups", []).append(group.to_dict())

    def update_task_group(self, group: TaskGroup) -> None:
        """Update an existing task group."""
        groups = self._data.get("task_groups", [])
        for i, g in enumerate(groups):
            if g.get("id") == group.id:
                groups[i] = group.to_dict()
                return
        groups.append(group.to_dict())

    def remove_task_group(self, group_id: str) -> None:
        """Remove a task group."""
        self._data["task_groups"] = [g for g in self._data.get("task_groups", []) if g.get("id") != group_id]

    def remove_chore_from_task_groups(self, chore_id: str) -> None:
        """Strip a chore ID from every group (used on chore delete)."""
        for g in self._data.get("task_groups", []):
            if chore_id in g.get("chore_ids", []):
                g["chore_ids"] = [c for c in g["chore_ids"] if c != chore_id]

    # Scheduled config changes (#675)
    def get_scheduled_changes(self) -> list[ScheduledChange]:
        """All scheduled changes, pending and already applied."""
        return [ScheduledChange.from_dict(c) for c in self._data.get("scheduled_changes", [])]

    def get_scheduled_change(self, change_id: str) -> ScheduledChange | None:
        for c in self._data.get("scheduled_changes", []):
            if c.get("id") == change_id:
                return ScheduledChange.from_dict(c)
        return None

    def add_scheduled_change(self, change: ScheduledChange) -> None:
        self._data.setdefault("scheduled_changes", []).append(change.to_dict())

    def update_scheduled_change(self, change: ScheduledChange) -> None:
        changes = self._data.setdefault("scheduled_changes", [])
        for i, c in enumerate(changes):
            if c.get("id") == change.id:
                changes[i] = change.to_dict()
                return
        changes.append(change.to_dict())

    def remove_scheduled_change(self, change_id: str) -> None:
        self._data["scheduled_changes"] = [
            c for c in self._data.get("scheduled_changes", []) if c.get("id") != change_id
        ]

    def remove_scheduled_changes_for_chore(self, chore_id: str) -> None:
        """Drop a deleted chore's queued changes so they can't fire on nothing."""
        self._data["scheduled_changes"] = [
            c for c in self._data.get("scheduled_changes", []) if c.get("chore_id") != chore_id
        ]

    # Points transactions management
    def get_points_transactions(self) -> list[PointsTransaction]:
        """Get all points transactions."""
        return [PointsTransaction.from_dict(t) for t in self._data.get("points_transactions", [])]

    def add_points_transaction(
        self, transaction: PointsTransaction, *, count_for_season: bool = True, reverses_season: bool = False
    ) -> None:
        """Add a points transaction record.

        ``count_for_season=False`` records a positive row that returns the
        child's own points rather than awarding new ones (e.g. taking savings
        back out of a wish, #932), so it must not count towards the leaderboard.
        ``reverses_season=True`` records a negative row that takes back a bonus
        the leaderboard already counted (a milestone, quest, challenge or
        weekly-target reversal), so the tally comes down with it — otherwise an
        undo-and-redo would farm season points. Penalties and spending stay
        off the tally either way.
        """
        if "points_transactions" not in self._data:
            self._data["points_transactions"] = []
        self._data["points_transactions"].append(transaction.to_dict())

        # Accumulate season (leaderboard) points from every positive award here,
        # the single choke point all awards flow through — the rolling 200-cap on
        # transactions makes them unreliable for a monthly total (FEAT-2).
        if transaction.points > 0 and count_for_season:
            self.record_season_points(transaction.child_id, transaction.points, transaction.created_at)
        elif transaction.points < 0 and reverses_season:
            self.reverse_season_points(transaction.child_id, -transaction.points, transaction.created_at)

        # Keep only the last 200 transactions to avoid unbounded storage growth
        if len(self._data["points_transactions"]) > 200:
            self._data["points_transactions"] = self._data["points_transactions"][-200:]

    # ── Leaderboard seasons (FEAT-2) ──────────────────────────────────────
    def record_season_points(self, child_id: str, points: int, when) -> None:
        """Add ``points`` to ``child_id``'s tally for the calendar month of ``when``."""
        if points <= 0 or not child_id:
            return
        key = when.strftime("%Y-%m")
        seasons = self._data.setdefault("season_points", {})
        month = seasons.setdefault(key, {})
        month[child_id] = month.get(child_id, 0) + int(points)
        # Keep ~13 months so year-over-year stays available without unbounded growth.
        if len(seasons) > 13:
            for stale in sorted(seasons)[:-13]:
                del seasons[stale]

    def reverse_season_points(self, child_id: str, points: int, when) -> None:
        """Take ``points`` back off ``child_id``'s tally for ``when``'s month (floored at 0)."""
        if points <= 0 or not child_id:
            return
        key = when.strftime("%Y-%m")
        month = (self._data.get("season_points", {}) or {}).get(key)
        if not isinstance(month, dict) or child_id not in month:
            return
        month[child_id] = max(0, int(month.get(child_id, 0) or 0) - int(points))

    def get_season_points(self, ym: str) -> dict[str, int]:
        """Per-child points earned in calendar month ``ym`` ("YYYY-MM")."""
        return dict((self._data.get("season_points", {}) or {}).get(ym, {}))

    # ── Allowance payout ledger (FEAT-3) ──────────────────────────────────
    def get_allowance_payouts(self) -> list[dict]:
        """Recorded allowance payouts, oldest first."""
        return list(self._data.get("allowance_payouts", []))

    def add_allowance_payout(self, entry: dict) -> None:
        """Append an allowance payout; cap the ledger at 500 entries."""
        ledger = self._data.setdefault("allowance_payouts", [])
        ledger.append(entry)
        if len(ledger) > 500:
            del ledger[:-500]

    def get_season_champions(self) -> list[dict]:
        """Recorded monthly champions, oldest first."""
        return list(self._data.get("season_champions", []))

    def add_season_champion(self, entry: dict) -> None:
        """Record a month's champion once; cap history at 24 months."""
        champs = self._data.setdefault("season_champions", [])
        if any(c.get("month") == entry.get("month") for c in champs):
            return
        champs.append(entry)
        if len(champs) > 24:
            del champs[:-24]

    def remove_points_transaction(self, transaction_id: str) -> bool:
        """Remove a points transaction by id. Returns True if one was removed."""
        txns = self._data.get("points_transactions", [])
        for i, t in enumerate(txns):
            if t.get("id") == transaction_id:
                del txns[i]
                return True
        return False

    # ── Admin audit log ──────────────────────────────────────────────────
    def get_audit_log(self) -> list[dict]:
        """Return admin audit entries, newest first."""
        return list(reversed(self._data.get("audit_log", [])))

    def add_audit_entry(self, entry: dict) -> None:
        """Append an audit entry, capping the log at 500 (oldest routine dropped).

        Truncation is counted, not silent: without a marker, generating 500
        routine entries quietly pushes an earlier one out of the log and the
        reader has no way to tell that anything is missing.
        """
        entry = {k: v[:AUDIT_TEXT_MAX] if isinstance(v, str) else v for k, v in entry.items()}
        log = self._data.setdefault("audit_log", [])
        last = log[-1] if log else None
        if (
            isinstance(last, dict)
            and all(last.get(k) == entry.get(k) for k in ("user_id", "action", "target"))
            and _within_seconds(last.get("ts"), entry.get("ts"), 60)
        ):
            # The same actor repeating the same thing inside a minute is one
            # line with a count, not a run that scrolls everything else out.
            last["count"] = int(last.get("count", 1) or 1) + 1
            last["ts"] = entry.get("ts", last.get("ts"))
            return
        log.append(entry)
        excess = len(log) - AUDIT_LOG_CAP
        if excess > 0:
            # Routine lines age out first. A refused attempt is the thing the
            # log exists to show, and a child who was refused could otherwise
            # scroll it off the end with a few hundred ordinary completions.
            # Only when the denials alone are over the cap do the oldest go.
            # Denials past their share go before any routine line does, so a
            # caller refused over and over can't clear the log either.
            spare = min(excess, max(0, sum(map(_is_denied_audit_entry, log)) - AUDIT_DENIED_KEEP))
            excess -= spare
            keep = []
            for item in log:
                if spare > 0 and _is_denied_audit_entry(item):
                    spare -= 1
                    continue
                if excess > 0 and not _is_denied_audit_entry(item):
                    excess -= 1
                    continue
                keep.append(item)
            if excess > 0:
                del keep[:excess]
            dropped = len(log) - len(keep)
            log[:] = keep
            self._data["audit_log_dropped"] = int(self._data.get("audit_log_dropped", 0) or 0) + dropped

    def get_audit_dropped_count(self) -> int:
        """How many audit entries have aged out of the capped log."""
        try:
            return int(self._data.get("audit_log_dropped", 0) or 0)
        except (TypeError, ValueError):
            return 0

    def clear_audit_log(self) -> None:
        """Remove all audit entries."""
        self._data["audit_log"] = []
        self._data["audit_log_dropped"] = 0

    # ── Reject reasons (#976) ────────────────────────────────────────────
    # Rejection deletes the completion / claim, so the reason a parent gave is
    # kept here instead: small dicts (see coord_rejections), newest last.
    def get_rejections(self) -> list[dict]:
        rows = self._data.get("rejections")
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []

    def set_rejections(self, rows: list[dict]) -> None:
        self._data["rejections"] = list(rows)

    # ── Needs attention report ───────────────────────────────────────────
    # One section, absent until something is written to it:
    #   added     {chore_id: ISO day the chore joined the list}
    #   rejected  [{"c": chore_id, "k": child_id, "d": ISO day, "r": reason}]
    #   ignored   {chore_id: ISO day the chore comes back to the report}
    # Reading never creates it, so opening the report writes nothing.
    def _attention_section(self) -> dict:
        return self.get_section("needs_attention", dict)

    def _attention_value(self, key: str, kind: type):
        section = self._data.get("needs_attention")
        value = section.get(key) if isinstance(section, dict) else None
        return value if isinstance(value, kind) else kind()

    def get_attention_added(self) -> dict[str, str]:
        return dict(self._attention_value("added", dict))

    def get_attention_rejections(self) -> list[dict]:
        return [r for r in self._attention_value("rejected", list) if isinstance(r, dict)]

    def set_attention_rejections(self, rows: list[dict]) -> None:
        self._attention_section()["rejected"] = list(rows)

    def get_attention_ignored(self) -> dict[str, str]:
        return dict(self._attention_value("ignored", dict))

    def set_attention_ignored(self, ignored: dict[str, str]) -> None:
        self._attention_section()["ignored"] = dict(ignored)

    # ── Surprise inspections (#981) ──────────────────────────────────────
    # Their own key: {"items": [inspection dicts, see coord_inspections],
    # "last_pick": ISO date of the last random daily pick, "last_pick_child"}.
    def _inspection_store(self) -> dict:
        store = self._data.get("inspections")
        if not isinstance(store, dict):
            store = {"items": []}
            self._data["inspections"] = store
        return store

    def get_inspections(self) -> list[dict]:
        store = self._data.get("inspections")
        rows = store.get("items") if isinstance(store, dict) else None
        return [dict(r) for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []

    def set_inspections(self, rows: list[dict]) -> None:
        self._inspection_store()["items"] = [dict(r) for r in rows]

    def get_inspection_meta(self, key: str, default: str = "") -> str:
        store = self._data.get("inspections")
        return str(store.get(key) or default) if isinstance(store, dict) else default

    def set_inspection_meta(self, key: str, value: str) -> None:
        self._inspection_store()[key] = value

    # ── Chore swap requests ──────────────────────────────────────────────
    def get_swap_requests(self) -> list[dict]:
        return list(self._data.get("swap_requests", []))

    def add_swap_request(self, req: dict) -> None:
        self._data.setdefault("swap_requests", []).append(req)

    def update_swap_request(self, req_id: str, **changes) -> bool:
        for r in self._data.get("swap_requests", []):
            if r.get("id") == req_id:
                r.update(changes)
                return True
        return False

    def remove_swap_request(self, req_id: str) -> bool:
        reqs = self._data.get("swap_requests", [])
        for i, r in enumerate(reqs):
            if r.get("id") == req_id:
                del reqs[i]
                return True
        return False

    def _drop_dead_swap_requests(self) -> None:
        """Prune swap requests that are settled, dangling or stale (#783, #785, #1275).

        Called from ``async_load``. A request survives only when it is still
        pending, was made today, *and* every id it names still resolves — the
        chore, the requester, and ``from_child_id`` when set (it is "" for a
        chore with no cached assignee yet, which is a normal request, not a
        dead reference). A request from an earlier day goes too: a swap only
        ever covers the day it was asked for, so HA being down at midnight
        must not leave yesterday's request approvable.
        """
        swap_requests = self._data.get("swap_requests")
        if not swap_requests:
            return

        chore_ids = {c.get("id") for c in self._data.get("chores", [])}
        child_ids = {c.get("id") for c in self._data.get("children", [])}
        today = dt_util.as_local(dt_util.now()).date().isoformat()

        def _alive(req: dict) -> bool:
            if req.get("status") != "pending":
                return False
            if swap_request_day(req) != today:
                return False
            if req.get("chore_id") not in chore_ids:
                return False
            if req.get("requester_id") not in child_ids:
                return False
            from_id = req.get("from_child_id") or ""
            return not from_id or from_id in child_ids

        kept = [r for r in swap_requests if _alive(r)]
        if len(kept) != len(swap_requests):
            _LOGGER.debug(
                "Dropped %d settled or orphaned swap request(s) from storage",
                len(swap_requests) - len(kept),
            )
            self._data["swap_requests"] = kept

    def prune_stale_swap_requests(self, keep_date: str) -> int:
        """Drop pending swap requests made on any day but keep_date (#1275).

        A swap moves one day's rotation turn, so a request left pending past
        midnight no longer means anything: approving it would move the new
        day's turn instead. Returns how many were dropped.
        """
        reqs = self._data.get("swap_requests", [])
        kept = [r for r in reqs if swap_request_day(r) == keep_date]
        if len(kept) != len(reqs):
            self._data["swap_requests"] = kept
        return len(reqs) - len(kept)

    def remove_swap_requests_for_chore(self, chore_id: str) -> None:
        """Drop a deleted chore's swap requests so they can't linger in the
        approval queue with nothing to approve."""
        self._data["swap_requests"] = [r for r in self._data.get("swap_requests", []) if r.get("chore_id") != chore_id]

    def remove_swap_requests_for_child(self, child_id: str) -> None:
        """Drop swap requests a deleted child is either side of.

        Both ends matter: the requester is who the handover goes *to*, and
        `from_child_id` is who it comes from and is rendered in the queue.
        Either being gone makes the request undeliverable.
        """
        self._data["swap_requests"] = [
            r
            for r in self._data.get("swap_requests", [])
            if r.get("requester_id") != child_id and r.get("from_child_id") != child_id
        ]

    # ── Teamwork chore joins (#928) ─────────────────────────────────────
    # {chore_id: {"date": "YYYY-MM-DD", "joined": [{"child_id", "joined_at",
    # "photo_url"?}]}}. Runtime state for the occurrence in progress, kept out
    # of the chore record so an editor save can never wipe (or resurrect) it.
    # Only the current day's entry counts; anything older is dead on read.
    def get_team_joins(self, chore_id: str, day: str) -> list[dict]:
        entry = self._data.get("team_joins", {}).get(chore_id)
        if not isinstance(entry, dict) or entry.get("date") != day:
            return []
        return [dict(j) for j in entry.get("joined", []) if isinstance(j, dict) and j.get("child_id")]

    def set_team_joins(self, chore_id: str, day: str, joined: list[dict]) -> None:
        store = self._data.setdefault("team_joins", {})
        if joined:
            store[chore_id] = {"date": day, "joined": [dict(j) for j in joined]}
        else:
            store.pop(chore_id, None)

    def remove_team_joins_for_chore(self, chore_id: str) -> None:
        self._data.get("team_joins", {}).pop(chore_id, None)

    def remove_team_joins_for_child(self, child_id: str) -> None:
        """Take a deleted child out of every team they had joined."""
        store = self._data.get("team_joins", {})
        for chore_id in list(store):
            entry = store[chore_id]
            kept = [j for j in entry.get("joined", []) if j.get("child_id") != child_id]
            if kept:
                entry["joined"] = kept
            else:
                store.pop(chore_id, None)

    def prune_team_joins(self, keep_date: str) -> None:
        """Drop joins from any day but keep_date — the occurrence rolled over."""
        store = self._data.get("team_joins", {})
        for chore_id in list(store):
            if store[chore_id].get("date") != keep_date:
                store.pop(chore_id, None)

    # ── Multipart chore steps (#1253) ───────────────────────────────────
    # {chore_id: {child_id: {"date": "YYYY-MM-DD", "round": n, "done": [step_id]}}}.
    # Runtime state for today, kept out of the chore record so an editor
    # save can never wipe it. ``round`` is how many times the child had
    # completed the chore today when the ticks were made, so a chore done
    # more than once a day starts each go with a clean checklist. Only the
    # current day's entry counts; anything older is dead on read.
    def get_step_progress(self, chore_id: str, child_id: str, day: str) -> dict:
        entry = (self._data.get("chore_steps", {}).get(chore_id) or {}).get(child_id)
        if not isinstance(entry, dict) or entry.get("date") != day:
            return {}
        done = [s for s in entry.get("done", []) if isinstance(s, str) and s]
        try:
            round_no = int(entry.get("round", 0) or 0)
        except (TypeError, ValueError):
            round_no = 0
        return {"date": day, "round": round_no, "done": done}

    def set_step_progress(self, chore_id: str, child_id: str, day: str, round_no: int, done: list[str]) -> None:
        store = self._data.setdefault("chore_steps", {})
        kids = store.setdefault(chore_id, {})
        if done:
            kids[child_id] = {"date": day, "round": int(round_no), "done": list(done)}
        else:
            kids.pop(child_id, None)
        if not kids:
            store.pop(chore_id, None)

    # ── Points loans ────────────────────────────────────────────────────
    # {child_id: {"id", "status", "amount", "owed", "reward_id", "reward_name",
    # "requested_at", ...}}: one loan per child. ``status`` is "pending" (asked
    # for), "open" (approved, being paid back), "repaid" or "forgiven"; a
    # finished loan stays until the child's next one replaces it, so undoing
    # a chore that paid part of it back still knows what happened to it. The
    # key is absent altogether on an install that never used loans.
    def get_loan(self, child_id: str) -> dict | None:
        store = self._data.get("loans")
        entry = store.get(child_id) if isinstance(store, dict) else None
        return entry if isinstance(entry, dict) else None

    def get_loans(self) -> dict[str, dict]:
        store = self._data.get("loans")
        if not isinstance(store, dict):
            return {}
        return {cid: entry for cid, entry in store.items() if isinstance(entry, dict)}

    def set_loan(self, child_id: str, loan: dict) -> None:
        store = self._data.get("loans")
        if not isinstance(store, dict):
            store = self._data["loans"] = {}
        store[child_id] = loan

    def remove_loan(self, child_id: str) -> None:
        store = self._data.get("loans")
        if not isinstance(store, dict):
            return
        store.pop(child_id, None)
        if not store:
            self._data.pop("loans", None)

    # ── Handover notes ──────────────────────────────────────────────────
    # {chore_id: {"text", "from", "at", "completion_id"}}: the one note a
    # chore carries for whoever has it next. Runtime state, kept out of the
    # chore record so an editor save can never wipe (or resurrect) it. The
    # section only exists once a note has been written.
    def get_handover_notes(self) -> dict[str, dict]:
        store = self._data.get("handover_notes")
        if not isinstance(store, dict):
            return {}
        return {cid: dict(n) for cid, n in store.items() if isinstance(n, dict) and n.get("text")}

    def get_handover_note(self, chore_id: str) -> dict | None:
        store = self._data.get("handover_notes")
        note = store.get(chore_id) if isinstance(store, dict) else None
        return dict(note) if isinstance(note, dict) and note.get("text") else None

    def set_handover_note(self, chore_id: str, note: dict) -> None:
        store = self._data.get("handover_notes")
        if not isinstance(store, dict):
            store = self._data["handover_notes"] = {}
        store[chore_id] = dict(note)

    def remove_handover_note(self, chore_id: str) -> bool:
        store = self._data.get("handover_notes")
        if not isinstance(store, dict):
            return False
        return store.pop(chore_id, None) is not None

    def remove_handover_note_of_completion(self, completion_id: str) -> None:
        """Drop the note written with a completion that was undone or rejected."""
        store = self._data.get("handover_notes")
        if not isinstance(store, dict):
            return
        for chore_id in [
            cid for cid, n in store.items() if isinstance(n, dict) and n.get("completion_id") == completion_id
        ]:
            store.pop(chore_id, None)

    def remove_handover_notes_from_child(self, child_id: str) -> None:
        store = self._data.get("handover_notes")
        if not isinstance(store, dict):
            return
        for chore_id in [cid for cid, n in store.items() if isinstance(n, dict) and n.get("from") == child_id]:
            store.pop(chore_id, None)

    # ── Training mode ───────────────────────────────────────────────────
    # {chore_id: {child_id: {"done": n, "tries": ["YYYY-MM-DD", ...]}}}.
    # ``done`` is how many of the child's goes at the chore a parent has
    # approved while training was on; ``tries`` are the days the child had a
    # go while still learning (those days never count as missed). Only
    # chores with training switched on ever get an entry, and the key is
    # absent altogether on an install that never used it.
    def get_training(self, chore_id: str, child_id: str) -> dict:
        entry = (self._data.get("chore_training", {}).get(chore_id) or {}).get(child_id)
        if not isinstance(entry, dict):
            return {"done": 0, "tries": []}
        try:
            done = max(0, int(entry.get("done", 0) or 0))
        except (TypeError, ValueError):
            done = 0
        tries = entry.get("tries")
        return {
            "done": done,
            "tries": [d for d in tries if isinstance(d, str) and d] if isinstance(tries, list) else [],
        }

    def set_training(self, chore_id: str, child_id: str, done: int, tries: list[str]) -> None:
        store = self._data.setdefault("chore_training", {})
        kids = store.setdefault(chore_id, {})
        entry: dict = {}
        if done > 0:
            entry["done"] = int(done)
        if tries:
            entry["tries"] = list(tries)
        if entry:
            kids[child_id] = entry
        else:
            kids.pop(child_id, None)
        if not kids:
            store.pop(chore_id, None)
        if not store:
            self._data.pop("chore_training", None)

    def get_training_children(self, chore_id: str) -> list[str]:
        kids = self._data.get("chore_training", {}).get(chore_id)
        return list(kids) if isinstance(kids, dict) else []

    def get_training_chores(self) -> list[str]:
        store = self._data.get("chore_training", {})
        return list(store) if isinstance(store, dict) else []

    def remove_training_for_chore(self, chore_id: str) -> None:
        store = self._data.get("chore_training")
        if isinstance(store, dict):
            store.pop(chore_id, None)
            if not store:
                self._data.pop("chore_training", None)

    def remove_training_for_child(self, child_id: str) -> None:
        store = self._data.get("chore_training")
        if not isinstance(store, dict):
            return
        for chore_id in list(store):
            kids = store[chore_id]
            if isinstance(kids, dict):
                kids.pop(child_id, None)
            if not kids:
                store.pop(chore_id, None)
        if not store:
            self._data.pop("chore_training", None)

    # ── Skill tracks ────────────────────────────────────────────────────
    # ``skills`` is [{"id", "name", "icon"}], at most MAX_SKILLS of them.
    # ``skill_progress`` is {child_id: {skill_id: approved completions}},
    # holding only counts above zero. Both keys are absent altogether on an
    # install that never made a skill.
    def get_skills(self) -> list[dict]:
        raw = self._data.get("skills")
        if not isinstance(raw, list):
            return []
        return [
            {"id": str(s["id"]), "name": str(s.get("name", "") or ""), "icon": str(s.get("icon", "") or "")}
            for s in raw
            if isinstance(s, dict) and s.get("id")
        ]

    def set_skills(self, skills: list[dict]) -> None:
        if skills:
            self._data["skills"] = [dict(s) for s in skills]
        else:
            self._data.pop("skills", None)

    def get_skill_counts(self, child_id: str) -> dict[str, int]:
        kids = self._data.get("skill_progress")
        raw = kids.get(child_id) if isinstance(kids, dict) else None
        if not isinstance(raw, dict):
            return {}
        out: dict[str, int] = {}
        for skill_id, count in raw.items():
            try:
                number = int(count or 0)
            except (TypeError, ValueError):
                continue
            if number > 0:
                out[str(skill_id)] = number
        return out

    def get_skill_count(self, child_id: str, skill_id: str) -> int:
        return self.get_skill_counts(child_id).get(skill_id, 0)

    def set_skill_count(self, child_id: str, skill_id: str, count: int) -> None:
        store = self._data.setdefault("skill_progress", {})
        mine = store.setdefault(child_id, {})
        if count > 0:
            mine[skill_id] = int(count)
        else:
            mine.pop(skill_id, None)
        if not mine:
            store.pop(child_id, None)
        if not store:
            self._data.pop("skill_progress", None)

    def remove_skill_progress_for_child(self, child_id: str) -> None:
        store = self._data.get("skill_progress")
        if isinstance(store, dict):
            store.pop(child_id, None)
            if not store:
                self._data.pop("skill_progress", None)

    def remove_skill_progress_for_skill(self, skill_id: str) -> None:
        store = self._data.get("skill_progress")
        if not isinstance(store, dict):
            return
        for child_id in list(store):
            mine = store[child_id]
            if isinstance(mine, dict):
                mine.pop(skill_id, None)
            if not mine:
                store.pop(child_id, None)
        if not store:
            self._data.pop("skill_progress", None)

    def remove_step_progress_for_chore(self, chore_id: str) -> None:
        self._data.get("chore_steps", {}).pop(chore_id, None)

    def remove_step_progress_for_child(self, child_id: str) -> None:
        store = self._data.get("chore_steps", {})
        for chore_id in list(store):
            kids = store[chore_id]
            if isinstance(kids, dict):
                kids.pop(child_id, None)
            if not kids:
                store.pop(chore_id, None)

    def prune_step_progress(self, keep_date: str) -> None:
        """Drop step ticks from any day but keep_date: the day rolled over."""
        store = self._data.get("chore_steps", {})
        for chore_id in list(store):
            kids = store[chore_id]
            if not isinstance(kids, dict):
                store.pop(chore_id, None)
                continue
            for child_id in list(kids):
                entry = kids[child_id]
                if not isinstance(entry, dict) or entry.get("date") != keep_date:
                    kids.pop(child_id, None)
            if not kids:
                store.pop(chore_id, None)

    # ── Wishlist (#932) ──────────────────────────────────────────────────
    # Wishes are their own records, not rewards: a child creates them and a
    # parent approves them. A wish's own saved points and pledges live on the
    # record; the reward claim a funded wish turns into points back at it.
    def get_wishes(self) -> list[Wish]:
        return [Wish.from_dict(w) for w in self._data.get("wishes", []) if isinstance(w, dict)]

    def get_wish(self, wish_id: str) -> Wish | None:
        for w in self._data.get("wishes", []):
            if isinstance(w, dict) and w.get("id") == wish_id:
                return Wish.from_dict(w)
        return None

    def upsert_wish(self, wish: Wish) -> None:
        rows = self._data.setdefault("wishes", [])
        for i, row in enumerate(rows):
            if isinstance(row, dict) and row.get("id") == wish.id:
                rows[i] = wish.to_dict()
                return
        rows.append(wish.to_dict())

    def remove_wish(self, wish_id: str) -> None:
        self._data["wishes"] = [
            w for w in self._data.get("wishes", []) if not (isinstance(w, dict) and w.get("id") == wish_id)
        ]

    def remove_wishes_for_child(self, child_id: str) -> list[Wish]:
        """Drop a deleted child's wishes; returns them so their images can go too."""
        removed = [w for w in self.get_wishes() if w.child_id == child_id]
        self._data["wishes"] = [
            w for w in self._data.get("wishes", []) if not (isinstance(w, dict) and w.get("child_id") == child_id)
        ]
        return removed

    # ── Bounty board (#931) ──────────────────────────────────────────────
    # Their own list, not chores: a bounty is a one-off with a claim lock and
    # a lifecycle of its own. Missing on installs from before the feature, so
    # every reader defaults it.
    def get_bounties(self) -> list[Bounty]:
        return [Bounty.from_dict(b) for b in self._data.get("bounties", []) if isinstance(b, dict)]

    def get_bounty(self, bounty_id: str) -> Bounty | None:
        for b in self._data.get("bounties", []):
            if isinstance(b, dict) and b.get("id") == bounty_id:
                return Bounty.from_dict(b)
        return None

    def add_bounty(self, bounty: Bounty) -> None:
        self._data.setdefault("bounties", []).append(bounty.to_dict())

    def update_bounty(self, bounty: Bounty) -> None:
        items = self._data.setdefault("bounties", [])
        for i, b in enumerate(items):
            if isinstance(b, dict) and b.get("id") == bounty.id:
                items[i] = bounty.to_dict()
                return
        items.append(bounty.to_dict())

    def remove_bounty(self, bounty_id: str) -> None:
        self._data["bounties"] = [
            b for b in self._data.get("bounties", []) if not (isinstance(b, dict) and b.get("id") == bounty_id)
        ]

    # ── Chore auctions (#982) ────────────────────────────────────────────
    # Their own list: an auction is about one occurrence of a chore, not the
    # chore itself, so the chore record is never touched. Missing on installs
    # from before the feature, so every reader defaults it.
    def get_auctions(self) -> list[Auction]:
        return [Auction.from_dict(a) for a in self._data.get("auctions", []) if isinstance(a, dict)]

    def get_auction(self, auction_id: str) -> Auction | None:
        for a in self._data.get("auctions", []):
            if isinstance(a, dict) and a.get("id") == auction_id:
                return Auction.from_dict(a)
        return None

    def add_auction(self, auction: Auction) -> None:
        self._data.setdefault("auctions", []).append(auction.to_dict())

    def update_auction(self, auction: Auction) -> None:
        items = self._data.setdefault("auctions", [])
        for i, a in enumerate(items):
            if isinstance(a, dict) and a.get("id") == auction.id:
                items[i] = auction.to_dict()
                return
        items.append(auction.to_dict())

    def remove_auction(self, auction_id: str) -> None:
        self._data["auctions"] = [
            a for a in self._data.get("auctions", []) if not (isinstance(a, dict) and a.get("id") == auction_id)
        ]

    # ── Quests (chore chains) ────────────────────────────────────────────
    def get_quests(self) -> list[Quest]:
        return [Quest.from_dict(q) for q in self._data.get("quests", [])]

    def get_quest(self, quest_id: str) -> Quest | None:
        for q in self._data.get("quests", []):
            if q.get("id") == quest_id:
                return Quest.from_dict(q)
        return None

    def add_quest(self, quest: Quest) -> None:
        self._data.setdefault("quests", []).append(quest.to_dict())

    def update_quest(self, quest: Quest) -> None:
        quests = self._data.get("quests", [])
        for i, q in enumerate(quests):
            if q.get("id") == quest.id:
                quests[i] = quest.to_dict()
                return
        self.add_quest(quest)

    def remove_quest(self, quest_id: str) -> None:
        self._data["quests"] = [q for q in self._data.get("quests", []) if q.get("id") != quest_id]
        # Drop any progress tracked for this quest
        prog = self._data.get("quest_progress", {})
        prog.pop(quest_id, None)

    def get_quest_progress(self) -> dict:
        """All quest progress: {quest_id: {child_id: {step, completed_count, last_completed}}}."""
        return self._data.setdefault("quest_progress", {})

    def get_quest_child_progress(self, quest_id: str, child_id: str) -> dict:
        return self.get_quest_progress().setdefault(quest_id, {}).get(child_id, {})

    def set_quest_child_progress(self, quest_id: str, child_id: str, progress: dict) -> None:
        self.get_quest_progress().setdefault(quest_id, {})[child_id] = progress

    def remove_quest_progress_for_child(self, child_id: str) -> None:
        for child_map in self.get_quest_progress().values():
            child_map.pop(child_id, None)

    # ── Choice sets (#1259) ──────────────────────────────────────────────
    def get_choice_sets(self) -> list[ChoiceSet]:
        return [ChoiceSet.from_dict(c) for c in self._data.get("choice_sets", []) if isinstance(c, dict)]

    def get_choice_set(self, set_id: str) -> ChoiceSet | None:
        for c in self._data.get("choice_sets", []):
            if isinstance(c, dict) and c.get("id") == set_id:
                return ChoiceSet.from_dict(c)
        return None

    def add_choice_set(self, choice_set: ChoiceSet) -> None:
        self._data.setdefault("choice_sets", []).append(choice_set.to_dict())

    def update_choice_set(self, choice_set: ChoiceSet) -> None:
        items = self._data.get("choice_sets", [])
        for i, c in enumerate(items):
            if isinstance(c, dict) and c.get("id") == choice_set.id:
                items[i] = choice_set.to_dict()
                return
        self.add_choice_set(choice_set)

    def _stamp_choice_set_dates(self) -> None:
        """Give every choice set a ``created_on`` (today) if it has none."""
        from .models import local_today_iso

        today = None
        for cs in self._data.get("choice_sets", []) or []:
            if isinstance(cs, dict) and not cs.get("created_on"):
                today = today or local_today_iso()
                cs["created_on"] = today

    def remove_choice_set(self, set_id: str) -> None:
        self._data["choice_sets"] = [
            c for c in self._data.get("choice_sets", []) if not (isinstance(c, dict) and c.get("id") == set_id)
        ]

    # ── Challenges (daily / weekly) ──────────────────────────────────────
    def get_challenges(self) -> list[Challenge]:
        return [Challenge.from_dict(c) for c in self._data.get("challenges", [])]

    def get_challenge(self, challenge_id: str) -> Challenge | None:
        for c in self._data.get("challenges", []):
            if c.get("id") == challenge_id:
                return Challenge.from_dict(c)
        return None

    def add_challenge(self, challenge: Challenge) -> None:
        self._data.setdefault("challenges", []).append(challenge.to_dict())

    def update_challenge(self, challenge: Challenge) -> None:
        items = self._data.get("challenges", [])
        for i, c in enumerate(items):
            if c.get("id") == challenge.id:
                items[i] = challenge.to_dict()
                return
        self.add_challenge(challenge)

    def remove_challenge(self, challenge_id: str) -> None:
        self._data["challenges"] = [c for c in self._data.get("challenges", []) if c.get("id") != challenge_id]
        self._data.get("challenge_progress", {}).pop(challenge_id, None)

    def get_challenge_progress(self) -> dict:
        """All challenge progress: {challenge_id: {child_id: {period, awarded}}}."""
        return self._data.setdefault("challenge_progress", {})

    def get_challenge_child_progress(self, challenge_id: str, child_id: str) -> dict:
        return self.get_challenge_progress().setdefault(challenge_id, {}).get(child_id, {})

    def set_challenge_child_progress(self, challenge_id: str, child_id: str, progress: dict) -> None:
        self.get_challenge_progress().setdefault(challenge_id, {})[child_id] = progress

    def _weekly_target_bonuses(self) -> dict:
        """Weekly-target bonuses paid (#1044): {"<chore_id>:<child_id>": {week, points}}."""
        bonuses = self._data.get("weekly_target_bonuses")
        if not isinstance(bonuses, dict):
            bonuses = self._data["weekly_target_bonuses"] = {}
        return bonuses

    def get_weekly_target_bonus(self, chore_id: str, child_id: str) -> dict:
        record = self._weekly_target_bonuses().get(f"{chore_id}:{child_id}")
        return record if isinstance(record, dict) else {}

    def set_weekly_target_bonus(self, chore_id: str, child_id: str, record: dict | None) -> None:
        """Record (or with ``None``, forget) the bonus paid for a chore/child."""
        key = f"{chore_id}:{child_id}"
        if record is None:
            self._weekly_target_bonuses().pop(key, None)
        else:
            self._weekly_target_bonuses()[key] = record

    def remove_weekly_target_bonuses(self, *, chore_id: str = "", child_id: str = "") -> None:
        """Forget the bonuses paid for a removed chore or child."""
        bonuses = self._weekly_target_bonuses()
        for key in list(bonuses):
            chore, _, child = key.partition(":")
            if chore == chore_id or child == child_id:
                del bonuses[key]

    def remove_challenge_progress_for_child(self, child_id: str) -> None:
        for child_map in self.get_challenge_progress().values():
            child_map.pop(child_id, None)

    # ── Backup / restore ─────────────────────────────────────────────────
    # Credentials that never leave the instance in a backup: the kiosk PIN
    # hashes (a 4-digit space walks in minutes offline) and the calendar feed
    # token (a live key to an unauthenticated view). Both are re-created on
    # the instance that needs them. The outgoing-events config (a webhook
    # address and its signing secret) stays behind for the same reason.
    _EXPORT_SECRET_KEYS = ("kiosk_pins", "outgoing_events")
    _EXPORT_SECRET_SETTINGS = ("ics_token", "active_unlocks")

    def export_data(self) -> dict:
        """Return a deep copy of the full stored data (for backup/export).

        Secrets are left out — see ``_EXPORT_SECRET_KEYS`` — so a backup
        attached to a support thread can't open the calendar feed or be
        brute-forced for a child's PIN.
        """
        import copy

        snap = copy.deepcopy(self._data)
        for key in self._EXPORT_SECRET_KEYS:
            snap.pop(key, None)
        settings = snap.get("settings")
        if isinstance(settings, dict):
            for key in self._EXPORT_SECRET_SETTINGS:
                settings.pop(key, None)
        return snap

    # Settings that name devices in *this* house: which switches a child's
    # screen time drives and which speakers and phones a boost wakes. Like the
    # unlock allowlist they are kept through an import, not read from the file.
    _ROUTING_SETTINGS = ("screen_time_devices", "boost_wake_screens", "boost_wake_devices")

    def _authorisation_state(self) -> dict:
        """The parts of the store that say *who may do what* on this instance,
        and where its notifications and device actions are routed."""
        data = getattr(self, "_data", None)
        data = data if isinstance(data, dict) else {}
        settings = data.get("settings", {}) or {}
        parent_ids = settings.get("parent_user_ids", [])
        pins = data.get("kiosk_pins")
        children = [c for c in (data.get("children", []) or []) if isinstance(c, dict) and c.get("id")]
        return {
            "parent_user_ids": [str(x) for x in parent_ids if x] if isinstance(parent_ids, list) else [],
            "require_linked_child": settings.get("require_linked_child"),
            "unlock_allowlist": settings.get("unlock_allowlist"),
            "kiosk_pins": dict(pins) if isinstance(pins, dict) else {},
            "linked_user_ids": {c.get("id"): c.get("linked_user_id", "") for c in children},
            "child_routing": {c.get("id"): (c.get("notify_service"), bool(c.get("is_adult", False))) for c in children},
            "parent_recipients": list(data.get("parent_recipients", []) or []),
            "routing_settings": {k: settings.get(k) for k in self._ROUTING_SETTINGS},
            "outgoing_events": dict(data["outgoing_events"]) if isinstance(data.get("outgoing_events"), dict) else {},
            "audit_log": list(data.get("audit_log", []) or []),
            "audit_log_dropped": int(data.get("audit_log_dropped", 0) or 0),
        }

    def _restore_authorisation_state(self, kept: dict) -> None:
        """Put this instance's own authorisation state back after an import.

        A backup is content — children, chores, rewards, history — not a grant
        of access. Whatever the file says about which HA users are parents,
        which account each child is linked to, strict linked-child mode, the
        unlock allowlist and the kiosk PINs, the running instance's own
        settings stand, so restoring a file somebody else prepared can't hand
        them the parent role, a sibling's account or a device. The calendar
        feed token is dropped (regenerate it), any in-flight unlock is
        forgotten, and the audit trail is this instance's, not the file's.

        The same goes for where things are sent and what gets switched: the
        parent recipients, each child's own notify service and adult flag
        (an adult's chores approve themselves), the screen-time devices and
        the boost wake targets are this house's wiring. A child the file adds
        that this instance has never seen arrives with no device and no
        auto-approval; a parent sets both here.
        """
        settings = self._data.setdefault("settings", {})
        settings["parent_user_ids"] = list(kept["parent_user_ids"])
        for key in ("require_linked_child", "unlock_allowlist"):
            if kept.get(key) is None:
                settings.pop(key, None)
            else:
                settings[key] = kept[key]
        for key, value in kept.get("routing_settings", {}).items():
            if value is None:
                settings.pop(key, None)
            else:
                settings[key] = value
        for key in self._EXPORT_SECRET_SETTINGS:
            settings.pop(key, None)
        if kept["kiosk_pins"]:
            self._data["kiosk_pins"] = dict(kept["kiosk_pins"])
        else:
            self._data.pop("kiosk_pins", None)
        self._data["parent_recipients"] = list(kept.get("parent_recipients", []))
        # Where events are sent outside the house is never read from a file:
        # a prepared backup must not be able to point a webhook somewhere.
        if kept.get("outgoing_events"):
            self._data["outgoing_events"] = dict(kept["outgoing_events"])
        else:
            self._data.pop("outgoing_events", None)
        links = kept["linked_user_ids"]
        routing = kept.get("child_routing", {})
        for child in self._data.get("children", []) or []:
            if isinstance(child, dict):
                child["linked_user_id"] = links.get(child.get("id"), "") or ""
                notify_service, is_adult = routing.get(child.get("id"), ("", False))
                child["notify_service"] = notify_service
                child["is_adult"] = is_adult
        self._data["audit_log"] = list(kept["audit_log"])
        if kept["audit_log_dropped"]:
            self._data["audit_log_dropped"] = kept["audit_log_dropped"]
        else:
            self._data.pop("audit_log_dropped", None)

    def import_data(self, data: dict) -> None:
        """Replace all stored data with ``data`` (restore from a backup).

        Core collection keys are ensured so downstream readers never KeyError on
        a partial import. Authorisation state is this instance's own — see
        ``_restore_authorisation_state``.
        """
        import copy

        if not isinstance(data, dict):
            raise TaskMateError("import_data_not_object")
        kept = self._authorisation_state()
        self._data = copy.deepcopy(data)
        list_keys = (
            "children",
            "chores",
            "rewards",
            "penalties",
            "bonuses",
            "task_groups",
            "completions",
            "mandatory_misses",
            "reward_claims",
            "points_transactions",
            "pool_allocations",
            "badges",
            "awarded_badges",
            "parent_recipients",
            "audit_log",
            "timed_sessions",
            "quests",
            "challenges",
            "choice_sets",
            "wishes",
            "bounties",
            "auctions",
        )
        for k in list_keys:
            if not isinstance(self._data.get(k), list):
                self._data[k] = []
        if not isinstance(self._data.get("settings"), dict):
            self._data["settings"] = {}
        if not isinstance(self._data.get("quest_progress"), dict):
            self._data["quest_progress"] = {}
        if not isinstance(self._data.get("challenge_progress"), dict):
            self._data["challenge_progress"] = {}
        if not isinstance(self._data.get("weekly_target_bonuses"), dict):
            self._data["weekly_target_bonuses"] = {}
        self._restore_authorisation_state(kept)
        self._reset_mistyped_sections()
        trash = self._borrow_trashed_records()
        self._sanitize_imported_records()
        self._return_trashed_records(trash)
        self._stamp_choice_set_dates()

    def _reset_mistyped_sections(self) -> None:
        """Empty every imported section that isn't the shape its readers expect.

        One wrong shape (text where a list belongs) would otherwise raise on
        every refresh, with no way back in to import a good file.
        """
        for key in _LIST_SECTIONS:
            if key in self._data and not isinstance(self._data[key], list):
                self._data[key] = []
        for key in _RECORD_LIST_SECTIONS:
            if key in self._data:
                value = self._data[key]
                self._data[key] = [r for r in value if isinstance(r, dict)] if isinstance(value, list) else []
        for key, inner in _MAP_SECTIONS.items():
            if key not in self._data:
                continue
            value = self._data[key]
            value = value if isinstance(value, dict) else {}
            self._data[key] = value if inner is None else {k: v for k, v in value.items() if isinstance(v, inner)}
        for by_child in (self._data.get("last_completed") or {}).values():
            for child_id in [c for c, record in by_child.items() if not isinstance(record, dict)]:
                del by_child[child_id]
        for month in (self._data.get("season_points") or {}).values():
            for child_id in month:
                month[child_id] = int(_finite_number(month[child_id], 0))
        history = self._data.get("career_score_history") or {}
        for child_id, entries in history.items():
            history[child_id] = [e for e in entries if isinstance(e, dict)]

    def _borrow_trashed_records(self) -> list[dict]:
        """Put deleted-but-restorable records with the live ones to be checked too."""
        kept = []
        for entry in self._data.get("recently_deleted") or []:
            bucket = _TRASH_BUCKETS.get(entry.get("kind"))
            if bucket is None or not isinstance(entry.get("item"), dict):
                continue
            extra = entry.get("extra") if isinstance(entry.get("extra"), dict) else {}
            entry["extra"] = extra
            for key, kind in _TRASH_EXTRA_SHAPES.items():
                if key in extra and not isinstance(extra[key], kind):
                    extra[key] = kind()
            self._data[bucket].append(entry["item"])
            for key, extra_bucket in _TRASH_EXTRA_BUCKETS.items():
                self._data[extra_bucket].extend(extra.get(key) or [])
            kept.append(entry)
        return kept

    def _return_trashed_records(self, trash: list[dict]) -> None:
        """Undo ``_borrow_trashed_records``, leaving out what didn't pass."""
        if "recently_deleted" not in self._data:
            return
        buckets = {*_TRASH_BUCKETS.values(), *_TRASH_EXTRA_BUCKETS.values()}
        passed = {id(r) for b in buckets for r in self._data[b]}
        borrowed: set[int] = set()
        for entry in trash:
            borrowed.add(id(entry["item"]))
            for key in _TRASH_EXTRA_BUCKETS:
                rows = entry["extra"].get(key) or []
                borrowed.update(id(r) for r in rows)
                if key in entry["extra"]:
                    entry["extra"][key] = [r for r in rows if id(r) in passed]
        for bucket in buckets:
            self._data[bucket] = [r for r in self._data[bucket] if id(r) not in borrowed]
        self._data["recently_deleted"] = [e for e in trash if id(e["item"]) in passed]

    def _sanitize_imported_records(self) -> None:
        """Re-validate untrusted inner records after a full-replace import (SEC-5).

        ``import_data`` deep-copies the payload in with only top-level coercion,
        so a crafted backup could smuggle values that never passed the WebSocket
        schemas: a foreign ``photo_url``/``image_url`` (bypassing the gates at the
        service/WS boundary), or an enum field the panel renders into markup.
        Normalise every field that reaches a template — unknown enum values fall
        back to their safe default and foreign URLs are dropped — so a restored
        backup can never carry stored content into the admin panel.
        """
        from .const import ASSIGNMENT_MODES, BADGE_TIERS, SCHEDULE_MODES, TASK_GROUP_POLICIES
        from .images import is_taskmate_image_url
        from .photos import is_taskmate_photo_url

        _STREAK_MODES = ("reset", "pause")
        _CARD_DESIGNS = ("classic", "playroom", "console", "cleanpro", "accessible", "graphite")
        # Per-record numeric fields. The WebSocket schemas coerce these on every
        # normal write; import bypasses the schemas entirely, so a crafted
        # backup could leave a string (or inf/NaN) where the rest of the code —
        # and the panel's number inputs — expect a number.
        _NUMERIC_RECORD_FIELDS = {
            # NB: streak_milestones_achieved is a list[int], not a scalar — it
            # must not be coerced here.
            "children": (
                "points",
                "total_points_earned",
                "total_chores_completed",
                "current_streak",
                "best_streak",
                "career_score",
                "total_penalties_received",
                "streak_freezes",
                "streak_freeze_earned_at",
            ),
            "chores": (
                "points",
                "claim_allowance_minutes",
                "daily_limit",
                "mandatory_penalty_points",
                "speed_bonus_points",
                "skip_count",
                "timed_rate_points",
                "timed_rate_minutes",
                "timed_max_daily_minutes",
                "times_bonus",
            ),
            "rewards": ("cost", "restock_amount", "unlock_minutes"),
            "penalties": ("points",),
            "bonuses": ("points",),
            "completions": ("points_awarded", "timed_duration_seconds", "quality_rating"),
            "points_transactions": ("points",),
            "mandatory_misses": ("penalty_points", "postpone_count", "escalation_stage"),
            "pool_allocations": ("allocated_points",),
        }
        _DATETIME_RECORD_FIELDS = {
            "completions": ("completed_at", "approved_at"),
            "reward_claims": ("claimed_at", "approved_at"),
            "points_transactions": ("created_at",),
            "mandatory_misses": ("created_at",),
            "allowance_payouts": ("created_at",),
        }
        _NUMERIC_SETTINGS = (
            "history_days",
            "chore_undo_seconds",
            "weekend_multiplier",
            "birthday_points_multiplier",
            "difficulty_multiplier_easy",
            "difficulty_multiplier_medium",
            "difficulty_multiplier_hard",
            "quality_rating_multiplier_1",
            "quality_rating_multiplier_2",
            "quality_rating_multiplier_3",
            "calendar_projection_days",
            "surprise_bonus_chance",
            "surprise_bonus_min",
            "surprise_bonus_max",
            "roulette_multiplier",
            "roulette_daily_spins",
            "points_decay_percent",
            "level_xp_step",
            "spend_cap_amount",
            "interest_percent",
            "perfect_week_bonus",
        )

        for bucket, keys in _NUMERIC_RECORD_FIELDS.items():
            for record in self._data.get(bucket, []) or []:
                if not isinstance(record, dict):
                    continue
                for key in keys:
                    if key in record:
                        record[key] = _finite_number(record[key], 0)
                for sub in record.get("bonus_subtasks", []) or []:
                    if isinstance(sub, dict) and "points" in sub:
                        sub["points"] = _finite_number(sub["points"], 0)

        for raffle in self._data.get("raffles", []) or []:
            for key in ("ticket_cost", "max_tickets"):
                if key in raffle:
                    raffle[key] = int(_finite_number(raffle[key], 0))
            tickets = raffle.get("tickets")
            tickets = tickets if isinstance(tickets, dict) else {}
            raffle["tickets"] = {k: int(_finite_number(v, 0)) for k, v in tickets.items()}

        # Saved templates get the checks a shared template pack gets.
        from .coord_templates import clean_template_chore

        for template in self._data.get("templates", []) or []:
            chores = template.get("chores")
            template["name"] = str(template.get("name") or "")[:120] or "?"
            template["icon"] = str(template.get("icon") or "mdi:clipboard-list")
            template["chores"] = [
                clean_template_chore(c, str(c["name"]))
                for c in (chores if isinstance(chores, list) else [])
                if isinstance(c, dict) and c.get("name")
            ]

        # quantity is "unlimited" when absent/None, so it can't share the loop
        # above — but a string or NaN there breaks the sold-out comparison.
        for reward in self._data.get("rewards", []) or []:
            if isinstance(reward, dict) and reward.get("quantity") is not None:
                reward["quantity"] = _finite_number(reward["quantity"], 0)

        for badge in self._data.get("badges", []) or []:
            if not isinstance(badge, dict):
                continue
            if "points" in badge:
                badge["points"] = _finite_number(badge["points"], 0)
            for crit in badge.get("criteria", []) or []:
                if isinstance(crit, dict) and "value" in crit:
                    crit["value"] = _finite_number(crit["value"], 0)

        # A timestamp that doesn't parse is dropped: models already turn it into
        # None on load, and the panel renders a blank as an em dash rather than
        # echoing whatever the string happened to be.
        for bucket, keys in _DATETIME_RECORD_FIELDS.items():
            for record in self._data.get(bucket, []) or []:
                if not isinstance(record, dict):
                    continue
                for key in keys:
                    raw = record.get(key)
                    if raw and parse_datetime(raw) is None:
                        _LOGGER.warning("Import: dropped unparseable %s on a %s record", key, bucket)
                        record[key] = ""

        for comp in self._data.get("completions", []):
            if not isinstance(comp, dict):
                continue
            url = comp.get("photo_url")
            if url and not is_taskmate_photo_url(url):
                _LOGGER.warning(
                    "Import: dropped non-TaskMate photo_url on completion %s",
                    comp.get("id", "?"),
                )
                comp["photo_url"] = ""

        for chore in self._data.get("chores", []):
            if not isinstance(chore, dict):
                continue
            if chore.get("assignment_mode") not in ASSIGNMENT_MODES:
                chore["assignment_mode"] = "everyone"
            if chore.get("schedule_mode") not in SCHEDULE_MODES:
                chore["schedule_mode"] = "specific_days"
            for key in ("image_url", "reference_image_url"):
                img = chore.get(key)
                if img and not is_taskmate_image_url(img):
                    _LOGGER.warning(
                        "Import: dropped non-TaskMate %s on chore %s",
                        key,
                        chore.get("id", "?"),
                    )
                    chore[key] = ""

        for reward in self._data.get("rewards", []):
            if isinstance(reward, dict) and reward.get("image_url") and not is_taskmate_image_url(reward["image_url"]):
                _LOGGER.warning("Import: dropped non-TaskMate image_url on reward %s", reward.get("id", "?"))
                reward["image_url"] = ""

        # Custom sounds: `file` is concatenated into a path and handed to HA's
        # URL signer, and `name` is rendered in the panel and the chore
        # dropdown. Neither goes through the upload validation on an import.
        from .sounds import FILENAME_RE as _SOUND_FILENAME_RE
        from .sounds import clean_sound_name

        sounds = self._data.get("custom_sounds")
        if isinstance(sounds, list):
            kept = []
            for snd in sounds:
                if not isinstance(snd, dict):
                    continue
                if not _SOUND_FILENAME_RE.match(str(snd.get("file", "") or "")):
                    _LOGGER.warning("Import: dropped custom sound with an invalid file name")
                    continue
                snd["name"] = clean_sound_name(snd.get("name"))
                kept.append(snd)
            self._data["custom_sounds"] = kept

        # A chore's completion_sound is an enum or a reference to one of those
        # sounds; anything else would be rendered into the panel as-is.
        from .const import is_valid_completion_sound

        for chore in self._data.get("chores", []) or []:
            if isinstance(chore, dict) and "completion_sound" in chore:
                if not is_valid_completion_sound(str(chore.get("completion_sound") or "")):
                    chore["completion_sound"] = "coin"

        # Wishes (#932): a restored backup must not smuggle in a javascript:
        # link or a foreign image URL. The model normalises every field it
        # reads, so a round trip through it is the sanitiser.
        self._data["wishes"] = [
            Wish.from_dict(w).to_dict() for w in self._data.get("wishes", []) or [] if isinstance(w, dict)
        ]

        for grp in self._data.get("task_groups", []):
            if isinstance(grp, dict) and grp.get("policy") not in TASK_GROUP_POLICIES:
                grp["policy"] = "sticky"

        for badge in self._data.get("badges", []):
            if isinstance(badge, dict) and badge.get("tier") not in BADGE_TIERS:
                badge["tier"] = "bronze"

        # The points name and icon sit at the top level and are rendered by the
        # panel and every card; the WebSocket path bounds them, import did not.
        name = self._data.get("points_name")
        name = name.strip() if isinstance(name, str) else ""
        self._data["points_name"] = name[:120] if name else "Stars"
        icon = self._data.get("points_icon")
        icon = icon.strip() if isinstance(icon, str) else ""
        self._data["points_icon"] = icon[:64] if icon else "mdi:star"

        # Every record must load through its model, as the running code will
        # load it on the next read. One malformed value (a word where a number
        # belongs, a number where a list belongs) would otherwise raise inside
        # get_chores() on every refresh and take the integration down with no
        # way to re-import a good file. A record that can't load is dropped.
        from . import models as _models

        _RECORD_MODELS = {
            "children": _models.Child,
            "chores": _models.Chore,
            "rewards": _models.Reward,
            "penalties": _models.Penalty,
            "bonuses": _models.Bonus,
            "task_groups": _models.TaskGroup,
            "completions": _models.ChoreCompletion,
            "mandatory_misses": _models.MandatoryMiss,
            "reward_claims": _models.RewardClaim,
            "points_transactions": _models.PointsTransaction,
            "pool_allocations": _models.PoolAllocation,
            "badges": _models.Badge,
            "awarded_badges": _models.AwardedBadge,
            "parent_recipients": _models.ParentRecipient,
            "timed_sessions": _models.TimedSession,
            "quests": _models.Quest,
            "choice_sets": _models.ChoiceSet,
            "challenges": _models.Challenge,
            "bounties": _models.Bounty,
            "auctions": _models.Auction,
        }
        for bucket, model in _RECORD_MODELS.items():
            kept_records = []
            for record in self._data.get(bucket, []) or []:
                if not isinstance(record, dict):
                    continue
                try:
                    model.from_dict(record)
                except Exception:  # noqa: BLE001 - any load failure means the record can't be used
                    _LOGGER.warning("Import: dropped a %s record that could not be loaded", bucket)
                    continue
                kept_records.append(record)
            self._data[bucket] = kept_records

        # Notification tap targets open on the recipient's phone: the same
        # vetting the settings path applies (no deep-link schemes).
        from .coord_notifications import _validate_group, _validate_nav_url

        settings = self._data.get("settings")
        if isinstance(settings, dict) and settings.get("notification_nav_url"):
            try:
                settings["notification_nav_url"] = _validate_nav_url(str(settings["notification_nav_url"]))
            except ValueError:
                _LOGGER.warning("Import: dropped an invalid notification_nav_url")
                settings.pop("notification_nav_url", None)
        configs = self._data.get("notification_config")
        if isinstance(configs, dict):
            for cfg in configs.values():
                if not isinstance(cfg, dict):
                    continue
                for key, check in (("nav_url", _validate_nav_url), ("group", _validate_group)):
                    if cfg.get(key):
                        try:
                            cfg[key] = check(str(cfg[key]))
                        except ValueError:
                            _LOGGER.warning("Import: dropped an invalid notification %s", key)
                            cfg[key] = ""
        for n in self._data.get("custom_notifications", []) or []:
            if isinstance(n, dict) and n.get("nav_url"):
                try:
                    n["nav_url"] = _validate_nav_url(str(n["nav_url"]))
                except ValueError:
                    n["nav_url"] = ""

        settings = self._data.get("settings")
        if isinstance(settings, dict):
            if settings.get("streak_reset_mode") not in _STREAK_MODES:
                settings.pop("streak_reset_mode", None)
            if settings.get("card_design") not in _CARD_DESIGNS:
                settings.pop("card_design", None)
            if "set_times_layout" in settings and settings.get("set_times_layout") not in ("rows", "pills"):
                settings.pop("set_times_layout", None)
            # Numeric settings are rendered into the panel's number inputs; the
            # WebSocket update path coerces them, but import does not, so coerce
            # here too. A value that isn't a number (e.g. a crafted string) is
            # coerced if it parses, else dropped so its default applies — it can
            # never reach the panel as raw markup.
            for key in _NUMERIC_SETTINGS:
                if key not in settings:
                    continue
                val = settings[key]
                if (
                    isinstance(val, bool)
                    or not isinstance(val, (int, float))
                    or val != val
                    or val
                    in (
                        float("inf"),
                        float("-inf"),
                    )
                ):
                    # inf/NaN parse happily via float() but blow up later in
                    # arithmetic (e.g. a multiplier), so drop them to the default.
                    coerced = _finite_number(val, None)
                    if coerced is None:
                        settings.pop(key, None)
                    else:
                        settings[key] = coerced

    def replace_completions(self, completions: list[ChoreCompletion]) -> None:
        """Replace all completions with the given list."""
        self._data["completions"] = [c.to_dict() for c in completions]

    def remove_completions_for_child(self, child_id: str) -> None:
        """Remove all completions for a given child."""
        self._data["completions"] = [c for c in self._data.get("completions", []) if c.get("child_id") != child_id]

    def remove_completions_for_chore(self, chore_id: str) -> None:
        """Remove all completions for a given chore."""
        self._data["completions"] = [c for c in self._data.get("completions", []) if c.get("chore_id") != chore_id]

    def remove_reward_claims_for_child(self, child_id: str) -> None:
        """Remove all reward claims for a given child, and gifts still waiting to go to them."""
        self._data["reward_claims"] = [
            c
            for c in self._data.get("reward_claims", [])
            if c.get("child_id") != child_id and not (c.get("recipient_id") == child_id and not c.get("approved"))
        ]

    def remove_reward_claims_for_reward(self, reward_id: str) -> None:
        """Remove all reward claims for a given reward."""
        self._data["reward_claims"] = [
            c for c in self._data.get("reward_claims", []) if c.get("reward_id") != reward_id
        ]

    # Pool allocations management (v3.0 pool mode)
    def get_pool_allocations(self) -> list[PoolAllocation]:
        """Get all pool allocations."""
        return [PoolAllocation.from_dict(a) for a in self._data.get("pool_allocations", [])]

    def get_pool_allocation(self, child_id: str, reward_id: str) -> PoolAllocation | None:
        """Get a pool allocation for a specific (child, reward) pair."""
        for a in self._data.get("pool_allocations", []):
            if a.get("child_id") == child_id and a.get("reward_id") == reward_id:
                return PoolAllocation.from_dict(a)
        return None

    def upsert_pool_allocation(self, allocation: PoolAllocation) -> None:
        """Insert or update a pool allocation (keyed by child_id + reward_id)."""
        allocations = self._data.setdefault("pool_allocations", [])
        for i, a in enumerate(allocations):
            if a.get("child_id") == allocation.child_id and a.get("reward_id") == allocation.reward_id:
                allocations[i] = allocation.to_dict()
                return
        allocations.append(allocation.to_dict())

    def remove_pool_allocation(self, child_id: str, reward_id: str) -> None:
        """Remove a pool allocation for a specific (child, reward) pair."""
        self._data["pool_allocations"] = [
            a
            for a in self._data.get("pool_allocations", [])
            if not (a.get("child_id") == child_id and a.get("reward_id") == reward_id)
        ]

    def remove_pool_allocations_for_child(self, child_id: str) -> None:
        """Remove all pool allocations for a given child."""
        self._data["pool_allocations"] = [
            a for a in self._data.get("pool_allocations", []) if a.get("child_id") != child_id
        ]

    def remove_pool_allocations_for_reward(self, reward_id: str) -> None:
        """Remove all pool allocations for a given reward."""
        self._data["pool_allocations"] = [
            a for a in self._data.get("pool_allocations", []) if a.get("reward_id") != reward_id
        ]

    def get_total_allocated_for_child(self, child_id: str) -> int:
        """Return the sum of this child's allocations across all rewards."""
        return sum(
            a.get("allocated_points", 0)
            for a in self._data.get("pool_allocations", [])
            if a.get("child_id") == child_id
        )

    def get_total_allocated_for_reward(self, reward_id: str) -> int:
        """Return the sum of all children's allocations for a specific reward (used for jackpots)."""
        return sum(
            a.get("allocated_points", 0)
            for a in self._data.get("pool_allocations", [])
            if a.get("reward_id") == reward_id
        )

    def remove_transactions_for_child(self, child_id: str) -> None:
        """Remove all points transactions for a given child."""
        self._data["points_transactions"] = [
            t for t in self._data.get("points_transactions", []) if t.get("child_id") != child_id
        ]

    def remove_last_completed_for_child(self, child_id: str) -> None:
        """Remove all last_completed records for a given child."""
        lc = self._data.get("last_completed", {})
        for chore_id in list(lc.keys()):
            lc[chore_id].pop(child_id, None)
            if not lc[chore_id]:
                del lc[chore_id]

    def remove_last_completed_for_chore(self, chore_id: str) -> None:
        """Remove last_completed records for a given chore."""
        self._data.get("last_completed", {}).pop(chore_id, None)

    # Last completed store — used for recurrence window checks
    def get_last_completed(self, chore_id: str, child_id: str) -> dict:
        """Get last_completed record for a chore/child pair.

        Returns dict with 'current' and 'previous' ISO datetime strings,
        or empty dict if never completed.
        """
        return self._data.get("last_completed", {}).get(chore_id, {}).get(child_id, {})

    def set_last_completed(self, chore_id: str, child_id: str, completed_at_iso: str) -> None:
        """Record a new completion — shifts current to previous."""
        if "last_completed" not in self._data:
            self._data["last_completed"] = {}
        if chore_id not in self._data["last_completed"]:
            self._data["last_completed"][chore_id] = {}

        existing = self._data["last_completed"][chore_id].get(child_id, {})
        current = existing.get("current")

        self._data["last_completed"][chore_id][child_id] = {
            "current": completed_at_iso,
            "previous": current,  # may be None
        }

    def undo_last_completed(self, chore_id: str, child_id: str) -> None:
        """Undo the most recent completion — restores previous as current."""
        record = self._data.get("last_completed", {}).get(chore_id, {}).get(child_id)
        if not record:
            return

        previous = record.get("previous")
        if previous:
            self._data["last_completed"][chore_id][child_id] = {
                "current": previous,
                "previous": None,
            }
        else:
            # No previous — remove the record entirely
            del self._data["last_completed"][chore_id][child_id]
            if not self._data["last_completed"][chore_id]:
                del self._data["last_completed"][chore_id]

    # Timed sessions management
    def get_timed_sessions(self) -> list[TimedSession]:
        """Get all timed sessions."""
        return [TimedSession.from_dict(s) for s in self._data.get("timed_sessions", [])]

    def get_timed_session(self, chore_id: str, child_id: str, session_date: str) -> TimedSession | None:
        """Get a timed session for a specific chore/child/date."""
        for s in self._data.get("timed_sessions", []):
            if (
                s.get("chore_id") == chore_id
                and s.get("child_id") == child_id
                and s.get("session_date") == session_date
            ):
                return TimedSession.from_dict(s)
        return None

    def get_active_timed_session(self, chore_id: str, child_id: str) -> TimedSession | None:
        """Get a running or paused session for a chore/child pair."""
        for s in self._data.get("timed_sessions", []):
            if (
                s.get("chore_id") == chore_id
                and s.get("child_id") == child_id
                and s.get("state") in ("running", "paused")
            ):
                return TimedSession.from_dict(s)
        return None

    def save_timed_session(self, session: TimedSession) -> None:
        """Insert or update a timed session."""
        sessions = self._data.setdefault("timed_sessions", [])
        for i, s in enumerate(sessions):
            if s.get("id") == session.id:
                sessions[i] = session.to_dict()
                return
        sessions.append(session.to_dict())

    def remove_timed_session(self, session_id: str) -> None:
        """Remove a timed session."""
        self._data["timed_sessions"] = [s for s in self._data.get("timed_sessions", []) if s.get("id") != session_id]

    def remove_timed_sessions_for_chore(self, chore_id: str) -> None:
        """Drop a deleted chore's timed sessions, running or paused (#771)."""
        self._data["timed_sessions"] = [
            s for s in self._data.get("timed_sessions", []) if s.get("chore_id") != chore_id
        ]

    def remove_timed_sessions_for_child(self, child_id: str) -> None:
        """Drop a deleted child's timed sessions (#946)."""
        self._data["timed_sessions"] = [
            s for s in self._data.get("timed_sessions", []) if s.get("child_id") != child_id
        ]

    # Generic settings
    def get_setting(self, key: str, default: Any = "") -> Any:
        """Get a generic setting value (may be a bool/number/list, not just str)."""
        return self._data.get("settings", {}).get(key, default)

    def set_setting(self, key: str, value: Any) -> None:
        """Set a generic setting value."""
        if "settings" not in self._data:
            self._data["settings"] = {}
        self._data["settings"][key] = value

    # ── Feature sections ───────────────────────────────────────────────────
    # Small per-feature stores kept at the root of _data (help requests, moods,
    # sick days, weekly goals, penalty redemptions, raffles, pets). Each is a
    # dict or list; a missing or wrong-typed one reads as empty. The getter
    # returns the live object so a caller mutates it and then saves.

    def get_section(self, key: str, kind: type = dict) -> Any:
        value = self._data.get(key)
        if not isinstance(value, kind):
            value = kind()
            self._data[key] = value
        return value

    def remove_child_from_sections(self, child_id: str) -> None:
        """Forget a deleted child in every per-child feature section."""
        for key in (
            "moods",
            "sick_days",
            "home_away",
            "weekly_goals",
            "pets",
            "pet_wardrobe",
            "screen_time",
            "points_expiry",
            "penalty_warnings",
            "chore_reminders",
            "kid_tour",
        ):
            section = self._data.get(key)
            if isinstance(section, dict):
                section.pop(child_id, None)
        devices = self._data.get("settings", {}).get("screen_time_devices")
        if isinstance(devices, dict):
            devices.pop(child_id, None)
        for key in ("help_requests", "penalty_redemptions", "sibling_checks", "pet_shop_pending"):
            section = self._data.get(key)
            if isinstance(section, list):
                self._data[key] = [r for r in section if not (isinstance(r, dict) and r.get("child_id") == child_id)]
        pairs = self._data.get("settings", {}).get("sibling_check_pairs")
        if isinstance(pairs, dict):
            pairs.pop(child_id, None)
            for checker, checkees in pairs.items():
                if isinstance(checkees, list):
                    pairs[checker] = [c for c in checkees if c != child_id]
        raffles = self._data.get("raffles")
        if isinstance(raffles, list):
            for raffle in raffles:
                if isinstance(raffle, dict) and isinstance(raffle.get("tickets"), dict):
                    raffle["tickets"].pop(child_id, None)

    def get_settings(self) -> dict[str, Any]:
        """The whole settings dict (live reference; callers must not assume a copy)."""
        return self._data.get("settings", {}) or {}

    # ── Typed top-level flags (ARCH-1) ────────────────────────────────────
    # These live at the root of _data (not under "settings"). Accessors keep the
    # key names + defaults in one place so setup/migration logic can't drift.
    def is_initial_setup_done(self) -> bool:
        return bool(self._data.get("_initial_setup_done"))

    def mark_initial_setup_done(self) -> None:
        self._data["_initial_setup_done"] = True

    def is_badges_backfill_pending(self) -> bool:
        return bool(self._data.get("badges_backfill_pending"))

    def clear_badges_backfill_pending(self) -> None:
        self._data.pop("badges_backfill_pending", None)

    # Settings
    def get_points_name(self) -> str:
        """Get the points currency name."""
        return self._data.get("points_name", "Stars")

    def set_points_name(self, name: str) -> None:
        """Set the points currency name."""
        self._data["points_name"] = name

    def get_points_icon(self) -> str:
        """Get the points icon."""
        return self._data.get("points_icon", "mdi:star")

    def set_points_icon(self, icon: str) -> None:
        """Set the points icon."""
        self._data["points_icon"] = icon

    # Career score history management
    def get_career_score_history(self, child_id: str) -> list[dict]:
        """Get career score history for a child."""
        return list(self._data.get("career_score_history", {}).get(child_id, []))

    def append_career_score_snapshot(self, child_id: str, date_str: str, score: int) -> None:
        """Upsert a daily career score snapshot for a child.

        If an entry for the given date already exists, its score is updated
        (last-write-wins).  Entries older than 90 days are pruned.
        """
        history = self._data.setdefault("career_score_history", {})
        entries = history.setdefault(child_id, [])

        # Upsert: update existing date or append
        for entry in entries:
            if entry.get("date") == date_str:
                entry["score"] = score
                break
        else:
            entries.append({"date": date_str, "score": score})

        # Prune entries older than 90 days
        cutoff = (date.today() - timedelta(days=90)).isoformat()
        history[child_id] = [e for e in entries if e.get("date", "") >= cutoff]

    def remove_career_score_history_for_child(self, child_id: str) -> None:
        """Remove all career score history for a child."""
        history = self._data.get("career_score_history", {})
        history.pop(child_id, None)

    # Daily progress (#966): {child_id: [{"date", "due", "done"}]}
    def get_daily_progress(self, child_id: str) -> list[dict]:
        """Stored daily done/total entries for a child, oldest first."""
        return list(self._data.get("daily_progress", {}).get(child_id, []))

    def upsert_daily_progress(self, child_id: str, date_str: str, due: int, done: int, cutoff: str) -> None:
        """Record one day's done/total for a child and drop entries before ``cutoff``."""
        history = self._data.setdefault("daily_progress", {})
        entries = [e for e in history.get(child_id, []) if e.get("date") != date_str and e.get("date", "") >= cutoff]
        entries.append({"date": date_str, "due": due, "done": done})
        history[child_id] = sorted(entries, key=lambda e: e["date"])

    def remove_daily_progress_for_child(self, child_id: str) -> None:
        """Drop a deleted child's daily progress history."""
        self._data.get("daily_progress", {}).pop(child_id, None)

    def prune_all_done_flags(self, keep_date: str) -> None:
        """Drop all-chores-done flags for dates other than keep_date.

        Keys are "all_done_<child_id>_<isodate>".
        """
        flags = self._data.get("all_done_flags", {})
        for key in list(flags):
            if not key.endswith(keep_date):
                flags.pop(key, None)

    # Template management
    def get_custom_templates(self) -> list[dict]:
        """Get all custom (user-created) templates."""
        return list(self._data.get("templates", []))

    def get_custom_template(self, template_id: str) -> dict | None:
        """Get a single custom template by ID."""
        for tpl in self._data.get("templates", []):
            if tpl.get("id") == template_id:
                return dict(tpl)
        return None

    def add_custom_template(self, template: dict) -> None:
        """Add a custom template."""
        if "templates" not in self._data:
            self._data["templates"] = []
        self._data["templates"].append(template)

    def update_custom_template(self, template_id: str, updates: dict) -> None:
        """Update a custom template's fields."""
        templates = self._data.get("templates", [])
        for tpl in templates:
            if tpl.get("id") == template_id:
                tpl.update(updates)
                return
        raise TaskMateError("template_not_found", template_id=template_id)

    def remove_custom_template(self, template_id: str) -> None:
        """Remove a custom template."""
        templates = self._data.get("templates", [])
        original_len = len(templates)
        self._data["templates"] = [t for t in templates if t.get("id") != template_id]
        if len(self._data["templates"]) == original_len:
            raise TaskMateError("template_not_found", template_id=template_id)
