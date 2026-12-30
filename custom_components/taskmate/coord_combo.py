"""Combo chain: a fixed bonus for finishing several chores close together.

Family-wide and off by default. With it on, a child's first chore starts a
chain and a clock (``combo_chain_window`` minutes). Each different chore they
mark done before the clock runs out adds a link. The chore that makes the
chain ``combo_chain_length`` long finishes it and earns ``combo_chain_bonus``
points; the next chore starts a new chain. At most ``combo_chain_daily_cap``
chains can be finished in a day (Home Assistant's local day).

Nothing is stored beside the completions. A completion that is a link carries
``combo_id``; the one that finished the chain also carries ``combo_points``
(the bonus, fixed when it was marked done) and, once paid, ``combo_paid``.

What counts is when a chore is marked done, not when a parent approves it.
The bonus is paid as its own transaction line once every chore in the chain
is approved, so on the approval of whichever comes last. It is taken back
when any chore in a paid chain stops counting (an undo, a rejection, an
"undo approval"). It never changes a chore's own points and no multiplier
touches it.
"""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .models import MAX_COMBO_POINTS, PointsTransaction

_LOGGER = logging.getLogger(__name__)

COMBO_ENABLED_SETTING = "combo_chain_enabled"
# setting -> (default, lowest, highest)
COMBO_INT_SETTINGS: dict[str, tuple[int, int, int]] = {
    "combo_chain_length": (3, 2, 10),
    "combo_chain_window": (30, 1, 240),
    "combo_chain_bonus": (5, 1, MAX_COMBO_POINTS),
    "combo_chain_daily_cap": (2, 1, 20),
}


def combo_settings(storage) -> dict[str, int] | None:
    """The chain's rules ``{length, window, bonus, cap}``, or None while it is off."""
    if storage.get_setting(COMBO_ENABLED_SETTING, False) not in (True, "true"):
        return None
    out: dict[str, int] = {}
    for key, (default, low, high) in COMBO_INT_SETTINGS.items():
        try:
            value = int(float(storage.get_setting(key, default)))
        except (TypeError, ValueError, OverflowError):
            value = default
        out[key.removeprefix("combo_chain_")] = max(low, min(high, value))
    out["cap"] = out.pop("daily_cap")
    return out


class ComboChainMixin:
    """Stamp the links of a chain, pay its bonus and take it back."""

    def _combo_chains(self, child_id: str) -> dict[str, list]:
        """The child's stored completions that are links, grouped by chain."""
        chains: dict[str, list] = {}
        for completion in self.storage.get_completions():
            if completion.child_id == child_id and getattr(completion, "combo_id", ""):
                chains.setdefault(completion.combo_id, []).append(completion)
        return chains

    @staticmethod
    def _combo_running(chains: dict[str, list], now, window: int) -> list | None:
        """The links of the chain still being built at ``now``, or None.

        A chain is running while nobody has finished it and its clock, which
        started with its first chore, has not run out.
        """
        best, best_start = None, None
        for members in chains.values():
            if any(getattr(m, "combo_points", 0) for m in members):
                continue
            start = min(m.completed_at for m in members)
            if not start <= now < start + timedelta(minutes=window):
                continue
            if best_start is None or start > best_start:
                best, best_start = members, start
        return best

    @staticmethod
    def _combo_finished_on(chains: dict[str, list], day) -> int:
        """How many chains the child finished on the local ``day``."""
        return sum(
            1
            for members in chains.values()
            for m in members
            if getattr(m, "combo_points", 0) and dt_util.as_local(m.completed_at).date() == day
        )

    def combo_stamp(self, chore, child, now) -> tuple[str, int]:
        """``(combo_id, combo_points)`` for a chore ``child`` marks done at ``now``.

        ``("", 0)`` when the completion is not a link: the feature is off, the
        day's chains are used up, or this chore is already in the running
        chain (a chore that can be done several times a day fills one link,
        not the whole chain). ``combo_points`` is above 0 only on the link
        that finishes the chain.
        """
        rules = combo_settings(self.storage)
        if rules is None:
            return "", 0
        chains = self._combo_chains(child.id)
        capped = self._combo_finished_on(chains, dt_util.as_local(now).date()) >= rules["cap"]
        running = self._combo_running(chains, now, rules["window"])
        if running is None:
            return ("", 0) if capped else (uuid.uuid4().hex[:8], 0)
        if capped or any(m.chore_id == chore.id for m in running):
            return "", 0
        combo_id = running[0].combo_id
        return combo_id, rules["bonus"] if len(running) + 1 >= rules["length"] else 0

    def combo_state(self) -> dict[str, dict[str, Any]]:
        """Each child's running chain for the cards, keyed by child id.

        ``{count, length, bonus, ends_at}``. Empty while the feature is off
        and for a child with no chain running, so the sensor carries nothing
        then. The cards count ``ends_at`` down themselves.
        """
        rules = combo_settings(self.storage)
        if rules is None:
            return {}
        now = dt_util.now()
        today = dt_util.as_local(now).date()
        by_child: dict[str, dict[str, list]] = {}
        for completion in self.storage.get_completions():
            if getattr(completion, "combo_id", ""):
                by_child.setdefault(completion.child_id, {}).setdefault(completion.combo_id, []).append(completion)
        out: dict[str, dict[str, Any]] = {}
        for child_id, chains in by_child.items():
            running = self._combo_running(chains, now, rules["window"])
            if running is None or self._combo_finished_on(chains, today) >= rules["cap"]:
                continue
            start = min(m.completed_at for m in running)
            out[child_id] = {
                "count": len(running),
                "length": max(rules["length"], len(running) + 1),
                "bonus": rules["bonus"],
                "ends_at": (start + timedelta(minutes=rules["window"])).isoformat(),
            }
        return out

    def _combo_members(self, completion) -> list:
        """Every stored link of ``completion``'s chain, with ``completion`` itself in place.

        Storage hands out a fresh object per read, so the caller's own object
        stands in for its stored copy: a change made here must not be lost
        when the caller saves its completion afterwards.
        """
        combo_id = getattr(completion, "combo_id", "")
        if not combo_id:
            return []
        return [
            completion if other.id == completion.id else other
            for other in self.storage.get_completions()
            if other.child_id == completion.child_id and getattr(other, "combo_id", "") == combo_id
        ]

    def _combo_finisher(self, completion):
        """The link that finished ``completion``'s chain, or None while it is unfinished."""
        return next((m for m in self._combo_members(completion) if getattr(m, "combo_points", 0)), None)

    async def _async_pay_combo_bonus(self, child, completion) -> None:
        """Pay the chain's bonus once every chore in it is approved.

        Called for each link as it is approved; the last approval pays, one
        line for the whole chain. A chain with a chore still waiting pays
        nothing yet, and one that lost a chore never does.
        """
        if child is None or not completion.approved:
            return
        members = self._combo_members(completion)
        finisher = next((m for m in members if getattr(m, "combo_points", 0)), None)
        if finisher is None or finisher.combo_paid or any(not m.approved for m in members):
            return
        bonus = int(finisher.combo_points)
        count = len(members)
        finisher.combo_paid = True
        self.storage.update_completion(finisher)
        child.points += bonus
        child.total_points_earned += bonus
        child.career_score = child.total_points_earned - child.total_penalties_received
        self.storage.add_points_transaction(
            PointsTransaction(
                child_id=child.id,
                points=bonus,
                reason=f"Combo bonus: {count} in a row",
                reason_key="combo_bonus",
                reason_params={"count": count},
                created_at=dt_util.now(),
            )
        )
        if hasattr(self, "_maybe_level_up"):
            await self._maybe_level_up(child)
        self.storage.update_child(child)
        _LOGGER.info("Combo bonus paid to %s (+%d for %d chores)", child.name, bonus, count)

    def _combo_refund_owed(self, completion) -> int:
        """What reversing ``completion`` would take back of its chain's bonus."""
        if not completion.approved:
            return 0
        finisher = self._combo_finisher(completion)
        if finisher is None or not finisher.combo_paid:
            return 0
        return max(0, int(finisher.combo_points))

    def _reverse_combo_bonus(self, completion, child) -> None:
        """Take the chain's bonus back when the approved ``completion`` stops counting.

        Once per chain: the finishing link is marked unpaid, so a second
        reversal in the same chain takes nothing more. The stamps stay, so an
        approval that is undone and given again pays the bonus again. The
        caller syncs the career score.
        """
        if not completion.approved or not child:
            return
        members = self._combo_members(completion)
        finisher = next((m for m in members if getattr(m, "combo_points", 0)), None)
        if finisher is None or not finisher.combo_paid:
            return
        refund = max(0, int(finisher.combo_points))
        finisher.combo_paid = False
        self.storage.update_completion(finisher)
        child.points = self._balance_after_reversal(child, refund)
        child.total_points_earned = max(0, child.total_points_earned - refund)
        self.storage.add_points_transaction(
            PointsTransaction(
                child_id=child.id,
                points=-refund,
                reason=f"Combo bonus reversed: {len(members)} in a row",
                reason_key="combo_bonus_reversed",
                reason_params={"count": len(members)},
                created_at=dt_util.now(),
            ),
            reverses_season=True,
        )

    def _combo_on_completion_removed(self, completion) -> None:
        """A link was deleted (undone or rejected): its chain is no longer finished.

        The chain is one chore short, so the finishing stamp comes off and it
        can never pay as it stands. If its clock is still running the child
        can finish it again with another chore; otherwise it simply lapses.
        Any bonus already paid was taken back by ``_reverse_combo_bonus``.
        """
        if not getattr(completion, "combo_id", "") or getattr(completion, "combo_points", 0):
            return
        for other in self.storage.get_completions():
            if (
                other.id != completion.id
                and other.child_id == completion.child_id
                and getattr(other, "combo_id", "") == completion.combo_id
                and getattr(other, "combo_points", 0)
            ):
                other.combo_points = 0
                other.combo_paid = False
                self.storage.update_completion(other)
