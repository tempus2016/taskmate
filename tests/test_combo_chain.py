"""Combo chain: a fixed bonus for finishing several chores close together.

Family-wide and off by default. A child's first chore starts a chain and its
clock; each different chore marked done before the clock runs out adds a link.
The chore that makes the chain long enough earns the bonus, which is paid as
its own transaction line once every chore in the chain is approved and comes
back off when one of them is undone or rejected.
"""

from __future__ import annotations

import datetime as dt
from unittest.mock import AsyncMock

import pytest
import voluptuous as vol

from custom_components.taskmate.coord_combo import COMBO_INT_SETTINGS, combo_settings
from custom_components.taskmate.models import ChoreCompletion

from .test_boosts import _clock
from .test_completion_eligibility import _now, run
from .test_family_care import _family

T0 = _now(hour=12)


def _mins(n):
    return T0 + dt.timedelta(minutes=n)


def _setup(on=True, approval=False, chores=4, **settings):
    """A child and ``chores`` chores (auto-approved unless ``approval``)."""
    coord, storage, mod, kid, first = _family(requires_approval=approval, daily_limit=5)
    coord._celebrate = AsyncMock()
    coord.badges = None
    jobs = [first]
    with _clock(mod, T0):
        for i in range(1, chores):
            job = run(
                coord.async_add_chore(f"Job {i}", points=5, requires_approval=approval, schedule_mode="specific_days")
            )
            job.daily_limit = 5
            storage.update_chore(job)
            jobs.append(job)
    if on:
        storage.set_setting("combo_chain_enabled", True)
    for key, value in settings.items():
        storage.set_setting(f"combo_chain_{key}", value)
    return coord, storage, mod, kid, jobs


def _do(coord, mod, kid, chore, when, **kwargs):
    with _clock(mod, when):
        return run(coord.async_complete_chore(chore.id, kid.id, **kwargs))


def _points(storage, kid):
    return storage.get_child(kid.id).points


def _lines(storage, key):
    return [t for t in storage.get_points_transactions() if t.reason_key == key]


def _stored(storage, comp):
    return next(c for c in storage.get_completions() if c.id == comp.id)


def _state(coord, mod, when):
    with _clock(mod, when):
        return coord.combo_state()


# ── the settings and the fields ──────────────────────────────────────────────


def test_off_by_default_with_the_spec_defaults():
    _coord, storage, _mod, _kid, _jobs = _setup(on=False)
    assert combo_settings(storage) is None
    storage.set_setting("combo_chain_enabled", True)
    assert combo_settings(storage) == {"length": 3, "window": 30, "bonus": 5, "cap": 2}


def test_settings_are_clamped_and_survive_rubbish():
    _coord, storage, _mod, _kid, _jobs = _setup(length=99, window="abc", bonus=0, daily_cap=float("inf"))
    assert combo_settings(storage) == {"length": 10, "window": 30, "bonus": 1, "cap": 2}


def test_old_completions_load_without_the_fields_and_store_none():
    comp = ChoreCompletion.from_dict({"chore_id": "a", "child_id": "c1", "completed_at": T0.isoformat()})
    assert (comp.combo_id, comp.combo_points, comp.combo_paid) == ("", 0, False)
    assert not {"combo_id", "combo_points", "combo_paid"} & set(comp.to_dict())
    link = ChoreCompletion(chore_id="a", child_id="c1", completed_at=T0, combo_id="x1")
    assert "combo_points" not in link.to_dict() and link.to_dict()["combo_id"] == "x1"
    last = ChoreCompletion(chore_id="a", child_id="c1", completed_at=T0, combo_id="x1", combo_points=5, combo_paid=True)
    again = ChoreCompletion.from_dict(last.to_dict())
    assert (again.combo_id, again.combo_points, again.combo_paid) == ("x1", 5, True)


def test_settings_schema_accepts_and_bounds_the_keys():
    from custom_components.taskmate.websocket import _SUBKEY_SETTINGS, _UPDATE_SETTINGS_SCHEMA

    assert {"combo_chain_enabled", *COMBO_INT_SETTINGS} <= _SUBKEY_SETTINGS
    schema = vol.Schema(_UPDATE_SETTINGS_SCHEMA, extra=vol.ALLOW_EXTRA)
    ok = schema(
        {
            "type": "taskmate/update_settings",
            "combo_chain_enabled": True,
            "combo_chain_length": "4",
            "combo_chain_window": 45,
            "combo_chain_bonus": 8,
            "combo_chain_daily_cap": 1,
        }
    )
    assert ok["combo_chain_length"] == 4
    for bad in (
        {"combo_chain_length": 1},
        {"combo_chain_length": 11},
        {"combo_chain_window": 0},
        {"combo_chain_bonus": 0},
        {"combo_chain_bonus": 100000},
        {"combo_chain_daily_cap": 0},
        {"combo_chain_enabled": "yes"},
    ):
        with pytest.raises(vol.Invalid):
            schema({"type": "taskmate/update_settings", **bad})


# ── feature off ──────────────────────────────────────────────────────────────


def test_feature_off_leaves_everything_as_before():
    coord, storage, mod, kid, jobs = _setup(on=False)
    comps = [_do(coord, mod, kid, job, _mins(i)) for i, job in enumerate(jobs[:3])]
    assert all(c.combo_id == "" and c.combo_points == 0 for c in comps)
    assert all("combo_id" not in c.to_dict() for c in storage.get_completions())
    assert _points(storage, kid) == 15
    assert _lines(storage, "combo_bonus") == []
    assert _state(coord, mod, _mins(3)) == {}


# ── earning it ───────────────────────────────────────────────────────────────


def test_three_chores_inside_the_window_pay_one_bonus_as_its_own_line():
    coord, storage, mod, kid, jobs = _setup()
    a = _do(coord, mod, kid, jobs[0], _mins(0))
    b = _do(coord, mod, kid, jobs[1], _mins(10))
    assert _points(storage, kid) == 10 and _lines(storage, "combo_bonus") == []
    c = _do(coord, mod, kid, jobs[2], _mins(29))
    assert a.combo_id and a.combo_id == b.combo_id == c.combo_id
    assert (a.combo_points, b.combo_points, c.combo_points) == (0, 0, 5)
    # Each chore's own award is untouched; the bonus rides beside them.
    assert [x.points_awarded for x in (a, b, c)] == [5, 5, 5]
    assert _points(storage, kid) == 20
    (line,) = _lines(storage, "combo_bonus")
    assert line.points == 5 and line.child_id == kid.id
    assert line.reason == "Combo bonus: 3 in a row" and line.reason_params == {"count": 3}
    assert _stored(storage, c).combo_paid is True


def test_the_clock_runs_from_the_first_chore_and_a_late_one_starts_again():
    coord, storage, mod, kid, jobs = _setup()
    a = _do(coord, mod, kid, jobs[0], _mins(0))
    b = _do(coord, mod, kid, jobs[1], _mins(20))
    # Exactly 30 minutes after the first: too late for that chain.
    c = _do(coord, mod, kid, jobs[2], _mins(30))
    assert a.combo_id == b.combo_id != c.combo_id and c.combo_id
    assert c.combo_points == 0 and _lines(storage, "combo_bonus") == []
    assert _points(storage, kid) == 15


def test_after_a_bonus_the_next_chore_starts_a_new_chain():
    coord, storage, mod, kid, jobs = _setup(length=2)
    a = _do(coord, mod, kid, jobs[0], _mins(0))
    b = _do(coord, mod, kid, jobs[1], _mins(1))
    c = _do(coord, mod, kid, jobs[2], _mins(2))
    d = _do(coord, mod, kid, jobs[3], _mins(3))
    assert a.combo_id == b.combo_id != c.combo_id == d.combo_id
    assert [x.combo_points for x in (a, b, c, d)] == [0, 5, 0, 5]
    assert _points(storage, kid) == 30


def test_one_chore_done_several_times_cannot_fill_the_chain():
    coord, storage, mod, kid, jobs = _setup()
    first = _do(coord, mod, kid, jobs[0], _mins(0))
    again = [_do(coord, mod, kid, jobs[0], _mins(i)) for i in (1, 2, 3)]
    assert first.combo_id and all(c.combo_id == "" for c in again)
    assert _lines(storage, "combo_bonus") == []
    assert _state(coord, mod, _mins(4))[kid.id]["count"] == 1
    # Two other chores still finish the chain the first one started.
    _do(coord, mod, kid, jobs[1], _mins(5))
    last = _do(coord, mod, kid, jobs[2], _mins(6))
    assert last.combo_points == 5 and last.combo_id == first.combo_id


def test_the_bonus_is_fixed_and_no_multiplier_touches_it():
    coord, storage, mod, kid, jobs = _setup(length=2, bonus=7)
    storage.set_setting("weekend_multiplier", "3.0")
    saturday = _now(day=23)
    _do(coord, mod, kid, jobs[0], saturday)
    _do(coord, mod, kid, jobs[1], saturday + dt.timedelta(minutes=1))
    assert [t.points for t in _lines(storage, "combo_bonus")] == [7]


def test_the_daily_cap_stops_new_chains_and_rolls_over_at_local_midnight():
    coord, storage, mod, kid, jobs = _setup(length=2, daily_cap=1)
    _do(coord, mod, kid, jobs[0], _mins(0))
    _do(coord, mod, kid, jobs[1], _mins(1))
    # The day's one chain is used: nothing more is stamped or shown.
    c = _do(coord, mod, kid, jobs[2], _mins(2))
    d = _do(coord, mod, kid, jobs[3], _mins(3))
    assert c.combo_id == "" and d.combo_id == ""
    assert _state(coord, mod, _mins(4)) == {}
    assert [t.points for t in _lines(storage, "combo_bonus")] == [5]
    # Tomorrow it can be earned again.
    tomorrow = T0 + dt.timedelta(days=1)
    e = _do(coord, mod, kid, jobs[0], tomorrow)
    f = _do(coord, mod, kid, jobs[1], tomorrow + dt.timedelta(minutes=1))
    assert e.combo_id and f.combo_points == 5
    assert [t.points for t in _lines(storage, "combo_bonus")] == [5, 5]


def test_a_chain_across_midnight_counts_on_the_day_it_finishes():
    coord, storage, mod, kid, jobs = _setup(length=2, daily_cap=1)
    late = _now(hour=23) + dt.timedelta(minutes=50)
    _do(coord, mod, kid, jobs[0], late - dt.timedelta(hours=2))
    _do(coord, mod, kid, jobs[1], late - dt.timedelta(hours=2) + dt.timedelta(minutes=1))
    # Capped for today, so 23:50 starts nothing; 00:05 starts tomorrow's chain.
    assert _do(coord, mod, kid, jobs[2], late).combo_id == ""
    a = _do(coord, mod, kid, jobs[0], late + dt.timedelta(minutes=15))
    b = _do(coord, mod, kid, jobs[1], late + dt.timedelta(minutes=16))
    assert a.combo_id and b.combo_points == 5


# ── approval ─────────────────────────────────────────────────────────────────


def test_counts_when_marked_done_and_pays_when_the_last_chore_is_approved():
    coord, storage, mod, kid, jobs = _setup(approval=True)
    comps = [_do(coord, mod, kid, job, _mins(i)) for i, job in enumerate(jobs[:3])]
    assert comps[2].combo_points == 5 and _points(storage, kid) == 0
    # Approved hours later and out of order: the last approval pays.
    later = _mins(300)
    with _clock(mod, later):
        run(coord.async_approve_chore(comps[2].id))
        run(coord.async_approve_chore(comps[0].id))
        assert _lines(storage, "combo_bonus") == []
        run(coord.async_approve_chore(comps[1].id))
    assert _points(storage, kid) == 20
    assert [t.points for t in _lines(storage, "combo_bonus")] == [5]
    assert _stored(storage, comps[2]).combo_paid is True


def test_an_auto_approved_chore_in_the_chain_waits_for_the_others():
    coord, storage, mod, kid, jobs = _setup(approval=True)
    jobs[2].requires_approval = False
    storage.update_chore(jobs[2])
    a = _do(coord, mod, kid, jobs[0], _mins(0))
    b = _do(coord, mod, kid, jobs[1], _mins(1))
    c = _do(coord, mod, kid, jobs[2], _mins(2))
    # The auto-approved chore finished the chain, but two are still waiting.
    assert c.approved and c.combo_points == 5
    assert _points(storage, kid) == 5 and _lines(storage, "combo_bonus") == []
    with _clock(mod, _mins(60)):
        run(coord.async_approve_chore(a.id))
        run(coord.async_approve_chore(b.id))
    assert _points(storage, kid) == 20


def test_approve_all_pays_the_bonus_once():
    coord, storage, mod, kid, jobs = _setup(approval=True)
    comps = [_do(coord, mod, kid, job, _mins(i)) for i, job in enumerate(jobs[:3])]
    with _clock(mod, _mins(60)):
        run(coord.async_approve_chores_bulk([c.id for c in comps]))
    assert _points(storage, kid) == 20
    assert [t.points for t in _lines(storage, "combo_bonus")] == [5]


def test_the_bonus_fixed_at_completion_survives_a_settings_change():
    coord, storage, mod, kid, jobs = _setup(approval=True)
    comps = [_do(coord, mod, kid, job, _mins(i)) for i, job in enumerate(jobs[:3])]
    storage.set_setting("combo_chain_bonus", 50)
    storage.set_setting("combo_chain_enabled", False)
    with _clock(mod, _mins(60)):
        for comp in comps:
            run(coord.async_approve_chore(comp.id))
    assert [t.points for t in _lines(storage, "combo_bonus")] == [5]


# ── who and what counts ──────────────────────────────────────────────────────


def test_a_parent_ticking_for_the_child_is_not_a_link():
    coord, storage, mod, kid, jobs = _setup()
    a = _do(coord, mod, kid, jobs[0], _mins(0))
    b = _do(coord, mod, kid, jobs[1], _mins(1), as_parent=True)
    assert a.combo_id and b.combo_id == ""
    # It does not break the chain either.
    _do(coord, mod, kid, jobs[2], _mins(2))
    d = _do(coord, mod, kid, jobs[3], _mins(3))
    assert d.combo_points == 5 and d.combo_id == a.combo_id


def test_parent_did_it_for_everyone_is_not_a_link():
    coord, storage, mod, kid, jobs = _setup(length=2)
    _do(coord, mod, kid, jobs[0], _mins(0))
    with _clock(mod, _mins(1)):
        done = run(coord.async_parent_complete_chore(jobs[1].id))
    assert done.combo_id == "" and _lines(storage, "combo_bonus") == []
    assert _state(coord, mod, _mins(2))[kid.id]["count"] == 1


def test_a_job_logged_for_an_earlier_day_is_not_a_link():
    coord, storage, mod, kid, jobs = _setup(length=2)
    with _clock(mod, T0):
        comp = run(coord.async_complete_chore_on_date(jobs[0].id, kid.id, (T0 - dt.timedelta(days=1)).date()))
    assert comp.combo_id == ""


def test_a_bonus_subtask_is_not_a_link():
    from custom_components.taskmate.models import BonusSubTask

    coord, storage, mod, kid, jobs = _setup(length=2)
    jobs[0].bonus_subtasks = [BonusSubTask(id="s1", name="Under the bed", points=1)]
    storage.update_chore(jobs[0])
    _do(coord, mod, kid, jobs[0], _mins(0))
    with _clock(mod, _mins(1)):
        extra = run(coord.async_complete_bonus_subtask(jobs[0].id, "s1", kid.id))
    assert extra.combo_id == "" and _lines(storage, "combo_bonus") == []
    assert _state(coord, mod, _mins(2))[kid.id]["count"] == 1


def test_each_child_has_their_own_chain():
    coord, storage, mod, kid, jobs = _setup(length=2)
    with _clock(mod, T0):
        leo = run(coord.async_add_child("Leo"))
    a = _do(coord, mod, kid, jobs[0], _mins(0))
    b = _do(coord, mod, leo, jobs[1], _mins(1))
    assert a.combo_id != b.combo_id and b.combo_points == 0
    assert _lines(storage, "combo_bonus") == []


# ── taking it back ───────────────────────────────────────────────────────────


def test_undoing_the_last_chore_gives_the_bonus_back_and_it_can_be_earned_again():
    coord, storage, mod, kid, jobs = _setup()
    storage.set_setting("chore_undo_seconds", 600)
    _do(coord, mod, kid, jobs[0], _mins(0))
    _do(coord, mod, kid, jobs[1], _mins(1))
    c = _do(coord, mod, kid, jobs[2], _mins(2))
    assert _points(storage, kid) == 20
    with _clock(mod, _mins(3)):
        run(coord.async_undo_chore(c.id))
    child = storage.get_child(kid.id)
    assert child.points == 10 and child.total_points_earned == 10
    (line,) = _lines(storage, "combo_bonus_reversed")
    assert line.points == -5 and line.reason == "Combo bonus reversed: 3 in a row"
    # The chain is running again at 2 of 3; another chore finishes it.
    assert _state(coord, mod, _mins(4))[kid.id]["count"] == 2
    again = _do(coord, mod, kid, jobs[3], _mins(5))
    assert again.combo_points == 5 and _points(storage, kid) == 20


def test_undoing_an_earlier_chore_of_a_paid_chain_takes_the_bonus_back_once():
    coord, storage, mod, kid, jobs = _setup()
    storage.set_setting("chore_undo_seconds", 3600)
    a = _do(coord, mod, kid, jobs[0], _mins(0))
    b = _do(coord, mod, kid, jobs[1], _mins(1))
    c = _do(coord, mod, kid, jobs[2], _mins(2))
    with _clock(mod, _mins(40)):
        run(coord.async_undo_chore(a.id))
        assert _points(storage, kid) == 10
        # The chain is a chore short: its finishing stamp is gone for good.
        assert _stored(storage, c).combo_points == 0 and _stored(storage, c).combo_paid is False
        run(coord.async_undo_chore(b.id))
    assert _points(storage, kid) == 5
    assert [t.points for t in _lines(storage, "combo_bonus_reversed")] == [-5]


def test_undo_is_refused_once_the_bonus_has_been_spent():
    from tests.conftest import FakeServiceValidationError

    coord, storage, mod, kid, jobs = _setup()
    storage.set_setting("chore_undo_seconds", 600)
    a = _do(coord, mod, kid, jobs[0], _mins(0))
    _do(coord, mod, kid, jobs[1], _mins(1))
    _do(coord, mod, kid, jobs[2], _mins(2))
    child = storage.get_child(kid.id)
    child.points = 8  # undoing the first chore owes its 5 and the chain's 5
    storage.update_child(child)
    with _clock(mod, _mins(3)), pytest.raises(FakeServiceValidationError) as refused:
        run(coord.async_undo_chore(a.id))
    assert refused.value.translation_key == "undo_points_spent"


def test_rejecting_a_waiting_chore_means_the_chain_never_pays():
    coord, storage, mod, kid, jobs = _setup(approval=True)
    comps = [_do(coord, mod, kid, job, _mins(i)) for i, job in enumerate(jobs[:3])]
    with _clock(mod, _mins(60)):
        run(coord.async_approve_chore(comps[0].id))
        run(coord.async_reject_chore(comps[1].id))
        run(coord.async_approve_chore(comps[2].id))
    assert _points(storage, kid) == 10
    assert _lines(storage, "combo_bonus") == [] and _lines(storage, "combo_bonus_reversed") == []
    # A chain that lost a chore does not use up one of the day's bonuses.
    assert coord._combo_finished_on(coord._combo_chains(kid.id), T0.date()) == 0


def test_rejecting_a_chore_after_the_bonus_was_paid_takes_it_back():
    coord, storage, mod, kid, jobs = _setup()
    _do(coord, mod, kid, jobs[0], _mins(0))
    b = _do(coord, mod, kid, jobs[1], _mins(1))
    _do(coord, mod, kid, jobs[2], _mins(2))
    with _clock(mod, _mins(120)):
        run(coord.async_reject_chore(b.id))
    assert _points(storage, kid) == 10
    assert [t.points for t in _lines(storage, "combo_bonus_reversed")] == [-5]


def test_undoing_an_approval_takes_it_back_and_approving_again_pays_it_once():
    coord, storage, mod, kid, jobs = _setup(approval=True)
    comps = [_do(coord, mod, kid, job, _mins(i)) for i, job in enumerate(jobs[:3])]
    with _clock(mod, _mins(60)):
        for comp in comps:
            run(coord.async_approve_chore(comp.id))
        assert _points(storage, kid) == 20
        run(coord.async_undo_chore_approval(comps[2].id))
        assert _points(storage, kid) == 10
        waiting = _stored(storage, comps[2])
        assert not waiting.approved and waiting.combo_points == 5 and waiting.combo_paid is False
        run(coord.async_undo_chore_approval(comps[0].id))
        assert _points(storage, kid) == 5
        run(coord.async_approve_chore(comps[0].id))
        assert _points(storage, kid) == 10
        run(coord.async_approve_chore(comps[2].id))
    assert _points(storage, kid) == 20
    assert [t.points for t in _lines(storage, "combo_bonus")] == [5, 5]
    assert [t.points for t in _lines(storage, "combo_bonus_reversed")] == [-5]


def test_the_bonus_line_cannot_be_undone_on_its_own():
    from tests.conftest import FakeServiceValidationError

    coord, storage, mod, kid, jobs = _setup(length=2)
    _do(coord, mod, kid, jobs[0], _mins(0))
    _do(coord, mod, kid, jobs[1], _mins(1))
    (line,) = _lines(storage, "combo_bonus")
    with _clock(mod, _mins(2)), pytest.raises(FakeServiceValidationError) as refused:
        run(coord.async_undo_transaction(line.id))
    assert refused.value.translation_key == "undo_not_undoable"
    assert _points(storage, kid) == 15


# ── what the cards get ───────────────────────────────────────────────────────


def test_the_sensor_block_is_there_only_while_a_chain_is_running():
    coord, storage, mod, kid, jobs = _setup()
    assert _state(coord, mod, T0) == {}
    _do(coord, mod, kid, jobs[0], _mins(0))
    _do(coord, mod, kid, jobs[1], _mins(12))
    assert _state(coord, mod, _mins(12)) == {
        kid.id: {"count": 2, "length": 3, "bonus": 5, "ends_at": _mins(30).isoformat()}
    }
    # The clock ran out: the block goes.
    assert _state(coord, mod, _mins(30)) == {}
    # Finished chains show nothing either.
    _do(coord, mod, kid, jobs[0], _mins(40))
    _do(coord, mod, kid, jobs[1], _mins(41))
    _do(coord, mod, kid, jobs[2], _mins(42))
    assert _state(coord, mod, _mins(43)) == {}
    # Switched off mid-chain: gone at once.
    _do(coord, mod, kid, jobs[3], _mins(44))
    assert kid.id in _state(coord, mod, _mins(45))
    storage.set_setting("combo_chain_enabled", False)
    assert _state(coord, mod, _mins(45)) == {}


def test_the_overview_sensor_carries_the_block_only_when_there_is_one():
    import pathlib

    src = (pathlib.Path(__file__).resolve().parent.parent / "custom_components" / "taskmate" / "sensor.py").read_text(
        encoding="utf-8"
    )
    assert '**({"combo_chains": combos} if (combos := self.coordinator.combo_state()) else {})' in src
    # Not recorded: it changes with every chore and is no use in history.
    assert '"combo_chains",' in src.split("_unrecorded_attributes = frozenset(")[1].split(")")[0]
