"""School terms: chores that show in term time only, or in the holidays only.

Holidays are entered by hand in Settings, read from a Home Assistant
calendar, or both. The gate lives in the same two places every other "is
this chore on?" question goes through, so these tests ask those places.
"""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import voluptuous as vol

from custom_components.taskmate import binary_sensor as binary_sensor_mod
from custom_components.taskmate import sensor as sensor_mod
from custom_components.taskmate import websocket
from custom_components.taskmate.const import DOMAIN
from custom_components.taskmate.coord_school_terms import clean_holidays, event_holiday_days, term_hidden
from custom_components.taskmate.models import Chore

from .test_completion_eligibility import _make_system, run

UTC = dt.UTC
# 2024-03-20 is a Wednesday; Easter 2024 ran 29 March to 14 April.
TERM_DAY = dt.date(2024, 3, 20)
HOLIDAY = dt.date(2024, 4, 3)  # also a Wednesday
EASTER = {"id": "easter", "name": "Easter", "start": "2024-03-29", "end": "2024-04-14"}
CAL = "calendar.school_holidays"


def _noon(day: dt.date) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, 12, 0, tzinfo=UTC)


def _on(mod, day: dt.date):
    return patch.object(mod.dt_util, "now", return_value=_noon(day))


def _system(holidays=None, calendar=""):
    coord, storage, mod = _make_system()
    coord.external_state_version = 0
    with _on(mod, TERM_DAY):
        kid = run(coord.async_add_child("Mia"))
    if holidays is not None:
        storage.set_setting("school_holidays", holidays)
    if calendar:
        storage.set_setting("school_calendar", calendar)
    return coord, storage, mod, kid


def _chore(storage, **fields):
    chore = Chore(name="Pack school bag", points=5, schedule_mode="specific_days", created_date="2024-01-01", **fields)
    storage.add_chore(chore)
    return chore


def _common(coord, storage):
    """The sensors' shared context, built from what is in storage."""
    coord.data = {"children": storage.get_children(), "chores": storage.get_chores()}
    return sensor_mod._compute_common(coord)


def _calendar(coord, events, state="off"):
    """Give the coordinator a calendar entity that answers get_events."""
    calls = []

    async def fake_call(domain, service, data, blocking=False, return_response=False):
        calls.append((domain, service, data))
        if isinstance(events, Exception):
            raise events
        return {data["entity_id"]: {"events": list(events)}}

    coord.hass.services = MagicMock()
    coord.hass.services.async_call = AsyncMock(side_effect=fake_call)
    entity = None if state is None else SimpleNamespace(state=state)
    coord.hass.states = SimpleNamespace(get=lambda entity_id: entity if entity_id == CAL else None)
    return calls


# ── Feature off: nothing changes ─────────────────────────────────────────────


class TestOff:
    def test_a_chore_without_the_field_is_stored_as_before(self):
        chore = Chore(name="Dishes")
        assert chore.term_mode == ""
        assert "term_mode" not in chore.to_dict()
        assert Chore.from_dict({"name": "Dishes"}).term_mode == ""

    def test_the_field_round_trips_and_rubbish_reads_as_always(self):
        assert Chore.from_dict(Chore(name="A", term_mode="term").to_dict()).term_mode == "term"
        assert Chore.from_dict(Chore(name="A", term_mode="holidays").to_dict()).term_mode == "holidays"
        assert Chore.from_dict({"name": "A", "term_mode": "sometimes"}).term_mode == ""

    def test_nothing_is_configured_on_a_fresh_install(self):
        coord, storage, mod, kid = _system()
        assert coord.school_terms_configured() is False
        assert coord.school_holiday_ranges() == []
        assert coord.is_school_holiday(HOLIDAY) is False
        assert "school_terms" not in storage.data

    def test_plain_chores_are_untouched_even_with_holidays_entered(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        chore = _chore(storage)
        assert coord._is_chore_scheduled_for_date(chore, HOLIDAY) is True
        assert coord._is_chore_scheduled_for_date(chore, TERM_DAY) is True
        with _on(mod, HOLIDAY):
            assert coord.is_chore_available_for_child(chore, kid.id) is True

    def test_a_when_does_nothing_until_holidays_are_set_up(self):
        coord, storage, mod, kid = _system()
        only_holidays = _chore(storage, term_mode="holidays")
        only_term = _chore(storage, term_mode="term")
        for chore in (only_holidays, only_term):
            assert coord._is_chore_scheduled_for_date(chore, TERM_DAY) is True
            with _on(mod, TERM_DAY):
                assert coord.is_chore_available_for_child(chore, kid.id) is True

    def test_the_minutely_step_does_nothing_and_saves_nothing(self):
        coord, storage, mod, kid = _system()
        storage.async_save = AsyncMock()
        coord.hass.services.async_call = AsyncMock()
        assert run(coord.async_check_school_calendar()) is False
        coord.hass.services.async_call.assert_not_called()
        storage.async_save.assert_not_called()
        assert "school_terms" not in storage.data

    def test_a_plain_chore_record_gains_nothing(self):
        coord, storage, mod, kid = _system()
        _chore(storage)
        with _on(mod, TERM_DAY):
            record = sensor_mod._build_chores_list(coord, _common(coord, storage))[0]
        assert "term_mode" not in record
        assert coord.school_terms_in_use() is False

    def test_term_hidden_never_touches_a_coordinator_for_a_plain_chore(self):
        assert term_hidden(object(), Chore(name="A")) is False
        # A partial coordinator (as some tests build) simply has no opinion.
        assert term_hidden(object(), Chore(name="A", term_mode="term"), HOLIDAY) is False


# ── Hand-entered holidays ────────────────────────────────────────────────────


class TestManualHolidays:
    def test_inside_a_range_is_holiday_and_both_ends_count(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        assert coord.school_terms_configured() is True
        assert coord.is_school_holiday(dt.date(2024, 3, 28)) is False
        assert coord.is_school_holiday(dt.date(2024, 3, 29)) is True
        assert coord.is_school_holiday(dt.date(2024, 4, 14)) is True
        assert coord.is_school_holiday(dt.date(2024, 4, 15)) is False
        assert coord.school_holiday_on(HOLIDAY)["name"] == "Easter"

    def test_today_is_home_assistants_local_date(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        with _on(mod, HOLIDAY):
            assert coord.is_school_holiday() is True
        with _on(mod, TERM_DAY):
            assert coord.is_school_holiday() is False
            assert coord.next_school_holiday()["start"] == "2024-03-29"

    def test_term_time_only_is_off_in_the_holidays(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        chore = _chore(storage, term_mode="term")
        assert coord._is_chore_scheduled_for_date(chore, TERM_DAY) is True
        assert coord._is_chore_scheduled_for_date(chore, HOLIDAY) is False
        with _on(mod, TERM_DAY):
            assert coord.is_chore_available_for_child(chore, kid.id) is True
        with _on(mod, HOLIDAY):
            assert coord.is_chore_available_for_child(chore, kid.id) is False

    def test_holidays_only_is_off_in_term_time(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        chore = _chore(storage, term_mode="holidays")
        assert coord._is_chore_scheduled_for_date(chore, TERM_DAY) is False
        assert coord._is_chore_scheduled_for_date(chore, HOLIDAY) is True
        with _on(mod, TERM_DAY):
            assert coord.is_chore_available_for_child(chore, kid.id) is False
        with _on(mod, HOLIDAY):
            assert coord.is_chore_available_for_child(chore, kid.id) is True

    def test_a_recurring_chore_is_gated_too(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        chore = Chore(name="Spelling", schedule_mode="recurring", recurrence="weekly", term_mode="term")
        storage.add_chore(chore)
        with _on(mod, HOLIDAY):
            assert coord.is_chore_available_for_child(chore, kid.id) is False
        with _on(mod, TERM_DAY):
            assert coord.is_chore_available_for_child(chore, kid.id) is True

    def test_an_occurrence_moved_onto_a_holiday_stays_off(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        chore = _chore(storage, term_mode="term", due_days=["monday"])
        chore.moved_occurrences = {"2024-04-01": HOLIDAY.isoformat()}
        assert coord._is_chore_scheduled_for_date(chore, HOLIDAY) is False

    def test_the_availability_matrix_follows(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        term = _chore(storage, term_mode="term")
        hols = _chore(storage, term_mode="holidays")
        with _on(mod, HOLIDAY):
            matrix = sensor_mod._build_chore_availability(coord, _common(coord, storage))
        assert matrix[term.id][kid.id] is False
        assert matrix[hols.id][kid.id] is True

    def test_tomorrow_preview_leaves_it_out(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        chore = _chore(storage, term_mode="term")
        with _on(mod, dt.date(2024, 3, 28)):  # tomorrow is the first day of Easter
            assert chore.id not in coord.tomorrow_chore_ids(kid.id)
        with _on(mod, TERM_DAY):
            assert chore.id in coord.tomorrow_chore_ids(kid.id)

    def test_removing_every_holiday_brings_every_chore_back(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        chore = _chore(storage, term_mode="holidays")
        assert coord._is_chore_scheduled_for_date(chore, TERM_DAY) is False
        storage.set_setting("school_holidays", [])
        assert coord.school_terms_configured() is False
        assert coord._is_chore_scheduled_for_date(chore, TERM_DAY) is True

    def test_broken_entries_are_skipped_and_reversed_ones_put_right(self):
        assert clean_holidays("nope") == []
        cleaned = clean_holidays([{"start": "2024-04-14", "end": "2024-03-29"}, {"start": "soon"}, "x", {}])
        assert [(h["start"], h["end"]) for h in cleaned] == [("2024-03-29", "2024-04-14")]


# ── Missed chores, streak days and insights agree ────────────────────────────


class TestEndOfTheCalendar:
    """A holiday saved before dates were capped can run to 9999-12-31."""

    def test_a_span_after_one_that_never_ends_merges_into_it(self):
        coord, storage, mod, kid = _system(
            holidays=[
                {"id": "a", "name": "Forever", "start": "2024-01-01", "end": "9999-12-31"},
                {"id": "b", "name": "Later", "start": "2024-06-01", "end": "2024-06-10"},
            ]
        )
        _chore(storage, term_mode="term")
        with _on(mod, TERM_DAY):
            assert coord.school_holiday_spans() == [["2024-01-01", "9999-12-31"]]
            assert coord.school_terms_state()["holiday"]["name"] == "Forever"
            _common(coord, storage)
            attrs = sensor_mod.TaskMateChoresSensor(coord, MagicMock(entry_id="e1"))._build_attributes()
        assert attrs["school_holidays"] == [["2024-01-01", "9999-12-31"]]


class TestNeverMissedOrDue:
    def _mandatory(self, storage, kid, **fields):
        return _chore(storage, mandatory=True, time_category="afternoon", assigned_to=[kid.id], **fields)

    def _detect(self, coord, mod, day):
        coord.hass.bus = MagicMock()
        coord.mandatory_postpone = {}
        with _on(mod, day + dt.timedelta(days=1)):
            return run(coord.async_detect_mandatory_misses("afternoon", day))

    def test_no_miss_for_a_term_time_chore_on_a_holiday(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        self._mandatory(storage, kid, term_mode="term")
        assert self._detect(coord, mod, HOLIDAY) == 0
        assert storage.get_mandatory_misses() == []

    def test_still_a_miss_on_a_term_day(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        chore = self._mandatory(storage, kid, term_mode="term")
        assert self._detect(coord, mod, TERM_DAY) == 1
        assert storage.get_mandatory_misses()[0].chore_id == chore.id

    def test_no_miss_for_a_holiday_chore_in_term_time(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        self._mandatory(storage, kid, term_mode="holidays")
        assert self._detect(coord, mod, TERM_DAY) == 0
        assert self._detect(coord, mod, HOLIDAY) == 1

    def test_a_plain_mandatory_chore_is_missed_as_before(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        self._mandatory(storage, kid)
        assert self._detect(coord, mod, HOLIDAY) == 1

    def test_projection_and_friction_skip_the_gated_days(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        chore = _chore(storage, term_mode="term")
        assert coord._chore_falls_on(chore, TERM_DAY) is True
        assert coord._chore_falls_on(chore, HOLIDAY) is False
        # 25 March to 7 April: 4 term days, then 10 days of Easter.
        start, end = dt.date(2024, 3, 25), dt.date(2024, 4, 7)
        assert coord._expected_occurrences(chore, start, end) == 4
        assert coord._expected_occurrences(_chore(storage, term_mode="holidays"), start, end) == 10
        assert coord._expected_occurrences(_chore(storage), start, end) == 14


# ── Reading a calendar ───────────────────────────────────────────────────────


class TestEventDays:
    def test_an_all_day_event_ends_the_day_before_its_end_date(self):
        assert event_holiday_days({"start": "2024-03-29", "end": "2024-04-15"}) == (
            dt.date(2024, 3, 29),
            dt.date(2024, 4, 14),
        )

    def test_a_single_all_day_event(self):
        assert event_holiday_days({"start": "2024-05-06", "end": "2024-05-07"}) == (
            dt.date(2024, 5, 6),
            dt.date(2024, 5, 6),
        )
        assert event_holiday_days({"start": "2024-05-06"}) == (dt.date(2024, 5, 6), dt.date(2024, 5, 6))

    def test_a_short_timed_event_is_not_a_holiday(self):
        assert event_holiday_days({"start": "2024-03-20T18:00:00+00:00", "end": "2024-03-20T20:00:00+00:00"}) is None

    def test_a_timed_event_counts_only_for_whole_days(self):
        event = {"start": "2024-03-29T15:30:00+00:00", "end": "2024-04-15T08:45:00+00:00"}
        assert event_holiday_days(event) == (dt.date(2024, 3, 30), dt.date(2024, 4, 14))
        midnight = {"start": "2024-03-29T00:00:00+00:00", "end": "2024-03-31T00:00:00+00:00"}
        assert event_holiday_days(midnight) == (dt.date(2024, 3, 29), dt.date(2024, 3, 30))

    def test_rubbish_is_ignored(self):
        assert event_holiday_days({}) is None
        assert event_holiday_days({"start": "whenever", "end": None}) is None


class TestCalendar:
    EVENTS = [
        {"summary": "Easter holidays", "start": "2024-03-29", "end": "2024-04-15"},
        {"summary": "Parents' evening", "start": "2024-03-20T18:00:00+00:00", "end": "2024-03-20T20:00:00+00:00"},
    ]

    def test_a_read_keeps_a_copy_and_the_chores_follow(self):
        coord, storage, mod, kid = _system(calendar=CAL)
        calls = _calendar(coord, self.EVENTS)
        chore = _chore(storage, term_mode="term")
        with _on(mod, TERM_DAY):
            assert run(coord.async_read_school_calendar()) is True
        assert calls[0][:2] == ("calendar", "get_events")
        assert calls[0][2]["entity_id"] == CAL
        assert calls[0][2]["start_date_time"] < _noon(TERM_DAY) < calls[0][2]["end_date_time"]
        assert storage.data["school_terms"]["ranges"] == [
            {"name": "Easter holidays", "start": "2024-03-29", "end": "2024-04-14"}
        ]
        assert coord.is_school_holiday(HOLIDAY) is True
        assert coord.is_school_holiday(TERM_DAY) is False  # the parents' evening is not a holiday
        assert coord._is_chore_scheduled_for_date(chore, HOLIDAY) is False
        assert coord.school_holiday_on(HOLIDAY)["source"] == "calendar"
        coord.async_refresh.assert_awaited()

    def test_the_calendar_adds_to_the_hand_entered_list(self):
        inset = {"name": "Inset day", "start": "2024-03-20", "end": "2024-03-20"}
        coord, storage, mod, kid = _system(holidays=[inset], calendar=CAL)
        _calendar(coord, self.EVENTS)
        with _on(mod, TERM_DAY):
            run(coord.async_read_school_calendar())
        assert coord.is_school_holiday(TERM_DAY) is True
        assert coord.is_school_holiday(HOLIDAY) is True
        assert [r["source"] for r in coord.school_holiday_ranges()] == ["manual", "calendar"]

    def test_configured_before_the_first_read_falls_back_to_the_list(self):
        coord, storage, mod, kid = _system(holidays=[EASTER], calendar=CAL)
        assert coord.school_terms_configured() is True
        assert coord.is_school_holiday(HOLIDAY) is True
        assert coord.is_school_holiday(dt.date(2024, 5, 27)) is False

    @pytest.mark.parametrize("state", [None, "unavailable", "unknown"])
    def test_an_unavailable_calendar_is_not_asked_and_the_list_carries_on(self, state):
        coord, storage, mod, kid = _system(holidays=[EASTER], calendar=CAL)
        calls = _calendar(coord, self.EVENTS, state=state)
        chore = _chore(storage, term_mode="term")
        with _on(mod, TERM_DAY):
            assert run(coord.async_read_school_calendar()) is False
        assert calls == []
        assert coord._is_chore_scheduled_for_date(chore, HOLIDAY) is False
        assert coord._is_chore_scheduled_for_date(chore, TERM_DAY) is True
        assert coord.school_terms_state()["calendar"]["ok"] is False

    def test_a_calendar_that_raises_never_breaks_anything(self):
        coord, storage, mod, kid = _system(holidays=[EASTER], calendar=CAL)
        _calendar(coord, RuntimeError("boom"))
        with _on(mod, TERM_DAY):
            assert run(coord.async_read_school_calendar()) is False
            assert run(coord.async_check_school_calendar()) is False
        assert coord.is_school_holiday(HOLIDAY) is True

    def test_a_strange_answer_is_ignored(self):
        coord, storage, mod, kid = _system(calendar=CAL)
        _calendar(coord, [])
        coord.hass.services.async_call = AsyncMock(return_value=None)
        with _on(mod, TERM_DAY):
            assert run(coord.async_read_school_calendar()) is False
        assert "ranges" not in storage.data.get("school_terms", {})

    def test_the_last_good_copy_survives_a_later_failure(self):
        coord, storage, mod, kid = _system(calendar=CAL)
        _calendar(coord, self.EVENTS)
        with _on(mod, TERM_DAY):
            run(coord.async_read_school_calendar())
        _calendar(coord, self.EVENTS, state="unavailable")
        with _on(mod, TERM_DAY):
            assert run(coord.async_read_school_calendar()) is False
        assert coord.is_school_holiday(HOLIDAY) is True

    def test_the_minutely_step_reads_once_then_waits(self):
        coord, storage, mod, kid = _system(calendar=CAL)
        calls = _calendar(coord, self.EVENTS)
        with _on(mod, TERM_DAY):
            assert run(coord.async_check_school_calendar()) is True
            assert run(coord.async_check_school_calendar()) is False
        assert len(calls) == 1
        # The calendar entity changed state: read again on the next tick.
        coord.school_calendar_changed()
        with _on(mod, TERM_DAY):
            run(coord.async_check_school_calendar())
        assert len(calls) == 2
        # ... and again once the copy is six hours old.
        with patch.object(mod.dt_util, "now", return_value=_noon(TERM_DAY) + dt.timedelta(hours=7)):
            run(coord.async_check_school_calendar())
        assert len(calls) == 3

    def test_an_unchanged_read_does_not_save_again(self):
        coord, storage, mod, kid = _system(calendar=CAL)
        _calendar(coord, self.EVENTS)
        with _on(mod, TERM_DAY):
            assert run(coord.async_read_school_calendar()) is True
            storage.async_save = AsyncMock()
            assert run(coord.async_read_school_calendar()) is False
        storage.async_save.assert_not_called()

    def test_another_calendars_copy_is_never_used(self):
        coord, storage, mod, kid = _system(calendar=CAL)
        _calendar(coord, self.EVENTS)
        with _on(mod, TERM_DAY):
            run(coord.async_read_school_calendar())
        storage.set_setting("school_calendar", "calendar.other")
        assert coord.is_school_holiday(HOLIDAY) is False

    def test_taking_the_calendar_away_forgets_its_copy(self):
        coord, storage, mod, kid = _system(calendar=CAL)
        _calendar(coord, self.EVENTS)
        with _on(mod, TERM_DAY):
            run(coord.async_read_school_calendar())
            storage.set_setting("school_calendar", "")
            assert run(coord.async_check_school_calendar()) is True
        assert "school_terms" not in storage.data
        assert coord.school_terms_configured() is False

    def test_the_calendar_is_watched_like_a_visibility_entity(self):
        coord, storage, mod, kid = _system(calendar=CAL)
        coord._refresh_tracked_availability_entities()
        assert CAL in coord._tracked_visibility_entities
        coord.hass.async_create_task = MagicMock()
        coord._availability_state_changed(SimpleNamespace(data={"entity_id": CAL}))
        assert coord._school_read_due is True
        assert coord.external_state_version == 1

    def test_no_calendar_is_not_watched(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        coord._refresh_tracked_availability_entities()
        assert coord._tracked_visibility_entities == set()


# ── What the cards and the panel are told ────────────────────────────────────


class TestSensors:
    def test_only_a_chore_with_a_when_carries_it(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        plain = _chore(storage)
        term = _chore(storage, term_mode="term")
        with _on(mod, TERM_DAY):
            records = {r["id"]: r for r in sensor_mod._build_chores_list(coord, _common(coord, storage))}
        assert "term_mode" not in records[plain.id]
        assert records[term.id]["term_mode"] == "term"

    def test_the_dates_are_only_published_once_a_chore_uses_them(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        _chore(storage)
        assert coord.school_terms_in_use() is False
        _chore(storage, term_mode="holidays")
        assert coord.school_terms_in_use() is True
        with _on(mod, TERM_DAY):
            assert coord.school_holiday_spans() == [["2024-03-29", "2024-04-14"]]

    def _chores_sensor_attrs(self, coord, storage):
        _common(coord, storage)
        return sensor_mod.TaskMateChoresSensor(coord, MagicMock(entry_id="e1"))._build_attributes()

    def test_the_chores_sensor_gains_the_dates_only_when_in_use(self):
        coord, storage, mod, kid = _system()
        _chore(storage)
        with _on(mod, TERM_DAY):
            before = set(self._chores_sensor_attrs(coord, storage))
            assert "school_holidays" not in before
            # Holidays entered but no chore uses them: still nothing new.
            storage.set_setting("school_holidays", [EASTER])
            assert set(self._chores_sensor_attrs(coord, storage)) == before
            _chore(storage, term_mode="term")
            attrs = self._chores_sensor_attrs(coord, storage)
        assert set(attrs) == before | {"school_holidays"}
        assert attrs["school_holidays"] == [["2024-03-29", "2024-04-14"]]

    def test_spans_merge_overlaps_and_drop_long_past_holidays(self):
        coord, storage, mod, kid = _system(
            holidays=[
                {"start": "2023-12-20", "end": "2024-01-05"},
                EASTER,
                {"start": "2024-04-15", "end": "2024-04-16"},
                {"start": "2024-07-20", "end": "2024-09-01"},
            ]
        )
        with _on(mod, TERM_DAY):
            assert coord.school_holiday_spans() == [["2024-03-29", "2024-04-16"], ["2024-07-20", "2024-09-01"]]

    def test_panel_state(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        with _on(mod, HOLIDAY):
            state = coord.school_terms_state()
        assert state["configured"] is True
        assert state["holiday"]["name"] == "Easter"
        assert state["spans"] == [["2024-03-29", "2024-04-14"]]
        assert "calendar" not in state


class TestBinarySensor:
    def _sensor(self, coord):
        return binary_sensor_mod.SchoolHolidayBinarySensor(coord, MagicMock(entry_id="e1"))

    def test_on_in_the_holidays_with_the_dates(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        sensor = self._sensor(coord)
        assert sensor._attr_unique_id == "e1_school_holiday"
        with _on(mod, HOLIDAY):
            assert sensor.is_on is True
            attrs = sensor.extra_state_attributes
        assert attrs["holiday_name"] == "Easter"
        assert attrs["holiday_end"] == "2024-04-14"
        assert attrs["next_holiday_start"] == ""

    def test_off_in_term_time_with_the_next_holiday(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        sensor = self._sensor(coord)
        with _on(mod, TERM_DAY):
            assert sensor.is_on is False
            attrs = sensor.extra_state_attributes
        assert attrs["holiday_name"] == ""
        assert attrs["next_holiday_name"] == "Easter"
        assert attrs["next_holiday_start"] == "2024-03-29"

    def _setup(self, coord):
        entry = MagicMock(entry_id="e1")
        hass = MagicMock()
        hass.data = {DOMAIN: {"e1": coord}}
        coord.data = {}
        listeners = []
        coord.async_add_listener = lambda cb: listeners.append(cb)
        added = []
        registry = MagicMock()
        registry.async_get_entity_id = MagicMock(return_value="binary_sensor.taskmate_school_holiday")
        with patch.object(binary_sensor_mod.er, "async_get", return_value=registry):
            run(binary_sensor_mod.async_setup_entry(hass, entry, lambda entities: added.extend(entities)))
        return added, listeners, registry

    def _school(self, added):
        return [e for e in added if isinstance(e, binary_sensor_mod.SchoolHolidayBinarySensor)]

    def test_not_created_until_the_feature_is_set_up(self):
        coord, storage, mod, kid = _system()
        added, listeners, registry = self._setup(coord)
        assert self._school(added) == []
        assert len(added) == 1  # the pending-approvals sensor, as before

    def test_created_at_start_when_set_up(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        added, listeners, registry = self._setup(coord)
        assert len(self._school(added)) == 1

    def test_added_when_set_up_later_and_only_once(self):
        coord, storage, mod, kid = _system()
        added, listeners, registry = self._setup(coord)
        storage.set_setting("school_calendar", CAL)
        with patch.object(binary_sensor_mod.er, "async_get", return_value=registry):
            listeners[0]()
            listeners[0]()
        assert len(self._school(added)) == 1

    def test_removed_when_everything_is_cleared(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        added, listeners, registry = self._setup(coord)
        storage.set_setting("school_holidays", [])
        with patch.object(binary_sensor_mod.er, "async_get", return_value=registry):
            listeners[0]()
        registry.async_remove.assert_called_once_with("binary_sensor.taskmate_school_holiday")


# ── Saving from the panel ────────────────────────────────────────────────────


def _update_settings(coord, **fields):
    hass = MagicMock()
    hass.data = {DOMAIN: {"entry": coord}}
    conn = MagicMock()
    conn.user = SimpleNamespace(is_admin=True, id="u1", name="Parent")
    run(websocket._ws_update_settings(hass, conn, {"id": 1, "type": websocket.WS_UPDATE_SETTINGS, **fields}))
    return conn


class TestSettings:
    def _coord(self):
        coord, storage, mod, kid = _system()
        coord.async_record_audit = AsyncMock()
        coord.async_check_birthdays = AsyncMock(return_value=[])
        return coord, storage, mod

    def test_holidays_are_tidied_on_save(self):
        coord, storage, mod = self._coord()
        conn = _update_settings(
            coord,
            school_holidays=[
                {"name": " Summer ", "start": "2024-09-01", "end": "2024-07-20"},
                {"name": "Easter", "start": "2024-03-29", "end": "2024-04-14"},
            ],
        )
        assert "school_holidays" in conn.send_result.call_args.args[1]["updated"]
        saved = storage.get_setting("school_holidays")
        assert [(h["name"], h["start"], h["end"]) for h in saved] == [
            ("Easter", "2024-03-29", "2024-04-14"),
            ("Summer", "2024-07-20", "2024-09-01"),
        ]
        assert all(h["id"] for h in saved)

    def test_a_bad_date_is_refused_and_nothing_is_saved(self):
        coord, storage, mod = self._coord()
        conn = _update_settings(coord, school_holidays=[{"name": "Soon", "start": "next week", "end": "2024-04-14"}])
        assert conn.send_error.call_args.args[1] == "invalid_school_holidays"
        assert storage.get_setting("school_holidays", None) is None

    @pytest.mark.parametrize("end", ["9999-12-31", "2101-01-01"])
    def test_a_date_past_2100_is_refused(self, end):
        coord, storage, mod = self._coord()
        conn = _update_settings(coord, school_holidays=[{"name": "Forever", "start": "2024-01-01", "end": end}])
        assert conn.send_error.call_args.args[1] == "invalid_school_holidays"
        assert storage.get_setting("school_holidays", None) is None

    def test_the_last_day_of_2100_is_still_taken(self):
        coord, storage, mod = self._coord()
        _update_settings(coord, school_holidays=[{"name": "Far", "start": "2100-12-30", "end": "2100-12-31"}])
        assert storage.get_setting("school_holidays")[0]["end"] == "2100-12-31"

    def test_too_many_is_refused(self):
        coord, storage, mod = self._coord()
        many = [{"start": "2024-01-01", "end": "2024-01-02"}] * 51
        conn = _update_settings(coord, school_holidays=many)
        assert conn.send_error.call_args.args[1] == "invalid_school_holidays"

    def test_choosing_a_calendar_reads_it_straight_away(self):
        coord, storage, mod = self._coord()
        calls = _calendar(coord, TestCalendar.EVENTS)
        with _on(mod, TERM_DAY):
            _update_settings(coord, school_calendar=CAL)
        assert storage.get_setting("school_calendar") == CAL
        assert len(calls) == 1
        assert coord.is_school_holiday(HOLIDAY) is True

    def test_clearing_the_calendar_drops_its_holidays(self):
        coord, storage, mod = self._coord()
        _calendar(coord, TestCalendar.EVENTS)
        with _on(mod, TERM_DAY):
            _update_settings(coord, school_calendar=CAL)
            _update_settings(coord, school_calendar="")
        assert coord.school_terms_configured() is False
        assert "school_terms" not in storage.data

    def test_the_schemas_take_only_what_makes_sense(self):
        settings = vol.Schema(websocket._UPDATE_SETTINGS_SCHEMA, extra=vol.ALLOW_EXTRA)
        msg = {"type": websocket.WS_UPDATE_SETTINGS, "id": 1}
        assert settings({**msg, "school_calendar": " calendar.school "})["school_calendar"] == "calendar.school"
        assert settings({**msg, "school_calendar": ""})["school_calendar"] == ""
        with pytest.raises(vol.Invalid):
            settings({**msg, "school_calendar": "switch.holiday"})
        assert "school_calendar" in websocket._SUBKEY_SETTINGS

        chore = vol.Schema(websocket._chore_payload_schema(require_name=False), extra=vol.ALLOW_EXTRA)
        for mode in ("", "term", "holidays"):
            assert chore({"term_mode": mode})["term_mode"] == mode
        with pytest.raises(vol.Invalid):
            chore({"term_mode": "weekends"})
        assert "term_mode" in websocket._CHORE_EDITABLE_FIELDS

    def test_the_panel_snapshot_carries_it_only_once_set_up(self):
        coord, storage, mod = self._coord()
        with _on(mod, TERM_DAY):
            assert "school_terms" not in websocket._build_state_snapshot(coord)
            storage.set_setting("school_holidays", [EASTER])
            snapshot = websocket._build_state_snapshot(coord)
        assert snapshot["school_terms"]["spans"] == [["2024-03-29", "2024-04-14"]]
        # A parent who may manage chores sees it too: the chore editor reads it.
        assert "school_terms" in websocket._CHORE_MANAGER_STATE_KEYS


# ── Today on the cards, and doing a hidden chore anyway ──────────────────────
# Found on a real Home Assistant: a "term time only" chore stayed on the child
# card in the holidays. The cards only ask the availability matrix about
# recurring chores; for the rest, the chore record's `occ_today: false` is what
# takes a chore off today (tests/frontend/taskmate-school-terms.test.cjs).


class TestTodayFlag:
    def _records(self, coord, storage, mod, day):
        with _on(mod, day):
            return {r["id"]: r for r in sensor_mod._build_chores_list(coord, _common(coord, storage))}

    def test_a_term_chore_is_flagged_off_today_in_the_holidays(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        term = _chore(storage, term_mode="term")
        hols = _chore(storage, term_mode="holidays")
        plain = _chore(storage)
        records = self._records(coord, storage, mod, HOLIDAY)
        assert records[term.id]["occ_today"] is False
        assert "occ_today" not in records[hols.id]
        assert "occ_today" not in records[plain.id]

    def test_a_holiday_chore_is_flagged_off_today_in_term_time(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        term = _chore(storage, term_mode="term")
        hols = _chore(storage, term_mode="holidays")
        records = self._records(coord, storage, mod, TERM_DAY)
        assert "occ_today" not in records[term.id]
        assert records[hols.id]["occ_today"] is False

    def test_a_recurring_chore_is_flagged_too(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        chore = Chore(name="Spelling", schedule_mode="recurring", recurrence="weekly", term_mode="term")
        storage.add_chore(chore)
        assert self._records(coord, storage, mod, HOLIDAY)[chore.id]["occ_today"] is False

    def test_the_flag_beats_an_occurrence_moved_onto_today(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        chore = _chore(storage, term_mode="term", due_days=["monday"])
        chore.moved_occurrences = {"2024-04-01": HOLIDAY.isoformat()}
        storage.update_chore(chore)
        assert self._records(coord, storage, mod, HOLIDAY)[chore.id]["occ_today"] is False

    def test_nothing_is_flagged_until_school_terms_are_set_up(self):
        coord, storage, mod, kid = _system()
        chore = _chore(storage, term_mode="holidays")
        assert "occ_today" not in self._records(coord, storage, mod, TERM_DAY)[chore.id]

    def test_the_servers_own_due_list_leaves_it_out(self):
        """What the kiosk, the to-do list, the watch and voice all read."""
        coord, storage, mod, kid = _system(holidays=[EASTER])
        term = _chore(storage, term_mode="term")
        hols = _chore(storage, term_mode="holidays")
        with _on(mod, HOLIDAY):
            assert [c.id for c in coord.get_due_chores_for_child(kid.id)] == [hols.id]
        with _on(mod, TERM_DAY):
            assert [c.id for c in coord.get_due_chores_for_child(kid.id)] == [term.id]


class TestCompletingAHiddenChore:
    def _complete(self, coord, mod, day, chore, kid, **kwargs):
        coord.hass.bus = MagicMock()
        coord.badges = None
        with _on(mod, day):
            return run(coord.async_complete_chore(chore.id, kid.id, **kwargs))

    def test_a_term_chore_is_refused_in_the_holidays_and_says_why(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        chore = _chore(storage, term_mode="term", requires_approval=False)
        with pytest.raises(ValueError) as err:
            self._complete(coord, mod, HOLIDAY, chore, kid)
        assert err.value.translation_key == "chore_term_time_only"
        assert "term time only" in str(err.value) and "Pack school bag" in str(err.value)
        assert storage.get_completions() == []
        assert storage.get_child(kid.id).points == 0

    def test_a_holiday_chore_is_refused_in_term_time_and_says_why(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        chore = _chore(storage, term_mode="holidays", requires_approval=False)
        with pytest.raises(ValueError) as err:
            self._complete(coord, mod, TERM_DAY, chore, kid)
        assert err.value.translation_key == "chore_holidays_only"
        assert storage.get_completions() == []

    def test_a_parent_is_told_the_same(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        chore = _chore(storage, term_mode="term", requires_approval=False)
        with pytest.raises(ValueError) as err:
            self._complete(coord, mod, HOLIDAY, chore, kid, as_parent=True)
        assert err.value.translation_key == "chore_term_time_only"
        assert storage.get_completions() == []

    def test_it_can_be_done_on_a_day_it_is_on(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        chore = _chore(storage, term_mode="term", requires_approval=False)
        assert self._complete(coord, mod, TERM_DAY, chore, kid) is not None
        assert len(storage.get_completions()) == 1

    def test_a_plain_chore_is_done_as_before_on_a_holiday(self):
        coord, storage, mod, kid = _system(holidays=[EASTER])
        chore = _chore(storage, requires_approval=False)
        assert self._complete(coord, mod, HOLIDAY, chore, kid) is not None

    def test_nothing_is_refused_until_school_terms_are_set_up(self):
        coord, storage, mod, kid = _system()
        chore = _chore(storage, term_mode="holidays", requires_approval=False)
        assert self._complete(coord, mod, TERM_DAY, chore, kid) is not None

    def test_both_reasons_are_translated_everywhere(self):
        import json
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent / "custom_components" / "taskmate"
        for path in [root / "strings.json", *sorted((root / "translations").glob("*.json"))]:
            messages = json.loads(path.read_text(encoding="utf-8"))["exceptions"]
            for key in ("chore_term_time_only", "chore_holidays_only"):
                assert "{name}" in messages[key]["message"], f"{path.name}: {key}"
