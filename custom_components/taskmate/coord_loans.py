"""Points loans: a child borrows the points a reward is short by, a mixin for TaskMateCoordinator.

Off unless ``loans_enabled`` is set. A child asks to borrow exactly what a
reward costs beyond what they can spend; a parent approves or declines. An
approved loan is credited to the child's balance and tracked as a separate
"owed" figure: the balance itself never goes below zero because of a loan.
From then on a share of every approved chore's points (``loan_repay_percent``,
default 50) pays the loan back, as its own transaction line, until nothing
is owed.

Rules:

* one loan per child at a time, asked for or open; adults never borrow;
* the most a child may borrow is ``loan_max``; there is no interest;
* a loan never changes what a reward costs: the child claims it afterwards
  through the ordinary claim path, at its ordinary price;
* borrowed points are not earned points: the credit never touches
  ``total_points_earned``, the career score, levels, streaks or the season
  leaderboard, and repayments take nothing back off them;
* only chores repay. Bonuses, interest, allowance and gifts are left alone,
  and a penalty comes off the balance without touching what is owed;
* reversing a chore (undo, reject, undo approval) hands its repayment back
  and puts that much back on the loan, reopening one it had just cleared.
  If the loan has since been forgiven the debt stays forgiven. If a repaid
  loan has since made way for a new request (or a declined one), the
  repayment stands: the debt it paid has nowhere to go back to;
* a parent can forgive an open loan: what is still owed is written off;
* switching the feature off freezes loans where they are: nothing is repaid
  and nothing is shown until it is switched on again.

Loans live in ``storage["loans"]``, absent on an install that never used them.
"""

from __future__ import annotations

import logging

from homeassistant.util import dt as dt_util

from .errors import TaskMateError
from .models import MAX_LOAN_POINTS, PointsTransaction, generate_id

_LOGGER = logging.getLogger(__name__)

LOAN_DEFAULT_MAX = 50
LOAN_DEFAULT_REPAY_PERCENT = 50

LOAN_PENDING = "pending"
LOAN_OPEN = "open"
LOAN_REPAID = "repaid"
LOAN_FORGIVEN = "forgiven"


def _as_int(value, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


class LoansMixin:
    """Ask for, approve, repay and forgive a points loan."""

    # ── settings ─────────────────────────────────────────────────────────

    def loans_enabled(self) -> bool:
        v = self.storage.get_setting("loans_enabled", False)
        return v is True or str(v).lower() == "true"

    def loan_max(self) -> int:
        """The largest loan a child may ask for."""
        value = _as_int(self.storage.get_setting("loan_max", LOAN_DEFAULT_MAX), LOAN_DEFAULT_MAX)
        return max(1, min(MAX_LOAN_POINTS, value))

    def loan_repay_percent(self) -> int:
        """The share of a chore's points that pays a loan back, 1 to 100."""
        value = _as_int(
            self.storage.get_setting("loan_repay_percent", LOAN_DEFAULT_REPAY_PERCENT), LOAN_DEFAULT_REPAY_PERCENT
        )
        return max(1, min(100, value))

    # ── reading ──────────────────────────────────────────────────────────

    def _live_loan(self, child_id: str) -> dict | None:
        """The child's loan while it is asked for or open, whatever the setting."""
        loan = self.storage.get_loan(child_id)
        if loan and loan.get("status") in (LOAN_PENDING, LOAN_OPEN):
            return loan
        return None

    def child_has_open_loan(self, child_id: str) -> bool:
        """True while loans are on and the child still owes points."""
        if not self.loans_enabled():
            return False
        loan = self.storage.get_loan(child_id)
        return bool(loan and loan.get("status") == LOAN_OPEN)

    def loan_state(self, child_id: str) -> dict | None:
        """The child's loan as the cards read it; None when off or no loan.

        Only a loan that is asked for or open is sent, and only its set
        fields, so the children summary stays small.
        """
        if not self.loans_enabled():
            return None
        loan = self._live_loan(child_id)
        if loan is None:
            return None
        out = {
            "status": loan["status"],
            "amount": _as_int(loan.get("amount")),
        }
        if loan["status"] == LOAN_OPEN:
            out["owed"] = _as_int(loan.get("owed"))
            if _as_int(loan.get("last_repaid")) > 0:
                out["last_points"] = _as_int(loan.get("last_points"))
                out["last_repaid"] = _as_int(loan.get("last_repaid"))
        if loan.get("reward_id"):
            out["reward_id"] = loan["reward_id"]
        if loan.get("reward_name"):
            out["reward_name"] = loan["reward_name"]
        return out

    def loan_card_settings(self) -> dict | None:
        """What the rewards card needs to offer a loan; None while loans are off."""
        if not self.loans_enabled():
            return None
        return {"max": self.loan_max(), "share": self.loan_repay_percent()}

    def loan_requests(self) -> list[dict]:
        """Loans waiting for a parent, oldest first, for the approvals card."""
        if not self.loans_enabled():
            return []
        rows = []
        for child_id, loan in self.storage.get_loans().items():
            if loan.get("status") != LOAN_PENDING:
                continue
            child = self.get_child(child_id)
            if not child:
                continue
            row = {
                "type": "loan",
                "child_id": child.id,
                "child_name": child.name,
                "amount": _as_int(loan.get("amount")),
                "requested_at": loan.get("requested_at", ""),
            }
            if loan.get("reward_name"):
                row["reward_name"] = loan["reward_name"]
            rows.append(row)
        return sorted(rows, key=lambda r: r["requested_at"])

    def _loan_spendable(self, child) -> int:
        """Points the child can spend now: the balance less claims waiting for approval."""
        committed = 0
        for claim in self.storage.get_pending_reward_claims():
            if claim.child_id != child.id or self.is_pool_mode_claim(claim):
                continue
            reward = self.get_reward(claim.reward_id)
            if reward:
                committed += reward.cost
        return max(0, (child.points or 0) - committed)

    def _loan_event(self, name: str, child, loan: dict, **extra) -> None:
        self.hass.bus.async_fire(
            name,
            {
                "child_id": child.id,
                "child_name": child.name,
                "amount": _as_int(loan.get("amount")),
                "owed": _as_int(loan.get("owed")),
                "reward_id": loan.get("reward_id", ""),
                **extra,
                "timestamp": dt_util.now().isoformat(),
            },
        )

    # ── asking, approving, declining, forgiving ──────────────────────────

    async def async_request_loan(self, child_id: str, reward_id: str) -> dict:
        """A child asks to borrow what ``reward_id`` costs beyond their spendable points."""
        if not self.loans_enabled():
            raise TaskMateError("loans_off")
        child = self.get_child(child_id)
        if not child:
            raise TaskMateError("child_not_found", child_id=child_id)
        if getattr(child, "is_adult", False):
            raise TaskMateError("loan_children_only")
        current = self._live_loan(child_id)
        if current is not None:
            if current["status"] == LOAN_PENDING:
                raise TaskMateError("loan_already_asked", child=child.name)
            raise TaskMateError("loan_already_open", child=child.name, owed=_as_int(current.get("owed")))
        reward = self.get_reward(reward_id)
        if not reward:
            raise TaskMateError("reward_not_found", reward_id=reward_id)
        if not self._reward_is_for_child(reward, child_id):
            raise TaskMateError("reward_not_available_to", name=reward.name, child=child.name)
        # A jackpot or a savings jar is paid for out of its pool, not the
        # balance a loan is credited to.
        if reward.is_jackpot or reward.pool_enabled:
            raise TaskMateError("loan_reward_not_borrowable", name=reward.name)
        short = int(reward.cost) - self._loan_spendable(child)
        if short <= 0:
            raise TaskMateError("loan_not_short", name=reward.name)
        cap = self.loan_max()
        if short > cap:
            raise TaskMateError("loan_over_max", short=short, max=cap)
        loan = {
            "id": generate_id(),
            "status": LOAN_PENDING,
            "amount": short,
            "owed": 0,
            "reward_id": reward.id,
            "reward_name": reward.name,
            "requested_at": dt_util.now().isoformat(),
        }
        self.storage.set_loan(child_id, loan)
        await self.storage.async_save()
        await self.async_refresh()
        self._loan_event("taskmate_loan_requested", child, loan, reward_name=reward.name)
        return loan

    def _pending_loan_or_raise(self, child_id: str):
        child = self.get_child(child_id)
        if not child:
            raise TaskMateError("child_not_found", child_id=child_id)
        loan = self._live_loan(child_id)
        if loan is None or loan["status"] != LOAN_PENDING:
            raise TaskMateError("loan_none_waiting", child=child.name)
        return child, loan

    async def async_approve_loan(self, child_id: str) -> dict:
        """A parent says yes: the points go on the balance and the loan opens."""
        if not self.loans_enabled():
            raise TaskMateError("loans_off")
        child, loan = self._pending_loan_or_raise(child_id)
        amount = _as_int(loan.get("amount"))
        now = dt_util.now()
        loan["status"] = LOAN_OPEN
        loan["owed"] = amount
        loan["approved_at"] = now.isoformat()
        self.storage.set_loan(child_id, loan)
        # Spendable balance only: borrowed points were not earned.
        child.points += amount
        self.storage.update_child(child)
        name = loan.get("reward_name", "") or ""
        self.storage.add_points_transaction(
            PointsTransaction(
                child_id=child.id,
                points=amount,
                reason=f"Loan: {name}".rstrip(": "),
                reason_key="loan_approved",
                reason_params={"name": name},
                created_at=now,
            ),
            count_for_season=False,
        )
        await self.storage.async_save()
        await self.async_refresh()
        self._loan_event("taskmate_loan_approved", child, loan)
        return loan

    async def async_decline_loan(self, child_id: str) -> None:
        """A parent says no: the request goes and nothing changes hands."""
        child, loan = self._pending_loan_or_raise(child_id)
        self.storage.remove_loan(child_id)
        await self.storage.async_save()
        await self.async_refresh()
        self._loan_event("taskmate_loan_declined", child, loan)

    async def async_forgive_loan(self, child_id: str) -> int:
        """A parent writes off what is still owed. Returns the points forgiven."""
        child = self.get_child(child_id)
        if not child:
            raise TaskMateError("child_not_found", child_id=child_id)
        loan = self._live_loan(child_id)
        if loan is None or loan["status"] != LOAN_OPEN:
            raise TaskMateError("loan_none_open", child=child.name)
        forgiven = _as_int(loan.get("owed"))
        loan["status"] = LOAN_FORGIVEN
        loan["owed"] = 0
        self.storage.set_loan(child_id, loan)
        # A zero-point line: the balance does not move, the history shows it.
        self.storage.add_points_transaction(
            PointsTransaction(
                child_id=child.id,
                points=0,
                reason=f"Loan forgiven ({forgiven})",
                reason_key="loan_forgiven",
                reason_params={"points": forgiven},
                created_at=dt_util.now(),
            )
        )
        await self.storage.async_save()
        await self.async_refresh()
        self._loan_event("taskmate_loan_forgiven", child, loan, forgiven=forgiven)
        return forgiven

    # ── hooks called from the completion paths ───────────────────────────

    def _loan_repay_from_completion(self, child, completion, chore=None) -> int:
        """Take the loan's share out of a just-approved completion's points.

        Called after the award, so the points are already on the balance. The
        amount is stamped on the completion (``loan_repaid``) so a reversal
        can hand back exactly that. The caller stores the completion and saves.
        """
        if child is None or not completion.approved or not self.loans_enabled():
            return 0
        loan = self.storage.get_loan(child.id)
        if not loan or loan.get("status") != LOAN_OPEN:
            return 0
        awarded = int(getattr(completion, "points_awarded", 0) or 0)
        owed = _as_int(loan.get("owed"))
        if awarded <= 0 or owed <= 0:
            return 0
        share = max(1, (awarded * self.loan_repay_percent() + 50) // 100)
        repay = min(share, owed, max(0, child.points or 0))
        if repay <= 0:
            return 0
        child.points -= repay
        self.storage.update_child(child)
        loan["owed"] = owed - repay
        loan["last_points"] = awarded
        loan["last_repaid"] = repay
        cleared = loan["owed"] <= 0
        if cleared:
            loan["status"] = LOAN_REPAID
        self.storage.set_loan(child.id, loan)
        completion.loan_repaid = repay
        if chore is None:
            chore = self.get_chore(completion.chore_id)
        name = getattr(chore, "name", "") or ""
        self.storage.add_points_transaction(
            PointsTransaction(
                child_id=child.id,
                points=-repay,
                reason=f"Loan repayment: {name}".rstrip(": "),
                reason_key="loan_repayment",
                reason_params={"name": name},
                created_at=dt_util.now(),
            )
        )
        if cleared:
            self._loan_event("taskmate_loan_repaid", child, loan)
            _LOGGER.info("%s has paid back a loan of %d", child.name, _as_int(loan.get("amount")))
        return repay

    def _loan_repayment_returnable(self, child_id: str) -> bool:
        """Whether a reversed chore's repayment can go back on a loan.

        Only while the child's loan record is one that carries a debt: open,
        repaid (it opens again) or forgiven (it stays forgiven). Once a repaid
        loan has made way for a new request, or the record is gone, there is
        nowhere to put the debt back, so the repayment stands: handing it back
        then would give the child points they never owed back.
        """
        loan = self.storage.get_loan(child_id)
        return bool(loan and loan.get("status") in (LOAN_OPEN, LOAN_REPAID, LOAN_FORGIVEN))

    def _loan_reverse_repayment(self, completion, child) -> None:
        """Hand back what the approved ``completion`` paid towards a loan.

        Runs before the completion's own points come off the balance, so the
        child is left exactly where they were before the chore. The debt goes
        back on the loan, unless it has been forgiven since. When the debt has
        nowhere to go (see ``_loan_repayment_returnable``) the repayment stands
        and only the stamp is cleared. The caller saves.
        """
        repaid = int(getattr(completion, "loan_repaid", 0) or 0)
        if repaid <= 0 or not completion.approved or child is None:
            return
        completion.loan_repaid = 0
        if not self._loan_repayment_returnable(child.id):
            return
        child.points += repaid
        loan = self.storage.get_loan(child.id)
        if loan and loan.get("status") == LOAN_OPEN:
            loan["owed"] = _as_int(loan.get("owed")) + repaid
            self.storage.set_loan(child.id, loan)
        elif loan and loan.get("status") == LOAN_REPAID:
            loan["status"] = LOAN_OPEN
            loan["owed"] = repaid
            self.storage.set_loan(child.id, loan)
        if loan and loan.get("status") == LOAN_OPEN:
            loan.pop("last_points", None)
            loan.pop("last_repaid", None)
        chore = self.get_chore(completion.chore_id)
        name = getattr(chore, "name", "") or ""
        self.storage.add_points_transaction(
            PointsTransaction(
                child_id=child.id,
                points=repaid,
                reason=f"Loan repayment returned: {name}".rstrip(": "),
                reason_key="loan_repayment_returned",
                reason_params={"name": name},
                created_at=dt_util.now(),
            ),
            count_for_season=False,
        )
