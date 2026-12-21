"""Parent-facing insight reports (#679).

Reports answer questions the raw data doesn't: *am I dumping everything on the
eldest?* They are computed on demand rather than stored — they are derived
views over completions, and a stale cached report is worse than a slow one.

Fairness is the first; the shared window/aggregation helpers here are meant to
carry the friction and projection reports too.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .const import recurrence_period_days
from .coord_school_terms import chore_term_mode, term_hidden

_LOGGER = logging.getLogger(__name__)

DEFAULT_WINDOW_DAYS = 7
FRICTION_WINDOW_DAYS = 30
PROJECTION_DAYS = 7
MAX_PROJECTION_DAYS = 28
MAX_WINDOW_DAYS = 90

# A child's share of the family workload may sit this many percentage points
# either side of an even split before it's called out. Wide enough that normal
# week-to-week variation doesn't trigger it; narrow enough to catch a genuine
# imbalance. With two children an even split is 50%, so this flags at 65/35.
FAIR_SHARE_TOLERANCE = 15.0

# A chore completed on fewer than this fraction of the days it came up is
# "struggling"; below the dead threshold it is barely happening at all.
FRICTION_STRUGGLING_RATE = 0.6
FRICTION_DEAD_RATE = 0.2

# Economy (points inflation): eight 7-day weeks, the latest ending today. The
# warning compares the last four weeks: earning at least ECONOMY_RATIO times
# what was spent on rewards means balances are piling up, so rewards have got
# cheap. ECONOMY_MIN_EARNED keeps a quiet month or a new install from tripping it.
ECONOMY_WEEKS = 8
ECONOMY_RECENT_WEEKS = 4
ECONOMY_RATIO = 1.5
ECONOMY_MIN_EARNED = 50
ECONOMY_CANDIDATES = 3

# Simulator (what-if): weekly income is the week-ahead projection's scheduled
# points times how often the child really did chores over the history window.
# With nothing to measure, SIMULATOR_DEFAULT_RATE percent is assumed. A reward
# that takes longer than SIMULATOR_SLOW_WEEKS is flagged slow, one that takes
# less than SIMULATOR_QUICK_DAYS is flagged quick.
SIMULATOR_HISTORY_DAYS = 30
SIMULATOR_DEFAULT_RATE = 80
SIMULATOR_SLOW_WEEKS = 12
SIMULATOR_QUICK_DAYS = 2
# Load balancer (Fairness suggestions): the week ahead in estimated minutes.
# A child's fair share is weighted by stage, so a five-year-old isn't measured
# against a teenager's load; a child with no stage set (and a grown-up) counts
# as a full share. A child more than LOAD_GAP_FLAG percent off their own fair
# share is flagged, and up to LOAD_MAX_SUGGESTIONS single-chore moves offered.
LOAD_WINDOW_DAYS = 7
LOAD_GAP_FLAG = 20.0
LOAD_MAX_SUGGESTIONS = 3
LOAD_STAGE_WEIGHTS = {"3_5": 0.4, "6_8": 0.6, "9_12": 0.8, "13_plus": 1.0}
_GUEST_ARCHIVED = "__guest_archived__"


def _load_gaps(minutes: dict[str, float], weights: dict[str, float]) -> tuple[dict[str, float], dict[str, float]]:
    """({child: fair minutes}, {child: percent over (+) or under (-) that share})."""
    total = sum(minutes.values())
    weight_sum = sum(weights.values())
    fair = {cid: (total * w / weight_sum if weight_sum else 0.0) for cid, w in weights.items()}
    gaps = {cid: ((minutes[cid] - fair[cid]) / fair[cid] * 100 if fair[cid] else 0.0) for cid in weights}
    return fair, gaps


class ReportsMixin:
    """Mixin providing on-demand parent insight reports."""

    def _report_window(self, days: int | None) -> tuple[date, date, int]:
        """Clamp the requested window and return (start, end, days) inclusive."""
        # `None` means "unspecified"; any supplied value is clamped. Using
        # truthiness here would silently turn a supplied 0 into the default
        # rather than the 1-day window the caller half-asked for.
        if days is None:
            span = DEFAULT_WINDOW_DAYS
        else:
            try:
                span = int(days)
            except (TypeError, ValueError):
                span = DEFAULT_WINDOW_DAYS
        span = max(1, min(span, MAX_WINDOW_DAYS))
        end = dt_util.as_local(dt_util.now()).date()
        return end - timedelta(days=span - 1), end, span

    def _completions_in_window(self, start: date, end: date) -> list:
        """Approved, non-bonus completions inside the window.

        Bonus sub-tasks are excluded: they're extra credit attached to a chore
        that's already counted, so including them would double-count the effort.
        Pending completions are excluded too — unapproved work isn't yet work
        the parent has agreed happened.
        """
        out = []
        for comp in self.storage.get_completions():
            if not getattr(comp, "approved", False):
                continue
            if getattr(comp, "bonus_subtask_id", ""):
                continue
            try:
                when = dt_util.as_local(comp.completed_at).date()
            except (AttributeError, TypeError, ValueError):
                continue
            if start <= when <= end:
                out.append(comp)
        return out

    def fairness_report(self, days: int | None = None, *, suggestions: bool = False) -> dict[str, Any]:
        """Who is actually doing the work, and is it evenly split?

        Reports both a chore count and a points total because they can
        disagree: one child doing three quick jobs and another doing one hard
        one is balanced by points and lopsided by count. Showing both lets the
        parent decide which they meant.

        ``suggestions`` adds ``load``: the week ahead in estimated minutes and
        the moves that would even it out (see ``load_balance``). It is only
        worked out when asked for; without it the report is unchanged.
        """
        start, end, span = self._report_window(days)
        children = self.storage.get_children()
        completions = self._completions_in_window(start, end)

        by_child: dict[str, dict[str, Any]] = {
            c.id: {"id": c.id, "name": c.name, "completions": 0, "points": 0, "minutes": 0, "active_days": set()}
            for c in children
        }
        # Time is a third view of effort: a 30-minute job and a 2-minute one
        # are each "one chore". Only chores with an estimate count towards it.
        minutes_by_chore = {ch.id: int(getattr(ch, "estimated_minutes", 0) or 0) for ch in self.storage.get_chores()}
        for comp in completions:
            entry = by_child.get(comp.child_id)
            if entry is None:
                continue  # a since-deleted child's history
            entry["completions"] += 1
            entry["points"] += int(getattr(comp, "points_awarded", 0) or 0)
            entry["minutes"] += minutes_by_chore.get(comp.chore_id, 0)
            entry["active_days"].add(dt_util.as_local(comp.completed_at).date().isoformat())

        total_completions = sum(e["completions"] for e in by_child.values())
        total_points = sum(e["points"] for e in by_child.values())
        total_minutes = sum(e["minutes"] for e in by_child.values())
        fair_share = 100.0 / len(children) if children else 0.0
        # Home and away: a child who is scheduled away for part of the window
        # is only expected to carry the days they are here, so each child's
        # fair share follows their days at home. Untouched when nobody has a
        # schedule in the window.
        away_days = {c.id: self.scheduled_away_days(c.id, start, end) for c in children}
        home_days = {cid: max(0, span - away) for cid, away in away_days.items()}
        total_home = sum(home_days.values())
        weighted = any(away_days.values()) and total_home > 0

        rows = []
        for entry in by_child.values():
            share_completions = entry["completions"] / total_completions * 100 if total_completions else 0.0
            share_points = entry["points"] / total_points * 100 if total_points else 0.0
            share_minutes = entry["minutes"] / total_minutes * 100 if total_minutes else 0.0
            # Judge on chore count: it's the closest proxy for "how much did
            # they actually have to do", independent of how a chore is priced.
            own_share = home_days[entry["id"]] / total_home * 100 if weighted else fair_share
            delta = share_completions - own_share
            if not total_completions:
                status = "idle"
            elif delta > FAIR_SHARE_TOLERANCE:
                status = "over"
            elif delta < -FAIR_SHARE_TOLERANCE:
                status = "under"
            else:
                status = "balanced"
            rows.append(
                {
                    "id": entry["id"],
                    "name": entry["name"],
                    "completions": entry["completions"],
                    "points": entry["points"],
                    "share_completions": round(share_completions, 1),
                    "share_points": round(share_points, 1),
                    "minutes": entry["minutes"],
                    "share_minutes": round(share_minutes, 1),
                    "delta": round(delta, 1),
                    "active_days": len(entry["active_days"]),
                    "status": status,
                    **({"fair_share": round(own_share, 1), "away_days": away_days[entry["id"]]} if weighted else {}),
                }
            )

        rows.sort(key=lambda r: (-r["completions"], r["name"]))
        extra = {"load": self.load_balance()} if suggestions else {}
        return {
            **extra,
            "days": span,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "generated_at": dt_util.now().isoformat(),
            "fair_share": round(fair_share, 1),
            "tolerance": FAIR_SHARE_TOLERANCE,
            "total_completions": total_completions,
            "total_points": total_points,
            "total_minutes": total_minutes,
            "children": rows,
            "balanced": all(r["status"] in ("balanced", "idle") for r in rows),
        }

    # ── Load balancer (Fairness suggestions) ─────────────────────────────

    def load_balance(self) -> dict[str, Any]:
        """The next seven days in estimated minutes, and moves to even it out.

        Pure: nothing is written. A suggestion only names the chore and the
        ``assigned_to`` it would have; the panel applies it through the normal
        chore update, so nothing moves on its own.

        Only chores with an estimate count. A chore everyone assigned does is
        each child's in full; a first-come chore is shared across its pool; a
        rotating chore goes to whoever the rotation picks each day. Only the
        first kind, with named children, is ever suggested for a move: a
        rotation already shares itself out, and a chore left to "everyone" has
        nobody to move it from.
        """
        today = dt_util.as_local(dt_util.now()).date()
        end = today + timedelta(days=LOAD_WINDOW_DAYS - 1)
        # The same profiles the report above lists, minus guests whose stay
        # has ended: they are not here to take a chore.
        children = [c for c in self.storage.get_children() if getattr(c, "availability_entity", "") != _GUEST_ARCHIVED]
        by_id = {c.id: c for c in children}
        weights = {c.id: LOAD_STAGE_WEIGHTS.get(getattr(c, "age_group", "") or "", 1.0) for c in children}
        minutes: dict[str, float] = dict.fromkeys(by_id, 0.0)
        chores = [
            c
            for c in self.storage.get_chores()
            if getattr(c, "enabled", True) and int(getattr(c, "estimated_minutes", 0) or 0) > 0
        ]
        # chore id -> how many days it comes up, for the chores that could move.
        movable: dict[str, int] = {}

        for offset in range(LOAD_WINDOW_DAYS):
            day = today + timedelta(days=offset)
            daily_assignments = self._compute_daily_assignments(day)
            for chore in chores:
                if not self._chore_falls_on(chore, day):
                    continue
                per_day = self._load_minutes_per_day(chore)
                mode = getattr(chore, "assignment_mode", "everyone")
                assigned = [cid for cid in (getattr(chore, "assigned_to", []) or []) if cid in by_id]
                if mode == "unassigned":
                    continue
                if mode in ("everyone", "first_come"):
                    pool = assigned or ([] if getattr(chore, "assigned_to", None) else list(by_id))
                    if not pool:
                        continue
                    share = per_day if mode == "everyone" else per_day / len(pool)
                    for cid in pool:
                        minutes[cid] += share
                    if mode == "everyone" and assigned and not int(getattr(chore, "team_size", 0) or 0):
                        movable[chore.id] = movable.get(chore.id, 0) + 1
                else:
                    cid = daily_assignments.get(chore.id, "")
                    if cid in minutes:
                        minutes[cid] += per_day

        fair, gaps = _load_gaps(minutes, weights)
        gap = max((abs(g) for g in gaps.values()), default=0.0)
        flagged = gap > LOAD_GAP_FLAG

        rows = []
        for child in children:
            delta = gaps[child.id]
            rows.append(
                {
                    "id": child.id,
                    "name": child.name,
                    "minutes": round(minutes[child.id]),
                    "fair_minutes": round(fair[child.id]),
                    "gap": round(delta),
                    "status": "over" if delta > LOAD_GAP_FLAG else "under" if delta < -LOAD_GAP_FLAG else "balanced",
                }
            )
        rows.sort(key=lambda r: (-r["minutes"], r["name"]))

        moves: list[dict[str, Any]] = []
        if flagged:
            for chore in chores:
                occurrences = movable.get(chore.id, 0)
                if not occurrences:
                    continue
                best = self._load_best_move(chore, occurrences, by_id, minutes, weights, gaps, gap)
                if best is not None:
                    moves.append(best)
            moves.sort(key=lambda m: (m["gap_after"], m["chore_name"]))

        return {
            "days": LOAD_WINDOW_DAYS,
            "start": today.isoformat(),
            "end": end.isoformat(),
            "threshold": LOAD_GAP_FLAG,
            "total_minutes": round(sum(minutes.values())),
            "weighted": len(set(weights.values())) > 1,
            "gap": round(gap),
            "flagged": flagged,
            "children": rows,
            "suggestions": moves[:LOAD_MAX_SUGGESTIONS],
        }

    @staticmethod
    def _load_minutes_per_day(chore) -> int:
        """A chore's estimate for one day: a chore done twice a day counts twice."""
        return int(getattr(chore, "estimated_minutes", 0) or 0) * max(1, len(getattr(chore, "times", None) or []))

    def _load_best_move(self, chore, occurrences, by_id, minutes, weights, gaps, gap) -> dict[str, Any] | None:
        """The one move of ``chore`` that narrows the gap most, or None.

        From a child over their fair share to one under it who isn't already on
        the chore, and never to a child it is marked "Later" (not yet) for.
        """
        assigned = list(getattr(chore, "assigned_to", []) or [])
        moved = self._load_minutes_per_day(chore) * occurrences
        best: dict[str, Any] | None = None
        for src in assigned:
            if src not in by_id or gaps[src] <= 0:
                continue
            for dst, target in by_id.items():
                if dst in assigned or gaps[dst] >= 0:
                    continue
                if (getattr(target, "chore_stage", None) or {}).get(chore.id) == "later":
                    continue
                trial = dict(minutes)
                trial[src] -= moved
                trial[dst] += moved
                after = max(abs(g) for g in _load_gaps(trial, weights)[1].values())
                # Must be a real improvement, not a rounding wobble.
                if round(after) >= round(gap):
                    continue
                if best is None or after < best["_after"]:
                    best = {
                        "chore_id": chore.id,
                        "chore_name": chore.name,
                        "from_id": src,
                        "from_name": by_id[src].name,
                        "to_id": dst,
                        "to_name": target.name,
                        "minutes": self._load_minutes_per_day(chore),
                        "occurrences": occurrences,
                        "gap_before": round(gap),
                        "gap_after": round(after),
                        "assigned_to": [dst if cid == src else cid for cid in assigned],
                        "_after": after,
                    }
        if best is not None:
            best.pop("_after")
        return best

    # ── Friction (#680) ──────────────────────────────────────────────────

    def _expected_occurrences(self, chore, start: date, end: date) -> int:
        """Roughly how many times this chore should have come up in the window.

        An approximation on purpose: the exact answer would need to replay
        rotation, dependencies, weather and vacation for every day, and the
        report only needs "often enough to judge a rate by".
        """
        mode = getattr(chore, "schedule_mode", "specific_days")
        span = (end - start).days + 1

        if mode == "one_shot":
            return 1

        # School terms: only the days the chore's "When" leaves it on count.
        days = [start + timedelta(days=i) for i in range(span)]
        if chore_term_mode(chore):
            days = [d for d in days if not term_hidden(self, chore, d)]
            span = len(days)

        # Calendar moves/removals (#977): every entry took an occurrence off its
        # original day, and a move put one back on its new day.
        lo, hi = start.isoformat(), end.isoformat()
        shift = 0
        for src, dst in (getattr(chore, "moved_occurrences", None) or {}).items():
            if lo <= src <= hi:
                shift -= 1
            if dst and lo <= dst <= hi:
                shift += 1

        if mode == "recurring":
            period_days = recurrence_period_days(getattr(chore, "recurrence", "weekly"))
            return max(0, span // period_days + shift)

        due_days = [d.lower() for d in (getattr(chore, "due_days", []) or [])]
        if not due_days:
            return max(0, span + shift)  # no restriction = every day
        wanted = {
            "monday": 0,
            "tuesday": 1,
            "wednesday": 2,
            "thursday": 3,
            "friday": 4,
            "saturday": 5,
            "sunday": 6,
        }
        targets = {wanted[d] for d in due_days if d in wanted}
        if not targets:
            return max(0, span + shift)
        return max(0, sum(1 for d in days if d.weekday() in targets) + shift)

    def friction_report(self, days: int | None = None) -> dict[str, Any]:
        """Which chores are not working, and what to do about them.

        Note on what is NOT here: TaskMate deletes a completion when a parent
        rejects it, and removes a mandatory miss once it is resolved, so
        neither rejection counts nor historical miss counts can be derived.
        The report is built from what is actually retained — completion
        history, the last-completed store, and currently outstanding misses.
        """
        start, end, span = self._report_window(days or FRICTION_WINDOW_DAYS)
        today = end
        completions = self._completions_in_window(start, end)

        done_by_chore: dict[str, int] = {}
        for comp in completions:
            done_by_chore[comp.chore_id] = done_by_chore.get(comp.chore_id, 0) + 1

        # Outstanding mandatory misses, and how hard each had to be chased.
        misses_by_chore: dict[str, int] = {}
        chased_by_chore: dict[str, int] = {}
        for miss in self.storage.get_mandatory_misses():
            if getattr(miss, "set_id", ""):
                continue  # a choice set (#1259) is no one chore's miss
            misses_by_chore[miss.chore_id] = misses_by_chore.get(miss.chore_id, 0) + 1
            if int(getattr(miss, "escalation_stage", 0) or 0) >= 2:
                chased_by_chore[miss.chore_id] = chased_by_chore.get(miss.chore_id, 0) + 1

        rows = []
        for chore in self.storage.get_chores():
            if not getattr(chore, "enabled", True):
                continue

            done = done_by_chore.get(chore.id, 0)
            expected = self._expected_occurrences(chore, start, end)
            rate = (done / expected) if expected else None

            last_done = self._last_completed_date(chore.id)
            days_since = (today - last_done).days if last_done else None

            if last_done is None:
                verdict = "never"
            elif rate is None:
                verdict = "unknown"
            elif rate >= FRICTION_STRUGGLING_RATE:
                verdict = "fine"
            elif rate >= FRICTION_DEAD_RATE:
                verdict = "struggling"
            else:
                verdict = "stalling"

            rows.append(
                {
                    "id": chore.id,
                    "name": chore.name,
                    "points": int(getattr(chore, "points", 0) or 0),
                    "completed": done,
                    "expected": expected,
                    "rate": round(rate * 100, 1) if rate is not None else None,
                    "days_since": days_since,
                    "last_done": last_done.isoformat() if last_done else None,
                    "outstanding_misses": misses_by_chore.get(chore.id, 0),
                    "needed_chasing": chased_by_chore.get(chore.id, 0),
                    "verdict": verdict,
                    "suggestion": self._friction_suggestion(verdict, days_since, chore),
                }
            )

        # Worst first: never done, then lowest completion rate.
        order = {"never": 0, "stalling": 1, "struggling": 2, "unknown": 3, "fine": 4}
        rows.sort(key=lambda r: (order.get(r["verdict"], 9), r["rate"] if r["rate"] is not None else 0, r["name"]))
        return {
            "days": span,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "generated_at": dt_util.now().isoformat(),
            "chores": rows,
            "problem_count": sum(1 for r in rows if r["verdict"] in ("never", "stalling")),
            # Surfaced so the UI can say why rejections aren't listed rather
            # than leaving the parent wondering.
            "tracks_rejections": False,
        }

    def _last_completed_date(self, chore_id: str) -> date | None:
        """Most recent completion of a chore by anyone, from the fast store.

        Reads last_completed rather than scanning history so a chore last done
        long before the window still reports honestly instead of "never".
        """
        record = self.storage.data.get("last_completed", {}).get(chore_id, {})
        latest: date | None = None
        for per_child in (record or {}).values():
            stamp = (per_child or {}).get("current")
            if not stamp:
                continue
            try:
                when = dt_util.as_local(datetime.fromisoformat(stamp)).date()
            except (TypeError, ValueError):
                continue
            if latest is None or when > latest:
                latest = when
        return latest

    @staticmethod
    def _friction_suggestion(verdict: str, days_since: int | None, chore) -> str:
        """A concrete next step, not just a diagnosis."""
        if verdict == "never":
            return "retire"
        if verdict == "stalling":
            # Long dead vs merely unpopular need different answers.
            if days_since is not None and days_since > 30:
                return "retire"
            return "reprice" if int(getattr(chore, "points", 0) or 0) <= 5 else "reassign"
        if verdict == "struggling":
            return "reprice"
        return "keep"

    # ── Projection (#681) ────────────────────────────────────────────────

    def _chore_falls_on(self, chore, day: date) -> bool:
        """Would this chore come up on ``day`` under its schedule alone?

        Schedule only. Entity-driven gates (weather, visibility, availability)
        are current-state facts that can't be known for a future date, so the
        projection is explicitly "what the calendar says", not a promise.
        School terms are dates, so they are known and do count.
        """
        if term_hidden(self, chore, day):
            return False
        mode = getattr(chore, "schedule_mode", "specific_days")
        if mode == "one_shot":
            created = getattr(chore, "created_date", "")
            try:
                return bool(created) and date.fromisoformat(created) == day
            except (TypeError, ValueError):
                return False

        expires = getattr(chore, "expires_on", "")
        if expires:
            try:
                if day > date.fromisoformat(expires):
                    return False
            except (TypeError, ValueError):
                pass

        # A single occurrence moved or removed from the calendar (#977).
        override = self.occurrence_override(chore, day)
        if override is not None:
            return override

        if mode == "recurring":
            period_days = recurrence_period_days(getattr(chore, "recurrence", "weekly"))
            anchor_raw = getattr(chore, "recurrence_start", "") or ""
            try:
                anchor = date.fromisoformat(anchor_raw) if anchor_raw else None
            except (TypeError, ValueError):
                anchor = None
            if anchor is None:
                # No anchor: fall back to the weekday, or treat weekly as "once
                # a week from today" so the projection isn't silently empty.
                wanted = (getattr(chore, "recurrence_day", "") or "").lower()
                if wanted:
                    return day.strftime("%A").lower() == wanted
                return ((day - dt_util.as_local(dt_util.now()).date()).days % period_days) == 0
            return ((day - anchor).days % period_days) == 0

        due_days = [d.lower() for d in (getattr(chore, "due_days", []) or [])]
        if not due_days:
            return True
        return day.strftime("%A").lower() in due_days

    def projection_report(self, days: int | None = None) -> dict[str, Any]:
        """What the week ahead looks like: who gets what, and worth how much.

        Rotation is projected with the coordinator's own daily-assignment
        computation per day, so alternating/random/balanced picks match what
        will really happen rather than an independent guess that could drift.
        """
        try:
            span = int(days) if days is not None else PROJECTION_DAYS
        except (TypeError, ValueError):
            span = PROJECTION_DAYS
        span = max(1, min(span, MAX_PROJECTION_DAYS))

        today = dt_util.as_local(dt_util.now()).date()
        children = self.storage.get_children()
        chores = [c for c in self.storage.get_chores() if getattr(c, "enabled", True)]

        totals = {c.id: {"id": c.id, "name": c.name, "points": 0, "chores": 0} for c in children}
        unassigned_points = 0
        day_rows = []

        for offset in range(span):
            day = today + timedelta(days=offset)
            daily_assignments = self._compute_daily_assignments(day)
            per_day = {c.id: {"points": 0, "chores": 0} for c in children}
            day_unassigned = 0

            for chore in chores:
                if not self._chore_falls_on(chore, day):
                    continue
                value = self.effective_chore_points(chore)
                mode = getattr(chore, "assignment_mode", "everyone")

                if mode in ("everyone", "first_come"):
                    # Anyone in the pool may do it; credit the pool rather than
                    # inventing a winner the schedule can't know.
                    pool = list(getattr(chore, "assigned_to", []) or []) or [c.id for c in children]
                    for child_id in pool:
                        if child_id in per_day:
                            per_day[child_id]["points"] += value
                            per_day[child_id]["chores"] += 1
                elif mode == "unassigned":
                    day_unassigned += value
                else:
                    child_id = daily_assignments.get(chore.id, "")
                    if child_id and child_id in per_day:
                        per_day[child_id]["points"] += value
                        per_day[child_id]["chores"] += 1
                    else:
                        day_unassigned += value

            for child_id, figures in per_day.items():
                totals[child_id]["points"] += figures["points"]
                totals[child_id]["chores"] += figures["chores"]
            unassigned_points += day_unassigned

            day_rows.append(
                {
                    "date": day.isoformat(),
                    "weekday": day.strftime("%A").lower(),
                    "children": [
                        {"id": cid, "points": f["points"], "chores": f["chores"]} for cid, f in per_day.items()
                    ],
                    "unassigned_points": day_unassigned,
                }
            )

        for child in children:
            entry = totals[child.id]
            entry["current_points"] = int(getattr(child, "points", 0) or 0)
            entry["projected_total"] = entry["current_points"] + entry["points"]

        return {
            "days": span,
            "start": today.isoformat(),
            "end": (today + timedelta(days=span - 1)).isoformat(),
            "generated_at": dt_util.now().isoformat(),
            "children": sorted(totals.values(), key=lambda r: (-r["points"], r["name"])),
            "by_day": day_rows,
            "unassigned_points": unassigned_points,
            # Shared-pool chores are credited to every eligible child, so the
            # per-child figures are a ceiling, not a forecast. Say so.
            "is_ceiling": True,
        }

    # ── Quality ratings (#927) ───────────────────────────────────────────

    def quality_report(self, days: int | None = None) -> dict[str, Any]:
        """Average 1-3 star approval rating per child and per chore.

        Only rated approvals count toward an average: an unrated approval is
        "the parent didn't say", not a middling job, so folding it in as ★★
        would drag every average toward the middle. ``unrated`` is reported
        alongside so the parent can see how much of the window was rated.
        """
        start, end, span = self._report_window(days)
        completions = self._completions_in_window(start, end)
        children = {c.id: c.name for c in self.storage.get_children()}
        chores = {c.id: c.name for c in self.storage.get_chores()}

        def bucket(key: str, name: str) -> dict[str, Any]:
            return {"id": key, "name": name, "rated": 0, "total": 0, "counts": {"1": 0, "2": 0, "3": 0}}

        by_child: dict[str, dict[str, Any]] = {}
        by_chore: dict[str, dict[str, Any]] = {}
        rated = 0
        stars_total = 0
        for comp in completions:
            rating = int(getattr(comp, "quality_rating", 0) or 0)
            targets = []
            if comp.child_id in children:
                targets.append(by_child.setdefault(comp.child_id, bucket(comp.child_id, children[comp.child_id])))
            if comp.chore_id in chores:
                targets.append(by_chore.setdefault(comp.chore_id, bucket(comp.chore_id, chores[comp.chore_id])))
            for entry in targets:
                entry["total"] += 1
                if rating:
                    entry["rated"] += 1
                    entry["counts"][str(rating)] += 1
            if rating:
                rated += 1
                stars_total += rating

        def finish(rows: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
            out = []
            for entry in rows.values():
                stars = sum(int(k) * v for k, v in entry["counts"].items())
                entry["average"] = round(stars / entry["rated"], 2) if entry["rated"] else None
                out.append(entry)
            # Rated rows first, best average first; unrated rows trail by name.
            out.sort(key=lambda r: (r["average"] is None, -(r["average"] or 0), r["name"]))
            return out

        return {
            "days": span,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "generated_at": dt_util.now().isoformat(),
            "enabled": self.quality_rating_enabled(),
            "total_completions": len(completions),
            "rated_completions": rated,
            "average": round(stars_total / rated, 2) if rated else None,
            "children": finish(by_child),
            "chores": finish(by_chore),
        }

    # ── Health & diagnostics (#682) ──────────────────────────────────────

    def health_report(self) -> dict[str, Any]:
        """Storage size, entity counts, and anything obviously wrong.

        Every issue carries a severity, a human sentence, and where to fix it.
        A diagnostic that only says "3 problems" is a diagnostic the parent
        can't act on.
        """
        import json

        data = self.storage.data
        children = self.storage.get_children()
        chores = self.storage.get_chores()
        rewards = self.storage.get_rewards()
        completions = self.storage.get_completions()

        child_ids = {c.id for c in children}
        chore_ids = {c.id for c in chores}

        issues: list[dict[str, Any]] = []

        def add(severity: str, code: str, message: str, where: str, count: int = 1) -> None:
            issues.append(
                {
                    "severity": severity,
                    "code": code,
                    "message": message,
                    "where": where,
                    "count": count,
                }
            )

        # ── orphaned references ──────────────────────────────────────────
        orphan_assignees = [
            c.name for c in chores if any(cid not in child_ids for cid in (getattr(c, "assigned_to", []) or []))
        ]
        if orphan_assignees:
            add(
                "warning",
                "chore_orphan_assignee",
                f"{len(orphan_assignees)} chore(s) are assigned to a child that no longer exists",
                "chores",
                len(orphan_assignees),
            )

        orphan_rewards = [
            r.name for r in rewards if any(cid not in child_ids for cid in (getattr(r, "assigned_to", []) or []))
        ]
        if orphan_rewards:
            add(
                "warning",
                "reward_orphan_assignee",
                f"{len(orphan_rewards)} reward(s) are assigned to a child that no longer exists",
                "rewards",
                len(orphan_rewards),
            )

        orphan_deps = [
            c.name for c in chores if any(dep not in chore_ids for dep in (getattr(c, "depends_on", []) or []))
        ]
        if orphan_deps:
            add(
                "error",
                "chore_orphan_dependency",
                f"{len(orphan_deps)} chore(s) depend on a chore that no longer exists, so they can never unlock",
                "chores",
                len(orphan_deps),
            )

        # A bounty's completion (#931) belongs to the bounty, not a chore.
        bounty_ids = {b.id for b in self.storage.get_bounties()}
        orphan_completions = sum(
            1
            for c in completions
            if (c.chore_id not in chore_ids and c.chore_id not in bounty_ids) or c.child_id not in child_ids
        )
        if orphan_completions:
            add(
                "info",
                "completion_orphan",
                f"{orphan_completions} completion record(s) refer to a deleted chore or child",
                "activity",
                orphan_completions,
            )

        # ── configuration that can't work ────────────────────────────────
        missing_entities = []
        for chore in chores:
            for field in ("visibility_entity", "weather_entity"):
                entity_id = (getattr(chore, field, "") or "").strip()
                if entity_id and self.hass.states.get(entity_id) is None:
                    missing_entities.append(f"{chore.name} → {entity_id}")
        if missing_entities:
            add(
                "warning",
                "chore_missing_entity",
                f"{len(missing_entities)} chore(s) reference an entity that doesn't exist",
                "chores",
                len(missing_entities),
            )

        unlock_offlist = [
            r.name
            for r in rewards
            if (getattr(r, "unlock_entity", "") or "") and not self.is_unlock_allowed(r.unlock_entity)
        ]
        if unlock_offlist:
            add(
                "warning",
                "reward_unlock_not_allowed",
                f"{len(unlock_offlist)} reward(s) unlock an entity that is no longer on the "
                "allowlist, so nothing will happen when they're approved",
                "settings",
                len(unlock_offlist),
            )

        no_chores = [c.name for c in children if not self._child_has_any_chore(c.id, chores)]
        if no_chores:
            add(
                "info",
                "child_without_chores",
                f"{len(no_chores)} child/children have no chores assigned to them",
                "children",
                len(no_chores),
            )

        # ── size ─────────────────────────────────────────────────────────
        try:
            storage_bytes = len(json.dumps(data, default=str).encode("utf-8"))
        except (TypeError, ValueError):
            storage_bytes = 0

        # The recorder refuses to store an attribute payload over 16KB, so a
        # large completion history is worth flagging before it bites.
        if len(completions) > 5000:
            add(
                "info",
                "large_history",
                f"{len(completions)} completion records stored; history pruning keeps "
                "this in check but a large history slows every report",
                "activity",
                len(completions),
            )

        severity_rank = {"error": 0, "warning": 1, "info": 2}
        issues.sort(key=lambda i: (severity_rank.get(i["severity"], 9), i["code"]))

        return {
            "generated_at": dt_util.now().isoformat(),
            "healthy": not any(i["severity"] in ("error", "warning") for i in issues),
            "issues": issues,
            "counts": {
                "children": len(children),
                "chores": len(chores),
                "enabled_chores": sum(1 for c in chores if getattr(c, "enabled", True)),
                "rewards": len(rewards),
                "completions": len(completions),
                "badges": len(self.storage.get_badges()),
                "scheduled_changes": len(self.storage.get_scheduled_changes()),
                "active_unlocks": len(self.active_unlocks()),
                "mandatory_misses": len(self.storage.get_mandatory_misses()),
            },
            "storage_bytes": storage_bytes,
            "data_version": self.storage.data_version,
        }

    @staticmethod
    def _child_has_any_chore(child_id: str, chores) -> bool:
        """True when any chore could reach this child.

        An empty assigned_to means "everyone", so it counts.
        """
        for chore in chores:
            if not getattr(chore, "enabled", True):
                continue
            assigned = getattr(chore, "assigned_to", []) or []
            if not assigned or child_id in assigned:
                return True
        return False

    def economy_report(self) -> dict[str, Any]:
        """Points earned vs spent per week, and whether rewards have got cheap.

        Earned is approved chore points plus bonus awards from the points log
        (gifts and refunds move points around, so they don't count). Spent is
        what approved reward claims cost. Adults are left out: they are not
        part of the children's economy. Bonus awards come from the points log,
        which keeps the latest 200 rows, so on a busy install the oldest weeks
        can under-count them.
        """
        today = dt_util.as_local(dt_util.now()).date()
        start = today - timedelta(days=7 * ECONOMY_WEEKS - 1)
        kids = {c.id for c in self.storage.get_children() if not getattr(c, "is_adult", False)}
        earned = [0] * ECONOMY_WEEKS
        spent = [0] * ECONOMY_WEEKS

        def week_of(when) -> int | None:
            try:
                day = dt_util.as_local(when).date()
            except (AttributeError, TypeError, ValueError):
                return None
            return (day - start).days // 7 if start <= day <= today else None

        for comp in self.storage.get_completions():
            if not getattr(comp, "approved", False) or comp.child_id not in kids:
                continue
            week = week_of(comp.completed_at)
            if week is not None:
                earned[week] += int(getattr(comp, "points_awarded", 0) or 0)

        for txn in self.storage.get_points_transactions():
            points = int(getattr(txn, "points", 0) or 0)
            reason = str(getattr(txn, "reason", "") or "")
            if (
                points <= 0
                or txn.child_id not in kids
                or reason.startswith(("Gift from", "Loan"))
                or "refund" in reason.lower()
            ):
                continue
            week = week_of(txn.created_at)
            if week is not None:
                earned[week] += points

        rewards = {r.id: r for r in self.storage.get_rewards()}
        claimed: dict[str, int] = {}
        for claim in self.storage.get_reward_claims():
            if not claim.approved or claim.child_id not in kids:
                continue
            week = week_of(claim.approved_at or claim.claimed_at)
            if week is None:
                continue
            reward = rewards.get(claim.reward_id)
            cost = claim.approved_cost if claim.approved_cost is not None else (reward.cost if reward else 0)
            spent[week] += int(cost or 0)
            if reward and not claim.wish_id:
                claimed[reward.id] = claimed.get(reward.id, 0) + 1

        recent = ECONOMY_WEEKS - ECONOMY_RECENT_WEEKS
        recent_earned = sum(earned[recent:])
        recent_spent = sum(spent[recent:])
        prior_earned = sum(earned[:recent])
        inflating = recent_earned >= ECONOMY_MIN_EARNED and recent_earned >= ECONOMY_RATIO * recent_spent
        ranked = sorted(claimed.items(), key=lambda kv: (-kv[1], rewards[kv[0]].name.lower()))
        return {
            "weeks": [
                {
                    "start": (start + timedelta(days=7 * i)).isoformat(),
                    "end": (start + timedelta(days=7 * i + 6)).isoformat(),
                    "earned": earned[i],
                    "spent": spent[i],
                }
                for i in range(ECONOMY_WEEKS)
            ],
            "recent_earned": recent_earned,
            "recent_spent": recent_spent,
            "prior_earned": prior_earned,
            # How much more is being earned than four weeks before (None with nothing to compare).
            "earned_growth_pct": round((recent_earned - prior_earned) * 100 / prior_earned) if prior_earned else None,
            "ratio": ECONOMY_RATIO,
            "min_earned": ECONOMY_MIN_EARNED,
            "inflating": inflating,
            "candidates": [
                {"id": rid, "name": rewards[rid].name, "cost": rewards[rid].cost, "claims": count}
                for rid, count in ranked[:ECONOMY_CANDIDATES]
            ]
            if inflating
            else [],
        }

    def simulator_report(self) -> dict[str, Any]:
        """Base figures for the what-if simulator: reads only, stores nothing.

        Scheduled points and chores per child are the seven-day projection's
        own figures, so the two views can never disagree. The completion rate
        is approved chores in the history window against that same scheduled
        count, which also corrects the projection's ceiling: a chore open to
        everyone is scheduled for each child but only one of them does it.
        Reward costs are passed through exactly as stored. The panel does the
        what-if arithmetic itself, so moving a slider never calls back here.
        """
        today = dt_util.as_local(dt_util.now()).date()
        window_start = today - timedelta(days=SIMULATOR_HISTORY_DAYS - 1)
        kids = [c for c in self.storage.get_children() if not getattr(c, "is_adult", False)]
        kid_ids = {c.id for c in kids}
        scheduled = {row["id"]: row for row in self.projection_report(PROJECTION_DAYS)["children"]}

        done: dict[str, int] = {}
        first: dict[str, date] = {}
        for comp in self._completions_in_window(date.min, today):
            if comp.child_id not in kid_ids:
                continue
            when = dt_util.as_local(comp.completed_at).date()
            if comp.child_id not in first or when < first[comp.child_id]:
                first[comp.child_id] = when
            if when >= window_start:
                done[comp.child_id] = done.get(comp.child_id, 0) + 1

        children = []
        for child in kids:
            row = scheduled.get(child.id, {})
            per_week = int(row.get("chores", 0) or 0)
            completed = done.get(child.id, 0)
            # A child who started part-way through the window is judged on the
            # days since their first chore, not on a month they weren't there for.
            since = max(window_start, first.get(child.id, window_start))
            expected = per_week * ((today - since).days + 1) / PROJECTION_DAYS
            has_history = completed > 0 and expected > 0
            children.append(
                {
                    "id": child.id,
                    "name": child.name,
                    "scheduled_points": int(row.get("points", 0) or 0),
                    "scheduled_chores": per_week,
                    "completed": completed,
                    "has_history": has_history,
                    "rate": min(100, round(completed * 100 / expected)) if has_history else SIMULATOR_DEFAULT_RATE,
                }
            )

        rewards = []
        for reward in self.storage.get_rewards():
            expires = getattr(reward, "expires_at", None)
            try:
                if expires and date.fromisoformat(expires) < today:
                    continue
            except (TypeError, ValueError):
                pass
            rewards.append(
                {
                    "id": reward.id,
                    "name": reward.name,
                    "cost": int(getattr(reward, "cost", 0) or 0),
                    # Empty means every child, as on the reward itself.
                    "assigned_to": [cid for cid in (getattr(reward, "assigned_to", []) or []) if cid in kid_ids],
                    "restricted": bool(getattr(reward, "assigned_to", []) or []),
                    # A jackpot is saved for together, so everyone's income counts.
                    "shared": bool(getattr(reward, "is_jackpot", False)),
                }
            )
        rewards.sort(key=lambda r: (r["cost"], r["name"].lower()))

        return {
            "generated_at": dt_util.now().isoformat(),
            "history_days": SIMULATOR_HISTORY_DAYS,
            "default_rate": SIMULATOR_DEFAULT_RATE,
            "slow_weeks": SIMULATOR_SLOW_WEEKS,
            "quick_days": SIMULATOR_QUICK_DAYS,
            "children": children,
            "rewards": rewards,
        }
