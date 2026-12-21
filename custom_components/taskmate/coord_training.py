"""Training mode for a new chore, a mixin for TaskMateCoordinator.

A chore with ``training_times`` set (N) treats each child's first N approved
goes as learning. While a child is still learning a chore:

* a parent always checks it: the chore's "no approval needed" setting, the
  auto-approve timeout and sibling checks are all ignored;
* a rejection costs nothing: it never raises a mandatory miss, and the day
  the child had a go never counts as a missed day for their streak or for
  the chore's own streak;
* an approval pays the chore's full points, as always.

After N approvals the chore behaves exactly as it is set up. A parent can
start a child's training again.

How many approvals each child has lives in ``storage["chore_training"]``,
only for chores with training on. Adults are never in training: a grown-up's
own completion never waits for approval.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta

from homeassistant.util import dt as dt_util

from .errors import TaskMateError
from .models import MAX_TRAINING_TIMES

_LOGGER = logging.getLogger(__name__)

# How long the days a child had a learning go are remembered. Longer than
# any gap the streak checks look back over.
TRAINING_TRY_KEEP_DAYS = 40


class TrainingMixin:
    """Per-child, per-chore training progress."""

    def training_times(self, chore) -> int:
        """How many approved goes the chore's training lasts; 0 = off."""
        try:
            times = int(getattr(chore, "training_times", 0) or 0)
        except (TypeError, ValueError):
            return 0
        return max(0, min(MAX_TRAINING_TIMES, times))

    def training_done(self, chore, child_id: str) -> int:
        """How many of the child's goes at ``chore`` were approved in training."""
        if not self.training_times(chore):
            return 0
        return self.storage.get_training(chore.id, child_id)["done"]

    def chore_in_training(self, chore, child) -> bool:
        """True while ``child`` is still learning ``chore``."""
        times = self.training_times(chore)
        if not times or child is None or getattr(child, "is_adult", False):
            return False
        return self.storage.get_training(chore.id, child.id)["done"] < times

    def chore_needs_approval(self, chore, child) -> bool:
        """The chore's own approval setting, or always while the child is learning it."""
        return bool(chore.requires_approval) or self.chore_in_training(chore, child)

    # ── hooks called from the completion paths ───────────────────────────

    def training_on_submitted(self, chore, child, completion) -> None:
        """Mark a completion made while learning, and remember the day."""
        if getattr(completion, "bonus_subtask_id", "") or not self.chore_in_training(chore, child):
            return
        completion.training = True
        day = dt_util.as_local(completion.completed_at).date()
        entry = self.storage.get_training(chore.id, child.id)
        floor = (dt_util.as_local(dt_util.now()).date() - timedelta(days=TRAINING_TRY_KEEP_DAYS)).isoformat()
        tries = sorted({d for d in entry["tries"] if d >= floor} | {day.isoformat()})
        self.storage.set_training(chore.id, child.id, entry["done"], tries)

    def training_on_approved(self, completion) -> None:
        """An approved learning go counts towards the chore's training total."""
        if not getattr(completion, "training", False) or getattr(completion, "bonus_subtask_id", ""):
            return
        chore = self.get_chore(completion.chore_id)
        if chore is None or not self.training_times(chore):
            return
        entry = self.storage.get_training(chore.id, completion.child_id)
        self.storage.set_training(chore.id, completion.child_id, entry["done"] + 1, entry["tries"])

    def training_on_reversed(self, completion) -> None:
        """An approval taken back (rejected or undone) no longer counts."""
        if not getattr(completion, "training", False) or getattr(completion, "bonus_subtask_id", ""):
            return
        chore = self.get_chore(completion.chore_id)
        if chore is None or not self.training_times(chore):
            return
        entry = self.storage.get_training(chore.id, completion.child_id)
        if entry["done"] > 0:
            self.storage.set_training(chore.id, completion.child_id, entry["done"] - 1, entry["tries"])

    def training_on_withdrawn(self, completion) -> None:
        """The child undid their own go: that day was not a learning try after all."""
        if not getattr(completion, "training", False):
            return
        day = dt_util.as_local(completion.completed_at).date()
        for other in self.storage.get_completions():
            if (
                other.id != completion.id
                and other.chore_id == completion.chore_id
                and other.child_id == completion.child_id
                and getattr(other, "training", False)
                and dt_util.as_local(other.completed_at).date() == day
            ):
                return
        entry = self.storage.get_training(completion.chore_id, completion.child_id)
        tries = [d for d in entry["tries"] if d != day.isoformat()]
        if len(tries) != len(entry["tries"]):
            self.storage.set_training(completion.chore_id, completion.child_id, entry["done"], tries)

    def training_on_chore_updated(self, chore) -> None:
        """Training switched off: the counts go, so switching it on again starts fresh.

        The days already tried stay, so a streak they protected is not
        broken by the edit.
        """
        if self.training_times(chore):
            return
        for child_id in self.storage.get_training_children(chore.id):
            entry = self.storage.get_training(chore.id, child_id)
            if entry["done"]:
                self.storage.set_training(chore.id, child_id, 0, entry["tries"])

    # ── streak protection ────────────────────────────────────────────────

    def is_training_try_day(self, child_id: str, day: date, chore_id: str = "") -> bool:
        """True when the child had a learning go on ``day`` (at ``chore_id``, or at any chore)."""
        chore_ids = [chore_id] if chore_id else self.storage.get_training_chores()
        if not chore_ids:
            return False
        iso = day.isoformat()
        return any(iso in self.storage.get_training(cid, child_id)["tries"] for cid in chore_ids)

    # ── what the cards and the panel read ────────────────────────────────

    def training_state(self, chore, children) -> dict | None:
        """``{"times": N, "done": {child_id: approved}}`` for the children still learning.

        None when training is off or everyone has finished, so only a chore
        somebody is still learning carries anything on the chores sensor.
        """
        times = self.training_times(chore)
        if not times:
            return None
        assigned = getattr(chore, "assigned_to", None) or []
        done = {
            child.id: self.storage.get_training(chore.id, child.id)["done"]
            for child in children
            if (not assigned or child.id in assigned) and self.chore_in_training(chore, child)
        }
        if not done:
            return None
        return {"times": times, "done": done}

    def training_progress(self, chore_id: str) -> dict[str, int]:
        """``{child_id: approved}`` for the panel's chore editor; empty when none."""
        out = {}
        for child_id in self.storage.get_training_children(chore_id):
            done = self.storage.get_training(chore_id, child_id)["done"]
            if done:
                out[child_id] = done
        return out

    async def async_restart_training(self, chore_id: str, child_id: str = "") -> int:
        """Start training again for one child, or for everyone when ``child_id`` is empty.

        Returns how many children were set back to the start.
        """
        chore = self.get_chore(chore_id)
        if not chore:
            raise TaskMateError("chore_not_found", chore_id=chore_id)
        if child_id and not self.get_child(child_id):
            raise TaskMateError("child_not_found", child_id=child_id)
        if not self.training_times(chore):
            raise TaskMateError("chore_training_off", name=chore.name)
        targets = [child_id] if child_id else self.storage.get_training_children(chore.id)
        count = 0
        for cid in targets:
            entry = self.storage.get_training(chore.id, cid)
            if entry["done"]:
                self.storage.set_training(chore.id, cid, 0, entry["tries"])
                count += 1
        if count:
            await self.storage.async_save()
            await self.async_refresh()
        return count
