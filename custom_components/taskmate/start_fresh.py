"""Start fresh: clear points and history, keep the setup.

For a family that tried TaskMate out and now wants to begin for real. Every
child goes back to nothing earned; the children, chores, rewards, settings and
everything else a parent set up stay as they are.

Each top-level key of the store is in exactly one of the lists below, and a
test fails when a key is in none of them, so a new feature has to say what
starting fresh does to its data. A key the lists don't know (data written by a
newer version, say) is left alone.

``clear_progress`` only changes the stored data. It never awaits, so nothing
else can run while the store is half cleared.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.util import dt as dt_util

from .family_goal import start_family_goal
from .models import is_postponed_copy

# The local day of the last fresh start. Nothing up to and including that day
# can be raised as missed: the completions that would prove otherwise are gone.
START_FRESH_KEY = "start_fresh_on"

# What a parent set up, plus this instance's own bookkeeping.
KEEP_KEYS = frozenset(
    {
        "_career_score_initialized",
        "_first_come_limit_reset",
        "_initial_setup_done",
        "_kid_tour_migrated",
        "_pool_semantics_version",
        "_service_desc_fingerprint",
        "ai_photo_check_usage",  # today's count against the parent's daily cap
        "audit_log",
        "audit_log_dropped",
        "badges",
        "badges_backfill_pending",
        "bin_days",  # collections already turned into chores
        "bonuses",
        "boost_rules",
        "challenges",
        "choice_sets",
        "chore_display_order",
        "chore_reminders",
        "custom_notifications",
        "custom_sounds",
        "home_away",
        "kiosk_pins",
        "notification_config",
        "notifications_migration_done",
        "outgoing_events",
        "parent_recipients",
        "penalties",
        "pet_shop_items",
        "points_icon",
        "points_name",
        "quests",
        "reward_order_custom",
        "scheduled_changes",
        "school_terms",
        "season_packs",
        "shopping_jobs",  # list items already turned into chores
        "sick_days",  # days off, not something earned
        "skills",
        "task_groups",
        "templates",
        START_FRESH_KEY,
    }
)

# Progress and history kept as a list / as a dict: emptied.
CLEAR_LISTS = frozenset(
    {
        "allowance_payouts",
        "appeals",
        "auctions",
        "awarded_badges",
        "bounties",
        "completions",
        "duels",
        "help_requests",
        "mandatory_handled",
        "mandatory_misses",
        "penalty_redemptions",
        "pet_shop_pending",
        "points_transactions",
        "pool_allocations",
        "recaps",
        "rejections",
        "reward_claims",
        "season_champions",
        "sibling_checks",
        "swap_requests",
        "timed_sessions",
    }
)
CLEAR_DICTS = frozenset(
    {
        "all_done_flags",
        "career_score_history",
        "challenge_progress",
        "daily_progress",
        "kid_tour",
        "last_completed",
        "moods",
        "penalty_warnings",
        "personal_bests",
        "pet_wardrobe",
        "pets",
        "points_expiry",
        "quest_progress",
        "recap_ledger",
        "recap_state",
        "screen_time",
        "season_points",
        "weekly_goals",
        "weekly_target_bonuses",
    }
)
# Progress whose key is absent until the feature is first used: removed.
CLEAR_REMOVE = frozenset(
    {
        "boss",
        "chore_steps",
        "chore_training",
        "handover_notes",
        "inspections",
        "loans",
        "money_ledger",
        "recap_years",
        "set_times_bonus_paid",
        "skill_progress",
        "team_joins",
    }
)
# Setup and progress in one record: cleared field by field below.
MIXED_KEYS = frozenset(
    {
        "boosts",
        "children",
        "chores",
        "give_jar",
        "needs_attention",
        "raffles",
        "recently_deleted",
        "rewards",
        "settings",
        "wishes",
    }
)

# A child's earned fields and what they start at. Every other field is setup.
CHILD_PROGRESS: dict[str, Any] = {
    "points": 0,
    "total_points_earned": 0,
    "total_chores_completed": 0,
    "current_streak": 0,
    "best_streak": 0,
    "pending_rewards": [],
    "last_completion_date": None,
    "streak_paused": False,
    "streak_milestones_achieved": [],
    "streak_freezes": 0,
    "streak_freeze_dates": [],
    "streak_freeze_earned_at": 0,
    "awarded_perfect_weeks": [],
    "career_score": 0,
    "total_penalties_received": 0,
    "level": 1,
}

# What a Recently deleted snapshot carries besides the item itself. Left in, a
# restore would bring the old history back.
_SNAPSHOT_PROGRESS = (
    "completions",
    "last_completed",
    "weekly_target_bonuses",
    "claims",
    "pool_allocations",
    "progress",
)


def fresh_start_covers(storage, day) -> bool:
    """True when ``day`` is the day of the last fresh start, or before it."""
    started = storage.data.get(START_FRESH_KEY)
    return isinstance(started, str) and bool(started) and day.isoformat() <= started


def _records(data: dict[str, Any], key: str) -> list[dict[str, Any]]:
    section = data.get(key)
    return [r for r in section if isinstance(r, dict)] if isinstance(section, list) else []


def _whole(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError, OverflowError):
        return 0


def _past(value: Any, now: datetime) -> bool:
    """True for a stored date-time that is before ``now``; unreadable counts as past."""
    try:
        when = datetime.fromisoformat(str(value))
    except ValueError:
        return True
    if when.tzinfo is None:
        when = when.replace(tzinfo=now.tzinfo)
    return when <= now


def _copy(value: Any) -> Any:
    return list(value) if isinstance(value, list) else value


def _raised_chore_ids(data: dict[str, Any]) -> set[str]:
    """Chores TaskMate raised itself, for one bin collection or one list item."""
    ids: set[str] = set()
    for section, records in (("bin_days", "seen"), ("shopping_jobs", "items")):
        stored = data.get(section)
        rows = stored.get(records) if isinstance(stored, dict) else None
        for row in rows.values() if isinstance(rows, dict) else ():
            if isinstance(row, dict) and row.get("chore_id"):
                ids.add(str(row["chore_id"]))
    return ids


def _reset_chore(chore: dict[str, Any], child_ids: set[str], raised: set[str], now: datetime) -> None:
    today = dt_util.as_local(now).date().isoformat()
    for key, blank in (
        ("skip_date", ""),
        ("skip_count", 0),
        ("assignment_swap_child_id", ""),
        ("assignment_swap_date", ""),
    ):
        if key in chore:
            chore[key] = blank
    done_by = chore.get("disabled_for")
    if not done_by:
        return
    # A one-off somebody finished. Yesterday's bins, a bought shopping item and
    # the one-day copy of a postponed chore are over; so is one past its end.
    deadline, expires = chore.get("deadline_at"), chore.get("expires_on")
    if (
        chore.get("id") in raised
        or chore.get("postponed_from")
        or (deadline and _past(deadline, now))
        or (expires and str(expires) < today)
    ):
        return
    everyone = set(chore.get("assigned_to") or []) or child_ids
    chore["disabled_for"] = []
    # Switched off by a parent, or hidden with its season pack: stays off.
    if (
        chore.get("enabled", True)
        or not everyone <= set(done_by)
        or str(chore.get("template_id") or "").startswith("season.")
    ):
        return
    chore["enabled"] = True
    if chore.get("created_date"):
        # A one-off lasts the day it was made, so its day is today again.
        chore["created_date"] = today


def _reset_reward(reward: dict[str, Any], used: int) -> None:
    """Undo what claims did to a reward. ``used`` is how many were approved."""
    for key in ("mystery_held", "mystery_won"):
        if reward.get(key):
            reward[key] = {}
    if used <= 0 or reward.get("quantity") is None:
        return
    stock = _whole(reward["quantity"])
    refilled = stock + used
    if reward.get("restock_enabled") and _whole(reward.get("restock_amount")) > 0:
        # A restock already put some back: never above a full shelf.
        refilled = max(stock, min(refilled, _whole(reward["restock_amount"])))
    reward["quantity"] = refilled


def _reset_wish(wish: dict[str, Any]) -> None:
    """The wish stays; what was saved, pledged and matched towards it goes."""
    if wish.get("status") in ("redeem_requested", "redeemed"):
        wish["status"] = "active"
    wish.update(saved=0, saved_lots=[], penalty_holds=[], pledges=[], match_paid=0, claim_id="", redeemed_at=None)


def _reset_give_jar(jar: Any) -> None:
    if not isinstance(jar, dict):
        return
    for cause in _records(jar, "causes"):
        cause.update(given={}, matched=0)
    if "donations" in jar:
        jar["donations"] = []
    if "lifetime" in jar:
        jar["lifetime"] = 0


def clear_progress(storage) -> None:
    """Clear every child's points and history from ``storage``. The caller saves."""
    data = storage.data
    now = dt_util.now()

    used: dict[str, int] = {}
    for claim in _records(data, "reward_claims"):
        if claim.get("approved"):
            reward_id = str(claim.get("reward_id"))
            used[reward_id] = used.get(reward_id, 0) + 1

    for key in CLEAR_LISTS & data.keys():
        data[key] = []
    for key in CLEAR_DICTS & data.keys():
        data[key] = {}
    for key in CLEAR_REMOVE:
        data.pop(key, None)

    for child in _records(data, "children"):
        child.update({key: _copy(value) for key, value in CHILD_PROGRESS.items()})
    raised = _raised_chore_ids(data)
    child_ids = {str(c.get("id")) for c in _records(data, "children")}
    for chore in _records(data, "chores"):
        _reset_chore(chore, child_ids, raised, now)
    for reward in _records(data, "rewards"):
        _reset_reward(reward, used.get(str(reward.get("id")), 0))
    for wish in _records(data, "wishes"):
        _reset_wish(wish)
    _reset_give_jar(data.get("give_jar"))

    # An open raffle stays, with no tickets sold. A boost still to come stays.
    if "raffles" in data:
        data["raffles"] = [r for r in _records(data, "raffles") if r.get("status") == "open"]
        for raffle in data["raffles"]:
            raffle["tickets"] = {}
    if "boosts" in data:
        data["boosts"] = [
            b for b in _records(data, "boosts") if not b.get("ended_early") and not _past(b.get("ends_at"), now)
        ]
    attention = data.get("needs_attention")
    if isinstance(attention, dict):
        attention.pop("rejected", None)
    for entry in _records(data, "recently_deleted"):
        extra = entry.get("extra")
        if isinstance(extra, dict):
            for key in _SNAPSHOT_PROGRESS:
                extra.pop(key, None)

    settings = data.get("settings")
    if isinstance(settings, dict):
        settings.pop("roulette_state", None)
    start_family_goal(storage)

    data[START_FRESH_KEY] = dt_util.as_local(now).date().isoformat()


class StartFreshMixin:
    """The panel's Start fresh button."""

    async def async_start_fresh(self) -> None:
        """Clear points and history, keep the setup, and begin again from now."""
        clear_progress(self.storage)
        self.mandatory_postpone = {}
        self._mandatory_allowance_checked = set()
        # Skips, swaps and auction wins are gone, so today's turns may differ.
        daily = self._compute_daily_assignments()
        for chore in self.storage.get_chores():
            turn = daily.get(chore.id)
            if turn is not None and turn != chore.assignment_current_child_id and not is_postponed_copy(chore):
                chore.assignment_current_child_id = turn
                self.storage.update_chore(chore)
        # Recaps count from today: the first one covers no day before it.
        self._recap_sync_state(self._recap_today())
        self._arm_auction_timer()
        await self.storage.async_save()
        await self.async_refresh()
