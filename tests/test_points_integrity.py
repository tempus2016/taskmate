"""Points and progress stay in step when a child undoes, stops a timer or moves savings."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest

from custom_components.taskmate.coord_wishlist import WISH_PUSH_MAX
from custom_components.taskmate.coordinator import chore_has_button
from custom_components.taskmate.errors import TaskMateError
from custom_components.taskmate.models import Wish
from tests.conftest import dt_util_mock
from tests.test_chore_undo import _chore, _make_system

START = dt_util_mock._now


@pytest.fixture
def at(monkeypatch):
    def move(**delta):
        monkeypatch.setattr(dt_util_mock, "_now", START + timedelta(**delta))

    move()
    return move


async def _wish(storage, child, saved=0):
    wish = Wish(child_id=child.id, name="Bike", target=5000, suggested_target=5000, status="active", saved=saved)
    storage.upsert_wish(wish)
    return wish


def _saved(storage, wish):
    return next(w for w in storage.get_wishes() if w.id == wish.id)


# ── quests ───────────────────────────────────────────────────────────────────


async def _quest(repeatable=True, limit=1):
    coord, storage = await _make_system(120)
    child = await coord.async_add_child("Alice")
    chores = [await _chore(coord, child, points=1, name=n) for n in ("A", "B")]
    for chore in chores:
        chore.daily_limit = limit
        storage.update_chore(chore)
    await coord.async_create_quest(name="Q", steps=[c.id for c in chores], bonus_points=25, repeatable=repeatable)
    return coord, storage, child, chores


@pytest.mark.parametrize("repeatable", [True, False])
def test_a_finished_quests_earlier_step_is_not_the_childs_to_undo(at, repeatable):
    async def scenario():
        coord, storage, child, (a, b) = await _quest(repeatable)
        first = await coord.async_complete_chore(a.id, child.id)
        await coord.async_complete_chore(b.id, child.id)
        assert storage.get_child(child.id).points == 27
        with pytest.raises(TaskMateError):
            await coord.async_undo_chore(first.id)
        assert storage.get_child(child.id).points == 27

    asyncio.run(scenario())


def test_quest_steps_come_off_in_the_order_they_went_on(at):
    async def scenario():
        coord, storage, child, (a, b) = await _quest()
        first = await coord.async_complete_chore(a.id, child.id)
        last = await coord.async_complete_chore(b.id, child.id)
        await coord.async_undo_chore(last.id)
        assert storage.get_child(child.id).points == 1
        await coord.async_undo_chore(first.id)
        assert storage.get_child(child.id).points == 0
        await coord.async_complete_chore(a.id, child.id)
        await coord.async_complete_chore(b.id, child.id)
        assert storage.get_child(child.id).points == 27

    asyncio.run(scenario())


def test_steps_of_an_older_finished_run_stay_spent(at):
    async def scenario():
        coord, _storage, child, (a, b) = await _quest(limit=3)
        run_one = [await coord.async_complete_chore(c.id, child.id) for c in (a, b)]
        for chore in (a, b):
            await coord.async_complete_chore(chore.id, child.id)
        for completion in run_one:
            with pytest.raises(TaskMateError):
                await coord.async_undo_chore(completion.id)

    asyncio.run(scenario())


# ── streak milestones ────────────────────────────────────────────────────────


def test_undo_waits_for_the_streak_milestone_points_too(at):
    async def scenario():
        at(days=-2)
        coord, storage = await _make_system(120)
        storage.set_setting("streak_milestones_enabled", "true")
        child = await coord.async_add_child("Alice")
        chore = await _chore(coord, child, points=1)
        wish = await _wish(storage, child)
        await coord.async_complete_chore(chore.id, child.id)
        at(days=-1)
        await coord.async_complete_chore(chore.id, child.id)
        at()
        done = await coord.async_complete_chore(chore.id, child.id)
        total = storage.get_child(child.id).points
        assert total > 3, "the 3-day milestone paid"

        await coord.async_move_points_to_wish(wish.id, child.id, total - 1)
        with pytest.raises(TaskMateError):
            await coord.async_undo_chore(done.id)

        await coord.async_take_points_from_wish(wish.id, child.id, total - 1)
        await coord.async_undo_chore(done.id)
        assert storage.get_child(child.id).points == 2

    asyncio.run(scenario())


# ── timers ───────────────────────────────────────────────────────────────────


async def _timed(approval=False):
    coord, storage = await _make_system(0)
    child = await coord.async_add_child("Alice")
    chore = await _chore(coord, child, name="Reading", approval=approval)
    chore.task_type = "timed"
    chore.timed_rate_minutes = 15
    chore.timed_rate_points = 5
    storage.update_chore(chore)
    return coord, storage, child, chore


@pytest.mark.parametrize("approval", [True, False])
def test_a_timer_stopped_at_once_records_nothing(at, approval):
    async def scenario():
        coord, storage, child, chore = await _timed(approval)
        for _ in range(3):
            await coord.async_start_timed_task(chore.id, child.id)
            await coord.async_stop_timed_task(chore.id, child.id)
        assert storage.get_completions() == []
        assert storage.get_timed_sessions() == []
        assert storage.get_child(child.id).total_chores_completed == 0
        coord._async_notify_pending_approval.assert_not_awaited()

    asyncio.run(scenario())


def test_only_the_first_short_session_of_the_day_counts(at):
    async def scenario():
        coord, storage, child, chore = await _timed()
        now = 0
        for minutes in (5, 5, 5, 20):
            at(minutes=now)
            await coord.async_start_timed_task(chore.id, child.id)
            now += minutes
            at(minutes=now)
            await coord.async_stop_timed_task(chore.id, child.id)
        assert [c.timed_duration_seconds for c in storage.get_completions()] == [300, 1200]
        assert storage.get_child(child.id).points == 5

    asyncio.run(scenario())


def test_a_timed_chore_is_finished_with_its_timer(at):
    async def scenario():
        coord, storage, child, chore = await _timed()
        with pytest.raises(TaskMateError) as err:
            await coord.async_complete_chore(chore.id, child.id)
        assert err.value.translation_key == "chore_use_timer"
        assert storage.get_completions() == []
        assert not chore_has_button(chore, child.id)
        assert await coord.async_complete_chore(chore.id, child.id, as_parent=True) is not None

    asyncio.run(scenario())


# ── penalties and savings ────────────────────────────────────────────────────


async def _penalised(balance=0, saved=30, penalty=20):
    coord, storage = await _make_system()
    child = await coord.async_add_child("Alice")
    child.points = balance
    storage.update_child(child)
    wish = await _wish(storage, child, saved)
    await coord.async_remove_points(child.id, penalty, reason="Penalty: Shouting", reason_key="penalty")
    return coord, storage, child, wish


def test_a_penalty_leaves_savings_alone_until_they_come_out(at):
    async def scenario():
        coord, storage, child, wish = await _penalised(balance=5)
        assert storage.get_child(child.id).points == 0
        assert _saved(storage, wish).saved == 30

        assert await coord.async_take_points_from_wish(wish.id, child.id, 10) == 0
        assert storage.get_child(child.id).points == 0
        assert await coord.async_take_points_from_wish(wish.id, child.id, 20) == 15
        got = storage.get_child(child.id)
        assert (got.points, got.total_penalties_received) == (15, 20)
        assert _saved(storage, wish).penalty_holds == []

    asyncio.run(scenario())


def test_a_penalty_never_waits_for_more_than_was_saved(at):
    async def scenario():
        coord, storage, child, wish = await _penalised(saved=8)
        await coord.async_remove_points(child.id, 20, reason="Penalty: Shouting", reason_key="penalty")
        assert sum(h["n"] for h in _saved(storage, wish).penalty_holds) == 8

    asyncio.run(scenario())


def test_undoing_the_penalty_frees_the_savings(at):
    async def scenario():
        coord, storage, child, wish = await _penalised()
        txn = next(t for t in storage.get_points_transactions() if t.reason.startswith("Penalty: "))
        await coord.async_undo_transaction(txn.id)
        assert await coord.async_take_points_from_wish(wish.id, child.id, 30) == 30

    asyncio.run(scenario())


def test_a_removed_wish_settles_the_penalty_first(at):
    async def scenario():
        coord, storage, child, wish = await _penalised()
        await coord.async_remove_wish(wish.id)
        assert storage.get_child(child.id).points == 10

    asyncio.run(scenario())


def test_waiting_penalties_survive_a_restart():
    wish = Wish(child_id="c", name="Bike", target=10, penalty_holds=[{"tx": "t", "name": "P", "n": 3}])
    assert Wish.from_dict(wish.to_dict()).penalty_holds == wish.penalty_holds
    assert "penalty_holds" not in Wish(child_id="c", name="Bike", target=10).to_dict()


# ── wish pushes ──────────────────────────────────────────────────────────────


def test_a_run_of_new_wishes_does_not_buzz_parents_every_time(at):
    async def scenario():
        coord, storage = await _make_system()
        coord._async_release_wish_image = AsyncMock()
        child = await coord.async_add_child("Alice")
        for _ in range(WISH_PUSH_MAX + 4):
            wish = await coord.async_add_wish(child.id, "Bike", 50)
            await coord.async_withdraw_wish(wish.id, child.id)
        pushes = [c for c in coord.notifications.fire.await_args_list if c.args[0] == "wish_requested"]
        assert len(pushes) == WISH_PUSH_MAX
        at(minutes=11)
        await coord.async_add_wish(child.id, "Kite", 50)
        pushes = [c for c in coord.notifications.fire.await_args_list if c.args[0] == "wish_requested"]
        assert len(pushes) == WISH_PUSH_MAX + 1

    asyncio.run(scenario())
