"""Assignment operations mixin for TaskMateCoordinator."""

from __future__ import annotations

import asyncio
import hashlib
import logging
from calendar import monthrange
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import callback
from homeassistant.util import dt as dt_util

from .const import recurrence_interval_days
from .models import Chore, optional_float

if TYPE_CHECKING:
    pass

_LOGGER = logging.getLogger(__name__)

_WEEKDAY_NAMES = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_FIXED_STEP_DAYS = {"weekly": 7, "every_2_weeks": 14}
_MONTH_STEP_COUNT = {"monthly": 1, "every_3_months": 3, "every_6_months": 6}

# Day-0 for an alternating chore that was never given a rotation anchor and
# has no created_date either (#1172). Any fixed date works; it only has to be
# the same on every read so the rotation actually moves.
_FALLBACK_ROTATION_ANCHOR = date(2024, 1, 1)


def rotation_anchor(chore: Chore) -> date:
    """Day-0 of an alternating chore's rotation.

    The stored anchor when there is one. Chores saved without one (#1172 —
    the editor's "starting child" left on its default) used to fall back to
    *today*, so every day was day-0 and the first child got the chore for
    ever. They now count from a fixed day instead (``created_date`` when the
    chore has one, which only one-shot chores do), so the rotation moves.
    """
    for raw in (getattr(chore, "assignment_rotation_anchor", ""), getattr(chore, "created_date", "")):
        if raw:
            try:
                return date.fromisoformat(str(raw)[:10])
            except ValueError:
                continue
    return _FALLBACK_ROTATION_ANCHOR


def _weekdays_in(start: date, days: int, weekdays: set[int]) -> int:
    """How many of the ``days`` days from ``start`` fall on one of ``weekdays``."""
    full_weeks, rest = divmod(days, 7)
    count = full_weeks * len(weekdays)
    first = start.weekday()
    count += sum(1 for i in range(rest) if (first + i) % 7 in weekdays)
    return count


def rotation_steps(chore: Chore, anchor: date, day: date) -> int:
    """How many times an alternating chore comes up between ``anchor`` and ``day``.

    Counts occurrences in ``[anchor, day)``, so the child picked moves on once
    per occurrence rather than once per calendar day (#1172). Counting days
    broke any chore that isn't daily: an every-2-days chore with two children
    always landed on the same child, and a weekly one with seven never moved.

    - specific_days: the chosen weekdays between the two dates (every day when
      none or all seven are chosen — the old behaviour, unchanged).
    - recurring every N days / weekly / every 2 weeks: whole steps between the
      dates. Each due day falls in its own step, so this moves on exactly once
      per occurrence whatever weekday the anchor fell on.
    - monthly / every 3 or 6 months: whole calendar-month steps.
    - one-shot (and anything unrecognised): days, as before.

    Negative when ``day`` is before ``anchor`` (calendar look-backs), so the
    modulo in the caller still walks the pool backwards correctly.
    """
    if day < anchor:
        return -rotation_steps(chore, day, anchor)
    span = (day - anchor).days
    schedule_mode = getattr(chore, "schedule_mode", "specific_days") or "specific_days"

    if schedule_mode == "specific_days":
        wanted = {_WEEKDAY_NAMES.index(d) for d in (getattr(chore, "due_days", None) or []) if d in _WEEKDAY_NAMES}
        if not wanted or len(wanted) == 7:
            return span
        return _weekdays_in(anchor, span, wanted)

    if schedule_mode == "recurring":
        recurrence = getattr(chore, "recurrence", "weekly") or "weekly"
        step_days = recurrence_interval_days(recurrence) or _FIXED_STEP_DAYS.get(recurrence)
        if step_days:
            return span // step_days
        months = _MONTH_STEP_COUNT.get(recurrence)
        if months:
            whole = (day.year - anchor.year) * 12 + (day.month - anchor.month)
            if day.day < anchor.day:
                whole -= 1
            return whole // months

    return span


def _handover_on_or_before(day: date, month_day: int) -> date:
    """The latest monthly handover day on or before ``day``.

    ``month_day`` past the end of a short month means its last day, so a
    handover on the 31st happens on 30 April and 28/29 February.
    """
    this_month = date(day.year, day.month, min(month_day, monthrange(day.year, day.month)[1]))
    if this_month <= day:
        return this_month
    year, month = (day.year, day.month - 1) if day.month > 1 else (day.year - 1, 12)
    return date(year, month, min(month_day, monthrange(year, month)[1]))


def rotation_period_steps(chore: Chore, anchor: date, day: date) -> int | None:
    """Whole rotation periods between ``anchor`` and ``day`` (#1171), or None.

    None when the chore has no rotation period, so the caller keeps its
    per-occurrence rotation. Otherwise both dates are snapped back to the
    handover day of the period they fall in (the chosen weekday, or day of
    the month) and the periods between them are counted, divided by
    ``assignment_rotation_every``. The child picked therefore stays the same
    from one handover to the next, whatever the chore's own schedule, and the
    anchor's period always belongs to the first child in the pool.

    Negative for a ``day`` before the anchor (floor division keeps the modulo
    in the caller walking the pool backwards).
    """
    period = getattr(chore, "assignment_rotation_period", "") or ""
    if period not in ("week", "month"):
        return None
    try:
        every = max(1, int(getattr(chore, "assignment_rotation_every", 1) or 1))
    except (TypeError, ValueError):
        every = 1
    if period == "week":
        weekday_name = (getattr(chore, "assignment_rotation_weekday", "") or "monday").lower()
        weekday = _WEEKDAY_NAMES.index(weekday_name) if weekday_name in _WEEKDAY_NAMES else 0

        def start(d: date) -> date:
            return d - timedelta(days=(d.weekday() - weekday) % 7)

        return ((start(day) - start(anchor)).days // 7) // every
    try:
        month_day = min(31, max(1, int(getattr(chore, "assignment_rotation_month_day", 1) or 1)))
    except (TypeError, ValueError):
        month_day = 1
    a, d = _handover_on_or_before(anchor, month_day), _handover_on_or_before(day, month_day)
    return ((d.year - a.year) * 12 + (d.month - a.month)) // every


class AssignmentsMixin:
    """Mixin providing assignment rotation, availability, and visibility logic."""

    def _refresh_tracked_availability_entities(self) -> None:
        """Rebuild the cached set of external entities TaskMate reacts to.

        Two groups, kept apart because they trigger different work:

          * child availability/unavailability entities — a change here can
            re-assign a rotation chore, so it schedules a re-evaluation;
          * chore visibility and weather entities — a change here only alters
            what's *visible*, so it just invalidates the sensor attribute cache.

        Children and chores only change via mutations (which trigger a
        coordinator refresh), so this is rebuilt on refresh rather than on
        every bus state_changed event — which fires for every entity in HA
        (PERF-5).
        """
        availability: set[str] = set()
        for c in self.storage.get_children():
            if getattr(c, "availability_entity", ""):
                availability.add(c.availability_entity)
            if getattr(c, "unavailability_entity", ""):
                availability.add(c.unavailability_entity)
        self._tracked_availability_entities = availability

        visibility: set[str] = set()
        for chore in self.storage.get_chores():
            if getattr(chore, "visibility_entity", ""):
                visibility.add(chore.visibility_entity)
            if getattr(chore, "weather_entity", ""):
                visibility.add(chore.weather_entity)
        # School terms: a holiday starting or ending on the chosen calendar
        # changes which chores show, like any other visibility entity.
        school_calendar = getattr(self, "school_calendar_entity", lambda: "")()
        if school_calendar:
            visibility.add(school_calendar)
        self._tracked_school_calendar = school_calendar
        self._tracked_visibility_entities = visibility

        # A child's photo is read from their picture entity, so a photo changed
        # there has to reach the sensors without waiting for a TaskMate edit.
        # Trimmed the same way child_avatar_image reads it, so a stray space in
        # a stored id can't leave the photo untracked.
        self._tracked_picture_entities = {
            entity for c in self.storage.get_children() if (entity := (getattr(c, "picture_entity", "") or "").strip())
        }

        # Green bonus: the one family-wide source, when one is chosen.
        if hasattr(self, "_refresh_green_tracking"):
            self._refresh_green_tracking()

    @callback
    def _availability_state_changed(self, event: Any) -> None:
        """Cheap bus-filter: react only when a tracked entity changes.

        Decorated @callback so it runs on the event loop (a plain listener runs
        in the executor, where async_create_task raises) and reads the cached
        tracked-entity sets rather than rescanning all children per event.
        """
        data = getattr(event, "data", None) or {}
        entity_id = data.get("entity_id")
        if not entity_id:
            return

        if entity_id in getattr(self, "_tracked_picture_entities", set()):
            self._picture_entity_changed(data)

        # Green bonus: the cards' "green now" flag, republished only on a flip.
        if entity_id == getattr(self, "_green_tracked_entity", ""):
            self._green_state_changed(data)

        is_availability = entity_id in getattr(self, "_tracked_availability_entities", set())
        is_visibility = entity_id in getattr(self, "_tracked_visibility_entities", set())
        if not (is_availability or is_visibility):
            return

        # School terms: read the calendar again on the next minutely tick.
        if entity_id == getattr(self, "_tracked_school_calendar", ""):
            self.school_calendar_changed()

        # The data snapshot is reused while storage.data_version is unchanged,
        # so without this the chores/availability sensors would keep serving
        # attributes computed against the old entity state.
        self.external_state_version += 1

        if is_availability:
            self.hass.async_create_task(self._async_reevaluate_availability())

    def _picture_entity_changed(self, data: dict) -> None:
        """Push a child's new photo out as soon as the entity's picture changes.

        A person's state flips between home and away all day without touching
        its picture, so only a real change of ``entity_picture`` (or the entity
        appearing or vanishing) is worth invalidating the sensors for.
        """

        def picture(state: Any) -> str:
            return str((getattr(state, "attributes", None) or {}).get("entity_picture") or "") if state else ""

        if picture(data.get("old_state")) == picture(data.get("new_state")):
            return
        self.external_state_version += 1
        self.async_update_listeners()

    async def _async_reevaluate_availability(self) -> None:
        """Re-run assignment for require_availability chores when availability flips.

        Skips chores that already have a completion today so we don't phantom-
        reassign a chore a child already ticked off. Only non-`everyone` modes
        cache a single current child on the chore; `everyone` mode resolves
        availability at read-time via `_compute_active_children`.
        """
        today = dt_util.as_local(dt_util.now()).date()
        completions_today: set[str] = set()
        for comp in self.storage.get_completions():
            try:
                comp_date = dt_util.as_local(comp.completed_at).date()
            except (AttributeError, TypeError, ValueError):
                continue
            if comp_date == today:
                completions_today.add(comp.chore_id)

        # Use the group-aware daily map so sticky/spread policies are honored
        # when an availability flip causes a shift.
        daily = self._compute_daily_assignments(today)

        changed = False
        for chore in self.storage.get_chores():
            if not getattr(chore, "require_availability", False):
                continue
            if getattr(chore, "assignment_mode", "everyone") == "everyone":
                continue
            if chore.id in completions_today:
                continue
            desired = daily.get(chore.id, "")
            if getattr(chore, "assignment_current_child_id", "") != desired:
                chore.assignment_current_child_id = desired
                self.storage.update_chore(chore)
                changed = True

        if changed:
            await self.storage.async_save()
            await self.async_refresh()

    _AVAILABLE_STATES: frozenset[str] = frozenset(
        {
            "on",
            "home",
            "available",
            "present",
            "true",
        }
    )

    def _is_visibility_entity_active(
        self, visibility_entity: str, visibility_state: str, visibility_operator: str = "equals"
    ) -> bool:
        """Check if a visibility entity matches the desired state.

        Args:
            visibility_entity: Entity ID to check (e.g. 'binary_sensor.dishwasher')
            visibility_state: State value to compare (e.g. 'on', '123', '10', '>=10', '<20')
            visibility_operator: Comparison operator: equals, gte, lte, gt, lt, not_equals

        Returns True if entity matches visibility_state with the specified operator.
        Defaults to visible if entity doesn't exist.
        """
        if not visibility_entity or visibility_operator == "none":
            return True

        # Default empty operator/state to sensible values
        if not visibility_operator:
            visibility_operator = "equals"
        if not visibility_state:
            visibility_state = "on"

        # Get entity state from Home Assistant
        state_obj = self.hass.states.get(visibility_entity)
        if state_obj is None:
            # Entity doesn't exist, treat as visible
            _LOGGER.debug(
                "Visibility entity '%s' not found, defaulting to visible",
                visibility_entity,
            )
            return True

        entity_state = state_obj.state

        # Parse operator from visibility_state if embedded (e.g. ">=10", "<20")
        parsed_operator = visibility_operator
        parsed_state = visibility_state

        if visibility_state.startswith(">="):
            parsed_operator = "gte"
            parsed_state = visibility_state[2:]
        elif visibility_state.startswith("<="):
            parsed_operator = "lte"
            parsed_state = visibility_state[2:]
        elif visibility_state.startswith(">"):
            parsed_operator = "gt"
            parsed_state = visibility_state[1:]
        elif visibility_state.startswith("<"):
            parsed_operator = "lt"
            parsed_state = visibility_state[1:]
        elif visibility_state.startswith("!="):
            parsed_operator = "not_equals"
            parsed_state = visibility_state[2:]

        # Try numeric comparison if operator is not "equals"
        if parsed_operator != "equals":
            try:
                threshold = float(parsed_state)
                entity_value = float(entity_state)

                if parsed_operator == "gte":
                    return entity_value >= threshold
                elif parsed_operator == "lte":
                    return entity_value <= threshold
                elif parsed_operator == "gt":
                    return entity_value > threshold
                elif parsed_operator == "lt":
                    return entity_value < threshold
                elif parsed_operator == "not_equals":
                    return entity_value != threshold
            except (ValueError, TypeError):
                # If conversion fails, fall through to string matching
                pass

        # Check state (case-insensitive exact match)
        if entity_state.lower() == parsed_state.lower():
            return True

        # Check attributes for a matching value
        if hasattr(state_obj, "attributes") and state_obj.attributes:
            for attr_value in state_obj.attributes.values():
                if str(attr_value).lower() == parsed_state.lower():
                    return True

        return False

    # Reasons a weather-gated chore is currently hidden. Returned by
    # _weather_block_reason so the panel and sensor can explain the gap
    # rather than silently dropping the chore off the list.
    WEATHER_REASON_CONDITION = "condition"
    WEATHER_REASON_TEMP_LOW = "temp_low"
    WEATHER_REASON_TEMP_HIGH = "temp_high"
    WEATHER_REASON_WIND = "wind"

    def weather_block_reason(self, chore) -> str | None:
        """Return why the weather blocks this chore right now, else ``None``.

        Fail-open at every step: no entity configured, an entity that doesn't
        exist, an unavailable/unknown state, or a missing attribute all mean
        "not blocked". A weather integration going offline must never silently
        hide the family's chores.
        """
        entity_id = (getattr(chore, "weather_entity", "") or "").strip()
        if not entity_id:
            return None

        state_obj = self.hass.states.get(entity_id)
        if state_obj is None or state_obj.state in ("unavailable", "unknown", None, ""):
            _LOGGER.debug(
                "Weather entity '%s' unavailable, not blocking chore '%s'",
                entity_id,
                getattr(chore, "name", ""),
            )
            return None

        blocked = [str(c).lower() for c in (getattr(chore, "weather_block_conditions", []) or [])]
        if blocked and state_obj.state.lower() in blocked:
            return self.WEATHER_REASON_CONDITION

        attrs = getattr(state_obj, "attributes", {}) or {}

        temp = optional_float(attrs.get("temperature"))
        if temp is not None:
            temp_min = optional_float(getattr(chore, "weather_temp_min", None))
            if temp_min is not None and temp < temp_min:
                return self.WEATHER_REASON_TEMP_LOW
            temp_max = optional_float(getattr(chore, "weather_temp_max", None))
            if temp_max is not None and temp > temp_max:
                return self.WEATHER_REASON_TEMP_HIGH

        wind = optional_float(attrs.get("wind_speed"))
        if wind is not None:
            wind_max = optional_float(getattr(chore, "weather_wind_max", None))
            if wind_max is not None and wind > wind_max:
                return self.WEATHER_REASON_WIND

        return None

    def _is_weather_ok_for_chore(self, chore) -> bool:
        """True when current weather permits this chore (or no gate is set)."""
        return self.weather_block_reason(chore) is None

    def _is_child_available(self, child_id: str) -> bool:
        """Return True when the child should receive chores today.

        Two-step evaluation:
          1. availability_entity  — fail-open; if inverted, _AVAILABLE_STATES means BUSY.
             Inversion only applies to real states, not broken/missing sensors.
          2. unavailability_entity — neutral when missing; _AVAILABLE_STATES means BUSY.
        Final = step1 AND NOT step2.
        """
        child = self._cached_child(child_id)
        if not child:
            return True

        # Step 1: availability sensor (fail-open when broken/missing)
        avail_ok = True
        entity_id = getattr(child, "availability_entity", "") or ""
        if entity_id:
            raw = self._read_entity_active(entity_id)
            if raw is not None:
                avail_ok = raw
                if getattr(child, "availability_inverted", False):
                    avail_ok = not avail_ok

        # Step 2: unavailability sensor (neutral when broken/missing)
        busy = False
        unav_id = getattr(child, "unavailability_entity", "") or ""
        if unav_id:
            raw = self._read_entity_active(unav_id)
            if raw is not None:
                busy = raw

        return avail_ok and not busy

    def _read_entity_active(self, entity_id: str) -> bool | None:
        """Read an entity's state and return True if it's in _AVAILABLE_STATES,
        False if it's a real state not in the set, or None if the entity is
        missing/broken (unavailable/unknown/None) so callers can apply their
        own default.
        """
        state_obj = self.hass.states.get(entity_id)
        if state_obj is None:
            return None
        raw = getattr(state_obj, "state", None)
        if raw is None:
            return None
        value = str(raw).strip().lower()
        if value in ("unavailable", "unknown", "none", ""):
            return None
        return value in self._AVAILABLE_STATES

    def _chore_assignment_pool(self, chore: Chore) -> list[str]:
        """Resolve the ordered pool of child IDs this chore rotates through.

        Prefers the chore's `assigned_to` list. When empty, falls back to every
        stored child so "Everyone"-style chores can still alternate/randomize.
        """
        lookup = self._cached_child_lookup()
        pool = [cid for cid in (chore.assigned_to or []) if cid in lookup]
        if pool:
            return pool
        return list(lookup)

    def _compute_active_children(self, chore: Chore, today: date | None = None) -> list[str]:
        """Return the child IDs the chore is active for today.

        - everyone: whatever `assigned_to` already said (empty = all children).
        - alternating: one child picked by occurrences-since-anchor % len(pool)
          (see ``rotation_steps``), or by whole rotation periods since the
          anchor when the chore has a rotation period (#1171, see
          ``rotation_period_steps``).
        - random: one child picked by a deterministic per-day+chore-id hash.
        - balanced: today's balanced-mode chores sharing this pool are evenly
          split across the pool via a round-robin anchored by the date — so 10
          chores across 2 children always land 5/5 (11 lands 6/5, etc.).

        An occurrence moved to another day (#977) keeps the turn of the day it
        was moved from (#1430). Skips, swaps, auctions and who is away or
        unavailable still go by the day it is actually done on.

        When `chore.skip_date` matches today, `chore.skip_count` is added to the
        computed rotation index so the pointer advances past any children the
        parent has skipped. Stale skip state (skip_date != today) is ignored at
        read time and cleared during the midnight refresh.
        """
        # PERF-1/#823: the active set depends only on (chore, day) — the
        # availability matrix calls this per chore × child and the calendar
        # projection per chore × day. Memoize on that pair within a build
        # scope; `today=None` ("today") keys separately from an explicit date
        # so a probe of another day can never be served today's answer.
        cache = getattr(self, "_avail_cache", None)
        if cache is not None:
            key = (chore.id, today)
            cached = cache["active"].get(key)
            if cached is None:
                cached = self._compute_active_children_uncached(chore, today)
                cache["active"][key] = cached
            return cached
        return self._compute_active_children_uncached(chore, today)

    def _swap_override(self, chore: Chore, today: date | None = None) -> str:
        """The child an approved sibling swap moved this chore to for ``today``.

        Returns "" when there is no swap for that date, or when the swapped-to
        child is no longer in the chore's pool (removed from `assigned_to`, or
        deleted). Stamped with a date so it expires on its own — a swap is a
        one-day arrangement, and probes of other days must stay pure rotation.
        """
        swap_date = getattr(chore, "assignment_swap_date", "") or ""
        swapped_to = getattr(chore, "assignment_swap_child_id", "") or ""
        if not swap_date or not swapped_to:
            return ""
        if today is None:
            today = dt_util.as_local(dt_util.now()).date()
        if swap_date != today.isoformat():
            return ""
        if swapped_to not in self._chore_assignment_pool(chore):
            return ""
        return swapped_to

    def _compute_active_children_uncached(self, chore: Chore, today: date | None = None) -> list[str]:
        mode = getattr(chore, "assignment_mode", "everyone")
        require_availability = getattr(chore, "require_availability", False)

        if mode == "unassigned":
            return []

        # A chore auction (#982) settles one occurrence outright: the winner
        # does it, ahead of every mode's own logic and of a sibling swap. Like a
        # swap, `require_availability` is not re-applied — the child bid for it.
        winner = self.auction_winner(chore, today)
        if winner:
            return [winner]

        # An approved swap replaces the whole active set for that day, ahead of
        # every mode's own logic. `require_availability` is deliberately not
        # re-applied: a parent explicitly approved this child for today, which
        # outranks an availability entity. "everyone" chores have no single
        # assignee to move, and async_request_swap already refuses them.
        if mode != "everyone":
            swapped_to = self._swap_override(chore, today)
            if swapped_to:
                return [swapped_to]

        if mode == "first_come":
            # Competitive: every child in the resolved pool sees it until the
            # first completion fills the shared quota (see _is_rotation_done_today).
            pool = self._chore_assignment_pool(chore)
            # Home and away: a child scheduled away that day is out of the pool.
            pool = [cid for cid in pool if not self.is_scheduled_away(cid, today)]
            if require_availability:
                return [cid for cid in pool if self._is_child_available(cid)]
            return pool

        if mode not in ("alternating", "random", "balanced"):
            assigned = list(chore.assigned_to or [])
            if require_availability and assigned:
                return [cid for cid in assigned if self._is_child_available(cid)]
            return assigned

        pool = self._chore_assignment_pool(chore)
        if not pool:
            return []

        if today is None:
            today = dt_util.as_local(dt_util.now()).date()

        # Skip offset only applies when the skip was recorded today.
        skip_offset = 0
        if getattr(chore, "skip_date", "") == today.isoformat():
            skip_offset = int(getattr(chore, "skip_count", 0) or 0)

        # Whose turn it is belongs to the occurrence, wherever it was moved (#1430).
        turn_day = self.occurrence_origin(chore, today)

        if mode == "alternating":
            anchor = rotation_anchor(chore)
            offset = rotation_period_steps(chore, anchor, turn_day)
            if offset is None:
                offset = rotation_steps(chore, anchor, turn_day)
            idx = (offset + skip_offset) % len(pool)
            picked = self._skip_unavailable(pool, idx, require_availability, today)
            return [picked] if picked else []

        if mode == "random":
            # random: stable per (chore.id, date) so the frontend and backend agree
            digest = hashlib.sha256(f"{chore.id}:{turn_day.toordinal()}".encode()).digest()
            idx = (int.from_bytes(digest[:8], "big") + skip_offset) % len(pool)
            picked = self._skip_unavailable(pool, idx, require_availability, today)
            return [picked] if picked else []

        # balanced: group today's balanced-mode chores that share this exact pool,
        # sort them by id for determinism, then round-robin across the pool. A
        # per-day start offset rotates who gets the "first" chore so no child is
        # always the one doing chore #1.
        pool_key = tuple(sorted(pool))
        group_ids = sorted(
            c.id
            for c in self._cached_chores()
            if getattr(c, "assignment_mode", "everyone") == "balanced"
            and tuple(sorted(self._chore_assignment_pool(c))) == pool_key
        )
        try:
            position = group_ids.index(chore.id)
        except ValueError:
            position = 0
        start_digest = hashlib.sha256(f"balanced:{pool_key}:{turn_day.toordinal()}".encode()).digest()
        start = int.from_bytes(start_digest[:4], "big") % len(pool)
        idx = (start + position + skip_offset) % len(pool)
        picked = self._skip_unavailable(pool, idx, require_availability, today)
        return [picked] if picked else []

    def _compute_daily_assignments(self, today: date | None = None) -> dict[str, str]:
        """Compute today's assignment per rotation-mode chore, honoring groups.

        Returns a map of chore_id -> child_id. Only chores with a non-everyone
        assignment_mode are present. Task group policies (sticky / spread) are
        applied on top of the per-chore raw pick.
        """
        if today is None:
            today = dt_util.as_local(dt_util.now()).date()

        chores = self.storage.get_chores()
        chore_by_id: dict[str, Chore] = {c.id: c for c in chores}

        # Step 1: raw per-chore picks for rotation modes.
        result: dict[str, str] = {}
        for chore in chores:
            mode = getattr(chore, "assignment_mode", "everyone")
            if mode in ("everyone", "first_come"):
                continue
            active = self._compute_active_children(chore, today)
            if active:
                result[chore.id] = active[0]

        # Step 2: apply group policies.
        for group in self.storage.get_task_groups():
            if not group.chore_ids:
                continue
            if group.policy == "sticky":
                self._apply_sticky_policy(group, chore_by_id, result)
            elif group.policy == "spread":
                self._apply_spread_policy(group, chore_by_id, result, today)

        return result

    def _apply_sticky_policy(self, group, chore_by_id: dict[str, Chore], result: dict[str, str]) -> None:
        """Force followers onto the leader chore's assignee (when in pool)."""
        leader_id = group.chore_ids[0]
        leader_child = result.get(leader_id)
        if not leader_child:
            return
        for follower_id in group.chore_ids[1:]:
            follower = chore_by_id.get(follower_id)
            if not follower:
                continue
            if getattr(follower, "assignment_mode", "everyone") in ("everyone", "first_come"):
                continue
            pool = self._chore_assignment_pool(follower)
            if leader_child in pool:
                result[follower_id] = leader_child
            else:
                _LOGGER.debug(
                    "STICKY fallback: leader %s assigned to %s not in follower %s pool",
                    leader_id,
                    leader_child,
                    follower_id,
                )

    def _apply_spread_policy(
        self, group, chore_by_id: dict[str, Chore], result: dict[str, str], today: date | None = None
    ) -> None:
        """Assign group members to distinct children; wraps when pool < group size."""
        used: set[str] = set()
        for chore_id in group.chore_ids:
            chore = chore_by_id.get(chore_id)
            if not chore:
                continue
            if getattr(chore, "assignment_mode", "everyone") in ("everyone", "first_come"):
                continue
            pool = self._chore_assignment_pool(chore)
            if not pool:
                continue
            # Wrap: once every child in this pool has been used, start over.
            if len(used) >= len(pool) or all(p in used for p in pool):
                used = set()
            raw = result.get(chore_id) or pool[0]
            if raw not in used:
                result[chore_id] = raw
                used.add(raw)
                continue
            # Walk pool from raw pick looking for an unused child.
            try:
                start_idx = pool.index(raw)
            except ValueError:
                start_idx = 0
            picked = raw
            for step in range(len(pool)):
                cid = pool[(start_idx + step) % len(pool)]
                if cid not in used and not self.is_scheduled_away(cid, today):
                    picked = cid
                    break
            result[chore_id] = picked
            used.add(picked)

    def _skip_unavailable(self, pool: list[str], start_idx: int, enabled: bool, day: date | None = None) -> str:
        """Walk forward from `start_idx` through `pool` looking for an available
        child. If the skip is disabled, return the originally picked child.
        If enabled and no child is available, return ``""`` so callers can hide
        the chore entirely.

        A child whose home-and-away schedule has them away on ``day`` is always
        skipped, whatever the chore's own availability setting: the turn goes
        to the next child in the pool who is home.
        """
        original = pool[start_idx]
        away = {cid for cid in pool if self.is_scheduled_away(cid, day)}
        if not enabled and not away:
            return original
        size = len(pool)
        # Cache per-call so the same child isn't queried twice in a scan.
        cache: dict[str, bool] = {}

        def available(cid: str) -> bool:
            if cid not in cache:
                cache[cid] = cid not in away and (not enabled or self._is_child_available(cid))
            return cache[cid]

        for step in range(size):
            cid = pool[(start_idx + step) % size]
            if available(cid):
                return cid
        _LOGGER.debug(
            "Availability skip: no available child in pool %s for chore, hiding chore (all children unavailable)",
            pool,
        )
        return ""

    def _is_rotation_done_today(self, chore) -> bool:
        """Return True when a non-everyone-mode chore has been completed
        enough times today (across the whole rotation pool) to fill its
        daily_limit. Once that quota is met the chore is "done for the
        rotation" and should disappear from every pool member's list — not
        just the child who happened to complete it. Returns False for
        everyone-mode chores since they don't share a single daily quota.

        Exception: bonus sub-tasks render inside the parent chore card, so
        hiding the chore would also hide any pending bonus sub-tasks. If the
        active child still has uncompleted bonus sub-tasks for today, keep
        the chore visible (return False) so they remain reachable.
        """
        if getattr(chore, "assignment_mode", "everyone") == "everyone":
            return False
        # PERF-1: result depends only on the chore; memoize per availability build.
        cache = getattr(self, "_avail_cache", None)
        if cache is not None and chore.id in cache["rotation_done"]:
            return cache["rotation_done"][chore.id]
        result = self._is_rotation_done_today_uncached(chore)
        if cache is not None:
            cache["rotation_done"][chore.id] = result
        return result

    def _is_rotation_done_today_uncached(self, chore) -> bool:
        pool = set(self._chore_assignment_pool(chore))
        if not pool:
            return False
        today = dt_util.as_local(dt_util.now()).date()
        active_child_id = getattr(chore, "assignment_current_child_id", "") or ""
        completions_today = 0
        completed_bonus_ids_today: set[str] = set()
        # Sent back to redo by an inspection (#981): no longer fills the quota.
        redo_ids = self.inspection_redo_completion_ids()
        for comp in self._cached_completions_for_chore(chore.id):
            if comp.id in redo_ids:
                continue
            comp_dt = comp.completed_at
            try:
                if hasattr(comp_dt, "astimezone"):
                    comp_dt = dt_util.as_local(comp_dt)
                comp_date = comp_dt.date() if hasattr(comp_dt, "date") else None
            except (AttributeError, TypeError, ValueError):
                continue
            if comp_date != today:
                continue
            bonus_id = getattr(comp, "bonus_subtask_id", None)
            if bonus_id:
                # Bonus completions don't count toward the parent's daily
                # quota; track them only to decide whether the active child
                # still has bonus work pending.
                if active_child_id and comp.child_id == active_child_id:
                    completed_bonus_ids_today.add(bonus_id)
                continue
            # Parent completions count toward the quota. A `__parent__`
            # sentinel covers the whole rotation for today — unless it was
            # for one child only (#1096), which a rotation never carries.
            if comp.child_id in pool or (comp.child_id == "__parent__" and not getattr(comp, "for_child_id", "")):
                completions_today += 1
        # first_come shares its daily_limit across the pool (#1159): a limit of 2
        # closes it for everyone after two completions, whoever made them.
        daily_limit = getattr(chore, "daily_limit", 1) or 1
        if completions_today < daily_limit:
            return False
        bonus_subtasks = getattr(chore, "bonus_subtasks", None) or []
        if bonus_subtasks and active_child_id:
            for bst in bonus_subtasks:
                bst_id = getattr(bst, "id", None)
                if bst_id and bst_id not in completed_bonus_ids_today:
                    return False
        return True

    async def _async_refresh_assignments_and_publish(self) -> None:
        """Recompute today's active child per chore and publish to calendars.

        Runs at midnight. All chores are processed concurrently so the runtime
        is bounded by the slowest single publish, not the sum across chores.

        Also clears stale skip and swap state (dated != today) so yesterday's
        skip or approved sibling swap doesn't bleed into the new day.
        """
        today = dt_util.as_local(dt_util.now()).date()
        today_iso = today.isoformat()
        chores = self.storage.get_chores()
        if not chores:
            return

        # Clear stale skip/swap state in-memory (persisted via update_chore
        # below). Both are read-time-guarded by their date too, so this is
        # housekeeping rather than a correctness requirement.
        for chore in chores:
            if getattr(chore, "skip_date", "") and chore.skip_date != today_iso:
                chore.skip_date = ""
                chore.skip_count = 0
            if getattr(chore, "assignment_swap_date", "") and chore.assignment_swap_date != today_iso:
                chore.assignment_swap_date = ""
                chore.assignment_swap_child_id = ""

        # Group-aware daily assignment map.
        daily = self._compute_daily_assignments(today)

        async def _process(chore: Chore) -> bool:
            dirty = False
            mode = getattr(chore, "assignment_mode", "everyone")
            desired = daily.get(chore.id, "") if mode != "everyone" else ""
            if getattr(chore, "assignment_current_child_id", "") != desired:
                chore.assignment_current_child_id = desired
                dirty = True
            before = list(getattr(chore, "publish_calendar_published_dates", []) or [])
            await self._publish_chore_to_calendars(chore, today)
            if list(getattr(chore, "publish_calendar_published_dates", []) or []) != before:
                dirty = True
            # Always persist if skip/swap state was cleared above.
            if getattr(chore, "skip_date", "") == "" and getattr(chore, "skip_count", 0) == 0:
                stored = self.storage.get_chore(chore.id)
                if stored and (stored.skip_date or stored.skip_count):
                    dirty = True
            if getattr(chore, "assignment_swap_date", "") == "":
                stored = self.storage.get_chore(chore.id)
                if stored and getattr(stored, "assignment_swap_date", ""):
                    dirty = True
            if dirty:
                self.storage.update_chore(chore)
            return dirty

        results = await asyncio.gather(*(_process(c) for c in chores), return_exceptions=True)
        if any(r is True for r in results):
            await self.storage.async_save()
            await self.async_refresh()
