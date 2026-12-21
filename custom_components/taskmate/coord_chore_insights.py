"""Per-chore streaks, the completion heatmap, the tomorrow preview and the
Needs attention report.

The first three are read-only views over data TaskMate already keeps:

* **Per-chore streaks** — for each child and chore, how many of the chore's
  due days in a row the child did it. Only days the chore is scheduled count,
  so a Monday/Wednesday/Friday chore isn't broken on Tuesday. Holidays, sick
  days and a birthday day off neither count nor break it, and today only
  counts once it's done. On a turn-taking chore a day a sibling did it is
  skipped rather than breaking the streak.
* **Completion heatmap** — chores done per child per day, for the last few
  weeks, for the Insights calendar and the heatmap card.
* **Tomorrow preview** — the chores due for a child tomorrow, worked out with
  the same scheduling rules as today's list, so the card never has to
  reimplement recurrence.

**Needs attention** lists the chores that are not working over the last 30
days: due five times or more and never done, missed more than 80% of the time,
or sent back more than half the time. It is worked out when the panel asks for
it and is never put on a sensor. Rejecting a chore deletes the completion, so
a small log of rejections (chore, child, day, reason) is kept for the window;
it is the only thing the report adds to storage besides the day each chore
was added and the chores a parent chose to ignore.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

# Streaks shorter than this aren't worth a tag (and stay off the sensor).
CHORE_STREAK_MIN = 2
# How far back a per-chore streak is followed.
CHORE_STREAK_LOOKBACK = 366
# The heatmap the sensor carries: six weeks, ending today.
HEATMAP_DAYS = 42
HEATMAP_MAX_DAYS = 120

# Needs attention: the window, and what gets a chore listed.
ATTENTION_DAYS = 30
# "Never done" and "missed" are only judged once a chore came up this often.
ATTENTION_MIN_DUE = 5
ATTENTION_MISSED_OVER = 0.8
ATTENTION_REJECTED_OVER = 0.5
# One rejection out of one go is not a pattern: wait for a few goes.
ATTENTION_MIN_ATTEMPTS = 3
# How long "Ignore" keeps a chore off the report.
ATTENTION_IGNORE_DAYS = 30
# The rejection log is pruned to the window; this caps a runaway install.
ATTENTION_LOG_MAX = 1000


def _local_day(when) -> date | None:
    try:
        return dt_util.as_local(when).date()
    except (TypeError, ValueError, AttributeError):
        return None


class ChoreInsightsMixin:
    """Per-chore streaks, the completion heatmap and tomorrow's chores."""

    # ── per-chore streaks ────────────────────────────────────────────────

    def chore_streaks(self, children, chores, completions, today: date | None = None) -> dict[str, dict[str, int]]:
        """``{child_id: {chore_id: days}}`` for every streak of at least two."""
        today = today or dt_util.as_local(dt_util.now()).date()
        floor = today - timedelta(days=CHORE_STREAK_LOOKBACK)
        mine: dict[tuple[str, str], set[date]] = {}
        anyone: dict[str, set[date]] = {}
        for comp in completions:
            if getattr(comp, "bonus_subtask_id", ""):
                continue
            day = _local_day(comp.completed_at)
            if day is None or not floor <= day <= today:
                continue
            anyone.setdefault(comp.chore_id, set()).add(day)
            mine.setdefault((comp.child_id, comp.chore_id), set()).add(day)
        out: dict[str, dict[str, int]] = {}
        for child in children:
            streaks = {}
            for chore in chores:
                days = mine.get((child.id, chore.id))
                if not days or len(days) < CHORE_STREAK_MIN:
                    continue
                n = self._chore_streak(child, chore, days, anyone.get(chore.id, set()), today, floor)
                if n >= CHORE_STREAK_MIN:
                    streaks[chore.id] = n
            if streaks:
                out[child.id] = streaks
        return out

    def _chore_streak(self, child, chore, days: set[date], anyone: set[date], today: date, floor: date) -> int:
        """Consecutive due days, newest first, on which ``child`` did ``chore``."""
        if not getattr(chore, "enabled", True) or child.id in (getattr(chore, "disabled_for", None) or []):
            return 0
        if int(getattr(chore, "weekly_target", 0) or 0) > 0:
            return 0  # owed by Sunday, not on any one day
        assigned = getattr(chore, "assigned_to", None) or []
        if assigned and child.id not in assigned:
            return 0
        rotating = getattr(chore, "assignment_mode", "everyone") not in ("", "everyone")
        mandatory = getattr(chore, "mandatory", False)
        streak = 0
        day = today
        while day >= floor:
            if self._is_chore_scheduled_for_date(chore, day):
                if day in days:
                    streak += 1
                elif day == today or (rotating and day in anyone):
                    pass  # still time today / a sibling's turn
                elif self.is_training_try_day(child.id, day, chore.id):
                    pass  # had a go while still learning it (training mode)
                elif not self._chore_streak_excused(child, day, mandatory):
                    break
            day -= timedelta(days=1)
        return streak

    def _chore_streak_excused(self, child, day: date, mandatory: bool) -> bool:
        """A holiday, a sick or scheduled away day, or a birthday day off never breaks a streak."""
        if self.is_vacation_day(day) or self.is_child_day_off(child.id, day):
            return True
        return not mandatory and self.is_birthday_day_off(child, day)

    # ── completion heatmap ───────────────────────────────────────────────

    def completion_heatmap(
        self, completions, days: int = HEATMAP_DAYS, today: date | None = None
    ) -> dict[str, list[int]]:
        """``{child_id: [count, ...]}`` per day, oldest first, ending today.

        Counts every chore a child did (approved or waiting), not bonus
        sub-tasks. Children with nothing in the window are left out.
        """
        days = max(1, min(int(days or HEATMAP_DAYS), HEATMAP_MAX_DAYS))
        today = today or dt_util.as_local(dt_util.now()).date()
        start = today - timedelta(days=days - 1)
        out: dict[str, list[int]] = {}
        for comp in completions:
            if getattr(comp, "bonus_subtask_id", "") or comp.child_id == "__parent__":
                continue
            day = _local_day(comp.completed_at)
            if day is None or not start <= day <= today:
                continue
            out.setdefault(comp.child_id, [0] * days)[(day - start).days] += 1
        return out

    def heatmap_report(self, days: int = HEATMAP_DAYS) -> dict[str, Any]:
        """The Insights calendar: every child's daily counts, oldest first."""
        days = max(7, min(int(days or HEATMAP_DAYS), HEATMAP_MAX_DAYS))
        today = dt_util.as_local(dt_util.now()).date()
        counts = self.completion_heatmap(self.storage.get_completions(), days, today)
        rows = []
        for child in self.storage.get_children():
            series = counts.get(child.id) or [0] * days
            rows.append(
                {
                    "id": child.id,
                    "name": child.name,
                    "counts": series,
                    "total": sum(series),
                    "active_days": sum(1 for n in series if n),
                    "best": max(series),
                }
            )
        start = today - timedelta(days=days - 1)
        return {"days": days, "start": start.isoformat(), "end": today.isoformat(), "children": rows}

    # ── tomorrow preview ─────────────────────────────────────────────────

    def chores_due_on(self, child_id: str, day: date) -> list[str]:
        """Chore ids the child can do on ``day``, in the chores' own order.

        Includes weekly-target chores whose quota for that week is still open (#1266).
        """
        due = self._due_chore_ids_for_child(child_id, day, include_rotation=True, include_weekly_target=True)
        return [c.id for c in self.storage.get_chores() if c.id in due]

    def tomorrow_chore_ids(self, child_id: str) -> list[str]:
        """What's due for the child tomorrow (empty on a holiday, sick day or away day)."""
        tomorrow = dt_util.as_local(dt_util.now()).date() + timedelta(days=1)
        if self.is_vacation_day(tomorrow) or self.is_child_day_off(child_id, tomorrow):
            return []
        return self.chores_due_on(child_id, tomorrow)

    # ── Needs attention ──────────────────────────────────────────────────

    def note_chore_rejected(self, chore_id: str, child_id: str, reason: str = "") -> None:
        """Remember that a parent sent a chore back (the completion itself is deleted).

        Kept for the report's window only. The caller saves storage.
        """
        if not chore_id:
            return
        today = dt_util.as_local(dt_util.now()).date()
        floor = (today - timedelta(days=ATTENTION_DAYS)).isoformat()
        rows = [r for r in self.storage.get_attention_rejections() if str(r.get("d", "")) >= floor]
        row = {"c": chore_id, "k": child_id, "d": today.isoformat()}
        if reason:
            row["r"] = reason
        rows.append(row)
        self.storage.set_attention_rejections(rows[-ATTENTION_LOG_MAX:])

    def needs_attention_report(self) -> dict[str, Any]:
        """Chores that are not working over the last 30 days. Writes nothing.

        Today only counts once a chore is done on it: a chore still open this
        morning has not been missed. Holidays are left out, and on a chore
        every child owes, so are each child's sick days and birthday day off.
        A chore added part-way through the window is judged from that day.
        """
        today = dt_util.as_local(dt_util.now()).date()
        start = today - timedelta(days=ATTENTION_DAYS - 1)
        today_iso = today.isoformat()
        children = self.storage.get_children()
        chores = self.storage.get_chores()
        added = self.storage.get_attention_added()
        ignored = {k: v for k, v in self.storage.get_attention_ignored().items() if str(v) > today_iso}

        done: dict[str, set[tuple[str, date]]] = {}
        attempts: dict[str, int] = {}
        for comp in self.storage.get_completions():
            if getattr(comp, "bonus_subtask_id", ""):
                continue
            day = _local_day(comp.completed_at)
            if day is None or not start <= day <= today:
                continue
            done.setdefault(comp.chore_id, set()).add((comp.child_id, day))
            attempts[comp.chore_id] = attempts.get(comp.chore_id, 0) + 1

        rejected: dict[str, int] = {}
        reasons: dict[str, Counter] = {}
        start_iso = start.isoformat()
        for row in self.storage.get_attention_rejections():
            if not start_iso <= str(row.get("d", "")) <= today_iso:
                continue
            chore_id = str(row.get("c", ""))
            rejected[chore_id] = rejected.get(chore_id, 0) + 1
            if row.get("r"):
                reasons.setdefault(chore_id, Counter())[str(row["r"])] += 1

        rows = []
        hidden = []
        for chore in chores:
            if not getattr(chore, "enabled", True):
                continue  # already paused
            if chore.id in ignored:
                hidden.append({"id": chore.id, "name": chore.name, "until": ignored[chore.id]})
                continue
            first = start
            try:
                first = max(start, date.fromisoformat(added.get(chore.id, "")))
            except (TypeError, ValueError):
                pass  # a chore from before this report: it has always been there
            owners = self._attention_owners(chore, children)
            due = self._attention_due(chore, owners, first, today)
            pairs = {p for p in done.get(chore.id, ()) if p[1] >= first}
            everyone = getattr(chore, "assignment_mode", "everyone") in ("", "everyone")
            did = min(due, len(pairs) if everyone else len({day for _, day in pairs}))
            sent_back = rejected.get(chore.id, 0)
            goes = attempts.get(chore.id, 0) + sent_back

            flags = []
            judged = due >= ATTENTION_MIN_DUE
            if judged and did == 0 and sent_back == 0:
                flags.append("never")
            elif judged and (due - did) / due > ATTENTION_MISSED_OVER:
                flags.append("missed")
            if goes >= ATTENTION_MIN_ATTEMPTS and sent_back / goes > ATTENTION_REJECTED_OVER:
                flags.append("rejected")
            if not flags:
                continue
            top = reasons.get(chore.id)
            rows.append(
                {
                    "id": chore.id,
                    "name": chore.name,
                    "icon": getattr(chore, "icon", "") or "",
                    "flags": flags,
                    "due": due,
                    "done": did,
                    "missed_percent": round((due - did) / due * 100) if due else 0,
                    "rejected": sent_back,
                    "attempts": goes,
                    "rejected_percent": round(sent_back / goes * 100) if goes else 0,
                    "top_reason": top.most_common(1)[0][0] if top else "",
                    "children": [c.name for c in owners],
                }
            )

        order = {"never": 0, "missed": 1, "rejected": 2}
        rows.sort(key=lambda r: (order[r["flags"][0]], -r["missed_percent"], -r["rejected_percent"], r["name"]))
        hidden.sort(key=lambda r: r["name"])
        return {
            "days": ATTENTION_DAYS,
            "start": start_iso,
            "end": today_iso,
            "generated_at": dt_util.now().isoformat(),
            "min_due": ATTENTION_MIN_DUE,
            "ignore_days": ATTENTION_IGNORE_DAYS,
            "chores": rows,
            "ignored": hidden,
        }

    @staticmethod
    def _attention_owners(chore, children) -> list:
        """The children a chore is for: the assigned ones, or everyone."""
        assigned = getattr(chore, "assigned_to", None) or []
        off = getattr(chore, "disabled_for", None) or []
        return [c for c in children if (not assigned or c.id in assigned) and c.id not in off]

    def _attention_due(self, chore, owners, first: date, today: date) -> int:
        """How many times the chore came up from ``first`` to yesterday.

        A chore every child does comes up once per child per due day; a
        turn-taking or first-come chore comes up once a day. A weekly-target
        chore is owed by Sunday, not on any one day, so it is never counted
        here and can only be listed for being sent back.
        """
        if int(getattr(chore, "weekly_target", 0) or 0) > 0:
            return 0
        everyone = getattr(chore, "assignment_mode", "everyone") in ("", "everyone")
        mandatory = getattr(chore, "mandatory", False)
        due = 0
        day = first
        while day < today:
            if self._is_chore_scheduled_for_date(chore, day) and not self.is_vacation_day(day):
                if everyone:
                    due += sum(1 for c in owners if not self._chore_streak_excused(c, day, mandatory))
                else:
                    due += 1
            day += timedelta(days=1)
        return due

    async def async_ignore_needs_attention(self, chore_id: str, ignore: bool = True) -> dict[str, str]:
        """Hide a chore from the report for 30 days, or bring it back."""
        today = dt_util.as_local(dt_util.now()).date()
        known = {c.id for c in self.storage.get_chores()}
        ignored = {
            k: v for k, v in self.storage.get_attention_ignored().items() if k in known and str(v) > today.isoformat()
        }
        if ignore:
            ignored[chore_id] = (today + timedelta(days=ATTENTION_IGNORE_DAYS)).isoformat()
        else:
            ignored.pop(chore_id, None)
        self.storage.set_attention_ignored(ignored)
        await self.storage.async_save()
        return ignored
