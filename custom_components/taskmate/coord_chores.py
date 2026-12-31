"""Chore operations mixin for TaskMateCoordinator."""

from __future__ import annotations

import logging
from calendar import monthrange
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from . import images, notify_strings, photos
from .chore_sort import CHORE_SORT_PRESETS, sorted_chore_ids
from .chore_undo import affected_completions, child_can_undo, undo_window_seconds
from .const import (
    CHORE_NOTE_MAX_LENGTH,
    CHORE_SUGGESTED_POINTS_MAX,
    DAILY_PROGRESS_KEEP_DAYS,
    MAX_POINTS_PER_ACTION,
    QUALITY_RATINGS,
    recurrence_interval_days,
)
from .coord_handover import chore_hands_over
from .coord_rejections import clean_reject_reason
from .coord_school_terms import chore_term_mode, term_hidden
from .coord_set_times import chore_has_times, set_time_label
from .coord_teamwork import teamwork_config_error
from .errors import TaskMateError
from .models import (
    MAX_QUANTITY,
    PRAISE_NOTE_MAX,
    Chore,
    ChoreCompletion,
    ChoreStep,
    ChoreTime,
    PointsTransaction,
    clean_chore_room,
    clean_handover_note,
    clean_label,
    is_postponed_copy,
    parse_datetime,
    validate_chore_steps,
    validate_chore_times,
)
from .storage import swap_request_day

if TYPE_CHECKING:
    pass

_LOGGER = logging.getLogger(__name__)

# Cap on simultaneously-pending swap requests, so a scripted caller can't grow
# storage / the approval queue without bound.
_MAX_PENDING_SWAP_REQUESTS = 50


def _add_months(d: date, months: int) -> date:
    """Step a date forward by calendar months, clamping to the month's last day."""
    month_index = d.month - 1 + months
    year = d.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, min(d.day, monthrange(year, month)[1]))


_DOW_MAP = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}
_MONTH_STEPS = {"monthly": 1, "every_3_months": 3, "every_6_months": 6}


class ChoresMixin:
    """Mixin providing chore CRUD and completion logic."""

    async def async_add_chore(
        self,
        name: str,
        points: int = 10,
        description: str = "",
        assigned_to: list[str] | None = None,
        depends_on: list[str] | None = None,
        requires_approval: bool = True,
        time_category: str = "anytime",
        claim_allowance_minutes: int = 0,
        daily_limit: int = 1,
        completion_sound: str = "coin",
        difficulty: str = "medium",
        schedule_mode: str = "specific_days",
        due_days: list[str] | None = None,
        recurrence: str = "weekly",
        recurrence_day: str = "",
        recurrence_start: str = "",
        first_occurrence_mode: str = "available_immediately",
        visibility_entity: str = "",
        visibility_state: str = "on",
        visibility_operator: str = "equals",
        created_date: str = "",
        assignment_mode: str = "everyone",
        assignment_rotation_anchor: str = "",
        publish_calendar_entities: list[str] | None = None,
        require_availability: bool = False,
        manual_start_child_id: str = "",
        deadline_at: str = "",
        speed_bonus_points: int = 0,
        team_size: int = 0,
        team_points_mode: str = "each",
        team_bonus: int = 0,
        due_time: str = "",
        room: str = "",
        refresh: bool = True,
    ) -> Chore:
        """Add a new chore.

        ``refresh=False`` leaves the save and the coordinator rebuild to the
        caller: a loop raising several chores at once (the shopping-list and
        bin-day syncs) pays for one of each rather than one per chore (#794).
        """
        # Teamwork (#928) is refused up front, before anything is stored.
        team_error = teamwork_config_error(
            team_size, assignment_mode=assignment_mode, team_points_mode=team_points_mode
        )
        if team_error:
            raise team_error if isinstance(team_error, Exception) else ValueError(team_error)
        # One-shot chores: force daily_limit=1, set created_date to today
        if schedule_mode == "one_shot":
            daily_limit = 1
            if not created_date:
                created_date = dt_util.as_local(dt_util.now()).date().isoformat()

        resolved_mode = (
            assignment_mode
            if assignment_mode in ("everyone", "alternating", "random", "balanced", "first_come", "unassigned")
            else "everyone"
        )
        today = dt_util.as_local(dt_util.now()).date()

        # Apply manual start: for alternating, reorder pool + reset anchor so the
        # chosen child is day-0 of the rotation. For random/balanced, we pin the
        # cached assignment below after the chore is constructed.
        pool = list(assigned_to or [])
        if manual_start_child_id and resolved_mode == "alternating" and manual_start_child_id in pool:
            pool = [manual_start_child_id] + [c for c in pool if c != manual_start_child_id]
            assignment_rotation_anchor = today.isoformat()
        elif resolved_mode == "alternating" and not assignment_rotation_anchor:
            # Without an anchor the first child in the pool starts today and
            # the rotation moves on from there (#1172).
            assignment_rotation_anchor = today.isoformat()

        chore = Chore(
            name=name,
            points=points,
            description=description,
            assigned_to=pool,
            depends_on=depends_on or [],
            requires_approval=requires_approval,
            time_category=time_category,
            claim_allowance_minutes=max(0, int(claim_allowance_minutes or 0)),
            daily_limit=daily_limit,
            completion_sound=completion_sound,
            difficulty=difficulty if difficulty in ("easy", "medium", "hard") else "medium",
            schedule_mode=schedule_mode,
            due_days=due_days or [],
            recurrence=recurrence,
            recurrence_day=recurrence_day,
            recurrence_start=recurrence_start,
            first_occurrence_mode=first_occurrence_mode,
            visibility_entity=visibility_entity,
            visibility_state=visibility_state,
            visibility_operator=visibility_operator,
            created_date=created_date,
            assignment_mode=resolved_mode,
            assignment_rotation_anchor=assignment_rotation_anchor,
            publish_calendar_entities=list(publish_calendar_entities or []),
            require_availability=require_availability,
            deadline_at=deadline_at,
            speed_bonus_points=max(0, int(speed_bonus_points or 0)),
            team_size=int(team_size or 0),
            team_points_mode=team_points_mode,
            team_bonus=max(0, int(team_bonus or 0)),
            due_time=due_time,
            room=clean_chore_room(room),
        )
        # Cache today's active child so the card can show it immediately
        active = self._compute_active_children(chore, today)
        if active and chore.assignment_mode not in ("everyone", "first_come"):
            chore.assignment_current_child_id = active[0]
        # For random/balanced manual-start, override today's cached child so
        # the parent sees the chosen child immediately.
        if manual_start_child_id and resolved_mode in ("random", "balanced"):
            resolved_pool = (
                self._chore_assignment_pool(chore) if chore.assigned_to else [c.id for c in self.storage.get_children()]
            )
            if manual_start_child_id in resolved_pool:
                chore.assignment_current_child_id = manual_start_child_id
        self.storage.add_chore(chore)
        # Publish to any configured calendars ASAP — before save so we persist the last_date stamp
        await self._publish_chore_to_calendars(chore, today)
        if refresh:
            await self.storage.async_save()
            await self.async_refresh()
        return chore

    # ── Sibling chore swaps ──────────────────────────────────────────────
    async def async_request_swap(self, chore_id: str, requester_id: str) -> str:
        """A child requests to take over today's rotation assignment of a chore."""
        from .models import generate_id

        chore = self.get_chore(chore_id)
        if not chore:
            raise TaskMateError("chore_not_found", chore_id=chore_id)
        if getattr(chore, "assignment_mode", "everyone") in ("everyone", "unassigned"):
            raise TaskMateError("swap_only_rotation")
        # A chore won at auction (#982) is the winner's by their own bid.
        if self.auction_winner(chore):
            raise TaskMateError("swap_won_at_auction")
        requester = self.get_child(requester_id)
        if not requester:
            raise TaskMateError("child_not_found", child_id=requester_id)
        current = getattr(chore, "assignment_current_child_id", "") or ""
        if current == requester_id:
            raise TaskMateError("swap_already_assigned")
        # Reject a duplicate pending request for the same chore+requester, and
        # cap the pending queue, so a scripted caller can't flood storage or the
        # parent's approval list with identical swap requests.
        pending = [r for r in self.storage.get_swap_requests() if r.get("status") == "pending"]
        if any(r.get("chore_id") == chore_id and r.get("requester_id") == requester_id for r in pending):
            raise TaskMateError("swap_already_pending")
        if len(pending) >= _MAX_PENDING_SWAP_REQUESTS:
            raise TaskMateError("swap_too_many_pending")
        req = {
            "id": generate_id(),
            "chore_id": chore_id,
            "requester_id": requester_id,
            "from_child_id": current,
            "created_at": dt_util.now().isoformat(),
            "status": "pending",
        }
        self.storage.add_swap_request(req)
        await self.storage.async_save()
        await self.async_refresh()
        return req["id"]

    async def async_approve_swap(self, req_id: str) -> None:
        """Approve a swap — reassign today's chore to the requester."""
        req = next(
            (r for r in self.storage.get_swap_requests() if r.get("id") == req_id and r.get("status") == "pending"),
            None,
        )
        if not req:
            raise TaskMateError("swap_request_not_found", request_id=req_id)
        # A swap covers only the day it was asked for (#1275). Approving an
        # older request would move today's turn, so refuse it and clear it out.
        if swap_request_day(req) != dt_util.as_local(dt_util.now()).date().isoformat():
            self.storage.remove_swap_request(req_id)
            await self.storage.async_save()
            await self.async_refresh()
            raise TaskMateError("swap_request_expired")
        chore = self.get_chore(req["chore_id"])
        if chore:
            # Stamp the dated override *and* the cached current child. The
            # override is what every eligibility gate reads (#781); the cached
            # field keeps the sensors/cards consistent without waiting for the
            # next assignment pass.
            chore.assignment_swap_child_id = req["requester_id"]
            chore.assignment_swap_date = dt_util.as_local(dt_util.now()).date().isoformat()
            chore.assignment_current_child_id = req["requester_id"]
            self.storage.update_chore(chore)
        # Consume the request, exactly as rejection does (#783). Nothing reads a
        # request once it leaves "pending" — both readers filter on it — so
        # keeping it would grow the store forever. The approval stays observable
        # through the event below and the chore's own dated override. `req` is
        # already captured, so the payload survives the removal.
        self.storage.remove_swap_request(req_id)
        self.hass.bus.async_fire(
            "taskmate_swap_approved",
            {
                "chore_id": req["chore_id"],
                "requester_id": req["requester_id"],
                "from_child_id": req.get("from_child_id", ""),
                "timestamp": dt_util.now().isoformat(),
            },
        )
        await self.storage.async_save()
        await self.async_refresh()

    async def async_reject_swap(self, req_id: str) -> None:
        """Reject (and remove) a pending swap request."""
        self.storage.remove_swap_request(req_id)
        await self.storage.async_save()
        await self.async_refresh()

    def chore_deadline(self, chore) -> datetime | None:
        """A reactive chore's deadline as an aware datetime, or None if unset."""
        raw = (getattr(chore, "deadline_at", "") or "").strip()
        if not raw:
            return None
        try:
            parsed = datetime.fromisoformat(raw)
        except (ValueError, TypeError):
            _LOGGER.warning(
                "Chore '%s' has an unparseable deadline_at %r — ignoring it",
                getattr(chore, "name", ""),
                raw,
            )
            return None
        # A naive value came from hand-edited storage; treat it as local time
        # rather than silently comparing across timezones.
        if parsed.tzinfo is None:
            return dt_util.as_local(parsed.replace(tzinfo=dt_util.DEFAULT_TIME_ZONE))
        return dt_util.as_local(parsed)

    def chore_deadline_passed(self, chore, now: datetime | None = None) -> bool:
        """True when this chore had a deadline and it has already gone."""
        deadline = self.chore_deadline(chore)
        if deadline is None:
            return False
        return dt_util.as_local(now or dt_util.now()) > deadline

    async def _async_expire_deadline_chores(self, refresh: bool = True) -> None:
        """Soft-disable reactive chores whose deadline has passed.

        Runs on the 30s poll as well as at midnight — a 30-minute "empty the
        washing machine" chore must not sit on the card until tomorrow.

        ``refresh=False`` is required when calling this from inside
        ``_async_update_data``: that *is* the refresh, and asking the
        coordinator to refresh re-entrantly deadlocks it. The caller there
        builds its snapshot after us anyway, and our save has already bumped
        ``data_version``, so the disabled chore lands in the same tick.
        """
        now = dt_util.now()
        changed = False
        for chore in self.storage.get_chores():
            if not getattr(chore, "enabled", True):
                continue
            if not self.chore_deadline_passed(chore, now):
                continue
            chore.enabled = False
            self.storage.update_chore(chore)
            changed = True
            _LOGGER.info(
                "Reactive chore '%s' expired (deadline %s)",
                chore.name,
                getattr(chore, "deadline_at", ""),
            )
            self.hass.bus.async_fire(
                "taskmate_chore_expired",
                {
                    "chore_id": chore.id,
                    "chore_name": chore.name,
                    "deadline_at": getattr(chore, "deadline_at", ""),
                    "timestamp": now.isoformat(),
                },
            )
        if changed:
            await self.storage.async_save()
            if refresh:
                await self.async_refresh()

    def _apply_speed_bonus(self, chore, base: int, completed_at) -> int:
        """Add a reactive chore's speed bonus when its deadline was beaten."""
        bonus = int(getattr(chore, "speed_bonus_points", 0) or 0)
        if bonus <= 0:
            return base
        deadline = self.chore_deadline(chore)
        if deadline is None or dt_util.as_local(completed_at) > deadline:
            return base
        return base + bonus

    def _apply_time_adjustment(self, chore, base: int, completed_at) -> int:
        """Apply a chore's early-bonus / late-penalty based on completion time."""
        due = getattr(chore, "due_time", "") or ""
        if not due:
            return base
        try:
            dh, dm = (int(x) for x in due.split(":"))
        except (ValueError, AttributeError):
            return base
        t = dt_util.as_local(completed_at)
        if (t.hour * 60 + t.minute) <= (dh * 60 + dm):
            return base + int(getattr(chore, "early_bonus", 0) or 0)
        return max(0, base - int(getattr(chore, "late_penalty", 0) or 0))

    async def async_clone_chore(self, chore_id: str) -> Chore:
        """Duplicate an existing chore (config only), returning the new chore.

        The clone copies every configuration field but gets a fresh id, a
        "(copy)" name, fresh bonus-subtask ids, and a clean runtime state
        (no skip/assignment/calendar-publish carry-over, enabled, nothing
        disabled-for).
        """
        source = self.get_chore(chore_id)
        if not source:
            raise TaskMateError("chore_not_found", chore_id=chore_id)

        data = source.to_dict()
        data.pop("id", None)
        for sub in data.get("bonus_subtasks", []) or []:
            sub.pop("id", None)  # fresh ids for the copied subtasks
        # Reset per-run / ephemeral state so the clone starts clean.
        data["assignment_current_child_id"] = ""
        data["skip_date"] = ""
        data["skip_count"] = 0
        data["assignment_swap_child_id"] = ""
        data["assignment_swap_date"] = ""
        data["publish_calendar_published_dates"] = []
        data["moved_occurrences"] = {}
        data["disabled_for"] = []
        data["enabled"] = True
        data["postponed_from"] = ""

        today = dt_util.as_local(dt_util.now()).date()
        if data.get("schedule_mode") == "one_shot":
            data["created_date"] = today.isoformat()

        clone = Chore.from_dict(data)
        clone.name = f"{source.name} (copy)"

        self.storage.add_chore(clone)
        # Cache today's active child so the card shows it immediately.
        active = self._compute_active_children(clone, today)
        if active and clone.assignment_mode not in ("everyone", "first_come"):
            clone.assignment_current_child_id = active[0]
        await self._publish_chore_to_calendars(clone, today)
        await self.storage.async_save()
        await self.async_refresh()
        return clone

    async def async_bulk_chore_action(
        self, action: str, chore_ids: list[str], assigned_to: list[str] | None = None
    ) -> int:
        """Apply a bulk action to several chores at once. Returns count affected.

        action: "delete" | "enable" | "disable" | "reassign".
        """
        ids = list(dict.fromkeys(chore_ids or []))
        if not ids:
            return 0
        if action not in ("delete", "enable", "disable", "reassign"):
            raise TaskMateError("bulk_unknown_action", action=action)
        count = 0
        for cid in ids:
            chore = self.storage.get_chore(cid)
            if not chore:
                continue
            if action == "delete":
                # The same delete as one at a time (#771): it snapshots for
                # Recently deleted and clears completions, timers, groups,
                # auctions (live ones called off, #999) and the rest. Removing
                # only the chore left its completions behind, so a restore
                # then added them a second time.
                await self.async_remove_chore(cid, refresh=False)
            elif action == "enable":
                chore.enabled = True
                chore.disabled_for = []
                self.storage.update_chore(chore)
            elif action == "disable":
                chore.enabled = False
                self.storage.update_chore(chore)
            elif action == "reassign":
                chore.assigned_to = list(assigned_to or [])
                self.storage.update_chore(chore)
            count += 1
        await self.storage.async_save()
        await self.async_refresh()
        return count

    # The settings "Edit selected" can change on several chores at once (#1174).
    BULK_EDIT_FIELDS: tuple[str, ...] = (
        "points",
        "assigned_to",
        "requires_approval",
        "time_category",
        "schedule_mode",
        "due_days",
        "recurrence",
        "recurrence_day",
        "room",
    )

    async def async_bulk_edit_chores(self, chore_ids: list[str], changes: dict) -> dict:
        """Apply the same settings to several chores at once (#1174).

        Only the fields in ``changes`` are written; everything else on each
        chore stays as it was. Each chore goes through ``async_update_chore``
        like a one-at-a-time edit, so the same rules apply; a chore that
        refuses the change (say, a team chore given a rotation it can't have)
        is left untouched and named in ``skipped``. One save and one refresh
        for the batch (#794).
        """
        unknown = set(changes) - set(self.BULK_EDIT_FIELDS)
        if unknown:
            raise TaskMateError("bulk_edit_unknown_fields", fields=", ".join(sorted(unknown)))
        if not changes:
            return {"count": 0, "skipped": []}
        if "assigned_to" in changes:
            known = {c.id for c in self.storage.get_children()}
            missing = [cid for cid in changes["assigned_to"] if cid not in known]
            if missing:
                raise TaskMateError("bulk_edit_unknown_child", child_id=missing[0])
        if "time_category" in changes:
            periods = {"anytime", *(p["id"] for p in self.get_time_periods())}
            if changes["time_category"] not in periods:
                raise TaskMateError("bulk_edit_unknown_period", period=changes["time_category"])
        count = 0
        skipped: list[str] = []
        for cid in dict.fromkeys(chore_ids or []):
            chore = self.storage.get_chore(cid)
            if not chore:
                continue
            for field, value in changes.items():
                setattr(chore, field, list(value) if isinstance(value, list) else value)
            try:
                await self.async_update_chore(chore, refresh=False)
            except ValueError:
                skipped.append(chore.name)
                continue
            count += 1
        if count:
            await self.storage.async_save()
            await self.async_refresh()
        return {"count": count, "skipped": skipped}

    async def async_approve_chores_bulk(
        self, completion_ids: list[str] | None = None, rating: int | None = None
    ) -> int:
        """Approve several pending chore completions at once. Returns count approved.

        If completion_ids is given, only those (still-pending) completions are
        approved. If None/empty, every currently-unapproved completion is approved.
        Reuses async_approve_chore so all award/badge/quest/celebration side-effects
        match single approval exactly.

        Each approval is told not to refresh (#794). ``async_approve_chore``
        normally ends in a full coordinator rebuild plus a state write for every
        TaskMate entity, which at ~0.13s a time made a 60-chore Approve All block
        the websocket call for ~8s with nothing pushed to the frontend meanwhile —
        the panel and the approvals card sit unchanged for that whole window, so
        the button reads as broken. The batch refreshes once at the end instead.
        Safe because the per-approval side-effects (badges, quests, challenges,
        the all-done check) all read `storage` directly, never `self.data`.

        ``rating`` (#927) applies the same 1-3 star quality rating to every
        approval in the batch; see ``async_approve_chore``.
        """
        # Oldest first, whatever order the caller sent: a streak only moves
        # forward, so approving the newest day first would leave out the older
        # ones (#1419). Dupes and anything not currently pending drop out.
        wanted = set(completion_ids or [])
        pending = [c for c in self.storage.get_completions() if not c.approved and (not wanted or c.id in wanted)]
        targets = [c.id for c in sorted(pending, key=lambda c: c.completed_at)]
        rated = {"rating": rating} if rating is not None else {}
        count = 0
        for cid in targets:
            await self.async_approve_chore(cid, refresh=False, **rated)
            count += 1
        if count:
            await self.async_refresh()
        return count

    async def async_add_chores_bulk(
        self,
        chore_names: list[str],
        points: int = 10,
        icon: str = "",
        due_days: list[str] | None = None,
        assigned_to: list[str] | None = None,
        requires_approval: bool = True,
        time_category: str = "anytime",
        claim_allowance_minutes: int = 0,
        daily_limit: int = 1,
        schedule_mode: str = "specific_days",
        completion_sound: str = "coin",
        visibility_entity: str = "",
        visibility_state: str = "on",
        visibility_operator: str = "equals",
        depends_on: list[str] | None = None,
        difficulty: str = "medium",
        expires_on: str = "",
        due_time: str = "",
        early_bonus: int = 0,
        late_penalty: int = 0,
        require_photo: bool = False,
        room: str = "",
    ) -> list[Chore]:
        """Add multiple chores at once with shared settings."""
        chores = []
        for name in chore_names:
            name = name.strip()
            if not name:
                continue
            chore = Chore(
                name=name,
                points=points,
                description="",
                icon=icon,
                # Each chore gets its own copy of every list.
                due_days=list(due_days or []),
                assigned_to=list(assigned_to or []),
                depends_on=list(depends_on or []),
                requires_approval=requires_approval,
                time_category=time_category,
                claim_allowance_minutes=max(0, int(claim_allowance_minutes or 0)),
                daily_limit=daily_limit,
                schedule_mode=schedule_mode,
                completion_sound=completion_sound,
                visibility_entity=visibility_entity,
                visibility_state=visibility_state,
                visibility_operator=visibility_operator,
                difficulty=difficulty,
                expires_on=expires_on,
                due_time=due_time,
                early_bonus=early_bonus,
                late_penalty=late_penalty,
                require_photo=require_photo,
                room=clean_chore_room(room),
            )
            self.storage.add_chore(chore)
            chores.append(chore)

        if chores:
            await self.storage.async_save()
            await self.async_refresh()
        return chores

    async def async_update_chore(self, chore: Chore, *, refresh: bool = True) -> None:
        """Update a chore.

        ``refresh=False`` leaves the save and the coordinator rebuild to the
        caller, so a batch (the week planner) pays for one of each (#794).
        """
        # Checked before storage is touched so a refused edit changes nothing.
        team_error = teamwork_config_error(
            getattr(chore, "team_size", 0),
            assignment_mode=getattr(chore, "assignment_mode", "everyone"),
            open_ended=bool(getattr(chore, "open_ended", False)),
            task_type=getattr(chore, "task_type", "standard") or "standard",
            team_points_mode=getattr(chore, "team_points_mode", "each"),
        )
        if team_error:
            raise team_error if isinstance(team_error, Exception) else ValueError(team_error)
        # A choice-set member must stay a plain "everyone" chore (#1259):
        # mandatory would make one job count twice at the end of the day, and
        # rotation / first-come would count a chore the child may not have.
        for cs in self.storage.get_choice_sets():
            if chore.id in cs.chore_ids and self._choice_set_member_problem(chore):
                raise TaskMateError("choice_set_member_locked", name=chore.name, set=cs.name)
        # Set times (several times a day): checked here so every way of
        # editing a chore (panel, services, import) gets the same rules.
        stored = self.storage.get_chore(chore.id)
        chore.times = validate_chore_times(
            [t.to_dict() if isinstance(t, ChoreTime) else t for t in (getattr(chore, "times", None) or [])],
            existing=list(getattr(stored, "times", None) or []) if stored is not None else None,
            task_type=getattr(chore, "task_type", "standard") or "standard",
            open_ended=bool(getattr(chore, "open_ended", False)),
            quantity_unit=getattr(chore, "quantity_unit", "") or "",
            team_size=int(getattr(chore, "team_size", 0) or 0),
        )
        chore.times_bonus = max(0, int(getattr(chore, "times_bonus", 0) or 0)) if chore.times else 0
        # Multipart chore steps (#1253), same rule for every way in.
        chore.steps = validate_chore_steps(
            [s.to_dict() if isinstance(s, ChoreStep) else s for s in (getattr(chore, "steps", None) or [])],
            task_type=getattr(chore, "task_type", "standard") or "standard",
            has_times=bool(chore.times),
        )
        # Training mode: 0 (off) to MAX_TRAINING_TIMES, whatever came in.
        chore.training_times = self.training_times(chore)
        # Skill tracks: a skill that exists, and a level only with a skill.
        self.normalise_chore_skill(chore)
        # AI photo check: only on a chore that needs a photo.
        chore.ai_photo_check = bool(getattr(chore, "ai_photo_check", False)) and bool(
            getattr(chore, "require_photo", False)
        )
        # Trimmed and cut the same way whichever way the room came in.
        chore.room = clean_chore_room(getattr(chore, "room", ""))
        today = dt_util.as_local(dt_util.now()).date()
        # Capture pre-update state before storage is mutated below.
        existing = self.storage.get_chore(chore.id)
        prev_entities = list(getattr(existing, "publish_calendar_entities", []) or []) if existing else []
        prev_name = (existing.name if existing else "") or ""
        prev_images = {
            (getattr(existing, key, "") or "") for key in ("image_url", "reference_image_url") if existing
        } - {""}
        # An alternating chore with no anchor starts its rotation today with the
        # first child in the pool when it has just been switched to alternating
        # (#1172) or given a rotation period (#1171), which counts whole
        # weeks/months from the anchor. One that was already alternating keeps
        # counting from the fixed fallback so an unrelated edit doesn't
        # reshuffle whose turn it is.
        if (
            getattr(chore, "assignment_mode", "everyone") == "alternating"
            and not getattr(chore, "assignment_rotation_anchor", "")
            and (
                getattr(existing, "assignment_mode", "") != "alternating"
                or getattr(chore, "assignment_rotation_period", "")
            )
        ):
            # An occurrence moved onto today counts from its original day (#1430).
            chore.assignment_rotation_anchor = self.occurrence_origin(chore, today).isoformat()
        # Persist the incoming chore so _compute_daily_assignments sees the
        # latest pool / mode / etc. when applying group policies.
        self.storage.update_chore(chore)
        daily = self._compute_daily_assignments(today)
        if getattr(chore, "assignment_mode", "everyone") != "everyone":
            chore.assignment_current_child_id = daily.get(chore.id, "")
        else:
            chore.assignment_current_child_id = ""
        # Any edit to a chore with calendar publishing can shift which dates
        # project to which child (new assignment_mode, anchor, due_days,
        # recurrence, rename, time_category, entity list, etc.), so purge the
        # entire horizon from both the old and new calendar sets and let the
        # following publish pass re-write the projection.
        new_entities = list(chore.publish_calendar_entities or [])
        cleanup_entities = list({*prev_entities, *new_entities})
        if cleanup_entities:
            # Pass both the previous and current names so cleanup can fall back
            # to summary-prefix matching when an integration's get_events
            # response omits the description marker we use as primary key.
            extra_prefixes = []
            if prev_name and prev_name != chore.name:
                extra_prefixes.append(f"{prev_name} — ")
            extra_prefixes.append(f"{chore.name} — ")
            await self._cleanup_chore_from_calendars(
                chore,
                cleanup_entities,
                today,
                summary_prefixes=extra_prefixes,
            )
        self.storage.update_chore(chore)
        # Training switched off drops the counts kept for it.
        self.training_on_chore_updated(chore)
        # Replacing or clearing the picture orphans the old file; delete it —
        # unless a clone still shows it (#768).
        # The same goes for the reference picture of a job done well.
        for prev_image in prev_images - {chore.image_url or "", getattr(chore, "reference_image_url", "") or ""}:
            await self._async_release_image(prev_image, excluding_chore_id=chore.id)
        await self._publish_chore_to_calendars(chore, today)
        if refresh:
            await self.storage.async_save()
            await self.async_refresh()

    async def _async_release_image(self, image_url: str, *, excluding_chore_id: str = "") -> None:
        """Delete a chore image file, but only if nothing else still shows it.

        `async_clone_chore` copies `image_url` straight from the source, so two
        chores routinely share one file on disk. Unlinking on the first delete
        or re-picture would leave the other chore rendering a broken image
        (#768). `excluding_chore_id` skips the chore being edited or removed —
        on the update path storage already holds its new value, and on the
        remove path it is about to go, so neither counts as a reference.
        """
        if not image_url:
            return
        for other in self.storage.get_chores():
            if other.id == excluding_chore_id:
                continue
            if image_url in (getattr(other, "image_url", "") or "", getattr(other, "reference_image_url", "") or ""):
                return
        # A recently deleted chore can still be restored with its picture, and
        # a reward picture can share the file too.
        if image_url in self._trash_images() or any(r.image_url == image_url for r in self.storage.get_rewards()):
            return
        await images.async_delete_image(self.hass, image_url)

    async def async_remove_chore(self, chore_id: str, *, keep_deleted: bool = True, refresh: bool = True) -> None:
        """Remove a chore and all associated data.

        ``keep_deleted=False`` is for chores TaskMate raised and retires itself
        (a shopping-list job whose item left the list): nobody deleted them, so
        they don't belong in Recently deleted. ``refresh=False`` leaves the
        coordinator refresh to a caller removing several at once.
        """
        existing = self.storage.get_chore(chore_id)
        if existing is not None and getattr(existing, "publish_calendar_entities", []):
            await self._cleanup_chore_from_calendars(existing)
        # Kept for 7 days so it can be restored. Its picture stays on disk
        # with the snapshot and goes when the snapshot is purged.
        if keep_deleted:
            self._snapshot_chore(chore_id)
        evidence = [c.photo_url for c in self.storage.get_completions() if c.chore_id == chore_id and c.photo_url]
        self.storage.remove_chore(chore_id)
        self.storage.remove_completions_for_chore(chore_id)
        self.storage.remove_last_completed_for_chore(chore_id)
        self.storage.remove_weekly_target_bonuses(chore_id=chore_id)
        # Strip chore from any task group it belonged to.
        self.storage.remove_chore_from_task_groups(chore_id)
        # Drop queued scheduled changes (#675) — nothing left to apply them to.
        self.storage.remove_scheduled_changes_for_chore(chore_id)
        # Drop pending swap requests (#785), else they sit in the parent's
        # approval queue forever showing "?" for the chore that no longer exists.
        self.storage.remove_swap_requests_for_chore(chore_id)
        # Teamwork joins (#928) belong to the occurrence of a chore that's gone.
        self.storage.remove_team_joins_for_chore(chore_id)
        # So are the steps ticked on it today (#1253).
        self.storage.remove_step_progress_for_chore(chore_id)
        # And the handover note waiting on it.
        self.storage.remove_handover_note(chore_id)
        # And how far each child had got with learning it.
        self.storage.remove_training_for_chore(chore_id)
        # A running or paused timer on it goes now, not at the midnight sweep.
        # Not snapshotted, so a restore never brings a stale timer back (#771).
        self.storage.remove_timed_sessions_for_chore(chore_id)
        # Its auctions (#982) go with it; live ones are called off (#999).
        called_off = self.remove_chore_from_auctions(chore_id)
        # Remove chore from children's chore_order lists
        for child in self.storage.get_children():
            if chore_id in child.chore_order:
                child.chore_order.remove(chore_id)
                self.storage.update_child(child)
        # Its Can do / Practising / Later marks (#1262) go with it.
        self.chore_stage_cleanup(chore_id)
        await self.storage.async_save()
        if evidence:
            await photos.async_delete_photos_if_unreferenced(self.hass, self.storage, evidence)
        if refresh:
            await self.async_refresh()
        for auction, bidders in called_off:
            await self._async_tell_bidders_called_off(auction, bidders)

    def get_chore(self, chore_id: str) -> Chore | None:
        """Get a chore by ID."""
        return self.storage.get_chore(chore_id)

    async def async_skip_chore(self, chore_id: str) -> Chore:
        """Advance today's rotation pointer past the current assignee.

        Ephemeral: the skip applies only today. Tomorrow's midnight refresh
        clears `skip_date` / `skip_count` so the rotation resumes its normal
        schedule. Skip creates no completion record; the pool-wide daily_limit
        count is unaffected.
        """
        chore = self.storage.get_chore(chore_id)
        if not chore:
            raise TaskMateError("chore_unknown", chore_id=chore_id)
        mode = getattr(chore, "assignment_mode", "everyone")
        if mode == "everyone":
            raise TaskMateError("skip_everyone_mode")

        # Reject skipping a sticky group follower — the group would drift.
        group = self.storage.get_task_group_for_chore(chore_id)
        if group and group.policy == "sticky" and group.chore_ids and group.chore_ids[0] != chore_id:
            raise TaskMateError("skip_sticky_follower")

        pool = self._chore_assignment_pool(chore)
        if len(pool) <= 1:
            raise TaskMateError("skip_pool_too_small")

        today = dt_util.as_local(dt_util.now()).date()
        today_iso = today.isoformat()

        # Reset stale skip state.
        if getattr(chore, "skip_date", "") != today_iso:
            chore.skip_date = today_iso
            chore.skip_count = 0

        # A skip is a deliberate move of today's assignee, so it supersedes any
        # approved swap — otherwise the swap override would keep winning and the
        # skip would silently do nothing.
        chore.assignment_swap_child_id = ""
        chore.assignment_swap_date = ""

        # Cyclical: A → B → … → unassigned → back to A.
        # skip_count < pool_size  → advance to next child
        # skip_count == pool_size → unassigned (no child today)
        # skip_count >  pool_size → reset to 0, back to original assignee
        if chore.skip_count >= len(pool):
            chore.skip_count = 0
        else:
            chore.skip_count += 1

        self.storage.update_chore(chore)

        if chore.skip_count == len(pool):
            chore.assignment_current_child_id = ""
        else:
            daily = self._compute_daily_assignments(today)
            chore.assignment_current_child_id = daily.get(chore_id, "")

        self.storage.update_chore(chore)

        # Propagate to sticky followers (their cached current_child_id shifts
        # when the leader shifts).
        if group and group.policy == "sticky" and group.chore_ids and group.chore_ids[0] == chore_id:
            for follower_id in group.chore_ids[1:]:
                follower = self.storage.get_chore(follower_id)
                if not follower:
                    continue
                desired = daily.get(follower_id, "")
                if getattr(follower, "assignment_current_child_id", "") != desired:
                    follower.assignment_current_child_id = desired
                    self.storage.update_chore(follower)

        await self.storage.async_save()
        await self.async_refresh()
        return chore

    async def async_set_chore_manual_start(self, chore_id: str, child_id: str) -> Chore:
        """Set the chore's rotation to start with the given child today.

        - alternating: reorder `assigned_to` so the chosen child is day-0, and
          reset the rotation anchor to today (or to the original day of an
          occurrence that was moved onto today).
        - random / balanced: override today's cached assignment only; the
          deterministic hash takes over tomorrow.
        """
        chore = self.storage.get_chore(chore_id)
        if not chore:
            raise TaskMateError("chore_unknown", chore_id=chore_id)
        mode = getattr(chore, "assignment_mode", "everyone")
        if mode == "everyone":
            raise TaskMateError("manual_start_everyone_mode")

        pool = self._chore_assignment_pool(chore)
        if child_id not in pool:
            raise TaskMateError("manual_start_not_in_pool", child_id=child_id)

        today = dt_util.as_local(dt_util.now()).date()

        if mode == "alternating":
            # Reorder only when assigned_to is explicit; fallback pool ordering
            # matches storage.get_children() order, which we preserve by
            # materializing assigned_to to the full pool here.
            chore.assigned_to = [child_id] + [c for c in pool if c != child_id]
            # An occurrence moved onto today counts from its original day (#1430).
            chore.assignment_rotation_anchor = self.occurrence_origin(chore, today).isoformat()

        # Any previous skip or approved swap is wiped — manual start is an
        # explicit reset, and a lingering swap override would outrank the
        # child the parent just picked.
        chore.skip_date = ""
        chore.skip_count = 0
        chore.assignment_swap_child_id = ""
        chore.assignment_swap_date = ""

        chore.assignment_current_child_id = child_id

        self.storage.update_chore(chore)
        await self.storage.async_save()
        await self.async_refresh()
        return chore

    async def async_complete_chore(
        self,
        chore_id: str,
        child_id: str,
        as_parent: bool = False,
        photo_url: str = "",
        note: str = "",
        suggested_points: int = 0,
        quantity: int = 0,
        time_id: str = "",
        handover_note: str = "",
    ) -> ChoreCompletion | None:
        """Mark a chore as completed by a child.

        ``handover_note`` is the child's optional note for whoever has the
        chore next. It only counts on a chore with handover notes on.

        A chore with set times is ticked off one time at a time: ``time_id``
        names the time, or it's whichever one is open now. A child can only
        tick a time while it's open; each time once a day.

        When ``as_parent`` is True the completion auto-approves (the parent is the
        approver) and points are awarded immediately, even for approval-required
        chores. All eligibility validations below still apply.

        Expected "soft" rejections (daily limit reached, first-come race lost,
        rotation not-your-turn / already done today, chore not available yet) are
        normal control flow — they log at debug and return ``None`` rather than
        raising, so they don't spam the HA log at ERROR. Only genuinely bad input
        (unknown chore/child) raises.
        """
        chore = self.get_chore(chore_id)
        if not chore:
            raise TaskMateError("chore_not_found", chore_id=chore_id)

        child = self.get_child(child_id)
        if not child:
            raise TaskMateError("child_not_found", child_id=child_id)

        # A timed chore is finished by stopping its timer, which works out the
        # pay. A parent may still tick it off for the child.
        if not as_parent and getattr(chore, "task_type", "standard") == "timed":
            raise TaskMateError("chore_use_timer", name=chore.name)

        # Security: photo_url must be one of OUR upload URLs
        # (/api/taskmate/photo/<uuid>.<ext>). The service accepts it as a free
        # string, so reject foreign/crafted values (e.g. "javascript:..." or an
        # external https URL) before they are stored and later rendered into an
        # href/src in the parent's approval views. An invalid value is dropped to
        # "" — which also means it can't satisfy a require_photo chore below.
        if photo_url and not photos.is_taskmate_photo_url(photo_url):
            _LOGGER.warning(
                "Ignoring invalid photo_url for chore %s (not a TaskMate photo URL)",
                chore_id,
            )
            photo_url = ""
        if photo_url and photos.is_photo_in_use(self.storage, photo_url):
            _LOGGER.warning("Ignoring photo_url for chore %s: that photo is already another submission's", chore_id)
            photo_url = ""

        # The note and the suggested points are typed by a child, so bound both
        # before they reach storage: an unbounded note bloats the store and the
        # sensor attribute slice, and the suggestion is only ever a hint for the
        # parent. Over-long notes are truncated rather than refused — losing a
        # child's tail end beats refusing their chore.
        note = (note or "").strip()[:CHORE_NOTE_MAX_LENGTH]
        try:
            suggested_points = int(suggested_points or 0)
        except (TypeError, ValueError):
            suggested_points = 0
        suggested_points = min(max(0, suggested_points), CHORE_SUGGESTED_POINTS_MAX)
        # The handover note is a child's text for another child to read: one
        # plain line, cut to length. Dropped on a chore that doesn't hand over.
        handover_note = clean_handover_note(handover_note) if chore_hands_over(chore) else ""

        now = dt_util.now()
        today = dt_util.as_local(now).date()

        # Rotation modes (first_come / alternating / random / balanced) share a
        # SINGLE daily quota across the whole pool. Enforce it here at completion
        # time, not just in the card UI — otherwise a caller can award every pool
        # member by completing the chore once per child_id (one call each).
        assignment_mode = getattr(chore, "assignment_mode", "everyone")
        # A make-it-right offer is this child's own job, outside any rotation.
        if assignment_mode != "everyone" and self.open_redemption_for(chore.id, child_id) is None:
            if self._is_rotation_done_today(chore):
                _LOGGER.debug(
                    "complete_chore no-op: '%s' already completed today (rotation quota filled)",
                    chore.name,
                )
                return None
            # A child may only complete the chore when they are today's active
            # assignee. Parents (as_parent) may complete on behalf of any pool
            # member — e.g. ticking it off for the off-rotation child. first_come
            # keeps its competitive semantics (every pool member may race).
            if (
                not as_parent
                and assignment_mode != "first_come"
                and child_id not in self._compute_active_children(chore)
            ):
                _LOGGER.debug(
                    "complete_chore no-op: '%s' not assigned to %s today",
                    chore.name,
                    child.name,
                )
                return None

        # School terms: a chore that is off today because of its "School terms"
        # choice can't be done today, by the child or for them, and the caller
        # is told why. A make-it-right offer is the one thing that outranks it,
        # as it does in is_chore_available_for_child.
        if term_hidden(self, chore) and self.open_redemption_for(chore.id, child_id) is None:
            raise TaskMateError(
                "chore_term_time_only" if chore_term_mode(chore) == "term" else "chore_holidays_only",
                name=chore.name,
            )

        # Chores were historically only filtered by the child card (see
        # get_due_chores_for_child), so a crafted service / entity / Dev Tools
        # call could complete one that is disabled, not scheduled today, or
        # assigned to a different child. Enforce the same eligibility the card
        # uses, server-side, for EVERY schedule mode — the `assigned_to`
        # membership test lives in _is_chore_completable_by_child, so gating
        # this on specific_days left recurring/one_shot chores unchecked.
        # Parents completing on behalf are the authority and stay exempt (the
        # recurrence/one-shot window below still applies to them).
        if not as_parent and not self._is_chore_completable_by_child(chore, child_id):
            _LOGGER.debug(
                "complete_chore no-op: '%s' not eligible for %s today (assignment/schedule/availability)",
                chore.name,
                child.name,
            )
            return None

        # Check recurrence window for Mode B chores
        if getattr(chore, "schedule_mode", "specific_days") == "recurring" and not self.is_chore_available_for_child(
            chore, child_id, ignore_assignment=as_parent
        ):
            _LOGGER.debug(
                "complete_chore no-op: '%s' not available yet (recurrence window)",
                chore.name,
            )
            return None

        # Check availability for one-shot chores
        if getattr(chore, "schedule_mode", "specific_days") == "one_shot" and not self.is_chore_available_for_child(
            chore, child_id, ignore_assignment=as_parent
        ):
            _LOGGER.debug(
                "complete_chore no-op: '%s' not available (one-shot done or expired)",
                chore.name,
            )
            return None

        # Set times: resolve which time this ticks off. Each time is once a
        # day and only while open (parents may tick any time not yet done),
        # which replaces the daily limit below.
        set_time = None
        if chore_has_times(chore):
            set_time = self.resolve_set_time(chore, child_id, time_id, now, as_parent=as_parent)
            if set_time is None:
                _LOGGER.debug(
                    "complete_chore no-op: '%s' has no open set time left for %s",
                    chore.name,
                    child.name,
                )
                return None

        # Check daily limit (only count parent completions, not bonus sub-tasks).
        # A completion an inspection sent back to redo (#981) no longer counts.
        all_completions = self.storage.get_completions() if set_time is None else []
        redo_ids = self.inspection_redo_completion_ids()
        todays_completions_count = 0
        for comp in all_completions:
            if comp.id in redo_ids:
                continue
            if (
                comp.chore_id == chore_id
                and self._counts_toward_child_quota(chore, comp.child_id, child_id, getattr(comp, "for_child_id", ""))
                and not comp.bonus_subtask_id
            ):
                comp_dt = comp.completed_at
                if isinstance(comp_dt, str):
                    try:
                        comp_dt = datetime.fromisoformat(comp_dt)
                    except (ValueError, TypeError):
                        continue
                if isinstance(comp_dt, datetime):
                    comp_dt = dt_util.as_local(comp_dt)
                    if comp_dt.date() == today:
                        todays_completions_count += 1

        daily_limit = getattr(chore, "daily_limit", 1)
        if set_time is None and todays_completions_count >= daily_limit:
            _LOGGER.debug(
                "complete_chore no-op: daily limit reached for '%s' (%d/%d today)",
                chore.name,
                todays_completions_count,
                daily_limit,
            )
            return None

        # Weekly target (#883): the same cap one level up. Parents completing on
        # behalf are bound by it too — the quota is the point of the chore, and
        # the daily limit above already treats them the same way.
        if self.weekly_target_met(chore, child_id):
            _LOGGER.debug(
                "complete_chore no-op: weekly target reached for '%s' (%d/%d this week)",
                chore.name,
                self.weekly_completion_count(chore_id, child_id),
                getattr(chore, "weekly_target", 0),
            )
            return None

        # Minimum days between completions (#1267). Parents are held to it too,
        # like the weekly target: the rest between goes is the point of the chore.
        rest_until = self.min_gap_rest_until(chore, child_id, today)
        if rest_until is not None:
            _LOGGER.debug(
                "complete_chore no-op: '%s' is resting for %s until %s",
                chore.name,
                child.name,
                rest_until.isoformat(),
            )
            return None

        # Multipart chores (#1253): a child's completion only counts once every
        # step is ticked. Enforced here rather than only in the card, so the
        # button entity, an NFC tag or Dev Tools can't skip the checklist.
        # Parents completing on behalf are the authority and stay exempt.
        if not as_parent and self.chore_steps_outstanding(chore, child_id, now):
            raise TaskMateError("chore_steps_incomplete", name=chore.name)
        # A photo-required chore always goes through parent approval (unless a
        # parent is completing on behalf), so the evidence gets reviewed.
        requires_photo = bool(getattr(chore, "require_photo", False))
        # A child cannot complete a photo-required chore without attaching a photo.
        # Enforced here (not just in the card) so the per-chore button entity,
        # automations and Dev Tools can't bypass it. Parents-on-behalf are exempt
        # — they are the reviewer. ValueError is surfaced as a clean
        # ServiceValidationError by the service layer.
        if requires_photo and not as_parent and not (photo_url or "").strip():
            raise TaskMateError("chore_photo_required")
        # An open-ended chore is a placeholder for unlisted work, so the note IS
        # the chore — without it the parent has nothing to review. Same shape as
        # the photo gate above: enforced here rather than only in the card, so
        # the button entity, automations and Dev Tools can't bypass it.
        is_open_ended = bool(getattr(chore, "open_ended", False))
        if is_open_ended and not as_parent and not note:
            raise TaskMateError("chore_note_required")
        # Quantity chores ("read 20 pages"): the child says how many, and the
        # chore's points are per unit. A parent ticking it without a number
        # counts one; a child has to say.
        quantity = self.chore_quantity(chore, quantity, as_parent=as_parent)
        # Teamwork chores (#928): this tap joins the day's occurrence. Only the
        # join that fills the team records anything — a completion for every
        # participant at once — so a lone join returns None like the other
        # soft outcomes above. Every gate above has already run for the joiner.
        if self.teamwork_size(chore):
            return await self._async_join_team_chore(chore, child, now, as_parent=as_parent, photo_url=photo_url)
        # Open-ended completions always go to a parent: the child suggested the
        # point value, so self-awarding it would let them set their own pay.
        # A grown-up's own completion never waits for approval (#1061).
        # An uncapped quantity chore is the same: the child picked the number.
        uncapped_quantity = bool(quantity) and not int(getattr(chore, "quantity_max", 0) or 0)
        auto_approve = (
            as_parent
            or child.is_adult
            or (
                not self.chore_needs_approval(chore, child)
                and not requires_photo
                and not is_open_ended
                and not uncapped_quantity
            )
        )
        # Won at auction (#982): the winner is paid their winning bid for this
        # occurrence instead of the chore's own points — exactly what they bid.
        auction_price = self.auction_price_for(chore, child_id, today)
        if auction_price is not None:
            effective_points = auction_price
        else:
            effective_points = self._apply_roulette_multiplier(
                chore,
                child_id,
                self._apply_speed_bonus(
                    chore,
                    self._apply_time_adjustment(
                        chore, self.effective_chore_points(chore, quantity, set_time=set_time), now
                    ),
                    now,
                ),
            )
        # Redoing a chore an inspection sent back (#981): the original
        # completion's points stand, so this one earns nothing extra. It still
        # goes through the normal approval path.
        redo = self._inspection_redo_for(chore.id, child_id)
        if redo is not None:
            effective_points = 0
        completion = await self._async_record_completion(
            chore,
            child,
            now,
            auto_approve=auto_approve,
            points=effective_points,
            as_parent=as_parent,
            photo_url=photo_url,
            note=note,
            suggested_points=suggested_points,
            quantity=quantity,
            # A won auction pays exactly the bid.
            boostable=auction_price is None,
            time_id=set_time.id if set_time is not None else "",
            handover_note=handover_note,
            # Nor does a won auction or an inspection redo earn the early-bird bonus.
            # (The green bonus follows the same switch.)
            early_bird=auction_price is None and redo is None,
            # A redo is the same chore again, and a parent ticking it for the
            # child is not the child working through their list.
            combo=redo is None and not as_parent,
        )
        if redo is not None:
            self._inspection_on_redo_recorded(redo, completion.id)
        # Handover notes: keep, replace or clear the chore's note. Saved and
        # refreshed by _async_after_completions below.
        self._handover_on_completion(chore, completion)
        if auction_price is None and hasattr(self, "_roulette_mark_used"):
            self._roulette_mark_used(chore, child_id, completion.id)
        await self._async_after_completions(
            chore,
            # An open-ended chore has no points of its own, so quote the
            # child's own estimate — otherwise every one of these pushes
            # announces "+0" (#832).
            [
                (
                    child,
                    completion,
                    0
                    if redo is not None
                    else auction_price
                    if auction_price is not None
                    else (
                        completion.suggested_points
                        if is_open_ended
                        else completion.submitted_points
                        if quantity or set_time is not None
                        else chore.points
                    ),
                )
            ],
            auto_approve=auto_approve,
        )
        return completion

    def needs_parent_price(self, completion, chore) -> bool:
        """True when only a parent may put a price on this completion.

        An open-ended chore has no price of its own: the child only suggested
        one (#832). An uncapped quantity chore is the same thing in another
        shape — it pays ``points × quantity`` and the child picked the
        quantity — so once more than one unit is claimed nothing automatic
        (the auto-approve timer, a sibling's "looks done") may pay it at the
        promised price. ``async_complete_chore`` already sends both to a
        parent; this keeps the automatic approvers on the same rule. A
        completion whose chore has gone has no price at all.
        """
        if chore is None or getattr(chore, "open_ended", False):
            return True
        quantity = int(getattr(completion, "quantity", 0) or 0)
        if quantity > 1 and (getattr(chore, "quantity_unit", "") or "").strip():
            return not int(getattr(chore, "quantity_max", 0) or 0)
        return False

    def chore_quantity(self, chore, quantity: Any, *, as_parent: bool = False) -> int:
        """The units counted for a quantity chore, capped; 0 for any other chore.

        Raises ValueError when a child submits a quantity chore without saying
        how many — like the photo and note gates, enforced here so the button
        entity, automations and Dev Tools can't skip it.
        """
        if not (getattr(chore, "quantity_unit", "") or "").strip():
            return 0
        if getattr(chore, "open_ended", False) or getattr(chore, "task_type", "standard") == "timed":
            return 0
        try:
            units = int(quantity or 0)
        except (TypeError, ValueError):
            units = 0
        if units < 1:
            if not as_parent:
                raise TaskMateError("chore_quantity_required", unit=chore.quantity_unit)
            units = 1
        cap = int(getattr(chore, "quantity_max", 0) or 0)
        if cap:
            units = min(units, cap)
        return min(units, MAX_QUANTITY)

    async def _async_record_completion(
        self,
        chore,
        child,
        now,
        *,
        auto_approve: bool,
        points: int,
        as_parent: bool = False,
        photo_url: str = "",
        note: str = "",
        suggested_points: int = 0,
        backdated: bool = False,
        quantity: int = 0,
        boostable: bool = True,
        time_id: str = "",
        handover_note: str = "",
        early_bird: bool = True,
        combo: bool = True,
    ) -> ChoreCompletion:
        """Store one completion and, when auto-approved, pay it.

        ``boostable`` lets an active boost window multiply ``points``. Off for
        a job logged for an earlier day and for a won auction's fixed price.

        ``early_bird`` lets the completion earn the chore's early-bird bonus
        when ``now`` is before its time. Never for a job logged afterwards for
        an earlier day: nobody marked that one done early. The green bonus
        follows the same rule, judged by the green source at ``now``.

        ``combo`` lets the completion be a link in the child's combo chain.
        Never for a parent's tick on the child's behalf or a job logged
        afterwards: the chain is for chores the child marks done themselves.

        The part of completing a chore that is per child. The caller has already
        run every eligibility gate and then calls _async_after_completions once
        for the whole batch (one child normally, a whole team for #928).

        ``backdated`` is a parent logging a job for an earlier day: ``now`` is
        then that day's timestamp. It is paid for that day (weekend and birthday
        bonuses follow the day) but leaves the streak alone, and only moves the
        recurrence window forward, never back.
        """
        boost_mult, boost_stacked = 0.0, False
        if boostable and not backdated and hasattr(self, "apply_boost"):
            points, boost_mult, boost_stacked = self.apply_boost(chore, child, points, now)
        completion = ChoreCompletion(
            chore_id=chore.id,
            child_id=child.id,
            completed_at=now,
            approved=auto_approve,
            points_awarded=points if auto_approve else 0,
            submitted_points=points,
            photo_url=photo_url or "",
            note=note,
            suggested_points=suggested_points,
            # A child's own submission may be taken back inside the undo
            # window (#918); one a parent made on their behalf may not, and
            # nothing made while the window is 0 (off) ever can.
            child_undo_allowed=not as_parent and undo_window_seconds(self.storage) > 0,
            backdated=backdated,
            quantity=quantity,
            boost_multiplier=boost_mult,
            boost_stacked=boost_stacked,
            time_id=time_id,
            handover_note=handover_note,
            early_bird_points=(
                self.early_bird_points_for(chore, child, now)
                if early_bird and not backdated and hasattr(self, "early_bird_points_for")
                else 0
            ),
            green_bonus_points=(
                self.green_bonus_points_for(chore, child, now)
                if early_bird and not backdated and hasattr(self, "green_bonus_points_for")
                else 0
            ),
        )
        if combo and not as_parent and not backdated and hasattr(self, "combo_stamp"):
            completion.combo_id, completion.combo_points = self.combo_stamp(chore, child, now)
        # Training mode: a go made while the child is still learning the chore.
        self.training_on_submitted(chore, child, completion)

        # Record the completion before awarding anything. Awarding can suspend
        # (a level-up or streak milestone sends a notification), and the
        # daily-limit check above counts stored completions — so with the write
        # last, two calls that arrive together could both pass the check and
        # both be paid. Writing the marker first closes that window.
        self.storage.add_completion(completion)
        # Done inside the claim allowance: an open mandatory miss no longer
        # stands (#1326). Saved and refreshed by _async_after_completions.
        self.clear_mandatory_miss_on_completion(chore, completion)

        if auto_approve:
            if backdated:
                total_awarded = await self._award_points(
                    child,
                    points,
                    completion_date=dt_util.as_local(now).date(),
                    skip_streak=True,
                    chore_id=chore.id,
                )
            else:
                total_awarded = await self._award_points(
                    child,
                    points,
                    chore_id=chore.id,
                    # A set time only moves the streak once the day's times are all done.
                    **({"skip_streak": True} if self.set_time_skips_streak(chore, completion) else {}),
                    # A boost that replaced the weekend/birthday bonuses.
                    **({"special_bonuses": False} if boost_mult and not boost_stacked else {}),
                )
            completion.approved = True
            completion.approved_at = dt_util.now()
            completion.points_awarded = total_awarded
            # An open loan takes its share of the chore's points.
            self._loan_repay_from_completion(child, completion, chore)
            self.storage.update_completion(completion)
            await self._async_pay_weekly_target_bonus(chore, child, completion)
            await self._async_pay_set_times_bonus(chore, child, completion)
            if completion.early_bird_points:
                await self._async_pay_early_bird_bonus(chore, child, completion)
            if completion.combo_id:
                await self._async_pay_combo_bonus(child, completion)
            if completion.green_bonus_points:
                await self._async_pay_green_bonus(chore, child, completion)
            await self._async_redeem_penalty(chore, child, completion)
            self.training_on_approved(completion)
            self.skills_on_approved(completion)

        self.hass.bus.async_fire(
            "taskmate_chore_completed",
            {
                "child_id": child.id,
                "child_name": child.name,
                "chore_id": chore.id,
                "chore_name": chore.name,
                "points": points,
                "difficulty": getattr(chore, "difficulty", "medium"),
                **({"time_id": time_id, "label": set_time_label(chore, time_id)} if time_id else {}),
                "timestamp": now.isoformat() if backdated else dt_util.now().isoformat(),
                **({"backdated": True} if backdated else {}),
                **completion.child_note_fields(),
            },
        )

        # Choice sets (#1259): say so when this chore completed a set.
        self.fire_choice_set_fulfilled(child, chore.id, dt_util.as_local(now).date())

        # Update last_completed store (window starts at completion time, midnight-rounded).
        # A job logged for an earlier day must not pull the window back behind a
        # completion the child made since, so it only records when it is the latest.
        current = parse_datetime((self.storage.get_last_completed(chore.id, child.id) or {}).get("current"))
        if not backdated or current is None or now > current:
            self.storage.set_last_completed(chore.id, child.id, now.isoformat())

        # One-shot: if auto-approved, disable for this child immediately
        if getattr(chore, "schedule_mode", "specific_days") == "one_shot" and auto_approve:
            if child.id not in chore.disabled_for:
                chore.disabled_for.append(child.id)
            self._check_one_shot_fully_disabled(chore)
            self.storage.update_chore(chore)

        return completion

    async def _async_after_completions(self, chore, recorded: list, *, auto_approve: bool) -> None:
        """Save, notify and refresh once for completions just recorded.

        ``recorded`` is a list of ``(child, completion, notify_points)``. One
        save and one refresh cover the batch (a refresh per child is the cost
        #794 measured); the approval push and the progression hooks stay per
        child.
        """
        await self.storage.async_save()

        # Fire approval notification only if it stays pending
        if not auto_approve:
            for child, completion, notify_points in recorded:
                await self._async_notify_pending_approval(
                    child.name,
                    set_time_label(chore, getattr(completion, "time_id", "")),
                    notify_points,
                    completion_id=completion.id,
                    photo_url=completion.photo_url,
                )

        # Personal bests (#1099) before the batch's one refresh, so a new
        # record reaches the cards with it rather than costing a second one.
        if auto_approve and hasattr(self, "async_check_personal_bests"):
            for child, _completion, _points in recorded:
                await self.async_check_personal_bests(child.id, refresh=False)

        await self.async_refresh()

        if not auto_approve:
            # AI photo check: only now, with the completion stored and the
            # parent told, and in the background. Does nothing unless a parent
            # picked an AI entity and switched the check on for this chore.
            self.ai_photo_check_schedule(chore, [completion for _child, completion, _points in recorded])
            return
        for child, _completion, _points in recorded:
            # Trigger badge evaluation for anything that auto-approved
            if getattr(self, "badges", None):
                await self.badges.evaluate_for_child(child.id, "manual")

            # Auto-approved completions skip the parent-approval path, so they must
            # run the same post-approval progression hooks here — otherwise quest
            # steps and challenges only advance for approval-required chores (#558).
            if hasattr(self, "_async_advance_quests"):
                await self._async_advance_quests(child.id, chore.id, _completion.id)
            if hasattr(self, "_async_evaluate_challenges"):
                await self._async_evaluate_challenges(child.id)
            # Season event packs: a pack's badge once enough of its jobs are done.
            if hasattr(self, "_async_check_season_pack_badges"):
                await self._async_check_season_pack_badges(child.id)

    # How far back a grown-up may log a job that was done but not ticked.
    BACKDATE_MAX_DAYS = 7

    async def async_complete_chore_on_date(self, chore_id: str, child_id: str, day: date) -> ChoreCompletion:
        """Log a job a child did on an earlier day but nobody ticked at the time.

        Parent-only (the service gates it). The completion is stamped midday
        on ``day`` so it lands in that day's (and that week's) totals, and it
        is approved straight away — the grown-up logging it is the approver. It
        is recorded and followed up by the same code a parent ticking a job
        for a child uses, so badges, quest steps, challenges, the recurrence
        window and one-shot disabling all behave as they do for any approval.

        It must be a day in the last ``BACKDATE_MAX_DAYS`` days, not today
        (today is ticked the normal way), for a chore that was assigned to the
        child and due that day, with that day's daily limit — and, for a
        weekly-target chore, that week's quota — not yet used up.

        Refused, because they can't be reconstructed or priced after the fact:
        rotation and teamwork chores (whose turn it was), a day won at auction,
        and open-ended chores (they need the child's note and the parent's price).

        Points are the chore's base points (with its difficulty) plus the
        weekend multiplier when ``day`` was a Saturday or Sunday; the time-of-day,
        speed and roulette adjustments are left out, as there was no live tap.
        The streak is left alone: rewriting ``last_completion_date`` to a past
        day would break a streak the child is on today.

        Every refusal raises ValueError with a message meant for the parent.
        """
        chore = self.get_chore(chore_id)
        if not chore:
            raise TaskMateError("chore_not_found", chore_id=chore_id)
        child = self.get_child(child_id)
        if not child:
            raise TaskMateError("child_not_found", child_id=child_id)

        today = dt_util.as_local(dt_util.now()).date()
        if not (today - timedelta(days=self.BACKDATE_MAX_DAYS) <= day < today):
            raise TaskMateError("backdate_day_range", days=self.BACKDATE_MAX_DAYS)

        refusal = self._backdate_refusal(chore, child, day)
        if refusal:
            raise refusal

        points = self.effective_chore_points(chore)
        completed_at = datetime.combine(day, time(12, 0), tzinfo=dt_util.DEFAULT_TIME_ZONE)
        completion = await self._async_record_completion(
            chore,
            child,
            completed_at,
            auto_approve=True,
            points=points,
            as_parent=True,
            backdated=True,
        )
        await self._async_after_completions(chore, [(child, completion, points)], auto_approve=True)
        return completion

    def completions_on_date(self, day: date) -> list[dict]:
        """Every chore completion made on ``day`` (local time), sub-tasks excluded.

        Shaped like the sensors' ``todays_completions`` rows, so the sticker
        chart can show a past day with the same code it uses for today.
        """
        return [
            {
                "completion_id": comp.id,
                "chore_id": comp.chore_id,
                "child_id": comp.child_id,
                "approved": comp.approved,
                "points": comp.points_awarded,
            }
            for comp in self.storage.get_completions()
            if not comp.bonus_subtask_id and dt_util.as_local(comp.completed_at).date() == day
        ]

    def _backdate_refusal(self, chore, child, day: date, *, quota: bool = True) -> TaskMateError | None:
        """Why ``chore`` can't be logged for ``child`` on ``day``, or None if it can.

        The one place the past-day rules live: logging a job refuses with this
        message, and the panel's day lookup offers exactly the chores it lets
        through, so the dialog never offers a tap TaskMate would then refuse.

        ``quota=False`` leaves out what that day and week have already used
        (the daily limit and a weekly target's quota). The sticker chart shows
        those itself, as done tiles that can still be undone.
        """
        child_id = child.id
        if not getattr(chore, "enabled", True):
            return TaskMateError("backdate_switched_off", name=chore.name)
        assigned = chore.assigned_to or []
        if (assigned and child_id not in assigned) or child_id in (getattr(chore, "disabled_for", None) or []):
            return TaskMateError("backdate_not_assigned", name=chore.name, child=child.name)
        if (getattr(chore, "assignment_mode", "everyone") or "everyone") != "everyone" or self.teamwork_size(chore):
            return TaskMateError("backdate_rotation_team", name=chore.name)
        if getattr(chore, "open_ended", False):
            return TaskMateError("backdate_open_ended", name=chore.name)
        if chore_has_times(chore):
            return TaskMateError("backdate_set_times", name=chore.name)
        if self.is_vacation_day(day):
            return TaskMateError("backdate_holiday", weekday=day.strftime("%A"))
        if self.is_sick_day(child.id, day):
            return TaskMateError("backdate_sick_day", weekday=day.strftime("%A"), child=child.name)
        if self.is_scheduled_away(child.id, day):
            return TaskMateError("backdate_away_day", child=child.name)
        # A birthday with "chores off" is a day off for everything but mandatory
        # chores, the same rule today's chore list follows.
        if not getattr(chore, "mandatory", False) and self.is_birthday_day_off(child, day):
            return TaskMateError("backdate_birthday", weekday=day.strftime("%A"), child=child.name)
        if self.auction_winner(chore, day):
            return TaskMateError("backdate_auction", name=chore.name)

        # A weekly-target chore (#883) has no fixed days — the child picks them —
        # so it isn't "due" on any one day; its quota is the gate instead.
        weekly_target = int(getattr(chore, "weekly_target", 0) or 0)
        if weekly_target:
            if quota and self.weekly_target_met(chore, child_id, on=day):
                return TaskMateError("backdate_weekly_target_met", name=chore.name, target=weekly_target)
        elif not self._is_chore_scheduled_for_date(chore, day):
            return TaskMateError("backdate_not_due", name=chore.name, weekday=day.strftime("%A"))

        if not quota:
            return None
        clash = self.min_gap_conflict(chore, child_id, day)
        if clash is not None:
            return TaskMateError(
                "backdate_min_days_between",
                name=chore.name,
                days=self.min_days_between(chore),
                weekday=clash.strftime("%A"),
            )
        redo_ids = self.inspection_redo_completion_ids()
        done_that_day = sum(
            1
            for comp in self.storage.get_completions()
            if comp.id not in redo_ids
            and comp.chore_id == chore.id
            and comp.child_id == child_id
            and not comp.bonus_subtask_id
            and dt_util.as_local(comp.completed_at).date() == day
        )
        daily_limit = max(1, int(getattr(chore, "daily_limit", 1) or 1))
        if done_that_day >= daily_limit:
            return TaskMateError(
                "backdate_daily_limit",
                name=chore.name,
                done=done_that_day,
                limit=daily_limit,
                weekday=day.strftime("%A"),
            )
        return None

    def loggable_on(self, day: date) -> dict[str, list[str]]:
        """The chores each child could have had logged for ``day``.

        Everything ``_backdate_refusal`` allows apart from the day's and week's
        quotas, which the sticker chart shows itself. The panel uses it so its
        list and the past-day chart follow every schedule TaskMate knows —
        recurrences, calendar moves, holidays — not just fixed weekdays.
        """
        loggable: dict[str, list[str]] = {}
        for child in self.storage.get_children():
            ids = [
                chore.id
                for chore in self.storage.get_chores()
                if self._backdate_refusal(chore, child, day, quota=False) is None
            ]
            if ids:
                loggable[child.id] = ids
        return loggable

    def week_progress_on(self, day: date) -> dict[str, dict[str, int]]:
        """Each child's count for every weekly-target chore, in the week of ``day``.

        The past-day sticker chart caps a weekly-target chore at what is left
        of that week's quota, the way today's chart reads ``weekly_chore_progress``,
        so it never offers a tick the backend would refuse.
        """
        progress: dict[str, dict[str, int]] = {}
        for chore in self.storage.get_chores():
            if int(getattr(chore, "weekly_target", 0) or 0) <= 0:
                continue
            for child in self.storage.get_children():
                count = self.weekly_completion_count(chore.id, child.id, on=day)
                if count:
                    progress.setdefault(child.id, {})[chore.id] = count
        return progress

    async def async_parent_complete_chore(self, chore_id: str, child_id: str | None = None) -> ChoreCompletion:
        """Mark a chore as completed by the parent — zero points, advances recurrence.

        ``child_id`` dismisses it for that one child only (#1096); without it
        the chore is dismissed for every child it's assigned to.
        """
        chore = self.get_chore(chore_id)
        if not chore:
            raise TaskMateError("chore_not_found", chore_id=chore_id)

        if not getattr(chore, "enabled", True):
            raise TaskMateError("chore_disabled", name=chore.name)

        schedule_mode = getattr(chore, "schedule_mode", "specific_days")
        if schedule_mode == "one_shot":
            raise TaskMateError("parent_complete_one_shot", name=chore.name)

        now = dt_util.now()

        # Determine child pool — empty assigned_to means all children
        assigned = getattr(chore, "assigned_to", []) or []
        child_ids = list(assigned) if assigned else [c.id for c in self.storage.get_children()]

        if not child_ids:
            raise TaskMateError("parent_complete_no_children", name=chore.name)

        if child_id:
            # Only an everyone-mode chore gives each child their own copy; a
            # rotation or race has one shared slot, so "done for one child"
            # means nothing there.
            if getattr(chore, "assignment_mode", "everyone") != "everyone":
                raise TaskMateError("parent_complete_rotation_shared", name=chore.name)
            if child_id not in child_ids:
                raise TaskMateError("parent_complete_not_assigned", name=chore.name)
            child_ids = [child_id]

        completion = ChoreCompletion(
            chore_id=chore_id,
            child_id="__parent__",
            completed_at=now,
            approved=True,
            approved_at=now,
            points_awarded=0,
            submitted_points=0,
            for_child_id=child_id or "",
        )

        self.storage.add_completion(completion)

        # Update last_completed for ALL children in the pool so the chore
        # disappears from their views until the next recurrence window.
        for cid in child_ids:
            self.storage.set_last_completed(chore_id, cid, now.isoformat())

        # Clear today's cached current assignee for rotation-mode chores so
        # the "Current" column / child-stats card stops pointing at the
        # original child. The pointer recomputes at the next midnight refresh.
        if getattr(chore, "assignment_mode", "everyone") != "everyone" and (
            getattr(chore, "assignment_current_child_id", "") or getattr(chore, "assignment_swap_date", "")
        ):
            chore.assignment_current_child_id = ""
            # Drop the swap override too, or it would re-point the column
            # at the swapped-to child on the next assignment pass.
            chore.assignment_swap_child_id = ""
            chore.assignment_swap_date = ""
            self.storage.update_chore(chore)

        await self.storage.async_save()
        await self.async_refresh()

        return completion

    async def async_complete_bonus_subtask(
        self, chore_id: str, bonus_subtask_id: str, child_id: str, by_child: bool = True
    ) -> ChoreCompletion:
        """Complete a bonus sub-task (only available after parent chore is completed today).

        ``by_child=False`` marks a completion made from the admin panel, which
        the child may not undo (#918).
        """
        chore = self.get_chore(chore_id)
        if not chore:
            raise TaskMateError("chore_not_found", chore_id=chore_id)

        subtask = next((b for b in chore.bonus_subtasks if b.id == bonus_subtask_id), None)
        if not subtask:
            raise TaskMateError("bonus_subtask_not_found", subtask_id=bonus_subtask_id, name=chore.name)

        child = self.get_child(child_id)
        if not child:
            raise TaskMateError("child_not_found", child_id=child_id)

        now = dt_util.now()
        today = dt_util.as_local(now).date()

        # A bonus sub-task belongs to its parent chore's assignment. Availability
        # is deliberately NOT re-checked here — the parent chore being done today
        # is what makes the bonus available, and for one_shot/recurring chores
        # that same completion closes the availability window.
        assigned = getattr(chore, "assigned_to", []) or []
        if assigned and child_id not in assigned:
            raise TaskMateError("bonus_subtask_not_assigned", subtask=subtask.name, child=child.name)

        # Gate check: parent chore must be completed today
        all_completions = self.storage.get_completions()
        parent_done_today = any(
            c.chore_id == chore_id
            and c.child_id == child_id
            and not c.bonus_subtask_id
            and dt_util.as_local(c.completed_at).date() == today
            for c in all_completions
        )
        if not parent_done_today:
            raise TaskMateError("bonus_subtask_parent_first", subtask=subtask.name, name=chore.name)

        # Duplicate check: bonus sub-task not already completed today
        already_done = any(
            c.chore_id == chore_id
            and c.child_id == child_id
            and c.bonus_subtask_id == bonus_subtask_id
            and dt_util.as_local(c.completed_at).date() == today
            for c in all_completions
        )
        if already_done:
            raise TaskMateError("bonus_subtask_already_done", subtask=subtask.name)

        # A grown-up's own sub-task never waits for approval (#1061). A chore
        # whose main completion must be reviewed (approval, a photo, or an
        # open-ended value) holds its sub-tasks for the same review.
        main_reviewed = bool(
            self.chore_needs_approval(chore, child)
            or getattr(chore, "require_photo", False)
            or getattr(chore, "open_ended", False)
        )
        needs_approval = main_reviewed and not child.is_adult
        completion = ChoreCompletion(
            chore_id=chore_id,
            child_id=child_id,
            completed_at=now,
            approved=not needs_approval,
            points_awarded=subtask.points if not needs_approval else 0,
            submitted_points=subtask.points,
            bonus_subtask_id=bonus_subtask_id,
            child_undo_allowed=by_child and undo_window_seconds(self.storage) > 0,
        )

        # Written before the award for the same reason as the main completion
        # path: the duplicate check above reads stored completions, and
        # awarding can suspend.
        self.storage.add_completion(completion)

        if not needs_approval:
            total_awarded = await self._award_points(child, subtask.points, skip_streak=True)
            completion.approved = True
            completion.approved_at = dt_util.now()
            completion.points_awarded = total_awarded
            self._loan_repay_from_completion(child, completion, chore)
            self.storage.update_completion(completion)
        await self.storage.async_save()

        if needs_approval:
            await self._async_notify_pending_approval(
                child.name, f"{chore.name} › {subtask.name}", subtask.points, completion_id=completion.id
            )

        await self.async_refresh()
        return completion

    async def async_approve_chore(
        self,
        completion_id: str,
        refresh: bool = True,
        points: int | None = None,
        rating: int | None = None,
        note: str = "",
        note_by: str = "",
    ) -> None:
        """Approve a chore completion.

        ``refresh=False`` is used by ``async_approve_chores_bulk`` so a batch
        pays for one coordinator rebuild rather than one per completion (#794).
        The caller must refresh once it is done.

        ``points`` lets the approving parent set what the chore was actually
        worth (#832) — needed for open-ended submissions, useful for any chore.
        It replaces the chore's *base* points, so the streak and level
        multipliers ``_award_points`` applies still ride on top exactly as they
        would for an ordinary approval. ``None`` means "pay what the submission
        was worth when it was made", falling back to the chore's value for
        completions recorded before that was stored.

        ``rating`` is the parent's optional 1-3 star quality rating (#927),
        honoured only while the ``quality_rating_enabled`` setting is on. It
        scales the base points by that star's multiplier before the streak and
        weekend multipliers ride on top, and is stored on the completion. No
        rating pays 100%. An explicit ``points`` award is already the parent's
        own valuation, so it is paid as-is and the rating is only recorded.
        Because the scaled total lands in ``points_awarded``, undo and reject
        reverse exactly what the rating paid.

        ``note`` is an optional short praise note for the child ("Well done!"),
        stored on the completion with ``note_by``, the approving grown-up's
        name, and shown on the child's card for the rest of the day.
        """
        if points is not None:
            points = min(points, MAX_POINTS_PER_ACTION)
        completions = self.storage.get_completions()
        for completion in completions:
            if completion.id == completion_id:
                if completion.approved:
                    _LOGGER.debug(
                        "Completion %s already approved, ignoring duplicate approval",
                        completion_id,
                    )
                    return
                # A bounty's completion (#931) has no chore of its own; it is
                # priced and paid through this same path.
                chore = self.get_chore(completion.chore_id) or self.bounty_completion_chore(completion)
                child = self.get_child(completion.child_id)

                if chore and child:
                    comp_date = dt_util.as_local(completion.completed_at).date()
                    is_bonus = bool(completion.bonus_subtask_id)
                    if completion.submitted_points is not None:
                        # Pay what the child was promised when they submitted.
                        # Recalculating here reads the chore's *current* points
                        # — so an edit made while the work sat in the queue
                        # changed the price after the fact — and silently drops
                        # the speed bonus and roulette multiplier that were in
                        # the figure they saw.
                        pts = completion.submitted_points
                    elif is_bonus:
                        subtask = next((b for b in chore.bonus_subtasks if b.id == completion.bonus_subtask_id), None)
                        pts = subtask.points if subtask else 0
                    elif completion.timed_duration_seconds > 0 and chore.task_type == "timed":
                        rate_seconds = chore.timed_rate_minutes * 60
                        pts = (
                            (completion.timed_duration_seconds // rate_seconds) * chore.timed_rate_points
                            if rate_seconds > 0
                            else 0
                        )
                    else:
                        set_time = next(
                            (
                                t
                                for t in getattr(chore, "times", []) or []
                                if t.id == getattr(completion, "time_id", "")
                            ),
                            None,
                        )
                        pts = self._apply_time_adjustment(
                            chore,
                            self.effective_chore_points(chore, getattr(completion, "quantity", 0), set_time=set_time),
                            completion.completed_at,
                        )
                    stars = 0
                    if rating is not None and self.quality_rating_enabled():
                        try:
                            stars = int(rating)
                        except (TypeError, ValueError):
                            stars = 0
                        if stars not in QUALITY_RATINGS:
                            _LOGGER.warning("Ignoring invalid quality rating %r for %s", rating, completion_id)
                            stars = 0
                    if stars and points is None:
                        # Half-up, like the cards' preview (Python's round() is
                        # half-to-even, so ★ on a 30-point chore would pay 22
                        # where the card showed 23).
                        pts = max(0, int(pts * self.quality_rating_multipliers()[stars] + 0.5))
                    if points is not None:
                        # An explicit award overrides every per-chore
                        # calculation above (bonus sub-task, timed rate,
                        # time-of-day adjustment) — the parent has looked at
                        # what was actually done and priced it themselves.
                        try:
                            pts = max(0, int(points))
                        except (TypeError, ValueError):
                            _LOGGER.warning(
                                "Ignoring non-numeric points override %r for completion %s",
                                points,
                                completion_id,
                            )
                    # Claim the completion before awarding. The "already
                    # approved" check above and the award are separated by an
                    # await that can suspend, so two approvals landing together
                    # (a double-tap, or Approve All overlapping a single
                    # approve) could otherwise both get through and pay twice.
                    completion.approved = True
                    completion.approved_at = dt_util.now()
                    completion.points_awarded = 0
                    completion.quality_rating = stars
                    praise = clean_label(note, PRAISE_NOTE_MAX)
                    if praise:
                        completion.praise_note = praise
                        completion.praise_by = clean_label(note_by, 60)
                    # A parent has reviewed it: the child can no longer undo
                    # it, whatever the window says (#918).
                    completion.child_undo_allowed = False
                    # Noted before the award can move the child's last streak
                    # day, so an undo knows whether there is a day to take off.
                    completion.streak_skipped = self._is_before_last_streak_day(child, comp_date)
                    self.storage.update_completion(completion)

                    total_awarded = await self._award_points(
                        child,
                        pts,
                        completion_date=comp_date,
                        # A set time only moves the streak once the day's times are all done.
                        skip_streak=is_bonus or self.set_time_skips_streak(chore, completion),
                        chore_id=completion.chore_id,
                        # A boost that replaced the weekend/birthday bonuses
                        # at submission keeps them out here too.
                        **(
                            {"special_bonuses": False}
                            if getattr(completion, "boost_multiplier", 0)
                            and not getattr(completion, "boost_stacked", False)
                            else {}
                        ),
                    )
                    completion.points_awarded = total_awarded
                    # An open loan takes its share of the chore's points.
                    self._loan_repay_from_completion(child, completion, chore)
                    self.storage.update_completion(completion)
                    if getattr(completion, "bounty_id", ""):
                        self._bounty_on_approved(completion)
                    await self._async_pay_weekly_target_bonus(chore, child, completion)
                    await self._async_pay_set_times_bonus(chore, child, completion)
                    if getattr(completion, "early_bird_points", 0):
                        await self._async_pay_early_bird_bonus(chore, child, completion)
                    if getattr(completion, "combo_id", ""):
                        await self._async_pay_combo_bonus(child, completion)
                    if getattr(completion, "green_bonus_points", 0):
                        await self._async_pay_green_bonus(chore, child, completion)
                    await self._async_redeem_penalty(chore, child, completion)
                    self.training_on_approved(completion)
                    self.skills_on_approved(completion)

                    # Dismiss the mobile approval push now this completion is
                    # reviewed (covers single approve AND "approve all", which
                    # reuses this method per completion).
                    if getattr(self, "notifications", None):
                        await self.notifications.clear_approval("pending_chore_approval", completion_id)

                    self.hass.bus.async_fire(
                        "taskmate_chore_approved",
                        {
                            "child_id": completion.child_id,
                            "chore_id": completion.chore_id,
                            "completion_id": completion.id,
                            "timestamp": dt_util.now().isoformat(),
                            **({"quality_rating": stars} if stars else {}),
                            **({"praise_note": completion.praise_note} if completion.praise_note else {}),
                            **({"checked_by": completion.checked_by} if completion.checked_by else {}),
                            **completion.child_note_fields(),
                        },
                    )

                    # One-shot: disable for this child on approval (parent completions only)
                    if not is_bonus and getattr(chore, "schedule_mode", "specific_days") == "one_shot":
                        if completion.child_id not in chore.disabled_for:
                            chore.disabled_for.append(completion.child_id)
                        self._check_one_shot_fully_disabled(chore)
                        self.storage.update_chore(chore)

                    # Personal bests (#1099): did this approval beat a record?
                    # Checked before the refresh below so a new record rides it.
                    if hasattr(self, "async_check_personal_bests"):
                        await self.async_check_personal_bests(completion.child_id, refresh=False)

                    await self.storage.async_save()
                    if refresh:
                        await self.async_refresh()

                    # Trigger badge evaluation after approval awards points/chore count/streak
                    if getattr(self, "badges", None):
                        await self.badges.evaluate_for_child(completion.child_id, "manual")

                    # Advance any chore-chain quests (parent completions only)
                    if not is_bonus and hasattr(self, "_async_advance_quests"):
                        await self._async_advance_quests(completion.child_id, completion.chore_id, completion.id)

                    # Evaluate daily/weekly challenges (parent completions only)
                    if not is_bonus and hasattr(self, "_async_evaluate_challenges"):
                        await self._async_evaluate_challenges(completion.child_id)

                    # Season event packs: the pack's badge once enough jobs are done.
                    if not is_bonus and hasattr(self, "_async_check_season_pack_badges"):
                        await self._async_check_season_pack_badges(completion.child_id)

                    # All-chores-done celebration — fire once per child per day
                    today_iso = dt_util.now().date().isoformat()
                    flag_key = f"all_done_{child.id}_{today_iso}"
                    flags = self.storage._data.setdefault("all_done_flags", {})
                    if flag_key not in flags and not self.notifications._has_outstanding_chores_today(child.id):
                        flags[flag_key] = True
                        await self.notifications.fire(
                            "all_chores_done",
                            {"child_name": child.name, "child_id": child.id},
                        )
                        await self._celebrate(
                            child,
                            "all_chores_done",
                            notify_strings.render(self.hass, "celebrate_all_chores_done", {"child_name": child.name}),
                            tier=1,
                        )
                else:
                    _LOGGER.warning(
                        "Cannot approve completion %s: chore (%s) or child (%s) not found",
                        completion_id,
                        completion.chore_id,
                        completion.child_id,
                    )
                return
        _LOGGER.warning("Completion %s not found for approval", completion_id)

    def _streak_day_after_reversal(self, completion, completions) -> list | None:
        """The other approved work holding ``completion``'s streak day, or None.

        None means this completion never moved the streak, so reversing it
        leaves the streak alone. An empty list means it was all the day had:
        the streak goes down with it.
        """
        # Only reverse streak for parent completions, and only
        # when this was the child's sole completion that day —
        # streaks are day-based, not per-completion. A backdated one
        # never advanced the streak, so it has nothing to give back; nor
        # did one approved after a later day had already counted.
        # A set time that didn't finish the day never moved the streak;
        # one that did leaves it standing only if other work that day
        # (not this chore's other times) still earns it. Nor did one whose
        # last time was approved too late to count.
        set_time_chore = self.get_chore(completion.chore_id) if getattr(completion, "time_id", "") else None
        reject_date = dt_util.as_local(completion.completed_at).date()
        same_day = [
            c
            for c in completions
            if c.id != completion.id
            and c.child_id == completion.child_id
            and c.approved
            and not c.bonus_subtask_id
            and dt_util.as_local(c.completed_at).date() == reject_date
        ]
        set_time_moved_streak = set_time_chore is None or (
            self.set_times_full_day(set_time_chore, completion.child_id, reject_date, approved_only=True)
            and not any(c.streak_skipped for c in same_day if c.chore_id == completion.chore_id)
        )
        if (
            completion.bonus_subtask_id
            or completion.backdated
            or completion.streak_skipped
            or not set_time_moved_streak
        ):
            return None
        return [c for c in same_day if set_time_chore is None or c.chore_id != completion.chore_id]

    def _streak_milestones_lost(self, child, streak: int) -> tuple[list[int], int]:
        """Milestones ``child`` no longer holds at ``streak`` days, and the points they paid."""
        lost = [d for d in (child.streak_milestones_achieved or []) if d > streak]
        if not lost:
            return [], 0
        try:
            milestones = self.parse_milestone_setting(
                self.storage.get_setting("streak_milestones", self.DEFAULT_STREAK_MILESTONES)
            )
        except ValueError:
            milestones = self.parse_milestone_setting(self.DEFAULT_STREAK_MILESTONES)
        return lost, sum(milestones.get(d, 0) for d in lost)

    def _streak_milestone_refund_owed(self, completion, completions, child) -> int:
        """Milestone points a reversal of ``completion`` would take back, without doing it."""
        if self._streak_day_after_reversal(completion, completions) != []:
            return 0
        return self._streak_milestones_lost(child, max(0, (child.current_streak or 0) - 1))[1]

    def _reverse_completion_awards(self, target_completion, completions) -> list:
        """Reverse every point/streak/counter award granted by an approved completion.

        Shared by ``async_reject_chore`` (which then deletes the record) and
        ``async_undo_chore_approval`` (which reverts it to pending). Performs the
        child-stat reversal, the bonus-subtask cascade, the recurrence-window
        reset and one-shot re-enable, and **returns the cascaded bonus-subtask
        completions** so the caller can dispose of them as it sees fit. It does
        NOT remove or modify those records or the target; the one thing it can
        change is ``streak_skipped`` on other completions of the same day.
        """
        completion = target_completion
        child = self.get_child(completion.child_id)
        # Approval, not a positive payout, is what marks an award to reverse: a
        # 0-point chore still bumps the chore count and can advance the streak.
        # Pending submissions have been awarded nothing yet.
        if completion.approved:
            if child:
                # What it paid towards a loan comes back first, so the child
                # ends where they were before the chore.
                self._loan_reverse_repayment(completion, child)
                child.points = self._balance_after_reversal(child, completion.points_awarded)
                child.total_points_earned = max(0, child.total_points_earned - completion.points_awarded)
                child.total_chores_completed = max(0, child.total_chores_completed - 1)

                set_time_chore = self.get_chore(completion.chore_id) if getattr(completion, "time_id", "") else None
                reject_date = dt_util.as_local(completion.completed_at).date()
                other_same_day = self._streak_day_after_reversal(completion, completions)
                if other_same_day is not None:
                    # The day stays for as long as other work holds it, so a late
                    # approval left behind must give it back when it goes in turn.
                    # With every chore needed, an unfinished day never counted.
                    if any(c.streak_skipped for c in other_same_day) and (
                        not self._setting_enabled("streak_requires_all_chores")
                        or self._all_due_chores_done(child.id, reject_date, include_rotation=True)
                    ):
                        for c in other_same_day:
                            if c.streak_skipped:
                                c.streak_skipped = False
                                self.storage.update_completion(c)
                    if not other_same_day:
                        streak_before_undo = child.current_streak or 0
                        child.current_streak = max(0, child.current_streak - 1)
                        # A streak freeze this completion earned goes too (#925).
                        self._reverse_streak_freeze_earn(child, streak_before_undo)
                        if getattr(child, "last_completion_date", None) == reject_date.isoformat():
                            # This chore's other set times don't hold the day
                            # either: with this one gone it isn't finished, so
                            # re-ticking it must be able to earn the streak back.
                            remaining = [
                                dt_util.as_local(c.completed_at).date()
                                for c in completions
                                if c.id != completion.id
                                and c.child_id == completion.child_id
                                and c.approved
                                and not c.bonus_subtask_id
                                and not (
                                    set_time_chore is not None
                                    and c.chore_id == completion.chore_id
                                    and dt_util.as_local(c.completed_at).date() == reject_date
                                )
                            ]
                            child.last_completion_date = max(remaining).isoformat() if remaining else None
                        # Reverse any streak milestones this completion unlocked.
                        # Milestone bonuses are logged as separate transactions
                        # (not part of points_awarded), so dropping the streak
                        # below a previously-achieved milestone must refund it.
                        achieved = list(child.streak_milestones_achieved or [])
                        lost, refund = self._streak_milestones_lost(child, child.current_streak)
                        if lost:
                            if refund > 0:
                                child.points = self._balance_after_reversal(child, refund)
                                child.total_points_earned = max(0, child.total_points_earned - refund)
                                child.career_score = child.total_points_earned - child.total_penalties_received
                                self.storage.add_points_transaction(
                                    PointsTransaction(
                                        child_id=child.id,
                                        points=-refund,
                                        reason="Streak milestone reversed",
                                        reason_key="streak_milestone_reversed",
                                        created_at=dt_util.now(),
                                    ),
                                    reverses_season=True,
                                )
                            child.streak_milestones_achieved = sorted(d for d in achieved if d <= child.current_streak)
                # The weekly target bonus this completion helped earn (#1044).
                # Outside the streak block: a backdated job never moved the
                # streak, but it can complete a week's target like any other.
                self._reverse_weekly_target_bonus(completion, child)
                # The all-times bonus it helped finish.
                self._reverse_set_times_bonus(completion, child)
                # Its own early-bird bonus.
                if getattr(completion, "early_bird_points", 0):
                    self._reverse_early_bird_bonus(completion, child)
                # The combo chain bonus it was a link of.
                if getattr(completion, "combo_id", ""):
                    self._reverse_combo_bonus(completion, child)
                # And its green bonus.
                if getattr(completion, "green_bonus_points", 0):
                    self._reverse_green_bonus(completion, child)
                # And a penalty it earned back (make it right).
                self._reverse_penalty_redemption(completion, child)
            # One fewer approved go towards the chore's training total.
            self.training_on_reversed(completion)
            # And one fewer towards the skill it counted on (skill tracks).
            self.skills_on_reversed(completion)

        bonus_completions: list = []
        is_parent = not target_completion.bonus_subtask_id
        if is_parent:
            # Cascade: reverse any bonus sub-task completions for the same
            # chore/child on the same day (caller disposes of the records).
            comp_date = dt_util.as_local(target_completion.completed_at).date()
            bonus_completions = [
                c
                for c in completions
                if c.chore_id == target_completion.chore_id
                and c.child_id == target_completion.child_id
                and c.bonus_subtask_id
                and c.id != target_completion.id
                and dt_util.as_local(c.completed_at).date() == comp_date
            ]
            for bc in bonus_completions:
                if bc.approved and child:
                    self._loan_reverse_repayment(bc, child)
                    child.points = self._balance_after_reversal(child, bc.points_awarded)
                    child.total_points_earned = max(0, child.total_points_earned - bc.points_awarded)
                    child.total_chores_completed = max(0, child.total_chores_completed - 1)

            # Undo last_completed store so recurrence window resets correctly.
            # A backdated completion only owns the current entry if it was the
            # latest when logged; otherwise a later completion does, and popping
            # it would reopen that chore's window.
            lc_current = parse_datetime(
                (self.storage.get_last_completed(target_completion.chore_id, target_completion.child_id) or {}).get(
                    "current"
                )
            )
            if not target_completion.backdated or lc_current == target_completion.completed_at:
                self.storage.undo_last_completed(target_completion.chore_id, target_completion.child_id)

            # The roulette multiplier this completion used is free again.
            if hasattr(self, "_roulette_release"):
                self._roulette_release(target_completion.child_id, target_completion.id)

            # One-shot: re-enable for this child
            chore = self.get_chore(target_completion.chore_id)
            if chore and getattr(chore, "schedule_mode", "specific_days") == "one_shot":
                if target_completion.child_id in chore.disabled_for:
                    chore.disabled_for.remove(target_completion.child_id)
                chore.enabled = True
                self.storage.update_chore(chore)

        if child and (completion.approved or any(bc.approved for bc in bonus_completions)):
            # Keep the leaderboard and its chart in step once the main award and
            # any cascaded bonus sub-tasks have both been reversed.
            child.career_score = child.total_points_earned - child.total_penalties_received
            self.storage.update_child(child)
            self.storage.append_career_score_snapshot(child.id, dt_util.now().date().isoformat(), child.career_score)

        return bonus_completions

    async def async_undo_chore(self, completion_id: str) -> None:
        """A child takes back their own completion (#918).

        Allowed only for a pending submission no parent has reviewed yet, or an
        auto-approved one still inside the global undo window — see
        ``chore_undo``. The caller has already checked the linked-child rule
        against the completion's *stored* child. Everything from the re-read to
        the reversal inside ``async_reject_chore`` runs without yielding, so a
        parent's approval or a second undo can't slip in between the check and
        the reversal.
        """
        completions = self.storage.get_completions()
        completion = next((c for c in completions if c.id == completion_id), None)
        if completion is None:
            raise TaskMateError("undo_already_undone")
        if not child_can_undo(completion, completions, undo_window_seconds(self.storage)):
            raise TaskMateError("undo_window_passed")
        # A quest that has moved on from this completion can't give its step back.
        if hasattr(self, "_quest_holds_completion") and self._quest_holds_completion(
            completion.child_id, completion.chore_id, completion.id
        ):
            raise TaskMateError("undo_window_passed")
        # The reversal floors the balance at zero, so points already moved on
        # (into a wish, a pool, a claim) would never come back. An undo is only
        # the child's to take while every point it would reverse is still there.
        owed = self._undo_points_owed(completion, completions)
        child = self.get_child(completion.child_id)
        if child and owed > 0 and child.points < owed:
            raise TaskMateError("undo_points_spent")
        await self.async_reject_chore(completion_id, event="taskmate_chore_undone")

    def _undo_points_owed(self, completion, completions) -> int:
        """Every point a child's undo of ``completion`` would take back.

        The completion's own award, that day's cascaded bonus sub-tasks, and
        any derived bonus the reversal would also claw back: a weekly-target
        bonus, a quest completion bonus, or a challenge bonus the completion
        helped earn. A pending submission owes nothing yet.
        """
        affected = affected_completions(completion, completions)
        owed = sum(int(getattr(c, "points_awarded", 0) or 0) for c in affected if c.approved)
        # The part that went to a loan was never the child's to spend; the
        # reversal hands it back before taking the award off (when the loan
        # can take the debt back, see _loan_repayment_returnable).
        if not hasattr(self, "_loan_repayment_returnable") or self._loan_repayment_returnable(completion.child_id):
            owed -= sum(int(getattr(c, "loan_repaid", 0) or 0) for c in affected if c.approved)
        owed = max(0, owed)
        if not completion.approved or completion.bonus_subtask_id:
            return owed
        child = self.get_child(completion.child_id)
        if child is None:
            return owed
        owed += self._streak_milestone_refund_owed(completion, completions, child)
        owed += self._weekly_target_refund_owed(completion, child)
        owed += self._set_times_bonus_refund_owed(completion, child)
        if getattr(completion, "early_bird_points", 0):
            owed += self._early_bird_refund_owed(completion)
        if getattr(completion, "combo_id", ""):
            owed += self._combo_refund_owed(completion)
        if getattr(completion, "green_bonus_points", 0):
            owed += self._green_bonus_refund_owed(completion)
        if hasattr(self, "_quest_refund_owed"):
            owed += self._quest_refund_owed(child.id, completion.chore_id, completion.id)
        if hasattr(self, "_challenge_refund_owed"):
            owed += self._challenge_refund_owed(child.id, exclude_ids={c.id for c in affected})
        if hasattr(self, "_weekly_goal_refund_owed"):
            owed += self._weekly_goal_refund_owed(child.id, exclude_ids={c.id for c in affected})
        if hasattr(self, "_penalty_redemption_owed"):
            owed += self._penalty_redemption_owed(completion)
        return owed

    async def async_reject_chore(
        self, completion_id: str, event: str = "taskmate_chore_rejected", reason: str = ""
    ) -> None:
        """Reject a chore completion and fully reverse all awards if already granted.

        ``event`` is the bus event fired afterwards; a child's own undo fires
        ``taskmate_chore_undone`` so automations can tell it from a parent's
        rejection. ``reason`` (#976) is the parent's optional "why", shown to
        the child; only a parent's rejection carries one.
        """
        completions = self.storage.get_completions()
        target_completion = next((c for c in completions if c.id == completion_id), None)
        rejected = event == "taskmate_chore_rejected"
        reason = clean_reject_reason(reason) if rejected else ""

        if target_completion:
            bonus_completions = self._reverse_completion_awards(target_completion, completions)
            for bc in bonus_completions:
                self.storage.remove_completion(bc.id)

        self.storage.remove_completion(completion_id)
        if target_completion and getattr(target_completion, "combo_id", ""):
            # Its combo chain is a chore short now.
            self._combo_on_completion_removed(target_completion)
        # A handover note written with it goes too.
        self.storage.remove_handover_note_of_completion(completion_id)
        if target_completion and not rejected:
            # The child took their own go back: it was never a learning try.
            self.training_on_withdrawn(target_completion)
        if target_completion and getattr(target_completion, "bounty_id", ""):
            # A bounty goes back to the same child rather than to the board
            # (#931): renewed on a rejection, as it was on their own undo.
            self._bounty_on_withdrawn(target_completion, rejected=rejected)
        if target_completion and target_completion.approved and not target_completion.bonus_subtask_id:
            # Same as undo: a rejected completion must not leave the quest
            # chain standing on the step it unlocked.
            if hasattr(self, "_async_rewind_quests"):
                await self._async_rewind_quests(
                    target_completion.child_id, target_completion.chore_id, target_completion.id
                )
        if target_completion and target_completion.approved and hasattr(self, "_async_reverse_challenges"):
            # The metric no longer counts this completion; a challenge bonus it
            # helped earn goes back with it.
            await self._async_reverse_challenges(target_completion.child_id)
        if target_completion and target_completion.approved and hasattr(self, "async_reverse_weekly_goals"):
            await self.async_reverse_weekly_goals(target_completion.child_id)
        if target_completion and target_completion.approved and hasattr(self, "_reverse_perfect_week_bonus"):
            # The record is already gone, so the week is judged on what is
            # still approved — the same test undo-approval applies.
            self._reverse_perfect_week_bonus(target_completion, self.get_child(target_completion.child_id))
        if target_completion and target_completion.approved and hasattr(self, "async_recompute_personal_bests"):
            await self.async_recompute_personal_bests(target_completion.child_id)
        # The completion record is gone, so its evidence photo is now orphaned —
        # delete it (best-effort; foreign/blank URLs are ignored), unless some
        # other record still points at the same file.
        if target_completion and getattr(target_completion, "photo_url", ""):
            await photos.async_delete_photo_if_unreferenced(self.hass, self.storage, target_completion.photo_url)
        chore_name = ""
        if target_completion:
            chore = self.get_chore(target_completion.chore_id)
            bounty = None if chore else self.storage.get_bounty(getattr(target_completion, "bounty_id", "") or "")
            chore_name = getattr(chore, "name", "") or getattr(bounty, "title", "") or ""
            if chore is not None and getattr(target_completion, "time_id", ""):
                chore_name = set_time_label(chore, target_completion.time_id)
            if rejected and not target_completion.bonus_subtask_id:
                self._record_rejection(
                    "chore",
                    target_completion.child_id,
                    target_completion.chore_id,
                    chore_name,
                    reason,
                    points=(
                        target_completion.submitted_points
                        if target_completion.submitted_points is not None
                        else getattr(chore, "points", 0) or 0
                    ),
                )
                if chore is not None:
                    # The completion is gone; the Needs attention report still
                    # has to count how often this chore gets sent back.
                    self.note_chore_rejected(chore.id, target_completion.child_id, reason)
            # An open inspection of it is void; a redo it was is owed again (#981).
            self._inspection_on_completion_removed(completion_id)
        await self.storage.async_save()
        if (
            target_completion
            and not target_completion.approved
            and not target_completion.bonus_subtask_id
            and dt_util.as_local(target_completion.completed_at).date() < dt_util.now().date()
        ):
            # Waiting for approval held its day in the streak; without it that
            # day may be a missed one after all (#1419).
            await self._async_check_streaks(target_completion.child_id)
        await self.async_refresh()

        if target_completion:
            child = self.get_child(target_completion.child_id)
            payload = {
                "child_id": target_completion.child_id,
                "child_name": getattr(child, "name", ""),
                "chore_id": target_completion.chore_id,
                "chore_name": chore_name,
                "completion_id": completion_id,
                "timestamp": dt_util.now().isoformat(),
                **target_completion.child_note_fields(),
            }
            if rejected:
                payload["reason"] = reason
            self.hass.bus.async_fire(event, payload)
            if rejected and not target_completion.bonus_subtask_id:
                await self._async_notify_rejected("chore", child, chore_name, reason)
            # Dismiss the mobile approval push for this reviewed completion. Also
            # covers undoing an already-approved chore (whose push was cleared at
            # approval): re-clearing a stale tag is a harmless no-op.
            if getattr(self, "notifications", None):
                await self.notifications.clear_approval("pending_chore_approval", completion_id)

            # A rejected submission no longer counts as "done", so a mandatory
            # chore whose period has already closed may now owe a miss that
            # end-of-period detection skipped.
            # Not while the child is still learning the chore: a "not quite"
            # in training costs nothing.
            if not (rejected and getattr(target_completion, "training", False)):
                await self.async_recheck_mandatory_miss(
                    target_completion.chore_id,
                    target_completion.child_id,
                    dt_util.as_local(target_completion.completed_at).date(),
                )

    async def async_undo_chore_approval(self, completion_id: str) -> None:
        """Undo an accidental approval: reverse the awards and return the
        completion to *pending* so it re-enters the approval queue.

        Distinct from reject (which deletes the child's submission): undo treats
        the completion as still valid, just not-yet-approved. It does NOT notify
        the child — it is a parent correcting their own slip. Derived
        weekend/streak bonuses and earned badges are not separately reversed
        (same limitation as reject — see audit ERR-3).
        """
        completions = self.storage.get_completions()
        target = next((c for c in completions if c.id == completion_id), None)
        if not target:
            raise TaskMateError("completion_not_found", completion_id=completion_id)
        if not target.approved:
            raise TaskMateError("completion_not_approved")

        bonus_completions = self._reverse_completion_awards(target, completions)
        for bc in bonus_completions:
            bc.approved = False
            bc.approved_at = None
            bc.points_awarded = 0
            bc.quality_rating = 0
            bc.child_undo_allowed = False
            self.storage.update_completion(bc)

        target.approved = False
        target.approved_at = None
        target.points_awarded = 0
        # The rating belonged to the approval being undone (#927); a
        # re-approval rates it afresh.
        target.quality_rating = 0
        # A parent touched it, so child undo stays locked (#918).
        target.child_undo_allowed = False
        self.storage.update_completion(target)
        # A perfect-week bonus this day helped earn goes back with it.
        self._reverse_perfect_week_bonus(target, self.get_child(target.child_id))
        if getattr(target, "bounty_id", ""):
            self._bounty_on_unapproved(target)

        # Quest progress advanced on approval, so it has to come back too —
        # otherwise re-approving the same completion advances the chain a
        # second time and pays a repeatable quest's bonus twice.
        if not target.bonus_subtask_id and hasattr(self, "_async_rewind_quests"):
            await self._async_rewind_quests(target.child_id, target.chore_id, target.id)
        if hasattr(self, "_async_reverse_challenges"):
            await self._async_reverse_challenges(target.child_id)
        if hasattr(self, "async_reverse_weekly_goals"):
            await self.async_reverse_weekly_goals(target.child_id)
        if hasattr(self, "async_recompute_personal_bests"):
            await self.async_recompute_personal_bests(target.child_id)

        await self.storage.async_save()
        await self.async_refresh()

        child = self.get_child(target.child_id)
        chore = self.get_chore(target.chore_id)
        self.hass.bus.async_fire(
            "taskmate_chore_approval_undone",
            {
                "child_id": target.child_id,
                "child_name": getattr(child, "name", ""),
                "chore_id": target.chore_id,
                "chore_name": getattr(chore, "name", ""),
                "completion_id": completion_id,
                "timestamp": dt_util.now().isoformat(),
            },
        )

    def _check_one_shot_fully_disabled(self, chore) -> None:
        """Check if a one-shot chore should be fully disabled (all children done)."""
        # assigned_to=[] means all children
        target_children = set(chore.assigned_to) or {c.id for c in self.storage.get_children()}

        if target_children and target_children.issubset(set(chore.disabled_for)):
            chore.enabled = False

    def unmet_dependencies(self, chore, child_id: str) -> list[str]:
        """Ids of the chores ``chore`` depends on that this child hasn't done today.

        A prerequisite counts once this same child has an approved, non-bonus
        completion of it today (FEAT-1). Shared by availability and the timed
        start, so a timed chore can't be started past an unmet prerequisite.
        """
        depends_on = getattr(chore, "depends_on", []) or []
        if not depends_on:
            return []
        dep_today = dt_util.as_local(dt_util.now()).date()
        completions = self._cached_completions()
        return [
            dep_id
            for dep_id in depends_on
            if not any(
                c.chore_id == dep_id
                and c.child_id == child_id
                and c.approved
                and not getattr(c, "bonus_subtask_id", "")
                and dt_util.as_local(c.completed_at).date() == dep_today
                for c in completions
            )
        ]

    def is_chore_available_for_child(self, chore, child_id: str, *, ignore_assignment: bool = False) -> bool:
        """Check if a recurring chore is available for a child to complete.

        Mode A (specific_days): day filtering is handled by the child card.

        Mode B (recurring): checks rolling window from last completion date
        (midnight-rounded). Window lengths in days per recurrence type.

        Both modes also check visibility_entity if configured, and a chore
        with a non-empty ``assigned_to`` is unavailable to every child not in it.
        ``ignore_assignment`` skips only that last check, for a parent completing
        on behalf of a child outside the list (the schedule window still applies).
        """

        # Vacation / pause mode: while away, all chores are hidden. Covers the
        # global static range, the family vacation calendar, and this child's
        # own availability sensor (per-child vacation).
        if self._is_child_on_vacation(self._cached_child(child_id)):
            return False

        # Birthday day off (#924): only mandatory chores stay on the list.
        if not getattr(chore, "mandatory", False) and self.is_birthday_day_off(self._cached_child(child_id)):
            return False

        # Check if chore is globally disabled (soft-disabled one-shot chores)
        if not getattr(chore, "enabled", True):
            return False

        # Check per-child disabling (one-shot chores completed by this child)
        disabled_for = getattr(chore, "disabled_for", [])
        if child_id in disabled_for:
            return False

        # Chore auction (#982): today's occurrence was won at auction, so it is
        # the winner's alone — whatever the mode, "everyone" included.
        winner = self.auction_winner(chore)
        if winner and winner != child_id:
            return False

        # Make it right: an open offer to earn a penalty back makes its chore
        # doable now, whatever its schedule or rota says — but a one-shot chore
        # already done, or one won at auction by someone else, stays shut.
        if self.open_redemption_for(chore.id, child_id) is not None:
            return True

        # Assignment (#1240): a chore assigned to named children is never
        # available to anyone else, whatever its mode. Rotation modes already
        # draw their pool from assigned_to, but an "everyone" chore used to be
        # available to every child, so the chore_availability matrix offered a
        # sibling's chore to any card that trusted it (the Routine card did).
        assigned = getattr(chore, "assigned_to", []) or []
        if assigned and child_id not in assigned and not ignore_assignment:
            return False

        # Dynamic assignment — only the active child(ren) see alternating/random chores
        if getattr(chore, "assignment_mode", "everyone") != "everyone":
            active = self._compute_active_children(chore)
            if child_id not in active:
                return False
            # Once anyone in the rotation pool has completed it today (e.g. a
            # parent ticked it off for the off-rotation child), the chore is
            # done for the whole pool — including today's active child.
            if self._is_rotation_done_today(chore):
                return False

        # School terms: a "term time only" chore is off in the holidays and a
        # "holidays only" chore is off in term time.
        if term_hidden(self, chore):
            return False

        # Check visibility entity first — if not visible, chore is not available
        visibility_entity = getattr(chore, "visibility_entity", "")
        visibility_state = getattr(chore, "visibility_state", "on")
        visibility_operator = getattr(chore, "visibility_operator", "equals")
        if not self._is_visibility_entity_active(visibility_entity, visibility_state, visibility_operator):
            return False

        # Minimum days between completions (#1267): resting after this child's
        # last go, so "twice a week" can't be done on two days in a row.
        if self.min_gap_rest_until(chore, child_id) is not None:
            return False

        # Weather gate (#673): an outdoor chore stays hidden while the chosen
        # weather entity reports unsuitable conditions. Because this sits in the
        # availability path, a rained-off chore also stops counting as a
        # mandatory miss and can't break a streak.
        if not self._is_weather_ok_for_chore(chore):
            return False

        # Reactive chores (#674): once the deadline passes the chore is gone,
        # even before the next sweep soft-disables it.
        if self.chore_deadline_passed(chore):
            return False

        # Chore dependencies (FEAT-1): this chore unlocks only once every chore
        # it depends on has an approved completion today by this same child.
        if self.unmet_dependencies(chore, child_id):
            return False

        # Season pack quest-only chores (#1306): held back until this child
        # reaches that step, so one can't be used up before the quest needs it.
        if self.quest_step_locked(chore, child_id):
            return False

        # Skill tracks: a chore that needs a level of its skill stays shut
        # until this child has reached it.
        if self.skill_locked(chore, child_id):
            return False

        # Calendar moves/removals (#977): an occurrence removed from today, or
        # moved away from it, takes the chore off today's list; one moved onto
        # today puts it on, whatever the regular schedule says.
        override = self.occurrence_override(chore, dt_util.as_local(dt_util.now()).date())
        if override is False:
            return False

        schedule_mode = getattr(chore, "schedule_mode", "specific_days")

        # One-shot chores: only available on the day they were created
        if schedule_mode == "one_shot":
            created_date = getattr(chore, "created_date", "")
            if created_date:
                today = dt_util.as_local(dt_util.now()).date()
                try:
                    if date.fromisoformat(created_date) != today:
                        return False
                except ValueError:
                    pass
            return True

        if schedule_mode != "recurring":
            return True

        return self._recurrence_open_on(chore, child_id, dt_util.as_local(dt_util.now()).date(), override)

    def _first_come_last_completed(self, chore, own: dict) -> dict:
        """The latest last_completed record across a first_come chore's pool.

        A child's completion only stamps their own record, so without this a
        weekly first_come chore stayed open for the rest of the pool the day
        after one of them did it (#1239). A parent's completion already stamps
        every pool member. Rejecting or undoing a completion rewinds that
        child's own record, so the shared window reopens with it.
        """
        best = own or {}
        best_dt = parse_datetime(best.get("current") or "")
        for cid in self._chore_assignment_pool(chore):
            rec = self.storage.get_last_completed(chore.id, cid) or {}
            rec_dt = parse_datetime(rec.get("current") or "")
            if rec_dt is not None and (best_dt is None or rec_dt > best_dt):
                best, best_dt = rec, rec_dt
        return best

    def _recurrence_open_on(self, chore, child_id: str, today: date, override) -> bool:
        """Whether a recurring chore's window is open for ``child_id`` on ``today``.

        The recurrence part of is_chore_available_for_child, on any day, so
        recurrence_next_open can ask about the days ahead (#771). ``override``
        is the calendar move for that day (None / True; False never gets here).
        """
        recurrence = getattr(chore, "recurrence", "weekly")
        first_occurrence_mode = getattr(chore, "first_occurrence_mode", "available_immediately")
        recurrence_day = getattr(chore, "recurrence_day", "")
        recurrence_start = getattr(chore, "recurrence_start", "")

        interval_days = recurrence_interval_days(recurrence)
        window_days = interval_days or {"weekly": 7, "every_2_weeks": 14}.get(recurrence, 7)

        record = self.storage.get_last_completed(chore.id, child_id)
        if getattr(chore, "assignment_mode", "everyone") == "first_come":
            # One shared job (#1239): whoever in the pool did it last closes the
            # window for everyone, not just for themselves.
            record = self._first_come_last_completed(chore, record)
        current_iso = record.get("current")

        if override is True:
            # Moved onto today: open until it is done today. The regular window
            # and anchor maths would measure from the wrong day.
            try:
                return not current_iso or date.fromisoformat(current_iso[:10]) < today
            except (ValueError, TypeError):
                return True

        if not current_iso:
            # Never completed — a future recurrence anchor always defers
            # availability, regardless of first_occurrence_mode
            if recurrence_start:
                try:
                    if date.fromisoformat(recurrence_start) > today:
                        return False
                except ValueError:
                    pass
            if first_occurrence_mode == "wait_for_first_occurrence" and recurrence_day:
                target_dow = _DOW_MAP.get(recurrence_day.lower())
                if target_dow is not None and today.weekday() != target_dow:
                    return False
            return True

        try:
            last_dt = date.fromisoformat(current_iso[:10])
        except (ValueError, TypeError):
            return True
        # A completion of a moved occurrence counts from the day it was moved
        # from, so moving one week's chore doesn't shift every week after it.
        last_dt = self.occurrence_origin(chore, last_dt)

        # every_<N>_days with anchor — check alignment
        if interval_days and recurrence_start:
            try:
                anchor = date.fromisoformat(recurrence_start)
                days_since_anchor = (today - anchor).days
                if days_since_anchor < 0:
                    return False
                if days_since_anchor % interval_days != 0:
                    return False
                return last_dt < today
            except ValueError:
                pass

        # weekly/every_2_weeks with specific day — only available on that day
        if recurrence_day and recurrence in ("weekly", "every_2_weeks"):
            target_dow = _DOW_MAP.get(recurrence_day.lower())
            if target_dow is not None and today.weekday() != target_dow:
                return False

        # Month-based recurrences use real calendar months so availability
        # matches the calendar projection (a "monthly" chore re-opens on the
        # same day next month, not after a fixed 30 days)
        month_steps = _MONTH_STEPS.get(recurrence)
        if month_steps:
            return today >= _add_months(last_dt, month_steps)

        days_since = (today - last_dt).days
        return days_since >= window_days

    def recurrence_next_open(self, chore, child_id: str, today: date | None = None) -> date | None:
        """The next day a recurring chore in its cooldown opens for this child.

        None when it isn't recurring, is open today, or doesn't open within a
        year (a far-off anchor, a disabled chore). Only the recurrence window is
        asked: a vacation or rota day off on that date isn't foreseen, so the
        card says "next" rather than promising the day (#771).
        """
        if getattr(chore, "schedule_mode", "specific_days") != "recurring" or not getattr(chore, "enabled", True):
            return None
        today = today or dt_util.as_local(dt_util.now()).date()
        if self._recurrence_open_on(
            chore, child_id, today, self.occurrence_override(chore, today)
        ) and not self.min_gap_rest_until(chore, child_id, today):
            return None
        for step in range(1, 367):
            day = today + timedelta(days=step)
            override = self.occurrence_override(chore, day)
            if override is False or term_hidden(self, chore, day):
                continue
            if self._recurrence_open_on(chore, child_id, day, override) and not self.min_gap_rest_until(
                chore, child_id, day
            ):
                return day
        return None

    def chore_next_open(self, chore, child_id: str, today: date | None = None) -> date | None:
        """The next day a chore that is shut today opens again for this child.

        A recurring chore asks its recurrence window (which also honours the
        minimum gap); any other chore only has the gap (#1267) to wait out.
        A pack chore waiting for its quest step has no date to give (#1306).
        """
        if self.quest_step_locked(chore, child_id) or self.skill_locked(chore, child_id):
            return None
        if getattr(chore, "schedule_mode", "specific_days") == "recurring":
            return self.recurrence_next_open(chore, child_id, today)
        return self.min_gap_rest_until(chore, child_id, today)

    @staticmethod
    def min_days_between(chore) -> int:
        """The chore's minimum gap in days, or 0 when off (0 and 1 both mean off)."""
        try:
            gap = int(getattr(chore, "min_days_between", 0) or 0)
        except (TypeError, ValueError):
            return 0
        return gap if gap > 1 else 0

    def _completion_days(self, chore, child_id: str) -> set[date]:
        """Local days with a completion of ``chore`` that counts for ``child_id``.

        Pending completions count, as for the weekly target, so a slow approval
        doesn't open the chore early. Bonus sub-tasks don't.
        """
        days: set[date] = set()
        for comp in self._cached_completions_for_chore(chore.id):
            if getattr(comp, "bonus_subtask_id", ""):
                continue
            if not self._counts_toward_child_quota(chore, comp.child_id, child_id, getattr(comp, "for_child_id", "")):
                continue
            try:
                days.add(dt_util.as_local(comp.completed_at).date())
            except (AttributeError, TypeError, ValueError):
                continue
        return days

    def min_gap_rest_until(self, chore, child_id: str, day: date | None = None) -> date | None:
        """The day the chore opens again when ``day`` falls inside its rest (#1267).

        After a completion on day D the chore rests until D + min_days_between,
        midnight-rounded. Only completions before ``day`` count: a second go on
        the same day is the daily limit's business. None when the chore has no
        gap or ``day`` (default today) isn't inside one.
        """
        gap = self.min_days_between(chore)
        if not gap:
            return None
        day = day or dt_util.as_local(dt_util.now()).date()
        before = [d for d in self._completion_days(chore, child_id) if d < day]
        if not before:
            return None
        opens = max(before) + timedelta(days=gap)
        return opens if opens > day else None

    def min_gap_conflict(self, chore, child_id: str, day: date) -> date | None:
        """A completion within the minimum gap of ``day``, either side (#1267).

        For logging a job on a past day: it must keep its distance from the
        goes after it as well as the ones before.
        """
        gap = self.min_days_between(chore)
        if not gap:
            return None
        near = sorted(d for d in self._completion_days(chore, child_id) if d != day and abs((d - day).days) < gap)
        return near[0] if near else None

    def weekly_completion_count(self, chore_id: str, child_id: str, on: date | None = None) -> int:
        """How many times ``child_id`` has completed ``chore_id`` this week.

        Monday-anchored, matching the Challenges period convention. Bonus
        sub-tasks don't count; pending completions do, so a chore can't be
        submitted a fourth time just because the parent hasn't got round to
        approving the third yet.

        ``on`` asks about the week containing that day instead of this one, for
        a job being logged against a past week.
        """
        anchor = on or dt_util.as_local(dt_util.now()).date()
        week_start = anchor - timedelta(days=anchor.weekday())
        week_end = week_start + timedelta(days=6)
        # A chore with set times counts once per day, when all its times are done.
        chore = self.get_chore(chore_id) if hasattr(self, "get_chore") else None
        if chore is not None and chore_has_times(chore):
            return self.set_times_full_days(chore, child_id, [week_start + timedelta(days=i) for i in range(7)])
        count = 0
        for comp in self._cached_completions_for_chore(chore_id):
            if comp.child_id != child_id or getattr(comp, "bonus_subtask_id", ""):
                continue
            try:
                if week_start <= dt_util.as_local(comp.completed_at).date() <= week_end:
                    count += 1
            except (AttributeError, TypeError, ValueError):
                continue
        return count

    def weekly_target_met(self, chore, child_id: str, on: date | None = None) -> bool:
        """True when a weekly-target chore has had its quota filled this week.

        ``on`` checks the week containing that day (see ``weekly_completion_count``).
        """
        target = int(getattr(chore, "weekly_target", 0) or 0)
        if target <= 0:
            return False
        return self.weekly_completion_count(chore.id, child_id, on) >= target

    @staticmethod
    def _week_key(when) -> str:
        """Monday (ISO date) of the local week ``when`` falls in."""
        day = dt_util.as_local(when).date()
        return (day - timedelta(days=day.weekday())).isoformat()

    def _weekly_approved_count(self, chore_id: str, child_id: str, week: str, exclude_id: str = "") -> int:
        """Approved, non-bonus completions of a chore by a child in ``week``.

        Unlike ``weekly_completion_count`` this ignores pending work: the target
        bonus (#1044) is points, and points are only paid on approval.
        """
        chore = self.get_chore(chore_id) if hasattr(self, "get_chore") else None
        if chore is not None and chore_has_times(chore):
            start = date.fromisoformat(week)
            return self.set_times_full_days(
                chore,
                child_id,
                [start + timedelta(days=i) for i in range(7)],
                approved_only=True,
                exclude_id=exclude_id,
            )
        count = 0
        for comp in self.storage.get_completions():
            if (
                comp.id == exclude_id
                or comp.chore_id != chore_id
                or comp.child_id != child_id
                or not comp.approved
                or comp.bonus_subtask_id
            ):
                continue
            try:
                if self._week_key(comp.completed_at) == week:
                    count += 1
            except (AttributeError, TypeError, ValueError):
                continue
        return count

    async def _async_pay_weekly_target_bonus(self, chore, child, completion) -> None:
        """Pay the chore's weekly target bonus once its week's quota is approved (#1044).

        Paid once per chore, child and week — the week the completions belong
        to, so approving last Sunday's work on a Monday still settles last
        week. ``_reverse_weekly_target_bonus`` takes it back if the week drops
        below the target again.
        """
        bonus = int(getattr(chore, "weekly_target_bonus", 0) or 0)
        target = int(getattr(chore, "weekly_target", 0) or 0)
        if bonus <= 0 or target <= 0 or completion.bonus_subtask_id:
            return
        week = self._week_key(completion.completed_at)
        paid = dict(self.storage.get_weekly_target_bonus(chore.id, child.id))
        if week in paid:
            return
        if self._weekly_approved_count(chore.id, child.id, week) < target:
            return
        # Claim the week before anything below can suspend, so two approvals
        # landing together can't both pay it. Only the last few weeks are kept.
        paid[week] = bonus
        self.storage.set_weekly_target_bonus(chore.id, child.id, dict(sorted(paid.items())[-4:]))
        child.points += bonus
        child.total_points_earned += bonus
        child.career_score = child.total_points_earned - child.total_penalties_received
        self.storage.add_points_transaction(
            PointsTransaction(
                child_id=child.id,
                points=bonus,
                reason=f"Weekly target bonus: {chore.name}",
                reason_key="weekly_target_bonus",
                reason_params={"name": chore.name},
                created_at=dt_util.now(),
            )
        )
        await self._maybe_level_up(child)
        self.storage.update_child(child)
        _LOGGER.info("Weekly target for '%s' reached by %s (+%d)", chore.name, child.name, bonus)
        self.hass.bus.async_fire(
            "taskmate_weekly_target_reached",
            {
                "child_id": child.id,
                "child_name": child.name,
                "chore_id": chore.id,
                "chore_name": chore.name,
                "target": target,
                "bonus": bonus,
                "timestamp": dt_util.now().isoformat(),
            },
        )
        await self._celebrate(
            child,
            "weekly_target_reached",
            notify_strings.render(
                self.hass,
                "celebrate_weekly_target",
                {"child_name": child.name, "chore_name": chore.name, "bonus": bonus},
            ),
            tier=2,
            extra={"chore_id": chore.id, "bonus": bonus},
        )

    def _reverse_weekly_target_bonus(self, completion, child) -> None:
        """Refund a paid weekly target bonus the approved ``completion`` no
        longer leaves standing (#1044). The caller syncs the career score."""
        if completion.bonus_subtask_id or not child:
            return
        week = self._week_key(completion.completed_at)
        paid = dict(self.storage.get_weekly_target_bonus(completion.chore_id, child.id))
        if week not in paid:
            return
        chore = self.get_chore(completion.chore_id)
        target = int(getattr(chore, "weekly_target", 0) or 0)
        if target > 0 and (
            self._weekly_approved_count(completion.chore_id, child.id, week, exclude_id=completion.id) >= target
        ):
            return
        refund = int(paid.pop(week) or 0)
        self.storage.set_weekly_target_bonus(completion.chore_id, child.id, paid or None)
        if refund <= 0:
            return
        child.points = self._balance_after_reversal(child, refund)
        child.total_points_earned = max(0, child.total_points_earned - refund)
        self.storage.add_points_transaction(
            PointsTransaction(
                child_id=child.id,
                points=-refund,
                reason=f"Weekly target bonus reversed: {getattr(chore, 'name', '')}".rstrip(": "),
                reason_key="weekly_target_bonus_reversed",
                reason_params={"name": getattr(chore, "name", "")},
                created_at=dt_util.now(),
            ),
            reverses_season=True,
        )

    @staticmethod
    def _counts_toward_child_quota(chore, completion_child_id: str, child_id: str, for_child_id: str = "") -> bool:
        """Whether a completion counts toward ``child_id``'s daily limit for ``chore``.

        A parent completion (``__parent__``) closes the chore for the whole pool,
        so it counts for every child — the same rule the child card applies (#1082).
        first_come is the exception: there the parent completion fills the shared
        race quota instead (``_is_rotation_done_today``), and nobody won it.
        A parent completion with ``for_child_id`` set closes it for that one
        child only (#1096).
        """
        if completion_child_id == child_id:
            return True
        if completion_child_id != "__parent__" or getattr(chore, "assignment_mode", "everyone") == "first_come":
            return False
        return not for_child_id or for_child_id == child_id

    def _weekly_target_refund_owed(self, completion, child) -> int:
        """What ``_reverse_weekly_target_bonus`` would take back, without doing it."""
        if completion.bonus_subtask_id or not child:
            return 0
        week = self._week_key(completion.completed_at)
        paid = dict(self.storage.get_weekly_target_bonus(completion.chore_id, child.id))
        if week not in paid:
            return 0
        chore = self.get_chore(completion.chore_id)
        target = int(getattr(chore, "weekly_target", 0) or 0)
        if target > 0 and (
            self._weekly_approved_count(completion.chore_id, child.id, week, exclude_id=completion.id) >= target
        ):
            return 0
        return max(0, int(paid.get(week) or 0))

    def _is_chore_completable_by_child(self, chore, child_id: str) -> bool:
        """Whether ``child_id`` may complete ``chore`` right now (card parity).

        Combines ``is_chore_available_for_child``
        (enabled/vacation/disabled_for/rotation/visibility/weather/deadline/
        recurrence) with everyone-mode ``assigned_to`` membership and the
        ``specific_days`` ``due_days`` day-of-week filter. Does NOT apply the
        daily-limit cap — callers handle that. This is the single source of
        truth the child card, the todo platform and the completion path share.
        """
        if not self.is_chore_available_for_child(chore, child_id):
            return False
        # An open make-it-right offer is for this child, today, whatever the chore's rota.
        if self.open_redemption_for(chore.id, child_id) is not None:
            return True
        assigned = getattr(chore, "assigned_to", []) or []
        if assigned and child_id not in assigned:
            return False
        if getattr(chore, "schedule_mode", "specific_days") == "specific_days":
            due_days = getattr(chore, "due_days", []) or []
            if due_days:
                today = dt_util.as_local(dt_util.now()).date()
                dow = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")[today.weekday()]
                # An occurrence moved onto today (#977) is due whatever the weekday.
                if dow not in due_days and self.occurrence_override(chore, today) is not True:
                    return False
        return True

    def get_due_chores_for_child(self, child_id: str) -> list:
        """Chores this child should still act on today (their outstanding to-dos).

        The single backend definition matching what the child card surfaces:
        assigned to the child, scheduled/available today, and not yet completed
        up to the daily limit. ``is_chore_available_for_child`` already covers
        enabled/vacation/disabled_for/rotation/visibility/recurrence; on top of
        that this adds the everyone-mode ``assigned_to`` membership, the
        ``specific_days`` ``due_days`` filter, and the completed-today cap.
        Used by the todo platform (and reusable by cards/automations).
        """
        today = dt_util.as_local(dt_util.now()).date()
        out = []
        # Sent back to redo by an inspection (#981): owed again today.
        redo_ids = self.inspection_redo_completion_ids()
        with self.availability_build_scope():
            completions = [c for c in self._cached_completions() if c.id not in redo_ids]
            for chore in self.storage.get_chores():
                if not self._is_chore_completable_by_child(chore, child_id):
                    continue
                # Set times: owed while a time is still to come or open; a
                # missed one is gone for the day.
                if chore_has_times(chore):
                    if self.set_times_outstanding(chore, child_id) and not self.weekly_target_met(chore, child_id):
                        out.append(chore)
                    continue
                limit = getattr(chore, "daily_limit", 1) or 1
                done = 0
                for c in completions:
                    if c.chore_id != chore.id or not self._counts_toward_child_quota(
                        chore, c.child_id, child_id, getattr(c, "for_child_id", "")
                    ):
                        continue
                    if getattr(c, "bonus_subtask_id", ""):
                        continue
                    try:
                        if dt_util.as_local(c.completed_at).date() == today:
                            done += 1
                    except (AttributeError, TypeError, ValueError):
                        continue
                if done >= limit:
                    continue
                # Weekly target (#883): filled the week's quota, so nothing is
                # owed until Monday even on a day the chore is scheduled.
                if self.weekly_target_met(chore, child_id):
                    continue
                out.append(chore)
        return out

    def get_today_board(self) -> dict:
        """Every chore each child has today and where it stands (#966).

        Feeds the admin panel's Today page. Unlike ``get_due_chores_for_child``
        (outstanding only) this keeps the chores already done, so the panel can
        show done/total. A chore is on a child's board when it is still
        completable today, when they completed it today (a finished recurring
        chore is no longer "available", but it was still today's), or when a
        mandatory miss is waiting for it today.

        Status per chore: ``done`` (approved, up to the daily limit), ``pending``
        (up to the limit, some awaiting approval), ``missed`` (a pending
        mandatory miss for today) or ``todo``.
        """
        today = dt_util.as_local(dt_util.now()).date()
        today_iso = today.isoformat()
        missed = {(m.child_id, m.chore_id) for m in self.storage.get_mandatory_misses() if m.due_date == today_iso}
        children = []
        redo_ids = self.inspection_redo_completion_ids()
        with self.availability_build_scope():
            done_today: dict[tuple[str, str], list[bool]] = {}
            for c in self._cached_completions():
                # Sent back to redo by an inspection (#981): not done any more.
                if getattr(c, "bonus_subtask_id", "") or c.id in redo_ids:
                    continue
                try:
                    if dt_util.as_local(c.completed_at).date() != today:
                        continue
                except (AttributeError, TypeError, ValueError):
                    continue
                # A parent completion for one child (#1096) is that child's alone.
                owner = getattr(c, "for_child_id", "") or c.child_id
                done_today.setdefault((owner, c.chore_id), []).append(bool(c.approved))
            chores = self.storage.get_chores()
            for child in self.storage.get_children():
                items = []
                for chore in chores:
                    # Set times: one entry per chore, with each time's state;
                    # it counts once, as done when every time is ticked.
                    if chore_has_times(chore):
                        states = self.set_time_states(chore, child.id)
                        ticked = [s for s in states.values() if s in ("done", "pending")]
                        if not ticked and not self._is_chore_completable_by_child(chore, child.id):
                            continue
                        values = list(states.values())
                        if len(ticked) == len(values):
                            status = "done" if all(s == "done" for s in values) else "pending"
                        elif any(s in ("now", "later") for s in values):
                            status = "todo"
                        else:
                            status = "missed"
                        items.append(
                            {
                                "chore_id": chore.id,
                                "status": status,
                                "count": len(ticked),
                                "limit": len(values),
                                "times": [
                                    {"id": t.id, "name": t.name or t.start, "state": states[t.id]} for t in chore.times
                                ],
                            }
                        )
                        continue
                    flags = done_today.get((child.id, chore.id), [])
                    if self._counts_toward_child_quota(chore, "__parent__", child.id):
                        flags = flags + done_today.get(("__parent__", chore.id), [])
                    limit = max(int(getattr(chore, "daily_limit", 1) or 1), 1)
                    open_today = (
                        len(flags) < limit
                        and self._is_chore_completable_by_child(chore, child.id)
                        and not self.weekly_target_met(chore, child.id)
                    )
                    if open_today:
                        status = "missed" if (child.id, chore.id) in missed else "todo"
                    elif flags:
                        status = "done" if all(flags) else "pending"
                    elif (child.id, chore.id) in missed:
                        status = "missed"
                    else:
                        continue
                    items.append({"chore_id": chore.id, "status": status, "count": len(flags), "limit": limit})
                children.append(
                    {
                        "child_id": child.id,
                        "due": len(items),
                        "done": sum(1 for i in items if i["status"] in ("done", "pending")),
                        "chores": items,
                    }
                )
        return {"date": today_iso, "children": children}

    async def async_record_daily_progress(self, _now=None) -> None:
        """Store today's done/total per child for the Today page's week view (#966).

        Runs just before midnight, while "today" is still the day being recorded;
        the scheduled-chore rules only know about the current day, so a past
        day's total can't be worked out afterwards.
        """
        board = self.get_today_board()
        cutoff = (dt_util.as_local(dt_util.now()).date() - timedelta(days=DAILY_PROGRESS_KEEP_DAYS)).isoformat()
        for entry in board["children"]:
            self.storage.upsert_daily_progress(entry["child_id"], board["date"], entry["due"], entry["done"], cutoff)
        await self.storage.async_save()

    def daily_progress_state(self, days: int = 7, board: dict | None = None) -> dict:
        """Last ``days`` days of stored done/total per child, today included live.

        ``board`` is today's ``get_today_board()`` when the caller already has it.
        """
        if board is None:
            board = self.get_today_board()
        today = date.fromisoformat(board["date"])
        dates = [(today - timedelta(days=n)).isoformat() for n in range(days - 1, -1, -1)]
        out = {}
        for child in self.storage.get_children():
            stored = {e.get("date"): e for e in self.storage.get_daily_progress(child.id)}
            live = next((e for e in board["children"] if e["child_id"] == child.id), None)
            if live:
                stored[board["date"]] = {"due": live["due"], "done": live["done"]}
            out[child.id] = [
                {"date": d, "due": stored[d].get("due", 0), "done": stored[d].get("done", 0)}
                if d in stored
                else {"date": d}
                for d in dates
            ]
        return {"board": board, "history": out}

    async def _async_expire_dated_chores(self) -> None:
        """Soft-disable any enabled chore whose expires_on date has passed."""
        today = dt_util.as_local(dt_util.now()).date()
        changed = False
        for chore in self.storage.get_chores():
            if not getattr(chore, "enabled", True):
                continue
            expires_on = getattr(chore, "expires_on", "")
            if not expires_on:
                continue
            try:
                if date.fromisoformat(expires_on) < today:
                    chore.enabled = False
                    self.storage.update_chore(chore)
                    changed = True
                    _LOGGER.info(
                        "Chore '%s' expired (expires_on %s, today %s)",
                        chore.name,
                        expires_on,
                        today.isoformat(),
                    )
            except ValueError:
                continue
        if changed:
            await self.storage.async_save()
            await self.async_refresh()

    async def _async_expire_one_shot_chores(self) -> None:
        """Soft-disable one-shot chores whose created_date is before today.

        A postponed copy (#1427) is left for async_retire_postponed_copies,
        which runs once the night's missed mandatory chores have been found.
        """

        today = dt_util.as_local(dt_util.now()).date()
        changed = False

        for chore in self.storage.get_chores():
            if getattr(chore, "schedule_mode", "specific_days") != "one_shot" or is_postponed_copy(chore):
                continue
            if not getattr(chore, "enabled", True):
                continue
            created_date = getattr(chore, "created_date", "")
            if not created_date:
                continue
            try:
                if date.fromisoformat(created_date) < today:
                    chore.enabled = False
                    self.storage.update_chore(chore)
                    changed = True
                    _LOGGER.info(
                        "One-shot chore '%s' expired (created %s, today %s)",
                        chore.name,
                        created_date,
                        today.isoformat(),
                    )
            except ValueError:
                continue

        if changed:
            await self.storage.async_save()
            await self.async_refresh()

    async def async_set_chore_order(self, child_id: str, chore_order: list[str]) -> None:
        """Set the chore order for a child."""
        child = self.get_child(child_id)
        if not child:
            raise TaskMateError("child_not_found", child_id=child_id)

        child.chore_order = chore_order
        self.storage.update_child(child)
        await self.storage.async_save()
        await self.async_refresh()

    async def async_sort_chore_orders(self, sort_by: str, child_ids: list[str] | None = None) -> int:
        """Sort every child's manual chore order once by a preset (#1231).

        Writes the sorted list into each child's own ``chore_order`` (all of
        them, or just ``child_ids``) and saves once, so the reorder card can
        fine-tune it afterwards. Returns how many children were updated.
        """
        if sort_by not in CHORE_SORT_PRESETS:
            raise TaskMateError("chore_sort_unknown", sort=sort_by)
        chores = self.storage.get_chores()
        periods = self.get_time_periods() if sort_by == "time" else None
        wanted = set(child_ids) if child_ids else None
        updated = 0
        for child in self.storage.get_children():
            if wanted is not None and child.id not in wanted:
                continue
            child.chore_order = sorted_chore_ids(sort_by, chores, child.chore_order, periods)
            self.storage.update_child(child)
            updated += 1
        if updated:
            await self.storage.async_save()
            await self.async_refresh()
        return updated

    async def async_set_global_chore_order(self, chore_order: list[str]) -> None:
        """Set the global chore display order."""
        self.storage.set_chore_display_order(chore_order)
        await self.storage.async_save()
        await self.async_refresh()

    # Task group operations

    def get_task_groups(self):
        """Return all task groups."""
        return self.storage.get_task_groups()

    def get_task_group(self, group_id: str):
        """Return a task group by ID."""
        return self.storage.get_task_group(group_id)

    def get_task_group_for_chore(self, chore_id: str):
        """Return the (at most one) task group containing the given chore."""
        return self.storage.get_task_group_for_chore(chore_id)

    def _validate_task_group_members(self, chore_ids: list[str], exclude_group_id: str = "") -> None:
        """Raise ValueError if any chore can't legally join a group.

        Rules:
        - chore must exist.
        - chore.assignment_mode must be a rotation mode (not 'everyone').
        - chore must not already belong to a different group.
        """
        seen: set[str] = set()
        for chore_id in chore_ids:
            if chore_id in seen:
                raise TaskMateError("task_group_duplicate_chore", chore_id=chore_id)
            seen.add(chore_id)
            chore = self.storage.get_chore(chore_id)
            if not chore:
                raise TaskMateError("chore_unknown", chore_id=chore_id)
            if getattr(chore, "assignment_mode", "everyone") == "everyone":
                raise TaskMateError("task_group_everyone_mode", name=chore.name)
            existing_group = self.storage.get_task_group_for_chore(chore_id)
            if existing_group and existing_group.id != exclude_group_id:
                raise TaskMateError("task_group_already_member", name=chore.name, group=existing_group.name)

    async def async_add_task_group(self, name: str, policy: str, chore_ids: list[str] | None = None):
        """Create a task group."""
        from .models import TaskGroup

        if policy not in ("sticky", "spread"):
            raise TaskMateError("task_group_unknown_policy", policy=policy)
        chore_ids = list(chore_ids or [])
        self._validate_task_group_members(chore_ids)
        group = TaskGroup(name=name, policy=policy, chore_ids=chore_ids)
        self.storage.add_task_group(group)
        await self.storage.async_save()
        await self.async_refresh()
        return group

    async def async_update_task_group(
        self,
        group_id: str,
        name: str | None = None,
        policy: str | None = None,
        chore_ids: list[str] | None = None,
    ):
        """Update an existing task group."""
        group = self.storage.get_task_group(group_id)
        if not group:
            raise TaskMateError("task_group_unknown", group_id=group_id)
        if policy is not None:
            if policy not in ("sticky", "spread"):
                raise TaskMateError("task_group_unknown_policy", policy=policy)
            group.policy = policy
        if name is not None:
            group.name = name
        if chore_ids is not None:
            new_chore_ids = list(chore_ids)
            self._validate_task_group_members(new_chore_ids, exclude_group_id=group_id)
            group.chore_ids = new_chore_ids
        self.storage.update_task_group(group)
        await self.storage.async_save()
        await self.async_refresh()
        return group

    async def async_remove_task_group(self, group_id: str) -> None:
        """Delete a task group."""
        self.storage.remove_task_group(group_id)
        await self.storage.async_save()
        await self.async_refresh()
