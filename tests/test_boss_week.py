"""Co-op boss week: the family fights one boss; approved chores take its health."""

from __future__ import annotations

import contextlib
import copy
import datetime as dt
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.taskmate.storage import TaskMateStorage

from .test_completion_eligibility import _now, run
from .test_family_care import _at, _family, _fired

BOSS = "custom_components.taskmate.coord_boss.dt_util"
CHORES = "custom_components.taskmate.coord_chores.dt_util"

# _now() is Wednesday 2024-03-20 12:00.
TODAY = "2024-03-20"
SUNDAY = "2024-03-24"


def _clock(mod, when=None):
    when = when or _now()
    stack = contextlib.ExitStack()
    for ctx in (_at(mod, when), patch(f"{BOSS}.now", return_value=when), patch(f"{CHORES}.now", return_value=when)):
        stack.enter_context(ctx)
    return stack


def _setup(**chore_fields):
    fields = {"requires_approval": False, "daily_limit": 9, **chore_fields}
    coord, storage, mod, kid, chore = _family(**fields)
    coord._celebrate = AsyncMock()
    coord.badges = None
    coord.async_update_listeners = MagicMock()
    with _clock(mod):
        leo = run(coord.async_add_child("Leo"))
    return coord, storage, mod, kid, chore, leo


def _boss(**over):
    return {"name": "The Mess Monster", "emoji": "👾", "health": 20, "end": SUNDAY, "prize_points": 25, **over}


def _points(storage, child):
    return storage.get_child(child.id).points


def _prize_rows(storage):
    return [t for t in storage.get_points_transactions() if t.reason_key == "boss_prize"]


class TestOffByDefault:
    def test_no_boss_means_no_state_no_storage_key_and_no_work(self):
        coord, storage, mod, kid, chore, _leo = _setup()
        with _clock(mod):
            assert coord.boss_state() is None
            run(coord.async_complete_chore(chore.id, kid.id))
            before = copy.deepcopy(storage._data)
            coord.async_refresh.reset_mock()
            run(coord.async_check_boss())
        assert "boss" not in storage._data
        assert storage._data == before
        coord.async_refresh.assert_not_called()
        assert not _fired(coord, "taskmate_boss_defeated") and not _fired(coord, "taskmate_boss_escaped")

    def test_old_data_loads_with_no_boss(self):
        storage = TaskMateStorage.__new__(TaskMateStorage)
        from tests.conftest import FakeStore

        storage.entry_id = "t"
        storage._store = FakeStore(None, 1, "test")
        storage._data = {}
        run(storage.async_load())
        assert "boss" not in storage._data

    def test_overview_sensor_only_carries_a_boss_that_exists(self):
        from custom_components.taskmate.sensor import TaskMateOverallStatsSensor

        from .test_sensor_attributes import _stress_coordinator

        coord = _stress_coordinator()
        coord.boss_state = MagicMock(return_value=None)
        assert "boss" not in TaskMateOverallStatsSensor(coord, MagicMock())._build_attributes()
        coord.boss_state = MagicMock(return_value={"id": "b1", "name": "Mess Monster"})
        assert TaskMateOverallStatsSensor(coord, MagicMock())._build_attributes()["boss"]["id"] == "b1"
        assert "boss" in TaskMateOverallStatsSensor._unrecorded_attributes


class TestStart:
    def test_a_new_boss_is_active_from_this_morning_to_the_midnight_after_its_last_day(self):
        coord, _storage, mod, *_ = _setup()
        with _clock(mod):
            state = run(coord.async_save_boss(_boss()))
        assert state["status"] == "active" and state["health"] == 20 and state["remaining"] == 20
        assert state["starts_at"].startswith("2024-03-20T00:00:00")
        assert state["ends_at"].startswith("2024-03-25T00:00:00")
        assert state["prize_points"] == 25 and "prize_text" not in state and "include_adults" not in state
        assert state["hits"] == []

    def test_one_boss_at_a_time(self):
        coord, _storage, mod, *_ = _setup()
        with _clock(mod):
            run(coord.async_save_boss(_boss()))
            with pytest.raises(ValueError) as refused:
                run(coord.async_save_boss(_boss(name="Sock Goblin")))
        assert refused.value.translation_key == "boss_already_running"

    def test_a_finished_boss_makes_way_for_the_next(self):
        coord, _storage, mod, *_ = _setup()
        with _clock(mod):
            first = run(coord.async_save_boss(_boss()))
        with _clock(mod, _now() + dt.timedelta(days=6)):
            run(coord.async_check_boss())
            assert coord.boss_state()["status"] == "escaped"
            second = run(coord.async_save_boss(_boss(name="Sock Goblin", end="2024-03-30")))
        assert second["id"] != first["id"] and second["status"] == "active" and second["name"] == "Sock Goblin"

    @pytest.mark.parametrize(
        ("fields", "key"),
        [
            ({"name": "  "}, "boss_name_required"),
            ({"health": 0}, "boss_health_range"),
            ({"end": "2024-03-19"}, "boss_dates_invalid"),
            ({"start": "2024-03-19"}, "boss_dates_invalid"),
            ({"start": "2024-03-22", "end": "2024-03-21"}, "boss_dates_invalid"),
            ({"end": "not a day"}, "boss_dates_invalid"),
            ({"end": "2024-04-30"}, "boss_too_long"),
            ({"end": "9999-12-31"}, "boss_too_long"),
            ({"start": "9999-12-31", "end": "9999-12-31"}, "boss_too_far_ahead"),
            ({"start": "2025-03-22", "end": "2025-03-23"}, "boss_too_far_ahead"),
        ],
    )
    def test_validation(self, fields, key):
        coord, storage, mod, *_ = _setup()
        with _clock(mod), pytest.raises(ValueError) as refused:
            run(coord.async_save_boss(_boss(**fields)))
        assert refused.value.translation_key == key
        assert "boss" not in storage._data

    def test_a_boss_can_be_planned_up_to_a_year_ahead(self):
        coord, _storage, mod, *_ = _setup()
        with _clock(mod):
            state = run(coord.async_save_boss(_boss(start="2025-03-21", end="2025-03-27")))
        assert state["status"] == "upcoming"

    def test_a_stored_boss_at_the_end_of_the_calendar_does_not_break_the_state(self):
        coord, storage, mod, *_ = _setup()
        storage._data["boss"] = {
            "id": "b1",
            "name": "Broken",
            "health": 20,
            "start": "9999-12-31",
            "end": "9999-12-31",
        }
        with _clock(mod):
            state = coord.boss_state()
            assert state["status"] == "escaped" and state["ends_at"] == ""
            run(coord.async_check_boss())
            assert storage._data["boss"]["result"] == "escaped"
            # Once settled it can be cleared, and a new boss started.
            run(coord.async_clear_boss())
            assert run(coord.async_save_boss(_boss()))["status"] == "active"

    def test_a_boss_set_for_later_waits_and_ignores_chores_until_its_first_day(self):
        coord, _storage, mod, kid, chore, _leo = _setup()
        with _clock(mod):
            run(coord.async_save_boss(_boss(start="2024-03-21")))
            run(coord.async_complete_chore(chore.id, kid.id))
            state = coord.boss_state()
            assert state["status"] == "upcoming" and state["remaining"] == 20
            run(coord.async_check_boss())
        with _clock(mod, _now() + dt.timedelta(days=1)):
            before = getattr(coord, "external_state_version", 0)
            run(coord.async_check_boss())
            assert coord.boss_state()["status"] == "active"
            # The cards hear about midnight without a storage write.
            assert coord.external_state_version == before + 1
            run(coord.async_complete_chore(chore.id, kid.id))
            assert coord.boss_state()["remaining"] == 15


class TestDamage:
    def test_only_approved_chores_hurt_and_undo_or_reject_gives_the_health_back(self):
        coord, storage, mod, kid, chore, leo = _setup(requires_approval=True)
        with _clock(mod):
            run(coord.async_save_boss(_boss()))
            first = run(coord.async_complete_chore(chore.id, kid.id))
            assert coord.boss_state()["remaining"] == 20, "waiting for a parent: no hit yet"
            run(coord.async_approve_chore(first.id))
            second = run(coord.async_complete_chore(chore.id, leo.id))
            run(coord.async_approve_chore(second.id))
            state = coord.boss_state()
            assert state["damage"] == 10 and state["remaining"] == 10
            assert {h["child_id"] for h in state["hits"]} == {kid.id, leo.id}
            assert state["hits"][0] == {"child_id": state["hits"][0]["child_id"], "chore": "Tidy room", "points": 5}
            run(coord.async_undo_chore_approval(first.id))
            assert coord.boss_state()["remaining"] == 15
            run(coord.async_reject_chore(second.id))
            assert coord.boss_state()["remaining"] == 20 and coord.boss_state()["hits"] == []

    def test_points_that_are_not_from_chores_do_not_hurt(self):
        coord, storage, mod, kid, chore, leo = _setup()
        with _clock(mod):
            run(coord.async_save_boss(_boss()))
            run(coord.async_add_points(kid.id, 500, reason="Parent adjustment"))
            run(coord.async_gift_points(kid.id, leo.id, 100))
            run(coord.async_remove_points(kid.id, 50, reason="Allowance payout"))
            state = coord.boss_state()
        assert state["damage"] == 0 and state["status"] == "active"

    def test_the_hit_is_what_the_chore_paid_weekend_bonus_included(self):
        coord, storage, mod, kid, chore, _leo = _setup()
        saturday = _now() + dt.timedelta(days=3)
        with _clock(mod):
            run(coord.async_save_boss(_boss(health=100)))
        with _clock(mod, saturday):
            done = run(coord.async_complete_chore(chore.id, kid.id))
            assert done.points_awarded == 10
            assert coord.boss_state()["damage"] == 10

    def test_chores_approved_before_the_first_day_or_after_the_last_do_not_count(self):
        coord, storage, mod, kid, chore, _leo = _setup(requires_approval=True)
        with _clock(mod, _now() - dt.timedelta(days=1)):
            early = run(coord.async_complete_chore(chore.id, kid.id))
            run(coord.async_approve_chore(early.id))
        with _clock(mod):
            run(coord.async_save_boss(_boss()))
            assert coord.boss_state()["damage"] == 0
            late = run(coord.async_complete_chore(chore.id, kid.id))
        with _clock(mod, _now() + dt.timedelta(days=5, hours=1)):
            # Done in time, but only approved after the boss had gone.
            run(coord.async_approve_chore(late.id))
            assert coord.boss_state()["damage"] == 0 and coord.boss_state()["status"] == "escaped"

    def test_a_chore_done_earlier_counts_when_its_approval_lands_in_the_window(self):
        coord, storage, mod, kid, chore, _leo = _setup(requires_approval=True)
        with _clock(mod, _now() - dt.timedelta(days=1)):
            waiting = run(coord.async_complete_chore(chore.id, kid.id))
        with _clock(mod):
            run(coord.async_save_boss(_boss()))
            run(coord.async_approve_chore(waiting.id))
            assert coord.boss_state()["damage"] == 5

    def test_biggest_hits_come_first_and_stop_at_five(self):
        coord, storage, mod, kid, chore, leo = _setup()
        with _clock(mod):
            big = run(coord.async_add_chore("Hoover the stairs", points=15, requires_approval=False))
            big.daily_limit = 9
            storage.update_chore(big)
            run(coord.async_save_boss(_boss(health=500)))
            for _ in range(5):
                run(coord.async_complete_chore(chore.id, kid.id))
            run(coord.async_complete_chore(big.id, leo.id))
            hits = coord.boss_state()["hits"]
        assert len(hits) == 5
        assert hits[0] == {"child_id": leo.id, "chore": "Hoover the stairs", "points": 15}
        assert all(h["points"] == 5 for h in hits[1:])


class TestWin:
    def _beaten(self, **boss):
        coord, storage, mod, kid, chore, leo = _setup()
        with _clock(mod):
            run(coord.async_save_boss(_boss(health=10, **boss)))
            run(coord.async_complete_chore(chore.id, kid.id))
            last = run(coord.async_complete_chore(chore.id, leo.id))
        return coord, storage, mod, kid, chore, leo, last

    def test_beating_it_pays_every_child_once_as_its_own_line(self):
        coord, storage, mod, kid, chore, leo, _last = self._beaten()
        with _clock(mod):
            assert coord.boss_state()["status"] == "won", "the card shows the win straight away"
            assert _prize_rows(storage) == [], "and the minutely check pays it"
            run(coord.async_check_boss())
            run(coord.async_check_boss())
        rows = _prize_rows(storage)
        assert sorted(r.child_id for r in rows) == sorted([kid.id, leo.id])
        assert all(r.points == 25 and r.reason == "Boss beaten: The Mess Monster" for r in rows)
        assert rows[0].reason_params == {"name": "The Mess Monster"}
        assert _points(storage, kid) == 30 and _points(storage, leo) == 30
        assert storage.get_child(kid.id).total_points_earned == 30
        (evt,) = _fired(coord, "taskmate_boss_defeated")
        assert evt["name"] == "The Mess Monster" and evt["prize_points"] == 25 and evt["damage"] == 10
        assert sorted(evt["paid_child_ids"]) == sorted([kid.id, leo.id])
        state = coord.boss_state()
        assert state["status"] == "won" and state["remaining"] == 0 and state["ended_at"]

    def test_the_result_stays_after_an_undo_and_later_chores(self):
        coord, storage, mod, kid, chore, leo, last = self._beaten()
        with _clock(mod):
            run(coord.async_check_boss())
            run(coord.async_undo_chore_approval(last.id))
            run(coord.async_complete_chore(chore.id, kid.id))
            run(coord.async_check_boss())
            state = coord.boss_state()
        assert state["status"] == "won" and state["damage"] == 10 and len(state["hits"]) == 2
        assert len(_prize_rows(storage)) == 2
        assert _points(storage, leo) == 25, "the chore's 5 went back, the prize stayed"

    def test_a_treat_only_prize_pays_no_points(self):
        coord, storage, mod, kid, _chore, _leo, _last = self._beaten(prize_points=0, prize_text="Film night")
        with _clock(mod):
            run(coord.async_check_boss())
        assert _prize_rows(storage) == [] and _points(storage, kid) == 5
        (evt,) = _fired(coord, "taskmate_boss_defeated")
        assert evt["prize_text"] == "Film night" and evt["paid_child_ids"] == []
        assert coord.boss_state()["prize_text"] == "Film night" and "prize_points" not in coord.boss_state()

    def test_the_prize_does_not_hurt_the_next_boss(self):
        coord, storage, mod, kid, chore, leo, _last = self._beaten()
        with _clock(mod):
            run(coord.async_check_boss())
            run(coord.async_save_boss(_boss(name="Sock Goblin", health=1000)))
            state = coord.boss_state()
        # The two chores from this morning count again (same day), the 50 points of prizes never.
        assert state["damage"] == 10

    def test_beaten_in_time_wins_even_if_home_assistant_was_off_at_the_deadline(self):
        coord, storage, mod, kid, _chore, _leo, _last = self._beaten()
        with _clock(mod, _now() + dt.timedelta(days=9)):
            run(coord.async_check_boss())
            assert coord.boss_state()["status"] == "won"
        assert len(_prize_rows(storage)) == 2

    def test_lowering_the_health_below_the_damage_wins_on_the_spot(self):
        coord, storage, mod, kid, chore, _leo = _setup()
        with _clock(mod):
            boss = run(coord.async_save_boss(_boss(health=100)))
            run(coord.async_complete_chore(chore.id, kid.id))
            state = run(coord.async_save_boss(_boss(health=5, boss_id=boss["id"])))
        assert state["status"] == "won" and len(_prize_rows(storage)) == 2


class TestEscape:
    def test_time_up_means_no_prize_and_nothing_taken_away(self):
        coord, storage, mod, kid, chore, leo = _setup()
        with _clock(mod):
            run(coord.async_save_boss(_boss()))
            run(coord.async_complete_chore(chore.id, kid.id))
        with _clock(mod, dt.datetime(2024, 3, 24, 23, 59, tzinfo=dt.UTC)):
            run(coord.async_check_boss())
            assert coord.boss_state()["status"] == "active"
        with _clock(mod, dt.datetime(2024, 3, 25, 0, 0, tzinfo=dt.UTC)):
            run(coord.async_check_boss())
            run(coord.async_check_boss())
            state = coord.boss_state()
        assert state["status"] == "escaped" and state["remaining"] == 15 and state["damage"] == 5
        assert _prize_rows(storage) == []
        assert _points(storage, kid) == 5 and _points(storage, leo) == 0
        (evt,) = _fired(coord, "taskmate_boss_escaped")
        assert evt["remaining"] == 15 and "prize_points" not in evt
        assert not _fired(coord, "taskmate_boss_defeated")


class TestWhoCounts:
    def test_grown_ups_only_count_when_the_boss_says_so(self):
        coord, storage, mod, kid, chore, _leo = _setup()
        with _clock(mod):
            mum = run(coord.async_add_child("Mum", is_adult=True))
            boss = run(coord.async_save_boss(_boss(health=10)))
            run(coord.async_complete_chore(chore.id, mum.id))
            run(coord.async_complete_chore(chore.id, mum.id))
            assert coord.boss_state()["damage"] == 0 and coord.boss_state()["hits"] == []
            state = run(coord.async_save_boss(_boss(health=10, include_adults=True, boss_id=boss["id"])))
        # Her chores from this week count from the boss's first day, and she shares the prize.
        assert state["status"] == "won" and state["include_adults"] is True
        assert sorted(r.child_id for r in _prize_rows(storage)) == sorted([kid.id, _leo.id, mum.id])

    def test_grown_ups_left_out_get_no_prize(self):
        coord, storage, mod, kid, chore, leo = _setup()
        with _clock(mod):
            mum = run(coord.async_add_child("Mum", is_adult=True))
            run(coord.async_save_boss(_boss(health=5)))
            run(coord.async_complete_chore(chore.id, kid.id))
            run(coord.async_check_boss())
        assert sorted(r.child_id for r in _prize_rows(storage)) == sorted([kid.id, leo.id])
        assert _points(storage, mum) == 0

    def test_a_child_added_mid_week_fights_and_shares_the_prize(self):
        coord, storage, mod, kid, chore, leo = _setup()
        with _clock(mod):
            run(coord.async_save_boss(_boss(health=10)))
            run(coord.async_complete_chore(chore.id, kid.id))
        with _clock(mod, _now() + dt.timedelta(days=2)):
            mia = run(coord.async_add_child("Mia"))
            run(coord.async_complete_chore(chore.id, mia.id))
            run(coord.async_check_boss())
        assert sorted(r.child_id for r in _prize_rows(storage)) == sorted([kid.id, leo.id, mia.id])

    def test_a_deleted_childs_hits_go_with_them_while_the_fight_is_on(self):
        coord, storage, mod, kid, chore, leo = _setup()
        with _clock(mod):
            run(coord.async_save_boss(_boss()))
            run(coord.async_complete_chore(chore.id, kid.id))
            run(coord.async_complete_chore(chore.id, leo.id))
            assert coord.boss_state()["damage"] == 10
            run(coord.async_remove_child(leo.id))
            state = coord.boss_state()
        assert state["damage"] == 5 and [h["child_id"] for h in state["hits"]] == [kid.id]

    def test_a_child_deleted_after_the_win_changes_nothing(self):
        coord, storage, mod, kid, chore, leo = _setup()
        with _clock(mod):
            run(coord.async_save_boss(_boss(health=10)))
            run(coord.async_complete_chore(chore.id, kid.id))
            run(coord.async_complete_chore(chore.id, leo.id))
            run(coord.async_check_boss())
            run(coord.async_remove_child(leo.id))
            state = coord.boss_state()
        assert state["status"] == "won" and state["damage"] == 10


class TestEditAndClear:
    def test_the_first_day_is_fixed_once_the_fight_has_begun(self):
        coord, storage, mod, kid, chore, _leo = _setup()
        with _clock(mod):
            boss = run(coord.async_save_boss(_boss()))
        with _clock(mod, _now() + dt.timedelta(days=2)):
            state = run(
                coord.async_save_boss(
                    _boss(name="Mess Monster II", start="2024-03-22", end="2024-03-28", boss_id=boss["id"])
                )
            )
        assert state["start"] == TODAY and state["end"] == "2024-03-28" and state["name"] == "Mess Monster II"
        assert state["id"] == boss["id"]

    def test_a_boss_still_waiting_can_move_its_first_day_but_not_into_the_past(self):
        coord, storage, mod, *_ = _setup()
        with _clock(mod):
            boss = run(coord.async_save_boss(_boss(start="2024-03-22")))
            state = run(coord.async_save_boss(_boss(start="2024-03-21", boss_id=boss["id"])))
            assert state["start"] == "2024-03-21" and state["status"] == "upcoming"
            with pytest.raises(ValueError) as refused:
                run(coord.async_save_boss(_boss(start="2024-03-18", boss_id=boss["id"])))
        assert refused.value.translation_key == "boss_dates_invalid"
        assert coord.boss_state()["start"] == "2024-03-21"

    def test_editing_needs_the_boss_that_is_there_and_still_open(self):
        coord, storage, mod, kid, chore, _leo = _setup()
        with _clock(mod):
            with pytest.raises(ValueError) as refused:
                run(coord.async_save_boss(_boss(boss_id="nope")))
            assert refused.value.translation_key == "boss_not_found"
            boss = run(coord.async_save_boss(_boss(health=5)))
            run(coord.async_complete_chore(chore.id, kid.id))
            run(coord.async_check_boss())
            with pytest.raises(ValueError) as refused:
                run(coord.async_save_boss(_boss(boss_id=boss["id"])))
            assert refused.value.translation_key == "boss_finished"

    def test_calling_it_off_pays_nothing_and_takes_nothing(self):
        coord, storage, mod, kid, chore, _leo = _setup()
        with _clock(mod):
            run(coord.async_save_boss(_boss()))
            run(coord.async_complete_chore(chore.id, kid.id))
            run(coord.async_clear_boss())
            assert coord.boss_state() is None and "boss" not in storage._data
            run(coord.async_check_boss())
            with pytest.raises(ValueError) as refused:
                run(coord.async_clear_boss())
        assert refused.value.translation_key == "boss_not_found"
        assert _prize_rows(storage) == [] and _points(storage, kid) == 5
        assert not _fired(coord, "taskmate_boss_escaped")


class TestRestart:
    def test_the_fight_is_read_back_from_storage_alone(self):
        coord, storage, mod, kid, chore, _leo = _setup()
        with _clock(mod):
            run(coord.async_save_boss(_boss()))
            run(coord.async_complete_chore(chore.id, kid.id))
            before = coord.boss_state()
            saved = copy.deepcopy(storage._data)
            # A fresh coordinator over the same stored data, as after a restart.
            coord2, storage2, _mod2, *_ = _setup()
            storage2._data = saved
            assert coord2.boss_state() == before


class TestWebSocket:
    def test_commands_are_registered_and_in_the_panel_snapshot(self):
        from custom_components.taskmate.websocket_boss import BOSS_COMMANDS, WS_BOSS_CLEAR, WS_BOSS_SAVE

        assert len(BOSS_COMMANDS) == 2
        assert WS_BOSS_SAVE == "taskmate/boss/save" and WS_BOSS_CLEAR == "taskmate/boss/clear"

    def test_only_an_admin_may_start_one(self):
        from custom_components.taskmate import websocket_boss
        from custom_components.taskmate.const import DOMAIN

        coord, _storage, mod, *_ = _setup()
        hass = MagicMock()
        hass.data = {DOMAIN: {"entry": coord}}
        conn = MagicMock()
        conn.user.is_admin = False
        with _clock(mod):
            run(websocket_boss.ws_boss_save(hass, conn, {"id": 1, "type": "taskmate/boss/save", **_boss()}))
        assert coord.boss_state() is None
        conn.send_result.assert_not_called()
