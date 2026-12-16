"""Mandatory first_come chores: one completion covers the whole pool (#1332).

A first_come chore is hidden for the whole pool once anyone in it has done it,
so nobody in the pool owes it after that. If nobody does it, every pool child
still gets a miss.
"""

from __future__ import annotations

import asyncio
import datetime as dt
from unittest.mock import AsyncMock, MagicMock

from custom_components.taskmate.coordinator import TaskMateCoordinator
from custom_components.taskmate.models import Child, Chore, ChoreCompletion, MandatoryMiss


def run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


KIDS = [Child(name="A", id="k1"), Child(name="B", id="k2"), Child(name="C", id="k3")]
DAY = dt.date(2026, 6, 21)


def _coord(chores, completions, misses=None):
    c = object.__new__(TaskMateCoordinator)
    s = MagicMock()
    s.get_chores = MagicMock(return_value=chores)
    s.get_children = MagicMock(return_value=KIDS)
    s.get_completions = MagicMock(return_value=completions)
    s._misses = list(misses or [])
    s.get_mandatory_misses = MagicMock(side_effect=lambda: list(s._misses))
    s.add_mandatory_miss = MagicMock(side_effect=lambda m: s._misses.append(m))
    s.remove_mandatory_miss = MagicMock(
        side_effect=lambda mid: s._misses.remove(next(m for m in s._misses if m.id == mid))
    )
    s.get_handled_mandatory_keys = MagicMock(return_value=set())
    s.async_save = AsyncMock()
    c.storage = s
    c.hass = MagicMock()
    c.hass.bus.async_fire = MagicMock()
    c.async_refresh = AsyncMock()
    c.mandatory_postpone = {}
    c._is_chore_scheduled_for_date = MagicMock(return_value=True)
    c.get_time_periods = MagicMock(return_value=[{"id": "morning", "start": "06:00", "end": "12:00"}])
    return c


def _chore(mode="first_come", assigned=("k1", "k2", "k3")):
    return Chore(
        name="Feed the cat",
        mandatory=True,
        time_category="morning",
        assignment_mode=mode,
        assigned_to=list(assigned),
        id="c1",
    )


def _done(child_id, *, approved=True, for_child_id="", hour=9):
    return ChoreCompletion(
        chore_id="c1",
        child_id=child_id,
        completed_at=dt.datetime(2026, 6, 21, hour, 0, tzinfo=dt.timezone.utc),
        approved=approved,
        for_child_id=for_child_id,
    )


def _detect(coord):
    return run(coord.async_detect_mandatory_misses("morning", DAY))


def test_one_child_completing_covers_the_pool():
    coord = _coord([_chore()], [_done("k3")])
    assert _detect(coord) == 0
    coord.hass.bus.async_fire.assert_not_called()


def test_nobody_completing_misses_every_pool_child():
    coord = _coord([_chore()], [])
    assert _detect(coord) == 3
    assert sorted(m.child_id for m in coord.storage._misses) == ["k1", "k2", "k3"]


def test_a_pending_completion_covers_the_pool():
    coord = _coord([_chore()], [_done("k3", approved=False)])
    assert _detect(coord) == 0


def test_a_parent_done_for_everyone_covers_the_pool():
    coord = _coord([_chore()], [_done("__parent__")])
    assert _detect(coord) == 0


def test_a_parent_done_for_one_child_does_not_cover_the_pool():
    coord = _coord([_chore()], [_done("__parent__", for_child_id="k1")])
    assert _detect(coord) == 3


def test_empty_assigned_to_pool_is_every_child():
    coord = _coord([_chore(assigned=())], [_done("k2")])
    assert _detect(coord) == 0


def test_a_child_outside_the_pool_does_not_cover_it():
    coord = _coord([_chore(assigned=("k1", "k2"))], [_done("k3")])
    assert _detect(coord) == 2


def test_an_inspection_redo_does_not_cover_the_pool():
    comp = _done("k3")
    coord = _coord([_chore()], [comp])
    coord.inspection_redo_completion_ids = MagicMock(return_value={comp.id})
    assert _detect(coord) == 3


def test_everyone_mode_is_unchanged():
    coord = _coord([_chore(mode="everyone")], [_done("k3")])
    assert _detect(coord) == 2
    assert sorted(m.child_id for m in coord.storage._misses) == ["k1", "k2"]


def test_rejection_recheck_raises_the_pool_again():
    comps = [_done("k3", approved=False)]
    chore = _chore()
    coord = _coord([chore], comps)
    coord.get_chore = MagicMock(return_value=chore)
    coord.async_recheck_choice_set_miss = AsyncMock(return_value=0)
    coord._period_has_ended = MagicMock(return_value=True)
    assert _detect(coord) == 0
    comps.clear()  # rejected: the completion is removed
    assert run(coord.async_recheck_mandatory_miss("c1", "k3", DAY)) == 3


def _miss(child_id):
    return MandatoryMiss(chore_id="c1", child_id=child_id, due_date=DAY.isoformat(), period_id="morning")


def test_a_pool_completion_clears_every_childs_open_miss():
    chore = _chore()
    coord = _coord([chore], [], misses=[_miss("k1"), _miss("k2")])
    coord.clear_mandatory_miss_on_completion(chore, _done("k3", hour=10))
    assert coord.storage._misses == []


def test_everyone_mode_clears_only_the_completers_miss():
    chore = _chore(mode="everyone")
    coord = _coord([chore], [], misses=[_miss("k1"), _miss("k2")])
    coord.clear_mandatory_miss_on_completion(chore, _done("k1", hour=10))
    assert [m.child_id for m in coord.storage._misses] == ["k2"]


def test_a_completion_after_the_deadline_clears_nothing():
    chore = _chore()
    coord = _coord([chore], [], misses=[_miss("k1"), _miss("k2")])
    coord.clear_mandatory_miss_on_completion(chore, _done("k3", hour=13))
    assert len(coord.storage._misses) == 2
