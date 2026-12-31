"""Data models for TaskMate integration."""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Final

from .const import (
    AGE_GROUPS,
    AUCTION_STATUSES,
    BOUNTY_STATUSES,
    CELEBRATION_STYLES,
    CHORE_STAGES,
    HANDOVER_NOTE_MAX_LENGTH,
    MAX_CHORE_TAGS,
    TAG_ID_MAX_LENGTH,
)
from .errors import TaskMateError
from .mystery_box import clean_claim_prize, clean_id_lists, clean_id_map, load_prizes

_LOGGER = logging.getLogger(__name__)


def generate_id() -> str:
    """Generate a unique ID.

    Returns the first 16 hex chars of a UUID4 (64 bits). Short enough to
    use in dotted HA keys and service-call payloads without being unwieldy;
    still provides ~1.8e19 values, far more than the entities a household
    will ever create.
    """
    return str(uuid.uuid4()).replace("-", "")[:16]


def local_today_iso() -> str:
    """Today's local date as ``YYYY-MM-DD``."""
    from homeassistant.util import dt as dt_util

    return dt_util.as_local(dt_util.now()).date().isoformat()


def _iso_date_or_today(value) -> str:
    """A stored ``YYYY-MM-DD``, or today when missing or unreadable."""
    try:
        return date.fromisoformat(str(value)).isoformat()
    except (TypeError, ValueError):
        return local_today_iso()


def dt_util_now_iso() -> str:
    """Current local time as an ISO string (module-level so dataclass defaults can use it)."""
    from homeassistant.util import dt as dt_util

    return dt_util.now().isoformat()


def parse_datetime(value: str | datetime | None) -> datetime | None:
    """Parse a datetime value, ensuring timezone awareness.

    If the datetime is naive (no timezone info), assume UTC for backward
    compatibility. All newly stored datetimes include timezone info via
    format_datetime(), so naive values only appear in legacy data.

    An empty or blank string means "no date" and returns None quietly;
    callers pass "" for a missing value, so warning on it flooded the log
    on every refresh (#1298). Other unparseable strings still warn.
    """
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
    if isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value)
        except (ValueError, TypeError):
            _LOGGER.warning("Could not parse stored datetime %r", value)
            return None
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt
    return None


def parse_quality_rating(value: Any) -> int:
    """Parse a stored 1-3 star quality rating (#927); anything else is 0 (unrated)."""
    if value is None or isinstance(value, bool):
        return 0
    try:
        rating = int(value)
    except (ValueError, TypeError, OverflowError):
        return 0
    return rating if 1 <= rating <= 3 else 0


def parse_optional_points(value: Any) -> int | None:
    """Parse a stored points figure, or None for "not recorded".

    Used for fields that snapshot a value at the moment it applied. ``None``
    marks a record written before the field existed, so callers can fall back
    to recalculating; anything unusable is treated the same way rather than
    being trusted as a number.
    """
    if value is None or isinstance(value, bool):
        return None
    try:
        points = int(value)
    except (ValueError, TypeError, OverflowError):
        _LOGGER.warning("Ignoring unusable stored points value %r", value)
        return None
    return None if points < 0 else points


def format_datetime(dt: datetime | None) -> str | None:
    """Format a datetime as ISO string with timezone info.

    Converts to UTC before formatting to ensure consistency.
    """
    if dt is None:
        return None
    # Ensure we have timezone info
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    # Convert to UTC and format with 'Z' suffix for clarity
    utc_dt = dt.astimezone(timezone.utc)
    # Use isoformat but replace +00:00 with Z for cleaner output
    return utc_dt.isoformat().replace("+00:00", "Z")


TEMPLATE_ID_MAX_LENGTH = 80
_TEMPLATE_ID_RE = re.compile(r"[a-z0-9_.]+")


def clean_template_id(raw: Any) -> str:
    """A library template id (``make_bed``, ``pack.pet_care.2``) or "".

    Anything else — a restored backup's junk, a too-long string — reads as
    "", which only means the library won't recognise the item as added.
    """
    value = str(raw or "").strip()
    if len(value) > TEMPLATE_ID_MAX_LENGTH or not _TEMPLATE_ID_RE.fullmatch(value):
        return ""
    return value


def normalize_tag_ids(raw: Any) -> list[str]:
    """Clean a chore's linked HA tag ids (#923).

    Ids are compared exactly against ``tag_scanned`` events, so surrounding
    whitespace (easy to paste in with a free-text id) would silently never
    match. Blanks and duplicates are dropped, order is kept, and the list is
    capped so a crafted import can't bloat the store.
    """
    if not isinstance(raw, (list, tuple)):
        return []
    out: list[str] = []
    for item in raw:
        text = str(item or "").strip()[:TAG_ID_MAX_LENGTH]
        if text and text not in out:
            out.append(text)
    return out[:MAX_CHORE_TAGS]


def optional_float(value: Any) -> float | None:
    """Coerce a stored/user value to a float, or None when it isn't set.

    Used for limits where 0 is a meaningful value (a 0 °C threshold is real),
    so the usual "0 means off" sentinel can't be used. Empty strings and
    unparseable values both read as "no limit".
    """
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


@dataclass
class TimedSession:
    """Tracks an active or paused timed-task session."""

    chore_id: str
    child_id: str
    state: str = "stopped"  # "running" | "paused" | "stopped"
    segments: list[dict[str, Any]] = field(default_factory=list)
    total_seconds_today: int = 0
    session_date: str = ""  # ISO date this session belongs to
    id: str = field(default_factory=generate_id)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TimedSession":
        return cls(
            chore_id=data.get("chore_id", ""),
            child_id=data.get("child_id", ""),
            state=data.get("state", "stopped"),
            segments=list(data.get("segments", [])),
            total_seconds_today=data.get("total_seconds_today", 0),
            session_date=data.get("session_date", ""),
            id=data.get("id") or generate_id(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "chore_id": self.chore_id,
            "child_id": self.child_id,
            "state": self.state,
            "segments": self.segments,
            "total_seconds_today": self.total_seconds_today,
            "session_date": self.session_date,
            "id": self.id,
        }


@dataclass
class BonusSubTask:
    """An optional bonus sub-task embedded within a parent chore."""

    name: str
    points: int = 5
    description: str = ""
    id: str = field(default_factory=generate_id)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BonusSubTask:
        return cls(
            name=data.get("name", ""),
            points=data.get("points", 5),
            description=data.get("description", ""),
            id=data.get("id") or generate_id(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "points": self.points,
            "description": self.description,
            "id": self.id,
        }


@dataclass
class ChoreStep:
    """One required step of a multipart chore (#1253).

    A chore with ``steps`` is a checklist: the child ticks each step off and
    the chore itself is only completed (and paid) once every step is done.
    Unlike a BonusSubTask a step earns nothing on its own.
    """

    name: str = ""
    id: str = field(default_factory=generate_id)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ChoreStep:
        return cls(
            name=str(data.get("name", "") or "").strip()[:CHORE_STEP_NAME_MAX_LENGTH],
            id=str(data.get("id") or "") or generate_id(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name}


# Steps per multipart chore (#1253).
MAX_CHORE_STEPS = 20
CHORE_STEP_NAME_MAX_LENGTH = 100


def clean_chore_steps(raw: Any) -> list[ChoreStep]:
    """Stored steps coerced to a valid ordered list; anything broken is dropped.

    Loading never raises, so a step with no name or a repeated id is skipped
    and the list is cut at ``MAX_CHORE_STEPS``. Saving a chore goes through
    ``validate_chore_steps``, which refuses the same problems with a message.
    """
    if not isinstance(raw, list):
        return []
    out: list[ChoreStep] = []
    seen: set[str] = set()
    for item in raw:
        if isinstance(item, ChoreStep):
            step = ChoreStep(name=item.name, id=item.id)
        elif isinstance(item, dict):
            step = ChoreStep.from_dict(item)
        else:
            continue
        if not step.name or step.id in seen:
            continue
        seen.add(step.id)
        out.append(step)
    return out[:MAX_CHORE_STEPS]


def validate_chore_steps(raw: Any, *, task_type: str = "standard", has_times: bool = False) -> list[ChoreStep]:
    """Parse the steps a parent sent, raising TaskMateError on any problem.

    At most ``MAX_CHORE_STEPS``, each with a name. A timed task or a chore
    with set times can't also be a multipart chore: neither is completed
    with a single tap that the last step could stand in for.
    """
    if raw in (None, ""):
        return []
    if not isinstance(raw, list):
        raise TaskMateError("chore_steps_not_list")
    if not raw:
        return []
    if len(raw) > MAX_CHORE_STEPS:
        raise TaskMateError("chore_steps_too_many", max=MAX_CHORE_STEPS)
    if task_type == "timed":
        raise TaskMateError("chore_steps_timed")
    if has_times:
        raise TaskMateError("chore_steps_set_times")
    for item in raw:
        name = item.get("name") if isinstance(item, dict) else getattr(item, "name", None)
        if not str(name or "").strip():
            raise TaskMateError("chore_steps_need_name")
    return clean_chore_steps(raw)


@dataclass
class ChoreTime:
    """One set time of day a chore comes up ("Wash hands · Lunch").

    A chore with ``times`` is ticked off once per time instead of up to
    ``daily_limit`` times whenever. Each time is only open between ``start``
    and ``end`` (local "HH:MM", same day), plus the chore's claim allowance.
    """

    name: str = ""
    start: str = "08:00"
    end: str = "09:00"
    points: int = 1
    id: str = field(default_factory=generate_id)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ChoreTime:
        return cls(
            name=str(data.get("name", "") or "").strip()[:CHORE_TIME_NAME_MAX_LENGTH],
            start=str(data.get("start", "") or ""),
            end=str(data.get("end", "") or ""),
            points=_clamp_int(data.get("points"), 0, MAX_CHORE_TIME_POINTS),
            id=str(data.get("id") or "") or generate_id(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "start": self.start, "end": self.end, "points": self.points}


# Set times per chore (several times a day).
MAX_CHORE_TIMES = 5
CHORE_TIME_NAME_MAX_LENGTH = 30
MAX_CHORE_TIME_POINTS = 1000


def _hhmm_minutes(value: str) -> int | None:
    """Minutes past midnight for "HH:MM", or None when it isn't one."""
    try:
        hours, minutes = str(value).split(":")
        h, m = int(hours), int(minutes)
    except (ValueError, TypeError):
        return None
    if not (0 <= h <= 23 and 0 <= m <= 59):
        return None
    return h * 60 + m


def clean_chore_times(raw: Any) -> list[ChoreTime]:
    """Stored set times coerced to a valid list; anything broken is dropped.

    Loading never raises (a hand-edited store or an old backup must not stop
    the integration), so this keeps the times that make sense on their own,
    in start order, without overlaps, and at most ``MAX_CHORE_TIMES``.
    Creating or editing a chore goes through ``validate_chore_times``, which
    refuses the same problems with a message instead.
    """
    if not isinstance(raw, list):
        return []
    times: list[ChoreTime] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        t = ChoreTime.from_dict(item)
        start, end = _hhmm_minutes(t.start), _hhmm_minutes(t.end)
        if start is None or end is None or end <= start or t.id in seen:
            continue
        seen.add(t.id)
        times.append(t)
    times.sort(key=lambda t: _hhmm_minutes(t.start) or 0)
    out: list[ChoreTime] = []
    for t in times:
        if out and (_hhmm_minutes(t.start) or 0) < (_hhmm_minutes(out[-1].end) or 0):
            continue
        out.append(t)
    return out[:MAX_CHORE_TIMES]


def validate_chore_times(
    raw: Any,
    *,
    task_type: str = "standard",
    open_ended: bool = False,
    quantity_unit: str = "",
    team_size: int = 0,
    existing: list[ChoreTime] | None = None,
) -> list[ChoreTime]:
    """Parse set times sent by a parent, raising ValueError on any problem.

    The rules: at most five, each closes after it opens on the same day (no
    crossing midnight), none overlap, and a chore with set times can't also
    be timed, open-ended, a quantity chore or a teamwork chore.
    """
    if raw in (None, ""):
        return []
    if not isinstance(raw, list):
        raise TaskMateError("set_times_not_list")
    if not raw:
        return []
    if len(raw) > MAX_CHORE_TIMES:
        raise TaskMateError("set_times_too_many", max=MAX_CHORE_TIMES)
    if task_type == "timed":
        raise TaskMateError("set_times_timed")
    if open_ended:
        raise TaskMateError("set_times_open_ended")
    if (quantity_unit or "").strip():
        raise TaskMateError("set_times_quantity")
    if int(team_size or 0) > 0:
        raise TaskMateError("set_times_teamwork")
    times: list[ChoreTime] = []
    seen: set[str] = set()
    # A time sent without an id keeps the id of the stored time it replaces
    # (same name, else same start), so today's ticks stay attached to it.
    previous = [t for t in (existing or []) if isinstance(t, ChoreTime)]
    sent_ids = {str(item.get("id")) for item in raw if isinstance(item, dict) and item.get("id")}
    free = [t for t in previous if t.id not in sent_ids]
    for item in raw:
        if not isinstance(item, dict):
            raise TaskMateError("set_times_need_start_end")
        t = ChoreTime.from_dict(item)
        if not item.get("id") and free:
            name = t.name.strip().casefold()
            match = next((p for p in free if name and p.name.strip().casefold() == name), None)
            if match is None:
                start = _hhmm_minutes(t.start)
                match = next((p for p in free if start is not None and _hhmm_minutes(p.start) == start), None)
            if match is not None:
                t.id = match.id
                free.remove(match)
        start, end = _hhmm_minutes(t.start), _hhmm_minutes(t.end)
        if start is None or end is None:
            raise TaskMateError("set_times_bad_format")
        if end <= start:
            raise TaskMateError("set_times_end_before_start")
        if t.id in seen:
            t.id = generate_id()
        seen.add(t.id)
        t.start = f"{start // 60:02d}:{start % 60:02d}"
        t.end = f"{end // 60:02d}:{end % 60:02d}"
        times.append(t)
    times.sort(key=lambda t: _hhmm_minutes(t.start) or 0)
    for prev, nxt in zip(times, times[1:], strict=False):
        if (_hhmm_minutes(nxt.start) or 0) < (_hhmm_minutes(prev.end) or 0):
            raise TaskMateError("set_times_overlap")
    return times


def normalize_age_group(value: Any) -> str:
    """A stored age group (#980): one of AGE_GROUPS, anything else is none ("")."""
    return value if isinstance(value, str) and value in AGE_GROUPS else ""


def normalize_chore_stage(value: Any) -> dict[str, str]:
    """A stored chore-stage map (#1262): {chore_id: "practising" | "later"}.

    "can" is the default and is never stored; anything else is dropped.
    """
    if not isinstance(value, dict):
        return {}
    return {k: v for k, v in value.items() if isinstance(k, str) and k and v in CHORE_STAGES}


def normalize_celebration_style(value: Any) -> str:
    """A stored celebration style: one of CELEBRATION_STYLES, else confetti."""
    return value if isinstance(value, str) and value in CELEBRATION_STYLES else "confetti"


@dataclass
class Child:
    """Represents a child."""

    name: str
    avatar: str = "mdi:account-circle"
    points: int = 0
    total_points_earned: int = 0
    total_chores_completed: int = 0
    current_streak: int = 0
    best_streak: int = 0
    pending_rewards: list[str] = field(default_factory=list)
    chore_order: list[str] = field(default_factory=list)  # Custom chore ordering for this child
    last_completion_date: str | None = None  # ISO date string of last chore completion (for streak tracking)
    streak_paused: bool = False  # True if streak is paused due to missed day (pause mode)
    streak_milestones_achieved: list[int] = field(default_factory=list)
    # Streak freeze tokens (#925): each one covers one missed day so the streak
    # survives it. `streak_freeze_dates` are the ISO days a token has covered
    # (only the ones after the last completion matter, so it stays short), and
    # `streak_freeze_earned_at` is the streak length that last earned a token,
    # so undoing that day's completion can take the token back.
    streak_freezes: int = 0
    streak_freeze_dates: list[str] = field(default_factory=list)
    streak_freeze_earned_at: int = 0
    awarded_perfect_weeks: list[str] = field(default_factory=list)
    availability_entity: str = ""  # HA entity id; empty = always available
    availability_inverted: bool = False  # When True, _AVAILABLE_STATES means UNAVAILABLE
    unavailability_entity: str = ""  # Second HA entity; _AVAILABLE_STATES = child is busy
    pause_streak_when_unavailable: bool = False  # Freeze streak + hide chores while this child's availability sensor says away (may be a calendar.* entity)
    career_score: int = 0
    total_penalties_received: int = 0
    notify_service: str | None = None
    linked_user_id: str = ""  # HA user id; when set, only that user (or an admin) may self-serve as this child
    # Entity whose picture replaces the MDI avatar — normally the child's
    # person.* entity. Deliberately independent of linked_user_id: a young
    # child often has a person (with a photo) but no HA login of their own.
    # Only the entity id is stored; the picture is read from it on every
    # update, so a new photo set in HA shows up with nothing to re-save here.
    picture_entity: str = ""
    quiet_hours_start: str = ""  # "HH:MM" — start of do-not-disturb window; empty = no quiet hours
    quiet_hours_end: str = ""  # "HH:MM" — end of do-not-disturb window; start>end means overnight
    presence_entity: str = ""  # person./device_tracker.; while not home, reminders wait for arrival (#926)
    level: int = 1  # cached XP level (derived from total_points_earned)
    # Guest profiles (#690): a visiting cousin gets a temporary child that
    # expires on its own and stays out of the family leaderboard.
    is_guest: bool = False
    guest_expires_on: str = ""  # ISO date; profile auto-archives the day after
    # Birthday mode (#924): "YYYY-MM-DD", or "MM-DD" when no age should show.
    birthday: str = ""
    # Setup wizard age group (#980): one of AGE_GROUPS, or "" when none was
    # picked (every child that predates the wizard). Only steers suggestions.
    age_group: str = ""
    # A grown-up's profile (#1061): their own completions never wait for
    # approval, and cards leave them out unless a card opts in (show_adults).
    is_adult: bool = False
    # The child's colour (#1078): "#rrggbb", or "" to fall back to the
    # panel's palette by position (every child that predates it).
    color: str = ""
    # What the child card plays on a tick-off: one of CELEBRATION_STYLES.
    celebration_style: str = "confetti"
    # Where the child is with each chore (#1262): {chore_id: "practising" |
    # "later"}. Chores not listed are "can do"; only those are stored.
    chore_stage: dict[str, str] = field(default_factory=dict)
    id: str = field(default_factory=generate_id)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Child:
        """Create a Child from a dictionary."""
        return cls(
            name=data.get("name", ""),
            avatar=data.get("avatar", "mdi:account-circle"),
            points=data.get("points", 0),
            total_points_earned=data.get("total_points_earned", 0),
            total_chores_completed=data.get("total_chores_completed", 0),
            current_streak=data.get("current_streak", 0),
            best_streak=data.get("best_streak", 0),
            pending_rewards=list(data.get("pending_rewards", [])),
            chore_order=list(data.get("chore_order", [])),
            last_completion_date=data.get("last_completion_date"),
            streak_paused=data.get("streak_paused", False),
            streak_milestones_achieved=list(data.get("streak_milestones_achieved", [])),
            streak_freezes=max(0, int(data.get("streak_freezes", 0) or 0)),
            streak_freeze_dates=[str(d) for d in (data.get("streak_freeze_dates") or []) if d],
            streak_freeze_earned_at=max(0, int(data.get("streak_freeze_earned_at", 0) or 0)),
            awarded_perfect_weeks=list(data.get("awarded_perfect_weeks", [])),
            is_guest=bool(data.get("is_guest", False)),
            guest_expires_on=str(data.get("guest_expires_on", "") or ""),
            birthday=str(data.get("birthday", "") or ""),
            age_group=normalize_age_group(data.get("age_group")),
            is_adult=bool(data.get("is_adult", False)),
            color=str(data.get("color", "") or ""),
            celebration_style=normalize_celebration_style(data.get("celebration_style")),
            chore_stage=normalize_chore_stage(data.get("chore_stage")),
            availability_entity=data.get("availability_entity", ""),
            availability_inverted=data.get("availability_inverted", False),
            unavailability_entity=data.get("unavailability_entity", ""),
            pause_streak_when_unavailable=data.get("pause_streak_when_unavailable", False),
            career_score=data.get("career_score", 0),
            total_penalties_received=data.get("total_penalties_received", 0),
            notify_service=data.get("notify_service"),
            linked_user_id=data.get("linked_user_id", ""),
            picture_entity=str(data.get("picture_entity", "") or ""),
            quiet_hours_start=data.get("quiet_hours_start", ""),
            quiet_hours_end=data.get("quiet_hours_end", ""),
            presence_entity=str(data.get("presence_entity", "") or ""),
            level=int(data.get("level", 1) or 1),
            id=data.get("id") or generate_id(),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "name": self.name,
            "avatar": self.avatar,
            "points": self.points,
            "total_points_earned": self.total_points_earned,
            "total_chores_completed": self.total_chores_completed,
            "current_streak": self.current_streak,
            "best_streak": self.best_streak,
            "pending_rewards": self.pending_rewards,
            "chore_order": self.chore_order,
            "last_completion_date": self.last_completion_date,
            "streak_paused": self.streak_paused,
            "streak_milestones_achieved": self.streak_milestones_achieved,
            "streak_freezes": self.streak_freezes,
            "streak_freeze_dates": list(self.streak_freeze_dates),
            "streak_freeze_earned_at": self.streak_freeze_earned_at,
            "awarded_perfect_weeks": self.awarded_perfect_weeks,
            "is_guest": self.is_guest,
            "guest_expires_on": self.guest_expires_on,
            "birthday": self.birthday,
            "age_group": self.age_group,
            "is_adult": self.is_adult,
            "color": self.color,
            "celebration_style": self.celebration_style,
            "chore_stage": dict(self.chore_stage),
            "availability_entity": self.availability_entity,
            "availability_inverted": self.availability_inverted,
            "unavailability_entity": self.unavailability_entity,
            "pause_streak_when_unavailable": self.pause_streak_when_unavailable,
            "career_score": self.career_score,
            "total_penalties_received": self.total_penalties_received,
            "notify_service": self.notify_service,
            "linked_user_id": self.linked_user_id,
            "picture_entity": self.picture_entity,
            "quiet_hours_start": self.quiet_hours_start,
            "quiet_hours_end": self.quiet_hours_end,
            "presence_entity": self.presence_entity,
            "level": self.level,
            "id": self.id,
        }


@dataclass
class Chore:
    """Represents a chore."""

    name: str
    points: int = 10
    description: str = ""
    assigned_to: list[str] = field(default_factory=list)  # List of child IDs
    requires_approval: bool = True
    time_category: str = "anytime"  # morning, afternoon, evening, night, anytime
    claim_allowance_minutes: int = 0  # Grace minutes past period end during which the chore stays claimable; 0 = no grace. Night chores still cap at midnight.
    daily_limit: int = 1
    # Weekly target (#883): "do this N times this week, on whichever days you
    # like" — instrument practice, reading, exercise. 0 = off. Monday-anchored
    # to match Challenges. It caps the week the way daily_limit caps the day,
    # and counts pending completions too, so a slow approval never hands the
    # child a spare go.
    weekly_target: int = 0
    # Extra points paid once a week when the weekly target is reached (#1044),
    # on top of each completion's own points. 0 = no bonus.
    weekly_target_bonus: int = 0
    # Minimum days between completions (#1267): after a child does the chore,
    # it rests for them until this many days after that completion (midnight
    # rounded), so 2 means "never two days in a row". 0 or 1 = off.
    min_days_between: int = 0
    completion_sound: str = "coin"  # Sound to play on completion
    # Optional picture for the chore. Text-free pre-reader mode (#683) needs
    # one per chore; everything else falls back to the time-of-day icon.
    icon: str = ""
    # Optional uploaded photograph (#750). Takes precedence over `icon` at
    # every render site; stored as a /api/taskmate/image/<name> URL.
    image_url: str = ""
    difficulty: str = (
        "medium"  # easy | medium | hard — scales awarded points by the tier multiplier (medium = ×1.0 baseline)
    )
    # Scheduling
    # schedule_mode: "specific_days" = show on selected days of week (Mode A)
    #                "recurring"     = rolling window recurrence (Mode B)
    schedule_mode: str = "specific_days"
    due_days: list[str] = field(default_factory=list)  # Mode A: days to show chore
    # Mode B fields
    recurrence: str = (
        "weekly"  # every_<N>_days (N 2-365) | weekly | every_2_weeks | monthly | every_3_months | every_6_months
    )
    recurrence_day: str = ""  # optional: which day of week for weekly/every_2_weeks
    recurrence_start: str = ""  # optional: ISO date anchor for every_<N>_days
    first_occurrence_mode: str = "available_immediately"  # available_immediately | wait_for_first_occurrence
    # Dynamic visibility
    visibility_entity: str = ""  # optional: entity_id to check for visibility
    visibility_state: str = "on"  # state/value that makes chore visible (e.g. "on", "true", "123")
    visibility_operator: str = "equals"  # equals, gte, lte, gt, lt, not_equals
    # Weather-aware chores (#673): hide an outdoor chore while the chosen
    # weather.* entity reports unsuitable conditions. Every limit is optional
    # and evaluation is fail-open — a missing or unavailable entity never hides
    # a chore. Temperature/wind limits are read from the entity's attributes in
    # whatever unit HA reports them (native_temperature/wind_speed_unit).
    weather_entity: str = ""
    weather_block_conditions: list[str] = field(default_factory=list)  # e.g. ["rainy", "pouring"]
    weather_temp_min: float | None = None  # block below this temperature
    weather_temp_max: float | None = None  # block above this temperature
    weather_wind_max: float | None = None  # block above this wind speed
    # School terms: "" = always, "term" = term time only, "holidays" = school
    # holidays only. Does nothing until holidays are entered in Settings.
    term_mode: str = ""
    # One-shot chore fields
    enabled: bool = True  # False = soft-disabled (completed or expired)
    disabled_for: list[str] = field(default_factory=list)  # Child IDs this chore is disabled for
    depends_on: list[str] = field(
        default_factory=list
    )  # Chore IDs that must be approved-completed today before this is available
    created_date: str = ""  # ISO date for one-shot expiry, e.g. "2026-04-16"
    expires_on: str = ""  # optional ISO end date; chore auto-disables the day after
    # Reactive chores (#674): a short-lived chore raised by an automation, e.g.
    # "the washing machine finished — empty it within 30 minutes". deadline_at
    # is an ISO datetime after which the chore is unavailable and gets
    # soft-disabled; beat it and speed_bonus_points is added to the award.
    deadline_at: str = ""
    speed_bonus_points: int = 0
    # Time-of-day incentive: when due_time (HH:MM) is set, a completion at/before
    # it earns +early_bonus, after it loses late_penalty (applied to the award).
    due_time: str = ""
    early_bonus: int = 0
    late_penalty: int = 0
    # Early-bird bonus: marked done before early_bird_time (HH:MM, local) earns
    # early_bird_points on top, paid on approval as its own transaction line.
    # Off unless both are set.
    early_bird_time: str = ""
    early_bird_points: int = 0
    # Green bonus: marked done while the family's green source says green
    # earns green_bonus_points on top, paid on approval as its own line.
    green_bonus_points: int = 0
    # Mandatory chores (#532): when True, a missed completion at the chore's
    # time-period end raises a parent review item (Apply Penalty / Postpone /
    # Dismiss). mandatory_penalty_points is the fixed deduction Apply Penalty applies.
    mandatory: bool = False
    mandatory_penalty_points: int = 0
    require_photo: bool = False  # require an evidence photo; forces parent approval
    # Open-ended "I did something extra" placeholder (#832): the card asks the
    # child to describe the work and suggest a point value, and the parent sets
    # the real points when approving. Forces parent approval — a child types
    # the suggestion, so it must never self-award.
    open_ended: bool = False
    # Teamwork chores (#928): the chore only counts once team_size different
    # children have joined the day's occurrence; then it submits for all of
    # them at once. 0 = an ordinary chore. team_points_mode "each" pays every
    # participant the full points, "split" divides them evenly (rounded down);
    # team_bonus is added per participant either way. Who has joined so far
    # is runtime state, kept in storage["team_joins"], not on the chore.
    team_size: int = 0
    team_points_mode: str = "each"  # each | split
    team_bonus: int = 0
    # Dynamic assignment (sibling rotation)
    assignment_mode: str = "everyone"  # everyone | alternating | random
    assignment_rotation_anchor: str = ""  # ISO date; day-0 of the rotation for alternating
    # Rotation period for alternating (#1171): "" = next child each time the
    # chore comes up; "week" / "month" = one child for the whole period,
    # handing over on assignment_rotation_weekday / _month_day, every
    # assignment_rotation_every periods (1 = weekly/monthly, 2 = fortnightly…).
    assignment_rotation_period: str = ""
    assignment_rotation_every: int = 1
    assignment_rotation_weekday: str = "monday"
    assignment_rotation_month_day: int = 1
    assignment_current_child_id: str = (
        ""  # cached active child ID for today (computed at midnight and on create/update)
    )
    require_availability: bool = False  # When True, skip children whose availability entity says they're unavailable
    # Handover notes: on a chore that passes between children (rotation or
    # first-come), the one finishing may leave a short note for whoever has
    # it next. The note itself is runtime state in storage["handover_notes"].
    handover_notes: bool = False
    # Skip state (ephemeral: cleared at midnight when skip_date != today)
    skip_date: str = ""  # ISO date the skip applies to ("" = no active skip)
    skip_count: int = 0  # number of times skipped today; added to rotation index
    # Approved sibling swap (ephemeral, same shape as the skip pair above).
    # This — not assignment_current_child_id — is the override every read-time
    # eligibility gate consults, because assignment_current_child_id is itself
    # *written from* _compute_active_children at midnight; reading it back there
    # would pin the rotation to whoever it last cached (#781).
    assignment_swap_child_id: str = ""  # child the chore was swapped to
    assignment_swap_date: str = ""  # ISO date the swap applies to ("" = no swap)
    # Calendar publish: list of HA calendar entity ids to mirror the chore to. Any number supported.
    publish_calendar_entities: list[str] = field(default_factory=list)
    # ISO dates already written to the configured calendars. Used for both
    # idempotence (don't re-publish the same day) and projection cleanup
    # (entries < today are pruned before each publish pass).
    publish_calendar_published_dates: list[str] = field(default_factory=list)
    # Per-occurrence calendar edits (#977): {original ISO date: new ISO date}.
    # An empty value means that one occurrence was removed. Written by the
    # two-way calendar; every due-date computation consults it through
    # ``occurrence_override`` so a moved chore is due on its new day only.
    moved_occurrences: dict[str, str] = field(default_factory=dict)
    # Bonus sub-tasks: optional extra-credit tasks that unlock after the parent chore is completed
    bonus_subtasks: list[BonusSubTask] = field(default_factory=list)
    # Timed task fields
    task_type: str = "standard"  # "standard" | "timed"
    timed_rate_points: int = 10  # points awarded per rate window
    timed_rate_minutes: int = 5  # rate window size in minutes
    timed_max_daily_minutes: int = 0  # 0 = unlimited; caps total daily duration
    # NFC / QR tag completion (#923): HA tag ids that complete this chore when
    # scanned in the companion app. Empty = no tag linked.
    tag_ids: list[str] = field(default_factory=list)
    # Roughly how long the chore takes, in minutes; 0 = not set. Cards add
    # these up into "about 25 minutes of jobs left today".
    estimated_minutes: int = 0
    # A picture of the job done well, shown beside the child's evidence photo
    # when a parent approves. Stored like image_url (/api/taskmate/image/...).
    reference_image_url: str = ""
    # Quantity chores ("read 20 pages"): when quantity_unit is set the child
    # says how many they did and earns ``points`` per unit. quantity_max caps
    # one completion (0 = no cap).
    quantity_unit: str = ""
    quantity_max: int = 0
    # The library entry this chore was added from (a catalogue id such as
    # ``make_bed``, or ``pack.<pack>.<n>``), so the 📚 library can show it as
    # already added. "" for chores made by hand.
    template_id: str = ""
    # Set times (several times a day): each ChoreTime is ticked off on its own
    # inside its window. Empty = an ordinary chore (once, or up to
    # daily_limit times whenever). times_bonus is paid once a day when every
    # time has been done.
    times: list[ChoreTime] = field(default_factory=list)
    times_bonus: int = 0
    # Multipart chores (#1253): required steps, in order. Empty = an ordinary
    # chore. Which steps a child has ticked today is runtime state, kept in
    # storage["chore_steps"], not on the chore.
    steps: list[ChoreStep] = field(default_factory=list)
    # Training mode: a child's first N approved goes at this chore are for
    # learning (always checked by a parent, a rejection costs nothing).
    # 0 = off. How many each child has had approved is runtime state, kept in
    # storage["chore_training"], not on the chore.
    training_times: int = 0
    # Skill tracks: the skill this chore belongs to ("" = none), and the level
    # of that skill a child needs before the chore appears for them (0 = no
    # level needed). The skills themselves are in storage["skills"]; how many
    # approved completions each child has is in storage["skill_progress"].
    skill_id: str = ""
    skill_level: int = 0
    # AI photo check: Home Assistant's AI Task entity looks at this chore's
    # evidence photo and advises the parent. Only with require_photo, and only
    # while a parent has picked an AI entity in Settings.
    ai_photo_check: bool = False
    # The room the chore belongs to, as free text ("" = none). Only a label
    # that cards can filter on; the known rooms are the names on the chores.
    room: str = ""
    # A one-day copy made by postponing a missed mandatory chore (#1427) or
    # giving a chore again (#1429): the id of the chore it stands in for. "" on every other chore.
    postponed_from: str = ""
    id: str = field(default_factory=generate_id)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Chore:
        """Create a Chore from a dictionary."""
        # Migration: if old data has due_days set but no schedule_mode,
        # treat as specific_days. Otherwise default to specific_days.
        schedule_mode = data.get("schedule_mode", "specific_days")
        # If old data has due_days but schedule_mode wasn't stored, preserve as specific_days
        if "schedule_mode" not in data and data.get("due_days"):
            schedule_mode = "specific_days"

        return cls(
            name=data.get("name", ""),
            points=data.get("points", 10),
            description=data.get("description", ""),
            assigned_to=list(data.get("assigned_to", [])),
            requires_approval=data.get("requires_approval", True),
            time_category=data.get("time_category", "anytime"),
            claim_allowance_minutes=max(0, int(data.get("claim_allowance_minutes", 0) or 0)),
            daily_limit=data.get("daily_limit", 1),
            weekly_target=int(data.get("weekly_target", 0) or 0),
            weekly_target_bonus=max(0, int(data.get("weekly_target_bonus", 0) or 0)),
            min_days_between=max(0, int(data.get("min_days_between", 0) or 0)),
            completion_sound=data.get("completion_sound", "coin"),
            icon=str(data.get("icon", "") or ""),
            image_url=str(data.get("image_url", "") or ""),
            difficulty=data.get("difficulty", "medium"),
            schedule_mode=schedule_mode,
            due_days=list(data.get("due_days", [])),
            recurrence=data.get("recurrence", "weekly"),
            recurrence_day=data.get("recurrence_day", ""),
            recurrence_start=data.get("recurrence_start", ""),
            first_occurrence_mode=data.get("first_occurrence_mode", "available_immediately"),
            visibility_entity=data.get("visibility_entity", ""),
            visibility_state=data.get("visibility_state", "on"),
            visibility_operator=data.get("visibility_operator", "equals"),
            weather_entity=data.get("weather_entity", ""),
            weather_block_conditions=list(data.get("weather_block_conditions", [])),
            weather_temp_min=optional_float(data.get("weather_temp_min")),
            weather_temp_max=optional_float(data.get("weather_temp_max")),
            weather_wind_max=optional_float(data.get("weather_wind_max")),
            term_mode=data.get("term_mode") if data.get("term_mode") in ("term", "holidays") else "",
            deadline_at=data.get("deadline_at", ""),
            speed_bonus_points=int(data.get("speed_bonus_points", 0) or 0),
            enabled=data.get("enabled", True),
            disabled_for=list(data.get("disabled_for", [])),
            depends_on=list(data.get("depends_on", []) or []),
            created_date=data.get("created_date", ""),
            expires_on=data.get("expires_on", ""),
            due_time=data.get("due_time", ""),
            early_bonus=int(data.get("early_bonus", 0) or 0),
            late_penalty=int(data.get("late_penalty", 0) or 0),
            early_bird_time=str(data.get("early_bird_time", "") or ""),
            early_bird_points=_clamp_int(data.get("early_bird_points"), 0, MAX_EARLY_BIRD_POINTS),
            green_bonus_points=_clamp_int(data.get("green_bonus_points"), 0, MAX_GREEN_BONUS_POINTS),
            mandatory=bool(data.get("mandatory", False)),
            mandatory_penalty_points=max(0, int(data.get("mandatory_penalty_points", 0) or 0)),
            require_photo=data.get("require_photo", False),
            open_ended=data.get("open_ended", False),
            team_size=max(0, int(data.get("team_size", 0) or 0)),
            team_points_mode="split" if data.get("team_points_mode") == "split" else "each",
            team_bonus=max(0, int(data.get("team_bonus", 0) or 0)),
            assignment_mode=data.get("assignment_mode", "everyone"),
            assignment_rotation_anchor=data.get("assignment_rotation_anchor", ""),
            assignment_rotation_period=data.get("assignment_rotation_period", "") or "",
            assignment_rotation_every=int(data.get("assignment_rotation_every", 1) or 1),
            assignment_rotation_weekday=data.get("assignment_rotation_weekday", "monday") or "monday",
            assignment_rotation_month_day=int(data.get("assignment_rotation_month_day", 1) or 1),
            assignment_current_child_id=data.get("assignment_current_child_id", ""),
            require_availability=data.get("require_availability", False),
            handover_notes=data.get("handover_notes") is True,
            skip_date=data.get("skip_date", ""),
            skip_count=int(data.get("skip_count", 0) or 0),
            assignment_swap_child_id=data.get("assignment_swap_child_id", ""),
            assignment_swap_date=data.get("assignment_swap_date", ""),
            publish_calendar_entities=list(data.get("publish_calendar_entities", [])),
            # Back-compat: old records stored a single ISO date in
            # `publish_calendar_last_date`. Seed the new list with it so we
            # don't immediately republish today on the next tick after upgrade.
            publish_calendar_published_dates=(
                list(data.get("publish_calendar_published_dates", []))
                or ([data["publish_calendar_last_date"]] if data.get("publish_calendar_last_date") else [])
            ),
            moved_occurrences=clean_moved_occurrences(data.get("moved_occurrences")),
            bonus_subtasks=[BonusSubTask.from_dict(b) for b in data.get("bonus_subtasks", [])],
            task_type=data.get("task_type", "standard"),
            timed_rate_points=data.get("timed_rate_points", 10),
            timed_rate_minutes=max(1, int(data.get("timed_rate_minutes", 5) or 5)),
            timed_max_daily_minutes=max(0, int(data.get("timed_max_daily_minutes", 0) or 0)),
            tag_ids=normalize_tag_ids(data.get("tag_ids", [])),
            estimated_minutes=_clamp_int(data.get("estimated_minutes"), 0, MAX_ESTIMATED_MINUTES),
            reference_image_url=str(data.get("reference_image_url", "") or ""),
            quantity_unit=str(data.get("quantity_unit", "") or "").strip()[:QUANTITY_UNIT_MAX_LENGTH],
            quantity_max=_clamp_int(data.get("quantity_max"), 0, MAX_QUANTITY),
            template_id=clean_template_id(data.get("template_id")),
            times=clean_chore_times(data.get("times")),
            times_bonus=_clamp_int(data.get("times_bonus"), 0, MAX_CHORE_TIME_POINTS),
            steps=clean_chore_steps(data.get("steps")),
            training_times=_clamp_int(data.get("training_times"), 0, MAX_TRAINING_TIMES),
            skill_id=str(data.get("skill_id", "") or ""),
            skill_level=_clamp_int(data.get("skill_level"), 0, len(SKILL_LEVEL_STEPS)),
            ai_photo_check=data.get("ai_photo_check") is True,
            room=clean_chore_room(data.get("room")),
            postponed_from=str(data.get("postponed_from", "") or ""),
            id=data.get("id") or generate_id(),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        data = {
            "name": self.name,
            "points": self.points,
            "description": self.description,
            "assigned_to": self.assigned_to,
            "requires_approval": self.requires_approval,
            "time_category": self.time_category,
            "claim_allowance_minutes": self.claim_allowance_minutes,
            "daily_limit": self.daily_limit,
            "weekly_target": self.weekly_target,
            "weekly_target_bonus": self.weekly_target_bonus,
            "min_days_between": self.min_days_between,
            "completion_sound": self.completion_sound,
            "icon": self.icon,
            "image_url": self.image_url,
            "difficulty": self.difficulty,
            "schedule_mode": self.schedule_mode,
            "due_days": self.due_days,
            "recurrence": self.recurrence,
            "recurrence_day": self.recurrence_day,
            "recurrence_start": self.recurrence_start,
            "first_occurrence_mode": self.first_occurrence_mode,
            "visibility_entity": self.visibility_entity,
            "visibility_state": self.visibility_state,
            "visibility_operator": self.visibility_operator,
            "weather_entity": self.weather_entity,
            "weather_block_conditions": self.weather_block_conditions,
            "weather_temp_min": self.weather_temp_min,
            "weather_temp_max": self.weather_temp_max,
            "weather_wind_max": self.weather_wind_max,
            "deadline_at": self.deadline_at,
            "speed_bonus_points": self.speed_bonus_points,
            "enabled": self.enabled,
            "disabled_for": self.disabled_for,
            "depends_on": self.depends_on,
            "created_date": self.created_date,
            "expires_on": self.expires_on,
            "due_time": self.due_time,
            "early_bonus": self.early_bonus,
            "late_penalty": self.late_penalty,
            "early_bird_time": self.early_bird_time,
            "early_bird_points": self.early_bird_points,
            "green_bonus_points": self.green_bonus_points,
            "mandatory": self.mandatory,
            "mandatory_penalty_points": self.mandatory_penalty_points,
            "require_photo": self.require_photo,
            "open_ended": self.open_ended,
            "team_size": self.team_size,
            "team_points_mode": self.team_points_mode,
            "team_bonus": self.team_bonus,
            "assignment_mode": self.assignment_mode,
            "assignment_rotation_anchor": self.assignment_rotation_anchor,
            "assignment_rotation_period": self.assignment_rotation_period,
            "assignment_rotation_every": self.assignment_rotation_every,
            "assignment_rotation_weekday": self.assignment_rotation_weekday,
            "assignment_rotation_month_day": self.assignment_rotation_month_day,
            "assignment_current_child_id": self.assignment_current_child_id,
            "require_availability": self.require_availability,
            "handover_notes": self.handover_notes,
            "skip_date": self.skip_date,
            "skip_count": self.skip_count,
            "assignment_swap_child_id": self.assignment_swap_child_id,
            "assignment_swap_date": self.assignment_swap_date,
            "publish_calendar_entities": self.publish_calendar_entities,
            "publish_calendar_published_dates": self.publish_calendar_published_dates,
            "moved_occurrences": self.moved_occurrences,
            "bonus_subtasks": [b.to_dict() for b in self.bonus_subtasks],
            "task_type": self.task_type,
            "timed_rate_points": self.timed_rate_points,
            "timed_rate_minutes": self.timed_rate_minutes,
            "timed_max_daily_minutes": self.timed_max_daily_minutes,
            "tag_ids": self.tag_ids,
            "estimated_minutes": self.estimated_minutes,
            "reference_image_url": self.reference_image_url,
            "quantity_unit": self.quantity_unit,
            "quantity_max": self.quantity_max,
            "template_id": self.template_id,
            "times": [t.to_dict() for t in self.times],
            "times_bonus": self.times_bonus,
            "steps": [step.to_dict() for step in self.steps],
            # Written only when training is on, so a chore that never used it
            # is stored exactly as before.
            **({"training_times": self.training_times} if self.training_times else {}),
            # Skill tracks: written only on a chore that is on a skill.
            **({"skill_id": self.skill_id} if self.skill_id else {}),
            **({"skill_level": self.skill_level} if self.skill_id and self.skill_level else {}),
            # Written only when on, like training above.
            **({"ai_photo_check": True} if self.ai_photo_check else {}),
            "id": self.id,
        }
        # School terms: only a chore with a "When" stores it, so chores that
        # never use it are saved exactly as before.
        if self.term_mode:
            data["term_mode"] = self.term_mode
        if self.room:
            data["room"] = self.room
        if self.postponed_from:
            data["postponed_from"] = self.postponed_from
        return data


def is_postponed_copy(chore: Any) -> bool:
    """True for the one-day copy of a postponed or given-again chore (#1427, #1429).

    A copy a parent has since given a regular schedule is an ordinary chore.
    """
    return getattr(chore, "schedule_mode", "") == "one_shot" and bool(getattr(chore, "postponed_from", ""))


# Bounds for the per-chore estimate and quantity fields.
MAX_ESTIMATED_MINUTES = 600
# Training mode: the most "first N times" a chore can ask for, and the
# number the editor starts from.
MAX_TRAINING_TIMES = 10
DEFAULT_TRAINING_TIMES = 3
# Skill tracks: how many approved completions reach level 1, 2, 3, 4 and 5.
# Fixed, the same for every skill. A family can have at most MAX_SKILLS.
SKILL_LEVEL_STEPS = (5, 15, 30, 60, 100)
MAX_SKILLS = 12
SKILL_NAME_MAX = 30
SKILL_ICON_MAX = 60
MAX_QUANTITY = 10000
QUANTITY_UNIT_MAX_LENGTH = 30
CHORE_ROOM_MAX_LENGTH = 40


def clean_chore_room(value: Any) -> str:
    """A chore's room as stored: trimmed text, cut to the maximum length."""
    return str(value or "").strip()[:CHORE_ROOM_MAX_LENGTH].rstrip()


# The most an early-bird bonus can be worth.
MAX_EARLY_BIRD_POINTS = 1000
# The largest points loan a family can allow.
MAX_LOAN_POINTS = 100000
# The most a combo chain's bonus can be worth.
MAX_COMBO_POINTS = 1000
# The most a green bonus can be worth.
MAX_GREEN_BONUS_POINTS = 1000


def _clamp_int(value: Any, lo: int, hi: int) -> int:
    """A stored number coerced into [lo, hi]; anything unparseable is lo."""
    try:
        number = int(value or 0)
    except (TypeError, ValueError, OverflowError):
        return lo
    return max(lo, min(hi, number))


def clean_moved_occurrences(raw: Any) -> dict[str, str]:
    """Coerce a stored ``moved_occurrences`` map to {ISO date: ISO date or ""}.

    Anything unparseable is dropped rather than raised, so a hand-edited or
    older store can never stop the integration loading (#977).
    """
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for key, value in raw.items():
        try:
            src = date.fromisoformat(str(key)).isoformat()
        except ValueError:
            continue
        if value in ("", None):
            out[src] = ""
            continue
        try:
            out[src] = date.fromisoformat(str(value)).isoformat()
        except ValueError:
            continue
    return out


def _clean_weekdays(raw: Any) -> list[int]:
    """Coerce stored weekday numbers to a sorted, de-duplicated 0-6 list."""
    if not isinstance(raw, (list, tuple, set)):
        return []
    out: set[int] = set()
    for item in raw:
        try:
            day = int(item)
        except (TypeError, ValueError):
            continue
        if 0 <= day <= 6:
            out.add(day)
    return sorted(out)


REWARD_LIMIT_PERIODS = ("day", "week", "month")
REWARD_LIMIT_MAX = 99
# Parent match on a savings jar or a wish: the mark is a share of the target
# below 100% (at 100% there would be no room left for the match), the top-up
# a fixed number of points.
MATCH_PCT_MAX = 99
MATCH_POINTS_MAX = 100000


def _reward_limit_period(value: Any) -> str:
    return value if value in REWARD_LIMIT_PERIODS else "week"


@dataclass
class Reward:
    """Represents a reward."""

    name: str
    cost: int = 50
    description: str = ""
    icon: str = "mdi:gift"
    assigned_to: list[str] = field(default_factory=list)  # List of child IDs, empty means all children
    is_jackpot: bool = False  # If True, pool stars from all assigned children together
    pool_enabled: bool = False  # If True, this reward uses pool-mode (savings jar) semantics
    quantity: int | None = None  # Remaining stock; None means unlimited
    expires_at: str | None = None  # ISO "YYYY-MM-DD"; None means no deadline
    # Auto-restock: periodically reset `quantity` back to restock_amount.
    restock_enabled: bool = False
    restock_amount: int = 0
    restock_period: str = "weekly"  # daily | weekly (Mon) | monthly (1st)
    restock_last: str = ""  # ISO date this reward was last restocked
    # Timed unlock (#678): on approval, turn this entity on and turn it back
    # off after unlock_minutes. The entity must be on the parent's allowlist,
    # checked both at save time and again when it fires.
    unlock_entity: str = ""
    unlock_minutes: int = 0
    # Time lock (#857): restrict claiming to certain weekdays and/or a
    # time-of-day window. `available_days` holds Python weekday numbers
    # (0=Monday .. 6=Sunday); empty means every day. The times are "HH:MM";
    # a start later than the end is an overnight window. All of it is inert
    # unless `time_lock_enabled` is set.
    time_lock_enabled: bool = False
    available_days: list[int] = field(default_factory=list)
    available_from: str = ""
    available_until: str = ""
    # Streak freeze (#925): approving a claim hands the child one streak-freeze
    # token instead of anything physical. Always a fixed cost like any reward.
    streak_freeze: bool = False
    # The library entry this reward was added from (a catalogue id such as
    # ``sleepover``); "" for rewards made by hand. Only used to show "already
    # added".
    template_id: str = ""
    # Screen-time bank: approving the claim adds this many minutes to the
    # child's screen-time balance. 0 means an ordinary reward.
    screen_minutes: int = 0
    # Per-child limit: each child may have at most `limit_count` claims of
    # this reward (pending or approved) per `limit_period` — "day", "week"
    # (from Monday) or "month". 0 means no limit.
    limit_count: int = 0
    limit_period: str = "week"
    # An uploaded picture shown instead of the icon (/api/taskmate/image/...).
    image_url: str = ""
    # Mystery box: the child pays the one fixed `cost` above and wins one of
    # `mystery_prizes` ({id, name, weight, points}), drawn on the server when
    # they claim. `mystery_show_odds` lets children see the prize list (with
    # Common / Rare / Very rare, never the numbers). `mystery_no_repeats`
    # gives each child every prize once before any repeats.
    # `mystery_held` (child id -> prize id) is the prize a child has drawn
    # but not yet paid for: a rejected claim hands the same prize back, so
    # nobody re-rolls for free. `mystery_won` (child id -> prize ids) is the
    # no-repeats tally. All of it is absent on an ordinary reward.
    mystery_box: bool = False
    mystery_prizes: list[dict[str, Any]] = field(default_factory=list)
    mystery_show_odds: bool = False
    mystery_no_repeats: bool = False
    mystery_held: dict[str, str] = field(default_factory=dict)
    mystery_won: dict[str, list[str]] = field(default_factory=dict)
    # Parent match (savings jars only): when a child's jar first holds
    # `match_pct` percent of the cost, the parents add `match_points` to the
    # jar, once. The cost itself never changes. Both 0 = no match.
    match_pct: int = 0
    match_points: int = 0
    id: str = field(default_factory=generate_id)

    def __post_init__(self) -> None:
        # A streak freeze or screen time is granted by TaskMate itself, so it
        # cannot also be a box of prizes.
        if self.streak_freeze or self.screen_minutes:
            self.mystery_box = False
        # A streak freeze or screen time belongs to the one child who bought
        # it, so it can never be a shared jackpot. Nor can a mystery box: one
        # child opens it and the prize is theirs.
        if self.streak_freeze or self.screen_minutes or self.mystery_box:
            self.is_jackpot = False
        # Jackpots are inherently pooled (#552): everyone deposits into the shared
        # jar, so pool mode is always on. Enforced here so every construction path
        # — WS add, service add, and storage load (legacy migration) — stays
        # consistent and never yields an unclaimable single-child jackpot.
        if self.is_jackpot:
            self.pool_enabled = True
        # A match belongs to one child's own jar: not to a shared jackpot
        # pool, and not to a reward bought straight from the wallet. Half a
        # match (a mark with no points, or the reverse) is no match.
        if self.is_jackpot or not self.pool_enabled or self.match_pct <= 0 or self.match_points <= 0:
            self.match_pct = 0
            self.match_points = 0

    @property
    def has_match(self) -> bool:
        return self.match_pct > 0 and self.match_points > 0

    @property
    def match_mark(self) -> int:
        """Points a jar must hold for the match to be paid (0 = no match)."""
        return match_mark(self.cost, self.match_pct) if self.has_match else 0

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Reward:
        """Create a Reward from a dictionary."""
        raw_quantity = data.get("quantity")
        quantity = int(raw_quantity) if raw_quantity is not None else None
        raw_expires = data.get("expires_at")
        expires_at = str(raw_expires) if raw_expires else None
        return cls(
            name=data.get("name", ""),
            cost=data.get("cost", 50),
            description=data.get("description", ""),
            icon=data.get("icon", "mdi:gift"),
            assigned_to=list(data.get("assigned_to", [])),
            is_jackpot=data.get("is_jackpot", False),
            pool_enabled=data.get("pool_enabled", False),
            quantity=quantity,
            expires_at=expires_at,
            restock_enabled=data.get("restock_enabled", False),
            restock_amount=int(data.get("restock_amount", 0) or 0),
            unlock_entity=str(data.get("unlock_entity", "") or ""),
            unlock_minutes=int(data.get("unlock_minutes", 0) or 0),
            restock_period=data.get("restock_period", "weekly"),
            restock_last=data.get("restock_last", ""),
            time_lock_enabled=bool(data.get("time_lock_enabled", False)),
            available_days=_clean_weekdays(data.get("available_days")),
            available_from=str(data.get("available_from", "") or ""),
            available_until=str(data.get("available_until", "") or ""),
            streak_freeze=bool(data.get("streak_freeze", False)),
            template_id=clean_template_id(data.get("template_id")),
            screen_minutes=max(0, int(data.get("screen_minutes", 0) or 0)),
            limit_count=_clamp_int(data.get("limit_count", 0), 0, REWARD_LIMIT_MAX),
            limit_period=_reward_limit_period(data.get("limit_period")),
            image_url=_clean_wish_image(data.get("image_url")),
            mystery_box=bool(data.get("mystery_box", False)),
            mystery_prizes=load_prizes(data.get("mystery_prizes")),
            mystery_show_odds=bool(data.get("mystery_show_odds", False)),
            mystery_no_repeats=bool(data.get("mystery_no_repeats", False)),
            mystery_held=clean_id_map(data.get("mystery_held")),
            mystery_won=clean_id_lists(data.get("mystery_won")),
            match_pct=_clamp_int(data.get("match_pct", 0), 0, MATCH_PCT_MAX),
            match_points=_clamp_int(data.get("match_points", 0), 0, MATCH_POINTS_MAX),
            id=data.get("id") or generate_id(),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        out = {
            # Only written when a match is set (see PoolAllocation.to_dict).
            **({"match_pct": self.match_pct, "match_points": self.match_points} if self.has_match else {}),
            "name": self.name,
            "cost": self.cost,
            "description": self.description,
            "icon": self.icon,
            "assigned_to": self.assigned_to,
            "is_jackpot": self.is_jackpot,
            "pool_enabled": self.pool_enabled,
            "quantity": self.quantity,
            "expires_at": self.expires_at,
            "restock_enabled": self.restock_enabled,
            "restock_amount": self.restock_amount,
            "restock_period": self.restock_period,
            "restock_last": self.restock_last,
            "unlock_entity": self.unlock_entity,
            "unlock_minutes": self.unlock_minutes,
            "time_lock_enabled": self.time_lock_enabled,
            "available_days": list(self.available_days),
            "available_from": self.available_from,
            "available_until": self.available_until,
            "streak_freeze": self.streak_freeze,
            "template_id": self.template_id,
            "screen_minutes": self.screen_minutes,
            "limit_count": self.limit_count,
            "limit_period": self.limit_period,
            "image_url": self.image_url,
            "id": self.id,
        }
        # Mystery box fields only exist on a reward that is (or was) one, so
        # every other reward keeps the shape it always had.
        if self.mystery_box or self.mystery_prizes:
            out["mystery_box"] = self.mystery_box
            out["mystery_prizes"] = [dict(p) for p in self.mystery_prizes]
            out["mystery_show_odds"] = self.mystery_show_odds
            out["mystery_no_repeats"] = self.mystery_no_repeats
        if self.mystery_held:
            out["mystery_held"] = dict(self.mystery_held)
        if self.mystery_won:
            out["mystery_won"] = {k: list(v) for k, v in self.mystery_won.items()}
        return out


@dataclass
class Quest:
    """A chore chain: an ordered sequence of chores that awards a bonus.

    A child advances one step each time they complete (and have approved) the
    chore at their current step. Finishing the final step awards
    ``bonus_points``. If ``repeatable`` the child's progress resets so they can
    run the chain again; otherwise it stays complete.
    """

    name: str
    description: str = ""
    icon: str = "mdi:map-marker-path"
    steps: list[str] = field(default_factory=list)  # ordered chore IDs
    bonus_points: int = 25
    assigned_to: list[str] = field(default_factory=list)  # child IDs; empty = all
    repeatable: bool = False
    active: bool = True
    id: str = field(default_factory=generate_id)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Quest:
        return cls(
            name=data.get("name", ""),
            description=data.get("description", ""),
            icon=data.get("icon", "mdi:map-marker-path"),
            steps=[str(s) for s in data.get("steps", [])],
            bonus_points=int(data.get("bonus_points", 25) or 0),
            assigned_to=list(data.get("assigned_to", [])),
            repeatable=bool(data.get("repeatable", False)),
            active=bool(data.get("active", True)),
            id=data.get("id") or generate_id(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "icon": self.icon,
            "steps": self.steps,
            "bonus_points": self.bonus_points,
            "assigned_to": self.assigned_to,
            "repeatable": self.repeatable,
            "active": self.active,
            "id": self.id,
        }


@dataclass
class ChoiceSet:
    """ "Do at least N of these M chores" — the child picks which (#1259).

    Member chores stay ordinary chores; the set is what the child owes.
    Progress is never stored: it is counted from the day's completions.
    ``min_required`` 0 makes the set a labelled list of optional chores that
    can never be missed. ``penalty_points`` is only ever applied by a parent
    from the review item an unmet set leaves at the end of the day.
    ``created_on`` (local ISO date) is the first day the set can be missed;
    a set saved before the field existed gets today's date (storage stamps
    it once on load), so nothing is backfilled.
    """

    name: str
    description: str = ""
    icon: str = "mdi:hand-heart-outline"
    chore_ids: list[str] = field(default_factory=list)
    min_required: int = 1
    assigned_to: list[str] = field(default_factory=list)  # child IDs; empty = every child
    penalty_points: int = 0
    active: bool = True
    id: str = field(default_factory=generate_id)
    created_on: str = field(default_factory=lambda: local_today_iso())

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ChoiceSet:
        def _int(value, default: int) -> int:
            try:
                return max(0, int(value))
            except (TypeError, ValueError):
                return default

        return cls(
            name=str(data.get("name", "") or ""),
            description=str(data.get("description", "") or ""),
            icon=str(data.get("icon", "") or "mdi:hand-heart-outline"),
            chore_ids=list(dict.fromkeys(str(c) for c in (data.get("chore_ids") or []))),
            min_required=_int(data.get("min_required", 1), 1),
            assigned_to=[str(c) for c in (data.get("assigned_to") or [])],
            penalty_points=_int(data.get("penalty_points", 0), 0),
            active=bool(data.get("active", True)),
            id=data.get("id") or generate_id(),
            created_on=_iso_date_or_today(data.get("created_on")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "icon": self.icon,
            "chore_ids": self.chore_ids,
            "min_required": self.min_required,
            "assigned_to": self.assigned_to,
            "penalty_points": self.penalty_points,
            "active": self.active,
            "id": self.id,
            "created_on": self.created_on,
        }


@dataclass
class Challenge:
    """A time-boxed, metric-based challenge that refreshes each period.

    Within each period (``daily`` or ``weekly``) a child works toward a
    ``target`` of a ``metric`` (chores completed or points earned). Hitting the
    target awards ``bonus_points`` once; progress and the award reset
    automatically when the period rolls over.
    """

    name: str
    description: str = ""
    icon: str = "mdi:trophy-outline"
    scope: str = "daily"  # daily | weekly
    metric: str = "chores"  # chores | points
    target: int = 3
    bonus_points: int = 15
    assigned_to: list[str] = field(default_factory=list)  # child IDs; empty = all
    active: bool = True
    id: str = field(default_factory=generate_id)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Challenge:
        return cls(
            name=data.get("name", ""),
            description=data.get("description", ""),
            icon=data.get("icon", "mdi:trophy-outline"),
            scope=data.get("scope", "daily"),
            metric=data.get("metric", "chores"),
            target=int(data.get("target", 3) or 0),
            bonus_points=int(data.get("bonus_points", 15) or 0),
            assigned_to=list(data.get("assigned_to", [])),
            active=bool(data.get("active", True)),
            id=data.get("id") or generate_id(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "icon": self.icon,
            "scope": self.scope,
            "metric": self.metric,
            "target": self.target,
            "bonus_points": self.bonus_points,
            "assigned_to": self.assigned_to,
            "active": self.active,
            "id": self.id,
        }


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _bounty_claim_count(data: dict[str, Any]) -> int:
    """The stored claim count, or the least a record from before it was kept
    (#961) proves: every lapse was a claim, and a bounty that is or was held
    was claimed at least once."""
    count = max(0, _safe_int(data.get("claim_count", 0)))
    count = max(count, _safe_int(data.get("lapse_count", 0)))
    if data.get("status") in ("claimed", "pending", "completed"):
        count = max(count, 1)
    return count


@dataclass
class Bounty:
    """A one-off job on the bounty board (#931).

    A parent posts it for a fixed number of points; any eligible child may
    claim it, which locks it to them until ``claim_until``. Done goes through
    the normal approval queue as a ``ChoreCompletion`` carrying ``bounty_id``,
    so points, streaks, badges and undo behave exactly as for a chore. A claim
    that runs out puts the bounty back on the board; an unclaimed bounty
    expires at ``expires_at``. Completed and expired bounties stay as history
    until the completion history is pruned.
    """

    title: str
    points: int = 0
    description: str = ""
    icon: str = "mdi:flag-outline"
    expires_at: datetime | None = None  # None = no expiry
    eligible_child_ids: list[str] = field(default_factory=list)  # empty = every child
    claim_hours: int = 2
    require_photo: bool = False
    notify_children: bool = True
    status: str = "open"  # open | claimed | pending | completed | expired
    # The claimer. Kept once the bounty is completed, as who did it.
    claimed_by: str = ""
    claimed_at: datetime | None = None
    claim_until: datetime | None = None
    lapse_warned: bool = False  # the "about to lapse" push went out for this claim
    completion_id: str = ""  # the pending / approved ChoreCompletion
    points_awarded: int = 0
    lapse_count: int = 0  # how many claims ran out before someone finished it
    # How many times a child claimed it off the board (#961). A rejection
    # hands the same claim back, so it doesn't count again.
    claim_count: int = 0
    created_at: datetime | None = None
    closed_at: datetime | None = None  # when it was completed or expired
    id: str = field(default_factory=generate_id)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Bounty:
        return cls(
            title=str(data.get("title", "") or ""),
            points=max(0, _safe_int(data.get("points", 0))),
            description=str(data.get("description", "") or ""),
            icon=str(data.get("icon", "") or "mdi:flag-outline"),
            expires_at=parse_datetime(data.get("expires_at")),
            eligible_child_ids=[str(c) for c in (data.get("eligible_child_ids") or []) if c],
            claim_hours=max(1, _safe_int(data.get("claim_hours", 2), 2)),
            require_photo=data.get("require_photo") is True,
            notify_children=data.get("notify_children", True) is not False,
            status=data.get("status") if data.get("status") in BOUNTY_STATUSES else "open",
            claimed_by=str(data.get("claimed_by", "") or ""),
            claimed_at=parse_datetime(data.get("claimed_at")),
            claim_until=parse_datetime(data.get("claim_until")),
            lapse_warned=data.get("lapse_warned") is True,
            completion_id=str(data.get("completion_id", "") or ""),
            points_awarded=max(0, _safe_int(data.get("points_awarded", 0))),
            lapse_count=max(0, _safe_int(data.get("lapse_count", 0))),
            claim_count=_bounty_claim_count(data),
            created_at=parse_datetime(data.get("created_at")),
            closed_at=parse_datetime(data.get("closed_at")),
            id=data.get("id") or generate_id(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "points": self.points,
            "description": self.description,
            "icon": self.icon,
            "expires_at": format_datetime(self.expires_at),
            "eligible_child_ids": list(self.eligible_child_ids),
            "claim_hours": self.claim_hours,
            "require_photo": self.require_photo,
            "notify_children": self.notify_children,
            "status": self.status,
            "claimed_by": self.claimed_by,
            "claimed_at": format_datetime(self.claimed_at),
            "claim_until": format_datetime(self.claim_until),
            "lapse_warned": self.lapse_warned,
            "completion_id": self.completion_id,
            "points_awarded": self.points_awarded,
            "lapse_count": self.lapse_count,
            "claim_count": self.claim_count,
            "created_at": format_datetime(self.created_at),
            "closed_at": format_datetime(self.closed_at),
            "id": self.id,
        }

    def is_eligible(self, child_id: str) -> bool:
        return not self.eligible_child_ids or child_id in self.eligible_child_ids

    def clear_claim(self) -> None:
        self.claimed_by = ""
        self.claimed_at = None
        self.claim_until = None
        self.lapse_warned = False
        self.completion_id = ""


def _clean_auction_bids(raw: Any) -> dict[str, dict[str, Any]]:
    """Coerce stored bids to {child_id: {"points": int >= 1, "at": ISO}}."""
    out: dict[str, dict[str, Any]] = {}
    if not isinstance(raw, dict):
        return out
    for child_id, bid in raw.items():
        if not child_id or not isinstance(bid, dict):
            continue
        points = _safe_int(bid.get("points", 0))
        at = parse_datetime(bid.get("at"))
        if points < 1 or at is None:
            continue
        out[str(child_id)] = {"points": points, "at": format_datetime(at)}
    return out


@dataclass
class Auction:
    """A reverse auction on one occurrence of a chore (#982).

    A parent opens it on a scheduled date of an existing chore with a maximum
    price and a closing time. Eligible children place sealed bids — the fewest
    points they would do it for. At closing the lowest bid wins (the earliest
    bid on a tie; changing a bid re-times it) and the winner is assigned that
    one occurrence at their price: ``winner_id`` / ``price`` are what the
    assignment and completion paths read. No bids leaves the chore on its
    normal assignment. Bids are secret: only a parent ever sees ``bids``.
    """

    chore_id: str
    occurrence: str  # ISO date of the auctioned occurrence
    max_points: int = 1
    min_points: int = 1
    closes_at: datetime | None = None
    eligible_child_ids: list[str] = field(default_factory=list)
    notify_children: bool = True
    status: str = "open"  # open | closed | cancelled
    bids: dict[str, dict[str, Any]] = field(default_factory=dict)
    winner_id: str = ""
    price: int = 0
    reminder_sent: bool = False  # the "closes within the hour" push went out
    # What the chore was called and worth when the auction opened, so the
    # history still reads right after the chore is renamed or deleted.
    chore_name: str = ""
    chore_points: int = 0
    created_at: datetime | None = None
    closed_at: datetime | None = None
    id: str = field(default_factory=generate_id)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Auction:
        max_points = max(1, _safe_int(data.get("max_points", 1), 1))
        return cls(
            chore_id=str(data.get("chore_id", "") or ""),
            occurrence=str(data.get("occurrence", "") or ""),
            max_points=max_points,
            min_points=min(max_points, max(1, _safe_int(data.get("min_points", 1), 1))),
            closes_at=parse_datetime(data.get("closes_at")),
            eligible_child_ids=[str(c) for c in (data.get("eligible_child_ids") or []) if c],
            notify_children=data.get("notify_children", True) is not False,
            status=data.get("status") if data.get("status") in AUCTION_STATUSES else "open",
            bids=_clean_auction_bids(data.get("bids")),
            winner_id=str(data.get("winner_id", "") or ""),
            price=max(0, _safe_int(data.get("price", 0))),
            reminder_sent=data.get("reminder_sent") is True,
            chore_name=str(data.get("chore_name", "") or ""),
            chore_points=max(0, _safe_int(data.get("chore_points", 0))),
            created_at=parse_datetime(data.get("created_at")),
            closed_at=parse_datetime(data.get("closed_at")),
            id=data.get("id") or generate_id(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "chore_id": self.chore_id,
            "occurrence": self.occurrence,
            "max_points": self.max_points,
            "min_points": self.min_points,
            "closes_at": format_datetime(self.closes_at),
            "eligible_child_ids": list(self.eligible_child_ids),
            "notify_children": self.notify_children,
            "status": self.status,
            "bids": {k: dict(v) for k, v in self.bids.items()},
            "winner_id": self.winner_id,
            "price": self.price,
            "reminder_sent": self.reminder_sent,
            "chore_name": self.chore_name,
            "chore_points": self.chore_points,
            "created_at": format_datetime(self.created_at),
            "closed_at": format_datetime(self.closed_at),
            "id": self.id,
        }

    def ranked_bids(self) -> list[tuple[str, int, datetime]]:
        """(child_id, points, placed_at), winner first: lowest, then earliest."""
        ranked = []
        for child_id, bid in self.bids.items():
            at = parse_datetime(bid.get("at"))
            if at is not None:
                ranked.append((child_id, int(bid.get("points", 0)), at))
        ranked.sort(key=lambda b: (b[1], b[2]))
        return ranked


@dataclass
class ChoreCompletion:
    """Represents a chore completion record."""

    chore_id: str
    child_id: str
    completed_at: datetime
    approved: bool = False
    approved_at: datetime | None = None
    points_awarded: int = 0
    bonus_subtask_id: str = ""  # Non-empty = this completion is for a bonus sub-task
    timed_duration_seconds: int = 0
    photo_url: str = ""  # optional evidence photo (URL/path) attached at completion
    note: str = ""  # child's own description of the work (open-ended chores, #832)
    suggested_points: int = 0  # what the child reckons it was worth (#832)
    id: str = field(default_factory=generate_id)
    # The award this submission was worth when it was made, before the streak
    # and weekend multipliers that _award_points adds on top. None on records
    # written before the field existed.
    submitted_points: int | None = None
    # Parent's 1-3 star quality rating given at approval (#927); 0 = unrated.
    quality_rating: int = 0
    # True only on a completion a child submitted themselves, so the child
    # may take it back inside the global undo window (#918). A parent's
    # review clears it for good, and records written before the field existed
    # load as False: they stay parent-only.
    child_undo_allowed: bool = False
    # Set when this completion is a bounty's (#931). chore_id then carries the
    # bounty id too, so nothing that groups completions by chore mixes the two.
    bounty_id: str = ""
    # True on a completion a parent logged afterwards for an earlier day. It was
    # paid without touching the child's streak (rewriting last_completion_date
    # to a past day would break a streak they are on today), so undoing it must
    # not take a day off the streak either.
    backdated: bool = False
    # True when this was approved after the child's streak had already counted a
    # later day, so the approval left the streak alone and undoing it must too.
    # Decided afresh on every approval.
    streak_skipped: bool = False
    # How many units the child did on a quantity chore ("12" pages); 0 on
    # every other completion.
    quantity: int = 0
    # True when nobody reviewed it in time and the auto-approve timeout
    # approved it instead.
    auto_approved: bool = False
    # True on a completion made while the child was still learning the chore
    # (training mode): its approval counts towards the chore's training total,
    # and rejecting it never raises a mandatory miss.
    training: bool = False
    # Skill tracks: the skill this completion counted towards when it was
    # approved, so taking the approval back takes the count off the same
    # skill even if the chore has moved to another one since. "" = none.
    skill_id: str = ""
    # Set on a parent completion (child_id "__parent__") that dismisses the
    # chore for this one child only (#1096). Empty = the whole pool.
    for_child_id: str = ""
    # Boost windows: the multiplier a boost applied to submitted_points, or 0.
    # ``boost_stacked`` is True when it was stacked on the weekend/birthday
    # bonuses; otherwise the boost replaced them ("highest wins") and approval
    # must not add them again.
    boost_multiplier: float = 0.0
    boost_stacked: bool = False
    # Which of the chore's set times this completion ticks off; "" on every
    # completion of an ordinary chore.
    time_id: str = ""
    # A grown-up's short "well done" sent with the approval, and the name of
    # the HA user who sent it ("" = unknown, the card says "Grown-up").
    praise_note: str = ""
    praise_by: str = ""
    # Sibling check: the child who checked this completion. Approved = they
    # said "Looks done"; still pending = "Not yet", with their note.
    checked_by: str = ""
    check_note: str = ""
    # The note this child left for whoever has the chore next; "" on every
    # completion of a chore without handover notes.
    handover_note: str = ""
    # Early-bird bonus this completion earned by being marked done before the
    # chore's early-bird time; 0 on every other completion. Paid as its own
    # line when the completion is approved, taken back when that is reversed.
    early_bird_points: int = 0
    # AI photo check: what the AI Task entity made of the evidence photo
    # ("looks_done", "not_sure", "not_done", or "unavailable" when the check
    # could not run) and its one short reason. Advice for the parent only.
    # Both are "" on a completion that was never checked.
    ai_verdict: str = ""
    ai_reason: str = ""
    # Points loans: how many of this completion's points went to pay back the
    # child's loan when it was approved; 0 on every other completion. Handed
    # back when the approval is reversed.
    loan_repaid: int = 0
    # Combo chain: the chain this completion is a link of ("" = none). The
    # link that finished the chain also carries the bonus it earned
    # (combo_points) and whether that has been paid (combo_paid).
    combo_id: str = ""
    combo_points: int = 0
    combo_paid: bool = False
    # Green bonus this completion earned by being marked done while the green
    # source said green; 0 on every other completion. Paid and taken back
    # like the early-bird bonus.
    green_bonus_points: int = 0

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ChoreCompletion:
        """Create a ChoreCompletion from a dictionary."""
        completed_at = parse_datetime(data.get("completed_at"))
        approved_at = parse_datetime(data.get("approved_at"))

        return cls(
            chore_id=data.get("chore_id", ""),
            child_id=data.get("child_id", ""),
            completed_at=completed_at or datetime.now(timezone.utc),
            approved=data.get("approved", False),
            approved_at=approved_at,
            points_awarded=data.get("points_awarded", 0),
            bonus_subtask_id=data.get("bonus_subtask_id", ""),
            timed_duration_seconds=data.get("timed_duration_seconds", 0),
            photo_url=data.get("photo_url", ""),
            note=data.get("note", ""),
            suggested_points=int(data.get("suggested_points", 0) or 0),
            id=data.get("id") or generate_id(),
            submitted_points=parse_optional_points(data.get("submitted_points")),
            quality_rating=parse_quality_rating(data.get("quality_rating")),
            child_undo_allowed=data.get("child_undo_allowed") is True,
            bounty_id=str(data.get("bounty_id", "") or ""),
            backdated=data.get("backdated") is True,
            streak_skipped=data.get("streak_skipped") is True,
            quantity=_clamp_int(data.get("quantity"), 0, MAX_QUANTITY),
            auto_approved=data.get("auto_approved") is True,
            training=data.get("training") is True,
            skill_id=str(data.get("skill_id", "") or ""),
            for_child_id=str(data.get("for_child_id", "") or ""),
            boost_multiplier=float(data.get("boost_multiplier", 0) or 0),
            boost_stacked=bool(data.get("boost_stacked", False)),
            time_id=str(data.get("time_id", "") or ""),
            praise_note=clean_label(data.get("praise_note", ""), PRAISE_NOTE_MAX),
            praise_by=clean_label(data.get("praise_by", ""), 60),
            checked_by=str(data.get("checked_by", "") or ""),
            check_note=clean_label(data.get("check_note", ""), PRAISE_NOTE_MAX),
            handover_note=clean_handover_note(data.get("handover_note", "")),
            early_bird_points=_clamp_int(data.get("early_bird_points"), 0, MAX_EARLY_BIRD_POINTS),
            ai_verdict=clean_ai_verdict(data.get("ai_verdict")),
            ai_reason=clean_ai_reason(data.get("ai_reason")) if clean_ai_verdict(data.get("ai_verdict")) else "",
            loan_repaid=_clamp_int(data.get("loan_repaid"), 0, MAX_LOAN_POINTS),
            combo_id=str(data.get("combo_id", "") or ""),
            combo_points=_clamp_int(data.get("combo_points"), 0, MAX_COMBO_POINTS),
            combo_paid=data.get("combo_paid") is True,
            green_bonus_points=_clamp_int(data.get("green_bonus_points"), 0, MAX_GREEN_BONUS_POINTS),
        )

    def child_note_fields(self) -> dict[str, Any]:
        """The child's own words and suggested points, only the parts set (#1283).

        Spread into chore event data and history rows, so a completion with
        no description adds no keys.
        """
        out: dict[str, Any] = {}
        if self.note:
            out["note"] = self.note
        if self.suggested_points:
            out["suggested_points"] = self.suggested_points
        if self.handover_note:
            out["handover_note"] = self.handover_note
        return out

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        data = {
            "chore_id": self.chore_id,
            "child_id": self.child_id,
            "completed_at": format_datetime(self.completed_at),
            "approved": self.approved,
            "approved_at": format_datetime(self.approved_at),
            "points_awarded": self.points_awarded,
            "bonus_subtask_id": self.bonus_subtask_id,
            "timed_duration_seconds": self.timed_duration_seconds,
            "photo_url": self.photo_url,
            "note": self.note,
            "suggested_points": self.suggested_points,
            "id": self.id,
            "submitted_points": self.submitted_points,
            "quality_rating": self.quality_rating,
        }
        # Written only when set: every completion ever made is stored, and the
        # flag is False on nearly all of them.
        if self.child_undo_allowed:
            data["child_undo_allowed"] = True
        if self.bounty_id:
            data["bounty_id"] = self.bounty_id
        if self.backdated:
            data["backdated"] = True
        if self.streak_skipped:
            data["streak_skipped"] = True
        if self.quantity:
            data["quantity"] = self.quantity
        if self.auto_approved:
            data["auto_approved"] = True
        if self.training:
            data["training"] = True
        if self.skill_id:
            data["skill_id"] = self.skill_id
        if self.for_child_id:
            data["for_child_id"] = self.for_child_id
        if self.boost_multiplier:
            data["boost_multiplier"] = self.boost_multiplier
            if self.boost_stacked:
                data["boost_stacked"] = True
        if self.time_id:
            data["time_id"] = self.time_id
        if self.praise_note:
            data["praise_note"] = self.praise_note
            if self.praise_by:
                data["praise_by"] = self.praise_by
        if self.checked_by:
            data["checked_by"] = self.checked_by
            if self.check_note:
                data["check_note"] = self.check_note
        if self.handover_note:
            data["handover_note"] = self.handover_note
        if self.early_bird_points:
            data["early_bird_points"] = self.early_bird_points
        if self.ai_verdict:
            data["ai_verdict"] = self.ai_verdict
            if self.ai_reason:
                data["ai_reason"] = self.ai_reason
        if self.loan_repaid:
            data["loan_repaid"] = self.loan_repaid
        if self.combo_id:
            data["combo_id"] = self.combo_id
            if self.combo_points:
                data["combo_points"] = self.combo_points
                if self.combo_paid:
                    data["combo_paid"] = True
        if self.green_bonus_points:
            data["green_bonus_points"] = self.green_bonus_points
        return data


@dataclass
class MandatoryMiss:
    """A mandatory chore left incomplete when its time-period window closed (#532).

    One per (chore, child, day). Only pending items are persisted; resolving one
    (penalty/postpone/dismiss) removes it. penalty_points is snapshotted at
    creation so later edits to the chore don't change an outstanding miss.
    """

    chore_id: str
    child_id: str
    due_date: str  # ISO date the chore was missed
    period_id: str  # the window that closed ("anytime" for all-day)
    penalty_points: int = 0
    postpone_count: int = 0
    escalation_stage: int = 0  # 0=none 1=nudged 2=reminded 3=parent-alerted (FEAT-6)
    created_at: str = field(default_factory=dt_util_now_iso)
    id: str = field(default_factory=generate_id)
    # Set when the miss is for one of the chore's set times: there is one
    # miss per (chore, child, day, time) then, and period_id is "set_time".
    time_id: str = ""
    # Set when the miss is for a choice set (#1259): one per (set, child,
    # day), chore_id is empty and period_id is "anytime".
    set_id: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MandatoryMiss":
        """Create a MandatoryMiss from a dictionary."""
        return cls(
            chore_id=data.get("chore_id", ""),
            child_id=data.get("child_id", ""),
            due_date=data.get("due_date", ""),
            period_id=data.get("period_id", "anytime"),
            penalty_points=max(0, int(data.get("penalty_points", 0) or 0)),
            postpone_count=max(0, int(data.get("postpone_count", 0) or 0)),
            escalation_stage=max(0, int(data.get("escalation_stage", 0) or 0)),
            created_at=data.get("created_at", "") or dt_util_now_iso(),
            id=data.get("id") or generate_id(),
            time_id=str(data.get("time_id", "") or ""),
            set_id=str(data.get("set_id", "") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        data = {
            "chore_id": self.chore_id,
            "child_id": self.child_id,
            "due_date": self.due_date,
            "period_id": self.period_id,
            "penalty_points": self.penalty_points,
            "postpone_count": self.postpone_count,
            "escalation_stage": self.escalation_stage,
            "created_at": self.created_at,
            "id": self.id,
        }
        if self.time_id:
            data["time_id"] = self.time_id
        if self.set_id:
            data["set_id"] = self.set_id
        return data


@dataclass
class RewardClaim:
    """Represents a reward claim."""

    reward_id: str
    child_id: str
    claimed_at: datetime
    approved: bool = False
    approved_at: datetime | None = None
    id: str = field(default_factory=generate_id)
    # What this purchase actually cost, recorded when it was approved. None on
    # a pending claim, and on claims approved before the field existed.
    approved_cost: int | None = None
    # Set when the claim redeems a wishlist wish (#932) rather than a reward.
    # reward_id then holds the wish id too, and no Reward record exists.
    wish_id: str = ""
    # Reward fulfilment (#1098): True on a claim approved while the tracker
    # was on, for a reward somebody has to hand over. It stays "owed" until
    # delivered_at is set — by a parent, or by the child saying "got it".
    # Claims from before the feature, or approved while it was off, keep
    # False and never show up as owed.
    needs_delivery: bool = False
    delivered_at: datetime | None = None
    delivered_by: str = ""  # "parent" | "child" | ""
    # When the parents were last reminded this is still owed.
    owed_reminded_at: datetime | None = None
    # A gift: child_id bought (and pays for) it, recipient_id gets it. ""
    # on an ordinary claim, which goes to the child who made it.
    recipient_id: str = ""
    # The child's 1-3 star verdict once they've had it; 0 = not rated.
    rating: int = 0
    # Mystery box: the prize drawn when the claim was made ({id, name,
    # points}), kept here so approval and history show what was won. None on
    # every other claim.
    prize: dict[str, Any] | None = None

    @property
    def holder_id(self) -> str:
        """The child the reward is for: the recipient of a gift, else the claimer."""
        return self.recipient_id or self.child_id

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RewardClaim:
        """Create a RewardClaim from a dictionary."""
        claimed_at = parse_datetime(data.get("claimed_at"))
        approved_at = parse_datetime(data.get("approved_at"))

        return cls(
            reward_id=data.get("reward_id", ""),
            child_id=data.get("child_id", ""),
            claimed_at=claimed_at or datetime.now(timezone.utc),
            approved=data.get("approved", False),
            approved_at=approved_at,
            id=data.get("id") or generate_id(),
            approved_cost=parse_optional_points(data.get("approved_cost")),
            wish_id=str(data.get("wish_id", "") or ""),
            needs_delivery=bool(data.get("needs_delivery", False)),
            delivered_at=parse_datetime(data.get("delivered_at")),
            delivered_by=str(data.get("delivered_by", "") or ""),
            owed_reminded_at=parse_datetime(data.get("owed_reminded_at")),
            recipient_id=str(data.get("recipient_id", "") or ""),
            rating=parse_quality_rating(data.get("rating")),
            prize=clean_claim_prize(data.get("prize")),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        out = {
            "reward_id": self.reward_id,
            "child_id": self.child_id,
            "claimed_at": format_datetime(self.claimed_at),
            "approved": self.approved,
            "approved_at": format_datetime(self.approved_at),
            "id": self.id,
            "approved_cost": self.approved_cost,
        }
        # Only a wishlist redemption carries it, so ordinary claims keep their shape.
        if self.wish_id:
            out["wish_id"] = self.wish_id
        # Fulfilment (#1098) fields likewise only appear on tracked claims.
        if self.needs_delivery:
            out["needs_delivery"] = True
        if self.delivered_at is not None:
            out["delivered_at"] = format_datetime(self.delivered_at)
        if self.delivered_by:
            out["delivered_by"] = self.delivered_by
        if self.owed_reminded_at is not None:
            out["owed_reminded_at"] = format_datetime(self.owed_reminded_at)
        if self.recipient_id:
            out["recipient_id"] = self.recipient_id
        if self.rating:
            out["rating"] = self.rating
        if self.prize:
            out["prize"] = dict(self.prize)
        return out


def match_mark(target: int, pct: int) -> int:
    """Points a wish or jar must hold for the parents' match to be paid.

    ``pct`` percent of ``target``, rounded up so the mark is never reached a
    point early. 0 when there is no match.
    """
    if pct <= 0 or target <= 0:
        return 0
    return -(-int(target) * int(pct) // 100)


@dataclass
class PoolAllocation:
    """Represents points a child has deposited into a specific reward's pool."""

    child_id: str
    reward_id: str
    allocated_points: int = 0
    # Parent match: the part of ``allocated_points`` the parents added when
    # the jar reached its mark. It fills the jar like any other point but was
    # never the child's, so no refund ever pays it out. 0 = no match paid.
    match_points: int = 0
    id: str = field(default_factory=generate_id)

    @property
    def own_points(self) -> int:
        """What the child put in themselves: the only part a refund returns."""
        return max(0, self.allocated_points - self.match_points)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PoolAllocation":
        """Create a PoolAllocation from a dictionary."""
        allocated = data.get("allocated_points", 0)
        try:
            matched = max(0, min(int(data.get("match_points", 0) or 0), int(allocated or 0)))
        except (TypeError, ValueError):
            matched = 0
        return cls(
            child_id=data.get("child_id", ""),
            reward_id=data.get("reward_id", ""),
            allocated_points=allocated,
            match_points=matched,
            id=data.get("id") or generate_id(),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "child_id": self.child_id,
            "reward_id": self.reward_id,
            "allocated_points": self.allocated_points,
            # Only written once a match has been paid, so stored data and the
            # panel payload are unchanged for everyone who doesn't use it.
            **({"match_points": self.match_points} if self.match_points else {}),
            "id": self.id,
        }


@dataclass
class Penalty:
    """Represents a penalty that deducts points from a child."""

    name: str
    points: int  # Points to deduct (always positive; deduction is applied on use)
    description: str = ""
    icon: str = "mdi:alert-circle-outline"
    assigned_to: list[str] = field(default_factory=list)  # Child IDs who can receive this penalty (empty = all)
    # Make it right: a chore the child can do afterwards to earn back
    # redemption_percent of what was taken, within redemption_days days.
    # "" = no way back (every penalty before this existed).
    redemption_chore_id: str = ""
    redemption_percent: int = 100
    redemption_days: int = 1
    # Warning first: the first time in a period is a warning (no points),
    # the next one deducts. The period resets "daily" or "weekly".
    warn_first: bool = False
    warning_reset: str = "daily"
    id: str = field(default_factory=generate_id)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Penalty":
        """Create a Penalty from a dictionary."""
        return cls(
            id=data.get("id") or generate_id(),
            name=data.get("name", ""),
            # Always positive — a negative value would *grant* points on use
            points=max(0, int(data.get("points", 0) or 0)),
            description=data.get("description", ""),
            icon=data.get("icon", "mdi:alert-circle-outline"),
            assigned_to=list(data.get("assigned_to", [])),
            redemption_chore_id=str(data.get("redemption_chore_id", "") or ""),
            redemption_percent=_clamp_int(data.get("redemption_percent", 100), 1, 100),
            redemption_days=_clamp_int(data.get("redemption_days", 1), 1, 7),
            warn_first=data.get("warn_first") is True,
            warning_reset="weekly" if data.get("warning_reset") == "weekly" else "daily",
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "id": self.id,
            "name": self.name,
            "points": self.points,
            "description": self.description,
            "icon": self.icon,
            "assigned_to": self.assigned_to,
            "redemption_chore_id": self.redemption_chore_id,
            "redemption_percent": self.redemption_percent,
            "redemption_days": self.redemption_days,
            "warn_first": self.warn_first,
            "warning_reset": self.warning_reset,
        }


@dataclass
class Bonus:
    """Represents a bonus that awards points to a child."""

    name: str
    points: int  # Points to award (always positive)
    description: str = ""
    icon: str = "mdi:star-circle-outline"
    assigned_to: list[str] = field(default_factory=list)  # Child IDs who can receive this bonus (empty = all)
    id: str = field(default_factory=generate_id)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Bonus":
        """Create a Bonus from a dictionary."""
        return cls(
            id=data.get("id") or generate_id(),
            name=data.get("name", ""),
            # Always positive — a negative value would *deduct* points on use
            points=max(0, int(data.get("points", 0) or 0)),
            description=data.get("description", ""),
            icon=data.get("icon", "mdi:star-circle-outline"),
            assigned_to=list(data.get("assigned_to", [])),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "id": self.id,
            "name": self.name,
            "points": self.points,
            "description": self.description,
            "icon": self.icon,
            "assigned_to": self.assigned_to,
        }


@dataclass
class BadgeCriterion:
    """A single threshold rule used by Badge evaluation."""

    metric: str
    operator: str = ">="
    value: int = 0

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BadgeCriterion":
        return cls(
            metric=data.get("metric", ""),
            operator=data.get("operator", ">="),
            value=int(data.get("value", 0) or 0),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"metric": self.metric, "operator": self.operator, "value": self.value}


@dataclass
class PointsTransaction:
    """Represents a manual points adjustment (add or remove)."""

    child_id: str
    points: int  # positive = added, negative = removed
    reason: str = ""
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    id: str = field(default_factory=generate_id)
    # Groups transactions that must be reversed together (e.g. both legs of a
    # gift). Empty for standalone transactions. Pre-upgrade rows load as "".
    link_id: str = ""
    # A translation key (activity.reason_<key>) and its parameters, so the
    # activity feed can show the reason in the reader's language (#771).
    # `reason` keeps the English text for older readers, prefix checks and
    # automations; rows from before this load with no key and show `reason`.
    reason_key: str = ""
    reason_params: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PointsTransaction:
        """Create a PointsTransaction from a dictionary."""
        created_at = parse_datetime(data.get("created_at"))
        return cls(
            child_id=data.get("child_id", ""),
            points=data.get("points", 0),
            reason=data.get("reason", ""),
            created_at=created_at or datetime.now(timezone.utc),
            id=data.get("id") or generate_id(),
            link_id=data.get("link_id", ""),
            reason_key=data.get("reason_key", "") or "",
            reason_params=dict(data.get("reason_params") or {}),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        out = {
            "child_id": self.child_id,
            "points": self.points,
            "reason": self.reason,
            "created_at": format_datetime(self.created_at),
            "id": self.id,
            "link_id": self.link_id,
        }
        if self.reason_key:
            out["reason_key"] = self.reason_key
            if self.reason_params:
                out["reason_params"] = dict(self.reason_params)
        return out


@dataclass
class Badge:
    """An achievement badge definition (built-in or custom)."""

    name: str
    description: str = ""
    icon: str = "mdi:trophy"
    tier: str = "bronze"  # "bronze" | "silver" | "gold" | "platinum"
    point_bonus: int = 0
    criteria: list[BadgeCriterion] = field(default_factory=list)
    combinator: str = "AND"  # reserved; v1 always AND
    assigned_to: list[str] = field(default_factory=list)  # empty = all kids
    builtin: bool = False
    enabled: bool = True
    notify_on_earn: bool = True
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    id: str = field(default_factory=generate_id)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Badge":
        created_at = parse_datetime(data.get("created_at"))
        return cls(
            id=data.get("id") or generate_id(),
            name=data.get("name", ""),
            description=data.get("description", ""),
            icon=data.get("icon", "mdi:trophy"),
            tier=data.get("tier", "bronze"),
            point_bonus=int(data.get("point_bonus", 0) or 0),
            criteria=[BadgeCriterion.from_dict(c) for c in data.get("criteria", [])],
            combinator=data.get("combinator", "AND"),
            assigned_to=list(data.get("assigned_to", [])),
            builtin=bool(data.get("builtin", False)),
            enabled=bool(data.get("enabled", True)),
            notify_on_earn=bool(data.get("notify_on_earn", True)),
            created_at=created_at or datetime.now(timezone.utc),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "icon": self.icon,
            "tier": self.tier,
            "point_bonus": self.point_bonus,
            "criteria": [c.to_dict() for c in self.criteria],
            "combinator": self.combinator,
            "assigned_to": self.assigned_to,
            "builtin": self.builtin,
            "enabled": self.enabled,
            "notify_on_earn": self.notify_on_earn,
            "created_at": format_datetime(self.created_at),
        }


@dataclass
class AwardedBadge:
    """A badge earn record for a specific child."""

    child_id: str
    badge_id: str
    earned_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    manually_awarded: bool = False
    silent: bool = False  # True = retroactive backfill; suppresses notify + bonus
    bonus_credited: int = 0  # actual point_bonus credited at earn time
    id: str = field(default_factory=generate_id)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AwardedBadge":
        earned_at = parse_datetime(data.get("earned_at"))
        return cls(
            id=data.get("id") or generate_id(),
            child_id=data.get("child_id", ""),
            badge_id=data.get("badge_id", ""),
            earned_at=earned_at or datetime.now(timezone.utc),
            manually_awarded=bool(data.get("manually_awarded", False)),
            silent=bool(data.get("silent", False)),
            bonus_credited=int(data.get("bonus_credited", 0) or 0),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "child_id": self.child_id,
            "badge_id": self.badge_id,
            "earned_at": format_datetime(self.earned_at),
            "manually_awarded": self.manually_awarded,
            "silent": self.silent,
            "bonus_credited": self.bonus_credited,
        }


@dataclass
class TaskGroup:
    """Groups chores so assignments stay coordinated across them.

    Policies:
    - sticky: followers are forced onto the leader chore's assignee today.
    - spread: group members are assigned distinct children today (wraps when
      there are more chores than children).

    `chore_ids` order is meaningful: index 0 is the leader for sticky; for
    spread it's the iteration order when walking the "already used" set.
    """

    name: str
    policy: str = "sticky"  # sticky | spread
    chore_ids: list[str] = field(default_factory=list)
    id: str = field(default_factory=generate_id)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TaskGroup":
        return cls(
            name=data.get("name", ""),
            policy=data.get("policy", "sticky"),
            chore_ids=list(data.get("chore_ids", [])),
            id=data.get("id") or generate_id(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "policy": self.policy,
            "chore_ids": self.chore_ids,
            "id": self.id,
        }


@dataclass
class ScheduledChange:
    """A chore edit queued to take effect on a future date (#675).

    "From 1 September this chore is worth 20 points" / "from Monday it's
    Ella's". ``changes`` maps chore field -> new value; only the fields in
    ``SCHEDULED_CHANGE_FIELDS`` may be set, so a queued change can't rewrite
    runtime state like rotation anchors or publish history.

    Applied changes are kept (not deleted) so the panel can show what happened
    and when — a silent config change is worse than no config change.
    """

    chore_id: str
    apply_on: str  # ISO date, e.g. "2026-09-01"
    changes: dict[str, Any] = field(default_factory=dict)
    note: str = ""
    applied: bool = False
    applied_at: str = ""
    created_at: str = field(default_factory=dt_util_now_iso)
    id: str = field(default_factory=generate_id)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ScheduledChange":
        return cls(
            chore_id=data.get("chore_id", ""),
            apply_on=data.get("apply_on", ""),
            changes=dict(data.get("changes", {}) or {}),
            note=data.get("note", ""),
            applied=bool(data.get("applied", False)),
            applied_at=data.get("applied_at", ""),
            created_at=data.get("created_at", "") or dt_util_now_iso(),
            id=data.get("id") or generate_id(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "chore_id": self.chore_id,
            "apply_on": self.apply_on,
            "changes": self.changes,
            "note": self.note,
            "applied": self.applied,
            "applied_at": self.applied_at,
            "created_at": self.created_at,
            "id": self.id,
        }


# Chore fields a scheduled change is allowed to set. Deliberately excludes
# runtime state (assignment_current_child_id, skip_date, publish history) and
# anything that would need extra coordination to change safely.
SCHEDULED_CHANGE_FIELDS: dict[str, type | tuple[type, ...]] = {
    "points": int,
    "assigned_to": list,
    "enabled": bool,
    "time_category": str,
    "difficulty": str,
    "requires_approval": bool,
    "daily_limit": int,
    "due_days": list,
    "mandatory": bool,
    "mandatory_penalty_points": int,
    "description": str,
    "expires_on": str,
}


@dataclass
class ParentRecipient:
    """A configured parent notification target."""

    name: str
    notify_service: str
    enabled: bool = True
    # Presence entity for "whoever is home" routing (#687). Empty means this
    # parent is always considered available.
    presence_entity: str = ""
    id: str = field(default_factory=lambda: f"parent:{generate_id()}")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ParentRecipient:
        rid = data.get("id") or f"parent:{generate_id()}"
        return cls(
            name=data.get("name", ""),
            notify_service=data.get("notify_service", ""),
            enabled=bool(data.get("enabled", True)),
            presence_entity=str(data.get("presence_entity", "") or ""),
            id=rid,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "presence_entity": self.presence_entity,
            "notify_service": self.notify_service,
            "enabled": self.enabled,
        }


@dataclass
class NotificationRoute:
    """Per-recipient notification settings inside a NotificationConfig."""

    enabled: bool = False
    time: str | None = None  # "HH:MM" — only meaningful for per-recipient-time types

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> NotificationRoute:
        return cls(
            enabled=bool(data.get("enabled", False)),
            time=data.get("time"),
        )

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"enabled": self.enabled}
        if self.time is not None:
            d["time"] = self.time
        return d


@dataclass
class NotificationConfig:
    """Stored configuration for one notification type."""

    type_id: str
    master_enabled: bool = False
    routes: dict[str, NotificationRoute] = field(default_factory=dict)
    nav_url: str = ""  # tap target; "" = inherit global default
    group: str = ""  # notification group/thread; "" = inherit global default

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> NotificationConfig:
        raw_routes = data.get("routes", {}) or {}
        # Imported backups aren't field-validated, so non-string values must
        # fall back to "" here or dispatch crashes on .strip() later.
        raw_nav_url = data.get("nav_url")
        raw_group = data.get("group")
        return cls(
            type_id=data.get("type_id", ""),
            master_enabled=bool(data.get("master_enabled", False)),
            routes={rid: NotificationRoute.from_dict(rdata) for rid, rdata in raw_routes.items()},
            nav_url=raw_nav_url if isinstance(raw_nav_url, str) else "",
            group=raw_group if isinstance(raw_group, str) else "",
        )

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "type_id": self.type_id,
            "master_enabled": self.master_enabled,
            "routes": {rid: r.to_dict() for rid, r in self.routes.items()},
        }
        if self.nav_url:
            d["nav_url"] = self.nav_url
        if self.group:
            d["group"] = self.group
        return d


@dataclass
class CustomNotification:
    """Parent-defined scheduled reminder."""

    name: str
    message_template: str
    time: str  # "HH:MM"
    day_mask: int = 0b1111111  # bit0=Mon … bit6=Sun
    recipient_ids: list[str] = field(default_factory=list)
    enabled: bool = True
    id: str = field(default_factory=generate_id)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CustomNotification:
        return cls(
            name=data.get("name", ""),
            message_template=data.get("message_template", ""),
            time=data.get("time", "20:00"),
            day_mask=int(data.get("day_mask", 0b1111111)),
            recipient_ids=list(data.get("recipient_ids", [])),
            enabled=bool(data.get("enabled", True)),
            id=data.get("id") or generate_id(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "message_template": self.message_template,
            "time": self.time,
            "day_mask": self.day_mask,
            "recipient_ids": list(self.recipient_ids),
            "enabled": self.enabled,
        }


@dataclass
class CustomSound:
    """A user-uploaded completion sound (#856).

    ``file`` is the generated ``<32 hex>.<ext>`` name on disk under
    ``<config>/taskmate_sounds``; it doubles as the sound's identity, so a
    chore references this row as ``custom:<file>``. There is no separate id:
    a second id would let the row and the file drift apart, and the filename
    is already unique and immutable.
    """

    name: str
    file: str
    created_at: str = field(default_factory=dt_util_now_iso)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CustomSound:
        return cls(
            name=data.get("name", ""),
            file=data.get("file", ""),
            created_at=data.get("created_at", "") or dt_util_now_iso(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "file": self.file,
            "created_at": self.created_at,
        }


# ── Wishlist with pledges (#932) ─────────────────────────────────────────
WISH_NAME_MAX = 60
WISH_LINK_MAX = 500
WISH_DECLINE_REASON_MAX = 200
# Why a parent rejected a chore or reward claim (#976) — same cap as a wish's
# decline reason, which it mirrors.
REJECT_REASON_MAX = WISH_DECLINE_REASON_MAX
# A praise note sent with an approval, and a sibling's "not yet" note.
PRAISE_NOTE_MAX = 120
PLEDGE_NAME_MAX = 40
PLEDGE_MESSAGE_MAX = 140
WISH_STATUSES = ("pending", "active", "redeem_requested", "redeemed", "declined")


def clean_label(value: Any, limit: int) -> str:
    """Single-line, trimmed, length-capped text for a user-supplied label."""
    text = " ".join(str(value or "").split())
    return text[:limit]


# AI photo check: the only verdicts a completion may carry. The first three
# are what the model may answer; "unavailable" is TaskMate's own "the check
# could not run".
AI_VERDICTS: Final = ("looks_done", "not_sure", "not_done")
AI_VERDICT_UNAVAILABLE: Final = "unavailable"
AI_REASON_MAX: Final = 140


def clean_ai_verdict(value: Any) -> str:
    """``value`` if it is one of the fixed verdicts, else ""."""
    if isinstance(value, str) and (value in AI_VERDICTS or value == AI_VERDICT_UNAVAILABLE):
        return value
    return ""


def clean_ai_reason(value: Any) -> str:
    """The model's reason as one short line of plain, printable text.

    The text comes from an AI model that has looked at a child's photo, so it
    is untrusted: anything that is not a string is dropped, control and
    other non-printable characters are removed, and it is cut to
    ``AI_REASON_MAX`` characters. The cards render it as text, never HTML.
    """
    if not isinstance(value, str):
        return ""
    printable = "".join(ch if ch.isprintable() else " " for ch in value)
    return clean_label(printable, AI_REASON_MAX)


# Characters that reorder or hide the text around them. A handover note is
# typed by one child and read by another, so they are dropped with the control
# characters; joiners that emoji and some scripts need are kept.
_BIDI_CONTROLS = frozenset("\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")


def clean_handover_note(value: Any) -> str:
    """A handover note as one plain line, at most HANDOVER_NOTE_MAX_LENGTH long.

    Line breaks and runs of spaces become one space; control characters and
    text-direction overrides are removed. Over-long text is cut, not refused.
    """
    if not isinstance(value, str):
        return ""
    kept = []
    for ch in value:
        if ch.isspace():
            kept.append(" ")
        elif ch < " " or "\x7f" <= ch <= "\x9f" or ch in _BIDI_CONTROLS:
            continue
        else:
            kept.append(ch)
    return " ".join("".join(kept).split())[:HANDOVER_NOTE_MAX_LENGTH].rstrip()


def clean_wish_link(value: Any) -> str:
    """Return ``value`` if it is a plain http(s) URL, else "".

    A wish link is typed by a child and rendered as a clickable link, so
    anything that is not an absolute http(s) URL — ``javascript:``, ``data:``,
    a relative path, embedded whitespace or control characters — is dropped
    rather than stored.
    """
    from urllib.parse import urlsplit

    text = str(value or "").strip()
    if not text or len(text) > WISH_LINK_MAX:
        return ""
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in text):
        return ""
    try:
        parts = urlsplit(text)
    except ValueError:
        return ""
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        return ""
    return text


def _clean_wish_image(value: Any) -> str:
    """Keep only one of TaskMate's own stored-image URLs (bare, unsigned)."""
    from .images import normalize_taskmate_image_url

    return normalize_taskmate_image_url(str(value or "")) or ""


def _points(value: Any) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return max(0, number)


@dataclass
class WishPledge:
    """Points a relative chipped in towards a wish (#932).

    Pledged points are a gift attached to the wish: they are never added to
    the child's balance, so the only way they turn into anything is by the
    wish being redeemed. ``name`` is free text typed by a parent ("Grandma").
    """

    name: str
    points: int
    message: str = ""
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    id: str = field(default_factory=generate_id)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WishPledge:
        return cls(
            name=clean_label(data.get("name"), PLEDGE_NAME_MAX),
            points=_points(data.get("points")),
            message=clean_label(data.get("message"), PLEDGE_MESSAGE_MAX),
            created_at=parse_datetime(data.get("created_at")) or datetime.now(timezone.utc),
            id=data.get("id") or generate_id(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "points": self.points,
            "message": self.message,
            "created_at": format_datetime(self.created_at),
            "id": self.id,
        }


@dataclass
class Wish:
    """Something a child is saving towards (#932).

    Lifecycle: ``pending`` (added by the child, waiting for a parent) →
    ``active`` (approved; the child can move points in and relatives can
    pledge) → ``redeem_requested`` (funded, a reward claim is waiting) →
    ``redeemed``. A parent can ``decline`` it instead, with a reason the child
    sees. ``saved`` are the child's own points moved in — already taken out of
    ``Child.points``, exactly like a savings-jar allocation — and are the only
    part a child can take back out.
    """

    child_id: str
    name: str
    target: int
    status: str = "pending"
    suggested_target: int = 0
    link: str = ""
    image_url: str = ""
    saved: int = 0
    # The points-expiry lots ``saved`` came out of (``[{"d": ISO date,
    # "n": points}]``, oldest first), so taking savings back out restores
    # them with their original dates instead of starting their clock again.
    # Empty when expiry is off.
    saved_lots: list[dict[str, Any]] = field(default_factory=list)
    # Penalties that found the balance short while these savings were put by
    # (``[{"tx": transaction id, "name": penalty, "n": points}]``). Settled out
    # of the savings if the child takes them back; never touches the wish itself.
    penalty_holds: list[dict[str, Any]] = field(default_factory=list)
    pledges: list[WishPledge] = field(default_factory=list)
    decline_reason: str = ""
    claim_id: str = ""
    # Parent match: when saved + pledged first reach `match_pct` percent of
    # the target, the parents add `match_points` to the wish, once.
    # `match_paid` is what they added; like a pledge it counts towards the
    # target, never touches a balance and never comes back out. All 0 = none.
    match_pct: int = 0
    match_points: int = 0
    match_paid: int = 0
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    approved_at: datetime | None = None
    declined_at: datetime | None = None
    redeemed_at: datetime | None = None
    id: str = field(default_factory=generate_id)

    @property
    def pledged(self) -> int:
        return sum(p.points for p in self.pledges)

    @property
    def has_match(self) -> bool:
        return self.match_pct > 0 and self.match_points > 0

    @property
    def match_mark(self) -> int:
        """Points the wish must hold for the match to be paid (0 = no match)."""
        return match_mark(self.target, self.match_pct) if self.has_match else 0

    @property
    def match_pending(self) -> bool:
        """A match is promised and has not been paid yet."""
        return self.has_match and self.match_paid <= 0

    @property
    def held(self) -> int:
        """Saved plus pledged: what is measured against the match mark."""
        return self.saved + self.pledged

    @property
    def remaining(self) -> int:
        """Points still needed to reach the target (never negative).

        A promised match is counted as already there: the wish reaches its
        mark on the way to the target, so the child never has to save the
        part the parents are going to add.
        """
        match = self.match_paid or (self.match_points if self.has_match else 0)
        return max(0, self.target - self.saved - self.pledged - match)

    @property
    def funded(self) -> bool:
        return self.target > 0 and self.saved + self.pledged + self.match_paid >= self.target

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Wish:
        status = data.get("status", "pending")
        target = _points(data.get("target"))
        return cls(
            child_id=str(data.get("child_id", "") or ""),
            name=clean_label(data.get("name"), WISH_NAME_MAX),
            target=target,
            status=status if status in WISH_STATUSES else "pending",
            suggested_target=_points(data.get("suggested_target")) or target,
            link=clean_wish_link(data.get("link")),
            image_url=_clean_wish_image(data.get("image_url")),
            saved=_points(data.get("saved")),
            saved_lots=[
                {"d": str(lot.get("d", "")), "n": _points(lot.get("n"))}
                for lot in (data.get("saved_lots") or [])
                if isinstance(lot, dict) and lot.get("d") and _points(lot.get("n")) > 0
            ],
            penalty_holds=[
                {"tx": str(h.get("tx", "")), "name": str(h.get("name", ""))[:120], "n": _points(h.get("n"))}
                for h in (data.get("penalty_holds") or [])
                if isinstance(h, dict) and _points(h.get("n")) > 0
            ],
            pledges=[WishPledge.from_dict(p) for p in data.get("pledges", []) or [] if isinstance(p, dict)],
            decline_reason=clean_label(data.get("decline_reason"), WISH_DECLINE_REASON_MAX),
            claim_id=str(data.get("claim_id", "") or ""),
            match_pct=_clamp_int(data.get("match_pct", 0), 0, MATCH_PCT_MAX),
            match_points=_points(data.get("match_points")),
            match_paid=_points(data.get("match_paid")),
            created_at=parse_datetime(data.get("created_at")) or datetime.now(timezone.utc),
            approved_at=parse_datetime(data.get("approved_at")),
            declined_at=parse_datetime(data.get("declined_at")),
            redeemed_at=parse_datetime(data.get("redeemed_at")),
            id=data.get("id") or generate_id(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "child_id": self.child_id,
            "name": self.name,
            "target": self.target,
            "status": self.status,
            "suggested_target": self.suggested_target,
            "link": self.link,
            "image_url": self.image_url,
            "saved": self.saved,
            **({"saved_lots": [dict(lot) for lot in self.saved_lots]} if self.saved_lots else {}),
            **({"penalty_holds": [dict(h) for h in self.penalty_holds]} if self.penalty_holds else {}),
            "pledges": [p.to_dict() for p in self.pledges],
            "decline_reason": self.decline_reason,
            "claim_id": self.claim_id,
            # Only written when a match is set or was paid.
            **({"match_pct": self.match_pct, "match_points": self.match_points} if self.has_match else {}),
            **({"match_paid": self.match_paid} if self.match_paid else {}),
            "created_at": format_datetime(self.created_at),
            "approved_at": format_datetime(self.approved_at),
            "declined_at": format_datetime(self.declined_at),
            "redeemed_at": format_datetime(self.redeemed_at),
            "id": self.id,
        }
