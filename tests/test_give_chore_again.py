"""Giving one child an extra go at a chore on a chosen day (#1429).

The extra is a one-day copy, like a postponed chore's: the original's
schedule, rotation and completions are never touched.
"""

from __future__ import annotations

import datetime as dt

import pytest
import voluptuous as vol

from custom_components.taskmate import websocket_planner as wp
from custom_components.taskmate.models import Chore, ChoreTime

from .test_completion_eligibility import run
from .test_mandatory_postpone_next_day import MON, SUN, TUE, WED, System


@pytest.fixture
def s():
    return System()


def _give(s, chore, day, on=None, hour=9, child=None, **kw):
    with s.at(on or MON, hour):
        return run(s.coord.async_give_chore_again(chore.id, child or s.mia, day, **kw))


def _refused(s, key, *args, **kw):
    before = len(s.storage.get_chores())
    with pytest.raises(ValueError) as err:
        _give(s, *args, **kw)
    assert err.value.translation_key == key
    assert len(s.storage.get_chores()) == before


def test_the_child_gets_it_on_the_chosen_day_only(s):
    chore = s.chore(requires_approval=False)
    before = chore.to_dict()
    copy = _give(s, chore, WED)

    assert (copy.name, copy.points, copy.requires_approval) == ("Tidy room", 7, False)
    assert (copy.schedule_mode, copy.created_date, copy.assigned_to) == ("one_shot", WED.isoformat(), [s.mia])
    assert s.due(s.mia, WED) == [copy.id]
    assert s.due(s.leo, WED) == []
    assert s.storage.get_chore(chore.id).to_dict() == before


def test_today_is_the_default(s):
    assert _give(s, s.chore(), None).created_date == MON.isoformat()


def test_doing_the_extra_leaves_the_regular_day_and_the_gap_alone(s):
    chore = s.chore(requires_approval=False, min_days_between=5)
    copy = _give(s, chore, WED)
    with s.at(WED):
        run(s.coord.async_complete_chore(copy.id, s.mia))
    assert s.storage.get_child(s.mia).points == 7
    next_sunday = SUN + dt.timedelta(days=7)
    assert chore.id in s.due(s.mia, next_sunday)


def test_a_rotation_keeps_its_turns(s):
    chore = s.chore(
        assignment_mode="alternating", assigned_to=[s.mia, s.leo], assignment_rotation_anchor=SUN.isoformat()
    )
    days = [SUN + dt.timedelta(days=7 * n) for n in range(3)]
    turns = [s.coord._compute_active_children(chore, d) for d in days]
    copy = _give(s, chore, MON, child=s.leo)
    assert (copy.assignment_mode, copy.assigned_to) == ("everyone", [s.leo])
    assert [s.coord._compute_active_children(s.storage.get_chore(chore.id), d) for d in days] == turns


def test_an_extra_of_a_first_come_chore_is_the_childs_own(s):
    copy = _give(s, s.chore(assignment_mode="first_come", assigned_to=[s.mia, s.leo]), MON)
    assert (copy.assignment_mode, copy.assigned_to) == ("everyone", [s.mia])


def test_refusals(s):
    chore = s.chore(due_days=["monday"])
    _refused(s, "calendar_already_scheduled", chore, MON)
    _refused(s, "calendar_past_date", chore, SUN)
    _refused(s, "child_not_found", chore, TUE, child="nobody")
    _give(s, chore, TUE)
    _refused(s, "calendar_already_scheduled", chore, TUE)
    _give(s, chore, TUE, child=s.leo)
    chore.id = "gone"
    _refused(s, "chore_not_found", Chore(name="x", id="gone2"), TUE)


def test_once_done_another_can_be_given_the_same_day(s):
    chore = s.chore(requires_approval=False)
    first = _give(s, chore, MON)
    with s.at(MON):
        run(s.coord.async_complete_chore(first.id, s.mia))
    assert _give(s, chore, MON, hour=13).id != first.id


def test_a_chore_done_today_can_be_given_again_today(s):
    chore = s.chore(due_days=["monday"], daily_limit=2)
    for hour in (8, 9):
        _refused(s, "calendar_already_scheduled", chore, MON, hour=hour)
        with s.at(MON, hour):
            run(s.coord.async_complete_chore(chore.id, s.mia))
    copy = _give(s, chore, MON, hour=13)
    assert copy.id in s.due(s.mia, MON)
    _refused(s, "calendar_already_scheduled", chore, MON, hour=13)


def test_giving_an_extra_again_points_at_the_original(s):
    chore = s.chore()
    first = _give(s, chore, MON)
    second = _give(s, first, TUE)
    assert second.postponed_from == chore.id
    _refused(s, "calendar_already_scheduled", first, TUE)


def test_a_finished_one_off_can_be_given_again(s):
    one_off = s.chore(schedule_mode="one_shot", due_days=[], created_date=SUN.isoformat(), enabled=False)
    copy = _give(s, one_off, TUE)
    assert copy.enabled
    assert s.due(s.mia, TUE) == [copy.id]


# ── mandatory ────────────────────────────────────────────────────────────────


def test_a_missed_mandatory_extra_comes_up_for_review(s):
    copy = _give(s, s.chore(), MON)
    assert (copy.mandatory, copy.mandatory_penalty_points) == (True, 3)
    s.midnight(TUE)
    miss = s.miss(copy.id, s.mia)
    with s.at(TUE):
        run(s.coord.async_dismiss_mandatory_chore(miss.id))
    assert s.storage.get_chore(copy.id) is None


def test_an_optional_extra_nobody_did_just_goes(s):
    copy = _give(s, s.chore(), MON, mandatory=False)
    assert copy.mandatory is False
    s.midnight(TUE)
    assert s.storage.get_mandatory_misses() == []
    assert s.storage.get_chore(copy.id) is None


def test_an_optional_extra_that_was_done_is_kept(s):
    copy = _give(s, s.chore(), MON, mandatory=False)
    with s.at(MON):
        run(s.coord.async_complete_chore(copy.id, s.mia))
    s.midnight(TUE)
    assert s.storage.get_chore(copy.id) is not None


def test_an_extra_never_makes_an_ordinary_chore_mandatory(s):
    assert _give(s, s.chore(mandatory=False), MON).mandatory is False


# ── given after its time of day has gone ─────────────────────────────────────


def test_a_morning_chore_given_in_the_afternoon_is_open_all_day(s):
    chore = s.chore(time_category="morning", due_time="08:00", late_penalty=4, early_bonus=2)
    late = _give(s, chore, MON, hour=14)
    assert (late.time_category, late.due_time, late.late_penalty, late.early_bonus) == ("anytime", "", 0, 0)
    other_day = _give(s, chore, TUE, hour=14)
    assert (other_day.time_category, other_day.due_time, other_day.late_penalty) == ("morning", "08:00", 4)
    assert chore.time_category == "morning"


def test_set_times_that_have_closed_are_left_out(s):
    times = [ChoreTime(name="AM", start="07:00", end="08:00"), ChoreTime(name="PM", start="18:00", end="19:00")]
    chore = s.chore(times=times, times_bonus=5)
    copy = _give(s, chore, MON, hour=14)
    assert [t.name for t in copy.times] == ["PM"]
    assert copy.times_bonus == 0
    assert [t.name for t in _give(s, chore, TUE, hour=14).times] == ["AM", "PM"]


# ── planner and commands ─────────────────────────────────────────────────────


def test_the_planner_saves_extras_with_the_rest_of_the_plan(s):
    chore = s.chore()
    change = {
        "chore_id": chore.id,
        "due_days": ["tuesday"],
        "extras": [{"child_id": s.mia, "date": WED.isoformat(), "mandatory": False}],
    }
    with s.at(MON):
        result = run(s.coord.async_apply_week_plan([change]))
    assert result["results"] == [{"chore_id": chore.id, "ok": True}]
    assert s.storage.get_chore(chore.id).due_days == ["tuesday"]
    (copy,) = s.copies(chore.id)
    assert (copy.created_date, copy.mandatory) == (WED.isoformat(), False)


@pytest.mark.parametrize(
    ("extras", "code"),
    [
        ([("mia", TUE)], "already_scheduled"),  # where the same plan moves the chore to
        ([("mia", SUN)], "past_date"),
        ([("nobody", WED)], "unknown_child"),
        ([("mia", WED), ("mia", WED)], "already_scheduled"),
    ],
)
def test_a_refused_extra_leaves_the_chore_as_it_was(s, extras, code):
    chore = s.chore()
    planned = [
        {"child_id": s.mia if who == "mia" else who, "date": day.isoformat(), "mandatory": True} for who, day in extras
    ]
    with s.at(MON):
        result = run(
            s.coord.async_apply_week_plan([{"chore_id": chore.id, "due_days": ["tuesday"], "extras": planned}])
        )
    assert (result["applied"], result["results"][0]["code"]) == (0, code)
    assert s.storage.get_chore(chore.id).due_days == ["sunday"]
    assert s.copies() == []


def test_the_change_schema_defaults_to_mandatory():
    change = wp._CHANGE_SCHEMA({"chore_id": "a", "extras": [{"child_id": "c", "date": "2026-06-24"}]})
    assert change["extras"][0]["mandatory"] is True
    with pytest.raises(vol.Invalid):
        wp._CHANGE_SCHEMA({"chore_id": "a", "extras": [{"child_id": "c", "date": "soon"}]})


def test_the_command_is_registered():
    assert wp.ws_give_chore_again in wp.PLANNER_COMMANDS
