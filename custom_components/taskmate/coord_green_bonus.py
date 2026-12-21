"""Green bonus: extra points for doing a chore while the home's power is green.

"Green" is whatever the family says it is: cheap electricity, spare solar
power. One family-wide source decides it, chosen in Settings:

* a ``binary_sensor`` (on = green), or
* a number ``sensor`` with a threshold, green while the reading is below it
  (a price) or above it (solar power).

A chore can carry ``green_bonus_points``. When a child marks the chore done
while the source says green, the completion is stamped with the bonus
(``ChoreCompletion.green_bonus_points``): what counts is when it was marked
done, not when a parent gets round to approving it. Like the early-bird bonus
it is paid on approval as its own transaction line and taken back when that
approval is reversed.

Off, and hidden everywhere, until a source is chosen. The source is read from
Home Assistant when the chore is ticked; a missing, unavailable or
non-numeric reading is simply "not green".
"""

from __future__ import annotations

import math
import re
from typing import Any

from .coord_stamped_bonus import StampedBonusMixin

GREEN_SOURCE_ENTITY_KEY = "green_source_entity"
GREEN_SOURCE_DIRECTION_KEY = "green_source_direction"
GREEN_SOURCE_THRESHOLD_KEY = "green_source_threshold"
GREEN_DIRECTIONS = ("below", "above")
GREEN_ENTITY_RE = re.compile(r"^(binary_sensor|sensor)\.[a-z0-9_]+$")
GREEN_THRESHOLD_LIMIT = 1_000_000_000


def green_bonus_of(chore) -> int:
    """The chore's green bonus, or 0 when it has none or cannot have one.

    Like the early-bird bonus it is not for a chore with set times or a timed
    chore (that one is paid by the minute, not for when it was ticked).
    """
    if chore is None:
        return 0
    try:
        bonus = int(getattr(chore, "green_bonus_points", 0) or 0)
    except (TypeError, ValueError):
        return 0
    if bonus <= 0:
        return 0
    times = getattr(chore, "times", None)
    if isinstance(times, list) and times:
        return 0
    if getattr(chore, "task_type", "standard") == "timed":
        return 0
    return bonus


def reading_is_green(entity_id: str, value: Any, direction: str, threshold: float) -> bool:
    """Whether the source entity's state ``value`` reads as green. Never raises."""
    if entity_id.startswith("binary_sensor."):
        return value == "on"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False  # unavailable, unknown, or not a number
    if not math.isfinite(number):
        return False
    return number > threshold if direction == "above" else number < threshold


class GreenBonusMixin(StampedBonusMixin):
    """Read the green source; stamp, pay and take back the green bonus."""

    def green_source(self) -> tuple[str, str, float] | None:
        """``(entity_id, direction, threshold)``, or None when no source is chosen."""
        storage = getattr(self, "storage", None)
        if storage is None:
            return None
        entity_id = storage.get_setting(GREEN_SOURCE_ENTITY_KEY, "")
        if not isinstance(entity_id, str) or not GREEN_ENTITY_RE.match(entity_id.strip()):
            return None
        direction = storage.get_setting(GREEN_SOURCE_DIRECTION_KEY, "below")
        if direction not in GREEN_DIRECTIONS:
            direction = "below"
        try:
            threshold = float(storage.get_setting(GREEN_SOURCE_THRESHOLD_KEY, 0) or 0)
        except (TypeError, ValueError):
            threshold = 0.0
        if not math.isfinite(threshold):
            threshold = 0.0
        return entity_id.strip(), direction, threshold

    def green_bonus_enabled(self) -> bool:
        return self.green_source() is not None

    def green_now(self) -> bool:
        """Whether the source says green right now, read live from Home Assistant."""
        source = self.green_source()
        if source is None:
            return False
        return self._green_reading(source, None)

    def _green_reading(self, source, state) -> bool:
        """Green or not for ``state`` (looked up when None). Never raises."""
        entity_id, direction, threshold = source
        try:
            if state is None:
                state = self.hass.states.get(entity_id)
            return reading_is_green(entity_id, getattr(state, "state", None), direction, threshold)
        except Exception:  # noqa: BLE001 - a broken source is "not green", never an error
            return False

    def green_bonus_points_for(self, chore, child, now) -> int:
        """The green bonus a completion made at ``now`` earns, or 0.

        Earned while the source says green, and once per chore, child and day:
        on a chore that can be done several times a day only the first green
        completion carries it.
        """
        bonus = green_bonus_of(chore)
        if bonus <= 0 or not self.green_now():
            return 0
        if self._stamped_bonus_earned_today(chore, child, now, "green_bonus_points"):
            return 0
        return bonus

    async def _async_pay_green_bonus(self, chore, child, completion) -> None:
        """Pay the bonus an approved completion was stamped with, as its own line."""
        await self._async_pay_stamped_bonus(
            chore, child, completion, "green_bonus_points", "Green bonus", "green_bonus"
        )

    def _green_bonus_refund_owed(self, completion) -> int:
        """What reversing ``completion`` would take back of its green bonus."""
        return self._stamped_bonus_refund_owed(completion, "green_bonus_points")

    def _reverse_green_bonus(self, completion, child) -> None:
        """Take the bonus back when the approved ``completion`` stops counting."""
        self._reverse_stamped_bonus(completion, child, "green_bonus_points", "Green bonus", "green_bonus")

    # ── keeping the cards' "green now" flag in step ──────────────────────────

    def _refresh_green_tracking(self) -> None:
        """Follow the chosen source. Run on every coordinator refresh.

        Remembers the entity to watch and what it last read as. When that
        reading is not what the sensors were last built with (a new source, a
        new threshold), their cached attributes are thrown away.
        """
        source = self.green_source()
        self._green_tracked_entity = source[0] if source else ""
        green = self._green_reading(source, None) if source else False
        if green != getattr(self, "_green_published", False):
            self._green_published = green
            self.external_state_version = getattr(self, "external_state_version", 0) + 1

    def _green_state_changed(self, data: dict) -> None:
        """The source changed state: republish the sensors only on a flip.

        A price or power sensor reports every few seconds; nearly all of
        those readings stay on the same side of the threshold and cost one
        comparison here. Nothing is saved and the coordinator is not
        refreshed: the sensors rebuild their attributes from live state.
        """
        source = self.green_source()
        if source is None:
            return
        green = self._green_reading(source, data.get("new_state"))
        if green == getattr(self, "_green_published", False):
            return
        self._green_published = green
        self.external_state_version = getattr(self, "external_state_version", 0) + 1
        self.async_update_listeners()
