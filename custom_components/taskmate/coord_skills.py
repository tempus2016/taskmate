"""Skill tracks, a mixin for TaskMateCoordinator.

A family can make up to ``MAX_SKILLS`` skills (Kitchen, Laundry, Pets...). A
chore belongs to at most one skill, chosen in the chore editor. Every approved
completion of a chore on a skill counts one towards that skill for the child
who did it, and the count decides the level against fixed steps
(``SKILL_LEVEL_STEPS``: 5, 15, 30, 60 and 100 completions reach levels 1 to 5).

A chore can also ask for a level of its own skill ("Needs level 2"). Until the
child has reached it the chore is unavailable to them, the same way a chore
waiting on a prerequisite is.

It is progress only: no points are attached to a level.

The rules, in one place:

* Only approved completions count, and each one counts once, however many
  units or minutes it was for. Bonus sub-tasks, bounties and a parent's
  "done for everyone" tick (no child did it) never count.
* An approval taken back (rejected, or undone) takes its count back off the
  skill it was counted on, which is stamped on the completion. The level is
  always worked out from the count, so it can drop again.
* A chore moved to another skill keeps what it already earned on the old one;
  later approvals count on the new one. Deleting a chore changes no counts.
* Deleting a skill removes everyone's progress on it and takes every chore
  off it, so nothing is left locked behind a skill that is gone.
* A parent can set a child's level by hand. That puts the count at the first
  completion of that level, and counting carries on from there.
* Nothing is counted from history made before a chore was put on a skill.
* Adult profiles earn levels like anyone else.

Storage: ``skills`` and ``skill_progress``, both absent until a skill is made.
"""

from __future__ import annotations

import logging

from .errors import TaskMateError
from .models import MAX_SKILLS, SKILL_ICON_MAX, SKILL_LEVEL_STEPS, SKILL_NAME_MAX, clean_label, generate_id

_LOGGER = logging.getLogger(__name__)

DEFAULT_SKILL_ICON = "mdi:star-four-points"
SKILL_ID_LENGTH = 8


def skill_level_for(count: int) -> int:
    """The level a count of approved completions has reached (0 to 5)."""
    return sum(1 for step in SKILL_LEVEL_STEPS if count >= step)


class SkillsMixin:
    """Skills, each child's progress on them, and chores locked behind a level."""

    # ── reading ──────────────────────────────────────────────────────────

    def skills(self) -> list[dict]:
        """Every skill, in the order they were made: ``[{id, name, icon}]``."""
        return self.storage.get_skills()

    def get_skill(self, skill_id: str) -> dict | None:
        if not skill_id:
            return None
        return next((s for s in self.storage.get_skills() if s["id"] == skill_id), None)

    def chore_skill_id(self, chore) -> str:
        """The skill a chore is on, or "" (also when that skill has been deleted)."""
        skill_id = getattr(chore, "skill_id", "") or ""
        return skill_id if skill_id and self.get_skill(skill_id) else ""

    def skill_level(self, child_id: str, skill_id: str) -> int:
        return skill_level_for(self.storage.get_skill_count(child_id, skill_id))

    def skill_locked(self, chore, child_id: str) -> bool:
        """True while ``chore`` asks for a level of its skill this child hasn't reached."""
        needs = int(getattr(chore, "skill_level", 0) or 0)
        if needs <= 0:
            return False
        skill_id = self.chore_skill_id(chore)
        if not skill_id:
            return False
        return self.skill_level(child_id, skill_id) < needs

    def skill_counts_for_child(self, child_id: str) -> dict[str, int]:
        """``{skill_id: approved completions}`` for skills that still exist; zeroes left out."""
        counts = self.storage.get_skill_counts(child_id)
        if not counts:
            return {}
        known = {s["id"] for s in self.storage.get_skills()}
        return {skill_id: count for skill_id, count in counts.items() if skill_id in known}

    def skill_progress_state(self) -> dict[str, dict[str, int]]:
        """``{child_id: {skill_id: count}}`` for the panel; empty when nobody has any."""
        out = {}
        for child in self.storage.get_children():
            counts = self.skill_counts_for_child(child.id)
            if counts:
                out[child.id] = counts
        return out

    # ── hooks called from the chore paths ────────────────────────────────

    def normalise_chore_skill(self, chore) -> None:
        """Clean a chore's skill fields before it is saved.

        A skill that does not exist is dropped, and "Needs level" only means
        something on a chore that is on a skill.
        """
        skill_id = self.chore_skill_id(chore)
        chore.skill_id = skill_id
        try:
            level = int(getattr(chore, "skill_level", 0) or 0)
        except (TypeError, ValueError):
            level = 0
        chore.skill_level = max(0, min(len(SKILL_LEVEL_STEPS), level)) if skill_id else 0

    def skills_on_approved(self, completion) -> None:
        """An approved completion counts one towards its chore's skill."""
        if getattr(completion, "bonus_subtask_id", "") or getattr(completion, "bounty_id", ""):
            return
        if getattr(completion, "skill_id", ""):
            return  # already counted
        chore = self.get_chore(completion.chore_id)
        if chore is None:
            return
        skill_id = self.chore_skill_id(chore)
        # A parent's "done for everyone" tick has no child behind it.
        if not skill_id or self.get_child(completion.child_id) is None:
            return
        completion.skill_id = skill_id
        self.storage.update_completion(completion)
        self.storage.set_skill_count(
            completion.child_id, skill_id, self.storage.get_skill_count(completion.child_id, skill_id) + 1
        )

    def skills_on_reversed(self, completion) -> None:
        """An approval taken back (rejected or undone) no longer counts.

        The caller stores or deletes the completion afterwards.
        """
        skill_id = getattr(completion, "skill_id", "") or ""
        if not skill_id:
            return
        completion.skill_id = ""
        count = self.storage.get_skill_count(completion.child_id, skill_id)
        if count > 0:
            self.storage.set_skill_count(completion.child_id, skill_id, count - 1)

    # ── what a parent does ───────────────────────────────────────────────

    async def async_save_skill(self, name: str, icon: str = "", skill_id: str = "") -> dict:
        """Make a skill, or change the name and icon of one. Returns it."""
        name = clean_label(name, SKILL_NAME_MAX)
        if not name:
            raise TaskMateError("skill_name_required")
        icon = clean_label(icon, SKILL_ICON_MAX) or DEFAULT_SKILL_ICON
        skills = self.storage.get_skills()
        if skill_id:
            skill = next((s for s in skills if s["id"] == skill_id), None)
            if skill is None:
                raise TaskMateError("skill_not_found", skill_id=skill_id)
            skill["name"] = name
            skill["icon"] = icon
        else:
            if len(skills) >= MAX_SKILLS:
                raise TaskMateError("skill_limit_reached", max=MAX_SKILLS)
            # A short id: each child's counts are keyed by it on the overview sensor.
            skill = {"id": generate_id()[:SKILL_ID_LENGTH], "name": name, "icon": icon}
            skills.append(skill)
        self.storage.set_skills(skills)
        await self.storage.async_save()
        await self.async_refresh()
        return skill

    async def async_delete_skill(self, skill_id: str) -> int:
        """Delete a skill. Returns how many chores were taken off it."""
        skills = self.storage.get_skills()
        if not any(s["id"] == skill_id for s in skills):
            raise TaskMateError("skill_not_found", skill_id=skill_id)
        self.storage.set_skills([s for s in skills if s["id"] != skill_id])
        self.storage.remove_skill_progress_for_skill(skill_id)
        cleared = 0
        for chore in self.storage.get_chores():
            if getattr(chore, "skill_id", "") == skill_id:
                chore.skill_id = ""
                chore.skill_level = 0
                self.storage.update_chore(chore)
                cleared += 1
        await self.storage.async_save()
        await self.async_refresh()
        return cleared

    async def async_set_skill_level(self, child_id: str, skill_id: str, level: int) -> int:
        """Set a child's level in a skill by hand. Returns their new count.

        The count goes to the first completion of that level (0 for level 0).
        Setting the level the child already has changes nothing, so the
        completions they have made towards the next one are kept.
        """
        if not self.get_child(child_id):
            raise TaskMateError("child_not_found", child_id=child_id)
        if not self.get_skill(skill_id):
            raise TaskMateError("skill_not_found", skill_id=skill_id)
        level = max(0, min(len(SKILL_LEVEL_STEPS), int(level)))
        count = self.storage.get_skill_count(child_id, skill_id)
        if skill_level_for(count) == level:
            return count
        count = SKILL_LEVEL_STEPS[level - 1] if level else 0
        self.storage.set_skill_count(child_id, skill_id, count)
        await self.storage.async_save()
        await self.async_refresh()
        return count
