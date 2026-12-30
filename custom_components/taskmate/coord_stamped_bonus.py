"""Bonuses stamped on a completion when it is marked done.

The shared half of the early-bird bonus and the green bonus. Each stamps a
fixed amount on the ``ChoreCompletion`` at the moment the chore is ticked (in
a field of its own), pays it as its own transaction line when the completion
is approved, and takes it back when that approval is reversed (an undo, a
rejection, an "undo approval"). What differs between them is only when the
stamp is earned.
"""

from __future__ import annotations

import logging

from homeassistant.util import dt as dt_util

from .models import PointsTransaction

_LOGGER = logging.getLogger(__name__)


class StampedBonusMixin:
    """Pay and take back a bonus a completion was stamped with."""

    def _stamped_bonus_earned_today(self, chore, child, now, field: str) -> bool:
        """True when this child already has a stamped completion of the chore today."""
        day = dt_util.as_local(now).date()
        for other in self.storage.get_completions():
            if (
                other.chore_id == chore.id
                and other.child_id == child.id
                and getattr(other, field, 0)
                and dt_util.as_local(other.completed_at).date() == day
            ):
                return True
        return False

    async def _async_pay_stamped_bonus(self, chore, child, completion, field: str, label: str, reason_key: str) -> None:
        """Pay the bonus in ``field`` of an approved completion, as its own line."""
        bonus = int(getattr(completion, field, 0) or 0)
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
                reason=f"{label}: {name}".rstrip(": "),
                reason_key=reason_key,
                reason_params={"name": name},
                created_at=dt_util.now(),
            )
        )
        if hasattr(self, "_maybe_level_up"):
            await self._maybe_level_up(child)
        self.storage.update_child(child)
        _LOGGER.info("%s for '%s' paid to %s (+%d)", label, name, child.name, bonus)

    def _stamped_bonus_refund_owed(self, completion, field: str) -> int:
        """What reversing ``completion`` would take back of the bonus in ``field``."""
        if not completion.approved:
            return 0
        return max(0, int(getattr(completion, field, 0) or 0))

    def _reverse_stamped_bonus(self, completion, child, field: str, label: str, reason_key: str) -> None:
        """Take the bonus back when the approved ``completion`` stops counting.

        The stamp stays on the completion: an approval that is undone and then
        given again pays the bonus again. The caller syncs the career score.
        """
        refund = self._stamped_bonus_refund_owed(completion, field)
        if refund <= 0 or not child:
            return
        chore = self.get_chore(completion.chore_id)
        name = getattr(chore, "name", "") or ""
        child.points = self._balance_after_reversal(child, refund)
        child.total_points_earned = max(0, child.total_points_earned - refund)
        self.storage.add_points_transaction(
            PointsTransaction(
                child_id=child.id,
                points=-refund,
                reason=f"{label} reversed: {name}".rstrip(": "),
                reason_key=f"{reason_key}_reversed",
                reason_params={"name": name},
                created_at=dt_util.now(),
            ),
            reverses_season=True,
        )
