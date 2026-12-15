"""Tests for mandatory-miss detection (#532)."""

from __future__ import annotations

import asyncio
import datetime as dt
from unittest.mock import AsyncMock, MagicMock

from custom_components.taskmate.coordinator import TaskMateCoordinator
from custom_components.taskmate.models import Child, Chore, ChoreCompletion


def run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _coord(chores, children, completions):
    c = object.__new__(TaskMateCoordinator)
    s = MagicMock()
    s.get_chores = MagicMock(return_value=chores)
    s.get_children = MagicMock(return_value=children)
    s.get_completions = MagicMock(return_value=completions)
    s.get_mandatory_misses = MagicMock(return_value=[])
    s._added = []
    s.add_mandatory_miss = MagicMock(side_effect=lambda m: s._added.append(m))
    s.async_save = AsyncMock()
    c.storage = s
    c.hass = MagicMock()
    c.hass.bus.async_fire = MagicMock()
    c.async_refresh = AsyncMock()
    c.mandatory_postpone = {}
    c._is_chore_scheduled_for_date = MagicMock(return_value=True)
    return c


DAY = dt.date(2026, 6, 21)


def test_miss_created_for_incomplete_mandatory():
    chore = Chore(
        name="Homework",
        mandatory=True,
        mandatory_penalty_points=5,
        time_category="afternoon",
        assigned_to=["k1"],
        id="c1",
    )
    coord = _coord([chore], [Child(name="Kid", id="k1")], [])
    n = run(coord.async_detect_mandatory_misses("afternoon", DAY))
    assert n == 1
    assert coord.storage._added[0].chore_id == "c1"
    assert coord.storage._added[0].child_id == "k1"
    assert coord.storage._added[0].penalty_points == 5


def test_no_miss_when_completed_today():
    chore = Chore(name="Homework", mandatory=True, time_category="afternoon", assigned_to=["k1"], id="c1")
    comp = ChoreCompletion(chore_id="c1", child_id="k1", completed_at=dt.datetime(2026, 6, 21, 13, 0))
    coord = _coord([chore], [Child(name="Kid", id="k1")], [comp])
    assert run(coord.async_detect_mandatory_misses("afternoon", DAY)) == 0


def test_no_miss_for_non_mandatory():
    chore = Chore(name="Extra", mandatory=False, time_category="afternoon", assigned_to=["k1"], id="c1")
    coord = _coord([chore], [Child(name="Kid", id="k1")], [])
    assert run(coord.async_detect_mandatory_misses("afternoon", DAY)) == 0


def test_wrong_period_skipped():
    chore = Chore(name="Homework", mandatory=True, time_category="morning", assigned_to=["k1"], id="c1")
    coord = _coord([chore], [Child(name="Kid", id="k1")], [])
    assert run(coord.async_detect_mandatory_misses("afternoon", DAY)) == 0


def test_per_child_and_idempotent():
    chore = Chore(name="Homework", mandatory=True, time_category="afternoon", assigned_to=["k1", "k2"], id="c1")
    coord = _coord([chore], [Child(name="A", id="k1"), Child(name="B", id="k2")], [])
    assert run(coord.async_detect_mandatory_misses("afternoon", DAY)) == 2
    existing = list(coord.storage._added)
    coord.storage.get_mandatory_misses = MagicMock(return_value=existing)
    assert run(coord.async_detect_mandatory_misses("afternoon", DAY)) == 0


def test_disabled_for_child_skipped():
    chore = Chore(
        name="Homework", mandatory=True, time_category="afternoon", assigned_to=["k1"], disabled_for=["k1"], id="c1"
    )
    coord = _coord([chore], [Child(name="Kid", id="k1")], [])
    assert run(coord.async_detect_mandatory_misses("afternoon", DAY)) == 0


# ---------------------------------------------------------------------------
# rejection re-opens the miss question (#detection only ran at period end)
# ---------------------------------------------------------------------------


def _recheck_coord(chore, completions, now):
    coord = _coord([chore], [Child(name="Kid", id="k1")], completions)
    coord.get_chore = MagicMock(return_value=chore)
    coord.get_time_periods = MagicMock(
        return_value=[
            {"id": "morning", "start": "06:00", "end": "12:00"},
            {"id": "afternoon", "start": "12:00", "end": "18:00"},
            {"id": "evening", "start": "18:00", "end": "21:00"},
        ]
    )
    coord._dt_now = now
    return coord


def _mandatory_chore(category="evening"):
    return Chore(
        name="Bins out",
        mandatory=True,
        mandatory_penalty_points=20,
        time_category=category,
        assigned_to=["k1"],
        id="c1",
    )


def test_recheck_creates_the_miss_once_the_period_has_closed():
    """Submit before the deadline, get rejected after it: the miss is now owed."""
    from unittest.mock import patch

    import custom_components.taskmate.coord_mandatory as _mod

    chore = _mandatory_chore("evening")
    now = dt.datetime(2026, 6, 21, 21, 30, tzinfo=dt.timezone.utc)
    coord = _recheck_coord(chore, [], now)

    with patch.object(_mod.dt_util, "now", return_value=now):
        created = run(coord.async_recheck_mandatory_miss("c1", "k1", DAY))

    assert created == 1
    assert coord.storage._added[0].chore_id == "c1"
    assert coord.storage._added[0].penalty_points == 20


def test_recheck_is_a_no_op_while_the_period_is_still_open():
    """Rejecting early in the period must not penalise a child who can still act."""
    from unittest.mock import patch

    import custom_components.taskmate.coord_mandatory as _mod

    chore = _mandatory_chore("evening")
    now = dt.datetime(2026, 6, 21, 19, 0, tzinfo=dt.timezone.utc)
    coord = _recheck_coord(chore, [], now)

    with patch.object(_mod.dt_util, "now", return_value=now):
        assert run(coord.async_recheck_mandatory_miss("c1", "k1", DAY)) == 0
    assert coord.storage._added == []


def test_recheck_ignores_non_mandatory_chores():
    from unittest.mock import patch

    import custom_components.taskmate.coord_mandatory as _mod

    chore = Chore(name="Extra", mandatory=False, time_category="evening", assigned_to=["k1"], id="c1")
    now = dt.datetime(2026, 6, 21, 23, 0, tzinfo=dt.timezone.utc)
    coord = _recheck_coord(chore, [], now)

    with patch.object(_mod.dt_util, "now", return_value=now):
        assert run(coord.async_recheck_mandatory_miss("c1", "k1", DAY)) == 0


def test_recheck_does_not_double_up_an_existing_miss():
    from unittest.mock import patch

    import custom_components.taskmate.coord_mandatory as _mod
    from custom_components.taskmate.models import MandatoryMiss

    chore = _mandatory_chore("evening")
    now = dt.datetime(2026, 6, 21, 22, 0, tzinfo=dt.timezone.utc)
    coord = _recheck_coord(chore, [], now)
    coord.storage.get_mandatory_misses = MagicMock(
        return_value=[MandatoryMiss(chore_id="c1", child_id="k1", due_date=DAY.isoformat(), period_id="evening")]
    )

    with patch.object(_mod.dt_util, "now", return_value=now):
        assert run(coord.async_recheck_mandatory_miss("c1", "k1", DAY)) == 0


def test_recheck_on_a_past_day_always_counts_as_closed():
    from unittest.mock import patch

    import custom_components.taskmate.coord_mandatory as _mod

    chore = _mandatory_chore("evening")
    now = dt.datetime(2026, 6, 23, 9, 0, tzinfo=dt.timezone.utc)
    coord = _recheck_coord(chore, [], now)

    with patch.object(_mod.dt_util, "now", return_value=now):
        assert run(coord.async_recheck_mandatory_miss("c1", "k1", DAY)) == 1


# ── hidden chores owe nothing (#1151) ────────────────────────────────────────


def _state(value, **attrs):
    s = MagicMock()
    s.state = value
    s.attributes = attrs
    return s


def _hidden_coord(chore, states):
    coord = _coord([chore], [Child(name="Kid", id="k1")], [])
    coord.hass.states.get = MagicMock(side_effect=lambda eid: states.get(eid))
    return coord


def test_no_miss_while_the_visibility_entity_hides_the_chore():
    chore = Chore(
        name="Homework",
        mandatory=True,
        time_category="afternoon",
        assigned_to=["k1"],
        visibility_entity="binary_sensor.school_holiday",
        visibility_state="off",
        id="c1",
    )
    coord = _hidden_coord(chore, {"binary_sensor.school_holiday": _state("on")})
    assert run(coord.async_detect_mandatory_misses("afternoon", DAY)) == 0
    coord.hass.bus.async_fire.assert_not_called()


def test_miss_still_raised_while_the_visibility_entity_shows_the_chore():
    chore = Chore(
        name="Homework",
        mandatory=True,
        time_category="afternoon",
        assigned_to=["k1"],
        visibility_entity="binary_sensor.school_holiday",
        visibility_state="off",
        id="c1",
    )
    coord = _hidden_coord(chore, {"binary_sensor.school_holiday": _state("off")})
    assert run(coord.async_detect_mandatory_misses("afternoon", DAY)) == 1


def test_no_miss_while_the_weather_rains_the_chore_off():
    chore = Chore(
        name="Mow the lawn",
        mandatory=True,
        time_category="afternoon",
        assigned_to=["k1"],
        weather_entity="weather.home",
        weather_block_conditions=["rainy"],
        id="c1",
    )
    coord = _hidden_coord(chore, {"weather.home": _state("rainy")})
    assert run(coord.async_detect_mandatory_misses("afternoon", DAY)) == 0


# ── claim allowance delays the miss (#1326) ──────────────────────────────────

_UTC = dt.timezone.utc
TODAY = dt.date(2026, 6, 21)


def _at(h, m, s=0, day=TODAY):
    return dt.datetime(day.year, day.month, day.day, h, m, s, tzinfo=_UTC)


def _grace_coord(chore, completions=(), misses=None):
    coord = _coord([chore], [Child(name="Kid", id="k1")], list(completions))
    coord.get_chore = MagicMock(return_value=chore)
    coord.get_time_periods = MagicMock(
        return_value=[
            {"id": "afternoon", "start": "12:00", "end": "17:00"},
            {"id": "evening", "start": "17:00", "end": "21:00"},
            {"id": "night", "start": "21:00", "end": "23:00"},
        ]
    )
    stored = list(misses or [])
    coord.storage.get_mandatory_misses = MagicMock(side_effect=lambda: list(stored))
    coord.storage.remove_mandatory_miss = MagicMock(
        side_effect=lambda mid: stored.__setitem__(slice(None), [m for m in stored if m.id != mid])
    )
    coord.storage.get_handled_mandatory_keys = MagicMock(return_value=set())
    coord._stored_misses = stored
    return coord


def _grace_chore(category="evening", allowance=120):
    chore = _mandatory_chore(category)
    chore.claim_allowance_minutes = allowance
    return chore


def test_no_miss_at_period_end_while_inside_the_allowance():
    coord = _grace_coord(_grace_chore("evening", 120))
    assert run(coord.async_detect_mandatory_misses("evening", TODAY, _at(21, 0, 10))) == 0
    assert run(coord.async_detect_mandatory_misses("evening", TODAY, _at(22, 59))) == 0
    assert run(coord.async_detect_mandatory_misses("evening", TODAY, _at(23, 0))) == 1


def test_period_end_callback_inside_the_allowance_raises_no_miss():
    """The period-end callback passes no ``now``: the clock decides."""
    from unittest.mock import patch

    import custom_components.taskmate.coord_mandatory as _mod

    coord = _grace_coord(_grace_chore("evening", 120))
    with patch.object(_mod.dt_util, "now", return_value=_at(21, 0, 10)):
        assert run(coord.async_detect_mandatory_misses("evening", TODAY)) == 0
    assert coord.storage._added == []


def test_no_allowance_still_misses_at_period_end():
    coord = _grace_coord(_grace_chore("evening", 0))
    assert run(coord.async_detect_mandatory_misses("evening", TODAY, _at(21, 0, 10))) == 1


def test_completed_inside_the_allowance_never_misses():
    comp = ChoreCompletion(chore_id="c1", child_id="k1", completed_at=_at(21, 8))
    coord = _grace_coord(_grace_chore("evening", 120), [comp])
    assert run(coord.async_detect_mandatory_misses("evening", TODAY, _at(21, 0, 10))) == 0
    assert run(coord.async_detect_mandatory_misses("evening", TODAY, _at(23, 5))) == 0


def test_allowance_past_midnight_waits_for_the_midnight_sweep():
    coord = _grace_coord(_grace_chore("night", 120))
    assert run(coord.async_detect_mandatory_misses("night", TODAY, _at(23, 59, 59))) == 0
    # The midnight sweep checks the day that just ended.
    nxt = _at(0, 0, 5, day=TODAY + dt.timedelta(days=1))
    assert run(coord.async_detect_mandatory_misses("night", TODAY, nxt, only_chores={"c1"})) == 1
    assert coord.storage._added[0].due_date == TODAY.isoformat()


def test_deadline_is_period_end_plus_allowance_capped_at_midnight():
    coord = _grace_coord(_grace_chore("evening", 120))
    assert coord.mandatory_deadline(_grace_chore("evening", 120), "evening", TODAY) == _at(23, 0)
    assert coord.mandatory_deadline(_grace_chore("evening", 0), "evening", TODAY) == _at(21, 0)
    assert coord.mandatory_deadline(_grace_chore("night", 120), "night", TODAY) == _at(
        0, 0, day=TODAY + dt.timedelta(1)
    )
    assert coord.mandatory_deadline(_grace_chore("anytime", 0), "anytime", TODAY) == _at(
        0, 0, day=TODAY + dt.timedelta(1)
    )


def _open_miss():
    from custom_components.taskmate.models import MandatoryMiss

    return MandatoryMiss(chore_id="c1", child_id="k1", due_date=TODAY.isoformat(), period_id="evening")


def test_completion_inside_the_allowance_clears_the_open_miss():
    chore = _grace_chore("evening", 120)
    miss = _open_miss()
    coord = _grace_coord(chore, misses=[miss])
    comp = ChoreCompletion(chore_id="c1", child_id="k1", completed_at=_at(22, 30))
    coord.clear_mandatory_miss_on_completion(chore, comp)
    assert coord._stored_misses == []
    coord.storage.add_handled_mandatory.assert_not_called()
    coord.storage.async_save.assert_not_called()


def test_completion_after_the_allowance_keeps_the_miss():
    chore = _grace_chore("evening", 120)
    coord = _grace_coord(chore, misses=[_open_miss()])
    comp = ChoreCompletion(chore_id="c1", child_id="k1", completed_at=_at(23, 1))
    coord.clear_mandatory_miss_on_completion(chore, comp)
    assert len(coord._stored_misses) == 1


def test_backdated_or_bonus_completion_keeps_the_miss():
    chore = _grace_chore("evening", 120)
    coord = _grace_coord(chore, misses=[_open_miss()])
    coord.clear_mandatory_miss_on_completion(
        chore, ChoreCompletion(chore_id="c1", child_id="k1", completed_at=_at(21, 30), backdated=True)
    )
    coord.clear_mandatory_miss_on_completion(
        chore, ChoreCompletion(chore_id="c1", child_id="k1", completed_at=_at(21, 30), bonus_subtask_id="b1")
    )
    assert len(coord._stored_misses) == 1


def test_rejected_completion_raises_the_cleared_miss_again():
    from unittest.mock import patch

    import custom_components.taskmate.coord_mandatory as _mod

    chore = _grace_chore("evening", 120)
    coord = _grace_coord(chore, misses=[_open_miss()])
    coord.clear_mandatory_miss_on_completion(
        chore, ChoreCompletion(chore_id="c1", child_id="k1", completed_at=_at(22, 30))
    )
    assert coord._stored_misses == []
    # Rejected afterwards: the completion is gone, so the recheck owes it again.
    with patch.object(_mod.dt_util, "now", return_value=_at(23, 30)):
        assert run(coord.async_recheck_mandatory_miss("c1", "k1", TODAY)) == 1


def test_midnight_filter_skips_chores_without_allowance():
    """A miss postponed with no later period is not raised again at midnight."""
    coord = _grace_coord(_grace_chore("evening", 0))
    nxt = _at(0, 0, 5, day=TODAY + dt.timedelta(days=1))
    assert run(coord.async_detect_mandatory_misses("evening", TODAY, nxt, only_chores=set())) == 0
