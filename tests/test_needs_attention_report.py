"""The Needs attention report: chores never done, mostly missed or mostly sent back."""

from __future__ import annotations

import datetime as dt
from unittest.mock import MagicMock, patch

from custom_components.taskmate import websocket_chore_extras as ws
from custom_components.taskmate.coord_chore_insights import ATTENTION_IGNORE_DAYS
from custom_components.taskmate.models import ChoreCompletion

from .test_completion_eligibility import UTC, _make_system, run

WED = dt.datetime(2024, 3, 20, 12, 0, tzinfo=UTC)  # a Wednesday


def _day(offset, hour=10):
    return WED.replace(hour=hour) + dt.timedelta(days=offset)


def _system(siblings=False):
    coord, storage, mod = _make_system()
    with patch.object(mod.dt_util, "now", return_value=WED):
        kid = run(coord.async_add_child("Malia"))
        sib = run(coord.async_add_child("Vaiha")) if siblings else None
    return coord, storage, mod, kid, sib


def _chore(coord, mod, name="Sweep the patio", added_days_ago=60, **kw):
    kw.setdefault("schedule_mode", "specific_days")
    with patch.object(mod.dt_util, "now", return_value=_day(-added_days_ago)):
        return run(coord.async_add_chore(name, points=2, **kw))


def _done(storage, chore, child, *offsets, approved=True, bonus=""):
    done = []
    for off in offsets:
        comp = ChoreCompletion(
            chore_id=chore.id, child_id=child.id, completed_at=_day(off), approved=approved, bonus_subtask_id=bonus
        )
        storage.add_completion(comp)
        done.append(comp)
    return done


def _reject(coord, mod, storage, chore, child, offset, reason=""):
    """A go on ``offset`` that a parent sends back the same day."""
    comp = _done(storage, chore, child, offset, approved=False)[0]
    with patch.object(mod.dt_util, "now", return_value=_day(offset, 18)):
        run(coord.async_reject_chore(comp.id, reason=reason))


def _report(coord, mod, today_offset=0):
    with patch.object(mod.dt_util, "now", return_value=_day(today_offset, 12)):
        return coord.needs_attention_report()


def _row(report, chore):
    return next((r for r in report["chores"] if r["id"] == chore.id), None)


class TestFlags:
    def test_a_daily_chore_never_done_is_listed(self):
        coord, _storage, mod, kid, _ = _system()
        chore = _chore(coord, mod)
        report = _report(coord, mod)
        row = _row(report, chore)
        assert row["flags"] == ["never"]
        # 30 days ending today, and today is not over yet.
        assert row["due"] == 29 and row["done"] == 0
        assert row["children"] == [kid.name]
        assert report["days"] == 30 and report["start"] == "2024-02-20" and report["end"] == "2024-03-20"

    def test_fewer_than_five_due_days_is_not_judged(self):
        coord, _storage, mod, _kid, _ = _system()
        # Sundays only: 25 Feb, 3, 10 and 17 March.
        chore = _chore(coord, mod, due_days=["sunday"])
        assert _row(_report(coord, mod), chore) is None

    def test_a_new_chore_is_judged_from_the_day_it_was_added(self):
        coord, _storage, mod, _kid, _ = _system()
        new = _chore(coord, mod, "New", added_days_ago=4)
        older = _chore(coord, mod, "Older", added_days_ago=6)
        report = _report(coord, mod)
        assert _row(report, new) is None  # due 4 times so far
        assert _row(report, older)["due"] == 6

    def test_missed_over_eighty_percent(self):
        coord, storage, mod, kid, _ = _system()
        chore = _chore(coord, mod)
        _done(storage, chore, kid, -20, -10, -5, -1)  # 4 of 29
        row = _row(_report(coord, mod), chore)
        assert row["flags"] == ["missed"]
        assert (row["done"], row["due"], row["missed_percent"]) == (4, 29, 86)

    def test_exactly_eighty_percent_missed_is_not_listed(self):
        coord, storage, mod, kid, _ = _system()
        chore = _chore(coord, mod, added_days_ago=10)  # due 10 times
        _done(storage, chore, kid, -9, -1)  # 2 of 10 done, 80% missed
        assert _row(_report(coord, mod), chore) is None

    def test_a_chore_that_mostly_gets_done_is_not_listed(self):
        coord, storage, mod, kid, _ = _system()
        chore = _chore(coord, mod)
        _done(storage, chore, kid, *range(-29, 0, 2))
        assert _row(_report(coord, mod), chore) is None

    def test_pending_completions_count_as_done_and_bonus_subtasks_do_not(self):
        coord, storage, mod, kid, _ = _system()
        chore = _chore(coord, mod, added_days_ago=10)
        _done(storage, chore, kid, -3, -2, -1, approved=False)
        assert _row(_report(coord, mod), chore) is None
        other = _chore(coord, mod, "Bins", added_days_ago=10)
        _done(storage, other, kid, -3, -2, -1, bonus="b1")
        assert _row(_report(coord, mod), other)["flags"] == ["never"]

    def test_a_chore_every_child_owes_counts_each_child(self):
        coord, storage, mod, kid, sib = _system(siblings=True)
        chore = _chore(coord, mod, added_days_ago=10)
        _done(storage, chore, kid, *range(-10, 0))  # one child always, the other never
        assert _row(_report(coord, mod), chore) is None  # 10 of 20 done
        storage.remove_completions_for_chore(chore.id)
        _done(storage, chore, kid, -9, -5, -1)  # 3 of 20
        row = _row(_report(coord, mod), chore)
        assert (row["flags"], row["done"], row["due"]) == (["missed"], 3, 20)
        assert row["children"] == [kid.name, sib.name]

    def test_a_turn_taking_chore_comes_up_once_a_day(self):
        coord, _storage, mod, _kid, _sib = _system(siblings=True)
        chore = _chore(coord, mod, added_days_ago=10, assignment_mode="alternating")
        row = _row(_report(coord, mod), chore)
        assert row["due"] == 10 and len(row["children"]) == 2

    def test_holidays_and_sick_days_are_left_out(self):
        coord, storage, mod, kid, _ = _system()
        chore = _chore(coord, mod, added_days_ago=10)
        storage.get_section("sick_days", dict)[kid.id] = [_day(-2).date().isoformat(), _day(-3).date().isoformat()]
        assert _row(_report(coord, mod), chore)["due"] == 8

    def test_paused_and_weekly_target_chores_are_not_listed(self):
        coord, storage, mod, _kid, _ = _system()
        paused = _chore(coord, mod, "Paused")
        paused.enabled = False
        storage.update_chore(paused)
        weekly = _chore(coord, mod, "Weekly")
        weekly.weekly_target = 3
        storage.update_chore(weekly)
        assert _report(coord, mod)["chores"] == []


class TestRejections:
    def test_sent_back_over_half_the_time_with_the_top_reason(self):
        coord, storage, mod, kid, _ = _system()
        chore = _chore(coord, mod)
        _done(storage, chore, kid, *range(-29, -2))  # mostly done, so not "missed"
        for off in (-25, -20, -15):
            run(coord.async_reject_chore(_done(storage, chore, kid, off)[0].id))  # no reason given
        report = _report(coord, mod)
        assert _row(report, chore) is None  # 3 of 30 goes
        quiet = _chore(coord, mod, "Change bed sheets", due_days=["sunday"])
        _done(storage, quiet, kid, -17, -10)
        _reject(coord, mod, storage, quiet, kid, -12, "Not finished")
        _reject(coord, mod, storage, quiet, kid, -6, "Not finished")
        _reject(coord, mod, storage, quiet, kid, -3, "Still dusty")
        row = _row(_report(coord, mod), quiet)
        assert row["flags"] == ["rejected"]
        assert (row["rejected"], row["attempts"], row["rejected_percent"]) == (3, 5, 60)
        assert row["top_reason"] == "Not finished"

    def test_exactly_half_sent_back_is_not_listed(self):
        coord, storage, mod, kid, _ = _system()
        chore = _chore(coord, mod, due_days=["sunday"])
        _done(storage, chore, kid, -17, -10)
        _reject(coord, mod, storage, chore, kid, -12)
        _reject(coord, mod, storage, chore, kid, -6)
        assert _row(_report(coord, mod), chore) is None

    def test_one_rejection_is_not_a_pattern(self):
        coord, storage, mod, kid, _ = _system()
        chore = _chore(coord, mod, due_days=["sunday"])
        _reject(coord, mod, storage, chore, kid, -3)
        assert _row(_report(coord, mod), chore) is None

    def test_always_sent_back_is_missed_and_rejected_not_never_done(self):
        coord, storage, mod, kid, _ = _system()
        chore = _chore(coord, mod, added_days_ago=10)
        for off in (-8, -5, -2):
            _reject(coord, mod, storage, chore, kid, off, "Do it properly")
        row = _row(_report(coord, mod), chore)
        assert row["flags"] == ["missed", "rejected"]

    def test_a_childs_own_undo_is_not_a_rejection(self):
        coord, storage, mod, kid, _ = _system()
        chore = _chore(coord, mod, due_days=["sunday"])
        for off in (-8, -5, -2):
            comp = _done(storage, chore, kid, off, approved=False)[0]
            with patch.object(mod.dt_util, "now", return_value=_day(off, 18)):
                run(coord.async_reject_chore(comp.id, event="taskmate_chore_undone"))
        assert storage.get_attention_rejections() == []

    def test_old_rejections_age_out_of_the_log(self):
        coord, storage, mod, kid, _ = _system()
        chore = _chore(coord, mod, due_days=["sunday"])
        _reject(coord, mod, storage, chore, kid, -45)
        _reject(coord, mod, storage, chore, kid, -1)
        assert [r["d"] for r in storage.get_attention_rejections()] == [_day(-1).date().isoformat()]

    def test_a_removed_child_leaves_the_log(self):
        coord, storage, mod, kid, _ = _system()
        chore = _chore(coord, mod, due_days=["sunday"])
        _reject(coord, mod, storage, chore, kid, -1, "Messy")
        storage.remove_child(kid.id)
        assert storage.get_attention_rejections() == []


class TestIgnore:
    def test_ignore_hides_the_chore_for_thirty_days_then_it_comes_back(self):
        coord, storage, mod, _kid, _ = _system()
        chore = _chore(coord, mod)
        with patch.object(mod.dt_util, "now", return_value=WED):
            run(coord.async_ignore_needs_attention(chore.id))
        until = (WED.date() + dt.timedelta(days=ATTENTION_IGNORE_DAYS)).isoformat()
        report = _report(coord, mod)
        assert report["chores"] == []
        assert report["ignored"] == [{"id": chore.id, "name": chore.name, "until": until}]
        assert _row(_report(coord, mod, ATTENTION_IGNORE_DAYS - 1), chore) is None
        back = _report(coord, mod, ATTENTION_IGNORE_DAYS)
        assert _row(back, chore)["flags"] == ["never"] and back["ignored"] == []
        assert storage.get_attention_ignored() == {chore.id: until}

    def test_show_again_brings_it_back_at_once(self):
        coord, _storage, mod, _kid, _ = _system()
        chore = _chore(coord, mod)
        with patch.object(mod.dt_util, "now", return_value=WED):
            run(coord.async_ignore_needs_attention(chore.id))
            run(coord.async_ignore_needs_attention(chore.id, False))
        assert _row(_report(coord, mod), chore)["flags"] == ["never"]

    def test_deleting_a_chore_forgets_it(self):
        coord, storage, mod, _kid, _ = _system()
        chore = _chore(coord, mod)
        with patch.object(mod.dt_util, "now", return_value=WED):
            run(coord.async_ignore_needs_attention(chore.id))
        storage.remove_chore(chore.id)
        assert storage.get_attention_ignored() == {} and storage.get_attention_added() == {}


class TestReadOnlyAndOldData:
    def test_opening_the_report_writes_nothing(self):
        coord, storage, mod, _kid, _ = _system()
        _chore(coord, mod)
        storage._data.pop("needs_attention")  # an install from before this report
        _report(coord, mod)  # the sick-day lookup makes its own empty section once
        before = repr(storage._data)
        storage.async_save = MagicMock()
        coord.async_refresh.reset_mock()
        report = _report(coord, mod)
        assert repr(storage._data) == before and "needs_attention" not in storage._data
        storage.async_save.assert_not_called()
        coord.async_refresh.assert_not_called()
        # With no "added" day the chore has always been there.
        assert report["chores"][0]["due"] == 29

    def test_old_data_loads_with_nothing_stored(self):
        _coord, storage, _mod = _make_system()
        assert "needs_attention" not in storage._data
        assert storage.get_attention_added() == {}
        assert storage.get_attention_rejections() == []
        assert storage.get_attention_ignored() == {}
        assert "needs_attention" not in storage._data

    def test_a_broken_section_is_treated_as_empty(self):
        coord, storage, mod, _kid, _ = _system()
        chore = _chore(coord, mod)
        storage._data["needs_attention"] = {"added": "x", "rejected": {"a": 1}, "ignored": [1]}
        assert _row(_report(coord, mod), chore)["flags"] == ["never"]

    def test_the_report_is_not_on_any_sensor(self):
        from pathlib import Path

        import custom_components.taskmate.sensor as sensor_module

        source = Path(sensor_module.__file__).read_text(encoding="utf-8")
        assert "needs_attention" not in source and "attention_" not in source


class _Conn:
    def __init__(self, admin=True):
        self.user = MagicMock(is_admin=admin, id="u1")
        self.result = None
        self.error = None

    def send_result(self, _id, result=None):
        self.result = result

    def send_error(self, _id, code, message, **_kw):
        self.error = (code, message)


def _ws(handler, coord, msg, admin=True):
    conn = _Conn(admin)
    with patch("custom_components.taskmate.websocket._get_coordinator", return_value=coord):
        run(_gated(handler)(coord.hass, conn, {"id": 1, **msg}))
    return conn


def _gated(handler):
    """The ``_admin_only`` wrapper, under HA's ``async_response`` decorators."""
    from custom_components.taskmate.websocket import _admin_only

    inner = handler
    while hasattr(inner, "__wrapped__"):
        inner = inner.__wrapped__
    return _admin_only(inner)


class TestWebSocket:
    def test_commands_are_registered(self):
        assert ws.ws_report_attention in ws.CHORE_EXTRA_COMMANDS
        assert ws.ws_report_attention_ignore in ws.CHORE_EXTRA_COMMANDS

    def test_report_is_admin_only(self):
        coord, _storage, mod, _kid, _ = _system()
        _chore(coord, mod)
        with patch.object(mod.dt_util, "now", return_value=WED):
            denied = _ws(ws.ws_report_attention, coord, {"type": ws.WS_REPORT_ATTENTION}, admin=False)
            allowed = _ws(ws.ws_report_attention, coord, {"type": ws.WS_REPORT_ATTENTION})
        assert denied.result is None and denied.error[0] == "unauthorized"
        assert [r["flags"] for r in allowed.result["chores"]] == [["never"]]

    def test_ignore_is_admin_only_and_returns_the_new_report(self):
        coord, storage, mod, _kid, _ = _system()
        chore = _chore(coord, mod)
        msg = {"type": ws.WS_REPORT_ATTENTION_IGNORE, "chore_id": chore.id, "ignore": True}
        with patch.object(mod.dt_util, "now", return_value=WED):
            denied = _ws(ws.ws_report_attention_ignore, coord, msg, admin=False)
            assert denied.error[0] == "unauthorized" and storage.get_attention_ignored() == {}
            allowed = _ws(ws.ws_report_attention_ignore, coord, msg)
        assert allowed.result["chores"] == [] and allowed.result["ignored"][0]["id"] == chore.id

    def test_ignoring_an_unknown_chore_says_so(self):
        coord, storage, mod, _kid, _ = _system()
        msg = {"type": ws.WS_REPORT_ATTENTION_IGNORE, "chore_id": "nope", "ignore": True}
        with patch.object(mod.dt_util, "now", return_value=WED):
            conn = _ws(ws.ws_report_attention_ignore, coord, msg)
        assert conn.error[0] == "not_found" and storage.get_attention_ignored() == {}
