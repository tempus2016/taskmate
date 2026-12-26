"""Tests for the core business logic in TaskMateCoordinator.

We test pure logic methods (streak tracking, milestone bonuses, perfect week,
prune history, recurrence availability) by constructing a coordinator with a
fully mocked storage layer, avoiding any real Home Assistant dependencies.
"""

from __future__ import annotations

import asyncio
import datetime as dt
from datetime import date, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.taskmate.coordinator import TaskMateCoordinator
from custom_components.taskmate.models import Child, Chore, ChoreCompletion

UTC = timezone.utc


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _date(year: int, month: int, day: int) -> dt.datetime:
    return dt.datetime(year, month, day, 12, 0, 0, tzinfo=UTC)


def _make_child(
    *,
    points: int = 0,
    current_streak: int = 0,
    best_streak: int = 0,
    last_completion_date: str | None = None,
    streak_paused: bool = False,
    streak_milestones_achieved: list | None = None,
    awarded_perfect_weeks: list | None = None,
) -> Child:
    return Child(
        name="Test Child",
        points=points,
        total_points_earned=points,
        current_streak=current_streak,
        best_streak=best_streak,
        last_completion_date=last_completion_date,
        streak_paused=streak_paused,
        streak_milestones_achieved=streak_milestones_achieved or [],
        awarded_perfect_weeks=awarded_perfect_weeks or [],
    )


def _make_coord(
    *,
    settings: dict | None = None,
    children: list | None = None,
    completions: list | None = None,
) -> TaskMateCoordinator:
    """Build a coordinator with mocked storage for unit testing."""
    coord = object.__new__(TaskMateCoordinator)
    coord.hass = MagicMock()
    coord.data = {}
    coord._unsub_midnight = None
    coord._unsub_prune = None

    _settings = settings or {}
    _children = children or []
    _completions = completions or []

    _by_id = {c.id: c for c in _children}

    storage = MagicMock()
    storage.get_setting = MagicMock(side_effect=lambda k, d="": _settings.get(k, d))
    storage.get_children = MagicMock(return_value=_children)
    storage.get_child = MagicMock(side_effect=lambda cid: _by_id.get(cid))
    storage.get_completions = MagicMock(return_value=_completions)
    storage.update_child = MagicMock()
    storage.add_points_transaction = MagicMock()
    storage.append_career_score_snapshot = MagicMock()
    storage.async_save = AsyncMock()
    # Provide a real _data dict for testing
    storage._data = {"completions": [c.to_dict() for c in _completions]}
    # Wire up replace_completions to update _data like the real implementation
    storage.replace_completions = MagicMock(
        side_effect=lambda comps: storage._data.__setitem__("completions", [c.to_dict() for c in comps])
    )

    coord.storage = storage
    coord.async_refresh = AsyncMock()
    return coord


def run(coro):
    """Run a coroutine synchronously."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


# ---------------------------------------------------------------------------
# parse_milestone_setting
# ---------------------------------------------------------------------------


class TestParseMilestoneSetting:
    def test_empty_string_returns_empty_dict(self):
        result = TaskMateCoordinator.parse_milestone_setting("")
        assert result == {}

    def test_whitespace_only_returns_empty_dict(self):
        result = TaskMateCoordinator.parse_milestone_setting("   ")
        assert result == {}

    def test_valid_single_milestone(self):
        result = TaskMateCoordinator.parse_milestone_setting("7:10")
        assert result == {7: 10}

    def test_valid_multiple_milestones(self):
        result = TaskMateCoordinator.parse_milestone_setting("3:5, 7:10, 14:20")
        assert result == {3: 5, 7: 10, 14: 20}

    def test_whitespace_around_values_handled(self):
        result = TaskMateCoordinator.parse_milestone_setting(" 7 : 10 ")
        assert result == {7: 10}

    def test_missing_colon_raises_value_error(self):
        with pytest.raises(ValueError, match="Invalid format"):
            TaskMateCoordinator.parse_milestone_setting("7-10")

    def test_non_integer_days_raises_value_error(self):
        with pytest.raises(ValueError):
            TaskMateCoordinator.parse_milestone_setting("week:10")

    def test_non_integer_points_raises_value_error(self):
        with pytest.raises(ValueError):
            TaskMateCoordinator.parse_milestone_setting("7:lots")

    def test_days_zero_raises_value_error(self):
        with pytest.raises(ValueError, match="at least 1"):
            TaskMateCoordinator.parse_milestone_setting("0:10")

    def test_points_zero_raises_value_error(self):
        with pytest.raises(ValueError, match="at least 1"):
            TaskMateCoordinator.parse_milestone_setting("7:0")

    def test_duplicate_days_raises_value_error(self):
        with pytest.raises(ValueError, match="Duplicate"):
            TaskMateCoordinator.parse_milestone_setting("7:10, 7:20")


# ---------------------------------------------------------------------------
# _award_points — streak tracking
# ---------------------------------------------------------------------------


class TestAwardPointsStreakTracking:
    """dt_util.now() is patched to control the 'current date' seen by _award_points."""

    def _run_award(self, coord, child, points, now_dt, completion_date=None):
        import custom_components.taskmate.coordinator as _mod

        with patch.object(_mod.dt_util, "now", return_value=now_dt):
            run(coord._award_points(child, points, completion_date=completion_date))

    def test_first_completion_sets_streak_to_one(self):
        coord = _make_coord()
        child = _make_child()
        now = _date(2024, 3, 20)
        self._run_award(coord, child, 10, now)
        assert child.current_streak == 1
        assert child.last_completion_date == "2024-03-20"

    def test_completing_same_day_does_not_change_streak(self):
        coord = _make_coord()
        child = _make_child(current_streak=3, last_completion_date="2024-03-20")
        now = _date(2024, 3, 20)
        self._run_award(coord, child, 10, now)
        assert child.current_streak == 3  # unchanged

    def test_consecutive_day_increments_streak(self):
        coord = _make_coord()
        child = _make_child(current_streak=4, last_completion_date="2024-03-19")
        now = _date(2024, 3, 20)
        self._run_award(coord, child, 10, now)
        assert child.current_streak == 5

    def test_missed_day_in_reset_mode_resets_streak(self):
        coord = _make_coord(settings={"streak_reset_mode": "reset"})
        child = _make_child(current_streak=10, last_completion_date="2024-03-17")
        now = _date(2024, 3, 20)  # skipped the 18th and 19th
        self._run_award(coord, child, 10, now)
        assert child.current_streak == 1  # reset then incremented to 1

    def test_missed_day_in_pause_mode_resumes_streak(self):
        coord = _make_coord(settings={"streak_reset_mode": "pause"})
        child = _make_child(
            current_streak=10,
            last_completion_date="2024-03-17",
            streak_paused=True,
        )
        now = _date(2024, 3, 20)
        self._run_award(coord, child, 10, now)
        # Streak resumes and counts today's completion (10 -> 11); the missed
        # days are paused over, not reset (ERR-3).
        assert child.current_streak == 11
        assert child.streak_paused is False

    def test_late_award_leaves_the_streak_alone_in_reset_mode(self):
        # #1419: a parent approves yesterday's chore after today already counted.
        coord = _make_coord(settings={"streak_reset_mode": "reset"})
        child = _make_child(current_streak=2, best_streak=2, last_completion_date="2024-03-20")
        self._run_award(coord, child, 10, _date(2024, 3, 20), completion_date=date(2024, 3, 19))
        assert child.current_streak == 2
        assert child.best_streak == 2
        assert child.last_completion_date == "2024-03-20"
        assert child.points == 10
        assert child.total_chores_completed == 1
        fired = [c.args[0] for c in coord.hass.bus.async_fire.call_args_list]
        assert "taskmate_streak_updated" not in fired

    def test_late_award_leaves_the_streak_alone_in_pause_mode(self):
        coord = _make_coord(settings={"streak_reset_mode": "pause"})
        child = _make_child(current_streak=2, last_completion_date="2024-03-20", streak_paused=True)
        self._run_award(coord, child, 10, _date(2024, 3, 20), completion_date=date(2024, 3, 19))
        assert child.current_streak == 2
        assert child.last_completion_date == "2024-03-20"
        assert child.streak_paused is True

    def test_late_award_does_not_repay_milestones(self):
        coord = _make_coord(settings={"streak_milestones_enabled": "true", "streak_milestones": "1:5, 3:5, 7:10"})
        child = _make_child(current_streak=4, last_completion_date="2024-03-20", streak_milestones_achieved=[1, 3])
        self._run_award(coord, child, 10, _date(2024, 3, 20), completion_date=date(2024, 3, 19))
        assert child.streak_milestones_achieved == [1, 3]
        assert child.points == 10
        coord.storage.add_points_transaction.assert_not_called()

    def test_approving_yesterday_still_extends_a_streak_from_the_day_before(self):
        coord = _make_coord()
        child = _make_child(current_streak=4, last_completion_date="2024-03-18")
        self._run_award(coord, child, 10, _date(2024, 3, 20), completion_date=date(2024, 3, 19))
        assert child.current_streak == 5
        assert child.last_completion_date == "2024-03-19"

    def test_best_streak_updates_when_current_exceeds_it(self):
        coord = _make_coord()
        child = _make_child(current_streak=4, best_streak=4, last_completion_date="2024-03-19")
        now = _date(2024, 3, 20)
        self._run_award(coord, child, 10, now)
        assert child.current_streak == 5
        assert child.best_streak == 5

    def test_best_streak_not_reduced(self):
        coord = _make_coord()
        # streak reset from 10 to 1 — best_streak should stay 10
        child = _make_child(current_streak=10, best_streak=10, last_completion_date="2024-03-15")
        now = _date(2024, 3, 20)
        self._run_award(coord, child, 10, now)
        assert child.current_streak == 1
        assert child.best_streak == 10

    def test_points_awarded_to_child(self):
        coord = _make_coord()
        child = _make_child(points=50)
        now = _date(2024, 3, 20)
        self._run_award(coord, child, 10, now)
        assert child.points >= 60  # at least base points added

    def test_total_chores_completed_incremented(self):
        coord = _make_coord()
        child = _make_child()
        now = _date(2024, 3, 20)
        self._run_award(coord, child, 10, now)
        assert child.total_chores_completed == 1


# ---------------------------------------------------------------------------
# _award_points — weekend multiplier
# ---------------------------------------------------------------------------


class TestAwardPointsWeekendMultiplier:
    def _run_award(self, coord, child, points, now_dt, completion_date=None):
        import custom_components.taskmate.coordinator as _mod

        with patch.object(_mod.dt_util, "now", return_value=now_dt):
            run(coord._award_points(child, points, completion_date=completion_date))

    def test_weekday_no_bonus(self):
        # Wednesday 2024-03-20
        coord = _make_coord(settings={"weekend_multiplier": "2.0"})
        child = _make_child(points=0)
        now = _date(2024, 3, 20)  # Wednesday
        self._run_award(coord, child, 10, now)
        assert child.points == 10  # no bonus

    def test_saturday_applies_multiplier(self):
        # Saturday 2024-03-23
        coord = _make_coord(settings={"weekend_multiplier": "2.0"})
        child = _make_child(points=0)
        now = _date(2024, 3, 23)  # Saturday
        self._run_award(coord, child, 10, now, completion_date=date(2024, 3, 23))
        # 10 base + 10 bonus (2x multiplier means +100% = +10 extra)
        assert child.points == 20

    def test_sunday_applies_multiplier(self):
        coord = _make_coord(settings={"weekend_multiplier": "2.0"})
        child = _make_child(points=0)
        now = _date(2024, 3, 24)  # Sunday
        self._run_award(coord, child, 10, now, completion_date=date(2024, 3, 24))
        assert child.points == 20

    def test_multiplier_one_no_bonus(self):
        coord = _make_coord(settings={"weekend_multiplier": "1.0"})
        child = _make_child(points=0)
        now = _date(2024, 3, 23)  # Saturday
        self._run_award(coord, child, 10, now, completion_date=date(2024, 3, 23))
        assert child.points == 10  # multiplier=1 means no extra bonus


# ---------------------------------------------------------------------------
# _award_points — streak milestone bonuses
# ---------------------------------------------------------------------------


class TestAwardPointsMilestoneBonuses:
    def _run_award(self, coord, child, points, now_dt):
        import custom_components.taskmate.coordinator as _mod

        with patch.object(_mod.dt_util, "now", return_value=now_dt):
            run(coord._award_points(child, points))

    def test_milestone_bonus_awarded_on_reaching_threshold(self):
        settings = {
            "streak_milestones_enabled": "true",
            "streak_milestones": "3:5, 7:10",
        }
        coord = _make_coord(settings=settings)
        # Streak is at 2, completing today puts it at 3
        child = _make_child(points=0, current_streak=2, last_completion_date="2024-03-19")
        now = _date(2024, 3, 20)
        self._run_award(coord, child, 10, now)
        # Should have received base 10 + milestone bonus 5 = 15
        assert child.points == 15
        assert 3 in child.streak_milestones_achieved

    def test_milestone_bonus_not_awarded_twice(self):
        settings = {
            "streak_milestones_enabled": "true",
            "streak_milestones": "3:5",
        }
        coord = _make_coord(settings=settings)
        # Streak is already 3, milestone already achieved
        child = _make_child(
            points=0,
            current_streak=3,
            last_completion_date="2024-03-19",
            streak_milestones_achieved=[3],
        )
        now = _date(2024, 3, 20)
        self._run_award(coord, child, 10, now)
        # Only base points, no milestone bonus
        assert child.points == 10

    def test_milestones_cleared_on_streak_reset(self):
        settings = {
            "streak_milestones_enabled": "true",
            "streak_milestones": "3:5, 7:10",
            "streak_reset_mode": "reset",
        }
        coord = _make_coord(settings=settings)
        child = _make_child(
            current_streak=7,
            best_streak=7,
            last_completion_date="2024-03-10",  # 10 days ago → missed
            streak_milestones_achieved=[3, 7],
        )
        now = _date(2024, 3, 20)
        self._run_award(coord, child, 10, now)
        # Streak reset, milestones cleared
        assert child.streak_milestones_achieved == []

    def test_milestones_disabled_no_bonus(self):
        settings = {
            "streak_milestones_enabled": "false",
            "streak_milestones": "3:5",
        }
        coord = _make_coord(settings=settings)
        child = _make_child(current_streak=2, last_completion_date="2024-03-19")
        now = _date(2024, 3, 20)
        self._run_award(coord, child, 10, now)
        assert child.points == 10


# ---------------------------------------------------------------------------
# _async_check_streaks
# ---------------------------------------------------------------------------


class TestCheckStreaks:
    def _run_check(self, coord, now_dt):
        import custom_components.taskmate.coordinator as _mod

        with patch.object(_mod.dt_util, "now", return_value=now_dt):
            run(coord._async_check_streaks())

    def test_no_completions_skipped(self):
        child = _make_child(current_streak=5, last_completion_date=None)
        coord = _make_coord(children=[child])
        now = _date(2024, 3, 20)
        self._run_check(coord, now)
        assert child.current_streak == 5  # untouched

    def test_completed_today_streak_unchanged(self):
        child = _make_child(current_streak=5, last_completion_date="2024-03-20")
        coord = _make_coord(children=[child])
        now = _date(2024, 3, 20)
        self._run_check(coord, now)
        assert child.current_streak == 5

    def test_completed_yesterday_streak_unchanged(self):
        child = _make_child(current_streak=5, last_completion_date="2024-03-19")
        coord = _make_coord(children=[child])
        now = _date(2024, 3, 20)
        self._run_check(coord, now)
        assert child.current_streak == 5

    def test_missed_day_reset_mode_clears_streak(self):
        child = _make_child(current_streak=8, last_completion_date="2024-03-15")
        coord = _make_coord(
            settings={"streak_reset_mode": "reset"},
            children=[child],
        )
        now = _date(2024, 3, 20)
        self._run_check(coord, now)
        assert child.current_streak == 0
        assert child.streak_paused is False

    def test_missed_day_pause_mode_sets_paused_flag(self):
        child = _make_child(current_streak=8, last_completion_date="2024-03-15")
        coord = _make_coord(
            settings={"streak_reset_mode": "pause"},
            children=[child],
        )
        now = _date(2024, 3, 20)
        self._run_check(coord, now)
        # Streak value preserved but flagged as paused
        assert child.current_streak == 8
        assert child.streak_paused is True

    def test_zero_streak_not_modified(self):
        child = _make_child(current_streak=0, last_completion_date="2024-03-10")
        coord = _make_coord(children=[child])
        now = _date(2024, 3, 20)
        self._run_check(coord, now)
        # current_streak was 0, nothing to reset
        coord.storage.update_child.assert_not_called()


# ---------------------------------------------------------------------------
# _async_check_perfect_week
# ---------------------------------------------------------------------------


class TestCheckPerfectWeek:
    def _make_completion(self, child_id: str, date_str: str) -> ChoreCompletion:
        return ChoreCompletion(
            chore_id="chore1",
            child_id=child_id,
            completed_at=dt.datetime.fromisoformat(f"{date_str}T12:00:00+00:00"),
            approved=True,
            points_awarded=10,
        )

    def _run_check(self, coord, now_dt):
        import custom_components.taskmate.coordinator as _mod

        with patch.object(_mod.dt_util, "now", return_value=now_dt):
            run(coord._async_check_perfect_week())

    def test_perfect_week_awards_bonus(self):
        # Today is Monday 2024-03-18; last week = Mon 2024-03-11 … Sun 2024-03-17
        child = _make_child(points=50)
        child.id = "kid1"
        last_week_dates = [
            "2024-03-11",
            "2024-03-12",
            "2024-03-13",
            "2024-03-14",
            "2024-03-15",
            "2024-03-16",
            "2024-03-17",
        ]
        completions = [self._make_completion("kid1", d) for d in last_week_dates]

        coord = _make_coord(
            settings={
                "perfect_week_enabled": "true",
                "perfect_week_bonus": "50",
            },
            children=[child],
            completions=completions,
        )
        now = _date(2024, 3, 18)  # Monday
        self._run_check(coord, now)

        assert child.points == 100  # 50 + 50 bonus
        assert "2024-03-11" in child.awarded_perfect_weeks

    def test_perfect_week_not_awarded_twice(self):
        child = _make_child(points=50, awarded_perfect_weeks=["2024-03-11"])
        child.id = "kid1"
        last_week_dates = [
            "2024-03-11",
            "2024-03-12",
            "2024-03-13",
            "2024-03-14",
            "2024-03-15",
            "2024-03-16",
            "2024-03-17",
        ]
        completions = [self._make_completion("kid1", d) for d in last_week_dates]

        coord = _make_coord(
            settings={"perfect_week_enabled": "true", "perfect_week_bonus": "50"},
            children=[child],
            completions=completions,
        )
        now = _date(2024, 3, 18)
        self._run_check(coord, now)
        assert child.points == 50  # no bonus awarded again

    def test_incomplete_week_no_bonus(self):
        child = _make_child(points=50)
        child.id = "kid1"
        # Missing Sunday 2024-03-17
        completions = [
            self._make_completion("kid1", d)
            for d in ["2024-03-11", "2024-03-12", "2024-03-13", "2024-03-14", "2024-03-15", "2024-03-16"]
        ]
        coord = _make_coord(
            settings={"perfect_week_enabled": "true", "perfect_week_bonus": "50"},
            children=[child],
            completions=completions,
        )
        now = _date(2024, 3, 18)
        self._run_check(coord, now)
        assert child.points == 50  # unchanged

    def test_feature_disabled_skips_check(self):
        child = _make_child(points=50)
        child.id = "kid1"
        last_week_dates = [
            "2024-03-11",
            "2024-03-12",
            "2024-03-13",
            "2024-03-14",
            "2024-03-15",
            "2024-03-16",
            "2024-03-17",
        ]
        completions = [self._make_completion("kid1", d) for d in last_week_dates]
        coord = _make_coord(
            settings={"perfect_week_enabled": "false"},
            children=[child],
            completions=completions,
        )
        now = _date(2024, 3, 18)
        self._run_check(coord, now)
        assert child.points == 50  # no change

    def test_not_monday_skips_check(self):
        child = _make_child(points=50)
        child.id = "kid1"
        coord = _make_coord(
            settings={"perfect_week_enabled": "true", "perfect_week_bonus": "50"},
            children=[child],
            completions=[],
        )
        now = _date(2024, 3, 20)  # Wednesday
        self._run_check(coord, now)
        assert child.points == 50


# ---------------------------------------------------------------------------
# async_prune_history
# ---------------------------------------------------------------------------


class TestPruneHistory:
    def _make_completion(self, *, approved: bool, days_old: int, now: dt.datetime) -> ChoreCompletion:
        completed_at = now - dt.timedelta(days=days_old)
        return ChoreCompletion(
            chore_id="chore1",
            child_id="child1",
            completed_at=completed_at,
            approved=approved,
            points_awarded=10 if approved else 0,
        )

    def test_old_approved_completions_pruned(self):
        now = dt.datetime(2024, 3, 20, 12, 0, 0, tzinfo=UTC)
        old_approved = self._make_completion(approved=True, days_old=100, now=now)
        recent_approved = self._make_completion(approved=True, days_old=30, now=now)

        coord = _make_coord(completions=[old_approved, recent_approved])

        import custom_components.taskmate.coordinator as _mod

        with patch.object(_mod.dt_util, "now", return_value=now):
            run(coord.async_prune_history(days=90))

        # The coordinator filters via storage._data; verify storage._data was set
        saved_data = coord.storage._data["completions"]
        ids_kept = {c["id"] for c in saved_data}
        assert old_approved.id not in ids_kept
        assert recent_approved.id in ids_kept

    def test_unapproved_completions_always_kept(self):
        now = dt.datetime(2024, 3, 20, 12, 0, 0, tzinfo=UTC)
        old_pending = self._make_completion(approved=False, days_old=200, now=now)
        coord = _make_coord(completions=[old_pending])

        import custom_components.taskmate.coordinator as _mod

        with patch.object(_mod.dt_util, "now", return_value=now):
            run(coord.async_prune_history(days=90))

        saved_data = coord.storage._data["completions"]
        ids_kept = {c["id"] for c in saved_data}
        assert old_pending.id in ids_kept

    def test_no_pruning_needed_storage_not_written(self):
        now = dt.datetime(2024, 3, 20, 12, 0, 0, tzinfo=UTC)
        recent = self._make_completion(approved=True, days_old=10, now=now)
        coord = _make_coord(completions=[recent])

        import custom_components.taskmate.coordinator as _mod

        with patch.object(_mod.dt_util, "now", return_value=now):
            run(coord.async_prune_history(days=90))

        coord.storage.async_save.assert_not_called()


# ---------------------------------------------------------------------------
# is_chore_available_for_child
# ---------------------------------------------------------------------------


class TestChoreAvailability:
    def _make_recurring_chore(
        self,
        recurrence: str = "weekly",
        recurrence_day: str = "",
        recurrence_start: str = "",
        first_occurrence_mode: str = "available_immediately",
    ) -> Chore:
        return Chore(
            name="Recurring chore",
            schedule_mode="recurring",
            recurrence=recurrence,
            recurrence_day=recurrence_day,
            recurrence_start=recurrence_start,
            first_occurrence_mode=first_occurrence_mode,
        )

    def _run(self, coord, chore, child_id, now_dt):
        import custom_components.taskmate.coordinator as _mod

        with patch.object(_mod.dt_util, "now", return_value=now_dt):
            return coord.is_chore_available_for_child(chore, child_id)

    def test_mode_a_always_available(self):
        coord = _make_coord()
        chore = Chore(name="Specific day chore", schedule_mode="specific_days")
        coord.storage.get_last_completed = MagicMock(return_value={})
        now = _date(2024, 3, 20)
        assert self._run(coord, chore, "kid1", now) is True

    def test_mode_b_never_completed_available_immediately(self):
        coord = _make_coord()
        coord.storage.get_last_completed = MagicMock(return_value={})
        chore = self._make_recurring_chore(first_occurrence_mode="available_immediately")
        now = _date(2024, 3, 20)
        assert self._run(coord, chore, "kid1", now) is True

    def test_mode_b_completed_within_window_not_available(self):
        coord = _make_coord()
        # Last completed 3 days ago, window is 7 days
        coord.storage.get_last_completed = MagicMock(return_value={"current": "2024-03-17T12:00:00+00:00"})
        chore = self._make_recurring_chore(recurrence="weekly")
        now = _date(2024, 3, 20)  # 3 days after last completion
        assert self._run(coord, chore, "kid1", now) is False

    def test_mode_b_completed_outside_window_available(self):
        coord = _make_coord()
        # Last completed 8 days ago, window is 7 days
        coord.storage.get_last_completed = MagicMock(return_value={"current": "2024-03-12T12:00:00+00:00"})
        chore = self._make_recurring_chore(recurrence="weekly")
        now = _date(2024, 3, 20)  # 8 days after
        assert self._run(coord, chore, "kid1", now) is True

    def test_mode_b_with_recurrence_day_wrong_day_not_available(self):
        coord = _make_coord()
        coord.storage.get_last_completed = MagicMock(
            return_value={"current": "2024-03-13T12:00:00+00:00"}  # 7 days ago
        )
        chore = self._make_recurring_chore(
            recurrence="weekly",
            recurrence_day="friday",  # only available on Fridays
        )
        # 2024-03-20 is a Wednesday — not the target day
        now = _date(2024, 3, 20)
        assert self._run(coord, chore, "kid1", now) is False

    def test_mode_b_with_recurrence_day_correct_day_available(self):
        coord = _make_coord()
        coord.storage.get_last_completed = MagicMock(
            return_value={"current": "2024-03-13T12:00:00+00:00"}  # 7 days ago
        )
        chore = self._make_recurring_chore(
            recurrence="weekly",
            recurrence_day="wednesday",  # 2024-03-20 is a Wednesday
        )
        now = _date(2024, 3, 20)
        assert self._run(coord, chore, "kid1", now) is True

    def test_every_2_days_recurrence(self):
        coord = _make_coord()
        # Last completed yesterday — not yet available (needs 2 days)
        coord.storage.get_last_completed = MagicMock(return_value={"current": "2024-03-19T12:00:00+00:00"})
        chore = self._make_recurring_chore(recurrence="every_2_days")
        now = _date(2024, 3, 20)  # only 1 day since last — not available yet
        assert self._run(coord, chore, "kid1", now) is False

    def test_visibility_entity_matches_state(self):
        coord = _make_coord()
        chore = Chore(
            name="Visibility chore",
            schedule_mode="specific_days",
            visibility_entity="binary_sensor.dishwasher_running",
            visibility_state="on",
        )
        coord.storage.get_last_completed = MagicMock(return_value={})
        # Mock entity state matching visibility_state
        coord.hass.states.get = MagicMock(return_value=MagicMock(state="on"))
        now = _date(2024, 3, 20)
        assert self._run(coord, chore, "kid1", now) is True

    def test_visibility_entity_does_not_match_state(self):
        coord = _make_coord()
        chore = Chore(
            name="Visibility chore",
            schedule_mode="specific_days",
            visibility_entity="binary_sensor.dishwasher_running",
            visibility_state="on",
        )
        coord.storage.get_last_completed = MagicMock(return_value={})
        # Mock entity state NOT matching visibility_state
        coord.hass.states.get = MagicMock(return_value=MagicMock(state="off"))
        now = _date(2024, 3, 20)
        assert self._run(coord, chore, "kid1", now) is False

    def test_visibility_entity_numeric_state(self):
        coord = _make_coord()
        chore = Chore(
            name="Visibility chore",
            schedule_mode="specific_days",
            visibility_entity="sensor.temperature",
            visibility_state="123",
        )
        coord.storage.get_last_completed = MagicMock(return_value={})
        # Mock entity state as numeric string
        coord.hass.states.get = MagicMock(return_value=MagicMock(state="123"))
        now = _date(2024, 3, 20)
        assert self._run(coord, chore, "kid1", now) is True

    def test_visibility_entity_missing_defaults_visible(self):
        coord = _make_coord()
        chore = Chore(
            name="Visibility chore",
            schedule_mode="specific_days",
            visibility_entity="binary_sensor.nonexistent",
            visibility_state="on",
        )
        coord.storage.get_last_completed = MagicMock(return_value={})
        # Mock entity doesn't exist (get returns None)
        coord.hass.states.get = MagicMock(return_value=None)
        now = _date(2024, 3, 20)
        # Should be available (defaults to visible if entity doesn't exist)
        assert self._run(coord, chore, "kid1", now) is True

    def test_visibility_entity_numeric_gte(self):
        coord = _make_coord()
        chore = Chore(
            name="Power chore", schedule_mode="specific_days", visibility_entity="sensor.power", visibility_state=">=10"
        )
        coord.storage.get_last_completed = MagicMock(return_value={})
        coord.hass.states.get = MagicMock(
            return_value=MagicMock(state="15")  # 15 >= 10
        )
        now = _date(2024, 3, 20)
        assert self._run(coord, chore, "kid1", now) is True

    def test_visibility_entity_numeric_gte_false(self):
        coord = _make_coord()
        chore = Chore(
            name="Power chore", schedule_mode="specific_days", visibility_entity="sensor.power", visibility_state=">=10"
        )
        coord.storage.get_last_completed = MagicMock(return_value={})
        coord.hass.states.get = MagicMock(
            return_value=MagicMock(state="0")  # 0 >= 10 is False
        )
        now = _date(2024, 3, 20)
        assert self._run(coord, chore, "kid1", now) is False

    def test_visibility_entity_numeric_lt(self):
        coord = _make_coord()
        chore = Chore(
            name="Temperature chore",
            schedule_mode="specific_days",
            visibility_entity="sensor.temperature",
            visibility_state="<20",
        )
        coord.storage.get_last_completed = MagicMock(return_value={})
        coord.hass.states.get = MagicMock(
            return_value=MagicMock(state="15")  # 15 < 20
        )
        now = _date(2024, 3, 20)
        assert self._run(coord, chore, "kid1", now) is True


# ---------------------------------------------------------------------------
# One-Shot Chore Tests
# ---------------------------------------------------------------------------


class TestOneShotChores:
    """Tests for one-shot (non-recurring) chore functionality."""

    def _run(self, coord, chore, child_id, now_dt):
        import custom_components.taskmate.coordinator as _mod

        with patch.object(_mod.dt_util, "now", return_value=now_dt):
            return coord.is_chore_available_for_child(chore, child_id)

    def _make_one_shot_chore(self, created_date: str = "2024-03-20", **kwargs) -> Chore:
        return Chore(
            name="One-shot chore",
            schedule_mode="one_shot",
            daily_limit=1,
            created_date=created_date,
            **kwargs,
        )

    def test_one_shot_available_on_creation_day(self):
        coord = _make_coord()
        coord.storage.get_last_completed = MagicMock(return_value={})
        chore = self._make_one_shot_chore(created_date="2024-03-20")
        now = _date(2024, 3, 20)  # Same day as created_date
        assert self._run(coord, chore, "kid1", now) is True

    def test_one_shot_not_available_next_day(self):
        coord = _make_coord()
        coord.storage.get_last_completed = MagicMock(return_value={})
        chore = self._make_one_shot_chore(created_date="2024-03-20")
        now = _date(2024, 3, 21)  # Day after created_date
        assert self._run(coord, chore, "kid1", now) is False

    def test_one_shot_disabled_for_child_not_available(self):
        coord = _make_coord()
        coord.storage.get_last_completed = MagicMock(return_value={})
        chore = self._make_one_shot_chore(disabled_for=["kid1"])
        now = _date(2024, 3, 20)
        assert self._run(coord, chore, "kid1", now) is False

    def test_one_shot_disabled_for_other_child_still_available(self):
        coord = _make_coord()
        coord.storage.get_last_completed = MagicMock(return_value={})
        chore = self._make_one_shot_chore(disabled_for=["kid1"])
        now = _date(2024, 3, 20)
        assert self._run(coord, chore, "kid2", now) is True

    def test_one_shot_globally_disabled_not_available(self):
        coord = _make_coord()
        coord.storage.get_last_completed = MagicMock(return_value={})
        chore = self._make_one_shot_chore(enabled=False)
        now = _date(2024, 3, 20)
        assert self._run(coord, chore, "kid1", now) is False

    def test_one_shot_no_created_date_always_available(self):
        """If created_date is empty, one-shot chore is available (backwards compat)."""
        coord = _make_coord()
        coord.storage.get_last_completed = MagicMock(return_value={})
        chore = self._make_one_shot_chore(created_date="")
        now = _date(2024, 3, 20)
        assert self._run(coord, chore, "kid1", now) is True

    def test_check_one_shot_fully_disabled_all_assigned(self):
        """When all assigned children are in disabled_for, chore becomes globally disabled."""
        kid1 = _make_child()
        kid1._id = "kid1"
        kid1.id = "kid1"
        kid2 = _make_child()
        kid2._id = "kid2"
        kid2.id = "kid2"
        coord = _make_coord(children=[kid1, kid2])
        chore = self._make_one_shot_chore(
            assigned_to=["kid1", "kid2"],
            disabled_for=["kid1", "kid2"],
        )
        coord._check_one_shot_fully_disabled(chore)
        assert chore.enabled is False

    def test_check_one_shot_partially_disabled(self):
        """When only some assigned children are in disabled_for, chore stays enabled."""
        kid1 = _make_child()
        kid1.id = "kid1"
        kid2 = _make_child()
        kid2.id = "kid2"
        coord = _make_coord(children=[kid1, kid2])
        chore = self._make_one_shot_chore(
            assigned_to=["kid1", "kid2"],
            disabled_for=["kid1"],
        )
        coord._check_one_shot_fully_disabled(chore)
        assert chore.enabled is True

    def test_check_one_shot_fully_disabled_all_children(self):
        """When assigned_to is empty (all children), check against all system children."""
        kid1 = _make_child()
        kid1.id = "kid1"
        kid2 = _make_child()
        kid2.id = "kid2"
        coord = _make_coord(children=[kid1, kid2])
        chore = self._make_one_shot_chore(
            assigned_to=[],
            disabled_for=["kid1", "kid2"],
        )
        coord._check_one_shot_fully_disabled(chore)
        assert chore.enabled is False

    def test_midnight_expiry(self):
        """Midnight callback should disable one-shot chores from previous days."""
        import custom_components.taskmate.coordinator as _mod

        chore = self._make_one_shot_chore(created_date="2024-03-19")  # Yesterday
        coord = _make_coord()
        coord.storage.get_chores = MagicMock(return_value=[chore])
        coord.storage.update_chore = MagicMock()
        coord.async_refresh = AsyncMock()

        now = _date(2024, 3, 20)  # Today
        with patch.object(_mod.dt_util, "now", return_value=now):
            run(coord._async_expire_one_shot_chores())

        assert chore.enabled is False
        coord.storage.update_chore.assert_called_once_with(chore)

    def test_midnight_expiry_skips_current_day(self):
        """Midnight callback should NOT disable one-shot chores created today."""
        import custom_components.taskmate.coordinator as _mod

        chore = self._make_one_shot_chore(created_date="2024-03-20")  # Today
        coord = _make_coord()
        coord.storage.get_chores = MagicMock(return_value=[chore])
        coord.storage.update_chore = MagicMock()
        coord.async_refresh = AsyncMock()

        now = _date(2024, 3, 20)
        with patch.object(_mod.dt_util, "now", return_value=now):
            run(coord._async_expire_one_shot_chores())

        assert chore.enabled is True
        coord.storage.update_chore.assert_not_called()

    def test_midnight_expiry_skips_already_disabled(self):
        """Midnight callback should skip already-disabled one-shot chores."""
        import custom_components.taskmate.coordinator as _mod

        chore = self._make_one_shot_chore(created_date="2024-03-18", enabled=False)
        coord = _make_coord()
        coord.storage.get_chores = MagicMock(return_value=[chore])
        coord.storage.update_chore = MagicMock()
        coord.async_refresh = AsyncMock()

        now = _date(2024, 3, 20)
        with patch.object(_mod.dt_util, "now", return_value=now):
            run(coord._async_expire_one_shot_chores())

        coord.storage.update_chore.assert_not_called()


# ---------------------------------------------------------------------------
# Career Score
# ---------------------------------------------------------------------------


class TestCareerScore:
    """Tests for career_score tracking across coordinator operations."""

    def test_add_points_increments_career_score(self):
        child = _make_child(points=50)
        child.career_score = 50
        coord = _make_coord(children=[child])
        coord.storage.get_child = MagicMock(return_value=child)

        import custom_components.taskmate.coordinator as _mod

        with patch.object(_mod.dt_util, "now", return_value=_date(2024, 3, 20)):
            run(coord.async_add_points(child.id, 10, reason="Bonus: Tidied room"))

        assert child.career_score == 60
        assert child.total_points_earned == 60
        coord.storage.append_career_score_snapshot.assert_called()

    def test_penalty_decrements_career_score(self):
        child = _make_child(points=100)
        child.career_score = 100
        child.total_penalties_received = 0
        coord = _make_coord(children=[child])
        coord.storage.get_child = MagicMock(return_value=child)

        import custom_components.taskmate.coordinator as _mod

        with patch.object(_mod.dt_util, "now", return_value=_date(2024, 3, 20)):
            run(coord.async_remove_points(child.id, 15, reason="Penalty: Not tidying"))

        assert child.total_penalties_received == 15
        assert child.career_score == 85  # 100 earned - 15 penalties
        coord.storage.append_career_score_snapshot.assert_called()

    def test_non_penalty_remove_does_not_affect_career_score(self):
        child = _make_child(points=100)
        child.career_score = 100
        child.total_penalties_received = 0
        coord = _make_coord(children=[child])
        coord.storage.get_child = MagicMock(return_value=child)

        import custom_components.taskmate.coordinator as _mod

        with patch.object(_mod.dt_util, "now", return_value=_date(2024, 3, 20)):
            run(coord.async_remove_points(child.id, 20, reason="Admin correction"))

        assert child.total_penalties_received == 0
        assert child.career_score == 100  # Unchanged
        coord.storage.append_career_score_snapshot.assert_not_called()

    def test_pool_allocation_does_not_affect_career_score(self):
        child = _make_child(points=100)
        child.career_score = 100
        child.total_penalties_received = 0
        coord = _make_coord(children=[child])
        coord.storage.get_child = MagicMock(return_value=child)

        import custom_components.taskmate.coordinator as _mod

        with patch.object(_mod.dt_util, "now", return_value=_date(2024, 3, 20)):
            run(coord.async_remove_points(child.id, 30, reason="Allocated to pool: Bike"))

        assert child.total_penalties_received == 0
        assert child.career_score == 100  # Unchanged

    def test_award_points_updates_career_score(self):
        child = _make_child(points=50, current_streak=1, last_completion_date="2024-03-19")
        child.career_score = 50
        child.total_penalties_received = 0
        coord = _make_coord(
            children=[child], settings={"weekend_multiplier": "1.0", "streak_milestones_enabled": "false"}
        )

        import custom_components.taskmate.coordinator as _mod

        with patch.object(_mod.dt_util, "now", return_value=_date(2024, 3, 20)):
            total = run(coord._award_points(child, 10))

        assert total == 10
        assert child.career_score == 60  # 50 + 10
        coord.storage.append_career_score_snapshot.assert_called_once()

    def test_award_points_with_milestone_bonus(self):
        child = _make_child(points=50, current_streak=6, last_completion_date="2024-03-19")
        child.career_score = 50
        child.total_penalties_received = 0
        coord = _make_coord(
            children=[child],
            settings={"weekend_multiplier": "1.0", "streak_milestones_enabled": "true", "streak_milestones": "7:10"},
        )

        import custom_components.taskmate.coordinator as _mod

        with patch.object(_mod.dt_util, "now", return_value=_date(2024, 3, 20)):
            run(coord._award_points(child, 5))

        # 5 base + 10 milestone bonus = 15 total earned on top of 50
        assert child.total_points_earned == 65
        assert child.career_score == 65
        coord.storage.append_career_score_snapshot.assert_called()


# ---------------------------------------------------------------------------
# _reverse_completion_awards — milestone bonus reversal (ERR-1)
# ---------------------------------------------------------------------------


class TestReverseCompletionMilestones:
    def test_reject_reverses_milestone_bonus(self):
        settings = {
            "streak_milestones_enabled": "true",
            "streak_milestones": "3:5, 7:10",
        }
        # Child crossed to streak 3 today: base 10 + milestone 5 = 15 points.
        child = _make_child(
            points=15,
            current_streak=3,
            last_completion_date="2024-03-20",
            streak_milestones_achieved=[3],
        )
        completion = ChoreCompletion(
            chore_id="chore1",
            child_id=child.id,
            completed_at=_date(2024, 3, 20),
            approved=True,
            points_awarded=10,
        )
        coord = _make_coord(settings=settings, children=[child], completions=[completion])
        coord._reverse_completion_awards(completion, [completion])
        # both the base (10) and the milestone bonus (5) are reversed
        assert child.points == 0
        assert child.total_points_earned == 0
        assert child.current_streak == 2
        assert child.streak_milestones_achieved == []

    def test_reject_keeps_milestone_when_streak_stays_above(self):
        settings = {"streak_milestones_enabled": "true", "streak_milestones": "3:5"}
        # Streak 5, milestone 3 achieved earlier; rejecting drops streak to 4,
        # still >= 3, so the milestone and its bonus must remain.
        child = _make_child(
            points=10,
            current_streak=5,
            last_completion_date="2024-03-20",
            streak_milestones_achieved=[3],
        )
        completion = ChoreCompletion(
            chore_id="chore1",
            child_id=child.id,
            completed_at=_date(2024, 3, 20),
            approved=True,
            points_awarded=10,
        )
        coord = _make_coord(settings=settings, children=[child], completions=[completion])
        coord._reverse_completion_awards(completion, [completion])
        assert child.current_streak == 4
        assert child.streak_milestones_achieved == [3]
        # only the base points were reversed; milestone bonus stays
        assert child.points == 0


# ---------------------------------------------------------------------------
# FEAT-7: negative-balance policy
# ---------------------------------------------------------------------------


class TestNegativeBalancePolicy:
    def test_remove_points_floors_at_zero_by_default(self):
        child = _make_child(points=5)
        coord = _make_coord(children=[child])
        run(coord.async_remove_points(child.id, 8, reason="Penalty: test"))
        assert child.points == 0

    def test_remove_points_allows_negative_when_enabled(self):
        child = _make_child(points=5)
        coord = _make_coord(settings={"allow_negative_balance": "true"}, children=[child])
        run(coord.async_remove_points(child.id, 8, reason="Penalty: test"))
        assert child.points == -3


# ---------------------------------------------------------------------------
# SEC-6: coordinator-layer guard against negative point arguments
# ---------------------------------------------------------------------------


class TestPointArgSignGuard:
    def test_add_points_rejects_negative(self):
        child = _make_child(points=10)
        coord = _make_coord(children=[child])
        with pytest.raises(ValueError):
            run(coord.async_add_points(child.id, -5))
        assert child.points == 10  # unchanged

    def test_remove_points_rejects_negative(self):
        child = _make_child(points=10)
        coord = _make_coord(children=[child])
        with pytest.raises(ValueError):
            run(coord.async_remove_points(child.id, -5))
        assert child.points == 10
