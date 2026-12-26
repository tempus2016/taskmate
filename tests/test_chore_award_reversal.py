"""Approval reversal keeps points, completion counters, and streaks consistent."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, time, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.taskmate.coordinator import TaskMateCoordinator
from custom_components.taskmate.models import BonusSubTask, ChoreCompletion, ChoreTime
from custom_components.taskmate.storage import TaskMateStorage

NOW = datetime.combine(date.today(), time(12), tzinfo=timezone.utc)


async def _make_system():
    from tests.conftest import FakeHass, FakeStore

    storage = TaskMateStorage.__new__(TaskMateStorage)
    storage.entry_id = "test_entry"
    storage._store = FakeStore(None, 1, "test")
    storage._data = {}
    await storage.async_load()
    storage.set_setting("weekend_multiplier", "1")
    storage.set_setting("streak_milestones_enabled", "false")

    coord = object.__new__(TaskMateCoordinator)
    coord.hass = FakeHass()
    coord.hass.states = type("FakeStates", (), {"get": lambda self, entity_id: None})()
    coord.data = {}
    coord.storage = storage
    coord.async_refresh = AsyncMock()
    coord._async_notify_pending_approval = AsyncMock()
    coord.notifications = AsyncMock()
    coord.notifications._has_outstanding_chores_today = lambda _cid: True
    return coord, storage


async def _submit(coord, child, *, points=10, approved=True):
    chore = await coord.async_add_chore("Dishes", points=points, assigned_to=[child.id], requires_approval=True)
    completion = await coord.async_complete_chore(chore.id, child.id)
    if approved:
        await coord.async_approve_chore(completion.id)
    return chore, completion


def _run(scenario):
    with patch("custom_components.taskmate.coord_chores.dt_util.now", return_value=NOW):
        asyncio.run(scenario())


@pytest.mark.parametrize("action", ["async_undo_chore_approval", "async_reject_chore"])
@pytest.mark.parametrize("bonus_points", [0, 5])
def test_reversal_updates_career_score_and_cascaded_bonus_counters(action, bonus_points):
    async def scenario():
        coord, storage = await _make_system()
        child = await coord.async_add_child("Alice")
        child.points = 18
        child.total_points_earned = 25
        child.total_penalties_received = 7
        child.career_score = 18
        storage.update_child(child)
        chore, completion = await _submit(coord, child)
        chore.bonus_subtasks = [BonusSubTask(id="bonus", name="Dry dishes", points=bonus_points)]
        storage.update_chore(chore)
        bonus = await coord.async_complete_bonus_subtask(chore.id, "bonus", child.id)
        await coord.async_approve_chore(bonus.id)
        assert storage.get_child(child.id).total_chores_completed == 2

        await getattr(coord, action)(completion.id)

        after = storage.get_child(child.id)
        assert after.points == 18
        assert after.total_points_earned == 25
        assert after.career_score == 18
        assert after.total_chores_completed == 0
        assert storage.get_career_score_history(child.id) == [{"date": NOW.date().isoformat(), "score": 18}]
        if action == "async_undo_chore_approval":
            assert len(storage.get_pending_completions()) == 2
        else:
            assert storage.get_completions() == []

    _run(scenario)


@pytest.mark.parametrize("action", ["async_undo_chore_approval", "async_reject_chore"])
def test_reversal_of_zero_point_chore_reverses_count_and_streak(action):
    async def scenario():
        coord, storage = await _make_system()
        child = await coord.async_add_child("Alice")
        _, completion = await _submit(coord, child, points=0)
        assert storage.get_child(child.id).total_chores_completed == 1
        assert storage.get_child(child.id).current_streak == 1

        await getattr(coord, action)(completion.id)

        after = storage.get_child(child.id)
        assert after.points == 0
        assert after.total_chores_completed == 0
        assert after.current_streak == 0
        assert after.last_completion_date is None

    _run(scenario)


@pytest.mark.parametrize("action", ["async_undo_chore_approval", "async_reject_chore"])
def test_reversal_of_open_ended_chore_approved_with_zero_override(action):
    async def scenario():
        coord, storage = await _make_system()
        child = await coord.async_add_child("Alice")
        chore = await coord.async_add_chore("Something extra", points=10, assigned_to=[child.id])
        chore.open_ended = True
        storage.update_chore(chore)
        completion = await coord.async_complete_chore(chore.id, child.id, note="Swept the path", suggested_points=15)
        await coord.async_approve_chore(completion.id, points=0)
        approved = storage.get_child(child.id)
        assert approved.points == 0
        assert approved.total_chores_completed == 1
        assert approved.current_streak == 1

        await getattr(coord, action)(completion.id)

        after = storage.get_child(child.id)
        assert after.points == 0
        assert after.total_chores_completed == 0
        assert after.current_streak == 0
        assert after.last_completion_date is None

    _run(scenario)


@pytest.mark.parametrize("action", ["async_undo_chore_approval", "async_reject_chore"])
def test_pending_submissions_do_not_preserve_an_undone_streak(action):
    async def scenario():
        coord, storage = await _make_system()
        child = await coord.async_add_child("Alice")
        _, completion = await _submit(coord, child)
        await _submit(coord, child, approved=False)

        await getattr(coord, action)(completion.id)

        after = storage.get_child(child.id)
        assert after.total_chores_completed == 0
        assert after.current_streak == 0
        assert after.last_completion_date is None

    _run(scenario)


def test_pending_submission_does_not_become_last_awarded_completion_date():
    async def scenario():
        coord, storage = await _make_system()
        child = await coord.async_add_child("Alice")
        with patch("custom_components.taskmate.coord_chores.dt_util.now", return_value=NOW - timedelta(days=2)):
            await _submit(coord, child, approved=False)
        with patch("custom_components.taskmate.coord_chores.dt_util.now", return_value=NOW - timedelta(days=1)):
            _, completion = await _submit(coord, child)

        await coord.async_undo_chore_approval(completion.id)

        after = storage.get_child(child.id)
        assert after.current_streak == 0
        assert after.last_completion_date is None

    _run(scenario)


def test_another_approved_same_day_chore_preserves_the_streak():
    async def scenario():
        coord, storage = await _make_system()
        child = await coord.async_add_child("Alice")
        _, completion = await _submit(coord, child)
        await _submit(coord, child)

        await coord.async_undo_chore_approval(completion.id)

        after = storage.get_child(child.id)
        assert after.points == 10
        assert after.career_score == 10
        assert after.total_chores_completed == 1
        assert after.current_streak == 1
        assert after.last_completion_date == NOW.date().isoformat()

    _run(scenario)


def test_rejecting_pending_completion_does_not_reverse_other_awards():
    async def scenario():
        coord, storage = await _make_system()
        child = await coord.async_add_child("Alice")
        await _submit(coord, child)
        _, pending = await _submit(coord, child, approved=False)
        before = storage.get_child(child.id).to_dict()

        await coord.async_reject_chore(pending.id)

        assert storage.get_child(child.id).to_dict() == before

    _run(scenario)


# ── Late approvals: the day being approved is before the last streak day (#1419) ──


def _at(days_ago):
    """Patch the clock to noon ``days_ago`` days before NOW."""
    return patch("custom_components.taskmate.coord_chores.dt_util.now", return_value=NOW - timedelta(days=days_ago))


def _streak(storage, child):
    after = storage.get_child(child.id)
    return after.current_streak, after.last_completion_date


def test_late_approval_leaves_a_newer_streak_alone():
    async def scenario():
        coord, storage = await _make_system()
        storage.set_setting("streak_reset_mode", "reset")
        child = await coord.async_add_child("Alice")
        auto = await coord.async_add_chore("Bed", points=5, assigned_to=[child.id], requires_approval=False)
        with _at(1):
            _, late = await _submit(coord, child, approved=False)
            await coord.async_complete_chore(auto.id, child.id)
        await coord.async_complete_chore(auto.id, child.id)
        today = NOW.date().isoformat()
        assert _streak(storage, child) == (2, today)

        await coord.async_approve_chore(late.id)

        assert _streak(storage, child) == (2, today)
        after = storage.get_child(child.id)
        assert after.points == 20
        assert after.total_chores_completed == 3

    _run(scenario)


def test_streak_carries_on_across_a_day_awaiting_approval():
    """#1419: today counts before yesterday is approved, and yesterday still isn't a gap."""

    async def scenario():
        coord, storage = await _make_system()
        storage.set_setting("streak_reset_mode", "reset")
        child = await coord.async_add_child("Alice")
        child.current_streak = 5
        child.last_completion_date = (NOW.date() - timedelta(days=2)).isoformat()
        storage.update_child(child)
        auto = await coord.async_add_chore("Bed", points=5, assigned_to=[child.id], requires_approval=False)
        with _at(1):
            _, late = await _submit(coord, child, approved=False)

        await coord.async_complete_chore(auto.id, child.id)
        today = NOW.date().isoformat()
        assert _streak(storage, child) == (6, today)

        await coord.async_approve_chore(late.id)
        assert _streak(storage, child) == (6, today)
        assert storage.get_child(child.id).points == 15

        await coord.async_undo_chore_approval(late.id)
        await coord.async_reject_chore(late.id)
        assert _streak(storage, child) == (6, today)

    _run(scenario)


async def _late_only_approval(coord, storage):
    """Approve the only job from yesterday when the streak (set by hand to 2) already counts today."""
    child = await coord.async_add_child("Alice")
    with _at(1):
        _, late = await _submit(coord, child, approved=False)
    child = storage.get_child(child.id)
    child.current_streak = 2
    child.best_streak = 2
    child.last_completion_date = NOW.date().isoformat()
    storage.update_child(child)
    await coord.async_approve_chore(late.id)
    assert storage.get_child(child.id).points == 10
    return child, late


@pytest.mark.parametrize("action", ["async_undo_chore_approval", "async_reject_chore"])
def test_reversing_a_late_approval_takes_no_day_off_the_streak(action):
    async def scenario():
        coord, storage = await _make_system()
        child, late = await _late_only_approval(coord, storage)

        await getattr(coord, action)(late.id)

        assert _streak(storage, child) == (2, NOW.date().isoformat())
        after = storage.get_child(child.id)
        assert after.points == 0
        assert after.total_chores_completed == 0

    _run(scenario)


def test_late_approval_undone_and_given_again_leaves_the_streak_alone():
    async def scenario():
        coord, storage = await _make_system()
        child, late = await _late_only_approval(coord, storage)
        await coord.async_undo_chore_approval(late.id)

        await coord.async_approve_chore(late.id)

        assert _streak(storage, child) == (2, NOW.date().isoformat())
        assert storage.get_child(child.id).points == 10

    _run(scenario)


async def _counted_day_with_a_late_approval(coord, storage):
    """Yesterday: one chore counted at once, another approved after today counted. Streak 2."""
    child = await coord.async_add_child("Alice")
    auto = await coord.async_add_chore("Bed", points=5, assigned_to=[child.id], requires_approval=False)
    with _at(1):
        dishes, late = await _submit(coord, child, approved=False)
        counted = await coord.async_complete_chore(auto.id, child.id)
    await coord.async_complete_chore(dishes.id, child.id)
    await coord.async_complete_chore(auto.id, child.id)
    await coord.async_approve_chore(late.id)
    assert _streak(storage, child) == (2, NOW.date().isoformat())
    return child, counted, late


@pytest.mark.parametrize("action", ["async_undo_chore_approval", "async_reject_chore"])
@pytest.mark.parametrize("late_first", [True, False])
@pytest.mark.parametrize("all_chores", ["true", "false"])
def test_reversing_the_whole_of_an_earlier_day_takes_its_one_day_off(action, late_first, all_chores):
    """The day goes with its last approval, whichever order they are reversed in."""

    async def scenario():
        coord, storage = await _make_system()
        storage.set_setting("streak_requires_all_chores", all_chores)
        child, counted, late = await _counted_day_with_a_late_approval(coord, storage)
        first, last = (late, counted) if late_first else (counted, late)

        await getattr(coord, action)(first.id)
        assert _streak(storage, child) == (2, NOW.date().isoformat())

        await getattr(coord, action)(last.id)
        assert _streak(storage, child) == (1, NOW.date().isoformat())

    _run(scenario)


def test_the_day_is_taken_off_once_however_often_approvals_are_swapped():
    async def scenario():
        coord, storage = await _make_system()
        child, counted, late = await _counted_day_with_a_late_approval(coord, storage)
        today = NOW.date().isoformat()

        await coord.async_undo_chore_approval(counted.id)
        await coord.async_approve_chore(counted.id)
        await coord.async_undo_chore_approval(late.id)
        assert _streak(storage, child) == (2, today)

        await coord.async_undo_chore_approval(counted.id)
        assert _streak(storage, child) == (1, today)

    _run(scenario)


def test_a_day_that_never_counted_is_not_taken_off_through_a_late_approval():
    """With every chore needed, a day left unfinished gave the streak nothing."""

    async def scenario():
        coord, storage = await _make_system()
        storage.set_setting("streak_requires_all_chores", "true")
        child = await coord.async_add_child("Alice")
        await coord.async_add_chore("Never done", assigned_to=[child.id])
        auto = await coord.async_add_chore("Bed", points=5, assigned_to=[child.id], requires_approval=False)
        with _at(1):
            _, late = await _submit(coord, child, approved=False)
            early = await coord.async_complete_chore(auto.id, child.id)
        child = storage.get_child(child.id)
        child.current_streak = 2
        child.last_completion_date = NOW.date().isoformat()
        storage.update_child(child)
        await coord.async_approve_chore(late.id)

        await coord.async_undo_chore_approval(early.id)
        await coord.async_undo_chore_approval(late.id)

        assert _streak(storage, child) == (2, NOW.date().isoformat())

    _run(scenario)


def test_a_set_time_day_finished_by_a_late_approval_gives_nothing_back():
    """The day's last set time was approved too late to count, so no time of it takes a day off."""

    async def scenario():
        coord, storage = await _make_system()
        child = await coord.async_add_child("Alice")
        chore = await coord.async_add_chore("Teeth", assigned_to=[child.id], requires_approval=True)
        chore.times = [
            ChoreTime(name="Morning", start="07:00", end="08:00", id="m"),
            ChoreTime(name="Evening", start="19:00", end="20:00", id="e"),
        ]
        storage.update_chore(chore)
        morning, evening = (
            ChoreCompletion(chore_id=chore.id, child_id=child.id, completed_at=NOW - timedelta(days=1), time_id=t)
            for t in ("m", "e")
        )
        storage.add_completion(morning)
        storage.add_completion(evening)
        await coord.async_approve_chore(morning.id)
        child = storage.get_child(child.id)
        assert child.current_streak == 0
        child.current_streak = 2
        child.last_completion_date = NOW.date().isoformat()
        storage.update_child(child)
        await coord.async_approve_chore(evening.id)

        await coord.async_undo_chore_approval(morning.id)

        assert _streak(storage, child) == (2, NOW.date().isoformat())

    _run(scenario)


def test_reapproval_that_does_count_is_reversible_again():
    """Each approval decides afresh whether it moved the streak."""

    async def scenario():
        coord, storage = await _make_system()
        child, late = await _late_only_approval(coord, storage)
        await coord.async_undo_chore_approval(late.id)
        child = storage.get_child(child.id)
        child.current_streak = 0
        child.last_completion_date = None
        storage.update_child(child)

        await coord.async_approve_chore(late.id)
        assert _streak(storage, child) == (1, (NOW.date() - timedelta(days=1)).isoformat())

        await coord.async_undo_chore_approval(late.id)
        assert _streak(storage, child) == (0, None)

    _run(scenario)


@pytest.mark.parametrize("explicit_ids", [True, False])
def test_bulk_approval_counts_the_oldest_day_first(explicit_ids):
    async def scenario():
        coord, storage = await _make_system()
        child = await coord.async_add_child("Alice")
        with _at(1):
            _, older = await _submit(coord, child, approved=False)
        _, newer = await _submit(coord, child, approved=False)
        if not explicit_ids:
            storage._data["completions"].reverse()

        count = await coord.async_approve_chores_bulk([newer.id, older.id, newer.id] if explicit_ids else None)

        assert count == 2
        assert _streak(storage, child) == (2, NOW.date().isoformat())

    _run(scenario)


def test_streak_skipped_round_trips_and_is_only_stored_when_set():
    completion = ChoreCompletion(chore_id="a", child_id="b", completed_at=NOW, streak_skipped=True)
    assert ChoreCompletion.from_dict(completion.to_dict()).streak_skipped is True
    plain = ChoreCompletion(chore_id="a", child_id="b", completed_at=NOW).to_dict()
    assert "streak_skipped" not in plain
    assert ChoreCompletion.from_dict(plain).streak_skipped is False
