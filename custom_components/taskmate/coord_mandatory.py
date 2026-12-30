"""Mandatory-chore detection, scheduling, and resolution (#532)."""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from datetime import time as dt_time

from homeassistant.core import callback
from homeassistant.helpers.event import (
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from . import notify_strings
from .const import (
    NOTIF_TYPE_MANDATORY_PARENT_ALERT,
    NOTIF_TYPE_MANDATORY_REMINDER,
)
from .coord_choice_sets import choice_set_miss_key
from .coord_school_terms import term_hidden
from .coord_set_times import mandatory_miss_key, set_time_label
from .errors import TaskMateError
from .models import Chore, MandatoryMiss, _hhmm_minutes, is_postponed_copy, parse_datetime
from .start_fresh import fresh_start_covers

# How often the escalation ladder is re-evaluated (FEAT-6).
_ESCALATION_INTERVAL = timedelta(minutes=5)

_LOGGER = logging.getLogger(__name__)

# Assignment modes where every assigned child owes the chore. Rotation modes
# point to a single current child via assignment_current_child_id.
_SHARED_MODES = {"everyone", "first_come", "unassigned"}

# What a postponed copy (#1427) leaves behind, so each goes back to its
# default: the schedule and rotation of the original, its own links (tags,
# calendars, library entry), and rules that would lock or pay the one-day copy
# wrongly.
_NOT_COPIED = (
    "id",
    "due_days",
    "recurrence",
    "recurrence_day",
    "recurrence_start",
    "first_occurrence_mode",
    "daily_limit",
    "weekly_target",
    "weekly_target_bonus",
    "min_days_between",
    "depends_on",
    "moved_occurrences",
    "publish_calendar_entities",
    "publish_calendar_published_dates",
    "expires_on",
    "deadline_at",
    "speed_bonus_points",
    "tag_ids",
    "template_id",
    "skill_level",
    "assignment_rotation_anchor",
    "assignment_rotation_period",
    "assignment_rotation_every",
    "assignment_rotation_weekday",
    "assignment_rotation_month_day",
    "assignment_current_child_id",
    "require_availability",
    "handover_notes",
    "skip_date",
    "skip_count",
    "assignment_swap_child_id",
    "assignment_swap_date",
    "team_size",
    "team_points_mode",
    "team_bonus",
    "enabled",
    "disabled_for",
    # A one-off has its own date, so it is never held back by the school terms.
    "term_mode",
)


class MandatoryMixin:
    """Detection + scheduling + resolution for mandatory chores."""

    def _ensure_mandatory_state(self) -> None:
        if not hasattr(self, "mandatory_postpone"):
            self.mandatory_postpone = {}

    def _effective_period_for(self, chore, child_id: str, day: date) -> str:
        """The chore's period for this child/day, honoring any postpone override."""
        self._ensure_mandatory_state()
        key = f"{chore.id}:{child_id}:{day.isoformat()}"
        return self.mandatory_postpone.get(key) or (chore.time_category or "anytime")

    def _mandatory_owers(self, chore, day: date | None = None) -> list[str]:
        """Child IDs responsible for this chore on ``day`` (default today)."""
        # Won at auction (#982): the winner owes that occurrence, nobody else.
        winner = self.auction_winner(chore, day)
        if winner:
            return [winner]
        mode = getattr(chore, "assignment_mode", "everyone")
        assigned = list(getattr(chore, "assigned_to", []) or [])
        if mode in _SHARED_MODES:
            if assigned:
                return assigned
            return [c.id for c in self.storage.get_children()]
        cur = getattr(chore, "assignment_current_child_id", "") or ""
        return [cur] if cur else []

    def _mark_miss_handled(self, miss: MandatoryMiss) -> None:
        """A parent dealt with this miss: never raise it again (#1161)."""
        if getattr(miss, "set_id", ""):
            self.storage.add_handled_mandatory(
                choice_set_miss_key(miss.set_id, miss.child_id, miss.due_date), miss.due_date
            )
            return
        # Settled for the whole day, so a move to a later period is over too.
        getattr(self, "mandatory_postpone", {}).pop(f"{miss.chore_id}:{miss.child_id}:{miss.due_date}", None)
        self.storage.add_handled_mandatory(
            mandatory_miss_key(miss.chore_id, miss.child_id, miss.due_date, getattr(miss, "time_id", "")),
            miss.due_date,
        )

    def _child_away(self, child_id: str, day: date) -> bool:
        """True while the child is away — a family vacation, the vacation
        calendar, a sick day, a scheduled away day, or their own availability sensor with "pause
        when unavailable" on. Their chores are hidden then, so nothing can be
        missed (#1161), the same rule as a hidden chore (#1151).
        """
        child = self.storage.get_child(child_id)
        return self._is_child_on_vacation(child, day)

    def _chore_hidden_by_gate(self, chore) -> bool:
        """True while the chore's visibility entity or weather gate hides it.

        A hidden chore isn't on the child's list, so it can't be missed (#1151).
        """
        if not self._is_visibility_entity_active(
            getattr(chore, "visibility_entity", ""),
            getattr(chore, "visibility_state", "on"),
            getattr(chore, "visibility_operator", "equals"),
        ):
            return True
        return not self._is_weather_ok_for_chore(chore)

    def _child_completed_today(self, chore_id: str, child_id: str, day: date) -> bool:
        for comp in self.storage.get_completions():
            if comp.chore_id != chore_id or comp.child_id != child_id:
                continue
            if comp.bonus_subtask_id:
                continue
            if dt_util.as_local(comp.completed_at).date() == day:
                return True
        return False

    def _first_come_done_by_pool(self, chore, day: date) -> bool:
        """Whether anyone in a first_come chore's pool did it on ``day`` (#1332).

        The first completion hides a first_come chore for the whole pool, so
        nobody in the pool owes it after that. A parent's "done for everyone"
        (no ``for_child_id``) counts too. A pending completion counts, as it
        does for one child; a rejection re-runs detection.
        """
        pool = set(self._mandatory_owers(chore, day))
        redo = self.inspection_redo_completion_ids() if hasattr(self, "inspection_redo_completion_ids") else set()
        for comp in self.storage.get_completions():
            if comp.chore_id != chore.id or comp.bonus_subtask_id or comp.id in redo:
                continue
            if comp.child_id not in pool and not (
                comp.child_id == "__parent__" and not getattr(comp, "for_child_id", "")
            ):
                continue
            if dt_util.as_local(comp.completed_at).date() == day:
                return True
        return False

    def _mandatory_done(self, chore, child_id: str, day: date) -> bool:
        """Whether ``child_id`` no longer owes ``chore`` on ``day``.

        A first_come chore is owed by the pool as a whole (#1332).
        """
        if getattr(chore, "assignment_mode", "everyone") == "first_come":
            return self._first_come_done_by_pool(chore, day)
        return self._child_completed_today(chore.id, child_id, day)

    def _period_has_ended(self, period_id: str, day: date, now: datetime | None = None) -> bool:
        """True once ``period_id`` on ``day`` is over and a miss could be owed."""
        now = now or dt_util.now()
        today = dt_util.as_local(now).date()
        if day < today:
            return True
        if day > today:
            return False
        for p in self.get_time_periods():
            if p.get("id") != period_id:
                continue
            try:
                eh, em = [int(x) for x in p["end"].split(":")]
            except (ValueError, KeyError, TypeError):
                return False
            return dt_util.as_local(now).time() >= dt_time(eh, em)
        # "anytime" and unknown periods only close at midnight, which the
        # midnight sweep already handles.
        return False

    def mandatory_deadline(self, chore, period_id: str, day: date) -> datetime:
        """Local time on ``day`` after which ``chore`` in ``period_id`` is missed.

        The period's end plus the chore's claim allowance (#1326), capped at
        midnight like set times. "anytime" and unknown periods run to midnight.
        """
        tz = dt_util.get_default_time_zone() if hasattr(dt_util, "get_default_time_zone") else dt_util.DEFAULT_TIME_ZONE
        midnight = datetime(day.year, day.month, day.day, tzinfo=tz)
        end = None
        for p in self.get_time_periods():
            if p.get("id") == period_id:
                end = _hhmm_minutes(p.get("end"))
                break
        if end is None:
            return midnight + timedelta(days=1)
        grace = max(0, int(getattr(chore, "claim_allowance_minutes", 0) or 0))
        return midnight + timedelta(minutes=min(end + grace, 24 * 60))

    @staticmethod
    def _period_chore_with_allowance(chore) -> bool:
        """An enabled mandatory period chore (no set times) with a claim allowance."""
        if not getattr(chore, "mandatory", False) or not getattr(chore, "enabled", True):
            return False
        if isinstance(getattr(chore, "times", None), list) and chore.times:
            return False
        return int(getattr(chore, "claim_allowance_minutes", 0) or 0) > 0

    def clear_mandatory_miss_on_completion(self, chore, completion) -> None:
        """A completion before the deadline clears the child's open miss (#1326).

        On a first_come chore it clears every pool child's open miss (#1332).

        The miss may have been raised before the claim allowance ran out (or
        before this rule existed). It is removed, not marked handled, so a
        rejection can still raise it again via async_recheck_mandatory_miss.
        The caller saves and refreshes.
        """
        if getattr(completion, "backdated", False) or getattr(completion, "bonus_subtask_id", ""):
            return
        if getattr(completion, "time_id", ""):
            return
        if not getattr(chore, "mandatory", False):
            return
        if isinstance(getattr(chore, "times", None), list) and chore.times:
            return
        done_at = dt_util.as_local(completion.completed_at)
        day = done_at.date()
        children = {completion.child_id}
        # First come (#1332): one completion covers the whole pool.
        if getattr(chore, "assignment_mode", "everyone") == "first_come":
            pool = set(self._mandatory_owers(chore, day))
            if completion.child_id in pool or (
                completion.child_id == "__parent__" and not getattr(completion, "for_child_id", "")
            ):
                children = pool
        for miss in list(self.storage.get_mandatory_misses()):
            if miss.chore_id != chore.id or miss.child_id not in children:
                continue
            if miss.due_date != day.isoformat():
                continue
            if getattr(miss, "time_id", "") or getattr(miss, "set_id", ""):
                continue
            if done_at < self.mandatory_deadline(chore, miss.period_id, day):
                self.storage.remove_mandatory_miss(miss.id)

    async def async_recheck_mandatory_miss(self, chore_id: str, child_id: str, day: date) -> int:
        """Re-run miss detection after a completion stops counting.

        Detection accepts a *pending* completion as "done" on purpose — a child
        who did the chore shouldn't be penalised because a parent hasn't got to
        the approval yet. The gap is that detection only ran once, at the end of
        the period: submitting just before the deadline and having it rejected
        afterwards left no miss behind. Rejection re-opens the question, so ask
        it again (detection is idempotent and dedupes existing misses).
        A choice set (#1259) the chore belongs to is asked the same way.
        """
        created = await self.async_recheck_choice_set_miss(chore_id, child_id, day)
        chore = self.get_chore(chore_id)
        if not chore or not getattr(chore, "mandatory", False):
            return created
        if isinstance(getattr(chore, "times", None), list) and chore.times:
            return await self.async_detect_set_time_misses(day=day)
        period_id = self._effective_period_for(chore, child_id, day)
        if not self._period_has_ended(period_id, day):
            return 0
        return await self.async_detect_mandatory_misses(period_id, day)

    async def async_detect_mandatory_misses(
        self,
        period_id: str,
        day: date,
        now: datetime | None = None,
        *,
        only_chores: set[str] | None = None,
    ) -> int:
        """Create misses for due+incomplete mandatory chores in `period_id`.

        Today, a chore whose claim allowance is still running is skipped: it
        is checked again once the allowance runs out (#1326). ``only_chores``
        limits detection to those chore ids.
        """
        if fresh_start_covers(self.storage, day):
            return 0
        local_now = dt_util.as_local(now or dt_util.now())
        is_today = day == local_now.date()
        existing = {(m.chore_id, m.child_id, m.due_date) for m in self.storage.get_mandatory_misses()}
        handled = self.storage.get_handled_mandatory_keys()
        created = 0
        for chore in self.storage.get_chores():
            if only_chores is not None and chore.id not in only_chores:
                continue
            if not getattr(chore, "mandatory", False):
                continue
            if not getattr(chore, "enabled", True):
                continue
            # Set times have a miss per time (async_detect_set_time_misses).
            if isinstance(getattr(chore, "times", None), list) and chore.times:
                continue
            # Still inside the claim allowance (#1326): the child can still do it.
            if is_today and local_now < self.mandatory_deadline(chore, period_id, day):
                continue
            # Weekly target (#883, #1270): owed by the end of the Monday-anchored
            # week, so it is judged once, on the week's last day, against that
            # week's count. No daily misses while the target is still reachable.
            weekly = int(getattr(chore, "weekly_target", 0) or 0) > 0
            if weekly:
                if day.weekday() != 6:
                    continue
                week = [day - timedelta(days=i) for i in range(6, -1, -1)]
                if not any(self._is_chore_scheduled_for_date(chore, d) for d in week):
                    continue
            elif not self._is_chore_scheduled_for_date(chore, day):
                continue
            if self._chore_hidden_by_gate(chore):
                continue
            for child_id in self._mandatory_owers(chore, day):
                if self._effective_period_for(chore, child_id, day) != period_id:
                    continue
                if child_id in (getattr(chore, "disabled_for", []) or []):
                    continue
                # A sick day or time away owes nothing.
                if self.is_child_day_off(child_id, day) or self._child_away(child_id, day):
                    continue
                # Locked behind a skill level: hidden from this child, so not owed.
                if self.skill_locked(chore, child_id):
                    continue
                if weekly:
                    # The week containing ``day``, not today's: the Monday
                    # 00:00 sweep checks Sunday after the new week has begun.
                    if self.weekly_target_met(chore, child_id, on=day):
                        continue
                elif self._mandatory_done(chore, child_id, day):
                    continue
                if (chore.id, child_id, day.isoformat()) in existing:
                    continue
                # Already dismissed or penalised — the startup catch-up re-runs
                # periods that ended earlier today (#1161).
                if mandatory_miss_key(chore.id, child_id, day.isoformat()) in handled:
                    continue
                miss = MandatoryMiss(
                    chore_id=chore.id,
                    child_id=child_id,
                    due_date=day.isoformat(),
                    period_id=period_id,
                    penalty_points=int(getattr(chore, "mandatory_penalty_points", 0) or 0),
                )
                self.storage.add_mandatory_miss(miss)
                created += 1
                self.hass.bus.async_fire(
                    "taskmate_mandatory_missed",
                    {
                        "miss_id": miss.id,
                        "chore_id": chore.id,
                        "child_id": child_id,
                        "period_id": period_id,
                        "penalty_points": miss.penalty_points,
                        "timestamp": dt_util.now().isoformat(),
                    },
                )
        if created:
            await self.storage.async_save()
            await self.async_refresh()
        return created

    # ---- resolution actions ------------------------------------------------

    def _get_miss(self, miss_id: str) -> MandatoryMiss | None:
        for m in self.storage.get_mandatory_misses():
            if m.id == miss_id:
                return m
        return None

    def _next_period_after(self, period_id: str, now: datetime) -> str | None:
        """Next period whose end is still in the future today, by start order."""
        cur_now = now.time()
        for p in self.get_time_periods():
            try:
                eh, em = [int(x) for x in p["end"].split(":")]
            except (ValueError, KeyError):
                continue
            if dt_time(eh, em) > cur_now and p["id"] != period_id:
                return p["id"]
        return None

    async def async_apply_mandatory_penalty(self, miss_id: str) -> None:
        miss = self._get_miss(miss_id)
        if miss is None:
            return
        set_id = getattr(miss, "set_id", "")
        if set_id:
            # A choice set (#1259): named after the set, never a chore.
            cs = self.storage.get_choice_set(set_id)
            name = cs.name if cs else "choice set"
            reason = f"Penalty: {name} (missed choice set)"
            reason_key = "penalty_missed_choice_set"
        else:
            chore = next((c for c in self.storage.get_chores() if c.id == miss.chore_id), None)
            name = set_time_label(chore, getattr(miss, "time_id", "")) if chore else "chore"
            reason = f"Penalty: {name} (missed mandatory)"
            reason_key = "penalty_missed_mandatory"
        if miss.penalty_points > 0:
            await self.async_remove_points(
                miss.child_id,
                miss.penalty_points,
                reason=reason,
                reason_key=reason_key,
                reason_params={"name": name},
            )
        self._mark_miss_handled(miss)
        self.storage.remove_mandatory_miss(miss_id)
        await self.storage.async_save()
        await self._async_remove_spent_copy(miss)
        self.hass.bus.async_fire(
            "taskmate_mandatory_penalty_applied",
            {
                "miss_id": miss_id,
                "chore_id": miss.chore_id,
                **({"set_id": set_id} if set_id else {}),
                "child_id": miss.child_id,
                "points": miss.penalty_points,
                "timestamp": dt_util.now().isoformat(),
            },
        )
        await self.async_refresh()

    def _on_childs_list_on(self, chore, child_id: str, day: date) -> bool:
        """Whether the chore's own schedule puts it on the child's list on ``day``."""
        if not chore.enabled or child_id in chore.disabled_for:
            return False
        # An "everyone" chore with nobody named is for every child.
        for_all = chore.assignment_mode == "everyone" and not chore.assigned_to
        if not for_all and child_id not in self._compute_active_children(chore, day):
            return False
        if term_hidden(self, chore, day) or self.min_gap_rest_until(chore, child_id, day) is not None:
            return False
        if chore.schedule_mode == "recurring":
            # The cards go by the rolling window, not the calendar projection.
            override = self.occurrence_override(chore, day)
            return override is not False and self._recurrence_open_on(chore, child_id, day, override)
        return self._is_chore_scheduled_for_date(chore, day)

    def _join_postponed_copy(self, origin_id: str, child_id: str, day: date) -> bool:
        """Use a copy that is already on ``day`` for this child, if there is one.

        A first-come copy is one shared job, so another child joins it, even
        once it is done. Any
        other copy is one child's own; once they have done it, a further miss
        gets a new one.
        """
        for copy in self.storage.get_chores():
            if not is_postponed_copy(copy) or copy.postponed_from != origin_id or copy.created_date != day.isoformat():
                continue
            if copy.assignment_mode == "first_come":
                if child_id not in copy.assigned_to:
                    copy.assigned_to.append(child_id)
                    self.storage.update_chore(copy)
                return True
            if copy.enabled and child_id in copy.assigned_to and not self._copy_has_completion(copy.id):
                return True
        return False

    def _done_for_day(self, chore, child_id: str, day: date) -> bool:
        """Whether the child has done every go the chore gives them on ``day``."""
        redo_ids = self.inspection_redo_completion_ids()
        done = sum(
            1
            for comp in self.storage.get_completions()
            if comp.chore_id == chore.id
            and comp.child_id == child_id
            and comp.id not in redo_ids
            and not comp.bonus_subtask_id
            and dt_util.as_local(comp.completed_at).date() == day
        )
        return done >= max(1, chore.daily_limit or 1, len(chore.times))

    def _copy_has_completion(self, chore_id: str) -> bool:
        return any(c.chore_id == chore_id for c in self.storage.get_completions())

    def _one_day_copy(self, chore, child_id: str, day: date, origin_id: str, *, first_come: bool) -> Chore:
        """A one-day copy of ``chore`` for the child on ``day``, not stored yet."""
        data = {key: value for key, value in chore.to_dict().items() if key not in _NOT_COPIED}
        for sub in data["bonus_subtasks"]:
            sub.pop("id", None)
        # Training is counted per chore, so a child who has finished it would
        # start again on the copy.
        if not self.chore_in_training(chore, self.storage.get_child(child_id)):
            data.pop("training_times", None)
        # The copy is one child's job: their share, not the whole team's points.
        team = self.teamwork_size(chore)
        if team and chore.team_points_mode == "split":
            data["points"] = chore.points // team
        data.update(
            schedule_mode="one_shot",
            created_date=day.isoformat(),
            postponed_from=origin_id,
            assigned_to=[child_id],
            assignment_mode="first_come" if first_come else "everyone",
        )
        return Chore.from_dict(data)

    def _add_postponed_copy(self, chore, child_id: str, day: date, origin_id: str) -> None:
        """Put a one-day copy of ``chore`` on the child's list for ``day`` (#1427)."""
        first_come = chore.assignment_mode == "first_come"
        self.storage.add_chore(self._one_day_copy(chore, child_id, day, origin_id, first_come=first_come))

    # ---- give again (#1429) --------------------------------------------------

    @staticmethod
    def _extra_origin(chore) -> str:
        """The chore an extra stands in for: ``chore``, or the one it is a copy of."""
        return chore.postponed_from if is_postponed_copy(chore) else chore.id

    def check_extra(self, chore, child_id: str, day: date) -> None:
        """Refuse an extra go the child can't have: a past day, or one they have it on."""
        if self.storage.get_child(child_id) is None:
            raise TaskMateError("child_not_found", child_id=child_id)
        if day < dt_util.as_local(dt_util.now()).date():
            raise TaskMateError("calendar_past_date")
        origin_id = self._extra_origin(chore)
        original = chore if origin_id == chore.id else self.storage.get_chore(origin_id)
        has_it = (
            original is not None
            and self._on_childs_list_on(original, child_id, day)
            and not self._done_for_day(original, child_id, day)
        )
        if not has_it:
            has_it = any(
                copy.enabled
                and is_postponed_copy(copy)
                and copy.postponed_from == origin_id
                and copy.created_date == day.isoformat()
                and child_id in copy.assigned_to
                and not self._copy_has_completion(copy.id)
                for copy in self.storage.get_chores()
            )
        if has_it:
            raise TaskMateError("calendar_already_scheduled", chore=chore.name, date=day.isoformat())

    def add_extra(self, chore, child_id: str, day: date, *, mandatory: bool = True) -> Chore:
        """Store one extra go at ``chore`` for the child on ``day``; the caller saves.

        It is the same one-day copy a postponed chore gets, but always the
        child's own. ``mandatory=False`` makes the extra of a mandatory chore
        optional; it never makes an ordinary chore mandatory.
        """
        copy = self._one_day_copy(chore, child_id, day, self._extra_origin(chore), first_come=False)
        copy.mandatory = bool(chore.mandatory and mandatory)
        self._open_for_rest_of_day(copy, day)
        self.storage.add_chore(copy)
        return copy

    def _open_for_rest_of_day(self, copy: Chore, day: date) -> None:
        """An extra for today can still be done when its time of day has gone.

        Otherwise this morning's chore given again in the afternoon would be
        missed, or paid with the late penalty, the moment it was added.
        """
        now = dt_util.as_local(dt_util.now())
        if day != now.date():
            return
        if copy.times:
            still = [t for t in copy.times if not self.set_time_has_closed(copy, t, now)]
            if len(still) != len(copy.times):
                copy.times = still
                copy.times_bonus = 0
        elif now >= self.mandatory_deadline(copy, copy.time_category, day):
            copy.time_category = "anytime"
        due = _hhmm_minutes(copy.due_time) if copy.due_time else None
        if due is not None and now.hour * 60 + now.minute > due:
            copy.due_time = ""
            copy.early_bonus = 0
            copy.late_penalty = 0

    async def async_give_chore_again(
        self, chore_id: str, child_id: str, day: date | None = None, *, mandatory: bool = True
    ) -> Chore:
        """Give one child an extra go at a chore on ``day`` (today by default)."""
        chore = self.storage.get_chore(chore_id)
        if chore is None:
            raise TaskMateError("chore_not_found", chore_id=chore_id)
        day = day or dt_util.as_local(dt_util.now()).date()
        self.check_extra(chore, child_id, day)
        copy = self.add_extra(chore, child_id, day, mandatory=mandatory)
        await self.storage.async_save()
        await self.async_refresh()
        return copy

    async def _async_postpone_to_another_day(self, miss: MandatoryMiss, now: datetime) -> tuple[date | None, bool]:
        """Put a missed chore back on the child's list, today or tomorrow (#1427).

        Returns the day it is on (None when there is nothing left to postpone)
        and whether storage has already been saved.
        """
        chore = self.storage.get_chore(miss.chore_id)
        if chore is None:
            return None, False
        day = dt_util.as_local(now).date()
        if miss.due_date >= day.isoformat() or self._period_has_ended(chore.time_category or "anytime", day, now):
            day += timedelta(days=1)
        is_copy = is_postponed_copy(chore)
        if is_copy and self._copy_has_completion(chore.id):
            return None, False  # done late, so there is nothing to bring back
        origin_id = chore.postponed_from if is_copy else chore.id
        original = self.storage.get_chore(origin_id)
        if (original is not None and self._on_childs_list_on(original, miss.child_id, day)) or (
            self._join_postponed_copy(origin_id, miss.child_id, day)
        ):
            return day, await self._async_remove_spent_copy(miss)
        if is_copy and not self._copy_still_wanted(chore, miss):
            # Only this child's: a sibling's own miss decides whether they join.
            chore.created_date = day.isoformat()
            chore.assigned_to = [miss.child_id]
            chore.enabled = True
            chore.disabled_for = []
            self.storage.update_chore(chore)
        else:
            self._add_postponed_copy(chore, miss.child_id, day, origin_id)
        return day, False

    def _copy_still_wanted(self, copy, miss: MandatoryMiss) -> bool:
        """Whether a copy missed as ``miss`` has since been postponed for a sibling.

        Either to another day, or to a later period of the same day.
        """
        if copy.enabled and copy.created_date > miss.due_date:
            return True
        return any(
            f"{copy.id}:{child_id}:{miss.due_date}" in getattr(self, "mandatory_postpone", {})
            for child_id in copy.assigned_to
            if child_id != miss.child_id
        )

    async def _async_remove_spent_copy(self, miss: MandatoryMiss) -> bool:
        """Remove the postponed copy behind a resolved miss, unless it is still needed.

        It is kept while it has a completion, another miss to review, or a
        sibling it was postponed for. Saves when it removes something; the
        caller refreshes.
        """
        copy = self.storage.get_chore(miss.chore_id)
        if not is_postponed_copy(copy) or self._copy_still_wanted(copy, miss):
            return False
        if any(m.chore_id == copy.id for m in self.storage.get_mandatory_misses()):
            return False
        if self._copy_has_completion(copy.id):
            return False
        await self.async_remove_chore(copy.id, keep_deleted=False, refresh=False)
        return True

    async def async_retire_postponed_copies(self) -> None:
        """Midnight: retire one-day copies whose day is over (#1427, #1429).

        Runs after miss detection, which skips disabled chores, so a copy that
        was missed again is still raised. An optional extra nobody did has
        nothing to review, so it is removed rather than left switched off.
        """
        today = dt_util.as_local(dt_util.now()).date().isoformat()
        changed = False
        for chore in self.storage.get_chores():
            if is_postponed_copy(chore) and chore.enabled and chore.created_date < today:
                if chore.mandatory or self._copy_has_completion(chore.id):
                    chore.enabled = False
                    self.storage.update_chore(chore)
                else:
                    await self.async_remove_chore(chore.id, keep_deleted=False, refresh=False)
                changed = True
        if changed:
            await self.storage.async_save()
            await self.async_refresh()

    async def async_postpone_mandatory_chore(self, miss_id: str) -> None:
        """Give a missed chore a later period today, or failing that another day."""
        miss = self._get_miss(miss_id)
        if miss is None:
            return
        self._ensure_mandatory_state()
        now = dt_util.now()
        # A choice set (#1259) is owed for the whole day, and the day is over:
        # postponing it just means "not this time".
        nxt = None if getattr(miss, "set_id", "") else self._next_period_after(miss.period_id, now)
        # A set time has no later window to move to — it closed — so postponing
        # it can only mean "not now"; left unrecorded, the 5-minute check
        # raised it straight back (#1161).
        clear_only = bool(getattr(miss, "time_id", "") or getattr(miss, "set_id", ""))
        # The override only moves a chore within the day it was due (#1427).
        if not clear_only and miss.due_date != dt_util.as_local(now).date().isoformat():
            nxt = None
        if nxt:
            key = f"{miss.chore_id}:{miss.child_id}:{miss.due_date}"
            self.mandatory_postpone[key] = nxt
        if clear_only or not nxt:
            self._mark_miss_handled(miss)
        self.storage.remove_mandatory_miss(miss_id)
        day, saved = None, False
        if not clear_only and not nxt:
            day, saved = await self._async_postpone_to_another_day(miss, now)
        if not saved:
            await self.storage.async_save()
        self.hass.bus.async_fire(
            "taskmate_mandatory_postponed",
            {
                "miss_id": miss_id,
                "chore_id": miss.chore_id,
                "child_id": miss.child_id,
                "next_period": nxt or "",
                "postponed_to": day.isoformat() if day else "",
                "timestamp": dt_util.now().isoformat(),
            },
        )
        await self.async_refresh()

    async def async_dismiss_mandatory_chore(self, miss_id: str) -> None:
        miss = self._get_miss(miss_id)
        if miss is None:
            return
        self._mark_miss_handled(miss)
        self.storage.remove_mandatory_miss(miss_id)
        await self.storage.async_save()
        await self._async_remove_spent_copy(miss)
        self.hass.bus.async_fire(
            "taskmate_mandatory_dismissed",
            {
                "miss_id": miss_id,
                "chore_id": miss.chore_id,
                "child_id": miss.child_id,
                "timestamp": dt_util.now().isoformat(),
            },
        )
        await self.async_refresh()

    async def async_dismiss_all_mandatory_chores(self, miss_ids: list[str] | None = None) -> int:
        """Dismiss many misses with one save and one refresh; None means all of them.

        Returns how many were dismissed. Ids that are already gone are skipped.
        """
        wanted = None if miss_ids is None else set(miss_ids)
        dismissed, kept = [], []
        for miss in self.storage.get_mandatory_misses():
            (dismissed if wanted is None or miss.id in wanted else kept).append(miss)
        if not dismissed:
            return 0
        for miss in dismissed:
            self._mark_miss_handled(miss)
        self.storage.replace_mandatory_misses(kept)
        await self.storage.async_save()
        for miss in dismissed:
            await self._async_remove_spent_copy(miss)
        timestamp = dt_util.now().isoformat()
        for miss in dismissed:
            self.hass.bus.async_fire(
                "taskmate_mandatory_dismissed",
                {
                    "miss_id": miss.id,
                    "chore_id": miss.chore_id,
                    "child_id": miss.child_id,
                    "timestamp": timestamp,
                },
            )
        await self.async_refresh()
        return len(dismissed)

    # ---- escalation (FEAT-6) ----------------------------------------------

    async def async_escalate_mandatory_misses(self, now: datetime | None = None) -> int:
        """Walk today's open mandatory misses and advance each escalation stage.

        Ladder driven by minutes elapsed since the miss was created:
          stage 1 (nudge)        immediately -> mandatory_reminder (child)
          stage 2 (reminder)     after reminder_minutes -> mandatory_reminder
          stage 3 (parent alert) after parent_minutes  -> mandatory_parent_alert

        A miss whose chore has since been completed by that child (or, for a
        first_come chore, by anyone in its pool) is skipped (it
        will be resolved by the parent / next-day prune). Each notification is
        still gated by its own master switch + routes inside ``fire()``; stages
        advance regardless so a disabled type is not retro-fired when re-enabled.
        While the child is away (#926) the child reminders are held by
        ``fire()`` for the single arrival nudge, and the parent alert waits.
        Returns the number of misses whose stage advanced.
        """
        now = now or dt_util.now()
        today_iso = now.date().isoformat()
        reminder_minutes = self.storage.get_escalation_reminder_minutes()
        parent_minutes = self.storage.get_escalation_parent_minutes()
        chores = {c.id: c for c in self.storage.get_chores()}
        children = {c.id: c for c in self.storage.get_children()}
        advanced = 0

        for miss in self.storage.get_mandatory_misses():
            if miss.due_date != today_iso:
                continue  # only escalate same-day misses (skips midnight backfill)
            if getattr(miss, "set_id", ""):
                continue  # a choice set is reviewed after its day, never chased
            if getattr(miss, "time_id", ""):
                if self.set_time_miss_done(miss, now.date()):
                    continue
            elif miss.chore_id in chores:
                if self._mandatory_done(chores[miss.chore_id], miss.child_id, now.date()):
                    continue
            elif self._child_completed_today(miss.chore_id, miss.child_id, now.date()):
                continue
            created = parse_datetime(miss.created_at)
            if created is None:
                continue
            elapsed_min = (now - created).total_seconds() / 60.0
            target = 1
            if elapsed_min >= reminder_minutes:
                target = 2
            if elapsed_min >= parent_minutes:
                target = 3
            if target == 3 and self.notifications.child_is_away(miss.child_id):
                # Presence-aware (#926): no parent alert about a child who is
                # out. Hold at stage 2; the ladder resumes once they're home.
                target = 2
            if target <= miss.escalation_stage:
                continue

            chore = chores.get(miss.chore_id)
            child = children.get(miss.child_id)
            ctx = {
                "child_id": miss.child_id,
                "child_name": getattr(child, "name", ""),
                "chore_name": set_time_label(chore, getattr(miss, "time_id", ""))
                if chore
                else notify_strings.text(self.hass, "fallback_chore"),
            }
            for stage in range(miss.escalation_stage + 1, target + 1):
                if stage in (1, 2):
                    await self.notifications.fire(
                        NOTIF_TYPE_MANDATORY_REMINDER,
                        ctx,
                        only_recipients={f"child:{miss.child_id}"},
                    )
                elif stage == 3:
                    await self.notifications.fire(
                        NOTIF_TYPE_MANDATORY_PARENT_ALERT,
                        ctx,
                    )
            miss.escalation_stage = target
            self.storage.update_mandatory_miss(miss)
            advanced += 1

        if advanced:
            await self.storage.async_save()
        return advanced

    # ---- scheduling --------------------------------------------------------

    def _mandatory_period_end_times(self) -> list[tuple[int, int, str]]:
        """Distinct (hour, minute, period_id) from each period's end time."""
        out: list[tuple[int, int, str]] = []
        for p in self.get_time_periods():
            try:
                h, m = [int(x) for x in p["end"].split(":")]
            except (ValueError, KeyError):
                continue
            out.append((h, m, p["id"]))
        return out

    def arm_mandatory_schedules(self) -> None:
        """Register a callback at each period's end time + the escalation tick."""
        self._ensure_mandatory_state()
        self._unsub_mandatory = getattr(self, "_unsub_mandatory", [])
        for hour, minute, period_id in self._mandatory_period_end_times():
            unsub = async_track_time_change(
                self.hass,
                self._make_mandatory_period_cb(period_id),
                hour=hour,
                minute=minute,
                second=10,
            )
            self._unsub_mandatory.append(unsub)
        # Reminder escalation ladder (FEAT-6) — re-evaluate open misses on a tick.
        self._unsub_mandatory.append(
            async_track_time_interval(
                self.hass,
                self._escalation_tick,
                _ESCALATION_INTERVAL,
            )
        )

    @callback
    def _escalation_tick(self, now: datetime) -> None:
        # Set times close all through the day, so their misses are checked
        # on the same tick rather than at fixed period ends.
        self.hass.async_create_task(self._async_set_time_then_escalate(now))

    async def _async_set_time_then_escalate(self, now: datetime) -> None:
        await self.async_detect_set_time_misses(now)
        await self.async_detect_allowance_misses(now)
        await self.async_escalate_mandatory_misses(now)

    async def async_detect_allowance_misses(self, now: datetime) -> None:
        """Check chores whose claim allowance ran out since the last tick (#1326).

        The period-end callback skips a chore still inside its allowance, so
        this tick asks again once the allowance is over. Each chore and period
        is checked once a day, like a period end: a miss a parent postponed
        with no later period left is not raised again.
        """
        chores = [c for c in self.storage.get_chores() if self._period_chore_with_allowance(c)]
        if not chores:
            return
        local = dt_util.as_local(now)
        today = local.date()
        checked = getattr(self, "_mandatory_allowance_checked", None)
        if checked is None:
            checked = self._mandatory_allowance_checked = set()
        due: dict[str, set[str]] = {}
        for p in self.get_time_periods():
            for chore in chores:
                key = f"{chore.id}:{p['id']}:{today.isoformat()}"
                if key in checked:
                    continue
                if self.mandatory_deadline(chore, p["id"], today) <= local:
                    checked.add(key)
                    due.setdefault(p["id"], set()).add(chore.id)
        for period_id, ids in due.items():
            await self.async_detect_mandatory_misses(period_id, today, now, only_chores=ids)

    def _make_mandatory_period_cb(self, period_id: str):
        @callback
        def _cb(now: datetime) -> None:
            self.hass.async_create_task(self.async_detect_mandatory_misses(period_id, dt_util.now().date()))

        return _cb

    def disarm_mandatory_schedules(self) -> None:
        for unsub in getattr(self, "_unsub_mandatory", []):
            unsub()
        self._unsub_mandatory = []

    async def async_rearm_mandatory_schedules(self) -> None:
        """Re-arm after the time_periods setting changes."""
        self.disarm_mandatory_schedules()
        self.arm_mandatory_schedules()

    async def async_catchup_mandatory_misses(self) -> None:
        """On startup, detect misses for any period that already ended today.

        The period-end callbacks only fire going forward, so a restart after a
        boundary would otherwise miss that period for the rest of the day. The
        detector's existing-item guard keeps this idempotent.
        """
        now = dt_util.now()
        today = now.date()
        cur = now.time()
        for hour, minute, period_id in self._mandatory_period_end_times():
            if dt_time(hour, minute) <= cur:
                await self.async_detect_mandatory_misses(period_id, today)
        await self.async_detect_set_time_misses(now)
        # Choice sets (#1259): yesterday's, if HA was off at midnight.
        await self.async_catchup_choice_set_misses()

    async def async_detect_anytime_mandatory_misses(self) -> None:
        """Midnight: raise misses for incomplete mandatory 'anytime' chores for the
        day that just ended, then prune the postpone override map (new day starts clean)."""
        self._ensure_mandatory_state()
        yesterday = (dt_util.now() - timedelta(days=1)).date()
        await self.async_detect_mandatory_misses("anytime", yesterday)
        # A claim allowance that ran to midnight (#1326): today's tick never
        # saw it end. Only those chores — a full re-run would raise again a
        # miss a parent postponed with no later period left.
        end_of_day = dt_util.as_local(dt_util.now()).replace(hour=0, minute=0, second=0, microsecond=0)
        grace = [c for c in self.storage.get_chores() if self._period_chore_with_allowance(c)]
        for p in self.get_time_periods() if grace else []:
            ids = {c.id for c in grace if self.mandatory_deadline(c, p["id"], yesterday) >= end_of_day}
            if ids:
                await self.async_detect_mandatory_misses(p["id"], yesterday, only_chores=ids)
        # A set time that closed in the last minutes of yesterday.
        await self.async_detect_set_time_misses(day=yesterday)
        # Choice sets (#1259) are owed by the end of the day, like "anytime".
        await self.async_detect_choice_set_misses(yesterday)
        self.mandatory_postpone = {}
        self._mandatory_allowance_checked = set()

    # ---- maintenance -------------------------------------------------------

    async def async_prune_orphan_misses(self) -> int:
        """Drop misses whose chore is gone, disabled, or no longer mandatory.

        A postponed copy (#1427) is always disabled once its day is over, so
        its miss stays for a parent to review.
        """
        chores = {c.id: c for c in self.storage.get_chores()}
        removed = 0
        for m in self.storage.get_mandatory_misses():
            if getattr(m, "set_id", ""):
                continue  # choice sets: async_prune_orphan_choice_set_misses
            chore = chores.get(m.chore_id)
            if (
                chore is None
                or not getattr(chore, "mandatory", False)
                or not (getattr(chore, "enabled", True) or is_postponed_copy(chore))
            ):
                self.storage.remove_mandatory_miss(m.id)
                removed += 1
        removed += await self.async_prune_orphan_choice_set_misses()
        if removed:
            await self.storage.async_save()
            await self.async_refresh()
        return removed

    def mandatory_misses_state(self) -> list[dict]:
        """Misses enriched with chore/child display names for the UI."""
        chores = {c.id: c for c in self.storage.get_chores()}
        children = {c.id: c for c in self.storage.get_children()}
        out = []
        sets = {c.id: c for c in self.storage.get_choice_sets()}
        # A renamed time period; the built-in ones are translated by the card.
        period_labels = {p["id"]: p["label"] for p in self.get_time_periods() if p.get("label")}
        for m in self.storage.get_mandatory_misses():
            d = m.to_dict()
            if getattr(m, "set_id", ""):
                # A choice set (#1259): its name stands in for the chore's,
                # with how far the child got that day.
                cs = sets.get(m.set_id)
                d["chore_name"] = cs.name if cs else ""
                d["set_name"] = d["chore_name"]
                if cs:
                    try:
                        st = self.choice_set_status(cs, m.child_id, date.fromisoformat(m.due_date))
                        d["set_done"], d["set_min"] = st["done"], st["min"]
                    except ValueError:
                        pass
                d["child_name"] = getattr(children.get(m.child_id), "name", "")
                out.append(d)
                continue
            chore = chores.get(m.chore_id)
            d["chore_name"] = set_time_label(chore, getattr(m, "time_id", "")) if chore else ""
            d["child_name"] = getattr(children.get(m.child_id), "name", "")
            # Context a parent needs to judge the miss (#1271). Only added when
            # it applies: the sensor attributes are size-capped.
            label = period_labels.get(m.period_id, "")
            if label:
                d["period_name"] = label
            target = int(getattr(chore, "weekly_target", 0) or 0) if chore else 0
            if target > 0:
                try:
                    day = date.fromisoformat(m.due_date)
                except ValueError:
                    day = None
                if day is not None:
                    d["weekly_target"] = target
                    d["weekly_done"] = self.weekly_completion_count(chore.id, m.child_id, day)
            out.append(d)
        return out
