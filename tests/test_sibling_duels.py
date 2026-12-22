"""Sibling duels: two children race to finish more chores by a deadline."""

from __future__ import annotations

import datetime as dt
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import voluptuous as vol

from custom_components.taskmate import sensor as sensor_module
from custom_components.taskmate.coord_duels import DUEL_APPROVAL_GRACE_HOURS, DUEL_STAKE_MAX
from custom_components.taskmate.errors import TaskMateError
from custom_components.taskmate.websocket import _UPDATE_SETTINGS_SCHEMA

from .test_completion_eligibility import UTC, _make_system, _now, run

# 2024-03-20 is a Wednesday; "today" ends at the 21st 00:00, "week" on Monday the 25th 00:00.
MIDNIGHT = dt.datetime(2024, 3, 21, 0, 0, tzinfo=UTC)
MONDAY = dt.datetime(2024, 3, 25, 0, 0, tzinfo=UTC)


def _system(points=50, enabled=True, max_stake=20, approval=False):
    coord, storage, mod = _make_system()
    coord.notifications = AsyncMock()
    coord.notifications._has_outstanding_chores_today = lambda _cid: True
    coord.hass.bus = MagicMock()
    coord.badges = None
    with patch.object(mod.dt_util, "now", return_value=_now()):
        mia = run(coord.async_add_child("Mia"))
        leo = run(coord.async_add_child("Leo"))
        sam = run(coord.async_add_child("Sam"))
    for kid in (mia, leo, sam):
        kid.points = points
        storage.update_child(kid)
    if enabled:
        storage.set_setting("duels_enabled", True)
    storage.set_setting("duel_max_stake", max_stake)
    if approval:
        storage.set_setting("duel_parent_approval", True)
    return coord, storage, mod, mia, leo, sam


def _at(mod, when):
    return patch.object(mod.dt_util, "now", return_value=when)


def _start(coord, mod, a, b, length="today", stake=10, when=None):
    with _at(mod, when or _now()):
        return run(coord.async_start_duel(a.id, b.id, length, stake))


def _accept(coord, mod, duel, child, when=None):
    with _at(mod, when or _now()):
        return run(coord.async_accept_duel(duel["id"], child.id))


def _chore(coord, mod, child, name, when, approval=False):
    """A fresh chore done by ``child`` at ``when``. Returns its completion."""
    with _at(mod, when):
        chore = run(coord.async_add_chore(name, points=5, requires_approval=approval))
        run(coord.async_complete_chore(chore.id, child.id))
    return next(c for c in coord.storage.get_completions() if c.chore_id == chore.id and c.child_id == child.id)


def _tick(coord, mod, when):
    with _at(mod, when):
        return run(coord.async_check_duels())


def _points(storage, child):
    return storage.get_child(child.id).points


def _reasons(storage, child):
    return [(t.reason, t.points) for t in storage.get_points_transactions() if t.child_id == child.id]


def _fired(coord, name):
    return [c.args[1] for c in coord.hass.bus.async_fire.call_args_list if c.args[0] == name]


def _race(stake=10, length="today"):
    """An accepted duel between Mia and Leo."""
    coord, storage, mod, mia, leo, sam = _system()
    duel = _start(coord, mod, mia, leo, length=length, stake=stake)
    _accept(coord, mod, duel, leo)
    return coord, storage, mod, mia, leo, sam, duel


class TestOffByDefault:
    def test_nothing_is_published_and_nothing_starts(self):
        coord, storage, mod, mia, leo, _sam = _system(enabled=False)
        assert coord.duels_enabled() is False
        assert coord.duels_state() is None
        with pytest.raises(TaskMateError) as err:
            _start(coord, mod, mia, leo)
        assert err.value.translation_key == "duels_off"
        assert _points(storage, mia) == 50 and "duels" not in storage.data

    def test_old_data_loads_with_no_duels(self):
        coord, storage, mod, *_ = _system(enabled=False)
        assert "duels" not in storage.data
        coord.async_refresh.reset_mock()
        assert _tick(coord, mod, MIDNIGHT) == 0
        coord.async_refresh.assert_not_awaited()
        assert "duels" not in storage.data

    def test_the_rewards_sensor_gains_no_attribute(self):
        coord, _storage, mod, *_ = _system(enabled=False)
        sensor = object.__new__(sensor_module.TaskMateRewardsSensor)
        sensor.coordinator = coord
        with _at(mod, _now()):
            assert "duels" not in sensor._build_attributes()

    def test_the_rewards_sensor_carries_the_settings_while_on(self):
        coord, _storage, mod, mia, leo, _sam = _system(approval=True)
        sensor = object.__new__(sensor_module.TaskMateRewardsSensor)
        sensor.coordinator = coord
        with _at(mod, _now()):
            assert sensor._build_attributes()["duels"] == {"max_stake": 20, "parent_approval": True}
            duel = run(coord.async_start_duel(mia.id, leo.id, "today", 5))
            (row,) = sensor._build_attributes()["duels"]["list"]
        assert row["id"] == duel["id"] and row["status"] == "pending" and row["stake"] == 5
        assert "duels" in sensor_module.TaskMateRewardsSensor._unrecorded_attributes

    def test_switched_off_with_a_duel_open_it_still_shows_and_settles(self):
        coord, storage, mod, mia, _leo, _sam, _duel = _race()
        storage.set_setting("duels_enabled", False)
        with _at(mod, _now()):
            state = coord.duels_state()
        assert state["off"] is True and "max_stake" not in state and len(state["list"]) == 1
        _chore(coord, mod, mia, "Bins", _now(hour=13))
        assert _tick(coord, mod, MIDNIGHT) == 1
        assert _points(storage, mia) == 50 + 5 + 10


class TestStarting:
    def test_the_challengers_stake_is_held_at_once(self):
        coord, storage, mod, mia, leo, _sam = _system()
        duel = _start(coord, mod, mia, leo, stake=10)
        assert duel["status"] == "pending" and duel["ends_at"] == MIDNIGHT.isoformat()
        assert _points(storage, mia) == 40 and _points(storage, leo) == 50
        assert _reasons(storage, mia) == [("Duel stake: vs Leo", -10)]
        txn = storage.get_points_transactions()[-1]
        assert txn.reason_key == "duel_stake" and txn.reason_params == {"name": "Leo"}

    def test_a_week_duel_ends_on_sunday_night(self):
        coord, _storage, mod, mia, leo, _sam = _system()
        assert _start(coord, mod, mia, leo, length="week")["ends_at"] == MONDAY.isoformat()

    def test_a_stake_of_nothing_moves_no_points(self):
        coord, storage, mod, mia, leo, _sam = _system()
        duel = _start(coord, mod, mia, leo, stake=0)
        _accept(coord, mod, duel, leo)
        assert storage.get_points_transactions() == []

    @pytest.mark.parametrize("stake", [-1, 21])
    def test_the_stake_stays_inside_the_parents_cap(self, stake):
        coord, _storage, mod, mia, leo, _sam = _system(max_stake=20)
        with pytest.raises(TaskMateError) as err:
            _start(coord, mod, mia, leo, stake=stake)
        assert err.value.translation_key == "duel_stake_range"
        assert err.value.translation_placeholders == {"max": "20"}

    def test_not_enough_points_names_the_child(self):
        coord, storage, mod, mia, leo, _sam = _system(points=5)
        with pytest.raises(TaskMateError) as err:
            _start(coord, mod, mia, leo, stake=10)
        assert err.value.translation_key == "duel_not_enough_points"
        assert err.value.translation_placeholders == {"name": "Mia"}
        assert storage.data.get("duels", []) == []

    def test_a_child_cannot_duel_themselves(self):
        coord, _storage, mod, mia, _leo, _sam = _system()
        with pytest.raises(TaskMateError) as err:
            _start(coord, mod, mia, mia)
        assert err.value.translation_key == "duel_self"

    def test_one_duel_per_child_at_a_time(self):
        coord, _storage, mod, mia, leo, sam = _system()
        _start(coord, mod, mia, leo)
        for a, b, name in ((mia, sam, "Mia"), (sam, leo, "Leo"), (leo, mia, "Leo")):
            with pytest.raises(TaskMateError) as err:
                _start(coord, mod, a, b)
            assert err.value.translation_key == "duel_already_in_one"
            assert err.value.translation_placeholders == {"name": name}

    @pytest.mark.parametrize("flag", ["is_adult", "is_guest"])
    def test_grown_ups_and_guests_cannot_duel(self, flag):
        coord, storage, mod, mia, leo, _sam = _system()
        setattr(leo, flag, True)
        storage.update_child(leo)
        for a, b in ((mia, leo), (leo, mia)):
            with pytest.raises(TaskMateError) as err:
                _start(coord, mod, a, b)
            assert err.value.translation_key == "duel_children_only"
            assert err.value.translation_placeholders == {"name": "Leo"}

    def test_no_duel_with_a_child_who_is_away(self):
        coord, _storage, mod, mia, leo, _sam = _system()
        with _at(mod, _now()):
            run(coord.async_set_sick_day(leo.id))
        with pytest.raises(TaskMateError) as err:
            _start(coord, mod, mia, leo)
        assert err.value.translation_key == "duel_away"


class TestAnswering:
    def test_accepting_holds_the_other_stake_and_starts_the_race(self):
        coord, storage, mod, mia, leo, _sam = _system()
        duel = _start(coord, mod, mia, leo, stake=10)
        _accept(coord, mod, duel, leo, when=_now(hour=13))
        assert duel["status"] == "active" and duel["started_at"] == _now(hour=13).isoformat()
        assert _points(storage, leo) == 40
        assert _reasons(storage, leo) == [("Duel stake: vs Mia", -10)]

    def test_only_the_challenged_child_can_accept(self):
        coord, _storage, mod, mia, leo, sam = _system()
        duel = _start(coord, mod, mia, leo)
        with pytest.raises(TaskMateError) as err:
            _accept(coord, mod, duel, mia)
        assert err.value.translation_key == "duel_accept_other"
        with pytest.raises(TaskMateError) as err:
            _accept(coord, mod, duel, sam)
        assert err.value.translation_key == "duel_not_part"

    def test_accepting_without_the_points_leaves_it_waiting(self):
        coord, storage, mod, mia, leo, _sam = _system()
        duel = _start(coord, mod, mia, leo, stake=10)
        leo.points = 3
        storage.update_child(leo)
        with pytest.raises(TaskMateError) as err:
            _accept(coord, mod, duel, leo)
        assert err.value.translation_key == "duel_not_enough_points"
        assert duel["status"] == "pending" and duel["held"] == [mia.id]

    def test_declining_returns_the_stake(self):
        coord, storage, mod, mia, leo, _sam = _system()
        duel = _start(coord, mod, mia, leo, stake=10)
        with _at(mod, _now()):
            run(coord.async_decline_duel(duel["id"], leo.id))
        assert duel["status"] == "cancelled" and duel["reason"] == "declined"
        assert _points(storage, mia) == 50
        assert _reasons(storage, mia)[-1] == ("Duel stake returned: vs Leo", 10)
        # Both are free to duel again.
        assert _start(coord, mod, leo, mia)["status"] == "pending"

    def test_the_challenger_can_take_it_back_before_it_starts(self):
        coord, storage, mod, mia, leo, _sam = _system()
        duel = _start(coord, mod, mia, leo, stake=10)
        with _at(mod, _now()):
            run(coord.async_decline_duel(duel["id"], mia.id))
        assert duel["reason"] == "withdrawn" and _points(storage, mia) == 50

    def test_no_backing_out_once_the_race_is_on(self):
        coord, _storage, mod, _mia, leo, _sam, duel = _race()
        with pytest.raises(TaskMateError) as err, _at(mod, _now()):
            run(coord.async_decline_duel(duel["id"], leo.id))
        assert err.value.translation_key == "duel_not_waiting"

    def test_an_unanswered_challenge_runs_out_at_midnight(self):
        coord, storage, mod, mia, leo, _sam = _system()
        duel = _start(coord, mod, mia, leo, stake=10)
        assert _tick(coord, mod, MIDNIGHT - dt.timedelta(minutes=1)) == 0
        assert _tick(coord, mod, MIDNIGHT) == 1
        assert duel["status"] == "cancelled" and duel["reason"] == "expired"
        assert _points(storage, mia) == 50
        with pytest.raises(TaskMateError) as err:
            _accept(coord, mod, duel, leo, when=MIDNIGHT)
        assert err.value.translation_key == "duel_not_waiting"

    def test_an_unknown_duel_says_so(self):
        coord, _storage, mod, _mia, leo, _sam = _system()
        with pytest.raises(TaskMateError) as err, _at(mod, _now()):
            run(coord.async_accept_duel("nope", leo.id))
        assert err.value.translation_key == "duel_not_found"


class TestParentApproval:
    def test_an_accepted_duel_waits_for_a_parent(self):
        coord, storage, mod, mia, leo, _sam = _system(approval=True)
        duel = _start(coord, mod, mia, leo, stake=10)
        _accept(coord, mod, duel, leo)
        assert duel["status"] == "approval" and "started_at" not in duel
        assert _points(storage, mia) == 40 and _points(storage, leo) == 40
        # Chores done while it waits are before the start, so they don't count.
        _chore(coord, mod, mia, "Early", _now(hour=13))
        with _at(mod, _now(hour=14)):
            run(coord.async_approve_duel(duel["id"]))
        assert duel["status"] == "active" and duel["started_at"] == _now(hour=14).isoformat()
        assert coord._duel_tally(duel)[0] == {mia.id: 0, leo.id: 0}

    def test_approving_needs_a_duel_that_is_waiting(self):
        coord, _storage, mod, _mia, _leo, _sam, duel = _race()
        with pytest.raises(TaskMateError) as err, _at(mod, _now()):
            run(coord.async_approve_duel(duel["id"]))
        assert err.value.translation_key == "duel_not_awaiting_approval"

    def test_a_duel_no_parent_approved_runs_out_and_refunds_both(self):
        coord, storage, mod, mia, leo, _sam = _system(approval=True)
        duel = _start(coord, mod, mia, leo, stake=10)
        _accept(coord, mod, duel, leo)
        assert _tick(coord, mod, MIDNIGHT) == 1
        assert duel["reason"] == "expired"
        assert _points(storage, mia) == 50 and _points(storage, leo) == 50

    def test_either_child_can_back_out_while_it_waits(self):
        coord, storage, mod, mia, leo, _sam = _system(approval=True)
        duel = _start(coord, mod, mia, leo, stake=10)
        _accept(coord, mod, duel, leo)
        with _at(mod, _now()):
            run(coord.async_decline_duel(duel["id"], leo.id))
        assert _points(storage, mia) == 50 and _points(storage, leo) == 50


class TestCounting:
    def test_only_approved_chores_inside_the_duel_count(self):
        coord, _storage, mod, mia, leo, _sam = _system()
        _chore(coord, mod, mia, "Before", _now(hour=9))
        duel = _start(coord, mod, mia, leo)
        _accept(coord, mod, duel, leo)
        _chore(coord, mod, mia, "Bins", _now(hour=13))
        waiting = _chore(coord, mod, leo, "Dishes", _now(hour=14), approval=True)
        assert coord._duel_tally(duel) == ({mia.id: 1, leo.id: 0}, 1)
        with _at(mod, _now(hour=15)):
            run(coord.async_approve_chore(waiting.id))
        assert coord._duel_tally(duel) == ({mia.id: 1, leo.id: 1}, 0)

    def test_a_rejected_chore_stops_counting(self):
        coord, _storage, mod, mia, leo, _sam, duel = _race()
        comp = _chore(coord, mod, mia, "Bins", _now(hour=13), approval=True)
        with _at(mod, _now(hour=14)):
            run(coord.async_approve_chore(comp.id))
        assert coord._duel_tally(duel)[0][mia.id] == 1
        with _at(mod, _now(hour=15)):
            run(coord.async_undo_chore_approval(comp.id))
        assert coord._duel_tally(duel)[0][mia.id] == 0
        with _at(mod, _now(hour=16)):
            run(coord.async_reject_chore(comp.id))
        assert coord._duel_tally(duel) == ({mia.id: 0, leo.id: 0}, 0)

    def test_the_same_chore_counts_once_a_day(self):
        coord, storage, mod, mia, leo, _sam, duel = _race(length="week")
        with _at(mod, _now(hour=13)):
            chore = run(coord.async_add_chore("Water", points=1, requires_approval=False))
        for day, hour in ((20, 13), (20, 14), (21, 9)):
            comp = _chore(coord, mod, mia, f"x{day}{hour}", _now(day=day, hour=hour))
            comp.chore_id = chore.id
            storage.update_completion(comp)
        assert coord._duel_tally(duel)[0] == {mia.id: 2, leo.id: 0}

    def test_a_third_childs_chores_are_not_counted(self):
        coord, _storage, mod, mia, leo, sam, duel = _race()
        _chore(coord, mod, sam, "Bins", _now(hour=13))
        assert coord._duel_tally(duel)[0] == {mia.id: 0, leo.id: 0}

    def test_the_card_row_carries_the_live_scores(self):
        coord, _storage, mod, mia, leo, _sam, duel = _race()
        _chore(coord, mod, leo, "Bins", _now(hour=13))
        with _at(mod, _now(hour=14)):
            (row,) = coord.duels_state()["list"]
        assert row == {
            "id": duel["id"],
            "challenger_id": mia.id,
            "opponent_id": leo.id,
            "length": "today",
            "stake": 10,
            "status": "active",
            "ends_at": MIDNIGHT.isoformat(),
            "scores": {mia.id: 0, leo.id: 1},
        }


class TestTheEnd:
    def test_the_winner_takes_both_stakes_as_one_line(self):
        coord, storage, mod, mia, leo, _sam, duel = _race(stake=10)
        _chore(coord, mod, mia, "Bins", _now(hour=13))
        _chore(coord, mod, mia, "Dishes", _now(hour=14))
        _chore(coord, mod, leo, "Hoover", _now(hour=15))
        assert _tick(coord, mod, MIDNIGHT - dt.timedelta(minutes=1)) == 0
        assert _tick(coord, mod, MIDNIGHT) == 1
        assert duel["status"] == "settled" and duel["winner_id"] == mia.id
        assert duel["scores"] == {mia.id: 2, leo.id: 1} and duel["held"] == []
        assert _points(storage, mia) == 40 + 10 + 20 and _points(storage, leo) == 40 + 5
        assert _reasons(storage, mia)[-1] == ("Duel won: vs Leo", 20)
        assert [r for r in _reasons(storage, leo) if r[0].startswith("Duel")] == [("Duel stake: vs Mia", -10)]
        (evt,) = _fired(coord, "taskmate_duel_settled")
        assert evt["winner_id"] == mia.id and evt["pot"] == 20 and evt["draw"] is False
        assert evt["scores"] == {mia.id: 2, leo.id: 1}

    def test_a_draw_returns_both_stakes(self):
        coord, storage, mod, mia, leo, _sam, duel = _race(stake=10)
        _chore(coord, mod, mia, "Bins", _now(hour=13))
        _chore(coord, mod, leo, "Hoover", _now(hour=15))
        _tick(coord, mod, MIDNIGHT)
        assert duel["status"] == "settled" and duel["winner_id"] == ""
        assert _points(storage, mia) == 55 and _points(storage, leo) == 55
        assert _reasons(storage, mia)[-1] == ("Duel stake returned: vs Leo", 10)
        assert _reasons(storage, leo)[-1] == ("Duel stake returned: vs Mia", 10)
        (evt,) = _fired(coord, "taskmate_duel_settled")
        assert evt["draw"] is True and evt["pot"] == 0 and evt["winner_name"] == ""

    def test_it_is_paid_once_however_often_the_check_runs(self):
        coord, storage, mod, mia, _leo, _sam, _duel = _race(stake=10)
        _chore(coord, mod, mia, "Bins", _now(hour=13))
        _tick(coord, mod, MIDNIGHT)
        before = _points(storage, mia)
        assert _tick(coord, mod, MIDNIGHT + dt.timedelta(minutes=1)) == 0
        assert _points(storage, mia) == before

    def test_once_settled_an_undo_changes_nothing(self):
        coord, storage, mod, mia, leo, _sam, duel = _race(stake=10)
        comp = _chore(coord, mod, mia, "Bins", _now(hour=13), approval=True)
        with _at(mod, _now(hour=14)):
            run(coord.async_approve_chore(comp.id))
        _tick(coord, mod, MIDNIGHT)
        assert duel["winner_id"] == mia.id
        with _at(mod, MIDNIGHT + dt.timedelta(hours=1)):
            run(coord.async_undo_chore_approval(comp.id))
            (row,) = coord.duels_state()["list"]
        assert _tick(coord, mod, MIDNIGHT + dt.timedelta(hours=2)) == 0
        assert duel["winner_id"] == mia.id and row["scores"] == {mia.id: 1, leo.id: 0}
        assert [r for r in _reasons(storage, mia) if r[0].startswith("Duel")] == [
            ("Duel stake: vs Leo", -10),
            ("Duel won: vs Leo", 20),
        ]

    def test_an_undo_before_the_end_changes_the_winner_and_nothing_was_paid(self):
        coord, storage, mod, mia, leo, _sam, duel = _race(stake=10)
        comp = _chore(coord, mod, mia, "Bins", _now(hour=13), approval=True)
        with _at(mod, _now(hour=14)):
            run(coord.async_approve_chore(comp.id))
        _chore(coord, mod, mia, "Dishes", _now(hour=15))
        _chore(coord, mod, leo, "Hoover", _now(hour=15))
        assert [r for r in _reasons(storage, mia) if r[0].startswith("Duel won")] == []
        with _at(mod, _now(hour=16)):
            run(coord.async_undo_chore_approval(comp.id))
            run(coord.async_reject_chore(comp.id))
        _tick(coord, mod, MIDNIGHT)
        assert duel["winner_id"] == "" and duel["scores"] == {mia.id: 1, leo.id: 1}

    def test_the_result_waits_for_chores_still_to_be_approved(self):
        coord, storage, mod, mia, leo, _sam, duel = _race(stake=10)
        _chore(coord, mod, mia, "Bins", _now(hour=13))
        late = _chore(coord, mod, leo, "Hoover", _now(hour=22), approval=True)
        _chore(coord, mod, leo, "Dishes", _now(hour=23))
        assert _tick(coord, mod, MIDNIGHT) == 0 and duel["status"] == "active"
        with _at(mod, MIDNIGHT):
            (row,) = coord.duels_state()["list"]
        assert row["waiting"] == 1
        with _at(mod, MIDNIGHT + dt.timedelta(hours=8)):
            run(coord.async_approve_chore(late.id))
        assert _tick(coord, mod, MIDNIGHT + dt.timedelta(hours=8, minutes=1)) == 1
        assert duel["winner_id"] == leo.id and duel["scores"] == {mia.id: 1, leo.id: 2}
        assert _points(storage, leo) == 40 + 5 + 5 + 20

    def test_it_does_not_wait_for_ever(self):
        coord, _storage, mod, mia, leo, _sam, duel = _race(stake=10)
        _chore(coord, mod, mia, "Bins", _now(hour=13))
        _chore(coord, mod, leo, "Hoover", _now(hour=22), approval=True)
        _chore(coord, mod, leo, "Dishes", _now(hour=23), approval=True)
        grace = dt.timedelta(hours=DUEL_APPROVAL_GRACE_HOURS)
        assert _tick(coord, mod, MIDNIGHT + grace - dt.timedelta(minutes=1)) == 0
        assert _tick(coord, mod, MIDNIGHT + grace) == 1
        assert duel["winner_id"] == mia.id

    def test_a_chore_done_after_midnight_is_too_late(self):
        coord, _storage, mod, mia, leo, _sam, duel = _race(stake=0)
        _chore(coord, mod, mia, "Bins", MIDNIGHT + dt.timedelta(minutes=5))
        _tick(coord, mod, MIDNIGHT + dt.timedelta(minutes=6))
        assert duel["winner_id"] == "" and duel["scores"] == {mia.id: 0, leo.id: 0}

    def test_a_finished_duel_leaves_the_card_after_a_day(self):
        coord, _storage, mod, _mia, _leo, _sam, _duel = _race()
        _tick(coord, mod, MIDNIGHT)
        with _at(mod, MIDNIGHT + dt.timedelta(hours=23)):
            assert coord.duels_state()["list"][0]["status"] == "settled"
        with _at(mod, MIDNIGHT + dt.timedelta(hours=25)):
            assert coord.duels_state() == {"max_stake": 20}


class TestSeason:
    """Stakes are the child's own points: only the other stake on a win is a gain."""

    @staticmethod
    def _season(storage, child):
        return storage.get_season_points(_now().strftime("%Y-%m")).get(child.id, 0)

    def test_starting_and_withdrawing_adds_nothing_to_the_season(self):
        coord, storage, mod, mia, leo, _sam = _system(points=50)
        for _ in range(5):
            duel = _start(coord, mod, mia, leo, stake=10)
            with _at(mod, _now()):
                run(coord.async_decline_duel(duel["id"], mia.id))
        assert self._season(storage, mia) == 0
        assert _points(storage, mia) == 50

    def test_a_declined_or_cancelled_duel_adds_nothing(self):
        coord, storage, mod, mia, leo, _sam = _system(points=50)
        duel = _start(coord, mod, mia, leo, stake=10)
        with _at(mod, _now()):
            run(coord.async_decline_duel(duel["id"], leo.id))
        duel = _start(coord, mod, mia, leo, stake=10)
        _accept(coord, mod, duel, leo)
        with _at(mod, _now()):
            run(coord.async_cancel_duel(duel["id"]))
        assert self._season(storage, mia) == 0 and self._season(storage, leo) == 0

    def test_a_win_counts_only_the_other_childs_stake(self):
        coord, storage, mod, mia, leo, _sam, _duel = _race(stake=10)
        _chore(coord, mod, mia, "Bins", _now(hour=13))
        before = self._season(storage, mia)
        _tick(coord, mod, MIDNIGHT)
        assert _reasons(storage, mia)[-1] == ("Duel won: vs Leo", 20)
        assert self._season(storage, mia) == before + 10
        assert self._season(storage, leo) == 0

    def test_a_draw_adds_nothing(self):
        coord, storage, mod, mia, leo, _sam, _duel = _race(stake=10)
        _tick(coord, mod, MIDNIGHT)
        assert self._season(storage, mia) == 0 and self._season(storage, leo) == 0


class TestCalledOff:
    def test_a_parent_cancels_and_both_stakes_go_back(self):
        coord, storage, mod, mia, leo, _sam, duel = _race(stake=10)
        _chore(coord, mod, mia, "Bins", _now(hour=13))
        with _at(mod, _now(hour=14)):
            run(coord.async_cancel_duel(duel["id"]))
        assert duel["status"] == "cancelled" and duel["reason"] == "parent"
        assert _points(storage, mia) == 55 and _points(storage, leo) == 50
        assert _tick(coord, mod, MIDNIGHT) == 0
        assert _fired(coord, "taskmate_duel_settled") == []

    def test_a_settled_duel_cannot_be_cancelled(self):
        coord, storage, mod, mia, _leo, _sam, duel = _race(stake=10)
        _chore(coord, mod, mia, "Bins", _now(hour=13))
        _tick(coord, mod, MIDNIGHT)
        with pytest.raises(TaskMateError) as err, _at(mod, MIDNIGHT):
            run(coord.async_cancel_duel(duel["id"]))
        assert err.value.translation_key == "duel_already_over"
        assert _points(storage, mia) == 40 + 5 + 20

    def test_a_child_who_goes_away_calls_it_off(self):
        coord, storage, mod, mia, leo, _sam, duel = _race(stake=10, length="week")
        _chore(coord, mod, mia, "Bins", _now(hour=13))
        with _at(mod, _now(day=21)):
            run(coord.async_set_sick_day(leo.id))
        assert _tick(coord, mod, _now(day=21, hour=13)) == 1
        assert duel["status"] == "cancelled" and duel["reason"] == "away"
        assert _points(storage, mia) == 55 and _points(storage, leo) == 50

    def test_deleting_a_child_refunds_the_other(self):
        coord, storage, mod, mia, leo, _sam, duel = _race(stake=10)
        with _at(mod, _now(hour=13)):
            run(coord.async_remove_child(leo.id))
        assert duel["status"] == "cancelled" and duel["reason"] == "removed"
        assert _points(storage, mia) == 50
        assert len([t for t in storage.get_points_transactions() if t.reason.startswith("Duel stake returned")]) == 1
        assert _tick(coord, mod, MIDNIGHT) == 0

    def test_deleting_a_child_forgets_their_finished_duels(self):
        coord, storage, mod, mia, leo, _sam, _duel = _race(stake=0)
        _tick(coord, mod, MIDNIGHT)
        coord.remove_child_from_duels(leo.id)
        assert storage.data["duels"] == []

    def test_a_duel_whose_child_has_gone_is_called_off_by_the_check(self):
        coord, storage, mod, mia, leo, _sam, duel = _race(stake=10)
        storage.remove_child(leo.id)
        assert _tick(coord, mod, _now(hour=13)) == 1
        assert duel["reason"] == "removed" and _points(storage, mia) == 50


class TestPlumbing:
    def test_duel_points_are_not_undoable_or_earnings(self):
        from custom_components.taskmate.coord_points import PointsMixin
        from custom_components.taskmate.coord_reward_extras import _NOT_EARNINGS

        for reason in ("Duel stake: vs Leo", "Duel stake returned: vs Leo", "Duel won: vs Leo"):
            assert reason.startswith(PointsMixin._UNDO_DENY_PREFIXES)
        assert "Duel won: vs Leo".startswith(_NOT_EARNINGS)
        assert "Duel stake returned: vs Leo".startswith(_NOT_EARNINGS)

    def test_settings_schema_takes_the_three_settings(self):
        from custom_components.taskmate.websocket import _SUBKEY_SETTINGS

        validators = {getattr(k, "schema", k): v for k, v in _UPDATE_SETTINGS_SCHEMA.items()}
        for key in ("duels_enabled", "duel_max_stake", "duel_parent_approval"):
            assert key in validators and key in _SUBKEY_SETTINGS
        assert validators["duel_max_stake"]("25") == 25
        for bad in (-1, DUEL_STAKE_MAX + 1):
            with pytest.raises(vol.Invalid):
                validators["duel_max_stake"](bad)

    def test_a_broken_cap_falls_back(self):
        coord, storage, *_ = _system()
        storage.set_setting("duel_max_stake", "lots")
        assert coord.duel_max_stake() == 20
        storage.set_setting("duel_max_stake", 99999)
        assert coord.duel_max_stake() == DUEL_STAKE_MAX

    def test_the_panel_lists_only_open_duels(self):
        coord, _storage, mod, _mia, _leo, _sam, duel = _race()
        with _at(mod, _now()):
            assert [d["id"] for d in coord.open_duels()] == [duel["id"]]
        _tick(coord, mod, MIDNIGHT)
        with _at(mod, MIDNIGHT):
            assert coord.open_duels() == []


class TestServices:
    def _register(self):
        from custom_components.taskmate.family_services import async_register_family_services

        registered = {}
        hass = MagicMock()
        hass.services.async_register = lambda _d, name, handler, schema=None: registered.__setitem__(
            name, (handler, schema)
        )
        coord = MagicMock()
        for name in ("start", "accept", "decline", "approve", "cancel"):
            setattr(coord, f"async_{name}_duel", AsyncMock())
        gate = AsyncMock()
        async_register_family_services(
            hass,
            child_action=lambda h: ("child", h),
            parent_action=lambda h: ("parent", h),
            get_coordinator=lambda: coord,
            require_linked_child=gate,
        )
        return registered, coord, gate

    def test_children_act_through_the_linked_child_gate(self):
        registered, coord, gate = self._register()
        (kind, handler), schema = registered["start_duel"]
        assert kind == "child"
        defaults = {str(k): k.default() for k in schema.schema if isinstance(k, vol.Optional)}
        assert defaults == {"length": "today", "stake": 0}
        run(handler(MagicMock(data={"child_id": "mia", "opponent_id": "leo", **defaults})))
        assert gate.await_args.args[3] == "mia"
        coord.async_start_duel.assert_awaited_once_with("mia", "leo", "today", 0)
        for name in ("accept_duel", "decline_duel"):
            (kind, handler), _schema = registered[name]
            assert kind == "child"
            run(handler(MagicMock(data={"duel_id": "d1", "child_id": "leo"})))
            assert gate.await_args.args[3] == "leo"
        coord.async_accept_duel.assert_awaited_once_with("d1", "leo")
        coord.async_decline_duel.assert_awaited_once_with("d1", "leo")

    def test_a_refused_gate_starts_nothing(self):
        registered, coord, gate = self._register()
        gate.side_effect = PermissionError("nope")
        (_kind, handler), _schema = registered["start_duel"]
        with pytest.raises(PermissionError):
            run(handler(MagicMock(data={"child_id": "mia", "opponent_id": "leo", "length": "today", "stake": 0})))
        coord.async_start_duel.assert_not_awaited()

    def test_approving_and_cancelling_are_parent_actions(self):
        registered, coord, gate = self._register()
        for name in ("approve_duel", "cancel_duel"):
            (kind, handler), _schema = registered[name]
            assert kind == "parent"
            run(handler(MagicMock(data={"duel_id": "d1"})))
        gate.assert_not_awaited()
        coord.async_approve_duel.assert_awaited_once_with("d1")
        coord.async_cancel_duel.assert_awaited_once_with("d1")

    def test_the_schema_refuses_an_unknown_length_and_a_huge_stake(self):
        from custom_components.taskmate.family_services import FAMILY_SERVICES

        registered, _coord, _gate = self._register()
        _handler, schema = registered["start_duel"]
        validators = {str(k): v for k, v in schema.schema.items()}
        for key, bad in (("length", "month"), ("stake", DUEL_STAKE_MAX + 1), ("stake", -1)):
            with pytest.raises(vol.Invalid):
                validators[key](bad)
        for name in ("start_duel", "accept_duel", "decline_duel", "approve_duel", "cancel_duel"):
            assert name in FAMILY_SERVICES
