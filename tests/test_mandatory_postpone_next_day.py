"""Postponing a missed mandatory chore puts it on the next day's list (#1427).

With no period left on its own day, the postponed occurrence becomes a one-day
copy of the chore for that child. The original chore is never touched.
"""

from __future__ import annotations

import datetime as dt
from contextlib import contextmanager
from unittest.mock import patch

import pytest

from custom_components.taskmate.models import Chore, ChoreTime, MandatoryMiss

from .test_completion_eligibility import _make_system, run

SUN = dt.date(2026, 6, 21)
MON = SUN + dt.timedelta(days=1)
TUE = SUN + dt.timedelta(days=2)
WED = SUN + dt.timedelta(days=3)

PERIODS = [
    {"id": "morning", "start": "06:00", "end": "12:00"},
    {"id": "afternoon", "start": "12:00", "end": "17:00"},
    {"id": "evening", "start": "17:00", "end": "21:00"},
]


class System:
    """A real coordinator and storage with a clock the test moves."""

    def __init__(self):
        self.coord, self.storage, self._mod = _make_system()
        self.coord.external_state_version = 0
        self.coord.get_time_periods = lambda: PERIODS
        with self.at(SUN):
            self.mia = run(self.coord.async_add_child("Mia")).id
            self.leo = run(self.coord.async_add_child("Leo")).id

    @contextmanager
    def at(self, day, hour=12, minute=0):
        now = dt.datetime(day.year, day.month, day.day, hour, minute, tzinfo=dt.UTC)
        with patch.object(self._mod.dt_util, "now", return_value=now):
            yield now

    def chore(self, **fields):
        base = {
            "name": "Tidy room",
            "points": 7,
            "mandatory": True,
            "mandatory_penalty_points": 3,
            "assigned_to": [self.mia],
            "schedule_mode": "specific_days",
            "due_days": ["sunday"],
            "created_date": "2026-01-01",
        }
        chore = Chore(**{**base, **fields})
        self.storage.add_chore(chore)
        return chore

    def midnight(self, day):
        """The whole nightly run, at the start of ``day``."""
        with self.at(day, 0) as now:
            run(self.coord._async_run_midnight_maintenance(now))

    def period_end(self, period, day):
        hour = {"morning": 12, "afternoon": 17, "evening": 21}[period]
        with self.at(day, hour, 1):
            run(self.coord.async_detect_mandatory_misses(period, day))

    def miss(self, chore_id, child_id=None):
        return next(
            m for m in self.storage.get_mandatory_misses() if m.chore_id == chore_id and child_id in (None, m.child_id)
        )

    def postpone(self, chore_id, day, hour=12, child_id=None):
        with self.at(day, hour, 5):
            run(self.coord.async_postpone_mandatory_chore(self.miss(chore_id, child_id).id))

    def copies(self, original_id=None):
        return [c for c in self.storage.get_chores() if c.postponed_from and original_id in (None, c.postponed_from)]

    def due(self, child_id, day, hour=12):
        with self.at(day, hour, 10):
            return [c.id for c in self.coord.get_due_chores_for_child(child_id)]

    def last_event(self, name):
        calls = [c.args for c in self.coord.hass.bus.async_fire.call_args_list if c.args[0] == name]
        return calls[-1][1]


@pytest.fixture
def s():
    return System()


def _missed_sunday(s, **fields):
    chore = s.chore(**fields)
    s.midnight(MON)
    return chore


def _missed_sunday_evening(s, **fields):
    """For a rotation, whose nightly hand-over runs before "anytime" misses are found."""
    chore = s.chore(time_category="evening", **fields)
    s.period_end("evening", SUN)
    s.midnight(MON)
    return chore


# ── the bug ──────────────────────────────────────────────────────────────────


def test_sunday_only_chore_postponed_on_monday_is_due_on_monday(s):
    chore = _missed_sunday(s, requires_approval=False)
    s.postpone(chore.id, MON)

    assert s.storage.get_mandatory_misses() == []
    due = s.due(s.mia, MON)
    assert len(due) == 1
    copy = s.storage.get_chore(due[0])
    assert copy.id != chore.id
    assert copy.postponed_from == chore.id
    assert (copy.name, copy.points, copy.requires_approval) == ("Tidy room", 7, False)
    assert (copy.mandatory, copy.mandatory_penalty_points) == (True, 3)
    assert (copy.schedule_mode, copy.created_date) == ("one_shot", MON.isoformat())
    assert copy.assigned_to == [s.mia]
    assert s.due(s.leo, MON) == []
    event = s.last_event("taskmate_mandatory_postponed")
    assert event["next_period"] == ""
    assert event["postponed_to"] == MON.isoformat()


# ── which day it goes to ─────────────────────────────────────────────────────


def test_after_the_last_period_it_goes_to_tomorrow(s):
    chore = s.chore(time_category="evening", due_days=["monday"])
    s.period_end("evening", MON)
    s.postpone(chore.id, MON, hour=21)

    [copy] = s.copies(chore.id)
    assert copy.created_date == TUE.isoformat()
    assert copy.time_category == "evening"
    assert copy.id not in s.due(s.mia, MON, hour=21)
    assert s.due(s.mia, TUE) == [copy.id]
    assert s.last_event("taskmate_mandatory_postponed")["postponed_to"] == TUE.isoformat()


@pytest.mark.parametrize(("hour", "target"), [(18, MON), (21, TUE)])
def test_an_earlier_days_miss_goes_to_today_while_its_period_is_open(s, hour, target):
    chore = s.chore(time_category="evening")
    s.period_end("evening", SUN)
    s.midnight(MON)
    s.postpone(chore.id, MON, hour=hour)

    assert [c.created_date for c in s.copies(chore.id)] == [target.isoformat()]
    assert s.coord.mandatory_postpone == {}


def test_a_later_period_today_still_moves_the_chore_within_the_day(s):
    chore = s.chore(time_category="morning", due_days=["monday"])
    s.period_end("morning", MON)
    s.postpone(chore.id, MON, hour=12)

    assert s.coord.mandatory_postpone == {f"{chore.id}:{s.mia}:{MON.isoformat()}": "afternoon"}
    assert s.copies() == []
    event = s.last_event("taskmate_mandatory_postponed")
    assert (event["next_period"], event["postponed_to"]) == ("afternoon", "")
    # It can still be missed in the later period.
    s.period_end("afternoon", MON)
    assert s.miss(chore.id).period_id == "afternoon"


# ── already on the list: no second entry ─────────────────────────────────────


def test_a_daily_chore_is_not_doubled(s):
    chore = _missed_sunday(s, due_days=[])
    s.postpone(chore.id, MON)
    assert s.storage.get_mandatory_misses() == []
    assert s.due(s.mia, MON) == [chore.id]


def test_a_daily_chore_for_every_child_is_not_doubled(s):
    chore = _missed_sunday(s, due_days=[], assigned_to=[])
    s.postpone(chore.id, MON, child_id=s.mia)
    assert s.copies() == []
    assert s.due(s.mia, MON) == [chore.id]


def test_an_open_recurring_chore_is_not_doubled(s):
    chore = _missed_sunday(s, schedule_mode="recurring", recurrence="monthly", recurrence_start=SUN.isoformat())
    # Never done, so its rolling window is still open the day after.
    s.postpone(chore.id, MON)
    assert s.copies() == []
    assert s.due(s.mia, MON) == [chore.id]


def test_a_recurring_occurrence_removed_from_the_target_day_gets_a_copy(s):
    chore = _missed_sunday(
        s,
        schedule_mode="recurring",
        recurrence="monthly",
        recurrence_start=SUN.isoformat(),
        moved_occurrences={MON.isoformat(): ""},
    )
    s.postpone(chore.id, MON)
    assert len(s.copies(chore.id)) == 1


def test_a_chore_that_is_the_siblings_turn_tomorrow_gets_a_copy(s):
    chore = _missed_sunday_evening(
        s,
        due_days=[],
        assigned_to=[s.mia, s.leo],
        assignment_mode="alternating",
        assignment_rotation_anchor=SUN.isoformat(),
        assignment_current_child_id=s.mia,
    )
    s.postpone(chore.id, MON, child_id=s.mia)
    [copy] = s.copies(chore.id)
    assert s.due(s.mia, MON) == [copy.id]
    assert s.due(s.leo, MON) == [chore.id]


# ── the original is left alone ───────────────────────────────────────────────


@pytest.mark.parametrize("kind", ["fixed_day", "rotation", "every_2_weeks"])
def test_the_original_chore_is_untouched(s, kind):
    fields = {
        "fixed_day": {},
        "rotation": {
            "assigned_to": [s.mia, s.leo],
            "assignment_mode": "alternating",
            "assignment_rotation_anchor": SUN.isoformat(),
            "assignment_current_child_id": s.mia,
        },
        "every_2_weeks": {
            "schedule_mode": "recurring",
            "recurrence": "every_2_weeks",
            "recurrence_day": "sunday",
            "recurrence_start": SUN.isoformat(),
        },
    }[kind]
    chore = _missed_sunday_evening(s, requires_approval=False, **fields)
    with s.at(MON, 1):
        s.storage.set_last_completed(chore.id, s.mia, "2026-06-07T10:00:00+00:00")
    before = s.storage.get_chore(chore.id).to_dict()
    last = dict(s.storage.get_last_completed(chore.id, s.mia))

    s.postpone(chore.id, MON, child_id=s.mia)
    [copy] = s.copies(chore.id)
    with s.at(MON, 15):
        assert run(s.coord.async_complete_chore(copy.id, s.mia)) is not None

    assert s.storage.get_child(s.mia).points == 7
    assert s.due(s.mia, MON, hour=16) == []
    assert s.storage.get_chore(chore.id).to_dict() == before
    assert s.storage.get_last_completed(chore.id, s.mia) == last


def test_the_copy_carries_the_chore_but_not_its_schedule(s):
    data = Chore(
        name="Tidy room",
        mandatory=True,
        assigned_to=[s.mia],
        due_days=["sunday"],
        created_date="2026-01-01",
    ).to_dict()
    data.update(
        description="Floor too",
        icon="mdi:bed",
        room="Bedroom",
        bonus_subtasks=[{"id": "b1", "name": "Dust", "points": 2}],
        min_days_between=2,
        depends_on=["another"],
        tag_ids=["tag-1"],
        template_id="make_bed",
        expires_on="2026-12-31",
        daily_limit=3,
    )
    chore = Chore.from_dict(data)
    s.storage.add_chore(chore)
    s.midnight(MON)
    s.postpone(chore.id, MON)
    [copy] = s.copies(chore.id)
    assert (copy.description, copy.icon, copy.room) == ("Floor too", "mdi:bed", "Bedroom")
    assert [(b.name, b.points) for b in copy.bonus_subtasks] == [("Dust", 2)]
    assert copy.bonus_subtasks[0].id != "b1"
    assert (copy.due_days, copy.depends_on, copy.tag_ids) == ([], [], [])
    assert (copy.template_id, copy.expires_on, copy.min_days_between, copy.daily_limit) == ("", "", 0, 1)


def test_a_split_team_chore_pays_one_share(s):
    chore = _missed_sunday(
        s, points=11, assigned_to=[s.mia, s.leo], team_size=2, team_points_mode="split", team_bonus=5
    )
    s.postpone(chore.id, MON, child_id=s.mia)
    [copy] = s.copies(chore.id)
    assert (copy.points, copy.team_size, copy.team_bonus) == (5, 0, 0)


def test_a_child_past_their_training_is_not_put_back_in_training(s):
    chore = _missed_sunday(s, training_times=1, requires_approval=False)
    s.storage.set_training(chore.id, s.mia, 1, [])
    s.postpone(chore.id, MON)
    [copy] = s.copies(chore.id)
    assert not s.coord.chore_needs_approval(copy, s.storage.get_child(s.mia))


# ── who gets it ──────────────────────────────────────────────────────────────


def test_only_the_child_whose_miss_was_postponed_gets_it(s):
    chore = _missed_sunday(s, assigned_to=[s.mia, s.leo])
    s.postpone(chore.id, MON, child_id=s.mia)
    [copy] = s.copies(chore.id)
    assert copy.assigned_to == [s.mia]
    assert s.due(s.mia, MON) == [copy.id]
    assert s.due(s.leo, MON) == []


def test_a_first_come_chore_shares_one_copy(s):
    chore = _missed_sunday(s, assigned_to=[s.mia, s.leo], assignment_mode="first_come", requires_approval=False)
    s.postpone(chore.id, MON, child_id=s.mia)
    s.postpone(chore.id, MON, child_id=s.leo)
    [copy] = s.copies(chore.id)
    assert copy.assigned_to == [s.mia, s.leo]
    assert s.due(s.mia, MON) == s.due(s.leo, MON) == [copy.id]
    with s.at(MON, 15):
        run(s.coord.async_complete_chore(copy.id, s.leo))
    assert s.due(s.mia, MON, hour=16) == []
    s.midnight(TUE)
    assert s.storage.get_mandatory_misses() == []


# ── missed again ─────────────────────────────────────────────────────────────


def _copy_missed_again(s, **fields):
    chore = _missed_sunday(s, **fields)
    s.postpone(chore.id, MON)
    [copy] = s.copies(chore.id)
    s.midnight(TUE)
    return chore, copy


def test_a_copy_missed_again_is_raised_and_can_be_postponed_again(s):
    chore, copy = _copy_missed_again(s)
    assert s.miss(copy.id).due_date == MON.isoformat()
    assert not s.storage.get_chore(copy.id).enabled

    s.postpone(copy.id, TUE)
    [again] = s.copies()
    assert (again.id, again.postponed_from) == (copy.id, chore.id)
    assert (again.created_date, again.enabled) == (TUE.isoformat(), True)
    assert s.due(s.mia, TUE) == [copy.id]

    s.midnight(WED)
    assert s.miss(copy.id).due_date == TUE.isoformat()


def test_a_missed_copy_gives_way_to_the_regular_chore(s):
    chore, copy = _copy_missed_again(s, due_days=["sunday", "tuesday"])
    s.postpone(copy.id, TUE)
    assert s.storage.get_mandatory_misses() == []
    assert s.due(s.mia, TUE) == [chore.id]
    assert s.copies() == []


def test_a_copy_done_late_is_not_brought_back(s):
    chore = s.chore(time_category="evening", requires_approval=False)
    s.period_end("evening", SUN)
    s.midnight(MON)
    s.postpone(chore.id, MON, hour=18)
    [copy] = s.copies()
    s.period_end("evening", MON)
    with s.at(MON, 21, 30):
        assert run(s.coord.async_complete_chore(copy.id, s.mia)) is not None
    s.postpone(copy.id, MON, hour=22)
    assert s.storage.get_mandatory_misses() == []
    assert s.due(s.mia, TUE) == []


@pytest.mark.parametrize("action", ["dismiss", "dismiss_all", "penalty"])
def test_resolving_a_missed_copy_removes_it(s, action):
    chore, copy = _copy_missed_again(s)
    miss_id = s.miss(copy.id).id
    with s.at(TUE):
        if action == "dismiss":
            run(s.coord.async_dismiss_mandatory_chore(miss_id))
        elif action == "dismiss_all":
            run(s.coord.async_dismiss_all_mandatory_chores())
        else:
            run(s.coord.async_apply_mandatory_penalty(miss_id))
            assert "Tidy room" in s.storage.get_points_transactions()[-1].reason
    assert s.copies() == []
    assert s.storage.get_chore(chore.id) is not None
    assert s.storage.get_mandatory_misses() == []


def test_a_shared_copy_stays_while_a_sibling_still_has_a_miss(s):
    chore = _missed_sunday(s, assigned_to=[s.mia, s.leo], assignment_mode="first_come")
    s.postpone(chore.id, MON, child_id=s.mia)
    s.postpone(chore.id, MON, child_id=s.leo)
    [copy] = s.copies()
    s.midnight(TUE)
    with s.at(TUE):
        run(s.coord.async_dismiss_mandatory_chore(s.miss(copy.id, s.mia).id))
        assert len(s.copies()) == 1
        run(s.coord.async_dismiss_mandatory_chore(s.miss(copy.id, s.leo).id))
    assert s.copies() == []


def _shared_copy_missed_again(s, **fields):
    chore = _missed_sunday(s, assigned_to=[s.mia, s.leo], assignment_mode="first_come", **fields)
    s.postpone(chore.id, MON, child_id=s.mia)
    s.postpone(chore.id, MON, child_id=s.leo)
    [copy] = s.copies()
    s.midnight(TUE)
    return copy


def _resolve(s, action, miss_id):
    if action == "dismiss":
        run(s.coord.async_dismiss_mandatory_chore(miss_id))
    elif action == "dismiss_all":
        run(s.coord.async_dismiss_all_mandatory_chores())
    else:
        run(s.coord.async_apply_mandatory_penalty(miss_id))


@pytest.mark.parametrize("action", ["dismiss", "dismiss_all", "penalty"])
def test_resolving_a_siblings_miss_keeps_the_copy_just_postponed(s, action):
    copy = _shared_copy_missed_again(s)
    s.postpone(copy.id, TUE, child_id=s.mia)
    with s.at(TUE):
        _resolve(s, action, s.miss(copy.id, s.leo).id)
    assert s.due(s.mia, TUE) == [copy.id]
    assert s.due(s.leo, TUE) == []


def test_a_sibling_already_penalised_does_not_get_the_copy_back(s):
    copy = _shared_copy_missed_again(s)
    with s.at(TUE):
        _resolve(s, "penalty", s.miss(copy.id, s.leo).id)
    s.postpone(copy.id, TUE, child_id=s.mia)
    assert s.due(s.mia, TUE) == [copy.id]
    assert s.due(s.leo, TUE) == []
    s.midnight(WED)
    assert [m.child_id for m in s.storage.get_mandatory_misses()] == [s.mia]


def test_both_siblings_postponed_again_still_share_one_copy(s):
    copy = _shared_copy_missed_again(s)
    s.postpone(copy.id, TUE, child_id=s.mia)
    s.postpone(copy.id, TUE, child_id=s.leo)
    assert [c.id for c in s.copies()] == [copy.id]
    assert s.due(s.mia, TUE) == s.due(s.leo, TUE) == [copy.id]


def test_a_copy_postponed_to_later_today_survives_a_siblings_dismissal(s):
    chore = s.chore(time_category="morning", assigned_to=[s.mia, s.leo], assignment_mode="first_come")
    s.period_end("morning", SUN)
    s.midnight(MON)
    s.postpone(chore.id, MON, hour=8, child_id=s.mia)
    s.postpone(chore.id, MON, hour=8, child_id=s.leo)
    [copy] = s.copies()
    s.period_end("morning", MON)
    s.postpone(copy.id, MON, child_id=s.mia)  # to this afternoon
    with s.at(MON, 13):
        _resolve(s, "dismiss", s.miss(copy.id, s.leo).id)
    assert [c.id for c in s.copies()] == [copy.id]


@pytest.mark.parametrize("approval", [False, True])
def test_a_shared_job_already_done_is_not_copied_again_for_a_sibling(s, approval):
    chore = _missed_sunday(s, assigned_to=[s.mia, s.leo], assignment_mode="first_come", requires_approval=approval)
    s.postpone(chore.id, MON, child_id=s.mia)
    [copy] = s.copies()
    with s.at(MON, 15):
        run(s.coord.async_complete_chore(copy.id, s.mia))
    s.postpone(chore.id, MON, hour=16, child_id=s.leo)
    assert [c.id for c in s.copies()] == [copy.id]
    assert s.due(s.leo, MON, hour=17) == []


def test_a_shared_copy_missed_on_two_days_goes_once_both_are_dismissed(s):
    copy = _shared_copy_missed_again(s)
    s.postpone(copy.id, TUE, child_id=s.mia)
    s.midnight(WED)
    with s.at(WED):
        _resolve(s, "dismiss", s.miss(copy.id, s.mia).id)
        _resolve(s, "dismiss", s.miss(copy.id, s.leo).id)
    assert s.copies() == []


@pytest.mark.parametrize("action", ["dismiss", "postpone"])
def test_a_shared_copy_missed_again_later_today_does_not_linger(s, action):
    chore = s.chore(time_category="morning", assigned_to=[s.mia, s.leo], assignment_mode="first_come")
    s.period_end("morning", SUN)
    s.midnight(MON)
    s.postpone(chore.id, MON, hour=8, child_id=s.mia)
    s.postpone(chore.id, MON, hour=8, child_id=s.leo)
    [copy] = s.copies()
    s.period_end("morning", MON)
    for child in (s.mia, s.leo):  # both to this afternoon
        s.postpone(copy.id, MON, child_id=child)
    s.period_end("afternoon", MON)
    for child in (s.mia, s.leo):
        if action == "dismiss":
            with s.at(MON, 22):
                _resolve(s, "dismiss", s.miss(copy.id, child).id)
        else:
            s.postpone(copy.id, MON, hour=22, child_id=child)
    assert s.due(s.mia, MON, hour=22) == s.due(s.leo, MON, hour=22) == []
    if action == "dismiss":
        assert s.copies() == []
    else:
        [tomorrow] = s.copies()
        assert s.due(s.mia, TUE) == s.due(s.leo, TUE) == [tomorrow.id]
    # Settled misses are not raised again.
    with s.at(MON, 23):
        run(s.coord.async_catchup_mandatory_misses())
    assert s.storage.get_mandatory_misses() == []


def test_two_misses_postponed_to_one_day_make_one_entry(s):
    chore = s.chore(due_days=["saturday", "sunday"])
    for day in (SUN - dt.timedelta(days=1), SUN):
        s.storage.add_mandatory_miss(
            MandatoryMiss(chore_id=chore.id, child_id=s.mia, due_date=day.isoformat(), period_id="anytime")
        )
    s.postpone(chore.id, MON)
    s.postpone(chore.id, MON)
    assert s.storage.get_mandatory_misses() == []
    assert len(s.due(s.mia, MON)) == 1


def test_a_missed_copy_gives_way_to_a_newer_copy_on_the_same_day(s):
    chore, old = _copy_missed_again(s)
    s.storage.add_mandatory_miss(
        MandatoryMiss(chore_id=chore.id, child_id=s.mia, due_date=MON.isoformat(), period_id="anytime")
    )
    s.postpone(chore.id, TUE)
    [newer] = [c for c in s.copies() if c.id != old.id]
    s.postpone(old.id, TUE)
    assert s.due(s.mia, TUE) == [newer.id]
    assert [c.id for c in s.copies()] == [newer.id]


def test_a_term_time_chore_postponed_into_the_holidays_shows(s):
    chore = _missed_sunday(s, term_mode="term")
    target = "custom_components.taskmate.coord_{}.term_hidden"

    def hidden(_coord, chore, *_a):
        return chore.term_mode == "term"

    with (
        patch(target.format("mandatory"), hidden),
        patch(target.format("chores"), hidden),
        patch(target.format("calendar"), hidden),
    ):
        s.postpone(chore.id, MON)
        [copy] = s.copies()
        assert s.due(s.mia, MON) == [copy.id]


def test_a_completed_copy_is_kept(s):
    chore = _missed_sunday(s, requires_approval=False)
    s.postpone(chore.id, MON)
    [copy] = s.copies()
    with s.at(MON, 15):
        run(s.coord.async_complete_chore(copy.id, s.mia))
    s.midnight(TUE)
    assert s.storage.get_mandatory_misses() == []
    # A stray miss on it must not take the finished chore with it.
    s.storage.add_mandatory_miss(
        MandatoryMiss(chore_id=copy.id, child_id=s.mia, due_date=MON.isoformat(), period_id="anytime")
    )
    with s.at(TUE):
        run(s.coord.async_dismiss_mandatory_chore(s.miss(copy.id).id))
    assert [c.id for c in s.copies()] == [copy.id]


def test_a_copy_the_parent_made_regular_is_an_ordinary_chore(s):
    chore = _missed_sunday(s)
    s.postpone(chore.id, MON)
    [copy] = s.copies()
    copy.schedule_mode = "specific_days"
    s.storage.update_chore(copy)
    s.midnight(TUE)
    assert s.storage.get_chore(copy.id).enabled
    with s.at(TUE):
        run(s.coord.async_dismiss_mandatory_chore(s.miss(copy.id).id))
    assert s.storage.get_chore(copy.id) is not None


def test_an_ordinary_one_off_still_expires_without_a_miss(s):
    one_off = s.chore(schedule_mode="one_shot", due_days=[], created_date=SUN.isoformat())
    s.midnight(MON)
    assert not s.storage.get_chore(one_off.id).enabled
    assert s.storage.get_mandatory_misses() == []


# ── storage ──────────────────────────────────────────────────────────────────


def test_postponed_from_round_trips_and_is_only_stored_when_set(s):
    chore = _missed_sunday(s)
    s.postpone(chore.id, MON)
    [copy] = s.copies()
    assert Chore.from_dict(copy.to_dict()).to_dict() == copy.to_dict()
    assert copy.to_dict()["postponed_from"] == chore.id
    assert "postponed_from" not in s.storage.get_chore(chore.id).to_dict()
    assert Chore.from_dict({"name": "Old"}).postponed_from == ""


def test_cloning_a_copy_makes_an_ordinary_chore(s):
    chore = _missed_sunday(s)
    s.postpone(chore.id, MON)
    [copy] = s.copies()
    with s.at(MON):
        clone = run(s.coord.async_clone_chore(copy.id))
    assert clone.postponed_from == ""


def test_postponing_saves_and_refreshes_once(s):
    chore = _missed_sunday(s)
    s.coord.async_refresh.reset_mock()
    with patch.object(s.storage, "async_save", wraps=s.storage.async_save) as save:
        s.postpone(chore.id, MON)
    assert save.await_count == 1
    assert s.coord.async_refresh.await_count == 1


# ── not raised again, and what never gets a copy ─────────────────────────────


def test_a_restart_does_not_raise_the_postponed_miss_again(s):
    chore = s.chore(time_category="evening", due_days=["monday"])
    s.period_end("evening", MON)
    s.postpone(chore.id, MON, hour=21)
    with s.at(MON, 22):
        run(s.coord.async_catchup_mandatory_misses())
    assert s.storage.get_mandatory_misses() == []


@pytest.mark.parametrize("extra", [{"time_id": "t1"}, {"set_id": "set1"}])
def test_set_time_and_choice_set_misses_make_no_copy(s, extra):
    chore = s.chore(times=[ChoreTime(id="t1", name="Early", start="08:00", end="09:00")])
    s.storage.add_mandatory_miss(
        MandatoryMiss(chore_id=chore.id, child_id=s.mia, due_date=SUN.isoformat(), period_id="anytime", **extra)
    )
    s.postpone(chore.id, MON, hour=22)
    assert s.copies() == []
    assert s.storage.get_mandatory_misses() == []
    assert len(s.storage.get_handled_mandatory_keys()) == 1
    assert s.last_event("taskmate_mandatory_postponed")["postponed_to"] == ""


def test_postponing_a_deleted_chores_miss_just_clears_it(s):
    chore = _missed_sunday(s)
    s.storage.remove_chore(chore.id)
    s.postpone(chore.id, MON)
    assert s.storage.get_mandatory_misses() == []
    assert s.storage.get_chores() == []


def test_deleting_the_child_removes_their_copy(s):
    chore = _missed_sunday(s)
    s.postpone(chore.id, MON)
    with s.at(MON), patch.object(s.coord, "_remove_child_entities"):
        run(s.coord.async_remove_child(s.mia))
    assert s.copies() == []
    assert s.storage.get_chore(chore.id) is not None
    assert s.due(s.leo, MON) == []
