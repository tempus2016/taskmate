"""Home and away: a repeating schedule for a child who lives in two homes.

A parent sets a pattern of one to four weeks, each day "here" or "away", and
the Monday week 1 starts on. One-off swaps change a single day. A scheduled
away day is a day off for that child exactly like a sick day: their chores
are hidden, nothing is missed, no mandatory chore is owed and the streak is
held. ``is_child_day_off`` is the one question the rest of the integration
asks, so a sick day and a scheduled away day always behave the same. On top
of that, rotating and first-come chores skip a child on their away days.

Stored in the ``home_away`` section, one record per child::

    {"enabled": True, "weeks": 2, "start": "2026-12-07",
     "away": [[0, 1, 2, 3], [2, 3, 4, 5, 6]],      # weekdays, Monday = 0
     "swaps": {"2026-12-23": "away"}}

Nothing is stored for a child until a parent sets a schedule, and the pattern
has no effect before its start date. Days are Home Assistant local days.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .errors import TaskMateError

HOME_AWAY_SECTION = "home_away"
HOME_AWAY_MAX_WEEKS = 4
HOME_AWAY_MAX_SWAPS = 60
# One-off swaps: how far back they are kept and how far around today one can be set.
HOME_AWAY_KEEP_DAYS = 120
HOME_AWAY_SWAP_BACK_DAYS = 7
HOME_AWAY_SWAP_AHEAD_DAYS = 366
# How far ahead "Back on ..." looks for the next day at home.
HOME_AWAY_LOOKAHEAD_DAYS = 60
SWAP_STATES = ("away", "here")


class HomeAwayMixin:
    """Per-child home-and-away schedules."""

    def _home_away_records(self) -> dict[str, dict]:
        """The stored schedules, read without creating the section.

        This is asked for every chore and child, so an install that never
        used the feature must pay (and store) nothing.
        """
        section = getattr(self.storage, "_data", {}).get(HOME_AWAY_SECTION)
        return section if isinstance(section, dict) else {}

    @staticmethod
    def _local_today() -> date:
        return dt_util.as_local(dt_util.now()).date()

    @staticmethod
    def _pattern_says_away(record: dict, day: date) -> bool:
        """What the repeating pattern alone says about ``day``."""
        try:
            start = date.fromisoformat(str(record.get("start")))
            weeks = record.get("away") or []
            delta = (day - start).days
            if delta < 0 or not weeks:
                return False
            return day.weekday() in weeks[(delta // 7) % len(weeks)]
        except (TypeError, ValueError):
            return False

    def is_scheduled_away(self, child_id: str | None, on: date | None = None) -> bool:
        """True when the child's home-and-away schedule has them away on ``on`` (default today)."""
        if not child_id:
            return False
        record = self._home_away_records().get(child_id)
        if not isinstance(record, dict) or not record.get("enabled"):
            return False
        day = on or self._local_today()
        swap = (record.get("swaps") or {}).get(day.isoformat())
        if swap in SWAP_STATES:
            return swap == "away"
        return self._pattern_says_away(record, day)

    def is_child_day_off(self, child_id: str | None, on: date | None = None) -> bool:
        """A day this child owes nothing: a sick day or a scheduled away day."""
        return self.is_sick_day(child_id, on) or self.is_scheduled_away(child_id, on)

    def away_back_on(self, child_id: str) -> str | None:
        """The day the child is next home, while they are away today; else None.

        An ISO date, or ``""`` when the schedule has no day at home within the
        next couple of months.
        """
        today = self._local_today()
        if not self.is_scheduled_away(child_id, today):
            return None
        for step in range(1, HOME_AWAY_LOOKAHEAD_DAYS + 1):
            day = today + timedelta(days=step)
            if not self.is_scheduled_away(child_id, day):
                return day.isoformat()
        return ""

    def scheduled_away_ids(self, day: date) -> list[str]:
        """Children whose schedule has them away on ``day``."""
        return [cid for cid in self._home_away_records() if self.is_scheduled_away(cid, day)]

    def scheduled_away_days(self, child_id: str, start: date, end: date) -> int:
        """How many days from ``start`` to ``end`` (inclusive) the child is scheduled away."""
        if child_id not in self._home_away_records():
            return 0
        span = (end - start).days + 1
        return sum(1 for i in range(max(0, span)) if self.is_scheduled_away(child_id, start + timedelta(days=i)))

    def home_away_state(self) -> dict[str, dict[str, Any]]:
        """Every stored schedule, for the admin panel."""
        return {
            cid: {
                "enabled": bool(rec.get("enabled")),
                "weeks": len(rec.get("away") or []) or 1,
                "start": str(rec.get("start") or ""),
                "away": [list(week) for week in (rec.get("away") or [[]])],
                "swaps": dict(rec.get("swaps") or {}),
            }
            for cid, rec in self._home_away_records().items()
            if isinstance(rec, dict)
        }

    @staticmethod
    def _clean_pattern(away: Any) -> list[list[int]]:
        if not isinstance(away, list) or not 1 <= len(away) <= HOME_AWAY_MAX_WEEKS:
            raise TaskMateError("home_away_invalid")
        weeks = []
        for week in away:
            if not isinstance(week, (list, tuple, set)):
                raise TaskMateError("home_away_invalid")
            days = set()
            for value in week:
                if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 6:
                    raise TaskMateError("home_away_invalid")
                days.add(value)
            weeks.append(sorted(days))
        return weeks

    @staticmethod
    def _clean_swaps(swaps: Any, today: date, known: Any = None) -> dict[str, str]:
        """Tidy a set of swaps, inside the same window ``set_away_day`` allows.

        A swap may be set from a week ago to a year ahead. Older swaps the
        child already has (``known``) are kept as they are, so saving a
        schedule never trips over its own history; past ``HOME_AWAY_KEEP_DAYS``
        they are dropped.
        """
        if swaps is None:
            return {}
        if not isinstance(swaps, dict):
            raise TaskMateError("home_away_invalid")
        known = known if isinstance(known, dict) else {}
        floor = today - timedelta(days=HOME_AWAY_KEEP_DAYS)
        earliest = today - timedelta(days=HOME_AWAY_SWAP_BACK_DAYS)
        latest = today + timedelta(days=HOME_AWAY_SWAP_AHEAD_DAYS)
        kept: dict[str, str] = {}
        for key, state in swaps.items():
            try:
                day = date.fromisoformat(str(key))
            except ValueError as err:
                raise TaskMateError("home_away_invalid") from err
            if state not in SWAP_STATES:
                raise TaskMateError("home_away_invalid")
            if day > latest:
                # One saved before the window was checked is dropped quietly.
                if key in known:
                    continue
                raise TaskMateError("home_away_swap_range")
            if day < floor:
                continue
            if day < earliest and known.get(day.isoformat()) != state:
                raise TaskMateError("home_away_swap_range")
            kept[day.isoformat()] = state
        if len(kept) > HOME_AWAY_MAX_SWAPS:
            raise TaskMateError("home_away_too_many_swaps", max=HOME_AWAY_MAX_SWAPS)
        return dict(sorted(kept.items()))

    async def async_set_home_away(
        self,
        child_id: str,
        *,
        enabled: bool,
        start: date | None = None,
        away: list[list[int]] | None = None,
        swaps: dict[str, str] | None = None,
    ) -> dict[str, Any] | None:
        """Save a child's whole schedule. Returns the stored record, or None when cleared.

        ``start`` is moved back to the Monday of its week, so the pattern's
        weeks always run Monday to Sunday. Switched off with no pattern and
        no swaps, nothing is kept for the child.
        """
        child = self.get_child(child_id)
        if child is None:
            raise TaskMateError("child_not_found", child_id=child_id)
        today = self._local_today()
        weeks = self._clean_pattern(away if away is not None else [[]])
        existing = self._home_away_records().get(child_id)
        known = existing.get("swaps") if isinstance(existing, dict) else None
        kept_swaps = self._clean_swaps(swaps, today, known)
        anchor = start or today
        anchor -= timedelta(days=anchor.weekday())
        section = self.storage.get_section(HOME_AWAY_SECTION, dict)
        if not enabled and not any(weeks) and not kept_swaps:
            section.pop(child_id, None)
            record = None
        else:
            record = {"enabled": bool(enabled), "start": anchor.isoformat(), "away": weeks, "swaps": kept_swaps}
            section[child_id] = record
        await self.storage.async_save()
        await self.async_refresh()
        return record

    async def async_set_away_day(self, child_id: str, day: date | None = None, away: bool | None = True) -> bool:
        """Swap one day: away (True), here (False), or back to the pattern (None).

        A swap that only repeats what the pattern already says is dropped.
        Returns whether the child is away on that day afterwards.
        """
        child = self.get_child(child_id)
        if child is None:
            raise TaskMateError("child_not_found", child_id=child_id)
        today = self._local_today()
        day = day or today
        if day < today - timedelta(days=HOME_AWAY_SWAP_BACK_DAYS) or day > today + timedelta(
            days=HOME_AWAY_SWAP_AHEAD_DAYS
        ):
            raise TaskMateError("home_away_swap_range")
        section = self.storage.get_section(HOME_AWAY_SECTION, dict)
        record = section.get(child_id)
        if not isinstance(record, dict):
            if away is None:
                return False
            record = {
                "enabled": True,
                "start": (today - timedelta(days=today.weekday())).isoformat(),
                "away": [[]],
                "swaps": {},
            }
        swaps = self._clean_swaps(record.get("swaps"), today, record.get("swaps"))
        key = day.isoformat()
        swaps.pop(key, None)
        if away is not None and bool(away) != self._pattern_says_away(record, day):
            if len(swaps) >= HOME_AWAY_MAX_SWAPS:
                raise TaskMateError("home_away_too_many_swaps", max=HOME_AWAY_MAX_SWAPS)
            swaps[key] = "away" if away else "here"
            # A swap on a switched-off schedule would do nothing: it turns it on.
            record["enabled"] = True
        record["swaps"] = dict(sorted(swaps.items()))
        section[child_id] = record
        await self.storage.async_save()
        await self.async_refresh()
        return self.is_scheduled_away(child_id, day)
