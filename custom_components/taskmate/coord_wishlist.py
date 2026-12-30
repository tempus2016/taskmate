"""Wishlist with pledges (#932) — mixin for TaskMateCoordinator.

A child adds something they want with a suggested price; a parent approves
it (confirming or changing the target) and it becomes a savings goal. The
child moves points into it, and a parent records pledges from relatives
("Grandma +20"). Once saved + pledged reach the target the child asks to
redeem, which turns the wish into an ordinary pending reward claim for the
parent to approve.

Accounting mirrors the savings jars in coord_rewards.py: points a child moves
in leave ``Child.points`` immediately (so they can't be spent twice) and are
held on the wish as ``saved``. Pledged points are a gift attached to the wish
and never touch any balance, so the only thing they can ever turn into is the
wish itself. A parent match ("reach 80% and we add 100") is the same kind of
gift: paid into the wish once, when saved + pledged first reach its mark, and
from then on it only ever counts towards the wish — a child cannot take it
back out, and a declined or deleted wish voids it. The target never changes.
Every movement writes a PointsTransaction — zero-point rows for
the pledges, the match and the redemption — so the activity log explains each change.
Those rows are on the undo deny-list: the matching operation here (take
points back, remove a pledge) is the undo, and reversing a row on its own
would desync the wish from the balance.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import TYPE_CHECKING

from homeassistant.util import dt as dt_util

from . import images, photos
from .const import (
    WISH_KEEP_DECLINED_PER_CHILD,
    WISH_KEEP_REDEEMED_PER_CHILD,
    WISH_MAX_OPEN_PER_CHILD,
    WISH_MAX_PLEDGES,
    WISH_MAX_TARGET,
)
from .errors import TaskMateError
from .models import (
    PLEDGE_MESSAGE_MAX,
    PLEDGE_NAME_MAX,
    WISH_DECLINE_REASON_MAX,
    WISH_NAME_MAX,
    PointsTransaction,
    RewardClaim,
    Wish,
    WishPledge,
    clean_label,
    clean_wish_link,
)

if TYPE_CHECKING:
    from .models import Child

_LOGGER = logging.getLogger(__name__)

# Statuses that hold a slot against the per-child limit.
OPEN_STATUSES = ("pending", "active", "redeem_requested")

# "Wish added" pushes one child can send parents, and over how long. Later
# wishes are still added and listed; they just don't each buzz a phone.
WISH_PUSH_MAX = 5
WISH_PUSH_WINDOW = timedelta(minutes=10)

# Pledge chips carried per wish on the sensor; the panel has the full list.
_SENSOR_PLEDGERS = 6


def split_saved_lots(lots: list[dict], amount: int) -> tuple[list[dict], list[dict]]:
    """Split ``amount`` points off the oldest of a wish's saved lots.

    Returns ``(taken, kept)``. Oldest first, like spending from a balance,
    so points taken back out are the ones nearest to expiring.
    """
    taken: list[dict] = []
    kept: list[dict] = []
    owed = max(0, int(amount))
    for lot in sorted(lots, key=lambda lot: str(lot.get("d", ""))):
        n = int(lot.get("n", 0) or 0)
        if n <= 0:
            continue
        take = min(owed, n)
        owed -= take
        if take:
            taken.append({"d": lot["d"], "n": take})
        if n - take:
            kept.append({"d": lot["d"], "n": n - take})
    return taken, kept


class WishlistMixin:
    """Mixin providing the wishlist: wishes, savings, pledges and redemption."""

    # ── lookups ──────────────────────────────────────────────────────────
    def get_wish(self, wish_id: str) -> Wish | None:
        return self.storage.get_wish(wish_id)

    def _require_wish(self, wish_id: str, child_id: str | None = None) -> Wish:
        """Return the wish, or raise if it doesn't exist or isn't this child's."""
        wish = self.storage.get_wish(wish_id)
        if wish is None or (child_id is not None and wish.child_id != child_id):
            raise TaskMateError("wish_not_found")
        return wish

    def _require_child(self, child_id: str) -> Child:
        child = self.get_child(child_id)
        if child is None:
            raise TaskMateError("child_not_found", child_id=child_id)
        return child

    @staticmethod
    def is_wish_claim(claim: RewardClaim) -> bool:
        return bool(getattr(claim, "wish_id", ""))

    def _wish_spendable(self, child: Child) -> int:
        """Balance a child can still move: points not promised to a pending claim.

        Same rule as allocating to a savings jar — a claim waiting for approval
        is paid from the wallet on approval, so its cost is already spoken for.
        """
        committed = 0
        for claim in self.storage.get_pending_reward_claims():
            if claim.child_id != child.id or self.is_pool_mode_claim(claim):
                continue
            reward = self.get_reward(claim.reward_id)
            if reward:
                committed += reward.cost
        return max(0, child.points - committed)

    def _wish_log(
        self,
        child_id: str,
        points: int,
        reason: str,
        *,
        count_for_season: bool = True,
        key: str = "",
        params: dict | None = None,
    ) -> None:
        self.storage.add_points_transaction(
            PointsTransaction(
                child_id=child_id,
                points=points,
                reason=reason,
                created_at=dt_util.now(),
                reason_key=key,
                reason_params=dict(params or {}),
            ),
            count_for_season=count_for_season,
        )

    @staticmethod
    def _valid_target(target) -> int:
        try:
            value = int(target)
        except (TypeError, ValueError) as err:
            raise TaskMateError("wish_target_not_whole") from err
        if value < 1 or value > WISH_MAX_TARGET:
            raise TaskMateError("wish_target_range", max=WISH_MAX_TARGET)
        return value

    # ── penalties and savings ────────────────────────────────────────────
    def hold_penalty_on_wishes(self, child_id: str, tx_id: str, name: str, points: int) -> None:
        """Remember the part of a penalty the balance couldn't cover.

        Savings are safe while they stay in the wish. Taken back out, they
        settle this first, so putting points by isn't a way round a penalty.
        Never more than the wish holds: nobody ends up owing points.
        """
        for wish in self.storage.get_wishes():
            if points <= 0:
                return
            if wish.child_id != child_id or wish.status != "active":
                continue
            part = min(points, wish.saved - sum(h["n"] for h in wish.penalty_holds))
            if part <= 0:
                continue
            wish.penalty_holds.append({"tx": tx_id, "name": name, "n": part})
            self.storage.upsert_wish(wish)
            points -= part

    def drop_penalty_holds(self, child_id: str, tx_id: str) -> None:
        """A penalty was undone: nothing is left to settle for it."""
        for wish in self.storage.get_wishes():
            if wish.child_id == child_id and any(h["tx"] == tx_id for h in wish.penalty_holds):
                wish.penalty_holds = [h for h in wish.penalty_holds if h["tx"] != tx_id]
                self.storage.upsert_wish(wish)

    def _settle_penalty_holds(self, wish: Wish, child, returned: int) -> int:
        """Take waiting penalties out of ``returned`` points just given back. Returns what went."""
        settled = 0
        while wish.penalty_holds and settled < returned:
            hold = wish.penalty_holds[0]
            part = min(hold["n"], returned - settled)
            settled += part
            hold["n"] -= part
            if hold["n"] <= 0:
                wish.penalty_holds.pop(0)
            child.points -= part
            child.total_penalties_received += part
            child.career_score = child.total_points_earned - child.total_penalties_received
            self._wish_log(child.id, -part, f"Penalty: {hold['name']}", key="penalty", params={"name": hold["name"]})
        return settled

    def _wish_push_allowed(self, child_id: str) -> bool:
        """Whether another "wish added" push may go to parents for this child yet.

        The wish itself is always kept; only a run of pushes is held back.
        """
        now = dt_util.now()
        recent = self.__dict__.setdefault("_wish_pushes", {})
        times = [t for t in recent.get(child_id, []) if now - t < WISH_PUSH_WINDOW]
        allowed = len(times) < WISH_PUSH_MAX
        if allowed:
            times.append(now)
        recent[child_id] = times
        return allowed

    # ── child actions ────────────────────────────────────────────────────
    async def async_add_wish(
        self,
        child_id: str,
        name: str,
        target: int,
        link: str = "",
        photo_url: str = "",
    ) -> Wish:
        """A child asks for something. It waits for a parent before saving can start."""
        child = self._require_child(child_id)
        clean_name = clean_label(name, WISH_NAME_MAX)
        if not clean_name:
            raise TaskMateError("wish_name_required")
        value = self._valid_target(target)
        clean_link = clean_wish_link(link)
        if (link or "").strip() and not clean_link:
            raise TaskMateError("wish_link_invalid")
        open_count = sum(1 for w in self.storage.get_wishes() if w.child_id == child_id and w.status in OPEN_STATUSES)
        if open_count >= WISH_MAX_OPEN_PER_CHILD:
            raise TaskMateError("wish_too_many_open", child_name=child.name, max=WISH_MAX_OPEN_PER_CHILD)

        image_url = ""
        if photo_url:
            image_url = await self._async_adopt_wish_photo(photo_url)

        wish = Wish(child_id=child_id, name=clean_name, target=value, suggested_target=value, link=clean_link)
        wish.image_url = image_url
        self.storage.upsert_wish(wish)
        await self.storage.async_save()
        await self.async_refresh()

        self._fire_wish_event("taskmate_wish_added", wish, child)
        if getattr(self, "notifications", None) and self._wish_push_allowed(child.id):
            await self.notifications.fire(
                "wish_requested",
                {
                    "child_name": child.name,
                    "child_id": child.id,
                    "wish_name": wish.name,
                    "target": wish.target,
                    "points_name": self.storage.get_points_name(),
                },
            )
        return wish

    async def _async_adopt_wish_photo(self, photo_url: str) -> str:
        """Take over a picture the card just uploaded, or refuse it.

        A photo already attached to a chore completion — or held by a team
        join still waiting for the rest of the team (#928) — is somebody's
        evidence, readable only by parents and that child, and must not be
        copied somewhere every signed-in user can see it.
        """
        if not photos.is_taskmate_photo_url(photo_url):
            raise TaskMateError("wish_picture_unusable")
        if photos.is_photo_in_use(self.storage, photo_url):
            raise TaskMateError("wish_picture_unusable")
        image_url = await images.async_adopt_photo(self.hass, photo_url)
        if not image_url:
            raise TaskMateError("wish_picture_unusable")
        return image_url

    async def async_withdraw_wish(self, wish_id: str, child_id: str) -> None:
        """A child takes back a wish still waiting for approval, or clears a declined one."""
        wish = self._require_wish(wish_id, child_id)
        if wish.status not in ("pending", "declined"):
            raise TaskMateError("wish_withdraw_not_allowed")
        self.storage.remove_wish(wish.id)
        await self.storage.async_save()
        await self.async_refresh()
        await self._async_release_wish_image(wish)

    async def async_move_points_to_wish(self, wish_id: str, child_id: str, points: int) -> int:
        """Move points from the child's balance into a wish. Returns what was moved.

        Capped silently at the spendable balance and at what the wish still
        needs, like allocating to a savings jar.
        """
        wish = self._require_wish(wish_id, child_id)
        child = self._require_child(child_id)
        if wish.status != "active":
            raise TaskMateError("wish_not_open_for_saving", name=wish.name)
        if int(points) < 1:
            raise TaskMateError("wish_move_min")
        room = wish.remaining
        if room <= 0:
            raise TaskMateError("wish_fully_funded", name=wish.name)
        spendable = self._wish_spendable(child)
        if spendable < 1:
            raise TaskMateError("wish_no_spendable", child_name=child.name)
        moved = min(int(points), spendable, room)

        # The expiry lots these points came out of travel with the wish, so
        # they keep their dates when they come back out (coord_points_expiry).
        wish.saved_lots = wish.saved_lots + self.take_lots(child, moved)
        child.points -= moved
        self.storage.update_child(child)
        wish.saved += moved
        self._wish_log(child.id, -moved, f"Wish savings: {wish.name}", key="wish_savings", params={"name": wish.name})
        matched = self._pay_wish_match(wish)
        self.storage.upsert_wish(wish)
        await self.storage.async_save()
        await self.async_refresh()
        self._fire_wish_event("taskmate_wish_saved", wish, child, points=moved)
        self._fire_wish_matched(wish, child, matched)
        return moved

    async def async_take_points_from_wish(self, wish_id: str, child_id: str, points: int) -> int:
        """Give some of the child's own savings back. Pledges never come out."""
        wish = self._require_wish(wish_id, child_id)
        child = self._require_child(child_id)
        if wish.status != "active":
            raise TaskMateError("wish_take_back_not_allowed", name=wish.name)
        if int(points) < 1:
            raise TaskMateError("wish_take_back_min")
        if wish.saved <= 0:
            raise TaskMateError("wish_nothing_saved", name=wish.name)
        taken = min(int(points), wish.saved)

        returned, wish.saved_lots = split_saved_lots(wish.saved_lots, taken)
        self.restore_lots(child, returned)
        child.points += taken
        wish.saved -= taken
        # The child's own points coming home, not new ones: keep it off the
        # leaderboard, or moving points in and out would farm season points.
        self._wish_log(
            child.id,
            taken,
            f"Wish savings taken back: {wish.name}",
            count_for_season=False,
            key="wish_taken_back",
            params={"name": wish.name},
        )
        taken -= self._settle_penalty_holds(wish, child, taken)
        self.storage.update_child(child)
        self.storage.upsert_wish(wish)
        await self.storage.async_save()
        await self.async_refresh()
        return taken

    async def async_request_wish_redeem(self, wish_id: str, child_id: str) -> RewardClaim:
        """A funded wish becomes an ordinary pending reward claim for the parent."""
        from .coord_rewards import _MAX_PENDING_CLAIMS_PER_CHILD

        wish = self._require_wish(wish_id, child_id)
        child = self._require_child(child_id)
        if wish.status != "active":
            raise TaskMateError("wish_cannot_redeem", name=wish.name)
        if not wish.funded:
            raise TaskMateError("wish_needs_more_points", name=wish.name, points=wish.remaining)
        own_pending = [c for c in self.storage.get_pending_reward_claims() if c.child_id == child_id]
        if len(own_pending) >= _MAX_PENDING_CLAIMS_PER_CHILD:
            raise TaskMateError("wish_too_many_pending_claims")

        claim = RewardClaim(reward_id=wish.id, child_id=child_id, claimed_at=dt_util.now(), wish_id=wish.id)
        self.storage.add_reward_claim(claim)
        wish.status = "redeem_requested"
        wish.claim_id = claim.id
        self.storage.upsert_wish(wish)
        await self.storage.async_save()
        await self.async_refresh()

        self.hass.bus.async_fire(
            "taskmate_reward_claimed",
            {
                "child_id": child.id,
                "reward_id": wish.id,
                "wish_id": wish.id,
                "claim_id": claim.id,
                "cost": wish.target,
                "timestamp": dt_util.now().isoformat(),
            },
        )
        if getattr(self, "notifications", None):
            await self._async_notify_pending_reward_claim(child.name, wish.name, wish.target, claim_id=claim.id)
        return claim

    # ── parent actions ───────────────────────────────────────────────────
    async def async_approve_wish(self, wish_id: str, target: int | None = None) -> Wish:
        """Turn a waiting wish into a savings goal, optionally at a different target."""
        wish = self._require_wish(wish_id)
        if wish.status != "pending":
            raise TaskMateError("wish_not_waiting_approval", name=wish.name)
        if target is not None:
            wish.target = self._valid_target(target)
        wish.status = "active"
        wish.approved_at = dt_util.now()
        self.storage.upsert_wish(wish)
        await self.storage.async_save()
        await self.async_refresh()
        self._fire_wish_event("taskmate_wish_approved", wish, self.get_child(wish.child_id))
        return wish

    async def async_set_wish_match(self, wish_id: str, match_pct: int, match_points: int) -> Wish:
        """Promise a parent match on a wish: "reach X% and we add Y points".

        One step, a fixed number of points, paid once. Two zeros take the
        promise away again. It has to be made before the wish gets to the
        mark — a match is earned by saving up to it — and once it has been
        paid it is part of the wish and can't be changed. A wish's target is
        fixed once it is approved, so the mark never moves under the child.
        """
        wish = self._require_wish(wish_id)
        if wish.status != "active":
            raise TaskMateError("wish_match_not_open", name=wish.name)
        if wish.match_paid > 0:
            raise TaskMateError("wish_match_already_paid", name=wish.name, points=wish.match_paid)
        pct = int(match_pct or 0)
        points = int(match_points or 0)
        self.validate_match(wish.name, wish.target, pct, points)
        wish.match_pct = pct
        wish.match_points = points
        if wish.has_match and wish.held >= wish.match_mark:
            raise TaskMateError("wish_match_mark_passed", name=wish.name, mark=wish.match_mark, saved=wish.held)
        self.storage.upsert_wish(wish)
        await self.storage.async_save()
        await self.async_refresh()
        return wish

    def _pay_wish_match(self, wish: Wish) -> int:
        """Pay the promised match if the wish has just reached its mark.

        Called after points go in (the child's own, or a pledge). Returns what
        was paid, 0 for nothing. ``match_paid`` staying set is what makes it
        once only: taking savings back out afterwards neither returns it to
        the parents nor lets it be earned again by saving the same points
        twice. The caller stores the wish.
        """
        if not wish.match_pending or wish.held < wish.match_mark:
            return 0
        paid = min(wish.match_points, max(0, wish.target - wish.held))
        if paid <= 0:
            return 0
        wish.match_paid = paid
        self._wish_log(
            wish.child_id,
            0,
            f"Wish match (+{paid}): {wish.name}",
            key="wish_match",
            params={"points": paid, "name": wish.name},
        )
        return paid

    def _fire_wish_matched(self, wish: Wish, child, paid: int) -> None:
        if not paid:
            return
        self.hass.bus.async_fire(
            "taskmate_savings_match_paid",
            {
                "kind": "wish",
                "child_id": wish.child_id,
                "child_name": getattr(child, "name", ""),
                "wish_id": wish.id,
                "name": wish.name,
                "points": paid,
                "timestamp": dt_util.now().isoformat(),
            },
        )

    async def async_decline_wish(self, wish_id: str, reason: str = "") -> None:
        """Say no, with an optional reason the child sees on their card.

        Anything already saved goes back to the child and every pledge is
        voided — pledged points were never the child's.
        """
        wish = self._require_wish(wish_id)
        if wish.status not in OPEN_STATUSES:
            raise TaskMateError("wish_cannot_decline", name=wish.name)
        cancelled = self._release_wish(wish, "declined")
        wish.status = "declined"
        wish.declined_at = dt_util.now()
        wish.decline_reason = clean_label(reason, WISH_DECLINE_REASON_MAX)
        self.storage.upsert_wish(wish)
        pruned = self._prune_finished_wishes(wish.child_id, "declined", WISH_KEEP_DECLINED_PER_CHILD)
        await self.storage.async_save()
        await self.async_refresh()
        await self._async_after_release(cancelled, pruned)
        self._fire_wish_event("taskmate_wish_declined", wish, self.get_child(wish.child_id))

    async def async_remove_wish(self, wish_id: str) -> None:
        """Delete a wish outright. Savings go back to the child, pledges are voided."""
        wish = self._require_wish(wish_id)
        cancelled = self._release_wish(wish, "removed") if wish.status in OPEN_STATUSES else []
        self.storage.remove_wish(wish.id)
        await self.storage.async_save()
        await self.async_refresh()
        await self._async_after_release(cancelled, [wish])

    async def async_pledge_to_wish(self, wish_id: str, name: str, points: int, message: str = "") -> WishPledge:
        """Record a relative's gift towards a wish, capped at what it still needs."""
        wish = self._require_wish(wish_id)
        if wish.status != "active":
            raise TaskMateError("wish_not_open_for_pledges", name=wish.name)
        who = clean_label(name, PLEDGE_NAME_MAX)
        if not who:
            raise TaskMateError("wish_pledge_name_required")
        if int(points) < 1:
            raise TaskMateError("wish_pledge_min")
        room = wish.remaining
        if room <= 0:
            raise TaskMateError("wish_fully_funded", name=wish.name)
        if len(wish.pledges) >= WISH_MAX_PLEDGES:
            raise TaskMateError("wish_too_many_pledges", name=wish.name, max=WISH_MAX_PLEDGES)
        pledge = WishPledge(
            name=who,
            points=min(int(points), room),
            message=clean_label(message, PLEDGE_MESSAGE_MAX),
            created_at=dt_util.now(),
        )
        wish.pledges.append(pledge)
        self._wish_log(
            wish.child_id,
            0,
            f"Wish pledge from {who} (+{pledge.points}): {wish.name}",
            key="wish_pledge",
            params={"who": who, "points": pledge.points, "name": wish.name},
        )
        # A pledge moves the bar like the child's own savings, so it can be
        # what takes the wish to its mark.
        matched = self._pay_wish_match(wish)
        self.storage.upsert_wish(wish)
        await self.storage.async_save()
        await self.async_refresh()

        child = self.get_child(wish.child_id)
        self._fire_wish_event("taskmate_wish_pledged", wish, child, points=pledge.points, pledger=who)
        self._fire_wish_matched(wish, child, matched)
        if child and getattr(self, "notifications", None):
            await self.notifications.fire(
                "wish_pledged",
                {
                    "child_name": child.name,
                    "child_id": child.id,
                    "pledger": who,
                    "points": pledge.points,
                    "wish_name": wish.name,
                    "message": pledge.message,
                    "points_name": self.storage.get_points_name(),
                },
                only_recipients={f"child:{child.id}"},
            )
        return pledge

    async def async_remove_wish_pledge(self, wish_id: str, pledge_id: str) -> None:
        """Undo a pledge. Allowed until the wish is redeemed.

        If the wish was waiting to be redeemed and no longer reaches its
        target, the waiting claim is withdrawn and it goes back to saving.
        """
        wish = self._require_wish(wish_id)
        if wish.status not in ("active", "redeem_requested"):
            raise TaskMateError("wish_pledges_locked", name=wish.name)
        pledge = next((p for p in wish.pledges if p.id == pledge_id), None)
        if pledge is None:
            raise TaskMateError("wish_pledge_not_found")
        wish.pledges = [p for p in wish.pledges if p.id != pledge_id]
        cancelled: list[str] = []
        if wish.status == "redeem_requested" and not wish.funded:
            cancelled = self._cancel_wish_claim(wish)
            wish.status = "active"
        self.storage.upsert_wish(wish)
        self._wish_log(
            wish.child_id,
            0,
            f"Wish pledge removed ({pledge.name}, {pledge.points}): {wish.name}",
            key="wish_pledge_removed",
            params={"who": pledge.name, "points": pledge.points, "name": wish.name},
        )
        await self.storage.async_save()
        await self.async_refresh()
        await self._async_after_release(cancelled, [])

    # ── the reward claim a funded wish becomes ───────────────────────────
    async def _async_approve_wish_claim(self, claim: RewardClaim) -> None:
        """Parent approves the redemption: the wish is spent.

        The child's saved points already left their balance when they were
        moved in, so nothing is deducted here. The claim records the child's
        own share as what the purchase cost them; the pledges were gifts.
        """
        wish = self.storage.get_wish(claim.wish_id)
        child = self.get_child(claim.child_id)
        if wish is None or child is None:
            raise TaskMateError("wish_claim_missing", claim_id=claim.id)
        if wish.status != "redeem_requested" or wish.claim_id != claim.id:
            raise TaskMateError("wish_no_longer_redeemable", name=wish.name)
        if not wish.funded:
            raise TaskMateError("wish_not_funded", name=wish.name)

        now = dt_util.now()
        wish.status = "redeemed"
        wish.redeemed_at = now
        wish.saved_lots = []
        self.storage.upsert_wish(wish)
        claim.approved = True
        claim.approved_at = now
        claim.approved_cost = wish.saved
        self.storage.update_reward_claim(claim)
        self._wish_log(child.id, 0, f"Wish redeemed: {wish.name}", key="wish_redeemed", params={"name": wish.name})
        pruned = self._prune_finished_wishes(child.id, "redeemed", WISH_KEEP_REDEEMED_PER_CHILD)
        await self.storage.async_save()
        await self.async_refresh()
        await self._async_after_release([claim.id], pruned)

        self.hass.bus.async_fire(
            "taskmate_reward_approved",
            {
                "child_id": child.id,
                "child_name": child.name,
                "reward_id": wish.id,
                "reward_name": wish.name,
                "wish_id": wish.id,
                "claim_id": claim.id,
                "cost": wish.saved,
                "timestamp": now.isoformat(),
            },
        )
        if getattr(self, "badges", None):
            await self.badges.evaluate_for_child(child.id, "reward_redeemed")

    async def _async_reject_wish_claim(self, claim: RewardClaim, reason: str = "") -> None:
        """Parent says "not yet": the claim goes, the wish keeps its savings."""
        self.storage.remove_reward_claim(claim.id)
        wish = self.storage.get_wish(claim.wish_id)
        if wish is not None and wish.status == "redeem_requested":
            wish.status = "active"
            wish.claim_id = ""
            self.storage.upsert_wish(wish)
        self._record_rejection("reward", claim.child_id, claim.reward_id, getattr(wish, "name", ""), reason, wish=True)
        await self.storage.async_save()
        await self.async_refresh()
        child = self.get_child(claim.child_id)
        self.hass.bus.async_fire(
            "taskmate_reward_rejected",
            {
                "child_id": claim.child_id,
                "child_name": getattr(child, "name", ""),
                "reward_id": claim.reward_id,
                "reward_name": getattr(wish, "name", ""),
                "wish_id": claim.wish_id,
                "claim_id": claim.id,
                "reason": reason,
                "timestamp": dt_util.now().isoformat(),
            },
        )
        await self._async_after_release([claim.id], [])
        await self._async_notify_rejected("reward", child, getattr(wish, "name", ""), reason)

    # ── internals ────────────────────────────────────────────────────────
    def _cancel_wish_claim(self, wish: Wish) -> list[str]:
        """Drop the wish's pending redemption claim, if it has one."""
        claim_id = wish.claim_id
        wish.claim_id = ""
        if not claim_id:
            return []
        claim = next((c for c in self.storage.get_reward_claims() if c.id == claim_id), None)
        if claim is None or claim.approved:
            return []
        self.storage.remove_reward_claim(claim_id)
        return [claim_id]

    def _release_wish(self, wish: Wish, why: str) -> list[str]:
        """Unwind a wish's money before it is declined or deleted.

        The child's savings go back to their balance; each pledge is voided
        (it goes back to whoever pledged it — it was never the child's), and
        so is a parent match that was paid in. Any
        pending redemption claim is withdrawn; its id is returned so the
        caller can dismiss the parent's approval push once saved.
        """
        cancelled = self._cancel_wish_claim(wish)
        child = self.get_child(wish.child_id)
        if wish.saved > 0 and child is not None:
            child.points += wish.saved
            self._wish_log(
                child.id,
                wish.saved,
                f"Wish refund ({why}): {wish.name}",
                count_for_season=False,
                key=f"wish_refund_{why}" if why in ("declined", "removed") else "",
                params={"name": wish.name},
            )
            self._settle_penalty_holds(wish, child, wish.saved)
            self.storage.update_child(child)
        wish.penalty_holds = []
        # A refund starts the expiry clock again, like every other refund.
        wish.saved = 0
        wish.saved_lots = []
        if child is not None:
            for pledge in wish.pledges:
                self._wish_log(
                    child.id,
                    0,
                    f"Wish pledge voided ({pledge.name}, {pledge.points}): {wish.name}",
                    key="wish_pledge_voided",
                    params={"who": pledge.name, "points": pledge.points, "name": wish.name},
                )
        wish.pledges = []
        # The match was the parents' gift to this wish and goes with it. It is
        # never added to the refund above.
        if wish.match_paid > 0:
            if child is not None:
                self._wish_log(
                    child.id,
                    0,
                    f"Wish match voided ({wish.match_paid}): {wish.name}",
                    key="wish_match_voided",
                    params={"points": wish.match_paid, "name": wish.name},
                )
            wish.match_paid = 0
        return cancelled

    def _decay_wish_savings(self, child_id: str, pct: float) -> int:
        """Points decay (coord_points) reaches into a child's wish savings too.

        Saved points are still the child's, and a wish they can take back out
        of would otherwise be a place to park a balance while decay passes.
        Returns the total taken; the caller logs it. The oldest lots go first.
        """
        lost = 0
        for wish in self.storage.get_wishes():
            if wish.child_id != child_id or wish.status != "active" or wish.saved <= 0:
                continue
            cut = round(wish.saved * pct / 100.0)
            if cut <= 0:
                continue
            wish.saved -= cut
            _gone, wish.saved_lots = split_saved_lots(wish.saved_lots, cut)
            self.storage.upsert_wish(wish)
            lost += cut
        return lost

    def _prune_finished_wishes(self, child_id: str, status: str, keep: int) -> list[Wish]:
        """Keep only the newest ``keep`` wishes of a finished status for a child."""
        finished = [w for w in self.storage.get_wishes() if w.child_id == child_id and w.status == status]
        if len(finished) <= keep:
            return []

        def _when(w: Wish):
            return w.redeemed_at or w.declined_at or w.created_at

        finished.sort(key=_when, reverse=True)
        dropped = finished[keep:]
        for w in dropped:
            self.storage.remove_wish(w.id)
        return dropped

    async def _async_after_release(self, cancelled_claim_ids: list[str], dropped: list[Wish]) -> None:
        """After a save: dismiss approval pushes and delete pictures no longer used."""
        if cancelled_claim_ids and getattr(self, "notifications", None):
            for claim_id in cancelled_claim_ids:
                await self.notifications.clear_approval("pending_reward_claim", claim_id)
        for wish in dropped:
            await self._async_release_wish_image(wish)

    async def _async_release_wish_image(self, wish: Wish) -> None:
        if wish.image_url:
            await images.async_delete_image(self.hass, wish.image_url)

    async def _async_remove_wishes_for_child(self, child_id: str) -> None:
        """Called when a child is deleted: their wishes (and pictures) go with them."""
        for wish in self.storage.remove_wishes_for_child(child_id):
            await self._async_release_wish_image(wish)

    def _fire_wish_event(self, event: str, wish: Wish, child, **extra) -> None:
        payload = {
            "wish_id": wish.id,
            "wish_name": wish.name,
            "child_id": wish.child_id,
            "child_name": getattr(child, "name", ""),
            "target": wish.target,
            "saved": wish.saved,
            "pledged": wish.pledged,
            "timestamp": dt_util.now().isoformat(),
            **extra,
        }
        self.hass.bus.async_fire(event, payload)

    # ── state for the panel and the card ────────────────────────────────
    def wishlist_state(self) -> list[dict]:
        """Every wish, in full, for the admin panel (images signed for <img>)."""
        out = []
        for wish in self.storage.get_wishes():
            row = wish.to_dict()
            row["pledged"] = wish.pledged
            row["remaining"] = wish.remaining
            row["funded"] = wish.funded
            if wish.has_match:
                row["match_at"] = wish.match_mark
            if wish.image_url:
                row["image_url"] = images.sign_image_url(self.hass, wish.image_url)
            out.append(row)
        return out

    def wishlist_sensor_rows(self, child_id: str) -> list[dict]:
        """One child's wishes, compact, for the card: all but the redeemed history.

        Optional fields are only present when set, and pledges are folded
        into one chip per person (largest first, capped), because this rides
        in a sensor attribute under the recorder's 16 KB limit. The image URL
        is bare — the card signs it for the viewer.
        """
        rows = []
        for wish in self.storage.get_wishes():
            if wish.child_id != child_id or wish.status == "redeemed":
                continue
            row: dict = {
                "id": wish.id,
                "name": wish.name,
                "target": wish.target,
                "status": wish.status,
            }
            if wish.saved:
                row["saved"] = wish.saved
            if wish.pledges:
                totals: dict[str, int] = {}
                for p in wish.pledges:
                    totals[p.name] = totals.get(p.name, 0) + p.points
                row["pledged"] = wish.pledged
                row["pledges"] = [
                    {"name": n, "points": pts}
                    for n, pts in sorted(totals.items(), key=lambda kv: kv[1], reverse=True)[:_SENSOR_PLEDGERS]
                ]
            # Parent match: the promise while it is open, then what was paid.
            # Nothing at all on a wish without one.
            if wish.match_paid:
                row["matched"] = wish.match_paid
            elif wish.has_match and wish.status in OPEN_STATUSES:
                row["match"] = {"at": wish.match_mark, "points": wish.match_points}
            if wish.link:
                row["link"] = wish.link
            if wish.image_url:
                row["image_url"] = wish.image_url
            if wish.status == "declined" and wish.decline_reason:
                row["decline_reason"] = wish.decline_reason
            rows.append(row)
        return rows
