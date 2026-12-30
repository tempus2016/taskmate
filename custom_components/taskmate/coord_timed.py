"""Timed task operations mixin for TaskMateCoordinator."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import TYPE_CHECKING

from homeassistant.util import dt as dt_util

from .chore_undo import undo_window_seconds
from .errors import TaskMateError
from .models import ChoreCompletion, TimedSession

if TYPE_CHECKING:
    pass

_LOGGER = logging.getLogger(__name__)

# A session stopped sooner than this was never a go at the chore.
TIMED_MIN_SESSION_SECONDS = 60


class TimedMixin:
    """Mixin providing timed task start/pause/stop and session management."""

    async def async_start_timed_task(self, chore_id: str, child_id: str) -> None:
        """Start or resume a timed task session."""
        chore = self.get_chore(chore_id)
        if not chore:
            raise TaskMateError("chore_not_found", chore_id=chore_id)
        if chore.task_type != "timed":
            raise TaskMateError("timed_not_timed", name=chore.name)

        child = self.get_child(child_id)
        if not child:
            raise TaskMateError("child_not_found", child_id=child_id)

        now = dt_util.now()
        today = dt_util.as_local(now).date().isoformat()
        cap_seconds = chore.timed_max_daily_minutes * 60 if chore.timed_max_daily_minutes > 0 else 0

        existing = self.storage.get_active_timed_session(chore_id, child_id)
        if existing and existing.state == "running":
            raise TaskMateError("timed_already_running")

        # Seconds already credited today survive a stop (which removes the live
        # session); count them so the cap is a true daily budget rather than a
        # per-session one that resets on every stop.
        credited_today = self._timed_seconds_credited_today(chore_id, child_id)

        if existing and existing.state == "paused":
            if cap_seconds and (credited_today + existing.total_seconds_today) >= cap_seconds:
                raise TaskMateError("timed_daily_cap", minutes=chore.timed_max_daily_minutes)
            existing.state = "running"
            existing.segments.append({"start": now.isoformat(), "end": None})
            self.storage.save_timed_session(existing)
        else:
            # Fresh start: enforce the same assignment/enabled/schedule
            # eligibility the child card uses, so a disabled, off-day, or
            # not-yours timed chore can't be farmed via a crafted start call.
            if not self._timed_start_allowed(chore, child_id):
                raise TaskMateError("timed_not_available", name=chore.name, child=child.name)
            # A prerequisite not done yet (#771): completing the chore is refused
            # until then, so starting its timer is too — otherwise the session
            # runs on a row the card hides under dependency_mode: hide.
            unmet = self.unmet_dependencies(chore, child_id)
            if unmet:
                names = ", ".join((self.get_chore(d).name if self.get_chore(d) else d) for d in unmet)
                raise TaskMateError("timed_start_dependency", chore=chore.name, chores=names)
            if cap_seconds and credited_today >= cap_seconds:
                raise TaskMateError("timed_daily_cap", minutes=chore.timed_max_daily_minutes)
            session = TimedSession(
                chore_id=chore_id,
                child_id=child_id,
                state="running",
                segments=[{"start": now.isoformat(), "end": None}],
                total_seconds_today=0,
                session_date=today,
            )
            self.storage.save_timed_session(session)

        await self.storage.async_save()
        await self.async_refresh()

    async def async_pause_timed_task(self, chore_id: str, child_id: str) -> None:
        """Pause a running timed task session."""
        session = self.storage.get_active_timed_session(chore_id, child_id)
        if not session or session.state != "running":
            raise TaskMateError("timed_no_running")

        now = dt_util.now()
        if session.segments and session.segments[-1].get("end") is None:
            session.segments[-1]["end"] = now.isoformat()

        session.total_seconds_today = self._calc_session_seconds(session)
        session.state = "paused"
        self.storage.save_timed_session(session)
        await self.storage.async_save()
        await self.async_refresh()

    async def async_stop_timed_task(self, chore_id: str, child_id: str, *, refresh: bool = True) -> None:
        """Stop a timed task session and create a completion.

        ``refresh=False`` is for callers already inside the coordinator's
        refresh (the cap auto-stop in _async_update_data): refreshing from
        there re-enters the refresh debouncer, which raises (#771), and the
        running update picks the change up anyway.
        """
        session = self.storage.get_active_timed_session(chore_id, child_id)
        if not session:
            raise TaskMateError("timed_no_active")

        chore = self.get_chore(chore_id)
        if not chore:
            raise TaskMateError("chore_not_found", chore_id=chore_id)

        child = self.get_child(child_id)
        if not child:
            raise TaskMateError("child_not_found", child_id=child_id)

        now = dt_util.now()

        # Close running segment
        if session.state == "running" and session.segments and session.segments[-1].get("end") is None:
            session.segments[-1]["end"] = now.isoformat()

        total_seconds = self._calc_session_seconds(session)

        # Clamp to the remaining daily budget (cap minus what was already
        # credited today), so repeated start/stop cycles can't exceed the cap.
        if chore.timed_max_daily_minutes > 0:
            remaining = max(
                0, chore.timed_max_daily_minutes * 60 - self._timed_seconds_credited_today(chore_id, child_id)
            )
            total_seconds = min(total_seconds, remaining)

        # Barely started, or another go today that never reached a full step:
        # the timer just closes. Counting it would log a finished chore for no work.
        if self._timed_session_too_short(chore, child_id, total_seconds):
            self.storage.remove_timed_session(session.id)
            await self.storage.async_save()
            if refresh:
                await self.async_refresh()
            return

        # Calculate points. Guard against a mis-configured zero rate, which
        # would otherwise raise ZeroDivisionError and wedge the session.
        rate_seconds = chore.timed_rate_minutes * 60
        pts = (total_seconds // rate_seconds) * chore.timed_rate_points if rate_seconds > 0 else 0

        # A grown-up's own session never waits for approval (#1061).
        needs_approval = self.chore_needs_approval(chore, child) and not child.is_adult
        # A chore the child can't do right now (a prerequisite added after the
        # timer started, a cooldown, a rota or vacation change…) isn't paid out
        # automatically: completing it would be refused, so the time goes to a
        # parent to approve instead of being lost or paid unchecked (#771).
        if not self._is_chore_completable_by_child(chore, child_id):
            needs_approval = True
        completion = ChoreCompletion(
            chore_id=chore_id,
            child_id=child_id,
            completed_at=now,
            approved=not needs_approval,
            points_awarded=pts if not needs_approval else 0,
            submitted_points=pts,
            timed_duration_seconds=total_seconds,
            # The child's own stopped session: theirs to undo in the window (#918).
            child_undo_allowed=undo_window_seconds(self.storage) > 0,
        )
        self.training_on_submitted(chore, child, completion)

        # Record first, pay second. Awarding can suspend (a level-up or a
        # milestone sends a notification), and a second stop arriving in that
        # gap would still find the live session and pay the same minutes
        # again. With the session gone and the completion stored before the
        # award, the second stop finds nothing to stop.
        if not needs_approval:
            completion.approved = True
            completion.approved_at = dt_util.now()
        self.storage.add_completion(completion)
        self.storage.set_last_completed(chore_id, child_id, now.isoformat())
        self.storage.remove_timed_session(session.id)

        if not needs_approval:
            completion.points_awarded = await self._award_points(child, pts)
            self._loan_repay_from_completion(child, completion, chore)
            self.storage.update_completion(completion)
            self.skills_on_approved(completion)

        await self.storage.async_save()

        if needs_approval:
            await self._async_notify_pending_approval(
                child.name,
                chore.name,
                pts,
                completion_id=completion.id,
            )

        if refresh:
            await self.async_refresh()

    def _timed_start_allowed(self, chore, child_id: str) -> bool:
        """Assignment/enabled/schedule eligibility for starting a timed task.

        A lightweight, self-contained gate (no live-state lookups): the chore
        must be enabled, not per-child disabled, assigned to this child if it
        has an assignee list, and — for a specific_days schedule — due today.
        """
        if not getattr(chore, "enabled", True):
            return False
        if child_id in (getattr(chore, "disabled_for", []) or []):
            return False
        assigned = getattr(chore, "assigned_to", []) or []
        if assigned and child_id not in assigned:
            return False
        # Calendar moves/removals (#977) outrank the weekday list for today.
        today = dt_util.as_local(dt_util.now()).date()
        override = self.occurrence_override(chore, today)
        if override is False:
            return False
        if getattr(chore, "schedule_mode", "specific_days") == "specific_days":
            due_days = getattr(chore, "due_days", []) or []
            if due_days:
                dow = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")[today.weekday()]
                if dow not in due_days and override is not True:
                    return False
        return True

    def _timed_session_too_short(self, chore, child_id: str, total_seconds: int) -> bool:
        """Whether a stopped session is too short to count as doing the chore.

        The first one of the day counts from a minute. After that a session
        has to reach a full step of the rate, since it adds nothing otherwise.
        """
        if total_seconds < TIMED_MIN_SESSION_SECONDS:
            return True
        rate_seconds = chore.timed_rate_minutes * 60
        return total_seconds < rate_seconds and self._timed_seconds_credited_today(chore.id, child_id) > 0

    def _timed_seconds_credited_today(self, chore_id: str, child_id: str) -> int:
        """Seconds already credited today for this timed chore + child.

        Sums ``timed_duration_seconds`` across today's completions (approved or
        pending). Stop removes the live session, so the daily cap is enforced
        against these persisted completions instead of a session that vanishes.
        """
        today = dt_util.as_local(dt_util.now()).date()
        total = 0
        for c in self.storage.get_completions():
            if c.chore_id != chore_id or c.child_id != child_id:
                continue
            if getattr(c, "bonus_subtask_id", ""):
                continue
            secs = getattr(c, "timed_duration_seconds", 0) or 0
            if secs <= 0:
                continue
            try:
                if dt_util.as_local(c.completed_at).date() == today:
                    total += int(secs)
            except (AttributeError, TypeError, ValueError):
                continue
        return total

    def _calc_session_seconds(self, session: TimedSession) -> int:
        """Calculate total elapsed seconds from session segments."""
        total = 0
        for seg in session.segments:
            start_str = seg.get("start")
            end_str = seg.get("end")
            if not start_str:
                continue
            try:
                start_dt = datetime.fromisoformat(start_str)
                end_dt = datetime.fromisoformat(end_str) if end_str else dt_util.now()
                diff = (end_dt - start_dt).total_seconds()
                if diff > 0:
                    total += int(diff)
            except (ValueError, TypeError):
                continue
        return total

    async def _async_stop_stale_timed_sessions(self, refresh: bool = True) -> None:
        """Auto-stop any timed sessions from a previous day (midnight cleanup)."""
        today = dt_util.as_local(dt_util.now()).date().isoformat()
        sessions = self.storage.get_timed_sessions()
        stale = [s for s in sessions if s.session_date != today and s.state in ("running", "paused")]

        for session in stale:
            chore = self.get_chore(session.chore_id)
            child = self.get_child(session.child_id)
            if not chore or not child:
                self.storage.remove_timed_session(session.id)
                continue

            # Close any open segment at midnight (tz-aware so it can be
            # subtracted from the tz-aware segment start)
            if session.segments and session.segments[-1].get("end") is None:
                midnight = dt_util.start_of_local_day()
                session.segments[-1]["end"] = midnight.isoformat()

            total_seconds = self._calc_session_seconds(session)
            if chore.timed_max_daily_minutes > 0:
                total_seconds = min(total_seconds, chore.timed_max_daily_minutes * 60)

            rate_seconds = chore.timed_rate_minutes * 60
            pts = (total_seconds // rate_seconds) * chore.timed_rate_points if rate_seconds > 0 else 0

            needs_approval = self.chore_needs_approval(chore, child) and not child.is_adult
            if total_seconds > 0:
                completion = ChoreCompletion(
                    chore_id=session.chore_id,
                    child_id=session.child_id,
                    completed_at=dt_util.now(),
                    approved=not needs_approval,
                    points_awarded=pts if not needs_approval else 0,
                    submitted_points=pts,
                    timed_duration_seconds=total_seconds,
                )
                self.training_on_submitted(chore, child, completion)
                if not needs_approval:
                    total_awarded = await self._award_points(child, pts)
                    completion.approved = True
                    completion.approved_at = dt_util.now()
                    completion.points_awarded = total_awarded
                    self._loan_repay_from_completion(child, completion, chore)
                self.storage.add_completion(completion)
                if completion.approved:
                    self.skills_on_approved(completion)

            self.storage.remove_timed_session(session.id)

        if stale:
            await self.storage.async_save()
            if refresh:
                await self.async_refresh()

    async def _async_auto_stop_capped_sessions(self) -> None:
        """Check running sessions against daily cap and auto-stop if exceeded."""
        sessions = self.storage.get_timed_sessions()
        for session in sessions:
            if session.state != "running":
                continue
            chore = self.get_chore(session.chore_id)
            if not chore or chore.timed_max_daily_minutes <= 0:
                continue
            elapsed = self._calc_session_seconds(session)
            if elapsed >= chore.timed_max_daily_minutes * 60:
                # Called from _async_update_data: no nested refresh (#771).
                await self.async_stop_timed_task(session.chore_id, session.child_id, refresh=False)
