"""Alternating chores move on once per occurrence, not once per day (#1172)."""

from __future__ import annotations

import datetime as dt
from datetime import date, timezone

import pytest

from custom_components.taskmate.coord_assignments import rotation_anchor, rotation_steps
from custom_components.taskmate.models import Child, Chore

from .conftest import dt_util_mock, run_async
from .test_assignment_modes import _coord

MONDAY = date(2026, 4, 20)


@pytest.fixture(autouse=True)
def _restore_clock():
    saved = dt_util_mock._now
    yield
    dt_util_mock._now = saved


def _kids(n):
    return [Child(name=chr(ord("A") + i)) for i in range(n)]


def _picks(coord, chore, days):
    names = {c: i for i, c in enumerate(chore.assigned_to)}
    return [names[coord._compute_active_children(chore, d)[0]] for d in days]


def _alt(kids, **kw):
    return Chore(
        name="Job",
        assigned_to=[k.id for k in kids],
        assignment_mode="alternating",
        assignment_rotation_anchor=MONDAY.isoformat(),
        **kw,
    )


def test_daily_chore_still_moves_every_day():
    kids = _kids(2)
    chore = _alt(kids)
    days = [MONDAY + dt.timedelta(days=i) for i in range(4)]
    assert _picks(_coord(kids), chore, days) == [0, 1, 0, 1]


def test_every_2_days_with_two_children_alternates():
    kids = _kids(2)
    chore = _alt(kids, schedule_mode="recurring", recurrence="every_2_days")
    days = [MONDAY + dt.timedelta(days=2 * i) for i in range(4)]
    assert _picks(_coord(kids), chore, days) == [0, 1, 0, 1]


def test_weekly_with_seven_children_reaches_everyone():
    kids = _kids(7)
    chore = _alt(kids, schedule_mode="recurring", recurrence="weekly", recurrence_day="monday")
    days = [MONDAY + dt.timedelta(weeks=i) for i in range(8)]
    assert _picks(_coord(kids), chore, days) == [0, 1, 2, 3, 4, 5, 6, 0]


def test_weekly_due_day_differs_from_anchor_weekday():
    kids = _kids(2)
    # Anchored on a Monday, due on Thursdays: each Thursday is a new turn.
    chore = _alt(kids, schedule_mode="recurring", recurrence="weekly", recurrence_day="thursday")
    days = [MONDAY + dt.timedelta(days=3 + 7 * i) for i in range(4)]
    assert _picks(_coord(kids), chore, days) == [0, 1, 0, 1]


def test_specific_days_counts_only_chosen_weekdays():
    kids = _kids(2)
    chore = _alt(kids, due_days=["monday", "wednesday", "friday"])
    # Mon, Wed, Fri, Mon — used to be A, A, A, B (day counts 0, 2, 4, 7).
    days = [MONDAY, MONDAY + dt.timedelta(days=2), MONDAY + dt.timedelta(days=4), MONDAY + dt.timedelta(days=7)]
    assert _picks(_coord(kids), chore, days) == [0, 1, 0, 1]


def test_monthly_moves_once_a_month():
    kids = _kids(3)
    chore = _alt(kids, schedule_mode="recurring", recurrence="monthly")
    days = [date(2026, 4, 20), date(2026, 5, 20), date(2026, 6, 20), date(2026, 7, 20)]
    assert _picks(_coord(kids), chore, days) == [0, 1, 2, 0]


def test_steps_are_symmetric_before_the_anchor():
    chore = Chore(name="x", due_days=["monday", "thursday"])
    later = MONDAY + dt.timedelta(days=10)
    assert rotation_steps(chore, MONDAY, later) == -rotation_steps(chore, later, MONDAY) == 3


def test_missing_anchor_still_rotates():
    kids = _kids(2)
    chore = Chore(name="Bins", assigned_to=[k.id for k in kids], assignment_mode="alternating")
    days = [MONDAY + dt.timedelta(days=i) for i in range(4)]
    assert _picks(_coord(kids), chore, days) == [0, 1, 0, 1]
    assert rotation_anchor(chore) == rotation_anchor(Chore(name="other"))


def test_add_chore_without_start_child_stamps_today():
    kids = _kids(2)
    coord = _coord(kids)
    dt_util_mock._now = dt.datetime.combine(MONDAY, dt.time(12, 0), tzinfo=timezone.utc)
    chore = run_async(
        coord.async_add_chore(name="Bins", assigned_to=[k.id for k in kids], assignment_mode="alternating")
    )
    assert chore.assignment_rotation_anchor == MONDAY.isoformat()
    assert chore.assignment_current_child_id == kids[0].id


def test_switching_to_alternating_stamps_today_but_edits_keep_the_anchor():
    kids = _kids(2)
    coord = _coord(kids)
    dt_util_mock._now = dt.datetime.combine(MONDAY, dt.time(12, 0), tzinfo=timezone.utc)
    added = run_async(coord.async_add_chore(name="Dog", assigned_to=[k.id for k in kids]))
    chore = Chore.from_dict(added.to_dict())  # an edit arrives as a fresh object
    chore.assignment_mode = "alternating"
    run_async(coord.async_update_chore(chore))
    assert chore.assignment_rotation_anchor == MONDAY.isoformat()

    # A legacy alternating chore with no anchor is left alone by an edit.
    legacy = Chore(name="Legacy", assigned_to=[k.id for k in kids], assignment_mode="alternating")
    coord.storage.add_chore(legacy)
    edited = Chore.from_dict(legacy.to_dict())
    edited.points = 20
    run_async(coord.async_update_chore(edited))
    assert edited.assignment_rotation_anchor == ""


# ── A moved occurrence keeps the turn of its original day (#1430) ────────────

SUNDAY = date(2026, 4, 26)
MOVED_TO = date(2026, 4, 27)
MOVE = {SUNDAY.isoformat(): MOVED_TO.isoformat()}


def _clock(day):
    dt_util_mock._now = dt.datetime.combine(day, dt.time(12, 0), tzinfo=timezone.utc)


def test_moved_sunday_keeps_its_child_and_the_rest_of_the_turns():
    kids = _kids(2)
    chore = _alt(kids, due_days=["sunday"], moved_occurrences={"2027-01-03": "2027-01-04"})
    chore.assignment_rotation_anchor = "2027-01-03"
    days = [date(2027, 1, 4), date(2027, 1, 10), date(2027, 1, 17)]
    assert _picks(_coord(kids), chore, days) == [0, 1, 0]


def test_moved_weekly_occurrence_keeps_its_child():
    kids = _kids(2)
    chore = _alt(
        kids, schedule_mode="recurring", recurrence="weekly", recurrence_day="sunday", moved_occurrences=dict(MOVE)
    )
    assert _picks(_coord(kids), chore, [MOVED_TO]) == [0]


def test_occurrence_moved_past_a_handover_stays_in_its_period():
    kids = _kids(2)
    chore = _alt(
        kids,
        due_days=["sunday"],
        assignment_rotation_period="week",
        assignment_rotation_weekday="monday",
        moved_occurrences=dict(MOVE),
    )
    assert _picks(_coord(kids), chore, [MOVED_TO]) == [0]


def test_occurrence_moved_earlier_keeps_its_child():
    kids = _kids(2)
    # Due Mondays and Thursdays: Monday the 27th (A) is done on Wednesday the
    # 22nd, ahead of Thursday the 23rd (B).
    chore = _alt(kids, due_days=["monday", "thursday"], moved_occurrences={"2026-04-27": "2026-04-22"})
    assert _picks(_coord(kids), chore, [date(2026, 4, 22), date(2026, 4, 23)]) == [0, 1]


@pytest.mark.parametrize("mode", ["random", "balanced"])
def test_hashed_picks_follow_the_original_day(mode):
    kids = _kids(3)
    coord = _coord(kids)
    chore = Chore(name="Job", assigned_to=[k.id for k in kids], assignment_mode=mode)
    coord.storage.add_chore(chore)
    origins = [MONDAY + dt.timedelta(days=i) for i in range(60)]
    before = _picks(coord, chore, origins)
    after = []
    for origin in origins:
        target = origin + dt.timedelta(days=1)
        chore.moved_occurrences = {origin.isoformat(): target.isoformat()}
        after += _picks(coord, chore, [target])
    assert after == before


def test_skip_and_swap_on_the_moved_day_still_count():
    kids = _kids(3)
    coord = _coord(kids)
    chore = _alt(kids, due_days=["sunday"], moved_occurrences=dict(MOVE))
    chore.skip_date, chore.skip_count = MOVED_TO.isoformat(), 1
    assert _picks(coord, chore, [MOVED_TO]) == [1]
    # A skip belongs to the day it was made on, not to the original day.
    chore.skip_date = SUNDAY.isoformat()
    assert _picks(coord, chore, [MOVED_TO]) == [0]
    chore.assignment_swap_date, chore.assignment_swap_child_id = MOVED_TO.isoformat(), kids[2].id
    assert _picks(coord, chore, [MOVED_TO]) == [2]


def test_starting_child_on_a_moved_day_has_it_that_day():
    kids = _kids(3)
    coord = _coord(kids)
    chore = _alt(kids, due_days=["sunday"], moved_occurrences=dict(MOVE))
    coord.storage.add_chore(chore)
    _clock(MOVED_TO)
    started = run_async(coord.async_set_chore_manual_start(chore.id, kids[1].id))
    assert started.assignment_rotation_anchor == SUNDAY.isoformat()
    active = [coord._compute_active_children(started, d) for d in (MOVED_TO, SUNDAY + dt.timedelta(weeks=1))]
    assert active == [[kids[1].id], [kids[0].id]]


def test_switching_to_alternating_on_a_moved_day_starts_with_the_first_child():
    kids = _kids(2)
    coord = _coord(kids)
    _clock(MOVED_TO)
    stored = Chore(name="Dog", assigned_to=[k.id for k in kids], due_days=["sunday"], moved_occurrences=dict(MOVE))
    coord.storage.add_chore(stored)
    chore = Chore.from_dict(stored.to_dict())
    chore.assignment_mode = "alternating"
    run_async(coord.async_update_chore(chore))
    assert chore.assignment_current_child_id == kids[0].id
    assert _picks(coord, chore, [MOVED_TO, SUNDAY + dt.timedelta(weeks=1)]) == [0, 1]
