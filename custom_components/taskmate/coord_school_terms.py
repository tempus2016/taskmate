"""School terms: chores that only show in term time, or only in the holidays.

A parent enters the school holidays once (Settings → School terms): a list
of date ranges, a Home Assistant calendar to read them from, or both. Any
day that is not inside a holiday is term time. Each chore then has a "When"
choice: always (the default), term time only, or holidays only.

The gate sits in the two places every other "is this chore on?" question
already goes through — ``_is_chore_scheduled_for_date`` for a given day and
``is_chore_available_for_child`` for today — so mandatory misses, streaks,
perfect weeks, the calendars, reminders and the availability matrix the
cards read all agree without knowing about school terms.

The calendar is never read on the way to an answer. A background read
(first one a minute after start, then every few hours and whenever the
calendar entity changes) keeps a copy of its holidays in storage, and the
answers come from that copy plus the hand-entered list. A calendar that is
missing, unavailable or broken therefore costs nothing: the hand-entered
list and the last good copy keep working.

Nothing here does anything until a holiday is entered or a calendar is
chosen; until then every chore shows whatever its "When" says.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)

TERM_MODE_TERM = "term"
TERM_MODE_HOLIDAYS = "holidays"
# "" = always, which is what every chore without the field is.
TERM_MODES = ("", TERM_MODE_TERM, TERM_MODE_HOLIDAYS)

SCHOOL_HOLIDAYS_KEY = "school_holidays"
SCHOOL_CALENDAR_KEY = "school_calendar"
MAX_SCHOOL_HOLIDAYS = 50

_SECTION = "school_terms"
_NAME_MAX = 60
# How much of the calendar is kept: far enough back for streaks and a
# late-noticed miss, far enough ahead for the calendar and week planner.
_READ_BACK = timedelta(days=60)
_READ_AHEAD = timedelta(days=400)
_MAX_CALENDAR_RANGES = 100
_REREAD_EVERY = timedelta(hours=6)
# After a failed read, try again sooner — but not every minute.
_RETRY_EVERY = timedelta(minutes=10)
_BROKEN_STATES = ("unavailable", "unknown")
# One shared "nothing here", so "still nothing" is recognised without a parse.
_NONE: list = []


def chore_term_mode(chore) -> str:
    """The chore's "When": "" (always), "term" or "holidays"."""
    mode = getattr(chore, "term_mode", "") or ""
    return mode if mode in (TERM_MODE_TERM, TERM_MODE_HOLIDAYS) else ""


def term_hidden(coordinator, chore, day: date | None = None) -> bool:
    """True when ``chore`` is off on ``day`` (default today) because of school terms.

    Safe to call on anything: a chore with no "When" never reaches the
    coordinator, and neither does a coordinator without the feature.
    """
    mode = chore_term_mode(chore)
    if not mode:
        return False
    check = getattr(coordinator, "school_term_hides", None)
    return bool(check(mode, day)) if check else False


def _as_day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def clean_holidays(raw: Any) -> list[dict[str, str]]:
    """Stored holiday entries that parse, bounds in order, sorted by start."""
    if not isinstance(raw, list):
        return []
    out = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        start, end = _as_day(entry.get("start")), _as_day(entry.get("end"))
        if start is None or end is None:
            continue
        if end < start:
            start, end = end, start
        out.append(
            {
                "id": str(entry.get("id") or "").strip() or start.isoformat(),
                "name": str(entry.get("name") or "").strip()[:_NAME_MAX],
                "start": start.isoformat(),
                "end": end.isoformat(),
            }
        )
    return sorted(out, key=lambda p: (p["start"], p["end"]))


def _event_moment(value: Any) -> date | datetime | None:
    """An event's start or end as a date (all-day) or a local datetime."""
    if isinstance(value, dict):
        value = value.get("date") or value.get("dateTime")
    if isinstance(value, datetime):
        return dt_util.as_local(value)
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value:
        return None
    try:
        if len(value) == 10:
            return date.fromisoformat(value)
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return dt_util.as_local(parsed) if parsed.tzinfo else parsed


def event_holiday_days(event: dict[str, Any]) -> tuple[date, date] | None:
    """The first and last whole local day an event covers, or None.

    An all-day event covers each of its days (its end date is the day after
    the last one). A timed event only counts for the days it covers from
    midnight to midnight, so a two-hour "parents' evening" never turns a
    school day into a holiday.
    """
    start, end = _event_moment(event.get("start")), _event_moment(event.get("end"))
    if start is None:
        return None
    if end is None:
        end = start + timedelta(days=1) if not isinstance(start, datetime) else start
    if isinstance(start, datetime):
        first = start.date() if start.time() == time(0, 0) else start.date() + timedelta(days=1)
    else:
        first = start
    if isinstance(end, datetime):
        # 23:59 is how some calendars write "to the end of the day".
        last = end.date() if end.time() >= time(23, 59) else end.date() - timedelta(days=1)
    else:
        last = end - timedelta(days=1)
    if not isinstance(start, datetime) and last < first:
        last = first  # an all-day event with no usable end is its one day
    return (first, last) if last >= first else None


class SchoolTermsMixin:
    """Holiday date ranges, and the "term time only / holidays only" gate."""

    _school_memo_key: tuple | None = None
    _school_memo: list[tuple[date, date, dict]] | None = None
    _school_read_at: datetime | None = None
    _school_read_ok: bool = False
    _school_read_due: bool = False

    # ── settings ─────────────────────────────────────────────────────────

    def get_school_holidays(self) -> list[dict[str, str]]:
        """The hand-entered holidays (validated, sorted by start)."""
        return clean_holidays(self.storage.get_setting(SCHOOL_HOLIDAYS_KEY, None))

    def school_calendar_entity(self) -> str:
        value = self.storage.get_setting(SCHOOL_CALENDAR_KEY, "")
        return value.strip() if isinstance(value, str) else ""

    def school_terms_configured(self) -> bool:
        """True once a holiday has been entered or a calendar chosen."""
        return bool(self.school_calendar_entity()) or bool(self.get_school_holidays())

    def _school_calendar_copy(self) -> list[dict[str, str]]:
        """The holidays last read from the chosen calendar (none for another one)."""
        entity_id = self.school_calendar_entity()
        if not entity_id:
            return _NONE
        section = self.storage.get_section(_SECTION, dict)
        if section.get("calendar") != entity_id:
            return _NONE
        ranges = section.get("ranges")
        return ranges if isinstance(ranges, list) else _NONE

    # ── the holidays ─────────────────────────────────────────────────────

    def _school_ranges(self) -> list[tuple[date, date, dict]]:
        """Every holiday as (first day, last day, record), hand-entered ones first."""
        raw = self.storage.get_setting(SCHOOL_HOLIDAYS_KEY, None)
        manual = raw if isinstance(raw, list) else _NONE
        copied = self._school_calendar_copy()
        # Asked for every chore on every projected day, so the parsed dates
        # are kept until either list is replaced. Both lists are only ever
        # replaced whole (a save, a calendar read), never edited in place;
        # the key holds the lists themselves so an id can't be reused.
        key = (manual, len(manual), copied, len(copied))
        old = self._school_memo_key
        if (
            old is not None
            and self._school_memo is not None
            and old[0] is manual
            and old[1] == key[1]
            and old[2] is copied
            and old[3] == key[3]
        ):
            return self._school_memo
        out: list[tuple[date, date, dict]] = []
        for source, entries in (("manual", clean_holidays(manual)), ("calendar", clean_holidays(copied))):
            for entry in entries:
                out.append(
                    (
                        date.fromisoformat(entry["start"]),
                        date.fromisoformat(entry["end"]),
                        {"name": entry["name"], "start": entry["start"], "end": entry["end"], "source": source},
                    )
                )
        out.sort(key=lambda r: (r[0], r[1]))
        self._school_memo_key, self._school_memo = key, out
        return out

    def school_holiday_ranges(self) -> list[dict[str, str]]:
        """Every holiday TaskMate knows: ``{name, start, end, source}``, sorted."""
        return [dict(record) for _first, _last, record in self._school_ranges()]

    def school_holiday_on(self, on: date | None = None) -> dict[str, str] | None:
        """The holiday covering ``on`` (default today, Home Assistant's local date)."""
        day = on or dt_util.as_local(dt_util.now()).date()
        best = None
        for first, last, record in self._school_ranges():
            if first > day:
                break
            # Of two overlapping holidays, report the one that ends last.
            if day <= last and (best is None or record["end"] > best["end"]):
                best = record
        return dict(best) if best else None

    def is_school_holiday(self, on: date | None = None) -> bool:
        return self.school_holiday_on(on) is not None

    def next_school_holiday(self, on: date | None = None) -> dict[str, str] | None:
        """The first holiday that starts after ``on`` (default today)."""
        day = on or dt_util.as_local(dt_util.now()).date()
        for first, _last, record in self._school_ranges():
            if first > day:
                return dict(record)
        return None

    def school_term_hides(self, mode: str, on: date | None = None) -> bool:
        """Whether a chore with this "When" is off on ``on``.

        Until school terms are set up nothing is hidden: a chore saved as
        "holidays only" would otherwise vanish for good the moment the last
        holiday was deleted.
        """
        if mode not in (TERM_MODE_TERM, TERM_MODE_HOLIDAYS):
            return False
        ranges = self._school_ranges()
        if not ranges and not self.school_calendar_entity():
            return False  # not set up
        day = on or dt_util.as_local(dt_util.now()).date()
        holiday = False
        for first, last, _record in ranges:
            if first > day:
                break
            if day <= last:
                holiday = True
                break
        return holiday if mode == TERM_MODE_TERM else not holiday

    def chore_term_hidden(self, chore, on: date | None = None) -> bool:
        return term_hidden(self, chore, on)

    def school_terms_in_use(self) -> bool:
        """Set up, and at least one chore has a "When" — so the cards need the dates."""
        if not self.school_terms_configured():
            return False
        return any(chore_term_mode(c) for c in self.storage.get_chores())

    def school_holiday_spans(self, on: date | None = None, limit: int = 30) -> list[list[str]]:
        """``[[start, end], ...]`` for the cards: merged, from last month on."""
        day = on or dt_util.as_local(dt_util.now()).date()
        floor = day - timedelta(days=31)
        merged: list[list[date]] = []
        for first, last, _record in self._school_ranges():
            if last < floor:
                continue
            # Subtract rather than add a day: a last day at the end of the
            # calendar has no day after it.
            if merged and (first - merged[-1][1]).days <= 1:
                merged[-1][1] = max(merged[-1][1], last)
            else:
                merged.append([first, last])
        return [[a.isoformat(), b.isoformat()] for a, b in merged[:limit]]

    def school_terms_state(self) -> dict[str, Any]:
        """What the panel shows: both sources, and how the calendar is doing."""
        entity_id = self.school_calendar_entity()
        today = dt_util.as_local(dt_util.now()).date()
        state: dict[str, Any] = {
            "configured": self.school_terms_configured(),
            "today": today.isoformat(),
            "holiday": self.school_holiday_on(today),
            "next": self.next_school_holiday(today),
            "spans": self.school_holiday_spans(today),
        }
        if entity_id:
            section = self.storage.get_section(_SECTION, dict)
            copied = clean_holidays(self._school_calendar_copy())
            state["calendar"] = {
                "entity_id": entity_id,
                "ok": self._school_calendar_readable(entity_id),
                "read_at": section.get("read_at", "") if section.get("calendar") == entity_id else "",
                "holidays": [h for h in copied if h["end"] >= today.isoformat()][:20],
            }
        return state

    # ── reading the calendar ─────────────────────────────────────────────

    def _school_calendar_readable(self, entity_id: str) -> bool:
        state = self.hass.states.get(entity_id)
        raw = getattr(state, "state", None) if state is not None else None
        return raw is not None and str(raw).strip().lower() not in _BROKEN_STATES

    def school_calendar_changed(self) -> None:
        """The calendar entity changed state: read it again on the next tick."""
        self._school_read_due = True

    async def async_check_school_calendar(self) -> bool:
        """Minutely step: re-read the calendar when it is due. True if the holidays changed."""
        entity_id = self.school_calendar_entity()
        if not entity_id:
            return await self._async_forget_school_calendar()
        now = dt_util.now()
        section = self.storage.get_section(_SECTION, dict)
        if section.get("calendar") == entity_id and not self._school_read_due and self._school_read_at is not None:
            wait = _REREAD_EVERY if self._school_read_ok else _RETRY_EVERY
            if now - self._school_read_at < wait:
                return False
        return await self.async_read_school_calendar()

    async def _async_forget_school_calendar(self) -> bool:
        """No calendar chosen: drop the copy of the one that used to be."""
        self._school_read_at = None
        self._school_read_ok = False
        self._school_read_due = False
        if not isinstance(self.storage.data.get(_SECTION), dict) or not self.storage.data.get(_SECTION):
            return False
        self.storage.data.pop(_SECTION, None)
        await self.storage.async_save()
        await self._async_school_terms_updated()
        return True

    async def async_read_school_calendar(self) -> bool:
        """Read the chosen calendar now and keep a copy. True if the holidays changed.

        Never raises. When the calendar can't be read, the copy from the last
        good read (if there is one) and the hand-entered list carry on.
        """
        entity_id = self.school_calendar_entity()
        if not entity_id:
            return False
        now = dt_util.now()
        self._school_read_at = now
        self._school_read_due = False
        self._school_read_ok = False
        try:
            if not self._school_calendar_readable(entity_id):
                _LOGGER.debug("TaskMate: school calendar %s is not available; keeping the last holidays", entity_id)
                return False
            start = dt_util.as_local(now).replace(hour=0, minute=0, second=0, microsecond=0) - _READ_BACK
            response = await self.hass.services.async_call(
                "calendar",
                "get_events",
                {"entity_id": entity_id, "start_date_time": start, "end_date_time": start + _READ_BACK + _READ_AHEAD},
                blocking=True,
                return_response=True,
            )
            ranges = self._school_ranges_from_response(entity_id, response)
        except Exception as err:  # noqa: BLE001 - a broken calendar must never break TaskMate
            _LOGGER.debug("TaskMate: could not read school holidays from %s: %s", entity_id, err)
            return False
        if ranges is None:
            return False
        self._school_read_ok = True
        section = self.storage.get_section(_SECTION, dict)
        if section.get("calendar") == entity_id and section.get("ranges") == ranges:
            return False
        section.clear()
        section.update({"calendar": entity_id, "ranges": ranges, "read_at": now.isoformat()})
        await self.storage.async_save()
        await self._async_school_terms_updated()
        return True

    @staticmethod
    def _school_ranges_from_response(entity_id: str, response: Any) -> list[dict[str, str]] | None:
        """Holiday ranges from a ``calendar.get_events`` answer; None if it isn't one."""
        if not isinstance(response, dict):
            return None
        bucket = response.get(entity_id, response)
        events = bucket.get("events") if isinstance(bucket, dict) else bucket
        if not isinstance(events, list):
            return None
        found: dict[tuple[str, str], str] = {}
        for event in events:
            if not isinstance(event, dict):
                continue
            days = event_holiday_days(event)
            if days is None:
                continue
            key = (days[0].isoformat(), days[1].isoformat())
            found.setdefault(key, str(event.get("summary") or "").strip()[:_NAME_MAX])
        return [{"name": name, "start": start, "end": end} for (start, end), name in sorted(found.items())][
            :_MAX_CALENDAR_RANGES
        ]

    async def _async_school_terms_updated(self) -> None:
        """The holidays moved: let the sensors and the binary sensor catch up."""
        self.external_state_version = getattr(self, "external_state_version", 0) + 1
        await self.async_refresh()
