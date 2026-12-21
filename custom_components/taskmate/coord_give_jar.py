"""Give jar (optional): a third place for points, beside spending and saving.

A parent switches the jar on and lists the family's causes (a dog shelter, a
tree-planting fund). A child moves points from their balance into a cause;
the family can match each gift by one fixed percentage. A parent sees each
cause's total and, once the real donation is made, marks it as donated:
that resets the cause's total and keeps a line in the donations log.

The rules:

* Given points leave the child's balance for good. The child cannot take
  them back. A parent can undo a gift from the activity log
  (``undo_transaction``) until the cause it went to is marked as donated.
* Matched points are added to the cause only. They never pass through the
  child's balance, earned total or career score.
* A gift is not spending: it is no reward claim, so it stays out of the
  spending cap and out of the economy report's "spent" column. Giving earns
  nothing either: no points, XP or badges change.
* Points promised to a reward or pet item that is waiting for a parent are
  not free to give, the same as for raffle tickets.

Storage: the ``give_jar`` section, ``{"causes": [...], "donations": [...],
"lifetime": int}``. It is absent until the first cause is added, so an
install that never uses the jar stores and publishes nothing new.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.util import dt as dt_util

from .errors import TaskMateError
from .models import PointsTransaction, generate_id, parse_datetime

_LOGGER = logging.getLogger(__name__)

GIVE_CAUSE_NAME_MAX = 60
GIVE_CAUSE_ICON_MAX = 60
GIVE_CAUSES_MAX = 12
GIVE_MATCH_MAX = 200
GIVE_POINTS_MAX = 10000
GIVE_TARGET_MAX = 1_000_000
GIVE_DONATIONS_KEEP = 50
GIVE_DEFAULT_ICON = "mdi:hand-heart"
# The start of every give-jar row in the points log. Undo recognises it.
GIVE_REASON_PREFIX = "Give jar: "
_SECTION = "give_jar"


def give_match_for(points: int, percent: int) -> int:
    """What the family adds to a gift of ``points``, rounded down."""
    return max(0, int(points) * max(0, int(percent)) // 100)


class GiveJarMixin:
    """Causes, giving, matching and marking a cause as donated."""

    # ── settings ─────────────────────────────────────────────────────────

    def give_jar_enabled(self) -> bool:
        v = self.storage.get_setting("give_jar_enabled", False)
        return v is True or str(v).lower() == "true"

    def give_jar_match_percent(self) -> int:
        try:
            pct = int(float(self.storage.get_setting("give_jar_match_percent", 0) or 0))
        except (TypeError, ValueError):
            return 0
        return max(0, min(GIVE_MATCH_MAX, pct))

    # ── storage ──────────────────────────────────────────────────────────

    def _give_jar(self, *, create: bool = False) -> dict[str, Any]:
        """The stored jar. Read-only callers get a throwaway dict, so nothing is written."""
        section = self.storage.data.get(_SECTION)
        if not isinstance(section, dict):
            if not create:
                return {}
            section = self.storage.get_section(_SECTION, dict)
        return section

    def _give_causes(self) -> list[dict[str, Any]]:
        causes = self._give_jar().get("causes")
        return [c for c in causes if isinstance(c, dict)] if isinstance(causes, list) else []

    def get_give_cause(self, cause_id: str) -> dict[str, Any] | None:
        return next((c for c in self._give_causes() if c.get("id") == cause_id), None)

    @staticmethod
    def _give_cause_given(cause: dict[str, Any]) -> int:
        """Points the children have put in since the cause was last donated."""
        given = cause.get("given")
        return sum(max(0, int(v or 0)) for v in given.values()) if isinstance(given, dict) else 0

    def _give_cause_total(self, cause: dict[str, Any]) -> int:
        return self._give_cause_given(cause) + max(0, int(cause.get("matched", 0) or 0))

    # ── parent side ──────────────────────────────────────────────────────

    async def async_save_give_cause(
        self, cause_id: str | None = None, *, name: str, icon: str = "", target: int = 0
    ) -> dict[str, Any]:
        """Add a cause, or rename / re-icon / re-target an existing one."""
        name = str(name or "").strip()[:GIVE_CAUSE_NAME_MAX]
        if not name:
            raise TaskMateError("give_cause_name_required")
        icon = str(icon or "").strip()[:GIVE_CAUSE_ICON_MAX] or GIVE_DEFAULT_ICON
        target = max(0, min(GIVE_TARGET_MAX, int(target or 0)))
        if cause_id:
            cause = self.get_give_cause(cause_id)
            if cause is None:
                raise TaskMateError("give_cause_not_found")
        else:
            jar = self._give_jar(create=True)
            causes = jar.get("causes")
            if not isinstance(causes, list):
                causes = jar["causes"] = []
            if len(causes) >= GIVE_CAUSES_MAX:
                raise TaskMateError("give_cause_limit", max=GIVE_CAUSES_MAX)
            cause = {"id": generate_id(), "given": {}, "matched": 0, "created_at": dt_util.now().isoformat()}
            causes.append(cause)
        cause["name"] = name
        cause["icon"] = icon
        if target:
            cause["target"] = target
        else:
            cause.pop("target", None)
        await self.storage.async_save()
        await self.async_refresh()
        return cause

    async def async_remove_give_cause(self, cause_id: str) -> None:
        """Remove a cause. Refused while it holds points that are not yet donated."""
        cause = self.get_give_cause(cause_id)
        if cause is None:
            raise TaskMateError("give_cause_not_found")
        if self._give_cause_total(cause) > 0:
            raise TaskMateError("give_cause_has_points", name=cause.get("name", ""))
        jar = self._give_jar(create=True)
        jar["causes"] = [c for c in self._give_causes() if c.get("id") != cause_id]
        await self.storage.async_save()
        await self.async_refresh()

    async def async_mark_cause_donated(self, cause_id: str) -> dict[str, Any]:
        """The real donation was made: log the cause's total and start it again at zero."""
        cause = self.get_give_cause(cause_id)
        if cause is None:
            raise TaskMateError("give_cause_not_found")
        given = self._give_cause_given(cause)
        matched = max(0, int(cause.get("matched", 0) or 0))
        if given + matched <= 0:
            raise TaskMateError("give_nothing_to_donate", name=cause.get("name", ""))
        now = dt_util.now()
        entry = {
            "id": generate_id(),
            "cause_id": cause_id,
            "name": cause.get("name", ""),
            "icon": cause.get("icon", GIVE_DEFAULT_ICON),
            "points": given,
            "matched": matched,
            "at": now.isoformat(),
        }
        jar = self._give_jar(create=True)
        log = jar.get("donations")
        if not isinstance(log, list):
            log = jar["donations"] = []
        log.append(entry)
        del log[:-GIVE_DONATIONS_KEEP]
        cause["given"] = {}
        cause["matched"] = 0
        # Gifts made before this moment can no longer be undone.
        cause["donated_at"] = now.isoformat()
        self.hass.bus.async_fire(
            "taskmate_give_jar_donated",
            {
                "cause_id": cause_id,
                "cause_name": entry["name"],
                "points": given,
                "matched": matched,
                "total": given + matched,
                "timestamp": now.isoformat(),
            },
        )
        await self.storage.async_save()
        await self.async_refresh()
        return entry

    # ── child side ───────────────────────────────────────────────────────

    def _give_spendable(self, child) -> int:
        """The balance less what is already promised to a reward or pet item awaiting a parent."""
        if hasattr(self, "_pet_shop_spendable"):
            return self._pet_shop_spendable(child)
        return max(0, int(child.points or 0))

    async def async_give_points(self, child_id: str, cause_id: str, points: int) -> dict[str, int]:
        """Move ``points`` from a child's balance into a cause. Returns what was given and matched."""
        if not self.give_jar_enabled():
            raise TaskMateError("give_jar_off")
        child = self.get_child(child_id)
        if child is None:
            raise TaskMateError("child_not_found", child_id=child_id)
        cause = self.get_give_cause(cause_id)
        if cause is None:
            raise TaskMateError("give_cause_not_found")
        points = int(points)
        if points < 1:
            raise TaskMateError("give_amount_positive")
        if points > GIVE_POINTS_MAX:
            raise TaskMateError("give_amount_max", max=GIVE_POINTS_MAX)
        free = self._give_spendable(child)
        if free < points:
            raise TaskMateError("give_not_enough_points", child=child.name, points=free, give=points)
        matched = give_match_for(points, self.give_jar_match_percent())
        now = dt_util.now()
        name = cause.get("name", "")
        child.points -= points
        self.storage.update_child(child)
        self.storage.add_points_transaction(
            PointsTransaction(
                child_id=child_id,
                points=-points,
                reason=f"{GIVE_REASON_PREFIX}{name}",
                reason_key="give_jar",
                reason_params={"name": name, **({"matched": matched} if matched else {})},
                created_at=now,
                # The cause, so a parent's undo knows where the points went.
                link_id=cause_id,
            )
        )
        given = cause.get("given")
        if not isinstance(given, dict):
            given = cause["given"] = {}
        given[child_id] = max(0, int(given.get(child_id, 0) or 0)) + points
        cause["matched"] = max(0, int(cause.get("matched", 0) or 0)) + matched
        jar = self._give_jar(create=True)
        jar["lifetime"] = max(0, int(jar.get("lifetime", 0) or 0)) + points + matched
        self.hass.bus.async_fire(
            "taskmate_points_given",
            {
                "child_id": child_id,
                "child_name": child.name,
                "cause_id": cause_id,
                "cause_name": name,
                "points": points,
                "matched": matched,
                "timestamp": now.isoformat(),
            },
        )
        await self.storage.async_save()
        await self.async_refresh()
        return {"points": points, "matched": matched}

    async def _async_undo_give(self, target: PointsTransaction) -> None:
        """A parent's undo of one gift: points back to the child, gift and match off the cause.

        Refused once the cause has been marked as donated (or removed): the
        points have really gone, and handing them back would mint them.
        """
        child = self.get_child(target.child_id)
        if child is None:
            raise TaskMateError("child_not_found", child_id=target.child_id)
        points = abs(int(target.points or 0))
        cause = self.get_give_cause(getattr(target, "link_id", "") or "")
        given = cause.get("given") if cause else None
        held = max(0, int(given.get(child.id, 0) or 0)) if isinstance(given, dict) else 0
        donated_at = parse_datetime(cause.get("donated_at")) if cause else None
        if cause is None or held < points or (donated_at is not None and target.created_at <= donated_at):
            raise TaskMateError("give_undo_donated")
        matched = max(0, int((target.reason_params or {}).get("matched", 0) or 0))
        matched = min(matched, max(0, int(cause.get("matched", 0) or 0)))
        child.points += points
        self.storage.update_child(child)
        if held - points > 0:
            given[child.id] = held - points
        else:
            given.pop(child.id, None)
        cause["matched"] = max(0, int(cause.get("matched", 0) or 0)) - matched
        jar = self._give_jar(create=True)
        jar["lifetime"] = max(0, int(jar.get("lifetime", 0) or 0) - points - matched)
        self.storage.remove_points_transaction(target.id)
        await self.storage.async_save()
        await self.async_refresh()

    # ── what the cards and the panel read ────────────────────────────────

    def give_jar_state(self) -> dict[str, Any] | None:
        """The jar for the give-jar card, or ``None`` while it is switched off."""
        if not self.give_jar_enabled():
            return None
        known = {c.id for c in self.storage.get_children()}
        causes = []
        for cause in self._give_causes():
            given = cause.get("given") if isinstance(cause.get("given"), dict) else {}
            by = {cid: int(n) for cid, n in given.items() if cid in known and int(n or 0) > 0}
            matched = max(0, int(cause.get("matched", 0) or 0))
            row: dict[str, Any] = {
                "id": cause.get("id", ""),
                "name": cause.get("name", ""),
                "icon": cause.get("icon", GIVE_DEFAULT_ICON),
                "total": self._give_cause_total(cause),
            }
            if matched:
                row["matched"] = matched
            if by:
                row["by"] = by
            if cause.get("target"):
                row["target"] = int(cause["target"])
            causes.append(row)
        state: dict[str, Any] = {"causes": causes}
        if pct := self.give_jar_match_percent():
            state["match"] = pct
        if lifetime := max(0, int(self._give_jar().get("lifetime", 0) or 0)):
            state["given"] = lifetime
        return state

    def give_jar_admin_state(self) -> dict[str, Any]:
        """Every cause with its totals, and the donations log newest first, for the admin panel."""
        jar = self._give_jar()
        causes = []
        for cause in self._give_causes():
            given = cause.get("given") if isinstance(cause.get("given"), dict) else {}
            causes.append(
                {
                    "id": cause.get("id", ""),
                    "name": cause.get("name", ""),
                    "icon": cause.get("icon", GIVE_DEFAULT_ICON),
                    "target": int(cause.get("target", 0) or 0),
                    "given": self._give_cause_given(cause),
                    "matched": max(0, int(cause.get("matched", 0) or 0)),
                    "total": self._give_cause_total(cause),
                    "by": {cid: int(n) for cid, n in given.items() if int(n or 0) > 0},
                }
            )
        log = jar.get("donations")
        donations = [dict(d) for d in reversed(log)] if isinstance(log, list) else []
        return {"causes": causes, "donations": donations, "lifetime": max(0, int(jar.get("lifetime", 0) or 0))}
