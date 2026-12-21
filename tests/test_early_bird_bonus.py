"""Early-bird bonus: extra points for marking a chore done before a set time.

Per chore: ``early_bird_time`` (HH:MM, Home Assistant local time) and
``early_bird_points``. What counts is when the child marks the chore done, not
when a parent approves it. The bonus is paid on approval as its own
transaction line and comes back off when the chore is undone.
"""

from __future__ import annotations

import datetime as dt
from unittest.mock import AsyncMock

import pytest
import voluptuous as vol

from custom_components.taskmate import sensor as sensor_module
from custom_components.taskmate.coord_early_bird import early_bird_config
from custom_components.taskmate.models import Chore, ChoreCompletion, ChoreTime

from .test_boosts import _clock
from .test_completion_eligibility import _now, run
from .test_family_care import _family

EARLY = _now(hour=7)  # 07:00, before the 08:00 early-bird time
ON_THE_DOT = _now(hour=8)
LATE = _now(hour=9)


def _setup(**chore_fields):
    fields = {"early_bird_time": "08:00", "early_bird_points": 3, **chore_fields}
    coord, storage, mod, kid, chore = _family(**fields)
    coord._celebrate = AsyncMock()
    coord.badges = None
    return coord, storage, mod, kid, chore


def _points(storage, kid):
    return storage.get_child(kid.id).points


def _lines(storage, key):
    return [t for t in storage.get_points_transactions() if t.reason_key == key]


# ── the fields ───────────────────────────────────────────────────────────────


def test_off_by_default_and_absent_on_old_data():
    chore = Chore(name="Make bed", id="a")
    assert (chore.early_bird_time, chore.early_bird_points) == ("", 0)
    old = Chore.from_dict({"name": "Make bed", "id": "a", "points": 5})
    assert (old.early_bird_time, old.early_bird_points) == ("", 0)
    assert early_bird_config(old) is None
    comp = ChoreCompletion.from_dict({"chore_id": "a", "child_id": "c1", "completed_at": EARLY.isoformat()})
    assert comp.early_bird_points == 0
    # An ordinary completion stores no key for it.
    assert "early_bird_points" not in comp.to_dict()


def test_fields_round_trip_through_storage():
    chore = Chore(name="Make bed", id="a", early_bird_time="08:00", early_bird_points=3)
    again = Chore.from_dict(chore.to_dict())
    assert (again.early_bird_time, again.early_bird_points) == ("08:00", 3)
    comp = ChoreCompletion(chore_id="a", child_id="c1", completed_at=EARLY, early_bird_points=3)
    assert ChoreCompletion.from_dict(comp.to_dict()).early_bird_points == 3


@pytest.mark.parametrize(
    "fields",
    [
        {"early_bird_time": "08:00", "early_bird_points": 0},
        {"early_bird_time": "", "early_bird_points": 3},
        {"early_bird_time": "oops", "early_bird_points": 3},
        {"early_bird_time": "25:00", "early_bird_points": 3},
        {"early_bird_time": "08:00", "early_bird_points": 3, "task_type": "timed"},
        {
            "early_bird_time": "08:00",
            "early_bird_points": 3,
            "times": [ChoreTime(id="t1", start="07:00", end="09:00", points=1)],
        },
    ],
)
def test_needs_both_a_time_and_a_bonus_on_an_ordinary_chore(fields):
    assert early_bird_config(Chore(name="Make bed", id="a", **fields)) is None


def test_websocket_schema_accepts_and_bounds_the_fields():
    from custom_components.taskmate.websocket import _CHORE_EDITABLE_FIELDS, _chore_payload_schema

    assert {"early_bird_time", "early_bird_points"} <= _CHORE_EDITABLE_FIELDS
    schema = vol.Schema(_chore_payload_schema(require_name=True))
    assert schema({"name": "Bed", "early_bird_time": "8:00", "early_bird_points": 3})["early_bird_time"] == "08:00"
    assert schema({"name": "Bed", "early_bird_time": "", "early_bird_points": 0})["early_bird_time"] == ""
    for bad in ({"early_bird_time": "8am"}, {"early_bird_points": -1}, {"early_bird_points": 100000}):
        with pytest.raises(vol.Invalid):
            schema({"name": "Bed", **bad})


# ── earning it ───────────────────────────────────────────────────────────────


def test_feature_off_leaves_a_completion_exactly_as_before():
    coord, storage, mod, kid, chore = _setup(early_bird_time="", early_bird_points=0, requires_approval=False)
    with _clock(mod, EARLY):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
    assert comp.early_bird_points == 0 and comp.points_awarded == 5
    assert _points(storage, kid) == 5
    assert _lines(storage, "early_bird_bonus") == []
    assert "early_bird_points" not in comp.to_dict()


def test_done_before_the_time_pays_the_bonus_as_its_own_line():
    coord, storage, mod, kid, chore = _setup(requires_approval=False)
    with _clock(mod, EARLY):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
    # The chore's own award is untouched; the bonus rides beside it.
    assert comp.points_awarded == 5 and comp.early_bird_points == 3
    assert _points(storage, kid) == 8
    (line,) = _lines(storage, "early_bird_bonus")
    assert line.points == 3 and line.child_id == kid.id
    assert line.reason == "Early-bird bonus: Tidy room" and line.reason_params == {"name": "Tidy room"}


@pytest.mark.parametrize("when", [ON_THE_DOT, LATE])
def test_done_at_or_after_the_time_earns_no_bonus(when):
    coord, storage, mod, kid, chore = _setup(requires_approval=False)
    with _clock(mod, when):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
    assert comp.early_bird_points == 0 and _points(storage, kid) == 5
    assert _lines(storage, "early_bird_bonus") == []


def test_one_minute_before_still_counts():
    coord, storage, mod, kid, chore = _setup(requires_approval=False)
    with _clock(mod, ON_THE_DOT - dt.timedelta(seconds=1)):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
    assert comp.early_bird_points == 3


def test_counts_when_marked_done_not_when_approved():
    coord, storage, mod, kid, chore = _setup()
    with _clock(mod, EARLY):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
    # Stamped at once, paid nothing while it waits.
    assert comp.early_bird_points == 3 and not comp.approved
    assert _points(storage, kid) == 0 and _lines(storage, "early_bird_bonus") == []
    # Approved hours after the time has passed: still paid.
    with _clock(mod, LATE + dt.timedelta(hours=6)):
        run(coord.async_approve_chore(comp.id))
    assert _points(storage, kid) == 8
    assert [t.points for t in _lines(storage, "early_bird_bonus")] == [3]


def test_marked_done_late_but_approved_next_morning_earns_nothing():
    coord, storage, mod, kid, chore = _setup()
    with _clock(mod, LATE):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
    with _clock(mod, EARLY + dt.timedelta(days=1)):
        run(coord.async_approve_chore(comp.id))
    assert _points(storage, kid) == 5 and _lines(storage, "early_bird_bonus") == []


def test_the_bonus_stamped_at_completion_survives_a_later_edit():
    coord, storage, mod, kid, chore = _setup()
    with _clock(mod, EARLY):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
    chore.early_bird_points = 50
    storage.update_chore(chore)
    with _clock(mod, LATE):
        run(coord.async_approve_chore(comp.id))
    assert _points(storage, kid) == 8


def test_a_parent_setting_the_price_still_pays_the_bonus_beside_it():
    coord, storage, mod, kid, chore = _setup()
    with _clock(mod, EARLY):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
    with _clock(mod, LATE):
        run(coord.async_approve_chore(comp.id, points=2))
    assert _points(storage, kid) == 5  # 2 + 3


def test_only_the_first_early_completion_of_the_day_earns_it():
    coord, storage, mod, kid, chore = _setup(requires_approval=False, daily_limit=3)
    with _clock(mod, EARLY):
        first = run(coord.async_complete_chore(chore.id, kid.id))
        second = run(coord.async_complete_chore(chore.id, kid.id))
    assert (first.early_bird_points, second.early_bird_points) == (3, 0)
    assert _points(storage, kid) == 13
    # A new day earns it again.
    with _clock(mod, EARLY + dt.timedelta(days=1)):
        third = run(coord.async_complete_chore(chore.id, kid.id))
    assert third.early_bird_points == 3


def test_a_job_logged_afterwards_for_an_earlier_day_earns_nothing():
    coord, storage, mod, kid, chore = _setup(requires_approval=False)
    with _clock(mod, EARLY):
        comp = run(coord.async_complete_chore_on_date(chore.id, kid.id, (EARLY - dt.timedelta(days=1)).date()))
    assert comp.early_bird_points == 0 and _lines(storage, "early_bird_bonus") == []


# ── taking it back ───────────────────────────────────────────────────────────


def test_a_child_undoing_the_chore_gives_the_bonus_back():
    coord, storage, mod, kid, chore = _setup(requires_approval=False)
    storage.set_setting("chore_undo_seconds", 600)
    with _clock(mod, EARLY):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
        assert _points(storage, kid) == 8
        run(coord.async_undo_chore(comp.id))
    child = storage.get_child(kid.id)
    assert child.points == 0 and child.total_points_earned == 0
    (line,) = _lines(storage, "early_bird_bonus_reversed")
    assert line.points == -3 and line.reason == "Early-bird bonus reversed: Tidy room"
    assert [c for c in storage.get_completions() if c.id == comp.id] == []


def test_undo_is_refused_once_the_bonus_has_been_spent():
    from tests.conftest import FakeServiceValidationError

    coord, storage, mod, kid, chore = _setup(requires_approval=False)
    storage.set_setting("chore_undo_seconds", 600)
    with _clock(mod, EARLY):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
        child = storage.get_child(kid.id)
        child.points = 6  # two of the eight are gone
        storage.update_child(child)
        with pytest.raises(FakeServiceValidationError) as refused:
            run(coord.async_undo_chore(comp.id))
    assert refused.value.translation_key == "undo_points_spent"


def test_undoing_a_pending_completion_takes_nothing():
    coord, storage, mod, kid, chore = _setup()
    storage.set_setting("chore_undo_seconds", 600)
    with _clock(mod, EARLY):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
        run(coord.async_undo_chore(comp.id))
    assert _points(storage, kid) == 0
    assert _lines(storage, "early_bird_bonus_reversed") == []


def test_rejecting_an_approved_completion_takes_the_bonus_back():
    coord, storage, mod, kid, chore = _setup(requires_approval=False)
    with _clock(mod, EARLY):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
    with _clock(mod, LATE):
        run(coord.async_reject_chore(comp.id))
    assert _points(storage, kid) == 0
    assert [t.points for t in _lines(storage, "early_bird_bonus_reversed")] == [-3]


def test_undoing_an_approval_takes_it_back_and_approving_again_pays_it_once():
    coord, storage, mod, kid, chore = _setup()
    with _clock(mod, EARLY):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
    with _clock(mod, LATE):
        run(coord.async_approve_chore(comp.id))
        assert _points(storage, kid) == 8
        run(coord.async_undo_chore_approval(comp.id))
        assert _points(storage, kid) == 0
        pending = next(c for c in storage.get_completions() if c.id == comp.id)
        assert not pending.approved and pending.early_bird_points == 3
        run(coord.async_approve_chore(comp.id))
    assert _points(storage, kid) == 8
    assert [t.points for t in _lines(storage, "early_bird_bonus")] == [3, 3]
    assert [t.points for t in _lines(storage, "early_bird_bonus_reversed")] == [-3]


def test_after_an_undo_the_chore_can_earn_the_bonus_again():
    coord, storage, mod, kid, chore = _setup(requires_approval=False)
    storage.set_setting("chore_undo_seconds", 600)
    with _clock(mod, EARLY):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
        run(coord.async_undo_chore(comp.id))
        again = run(coord.async_complete_chore(chore.id, kid.id))
    assert again.early_bird_points == 3 and _points(storage, kid) == 8


def test_the_bonus_line_cannot_be_undone_on_its_own():
    from tests.conftest import FakeServiceValidationError

    coord, storage, mod, kid, chore = _setup(requires_approval=False)
    with _clock(mod, EARLY):
        run(coord.async_complete_chore(chore.id, kid.id))
        (line,) = _lines(storage, "early_bird_bonus")
        with pytest.raises(FakeServiceValidationError) as refused:
            run(coord.async_undo_transaction(line.id))
    assert refused.value.translation_key == "undo_not_undoable"
    assert _points(storage, kid) == 8


# ── what the cards get ───────────────────────────────────────────────────────


def _chore_records(**chore_fields):
    coord, storage, _mod, _kid, chore = _family(**chore_fields)
    coord.data = {"chores": storage.get_chores(), "children": storage.get_children()}
    records = sensor_module._build_chores_list(coord, {"chores": coord.data["chores"], "hass": coord.hass})
    return next(r for r in records if r["id"] == chore.id)


def test_chores_sensor_carries_the_fields_only_when_the_bonus_is_on():
    off = _chore_records()
    half = _chore_records(early_bird_time="08:00")
    on = _chore_records(early_bird_time="08:00", early_bird_points=3)
    assert "early_bird_time" not in off and "early_bird_points" not in off
    assert "early_bird_time" not in half and "early_bird_points" not in half
    assert (on["early_bird_time"], on["early_bird_points"]) == ("08:00", 3)
    # Switching it on adds those two keys and nothing else.
    assert set(on) - set(off) == {"early_bird_time", "early_bird_points"}
