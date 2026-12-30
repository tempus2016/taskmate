"""Data coordinator for TaskMate integration."""

from __future__ import annotations

import logging
import random
import re
from collections.abc import Callable
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_change, async_track_time_interval
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from . import family_goal, notify_strings, photos
from .const import DOMAIN
from .coord_ai_photo_check import AiPhotoCheckMixin
from .coord_appeals import AppealsMixin
from .coord_assignments import AssignmentsMixin
from .coord_auctions import AuctionsMixin
from .coord_auto_approve import AutoApproveMixin
from .coord_avatars import AvatarsMixin
from .coord_badges import BadgeCoordinator
from .coord_bests import PersonalBestsMixin
from .coord_bin_days import BinDaysMixin
from .coord_birthdays import BirthdaysMixin
from .coord_boosts import BoostsMixin
from .coord_boss import BossMixin
from .coord_bounties import BountiesMixin
from .coord_calendar import CalendarMixin
from .coord_challenges import ChallengesMixin
from .coord_choice_sets import ChoiceSetsMixin
from .coord_chore_insights import ChoreInsightsMixin
from .coord_chore_reminders import ChoreRemindersMixin
from .coord_chores import ChoresMixin
from .coord_combo import ComboChainMixin
from .coord_duels import DuelsMixin
from .coord_early_bird import EarlyBirdMixin
from .coord_fulfilment import FulfilmentMixin
from .coord_give_jar import GiveJarMixin
from .coord_goals import WeeklyGoalsMixin
from .coord_green_bonus import GreenBonusMixin
from .coord_guests import GuestsMixin
from .coord_handover import HandoverMixin
from .coord_home_away import HomeAwayMixin
from .coord_house_celebrations import HouseCelebrationsMixin
from .coord_inspections import InspectionsMixin
from .coord_loans import LoansMixin
from .coord_mandatory import MandatoryMixin
from .coord_money import MoneyLedgerMixin
from .coord_notifications import NotificationCoordinator
from .coord_pet_shop import PetShopMixin
from .coord_pets import PetsMixin
from .coord_planner import PlannerMixin
from .coord_points import PointsMixin
from .coord_points_expiry import PointsExpiryMixin
from .coord_quests import QuestsMixin
from .coord_raffles import RafflesMixin
from .coord_recaps import RecapsMixin
from .coord_redemptions import RedemptionsMixin
from .coord_rejections import RejectionsMixin
from .coord_repairs import RepairsMixin
from .coord_reports import ReportsMixin
from .coord_reward_extras import RewardExtrasMixin
from .coord_rewards import RewardsMixin
from .coord_roulette import RouletteMixin
from .coord_scheduled import ScheduledChangesMixin
from .coord_school_terms import SchoolTermsMixin
from .coord_screen_time import ScreenTimeMixin
from .coord_season_packs import SeasonPacksMixin
from .coord_set_times import SetTimesMixin
from .coord_setup import SetupWizardMixin
from .coord_shopping_jobs import ShoppingJobsMixin
from .coord_sibling_checks import SiblingChecksMixin
from .coord_sick import SickDaysMixin
from .coord_skills import SkillsMixin
from .coord_sounds import SoundsMixin
from .coord_stages import StagesMixin
from .coord_steps import StepsMixin
from .coord_tags import TagsMixin
from .coord_teamwork import TeamworkMixin
from .coord_templates import TemplatesMixin
from .coord_timed import TimedMixin
from .coord_tour import KidTourMixin
from .coord_training import TrainingMixin
from .coord_trash import RecentlyDeletedMixin
from .coord_tts import ReadAloudMixin
from .coord_unlocks import UnlocksMixin
from .coord_wellbeing import WellbeingMixin
from .coord_wishlist import WishlistMixin
from .errors import TaskMateError
from .models import Child, Chore, is_postponed_copy
from .start_fresh import StartFreshMixin
from .storage import TaskMateStorage

_LOGGER = logging.getLogger(__name__)

# Refused calls written to the audit log per account and minute.
DENIED_AUDITS_PER_MINUTE = 20

# Shape of generate_id() — how a child id is recognised in a unique id (#946).
_CHILD_ID_RE = re.compile(r"[0-9a-f]{16}")

# A complete/claim button's unique id minus its ``<entry_id>_`` prefix, with
# both ids in generate_id() shape (#960). Anything else is never swept.
_BUTTON_UID_RE = re.compile(r"([0-9a-f]{16})_([0-9a-f]{16})_(complete|claim)")


def chore_has_button(chore: Chore, child_id: str) -> bool:
    """Whether ``child_id`` gets a complete button for ``chore``."""
    if getattr(chore, "assignment_mode", "everyone") == "unassigned":
        return False
    # A timed chore is finished by stopping its timer.
    if getattr(chore, "task_type", "standard") == "timed":
        return False
    return not chore.assigned_to or child_id in chore.assigned_to


def button_keys(children: list, chores: list, rewards: list) -> set[str]:
    """``<child>_<item>_<kind>`` keys of every button that should exist."""
    keys: set[str] = set()
    for child in children:
        keys.update(f"{child.id}_{chore.id}_complete" for chore in chores if chore_has_button(chore, child.id))
        keys.update(f"{child.id}_{reward.id}_claim" for reward in rewards)
    return keys


class TaskMateCoordinator(
    ChoresMixin,
    SetTimesMixin,
    EarlyBirdMixin,
    ComboChainMixin,
    GreenBonusMixin,
    MandatoryMixin,
    AssignmentsMixin,
    RewardsMixin,
    PointsMixin,
    QuestsMixin,
    ChoiceSetsMixin,
    AvatarsMixin,
    ChallengesMixin,
    TimedMixin,
    CalendarMixin,
    TemplatesMixin,
    SeasonPacksMixin,
    ScheduledChangesMixin,
    ReportsMixin,
    RouletteMixin,
    ReadAloudMixin,
    KidTourMixin,
    GuestsMixin,
    UnlocksMixin,
    SoundsMixin,
    BirthdaysMixin,
    TagsMixin,
    TeamworkMixin,
    StepsMixin,
    HandoverMixin,
    TrainingMixin,
    SkillsMixin,
    LoansMixin,
    WishlistMixin,
    FulfilmentMixin,
    PersonalBestsMixin,
    BoostsMixin,
    BossMixin,
    AppealsMixin,
    BountiesMixin,
    AuctionsMixin,
    RecapsMixin,
    RejectionsMixin,
    SetupWizardMixin,
    InspectionsMixin,
    RepairsMixin,
    AutoApproveMixin,
    WellbeingMixin,
    SickDaysMixin,
    HomeAwayMixin,
    StagesMixin,
    WeeklyGoalsMixin,
    PlannerMixin,
    RedemptionsMixin,
    RafflesMixin,
    GiveJarMixin,
    PetShopMixin,
    PetsMixin,
    ScreenTimeMixin,
    BinDaysMixin,
    SchoolTermsMixin,
    RecentlyDeletedMixin,
    ShoppingJobsMixin,
    PointsExpiryMixin,
    RewardExtrasMixin,
    ChoreInsightsMixin,
    SiblingChecksMixin,
    DuelsMixin,
    AiPhotoCheckMixin,
    ChoreRemindersMixin,
    HouseCelebrationsMixin,
    MoneyLedgerMixin,
    StartFreshMixin,
    DataUpdateCoordinator,
):
    """Coordinator to manage TaskMate data."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Initialize coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=30),
        )
        self.storage = TaskMateStorage(hass, entry_id)
        self.notifications = NotificationCoordinator(hass, self.storage)
        self.badges = BadgeCoordinator(hass, self.storage, self, self.notifications)
        self.entry_id = entry_id
        self._unsub_midnight: Callable[[], None] | None = None
        self._unsub_prune: Callable[[], None] | None = None
        self._unsub_daily_progress: Callable[[], None] | None = None
        self._unsub_availability: Callable[[], None] | None = None
        self._unsub_tag_scanned: Callable[[], None] | None = None
        self._tracked_availability_entities: set[str] = set()
        self._tracked_visibility_entities: set[str] = set()
        # Bumped whenever a tracked external entity (child availability, chore
        # visibility, chore weather) changes state. The data snapshot is reused
        # while storage.data_version is unchanged, so sensors that derive
        # attributes from live entity state need this to invalidate their cache.
        self.external_state_version: int = 0
        self._unsub_surprise: Callable[[], None] | None = None
        self._unsub_weekly: Callable[[], None] | None = None
        self._unsub_language: Callable[[], None] | None = None
        self._unsub_mandatory: list[Callable[[], None]] = []
        # Per-build memo for the availability matrix (PERF-1). Non-None only
        # inside `availability_build_scope()`; see coord_chores/coord_assignments.
        self._avail_cache: dict | None = None
        # (data_version, snapshot) cache for _async_update_data (PERF-2).
        self._data_snapshot_cache: tuple[int, dict[str, Any]] | None = None
        # Scheduled reverts for timed unlock rewards (#678).
        self._unlock_timers: list = []
        # Wakes for the next chore-auction closing time or reminder (#982).
        self._unsub_auction_timer: Callable[[], None] | None = None
        # Once-a-minute checks that may pay points (auto-approve, weekly
        # goals, raffle draws). Kept out of _async_update_data: paying points
        # refreshes the coordinator, which must not happen inside a refresh.
        self._unsub_minutely: Callable[[], None] | None = None

    def difficulty_multiplier(self, tier: str) -> float:
        """Return the points multiplier for a difficulty tier.

        Unknown tiers fall back to the neutral "medium" baseline (×1.0).
        Per-tier multipliers are configurable via the
        ``difficulty_multiplier_<tier>`` settings keys.
        """
        from .const import DEFAULT_DIFFICULTY, DEFAULT_DIFFICULTY_MULTIPLIERS

        resolved = tier if tier in DEFAULT_DIFFICULTY_MULTIPLIERS else DEFAULT_DIFFICULTY
        default = DEFAULT_DIFFICULTY_MULTIPLIERS[resolved]
        try:
            return float(self.storage.get_setting(f"difficulty_multiplier_{resolved}", str(default)))
        except (ValueError, TypeError):
            return default

    def quality_rating_enabled(self) -> bool:
        """Whether parents may rate approvals 1-3 stars (#927). Off by default."""
        v = self.storage.get_setting("quality_rating_enabled", False)
        return v is True or str(v).lower() == "true"

    def quality_rating_multipliers(self) -> dict[int, float]:
        """The points multiplier for each star rating, from settings (#927)."""
        from .const import DEFAULT_QUALITY_RATING_MULTIPLIERS

        out: dict[int, float] = {}
        for rating, default in DEFAULT_QUALITY_RATING_MULTIPLIERS.items():
            try:
                value = float(self.storage.get_setting(f"quality_rating_multiplier_{rating}", default))
            except (ValueError, TypeError):
                value = default
            out[rating] = max(0.0, value)
        return out

    def effective_chore_points(self, chore, quantity: int = 0, *, set_time=None) -> int:
        """Base chore points scaled by its difficulty multiplier (never negative).

        A quantity chore's points are per unit, so ``quantity`` units earn
        that many times the points. A set time (several times a day) pays
        its own points instead of the chore's.
        """
        from .const import DEFAULT_DIFFICULTY

        base = (
            int(getattr(set_time, "points", 0) or 0) if set_time is not None else int(getattr(chore, "points", 0) or 0)
        )
        if quantity and (getattr(chore, "quantity_unit", "") or "").strip():
            base *= int(quantity)
        tier = getattr(chore, "difficulty", DEFAULT_DIFFICULTY) or DEFAULT_DIFFICULTY
        return max(0, round(base * self.difficulty_multiplier(tier)))

    # ── Vacation / pause mode ────────────────────────────────────────────
    # A vacation period is a date range during which chores are hidden/paused
    # and streaks are frozen (missed days inside a vacation never break a
    # streak). Stored as the "vacation_periods" setting: a list of
    # {"id", "name", "start", "end"} with inclusive ISO "YYYY-MM-DD" bounds.

    def get_vacation_periods(self) -> list[dict]:
        """Return the configured vacation periods (validated, sorted by start)."""
        raw = self.storage.get_setting("vacation_periods", None)
        if not isinstance(raw, list):
            return []
        periods = []
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            try:
                start = date.fromisoformat(str(entry.get("start")))
                end = date.fromisoformat(str(entry.get("end")))
            except (TypeError, ValueError):
                continue
            if end < start:
                start, end = end, start
            periods.append(
                {
                    "id": str(entry.get("id") or "").strip() or start.isoformat(),
                    "name": str(entry.get("name") or "").strip(),
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                }
            )
        return sorted(periods, key=lambda p: p["start"])

    def active_vacation(self, on: date | None = None) -> dict | None:
        """Return the vacation period covering ``on`` (default today), or None."""
        day = on or dt_util.now().date()
        for p in self.get_vacation_periods():
            try:
                if date.fromisoformat(p["start"]) <= day <= date.fromisoformat(p["end"]):
                    return p
            except (TypeError, ValueError):
                continue
        return None

    def is_vacation_day(self, on: date | None = None) -> bool:
        """True if ``on`` (default today) falls within any vacation period."""
        return self.active_vacation(on) is not None

    def _vacation_calendar_active(self) -> bool:
        """True if the global family vacation calendar entity currently has an
        active event. The ``vacation_calendar`` setting holds a ``calendar.*``
        (or any on/off) entity id; empty = disabled. Fail-open: a missing or
        broken entity does not freeze anyone.
        """
        entity_id = (self.storage.get_setting("vacation_calendar", "") or "").strip()
        if not entity_id:
            return False
        return self._read_entity_active(entity_id) is True

    @contextmanager
    def availability_build_scope(self):
        """Memoize chore-only computations for one availability build (PERF-1).

        The availability matrix calls ``is_chore_available_for_child`` for every
        chore × child, and the calendar projection does the same for every
        chore × day. Several inner computations depend only on the chore (the
        rotation active-set, the rotation-done check) or are re-fetched from
        storage repeatedly — every ``storage.get_*`` call rebuilds its whole
        list of dataclasses from raw dicts, so a per-chore ``get_chores()``
        (balanced-mode grouping) or a per-pool-member ``get_child()``
        (``_chore_assignment_pool``) turns a projection into hundreds of
        thousands of object constructions (#823). Inside this scope those are
        computed once and cached. The build is fully synchronous (no awaits),
        so storage cannot mutate while the cache is live. Re-entrant scopes
        reuse the cache.
        """
        if getattr(self, "_avail_cache", None) is not None:
            yield  # already inside a scope — reuse the existing cache
            return
        self._avail_cache = {
            "completions": self.storage.get_completions(),
            "completions_by_chore": None,  # built lazily — only rotation modes need it
            "chores": None,
            "child_lookup": None,
            "active": {},
            "rotation_done": {},
        }
        try:
            yield
        finally:
            self._avail_cache = None

    def _cached_completions(self) -> list:
        """Completions list, served from the availability cache when in scope."""
        cache = getattr(self, "_avail_cache", None)
        if cache is not None:
            return cache["completions"]
        return self.storage.get_completions()

    def _cached_completions_for_chore(self, chore_id: str) -> list:
        """Completions for one chore, via a shared index when in scope.

        Without the index each rotation chore walks the entire completions
        list, making the availability matrix O(chores × completions).
        """
        cache = getattr(self, "_avail_cache", None)
        if cache is None:
            return [c for c in self.storage.get_completions() if c.chore_id == chore_id]
        index = cache["completions_by_chore"]
        if index is None:
            index = {}
            for comp in cache["completions"]:
                index.setdefault(comp.chore_id, []).append(comp)
            cache["completions_by_chore"] = index
        return index.get(chore_id, [])

    def _cached_chores(self) -> list:
        """Chores list, rebuilt from storage once per scope."""
        cache = getattr(self, "_avail_cache", None)
        if cache is None:
            return self.storage.get_chores()
        if cache["chores"] is None:
            cache["chores"] = self.storage.get_chores()
        return cache["chores"]

    def _cached_child_lookup(self) -> dict:
        """``{child_id: Child}``, rebuilt from storage once per scope."""
        cache = getattr(self, "_avail_cache", None)
        if cache is None:
            return {c.id: c for c in self.storage.get_children()}
        if cache["child_lookup"] is None:
            cache["child_lookup"] = {c.id: c for c in self.storage.get_children()}
        return cache["child_lookup"]

    def _cached_child(self, child_id: str):
        """A single child, served from the scope lookup when in scope."""
        cache = getattr(self, "_avail_cache", None)
        if cache is None:
            return self.storage.get_child(child_id)
        return self._cached_child_lookup().get(child_id)

    def _is_child_on_vacation(self, child, on: date | None = None) -> bool:
        """True when ``child`` should be treated as away (streak frozen, chores
        hidden) on ``on`` (default today). Three stacking sources, OR'd:

          1. a global static ``vacation_periods`` range covers the day;
          2. the global ``vacation_calendar`` entity has an active event now;
          3. this child opted in (``pause_streak_when_unavailable``) and their
             own availability/unavailability sensor — which may be a
             ``calendar.*`` entity — currently reports them away.

        Sources 2 and 3 are evaluated live (current entity state); source 1 is
        historical date math. ``child`` may be ``None`` (callers that only have
        a global context), in which case only sources 1 and 2 apply.
        """
        if self.is_vacation_day(on):
            return True
        if self._vacation_calendar_active():
            return True
        # A sick day (one tap by a parent) or a scheduled away day (home and
        # away) is a one-child, one-day vacation.
        if child is not None and self.is_child_day_off(child.id, on):
            return True
        return (
            child is not None
            and getattr(child, "pause_streak_when_unavailable", False)
            and not self._is_child_available(child.id)
        )

    # ── Backup / restore ─────────────────────────────────────────────────
    EXPORT_VERSION = 1

    def export_config(self) -> dict:
        """Return a portable backup of all TaskMate data."""
        return {
            "taskmate_export_version": self.EXPORT_VERSION,
            "data": self.storage.export_data(),
        }

    async def async_import_config(self, payload: dict) -> None:
        """Restore TaskMate data from an export payload (full replace)."""
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
            raise TaskMateError("import_invalid_payload")
        self.storage.import_data(payload["data"])
        await self.storage.async_save()
        await self.async_refresh()

    # ── Admin audit log ──────────────────────────────────────────────────
    async def async_record_audit(self, user_id: str, user_name: str, action: str, target: str = "") -> None:
        """Record an admin config action in the audit log and persist it."""
        from .models import generate_id

        # One account repeating refused calls gets a full account of the first
        # few each minute, then a single line saying there were more.
        if user_id and action.endswith("(denied)"):
            seen = self.__dict__.setdefault(
                "_denied_audits", (photos.UploadRateLimiter(DENIED_AUDITS_PER_MINUTE), photos.UploadRateLimiter(1))
            )
            if seen[0].check(user_id):
                if seen[1].check(user_id):
                    return
                target = "…"
        self.storage.add_audit_entry(
            {
                "id": generate_id(),
                "ts": dt_util.now().isoformat(),
                "user_id": user_id or "",
                "user_name": user_name or "",
                "action": action,
                "target": target or "",
            }
        )
        await self.storage.async_save()

    async def async_initialize(self) -> None:
        """Initialize the coordinator."""
        await self.storage.async_load()
        self.notifications.coordinator = self
        # Notification wording follows HA's language (#1037): load it now, and
        # again whenever the language is changed.
        await notify_strings.async_load(self.hass)
        self._unsub_language = notify_strings.async_watch_language(self.hass)
        # Wire existing parent recipients to default-on parent-audience types
        # that have no routes yet (e.g. a parent added after the one-time seed),
        # so pending-approval notifications actually reach a parent.
        if self.notifications.ensure_parent_default_routes():
            await self.storage.async_save()
        # Achievement badges: silent retroactive backfill on first install
        if self.storage.is_badges_backfill_pending():
            await self.badges.rebuild_all()
            self.storage.clear_badges_backfill_pending()
            await self.storage.async_save()
        await self._async_backfill_career_history()
        await self._async_stop_stale_timed_sessions()
        # Catch up on scheduled changes (#675) that came due while HA was off —
        # the parent still expects "from 1 September" to have happened.
        await self.async_apply_due_scheduled_changes(refresh=False)
        # A restart mid-unlock must never strand the TV on (#678).
        await self.async_resume_unlocks()
        # Birthday mode (#924): HA may have been off at midnight on the day.
        await self.async_check_birthdays(refresh=False)
        # Bounty board (#931): claims that ran out and bounties that expired
        # while HA was off.
        await self.async_sweep_bounties(refresh=False)
        # Chore auctions (#982): settle any whose bidding closed while HA was
        # off, then arm the timer for the next closing time. Auctions left
        # behind by a chore deleted before they followed it go first (#999).
        await self.async_remove_orphaned_auctions()
        await self.async_sweep_auctions(refresh=False)
        self._arm_auction_timer()
        # Season event packs: install or retire whatever changed while HA was off.
        try:
            await self.async_sync_season_packs(refresh=False)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("TaskMate: could not sync the season event packs")
        await self.async_refresh()
        # Schedule midnight streak check at 00:00:05
        self._unsub_midnight = async_track_time_change(
            self.hass, self._async_midnight_streak_check, hour=0, minute=0, second=5
        )
        # Record each child's done/total for the day just before it ends (#966)
        self._unsub_daily_progress = async_track_time_change(
            self.hass, self._async_daily_progress_tick, hour=23, minute=59, second=0
        )
        # Schedule daily history pruning at 00:01:00
        self._unsub_prune = async_track_time_change(self.hass, self._async_scheduled_prune, hour=0, minute=1, second=0)
        # Re-evaluate availability-aware chore assignments when any HA entity
        # state changes. The callback filters cheaply on entity id so only
        # relevant flips trigger a recompute.
        self._refresh_tracked_availability_entities()
        self._unsub_availability = self.hass.bus.async_listen("state_changed", self._availability_state_changed)
        # NFC / QR tag completion (#923): a scanned tag linked to a chore
        # completes it for the scanning child.
        self._unsub_tag_scanned = self.hass.bus.async_listen("tag_scanned", self._tag_scanned)
        # Surprise-bonus daily roll at 16:00 (opt-in; no-op unless enabled)
        self._unsub_surprise = async_track_time_change(
            self.hass, self._async_surprise_bonus_check, hour=16, minute=0, second=0
        )
        # Weekly digest — fired Sundays at 18:00 (opt-in)
        self._unsub_weekly = async_track_time_change(
            self.hass, self._async_weekly_digest_check, hour=18, minute=0, second=0
        )
        await self.notifications.async_setup_schedules()
        # Mandatory-chore period-end detection (#532)
        self.arm_mandatory_schedules()
        await self.async_catchup_mandatory_misses()
        # Recaps (#929): build any recap whose period ended while HA was off,
        # then arm the midnight build and the daily announcement.
        await self.async_start_recaps()
        # Surprise inspections (#981): close / remind what came due while HA
        # was off, catch up on a missed daily pick, then arm the timers.
        await self.async_start_inspections()
        # Around the house: flash chosen lights and speak on the events above.
        # Listening costs nothing while the feature is switched off.
        self.async_start_house_celebrations()
        self._unsub_minutely = async_track_time_interval(self.hass, self._async_minutely_tick, timedelta(seconds=60))

    @callback
    def _async_minutely_tick(self, now: datetime) -> None:
        self.hass.async_create_task(self.async_run_minutely_checks())

    async def async_run_minutely_checks(self) -> None:
        """Auto-approve overdue chores, pay weekly goals, draw due raffles.

        Each step is independent; one failing must not stop the others.
        """
        for step in (
            self.async_auto_approve_overdue,
            self.async_check_weekly_goals,
            self.async_draw_due_raffles,
            self.async_check_pet_growth,
            self.async_check_owed_rewards,
            self.async_check_boosts,
            self.async_check_boss,
            self.async_check_screen_time,
            self.async_check_bin_days,
            self.async_check_school_calendar,
            self.async_purge_recently_deleted,
            self.async_check_shopping_jobs,
            self.async_check_points_expiry,
            self.async_check_chore_reminders,
            self.async_check_duels,
        ):
            try:
                await step()
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Minutely check %s failed", getattr(step, "__name__", step))
        # A help request's two hours, a drawn raffle's day on show and a combo
        # chain's clock run out with no storage write, so the cached sensor
        # attributes need a nudge.
        shown = (
            tuple(r.get("id") for r in self.open_help_requests()),
            tuple(r["id"] for r in self.raffles_state()),
            # A finished duel's day on the card, and a result waiting for approvals.
            tuple((r["id"], r.get("waiting", 0)) for r in (self.duels_state() or {}).get("list", ())),
            tuple(sorted(self.combo_state())),
        )
        if shown != getattr(self, "_minutely_shown", shown):
            self.external_state_version += 1
            self.async_update_listeners()
        self._minutely_shown = shown

    @callback
    def _async_weekly_digest_check(self, now: datetime) -> None:
        """Daily 18:00 callback; fires the weekly digest on Sundays and the
        monthly report on the 1st of the month (FEAT-14)."""
        if now.weekday() == 6:  # Sunday
            self.hass.async_create_task(self._async_send_weekly_digest())
        if now.day == 1:
            self.hass.async_create_task(self._async_send_monthly_report())
            self.hass.async_create_task(self._async_finalize_season())

    async def _async_send_weekly_digest(self) -> None:
        """Build and send the weekly digest to parents (opt-in)."""
        await notify_strings.async_load(self.hass)
        summary = self._build_weekly_digest()
        if not summary:
            return
        await self.notifications.fire("weekly_digest", {"summary": summary})

    def _build_weekly_digest(self) -> str:
        """One line per child: chores done + points earned this week."""
        today = dt_util.now().date()
        week_start = today - timedelta(days=today.weekday())
        children = self.storage.get_children()
        if not children:
            return ""
        done: dict[str, int] = {}
        earned: dict[str, int] = {}
        for comp in self.storage.get_completions():
            if not comp.approved or comp.bonus_subtask_id:
                continue
            if dt_util.as_local(comp.completed_at).date() < week_start:
                continue
            done[comp.child_id] = done.get(comp.child_id, 0) + 1
            earned[comp.child_id] = earned.get(comp.child_id, 0) + (comp.points_awarded or 0)
        pts = self.storage.get_points_name()
        lines = [
            notify_strings.render(
                self.hass,
                "weekly_digest_line",
                {"child_name": c.name, "chores": done.get(c.id, 0), "points": earned.get(c.id, 0), "points_name": pts},
            )
            for c in children
        ]
        return "\n".join(lines)

    async def _async_send_monthly_report(self) -> None:
        """Build and send the previous calendar month's per-child recap (FEAT-14)."""
        today = dt_util.now().date()
        month_end = today.replace(day=1) - timedelta(days=1)
        month_start = month_end.replace(day=1)
        await notify_strings.async_load(self.hass)
        summary = self._build_monthly_report(month_start, month_end)
        if not summary:
            return
        await self.notifications.fire(
            "monthly_report",
            {
                "summary": summary,
                "month": notify_strings.month_year(self.hass, month_start),
            },
        )

    def _build_monthly_report(self, month_start: date, month_end: date) -> str:
        """Per-child recap for [month_start, month_end]: chores, points, level, best streak."""
        children = self.storage.get_children()
        if not children:
            return ""
        done: dict[str, int] = {}
        earned: dict[str, int] = {}
        for comp in self.storage.get_completions():
            if not comp.approved or comp.bonus_subtask_id:
                continue
            d = dt_util.as_local(comp.completed_at).date()
            if not (month_start <= d <= month_end):
                continue
            done[comp.child_id] = done.get(comp.child_id, 0) + 1
            earned[comp.child_id] = earned.get(comp.child_id, 0) + (comp.points_awarded or 0)
        pts = self.storage.get_points_name()
        lines = [
            notify_strings.render(
                self.hass,
                "monthly_report_line",
                {
                    "child_name": c.name,
                    "chores": done.get(c.id, 0),
                    "points": earned.get(c.id, 0),
                    "points_name": pts,
                    "level": getattr(c, "level", 1),
                    "streak": getattr(c, "best_streak", 0),
                },
            )
            for c in children
        ]
        return "\n".join(lines)

    # ── Leaderboard seasons (FEAT-2) ─────────────────────────────────────
    def get_season_standings(self, ym: str | None = None) -> list[dict]:
        """Per-child points earned in calendar month ``ym`` (default current),
        ranked high→low (ties broken by name)."""
        if ym is None:
            ym = dt_util.now().strftime("%Y-%m")
        pts = self.storage.get_season_points(ym)
        rows = [
            {"child_id": c.id, "name": c.name, "points": int(pts.get(c.id, 0))} for c in self.storage.get_children()
        ]
        rows.sort(key=lambda r: (-r["points"], r["name"].lower()))
        for i, r in enumerate(rows):
            r["rank"] = i + 1
        return rows

    # ── Family co-op goal (FEAT-4) ───────────────────────────────────────
    def family_goal_progress(self) -> int:
        """Points the children have earned since the goal started (#1282)."""
        return family_goal.family_goal_progress(self.storage)

    async def async_reset_family_goal(self) -> None:
        """Start the family goal again at 0 (#1282). Balances are left alone."""
        family_goal.start_family_goal(self.storage)
        await self.storage.async_save()
        await self.async_refresh()

    async def _async_check_family_goal(self) -> None:
        """Fire the family-goal notification once the points earned since the
        goal started reach the target. Idempotent via the family_goal_achieved flag (reset when the
        target/enabled setting changes)."""
        if not self._setting_enabled("family_goal_enabled"):
            return
        if self.storage.get_setting("family_goal_achieved", False) in (True, "true"):
            return
        try:
            target = int(self.storage.get_setting("family_goal_target", 0))
        except (TypeError, ValueError):
            target = 0
        if target < 1 or self.family_goal_progress() < target:
            return
        self.storage.set_setting("family_goal_achieved", True)
        await self.storage.async_save()
        name = str(self.storage.get_setting("family_goal_name", "") or "Family goal")
        reward = str(self.storage.get_setting("family_goal_reward", "") or "a treat")
        self.hass.bus.async_fire(
            "taskmate_family_goal_reached",
            {
                "goal_name": name,
                "goal_reward": reward,
                "target": target,
                "timestamp": dt_util.now().isoformat(),
            },
        )
        await self.notifications.fire(
            "family_goal_reached",
            {
                "goal_name": name,
                "goal_reward": reward,
            },
        )

    # ── Allowance payout ledger (FEAT-3) ─────────────────────────────────
    async def async_record_allowance_payout(self, child_id: str, points: int) -> dict:
        """Record a parent-confirmed allowance payout: deduct ``points`` and log
        the cash equivalent (fixed conversion rate — no dynamic pricing).

        Returns the ledger entry. Raises ValueError on a bad child/points or when
        allowance is disabled.
        """
        child = self.get_child(child_id)
        if child is None:
            raise TaskMateError("child_not_found", child_id=child_id)
        points = int(points)
        if points < 1:
            raise TaskMateError("allowance_points_min")
        if not self._setting_enabled("allowance_enabled"):
            raise TaskMateError("allowance_not_enabled")
        # The ledger records cash handed over for points taken. Removing
        # points floors the balance at zero, so a payout bigger than the
        # balance would log money for points the child never had.
        if child.points < points:
            raise TaskMateError(
                "allowance_not_enough_points",
                name=child.name,
                points=child.points,
                points_name=self.storage.get_points_name(),
            )
        try:
            rate = int(self.storage.get_setting("allowance_rate", 10))
        except (TypeError, ValueError):
            rate = 10
        rate = max(1, rate)
        currency = str(self.storage.get_setting("allowance_currency", "") or "")
        amount = round(points / rate, 2)

        await self.async_remove_points(child_id, points, reason="Allowance payout", reason_key="allowance_payout")

        from .models import generate_id

        entry = {
            "id": generate_id(),
            "child_id": child_id,
            "child_name": child.name,
            "points": points,
            "amount": amount,
            "currency": currency,
            "date": dt_util.now().isoformat(),
        }
        self.storage.add_allowance_payout(entry)
        # Real-money ledger: the cash is now owed, while the ledger is on.
        self.money_note_payout(child, entry)
        await self.storage.async_save()
        self.hass.bus.async_fire("taskmate_allowance_paid", {**entry, "timestamp": entry["date"]})
        await self.async_refresh()
        return entry

    # ── ICS calendar feed token (FEAT-10) ────────────────────────────────
    async def async_get_or_create_ics_token(self) -> str:
        """Return the ICS feed token, generating + persisting one on first use."""
        token = self.storage.get_setting("ics_token", "")
        if not token:
            import secrets

            token = secrets.token_urlsafe(24)
            self.storage.set_setting("ics_token", token)
            await self.storage.async_save()
        return token

    async def async_regenerate_ics_token(self) -> str:
        """Rotate the ICS feed token (invalidates existing subscriptions)."""
        import secrets

        token = secrets.token_urlsafe(24)
        self.storage.set_setting("ics_token", token)
        await self.storage.async_save()
        return token

    async def _async_finalize_season(self) -> None:
        """At month start, record the previous month's champion (top earner)."""
        now = dt_util.now()
        prev_end = now.date().replace(day=1) - timedelta(days=1)
        ym = prev_end.strftime("%Y-%m")
        if any(c.get("month") == ym for c in self.storage.get_season_champions()):
            return  # already finalised
        winners = [r for r in self.get_season_standings(ym) if r["points"] > 0]
        if not winners:
            return
        top = winners[0]
        self.storage.add_season_champion(
            {
                "month": ym,
                "child_id": top["child_id"],
                "child_name": top["name"],
                "points": top["points"],
            }
        )
        await self.storage.async_save()
        self.hass.bus.async_fire(
            "taskmate_season_champion",
            {
                "month": ym,
                "child_id": top["child_id"],
                "child_name": top["name"],
                "points": top["points"],
                "timestamp": now.isoformat(),
            },
        )
        await self.notifications.fire(
            "season_champion",
            {
                "child_name": top["name"],
                "points": top["points"],
                "month": notify_strings.month_year(self.hass, prev_end),
                "points_name": self.storage.get_points_name(),
            },
        )

    @callback
    def _async_surprise_bonus_check(self, now: datetime) -> None:
        """Scheduled callback — roll the daily surprise bonus."""
        self.hass.async_create_task(self._async_run_surprise_bonus())

    async def _async_run_surprise_bonus(self) -> None:
        """Each enabled day, give each child a random chance at a surprise bonus.

        Opt-in via the ``surprise_bonus_enabled`` setting. Per child, rolls
        ``surprise_bonus_chance`` percent; on a hit awards a random amount in
        [min, max], logged as a normal points transaction, and fires a
        ``taskmate_surprise_bonus`` event for automations.
        """
        enabled = self.storage.get_setting("surprise_bonus_enabled", False)
        if not (enabled is True or str(enabled).lower() == "true"):
            return
        try:
            chance = float(self.storage.get_setting("surprise_bonus_chance", "15"))
        except (ValueError, TypeError):
            chance = 15.0
        try:
            lo = int(float(self.storage.get_setting("surprise_bonus_min", "5")))
            hi = int(float(self.storage.get_setting("surprise_bonus_max", "20")))
        except (ValueError, TypeError):
            lo, hi = 5, 20
        if hi < lo:
            lo, hi = hi, lo
        for child in self.storage.get_children():
            if random.random() * 100.0 >= chance:
                continue
            pts = random.randint(lo, hi)
            if pts <= 0:
                continue
            await self.async_add_points(child.id, pts, reason="Surprise bonus 🎉", reason_key="surprise_bonus")
            self.hass.bus.async_fire(
                "taskmate_surprise_bonus",
                {
                    "child_id": child.id,
                    "child_name": child.name,
                    "points": pts,
                    "timestamp": dt_util.now().isoformat(),
                },
            )

    async def _async_backfill_career_history(self) -> None:
        """Backfill career_score_history from completions and transactions.

        Runs once on startup for children whose history is sparse (fewer than
        7 entries). Uses all stored completions and transactions — not the
        capped sensor attributes — so coverage matches the 90-day retention.
        """
        children = self.storage.get_children()
        if not children:
            return

        needs_save = False
        completions = self.storage.get_completions()
        transactions = self.storage.get_points_transactions()
        chore_lookup = {ch.id: ch for ch in self.storage.get_chores()}

        for child in children:
            existing = self.storage.get_career_score_history(child.id)
            if len(existing) >= 7:
                continue

            daily_net: dict[str, int] = {}
            for comp in completions:
                if comp.child_id != child.id or not comp.approved:
                    continue
                day = comp.completed_at.date().isoformat()
                pts = comp.points_awarded
                if not pts:
                    chore = chore_lookup.get(comp.chore_id)
                    pts = chore.points if chore else 0
                daily_net[day] = daily_net.get(day, 0) + pts

            for txn in transactions:
                if txn.child_id != child.id:
                    continue
                day = txn.created_at.date().isoformat()
                daily_net[day] = daily_net.get(day, 0) + txn.points

            if not daily_net:
                continue

            sorted_days = sorted(daily_net.keys())
            total_net = sum(daily_net.values())
            start_score = (child.career_score or 0) - total_net

            running = start_score
            for day in sorted_days:
                running += daily_net[day]
                self.storage.append_career_score_snapshot(child.id, day, running)
            needs_save = True
            _LOGGER.info(
                "Backfilled %d career history entries for %s",
                len(sorted_days),
                child.name,
            )

        if needs_save:
            await self.storage.async_save()

    async def async_shutdown(self) -> None:
        """Shutdown the coordinator and clean up listeners."""
        self.cancel_unlock_timers()
        self.notifications.cancel_schedules()
        self.notifications.cancel_presence_tracking()
        for attr in (
            "_unsub_midnight",
            "_unsub_prune",
            "_unsub_daily_progress",
            "_unsub_availability",
            "_unsub_tag_scanned",
            "_unsub_surprise",
            "_unsub_weekly",
            "_unsub_language",
            "_unsub_auction_timer",
            "_unsub_minutely",
        ):
            if unsub := getattr(self, attr, None):
                unsub()
                setattr(self, attr, None)
        self.disarm_mandatory_schedules()
        self.disarm_recap_schedules()
        self.disarm_inspection_schedules()
        self.stop_house_celebrations()
        self.clear_repairs()
        # Flush any pending debounced save so an entry unload/reload can't drop
        # the last mutation (PERF-3).
        await self.storage.async_save_now()

    @callback
    def _async_daily_progress_tick(self, now: datetime) -> None:
        """Scheduled callback at 23:59 to snapshot the day's chore progress."""
        self.hass.async_create_task(self.async_record_daily_progress(now))

    @callback
    def _async_midnight_streak_check(self, now: datetime) -> None:
        """Scheduled callback at midnight to run all daily maintenance."""
        self.hass.async_create_task(self._async_run_midnight_maintenance(now))

    async def _async_run_midnight_maintenance(self, now: datetime) -> None:
        """Run the midnight maintenance steps sequentially.

        A single task (rather than one task per step) so the read-modify-write
        steps on shared storage can't interleave and overwrite each other's
        saves. One step failing must not stop the rest.
        """
        steps = [
            self.async_apply_due_scheduled_changes,
            self.async_prune_roulette_state,
            self.async_archive_expired_guests,
            self._async_check_streaks,
            # Birthday mode (#924): badge + celebration, once per child per day.
            self.async_check_birthdays,
            # Season event packs install / retire by date (before the one-shot
            # expiry, which then leaves today's advent door alone).
            self.async_sync_season_packs,
            self._async_expire_one_shot_chores,
            self._async_expire_dated_chores,
            self._async_expire_deadline_chores,
            self._async_restock_rewards,
            self._async_expire_rewards,
            self._async_decay_points,
            self._async_apply_interest,
            self._async_stop_stale_timed_sessions,
            # Rotate assignment_current_child_id and publish today's events
            # to every configured calendar
            self._async_refresh_assignments_and_publish,
            # Mandatory 'anytime' chores + postpone-map reset (#532)
            self.async_detect_anytime_mandatory_misses,
            # Yesterday's postponed copies (#1427), now their misses are raised.
            self.async_retire_postponed_copies,
            self.async_prune_orphan_misses,
            self._async_sweep_orphan_photos,
            # Finished bounties leave with the completion history (#931).
            self.async_prune_bounties,
            # Finished auctions likewise (#982).
            self.async_prune_auctions,
            # Last week's perfect-week bonus, every night: it counts approved
            # completions only, so a week approved late is still paid.
            self._async_check_perfect_week,
        ]
        for step in steps:
            try:
                await step()
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Midnight maintenance step %s failed", step.__name__)
        # Prune all-chores-done daily flags older than today
        self.storage.prune_all_done_flags(dt_util.now().date().isoformat())
        # Teamwork joins are per occurrence (#928): yesterday's half-formed
        # teams are dead, so drop them rather than carry them in the store.
        self.storage.prune_team_joins(dt_util.as_local(dt_util.now()).date().isoformat())
        # Multipart chore steps (#1253) are ticked per day, so yesterday's go.
        self.storage.prune_step_progress(dt_util.as_local(dt_util.now()).date().isoformat())
        # A swap request covers one day's turn (#1275): left pending past
        # midnight it would move the new day's turn if approved, so drop it.
        if self.storage.prune_stale_swap_requests(dt_util.as_local(dt_util.now()).date().isoformat()):
            await self.async_refresh()
        await self.storage.async_save()

    async def _async_sweep_orphan_photos(self) -> None:
        """Delete evidence photos not referenced by any completion (SEC-2)."""
        referenced = photos.referenced_photo_urls(self.storage)
        removed = await photos.async_sweep_orphan_photos(self.hass, referenced)
        if removed:
            _LOGGER.info("Swept %d orphan evidence photo(s)", removed)

    @callback
    def _async_scheduled_prune(self, now: datetime) -> None:
        """Scheduled callback to prune old completion history."""
        days = int(self.storage.get_setting("history_days", "90"))
        self.hass.async_create_task(self.async_prune_history(days))

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch data from storage.

        PERF-2: rebuilding every child/chore/completion from its stored dict on
        each 30 s poll is wasteful when nothing changed. Cache the built dict
        keyed by ``storage.data_version`` (bumped on every save) and reuse it
        until the next mutation. Availability is recomputed in the sensor layer
        from live entity state, not from this dict, so a stale-version reuse
        never staleness-bugs availability — listeners still re-read each tick.
        """
        # May stop sessions (mutates + saves -> bumps the version), so run first.
        await self._async_auto_stop_capped_sessions()
        await self._async_check_family_goal()
        # Reactive-chore deadlines are minutes long, so they can't wait for
        # midnight maintenance like the date-based expiries do. refresh=False:
        # we are already inside the refresh, and the snapshot below picks the
        # change up in this same tick.
        await self._async_expire_deadline_chores(refresh=False)
        # Bounty claims last hours, not days (#931): lapse and expire them on
        # this tick, and warn a claimer whose time is nearly up.
        await self.async_sweep_bounties(refresh=False)
        # Auction closings (#982) have their own timer; this is the backstop.
        await self.async_sweep_auctions(refresh=False)
        self._refresh_tracked_availability_entities()
        # Points expiry: keep the dated lots in step with every balance change.
        self.reconcile_points_lots()
        # Presence-aware reminders (#926): follow child presence-entity edits.
        # A no-op unless the child -> entity map actually changed.
        if notifications := getattr(self, "notifications", None):
            notifications.sync_presence_tracking()
        # Repairs: raise/clear HA repair issues for setups that can't work.
        self.async_update_repairs()
        version = self.storage.data_version
        cached = getattr(self, "_data_snapshot_cache", None)
        if cached is not None and cached[0] == version:
            return cached[1]
        snapshot = self._build_data_snapshot()
        self._data_snapshot_cache = (version, snapshot)
        return snapshot

    def _build_data_snapshot(self) -> dict[str, Any]:
        return {
            "children": self.storage.get_children(),
            "chores": self.storage.get_chores(),
            "rewards": self.storage.get_rewards(),
            "completions": self.storage.get_completions(),
            "pending_completions": self.storage.get_pending_completions(),
            "reward_claims": self.storage.get_reward_claims(),
            "pending_reward_claims": self.storage.get_pending_reward_claims(),
            "points_transactions": self.storage.get_points_transactions(),
            "points_name": self.storage.get_points_name(),
            "points_icon": self.storage.get_points_icon(),
            "settings": self.storage.get_settings(),
            "penalties": self.storage.get_penalties(),
            "bonuses": self.storage.get_bonuses(),
            "pool_allocations": self.storage.get_pool_allocations(),
            "timed_sessions": self.storage.get_timed_sessions(),
            "bounties": self.storage.get_bounties(),
        }

    # Child operations
    async def async_add_child(
        self,
        name: str,
        avatar: str = "mdi:account-circle",
        availability_entity: str = "",
        availability_inverted: bool = False,
        unavailability_entity: str = "",
        pause_streak_when_unavailable: bool = False,
        linked_user_id: str = "",
        picture_entity: str = "",
        birthday: str = "",
        presence_entity: str = "",
        age_group: str = "",
        is_adult: bool = False,
        color: str = "",
        celebration_style: str = "confetti",
        refresh: bool = True,
    ) -> Child:
        """Add a new child.

        ``refresh=False`` lets a batch (the setup wizard, #980) add several
        children and refresh once at the end.
        """
        child = Child(
            name=name,
            avatar=avatar,
            availability_entity=availability_entity,
            availability_inverted=availability_inverted,
            unavailability_entity=unavailability_entity,
            pause_streak_when_unavailable=pause_streak_when_unavailable,
            linked_user_id=linked_user_id,
            picture_entity=picture_entity,
            birthday=birthday,
            presence_entity=presence_entity,
            age_group=age_group,
            is_adult=is_adult,
            color=color,
            celebration_style=celebration_style,
        )
        self.storage.add_child(child)
        await self.storage.async_save()
        # A birthday entered on the day still gets its badge and celebration.
        await self.async_check_birthdays(refresh=False)
        if refresh:
            await self.async_refresh()
        return child

    async def async_update_child(self, child: Child, refresh: bool = True) -> None:
        """Update a child."""
        self.storage.update_child(child)
        await self.storage.async_save()
        await self.async_check_birthdays(refresh=False)
        if refresh:
            await self.async_refresh()

    async def async_remove_child(self, child_id: str) -> None:
        """Remove a child and all associated data."""
        evidence = [c.photo_url for c in self.storage.get_completions() if c.child_id == child_id and c.photo_url]
        self.storage.remove_child(child_id)
        self.storage.remove_completions_for_child(child_id)
        self.storage.remove_reward_claims_for_child(child_id)
        self.storage.remove_transactions_for_child(child_id)
        self.storage.remove_last_completed_for_child(child_id)
        self.storage.remove_pool_allocations_for_child(child_id)
        self.storage.remove_career_score_history_for_child(child_id)
        self.storage.remove_daily_progress_for_child(child_id)
        self.storage.remove_quest_progress_for_child(child_id)
        self.storage.remove_challenge_progress_for_child(child_id)
        self.storage.remove_weekly_target_bonuses(child_id=child_id)
        # Drop pending swap requests either side of this child (#785) — a
        # handover to or from a deleted child can never complete, and the
        # approval queue would render them as "?".
        self.storage.remove_swap_requests_for_child(child_id)
        # And out of any teamwork chore they had joined (#928), or the team
        # would count a member who can never be paid.
        self.storage.remove_team_joins_for_child(child_id)
        # And their ticked steps on multipart chores (#1253).
        self.storage.remove_step_progress_for_child(child_id)
        # And any handover note they left on a shared chore.
        self.storage.remove_handover_notes_from_child(child_id)
        # And how far they had got with any chore they were learning.
        self.storage.remove_training_for_child(child_id)
        # And their skill levels (skill tracks).
        self.storage.remove_skill_progress_for_child(child_id)
        # And their loan: there is nobody left to pay it back.
        self.storage.remove_loan(child_id)
        # Their wishes (#932) go too — and the pictures stored for them.
        await self._async_remove_wishes_for_child(child_id)
        # Free any bounty they had claimed and take them off eligibility (#931).
        self.remove_child_from_bounties(child_id)
        # And their bids and auction eligibility (#982).
        self.remove_child_from_auctions(child_id)
        # An open duel is called off and the other child's stake goes back.
        self.remove_child_from_duels(child_id)
        # Their missed-mandatory reviews, timed sessions and notification
        # routes (#946) — nothing else would ever clear them.
        self.storage.remove_mandatory_misses_for_child(child_id)
        self.storage.remove_timed_sessions_for_child(child_id)
        # Help requests, moods, sick days, goals, redemptions, raffle tickets, pets.
        self.storage.remove_child_from_sections(child_id)
        self.money_forget_child(child_id)
        routes_changed = self.storage.remove_notification_recipient(f"child:{child_id}")
        # Remove child from chore assigned_to lists, and clear any approved swap
        # override that pointed at them so the chore isn't left assigned to a
        # child who no longer exists.
        for chore in self.storage.get_chores():
            dirty = False
            if child_id in chore.assigned_to:
                chore.assigned_to.remove(child_id)
                dirty = True
                # Nobody named means every child, so a postponed copy (#1427)
                # made for this child alone goes with them.
                if not chore.assigned_to and is_postponed_copy(chore):
                    await self.async_remove_chore(chore.id, keep_deleted=False, refresh=False)
                    continue
            if getattr(chore, "assignment_swap_child_id", "") == child_id:
                chore.assignment_swap_child_id = ""
                chore.assignment_swap_date = ""
                dirty = True
            if dirty:
                self.storage.update_chore(chore)
        # A rotation pointer left on the deleted child hides the chore from
        # everyone (#787): the child sensor includes a non-everyone chore only
        # when assignment_current_child_id matches, and a deleted id matches
        # nobody. Repoint at today's live pool rather than just blanking it, so
        # the chore reappears for the survivors now instead of at midnight.
        stale = [c for c in self.storage.get_chores() if getattr(c, "assignment_current_child_id", "") == child_id]
        if stale:
            daily = self._compute_daily_assignments()
            for chore in stale:
                chore.assignment_current_child_id = daily.get(chore.id, "")
                self.storage.update_chore(chore)
        await self.storage.async_save()
        if evidence:
            await photos.async_delete_photos_if_unreferenced(self.hass, self.storage, evidence)
        self._remove_child_entities(child_id)
        if routes_changed:
            # A bedtime/birthday route arms a per-child timer.
            await self.notifications.async_setup_schedules()
        await self.async_refresh()

    def _child_entity_entries(self, child_ids: set[str] | None = None, *, orphans: bool = False) -> list:
        """Registry entries of per-child entities (#946).

        Per-child unique ids are ``<entry_id>_<child_id>_...``. With
        ``orphans`` set, returns entries whose child id (a generated 16-hex id)
        no longer belongs to any child; otherwise those for ``child_ids``.
        """
        registry = er.async_get(self.hass)
        entry_id = self.storage.entry_id
        prefix = f"{entry_id}_"
        known = {c.id for c in self.storage.get_children()}
        found = []
        for entry in er.async_entries_for_config_entry(registry, entry_id):
            uid = entry.unique_id or ""
            if not uid.startswith(prefix):
                continue
            rest = uid[len(prefix) :]
            if orphans:
                cid = rest.split("_", 1)[0]
                if "_" in rest and _CHILD_ID_RE.fullmatch(cid) and cid not in known:
                    found.append(entry)
            elif any(rest.startswith(f"{cid}_") for cid in child_ids or ()):
                found.append(entry)
        return found

    def _remove_child_entities(self, child_id: str) -> None:
        """Drop a deleted child's entities from the entity registry (#946)."""
        registry = er.async_get(self.hass)
        for entry in self._child_entity_entries({child_id}):
            registry.async_remove(entry.entity_id)

    def async_prune_orphan_child_entities(self) -> int:
        """Remove registry entries left by children deleted before #946."""
        registry = er.async_get(self.hass)
        stale = self._child_entity_entries(orphans=True)
        for entry in stale:
            registry.async_remove(entry.entity_id)
        if stale:
            _LOGGER.info("Removed %d entities left behind by deleted children", len(stale))
        return len(stale)

    def remove_button_entities(self, keys: set[str]) -> None:
        """Drop buttons whose chore/reward or assignment went (#960).

        ``keys`` are ``<child>_<item>_<kind>`` as the button platform tracks
        them; only exact ``<entry_id>_<key>`` unique ids are removed.
        """
        if not keys:
            return
        registry = er.async_get(self.hass)
        wanted = {f"{self.storage.entry_id}_{key}" for key in keys}
        for entry in er.async_entries_for_config_entry(registry, self.storage.entry_id):
            if entry.domain == "button" and entry.unique_id in wanted:
                registry.async_remove(entry.entity_id)

    def async_prune_orphan_button_entities(self) -> int:
        """Remove buttons left by chores/rewards deleted before #960.

        Also catches a child's button for a chore they were since unassigned
        from. Only unique ids that parse as a generated-id button are judged.
        """
        registry = er.async_get(self.hass)
        entry_id = self.storage.entry_id
        prefix = f"{entry_id}_"
        live = button_keys(self.storage.get_children(), self.storage.get_chores(), self.storage.get_rewards())
        stale = [
            entry
            for entry in er.async_entries_for_config_entry(registry, entry_id)
            if entry.domain == "button"
            and (entry.unique_id or "").startswith(prefix)
            and _BUTTON_UID_RE.fullmatch(entry.unique_id[len(prefix) :])
            and entry.unique_id[len(prefix) :] not in live
        ]
        for entry in stale:
            registry.async_remove(entry.entity_id)
        if stale:
            _LOGGER.info("Removed %d buttons left behind by deleted chores or rewards", len(stale))
        return len(stale)

    def get_child(self, child_id: str) -> Child | None:
        """Get a child by ID."""
        return self.storage.get_child(child_id)
