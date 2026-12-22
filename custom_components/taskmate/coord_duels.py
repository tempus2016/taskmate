"""Sibling duels: two children race to finish more chores by a deadline.

One child challenges another for today or for this week. Each puts the same
stake in (0 up to a cap a parent sets); the stakes are held until the duel
ends and the winner takes both. A draw gives each child their stake back.

How a duel moves:

* ``pending``: sent, waiting for the other child. The challenger's stake is
  held. Either child can say no and the stake goes back.
* ``approval``: the other child accepted and their stake is held too, but
  "a parent must approve each duel" is on, so it waits for a parent.
* ``active``: the race is on. Only chores done after this moment and before
  the end count, and only once a parent (or auto-approve) has approved them.
* ``settled``: the end came. The pot is paid once, as its own line in the
  winner's history, or both stakes are returned on a draw.
* ``cancelled``: declined, withdrawn, called off by a parent, never answered
  before the end, or a child went away or was deleted. Every held stake is
  returned.

The scores of an open duel are counted from the completions each time, so an
undone or rejected chore simply stops counting. Nothing is paid before the
end, so there is never a prize to take back; once a duel is settled it stays
settled, whatever is undone afterwards.

A duel ends at local midnight: tonight for "today", Sunday night for "week".
If either child still has a chore from the duel waiting for approval at that
moment, the result waits for it, for at most ``DUEL_APPROVAL_GRACE_HOURS``.

To keep it fair, the same chore counts once a day (once per set time for a
chore with set times), so a chore that can be repeated all day cannot win a
duel on its own. Grown-up and guest profiles cannot duel.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .coord_raffles import _trim_finished
from .errors import TaskMateError
from .models import PointsTransaction, generate_id, parse_datetime

_LOGGER = logging.getLogger(__name__)

DUEL_LENGTHS = ("today", "week")
DUEL_STAKE_MAX = 1000
DUEL_DEFAULT_MAX_STAKE = 20
# A finished duel stays on the card this long, then leaves the sensor.
DUEL_SHOW_DONE_HOURS = 24
# How long the result waits for chores still to be approved after the end.
DUEL_APPROVAL_GRACE_HOURS = 24
DUELS_KEEP = 50
# Finished duels on the sensor at once (16 KB attribute cap).
DUEL_CARD_DONE_MAX = 6

_OPEN = ("pending", "approval", "active")


class DuelsMixin:
    """Sibling duels: the challenge, the held stakes, the count and the payout."""

    # ── Settings ─────────────────────────────────────────────────────────

    def duels_enabled(self) -> bool:
        return self.storage.get_setting("duels_enabled", False) in (True, "true")

    def duel_max_stake(self) -> int:
        try:
            value = int(float(self.storage.get_setting("duel_max_stake", DUEL_DEFAULT_MAX_STAKE)))
        except (TypeError, ValueError):
            value = DUEL_DEFAULT_MAX_STAKE
        return max(0, min(DUEL_STAKE_MAX, value))

    def duel_parent_approval(self) -> bool:
        return self.storage.get_setting("duel_parent_approval", False) in (True, "true")

    # ── Lookups ──────────────────────────────────────────────────────────

    def _duels(self, create: bool = False) -> list[dict[str, Any]]:
        """The stored duels. Reading never adds the key to a family's data."""
        if create:
            return self.storage.get_section("duels", list)
        duels = self.storage.data.get("duels")
        return duels if isinstance(duels, list) else []

    def get_duel(self, duel_id: str) -> dict[str, Any] | None:
        return next((d for d in self._duels() if isinstance(d, dict) and d.get("id") == duel_id), None)

    def _open_duel_of(self, child_id: str) -> dict[str, Any] | None:
        for duel in self._duels():
            if duel.get("status") in _OPEN and child_id in (duel.get("challenger_id"), duel.get("opponent_id")):
                return duel
        return None

    @staticmethod
    def _duel_end(length: str, now: datetime) -> datetime:
        """Local midnight ending today, or ending this Monday-to-Sunday week."""
        local = dt_util.as_local(now)
        days = 1 if length == "today" else 7 - local.weekday()
        # Wall-clock arithmetic, so the end stays at midnight across a clock change.
        return local.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=days)

    def _duel_spendable(self, child) -> int:
        """Points the child can put in: not ones promised to a waiting reward."""
        committed = 0
        for claim in self.storage.get_pending_reward_claims():
            if claim.child_id == child.id and not self.is_pool_mode_claim(claim):
                pending = self.get_reward(claim.reward_id)
                committed += pending.cost if pending else 0
        return child.points - committed

    def _duel_child(self, child_id: str):
        """The child, or a refusal that says why they cannot duel."""
        child = self.get_child(child_id)
        if child is None:
            raise TaskMateError("child_not_found", child_id=child_id)
        if getattr(child, "is_adult", False) or getattr(child, "is_guest", False):
            raise TaskMateError("duel_children_only", name=child.name)
        return child

    # ── Stakes ───────────────────────────────────────────────────────────

    def _duel_other_name(self, duel: dict[str, Any], child_id: str) -> str:
        other_id = duel.get("opponent_id") if child_id == duel.get("challenger_id") else duel.get("challenger_id")
        other = self.get_child(other_id)
        return other.name if other else "?"

    def _duel_move_points(
        self, duel: dict[str, Any], child_id: str, points: int, label: str, key: str, season: int = 0
    ) -> None:
        """Move ``points`` on or off a child with one line in their history.

        Stakes are the child's own points going out and coming back, so the
        line never counts towards the leaderboard season by itself; ``season``
        is the part that is a real gain (the other child's stake on a win).
        """
        child = self.get_child(child_id)
        if child is None or not points:
            return
        name = self._duel_other_name(duel, child_id)
        child.points += points
        self.storage.update_child(child)
        now = dt_util.now()
        self.storage.add_points_transaction(
            PointsTransaction(
                child_id=child_id,
                points=points,
                reason=f"{label}: vs {name}",
                reason_key=key,
                reason_params={"name": name},
                created_at=now,
            ),
            count_for_season=False,
        )
        if season > 0:
            self.storage.record_season_points(child_id, season, now)

    def _duel_hold_stake(self, duel: dict[str, Any], child) -> None:
        stake = int(duel.get("stake", 0) or 0)
        if stake and self._duel_spendable(child) < stake:
            raise TaskMateError("duel_not_enough_points", name=child.name)
        self._duel_move_points(duel, child.id, -stake, "Duel stake", "duel_stake")
        duel.setdefault("held", []).append(child.id)

    def _duel_return_stakes(self, duel: dict[str, Any]) -> None:
        stake = int(duel.get("stake", 0) or 0)
        for child_id in duel.get("held") or []:
            self._duel_move_points(duel, child_id, stake, "Duel stake returned", "duel_stake_returned")
        duel["held"] = []

    def _duel_close(self, duel: dict[str, Any], reason: str) -> None:
        """Call a duel off and give back every stake that was held."""
        self._duel_return_stakes(duel)
        duel["status"] = "cancelled"
        duel["reason"] = reason
        duel["closed_at"] = dt_util.now().isoformat()

    # ── The count ────────────────────────────────────────────────────────

    def _duel_window(self, duel: dict[str, Any]) -> tuple[datetime | None, datetime | None]:
        return parse_datetime(duel.get("started_at")), parse_datetime(duel.get("ends_at"))

    def _duel_tally(self, duel: dict[str, Any]) -> tuple[dict[str, int], int]:
        """Each child's approved chores inside the duel, and how many still wait.

        The same chore counts once a day (once per set time), so a chore that
        can be done over and over cannot decide a duel by itself.
        """
        start, end = self._duel_window(duel)
        pair = (duel.get("challenger_id"), duel.get("opponent_id"))
        counted: dict[str, set] = {cid: set() for cid in pair}
        waiting = 0
        if start is None or end is None:
            return {cid: 0 for cid in pair}, 0
        for comp in self.storage.get_completions():
            if comp.child_id not in counted or comp.bonus_subtask_id:
                continue
            if not start <= comp.completed_at < end:
                continue
            if not comp.approved:
                waiting += 1
                continue
            day = dt_util.as_local(comp.completed_at).date().isoformat()
            counted[comp.child_id].add((comp.chore_id, day, getattr(comp, "time_id", "") or ""))
        return {cid: len(keys) for cid, keys in counted.items()}, waiting

    # ── Child side ───────────────────────────────────────────────────────

    async def async_start_duel(
        self, child_id: str, opponent_id: str, length: str = "today", stake: int = 0
    ) -> dict[str, Any]:
        """``child_id`` challenges ``opponent_id``. Holds the challenger's stake."""
        if not self.duels_enabled():
            raise TaskMateError("duels_off")
        if length not in DUEL_LENGTHS:
            length = "today"
        if child_id == opponent_id:
            raise TaskMateError("duel_self")
        challenger = self._duel_child(child_id)
        opponent = self._duel_child(opponent_id)
        stake = int(stake or 0)
        cap = self.duel_max_stake()
        if not 0 <= stake <= cap:
            raise TaskMateError("duel_stake_range", max=cap)
        for child in (challenger, opponent):
            if self._open_duel_of(child.id) is not None:
                raise TaskMateError("duel_already_in_one", name=child.name)
            if self._is_child_on_vacation(child):
                raise TaskMateError("duel_away", name=child.name)
        now = dt_util.now()
        duel = {
            "id": generate_id(),
            "challenger_id": challenger.id,
            "opponent_id": opponent.id,
            "length": length,
            "stake": stake,
            "status": "pending",
            "created_at": now.isoformat(),
            "ends_at": self._duel_end(length, now).isoformat(),
            "held": [],
        }
        self._duel_hold_stake(duel, challenger)
        duels = self._duels(create=True)
        duels.append(duel)
        _trim_finished(duels, DUELS_KEEP, keep=_OPEN)
        await self.storage.async_save()
        await self.async_refresh()
        return duel

    def _duel_for_answer(self, duel_id: str, child_id: str) -> tuple[dict[str, Any], Any]:
        duel = self.get_duel(duel_id)
        if duel is None:
            raise TaskMateError("duel_not_found")
        child = self.get_child(child_id)
        if child is None:
            raise TaskMateError("child_not_found", child_id=child_id)
        if child_id not in (duel.get("challenger_id"), duel.get("opponent_id")):
            raise TaskMateError("duel_not_part", name=child.name)
        return duel, child

    async def async_accept_duel(self, duel_id: str, child_id: str) -> dict[str, Any]:
        """The challenged child says yes. Holds their stake and starts the race,
        or hands the duel to a parent when each duel needs approving."""
        duel, child = self._duel_for_answer(duel_id, child_id)
        if duel.get("status") != "pending":
            raise TaskMateError("duel_not_waiting")
        if child_id != duel.get("opponent_id"):
            raise TaskMateError("duel_accept_other")
        end = parse_datetime(duel.get("ends_at"))
        if end is None or end <= dt_util.now():
            raise TaskMateError("duel_not_waiting")
        for cid in (duel.get("challenger_id"), duel.get("opponent_id")):
            other = self.get_child(cid)
            if other is not None and self._is_child_on_vacation(other):
                raise TaskMateError("duel_away", name=other.name)
        self._duel_hold_stake(duel, child)
        if self.duel_parent_approval():
            duel["status"] = "approval"
        else:
            duel["status"] = "active"
            duel["started_at"] = dt_util.now().isoformat()
        await self.storage.async_save()
        await self.async_refresh()
        return duel

    async def async_decline_duel(self, duel_id: str, child_id: str) -> None:
        """Either child backs out before the race starts; stakes go back."""
        duel, _child = self._duel_for_answer(duel_id, child_id)
        if duel.get("status") not in ("pending", "approval"):
            raise TaskMateError("duel_not_waiting")
        self._duel_close(duel, "declined" if child_id == duel.get("opponent_id") else "withdrawn")
        await self.storage.async_save()
        await self.async_refresh()

    # ── Parent side ──────────────────────────────────────────────────────

    async def async_approve_duel(self, duel_id: str) -> dict[str, Any]:
        """A parent lets an accepted duel start."""
        duel = self.get_duel(duel_id)
        if duel is None:
            raise TaskMateError("duel_not_found")
        if duel.get("status") != "approval":
            raise TaskMateError("duel_not_awaiting_approval")
        duel["status"] = "active"
        duel["started_at"] = dt_util.now().isoformat()
        await self.storage.async_save()
        await self.async_refresh()
        return duel

    async def async_cancel_duel(self, duel_id: str) -> None:
        """A parent calls a duel off at any point before it is settled."""
        duel = self.get_duel(duel_id)
        if duel is None:
            raise TaskMateError("duel_not_found")
        if duel.get("status") not in _OPEN:
            raise TaskMateError("duel_already_over")
        self._duel_close(duel, "parent")
        await self.storage.async_save()
        await self.async_refresh()

    # ── The end ──────────────────────────────────────────────────────────

    def _duel_settle(self, duel: dict[str, Any], scores: dict[str, int]) -> None:
        a, b = duel.get("challenger_id"), duel.get("opponent_id")
        stake = int(duel.get("stake", 0) or 0)
        winner = "" if scores.get(a, 0) == scores.get(b, 0) else (a if scores.get(a, 0) > scores.get(b, 0) else b)
        if winner:
            # The pot is paid once, as one line; nothing held is left over.
            # Only the other child's stake is a gain for the season: the
            # winner's own stake is just coming back.
            held = duel.get("held") or []
            gain = stake * sum(1 for cid in held if cid != winner)
            self._duel_move_points(duel, winner, stake * len(held), "Duel won", "duel_won", season=gain)
            duel["held"] = []
        else:
            self._duel_return_stakes(duel)
        duel["status"] = "settled"
        duel["winner_id"] = winner
        duel["scores"] = dict(scores)
        duel["closed_at"] = dt_util.now().isoformat()
        names = {cid: getattr(self.get_child(cid), "name", "") for cid in (a, b)}
        self.hass.bus.async_fire(
            "taskmate_duel_settled",
            {
                "duel_id": duel.get("id", ""),
                "challenger_id": a,
                "challenger_name": names[a],
                "opponent_id": b,
                "opponent_name": names[b],
                "winner_id": winner,
                "winner_name": names.get(winner, ""),
                "draw": not winner,
                "scores": dict(scores),
                "stake": stake,
                "pot": stake * 2 if winner else 0,
                "length": duel.get("length", "today"),
                "timestamp": dt_util.now().isoformat(),
            },
        )

    def _duel_step(self, duel: dict[str, Any], now: datetime) -> bool:
        """Move one open duel on if its time has come. True when it changed."""
        children = [self.get_child(duel.get(k)) for k in ("challenger_id", "opponent_id")]
        if any(c is None for c in children):
            self._duel_close(duel, "removed")
            return True
        end = parse_datetime(duel.get("ends_at"))
        status = duel.get("status")
        if status != "active":
            if end is None or end <= now:
                self._duel_close(duel, "expired")
                return True
            return False
        if end is None:
            self._duel_close(duel, "expired")
            return True
        if now < end:
            # A child who goes away mid-duel cannot keep up: call it off.
            if any(self._is_child_on_vacation(c) for c in children):
                self._duel_close(duel, "away")
                return True
            return False
        scores, waiting = self._duel_tally(duel)
        if waiting and now < end + timedelta(hours=DUEL_APPROVAL_GRACE_HOURS):
            return False
        self._duel_settle(duel, scores)
        return True

    async def async_check_duels(self) -> int:
        """Settle, expire or call off duels whose time has come (the minutely check)."""
        now = dt_util.now()
        changed = 0
        for duel in list(self._duels()):
            if isinstance(duel, dict) and duel.get("status") in _OPEN and self._duel_step(duel, now):
                changed += 1
        if changed:
            await self.storage.async_save()
            await self.async_refresh()
        return changed

    def remove_child_from_duels(self, child_id: str) -> None:
        """A deleted child's open duel is called off (the other child's stake
        goes back) and their finished ones are forgotten. The caller saves."""
        if not self._duels():
            return
        kept = []
        for duel in self._duels():
            if not isinstance(duel, dict) or child_id not in (duel.get("challenger_id"), duel.get("opponent_id")):
                kept.append(duel)
                continue
            if duel.get("status") in _OPEN:
                duel["held"] = [cid for cid in duel.get("held") or [] if cid != child_id]
                self._duel_close(duel, "removed")
                kept.append(duel)
        self.storage.data["duels"] = kept

    # ── For the cards and the panel ──────────────────────────────────────

    def _duel_row(self, duel: dict[str, Any], now: datetime) -> dict[str, Any]:
        status = duel.get("status")
        row: dict[str, Any] = {
            "id": duel.get("id", ""),
            "challenger_id": duel.get("challenger_id", ""),
            "opponent_id": duel.get("opponent_id", ""),
            "length": duel.get("length", "today"),
            "stake": int(duel.get("stake", 0) or 0),
            "status": status,
            "ends_at": duel.get("ends_at", ""),
        }
        if status == "active":
            scores, waiting = self._duel_tally(duel)
            row["scores"] = scores
            end = parse_datetime(duel.get("ends_at"))
            if waiting and end is not None and end <= now:
                row["waiting"] = waiting
        elif status == "settled":
            row["scores"] = dict(duel.get("scores") or {})
            row["winner_id"] = duel.get("winner_id", "")
        elif status == "cancelled":
            row["reason"] = duel.get("reason", "")
        return row

    def duels_state(self) -> dict[str, Any] | None:
        """What the rewards sensor publishes as ``duels``.

        ``None`` (no attribute at all) while duels are off and none is open or
        just finished. While on: the stake cap, whether a parent approves each
        duel, and ``list`` only when there is a duel to show.
        """
        now = dt_util.now()
        cutoff = now - timedelta(hours=DUEL_SHOW_DONE_HOURS)
        open_rows, done_rows = [], []
        for duel in self._duels():
            if not isinstance(duel, dict):
                continue
            if duel.get("status") in _OPEN:
                open_rows.append(self._duel_row(duel, now))
                continue
            closed = parse_datetime(duel.get("closed_at"))
            if closed is not None and closed >= cutoff:
                done_rows.append(self._duel_row(duel, now))
        rows = open_rows + done_rows[-DUEL_CARD_DONE_MAX:]
        enabled = self.duels_enabled()
        if not enabled and not rows:
            return None
        out: dict[str, Any] = {}
        if enabled:
            out["max_stake"] = self.duel_max_stake()
            if self.duel_parent_approval():
                out["parent_approval"] = True
        else:
            out["off"] = True
        if rows:
            out["list"] = rows
        return out

    def open_duels(self) -> list[dict[str, Any]]:
        """Every duel not yet over, oldest first, for the admin panel."""
        now = dt_util.now()
        return [self._duel_row(d, now) for d in self._duels() if isinstance(d, dict) and d.get("status") in _OPEN]
