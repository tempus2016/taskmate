"""Co-op boss week: the whole family fights one boss before a deadline.

A parent picks a boss (name, emoji), its health, a first and a last day, and
a prize: points for each child, a named treat, or both. While the boss is
there, the points of every approved chore come off its health. Beat it before
the deadline and everyone gets the prize once. If time runs out the boss
"escapes": no prize, and nothing is taken away.

How it counts
-------------
Like the family goal, the boss counts points *earned* since it started, so
spending never moves it. The family goal can lean on each child's
``total_points_earned``, but that total also rises for parent adjustments,
bonuses, badges and quest payouts, which must not hurt the boss. So the
damage is read from the completions instead: the ``points_awarded`` of every
approved completion whose approval falls inside the window. That makes it

* derived, not a second running total: undoing or rejecting an approval takes
  the completion's points away and the health comes back by itself;
* safe across a restart: nothing lives in memory, and a deadline that passed
  while Home Assistant was off is settled from the approval times;
* blind to everything that is not a chore: allowance payouts, gifts, loans,
  parent adjustments, interest, bonuses and other features' payouts (streak
  milestones, quests, challenges, the early-bird bonus) never count.

Boost windows, the weekend and birthday multipliers and teamwork shares are
already inside ``points_awarded``, so they count for exactly what the child
was paid: nothing is multiplied a second time here.

The window runs from local midnight at the start of the first day to local
midnight at the end of the last day. There is one boss at a time, kept in
``storage["boss"]`` (absent until a parent starts one). Once it is beaten or
has escaped, the result, the damage and the biggest hits are frozen in the
record: a later undo changes nothing, and the prize is paid exactly once.

Adult profiles (#1061) only count when the boss says so (``include_adults``),
the same choice the family goal offers; they then share the prize too. A
child added mid-week simply starts landing hits; a deleted child's
completions go with them, so their hits do too.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .errors import TaskMateError
from .models import PointsTransaction, generate_id

_LOGGER = logging.getLogger(__name__)

BOSS_KEY = "boss"
BOSS_NAME_MAX = 60
BOSS_EMOJI_MAX = 8
BOSS_PRIZE_TEXT_MAX = 120
BOSS_MAX_HEALTH = 1_000_000
BOSS_MAX_PRIZE_POINTS = 100_000
# Completion history is kept for at least 30 days, so a boss never outlives
# the completions it is counted from.
BOSS_MAX_DAYS = 28
# How far ahead a boss can be planned.
BOSS_MAX_DAYS_AHEAD = 366
BOSS_DEFAULT_EMOJI = "👾"
BOSS_HITS_SHOWN = 5
BOSS_PRIZE_REASON = "Boss beaten: "


def _parse_day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value or ""))
    except ValueError:
        return None


def _local_midnight(day: date, tzinfo) -> datetime:
    return datetime.combine(day, time.min, tzinfo=tzinfo)


class BossMixin:
    """The co-op boss: start, count, settle."""

    # ── storage ──────────────────────────────────────────────────────────

    def _boss(self) -> dict[str, Any] | None:
        boss = self.storage._data.get(BOSS_KEY)
        return boss if isinstance(boss, dict) and boss.get("id") else None

    @staticmethod
    def _boss_window(boss: dict[str, Any], now: datetime) -> tuple[datetime, datetime] | None:
        """(start, end) of the fight; ``end`` is the midnight after the last day."""
        first, last = _parse_day(boss.get("start")), _parse_day(boss.get("end"))
        if first is None or last is None or last < first:
            return None
        tzinfo = now.tzinfo
        try:
            return _local_midnight(first, tzinfo), _local_midnight(last + timedelta(days=1), tzinfo)
        except OverflowError:
            # A last day at the end of the calendar has no midnight after it;
            # such a boss can never be fought, so it counts as escaped.
            return None

    # ── counting ─────────────────────────────────────────────────────────

    def _boss_fighters(self, boss: dict[str, Any]) -> list[Any]:
        """The profiles whose chores hurt the boss, and who share the prize."""
        children = list(self.storage.get_children())
        if boss.get("include_adults"):
            return children
        return [c for c in children if not getattr(c, "is_adult", False)]

    def _boss_chore_name(self, completion) -> str:
        chore = self.get_chore(completion.chore_id)
        if chore is not None:
            return str(getattr(chore, "name", "") or "")
        bounty_id = getattr(completion, "bounty_id", "")
        if bounty_id:
            for bounty in self.storage._data.get("bounties", []) or []:
                if isinstance(bounty, dict) and bounty.get("id") == bounty_id:
                    return str(bounty.get("name", "") or "")
        return ""

    def _boss_tally(self, boss: dict[str, Any], now: datetime) -> tuple[int, list[dict[str, Any]]]:
        """(damage, biggest hits) from the approved completions inside the window."""
        window = self._boss_window(boss, now)
        if window is None:
            return 0, []
        start, end = window
        fighters = {c.id for c in self._boss_fighters(boss)}
        damage = 0
        hits: list[tuple[int, datetime, Any]] = []
        for completion in self.storage.get_completions():
            if not completion.approved or completion.child_id not in fighters:
                continue
            try:
                points = int(completion.points_awarded or 0)
            except (TypeError, ValueError):
                continue
            if points <= 0:
                continue
            # The points count when they were paid, as with the family goal.
            when = completion.approved_at or completion.completed_at
            try:
                when = dt_util.as_local(when)
                if not start <= when < end:
                    continue
            except (TypeError, ValueError, AttributeError):
                continue
            damage += points
            hits.append((points, when, completion))
        hits.sort(key=lambda h: (-h[0], -h[1].timestamp()))
        top = [
            {"child_id": c.child_id, "chore": self._boss_chore_name(c)[:BOSS_NAME_MAX], "points": points}
            for points, _when, c in hits[:BOSS_HITS_SHOWN]
        ]
        return damage, top

    def _boss_status(self, boss: dict[str, Any], damage: int, now: datetime) -> str:
        if boss.get("result") in ("won", "escaped"):
            return boss["result"]
        window = self._boss_window(boss, now)
        if window is None:
            return "escaped"
        start, end = window
        if now < start:
            return "upcoming"
        # Beaten in time wins even when the deadline has passed since (Home
        # Assistant was off at midnight): the damage only counts approvals
        # from inside the window.
        if damage >= int(boss.get("health", 0) or 0):
            return "won"
        return "active" if now < end else "escaped"

    # ── what the cards and panel see ─────────────────────────────────────

    def boss_state(self) -> dict[str, Any] | None:
        """The boss for the cards and the panel, or None when there is none."""
        boss = self._boss()
        if boss is None:
            return None
        now = dt_util.as_local(dt_util.now())
        if boss.get("result") in ("won", "escaped"):
            damage = int(boss.get("final_damage", 0) or 0)
            hits = [dict(h) for h in boss.get("final_hits", []) if isinstance(h, dict)]
        else:
            damage, hits = self._boss_tally(boss, now)
        health = max(1, int(boss.get("health", 0) or 0))
        window = self._boss_window(boss, now)
        out: dict[str, Any] = {
            "id": boss["id"],
            "name": boss.get("name", ""),
            "emoji": boss.get("emoji") or BOSS_DEFAULT_EMOJI,
            "status": self._boss_status(boss, damage, now),
            "health": health,
            "damage": min(damage, health),
            "remaining": max(0, health - damage),
            "start": boss.get("start", ""),
            "end": boss.get("end", ""),
            "starts_at": window[0].isoformat() if window else "",
            "ends_at": window[1].isoformat() if window else "",
            "hits": hits,
        }
        # Optional fields only when set, to keep the sensor attribute small.
        if int(boss.get("prize_points", 0) or 0) > 0:
            out["prize_points"] = int(boss["prize_points"])
        if boss.get("prize_text"):
            out["prize_text"] = boss["prize_text"]
        if boss.get("include_adults"):
            out["include_adults"] = True
        if boss.get("ended_at"):
            out["ended_at"] = boss["ended_at"]
        return out

    # ── start / edit / clear ─────────────────────────────────────────────

    def _boss_clean(self, data: dict[str, Any], existing: dict[str, Any] | None, now: datetime) -> dict[str, Any]:
        today = now.date()
        name = str(data.get("name", "") or "").strip()[:BOSS_NAME_MAX]
        if not name:
            raise TaskMateError("boss_name_required")
        emoji = str(data.get("emoji", "") or "").strip()[:BOSS_EMOJI_MAX] or BOSS_DEFAULT_EMOJI
        try:
            health = int(data.get("health", 0) or 0)
            prize_points = int(data.get("prize_points", 0) or 0)
        except (TypeError, ValueError):
            raise TaskMateError("boss_health_range", max=BOSS_MAX_HEALTH) from None
        if not 1 <= health <= BOSS_MAX_HEALTH:
            raise TaskMateError("boss_health_range", max=BOSS_MAX_HEALTH)
        prize_points = max(0, min(BOSS_MAX_PRIZE_POINTS, prize_points))

        first = _parse_day(data.get("start")) if data.get("start") else today
        # Once the fight is on its first day is history: moving it would
        # re-count (or drop) chores the family has already seen land.
        began = _parse_day(existing.get("start")) if existing is not None else None
        if began is not None and began <= today:
            first = began
        elif first is None or first < today:
            raise TaskMateError("boss_dates_invalid")
        elif (first - today).days > BOSS_MAX_DAYS_AHEAD:
            raise TaskMateError("boss_too_far_ahead")
        last = _parse_day(data.get("end"))
        if last is None or last < first or last < today:
            raise TaskMateError("boss_dates_invalid")
        if (last - first).days + 1 > BOSS_MAX_DAYS:
            raise TaskMateError("boss_too_long", days=BOSS_MAX_DAYS)
        return {
            "name": name,
            "emoji": emoji,
            "health": health,
            "start": first.isoformat(),
            "end": last.isoformat(),
            "prize_points": prize_points,
            "prize_text": str(data.get("prize_text", "") or "").strip()[:BOSS_PRIZE_TEXT_MAX],
            "include_adults": bool(data.get("include_adults", False)),
        }

    async def async_save_boss(self, data: dict[str, Any]) -> dict[str, Any]:
        """Start a boss, or change the one still being fought.

        One boss at a time: with a boss upcoming or active this edits it, and
        a finished one (beaten or escaped) is replaced by the new boss.
        """
        now = dt_util.as_local(dt_util.now())
        current = self._boss()
        open_boss = current if current is not None and not current.get("result") else None
        if open_boss is not None and not data.get("boss_id"):
            raise TaskMateError("boss_already_running", name=open_boss.get("name", ""))
        if data.get("boss_id"):
            if current is None or current["id"] != data["boss_id"]:
                raise TaskMateError("boss_not_found")
            if open_boss is None:
                raise TaskMateError("boss_finished")
        fields = self._boss_clean(data, open_boss, now)
        if open_boss is not None:
            open_boss.update(fields)
        else:
            self.storage._data[BOSS_KEY] = {"id": generate_id(), "created_at": now.isoformat(), **fields}
        await self.storage.async_save()
        # A lower health, or grown-ups switched in, can beat it on the spot.
        await self.async_check_boss(refresh=False)
        await self.async_refresh()
        return self.boss_state()

    async def async_clear_boss(self) -> None:
        """Take the boss away: call off a fight, or clear a finished one.

        Calling it off pays nothing and takes nothing away. A prize already
        paid for a beaten boss stays paid.
        """
        if self._boss() is None:
            raise TaskMateError("boss_not_found")
        self.storage._data.pop(BOSS_KEY, None)
        await self.storage.async_save()
        await self.async_refresh()

    # ── settling ─────────────────────────────────────────────────────────

    def _boss_pay_prize(self, boss: dict[str, Any], now: datetime) -> list[str]:
        """Pay the points prize once to everyone in the fight. Returns who was paid."""
        points = int(boss.get("prize_points", 0) or 0)
        already = set(boss.get("paid", []))
        paid: list[str] = []
        if points <= 0:
            return paid
        name = str(boss.get("name", "") or "")
        for child in self._boss_fighters(boss):
            if child.id in already:
                continue
            child.points += points
            child.total_points_earned += points
            child.career_score = child.total_points_earned - child.total_penalties_received
            self.storage.update_child(child)
            self.storage.append_career_score_snapshot(child.id, now.date().isoformat(), child.career_score)
            self.storage.add_points_transaction(
                PointsTransaction(
                    child_id=child.id,
                    points=points,
                    reason=f"{BOSS_PRIZE_REASON}{name}",
                    reason_key="boss_prize",
                    reason_params={"name": name},
                    created_at=now,
                )
            )
            paid.append(child.id)
        return paid

    async def async_check_boss(self, refresh: bool = True) -> None:
        """Settle the boss once it is beaten or its time is up (minutely check)."""
        boss = self._boss()
        now = dt_util.as_local(dt_util.now())
        if boss is None or boss.get("result"):
            self._boss_seen_status = boss.get("result") if boss else None
            return
        damage, hits = self._boss_tally(boss, now)
        status = self._boss_status(boss, damage, now)
        if status not in ("won", "escaped"):
            # Upcoming turns into active at midnight with no storage write, so
            # the cached sensor attributes need a nudge.
            if status != getattr(self, "_boss_seen_status", status):
                self.external_state_version = getattr(self, "external_state_version", 0) + 1
                self.async_update_listeners()
            self._boss_seen_status = status
            return
        self._boss_seen_status = status
        health = int(boss.get("health", 0) or 0)
        boss["result"] = status
        boss["ended_at"] = now.isoformat()
        boss["final_damage"] = damage
        boss["final_hits"] = hits
        event = {
            "boss_id": boss["id"],
            "name": boss.get("name", ""),
            "health": health,
            "damage": min(damage, health),
            "timestamp": now.isoformat(),
        }
        if status == "won":
            paid = self._boss_pay_prize(boss, now)
            boss["paid"] = [*boss.get("paid", []), *paid]
            event["prize_points"] = int(boss.get("prize_points", 0) or 0)
            event["prize_text"] = boss.get("prize_text", "")
            event["paid_child_ids"] = list(paid)
        else:
            event["remaining"] = max(0, health - damage)
        await self.storage.async_save()
        self.hass.bus.async_fire("taskmate_boss_defeated" if status == "won" else "taskmate_boss_escaped", event)
        _LOGGER.info("Boss '%s' %s (%d of %d damage)", boss.get("name", ""), status, damage, health)
        if refresh:
            await self.async_refresh()
