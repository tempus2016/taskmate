"""Early-bird bonus: extra points for finishing a chore before a set time of day.

A chore can carry ``early_bird_time`` ("HH:MM", Home Assistant local time) and
``early_bird_points``. When a child marks the chore done before that time the
completion is stamped with the bonus (``ChoreCompletion.early_bird_points``):
what counts is when it was marked done, not when a parent gets round to
approving it. The bonus is paid when the completion is approved, as its own
transaction line, and taken back when that approval is reversed (an undo, a
rejection, an "undo approval").

Off unless both fields are set. Unlike the older ``due_time`` /
``early_bonus`` / ``late_penalty`` trio, which silently folds into the chore's
own award, this one never changes the chore's points.
"""

from __future__ import annotations

import logging

from homeassistant.util import dt as dt_util

from .models import PointsTransaction, _hhmm_minutes

_LOGGER = logging.getLogger(__name__)


def early_bird_config(chore) -> tuple[int, int] | None:
    """``(minutes past midnight, bonus)`` when the chore's early-bird bonus is on.

    None when it is off: no time, no bonus, or a kind of chore it does not
    apply to. A chore with set times already has a window per time, and a
    timed chore is paid by the minute, so neither has "a time it was done by".
    """
    if chore is None:
        return None
    try:
        bonus = int(getattr(chore, "early_bird_points", 0) or 0)
    except (TypeError, ValueError):
        return None
    if bonus <= 0:
        return None
    minutes = _hhmm_minutes(getattr(chore, "early_bird_time", "") or "")
    if minutes is None:
        return None
    times = getattr(chore, "times", None)
    if isinstance(times, list) and times:
        return None
    if getattr(chore, "task_type", "standard") == "timed":
        return None
    return minutes, bonus


class EarlyBirdMixin:
    """Stamp, pay and take back the early-bird bonus."""

    def early_bird_points_for(self, chore, child, now) -> int:
        """The bonus a completion made at ``now`` earns, or 0.

        Earned strictly before the set time, in Home Assistant's time zone,
        and once per chore, child and day: on a chore that can be done several
        times a day only the first early completion carries it.
        """
        config = early_bird_config(chore)
        if config is None:
            return 0
        minutes, bonus = config
        local = dt_util.as_local(now)
        if local.hour * 60 + local.minute >= minutes:
            return 0
        day = local.date()
        for other in self.storage.get_completions():
            if (
                other.chore_id == chore.id
                and other.child_id == child.id
                and getattr(other, "early_bird_points", 0)
                and dt_util.as_local(other.completed_at).date() == day
            ):
                return 0
        return bonus

    async def _async_pay_early_bird_bonus(self, chore, child, completion) -> None:
        """Pay the bonus an approved completion was stamped with, as its own line."""
        bonus = int(getattr(completion, "early_bird_points", 0) or 0)
        if bonus <= 0 or not completion.approved or child is None:
            return
        name = getattr(chore, "name", "") or ""
        child.points += bonus
        child.total_points_earned += bonus
        child.career_score = child.total_points_earned - child.total_penalties_received
        self.storage.add_points_transaction(
            PointsTransaction(
                child_id=child.id,
                points=bonus,
                reason=f"Early-bird bonus: {name}".rstrip(": "),
                reason_key="early_bird_bonus",
                reason_params={"name": name},
                created_at=dt_util.now(),
            )
        )
        if hasattr(self, "_maybe_level_up"):
            await self._maybe_level_up(child)
        self.storage.update_child(child)
        _LOGGER.info("Early-bird bonus for '%s' paid to %s (+%d)", name, child.name, bonus)

    def _early_bird_refund_owed(self, completion) -> int:
        """What reversing ``completion`` would take back of its early-bird bonus."""
        if not completion.approved:
            return 0
        return max(0, int(getattr(completion, "early_bird_points", 0) or 0))

    def _reverse_early_bird_bonus(self, completion, child) -> None:
        """Take the bonus back when the approved ``completion`` stops counting.

        The stamp stays on the completion: an approval that is undone and then
        given again pays the bonus again. The caller syncs the career score.
        """
        refund = self._early_bird_refund_owed(completion)
        if refund <= 0 or not child:
            return
        chore = self.get_chore(completion.chore_id)
        name = getattr(chore, "name", "") or ""
        child.points = max(0, child.points - refund)
        child.total_points_earned = max(0, child.total_points_earned - refund)
        self.storage.add_points_transaction(
            PointsTransaction(
                child_id=child.id,
                points=-refund,
                reason=f"Early-bird bonus reversed: {name}".rstrip(": "),
                reason_key="early_bird_bonus_reversed",
                reason_params={"name": name},
                created_at=dt_util.now(),
            ),
            reverses_season=True,
        )
