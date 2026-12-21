"""CSV import of chores and rewards.

The admin panel's **Import chores and rewards** box (Settings → Backup &
restore) sends the text of a CSV file here twice: once to check it, which
writes nothing, and once more when the admin presses Import. Both go through
:func:`plan_import`, so what the check shows is what the import does.

The file is somebody else's data and is treated that way:

* it is only ever read as text: nothing in it is run, looked up as an entity
  or used as a field name;
* it is capped in size and in rows before any row is looked at;
* every cell is cleaned, and every value is checked against a fixed range or
  a fixed list of words. A value that cannot be used either falls back to
  the default (the row is reported as *changed*) or drops the row (reported
  as *skipped*), always with the reason;
* a reward's cost is a plain whole number, the same fixed cost every reward
  has;
* an item whose name already exists is skipped, never overwritten.

Items are created through the coordinator's own ``async_add_chore`` and
``async_add_reward``, with one save and one refresh for the whole file.
"""

from __future__ import annotations

import csv
import io
import logging
import re
from typing import Any

_LOGGER = logging.getLogger(__name__)

IMPORT_CHORES = "chores"
IMPORT_REWARDS = "rewards"
IMPORT_KINDS: tuple[str, ...] = (IMPORT_CHORES, IMPORT_REWARDS)

# Limits. A family's whole chore list is a few kilobytes; these only stop a
# runaway or hostile file.
MAX_ROWS = 500
MAX_FILE_KB = 256
MAX_FILE_CHARS = MAX_FILE_KB * 1024
MAX_COLUMNS = 40
MAX_HEADER_LENGTH = 60
MAX_CELL_SHOWN = 80

NAME_MAX_LENGTH = 200
POINTS_MAX = 10000
POINTS_DEFAULT = 10
COST_MAX = 1000000
ICON_MAX_LENGTH = 80

FIELDS: dict[str, tuple[str, ...]] = {
    IMPORT_CHORES: ("name", "points", "who", "how_often", "icon"),
    IMPORT_REWARDS: ("name", "cost"),
}
# A file with no column for one of these cannot be imported.
REQUIRED_FIELDS: dict[str, tuple[str, ...]] = {
    IMPORT_CHORES: ("name",),
    IMPORT_REWARDS: ("name", "cost"),
}

# Column names other apps and spreadsheets use, compared with everything but
# letters and digits removed. Anything else is matched by hand in the panel.
_HEADER_ALIASES: dict[str, dict[str, tuple[str, ...]]] = {
    IMPORT_CHORES: {
        "name": ("name", "chore", "chorename", "task", "taskname", "title", "job", "todo"),
        "points": ("points", "point", "pts", "value", "score", "stars", "reward", "coins"),
        "who": ("who", "assignedto", "assigned", "assignee", "child", "children", "kid", "kids", "person", "owner"),
        "how_often": ("howoften", "frequency", "often", "schedule", "repeat", "repeats", "recurrence", "days", "when"),
        "icon": ("icon",),
    },
    IMPORT_REWARDS: {
        "name": ("name", "reward", "rewardname", "title", "prize", "item"),
        "cost": ("cost", "price", "points", "point", "pts", "value", "coins", "stars"),
    },
}

BOM = "\ufeff"

_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_DAY_ALIASES: dict[str, str] = {}
for _day, _short in zip(
    _DAYS,
    (("mon",), ("tue", "tues"), ("wed", "weds"), ("thu", "thur", "thurs"), ("fri",), ("sat",), ("sun",)),
    strict=True,
):
    for _word in (_day, _day + "s", *_short):
        _DAY_ALIASES[_word] = _day

_EVERYONE_WORDS = frozenset({"everyone", "everybody", "all", "anyone", "any", "*"})

# "How often" words → (schedule_mode, due_days, recurrence).
_DAILY = ("specific_days", [], "weekly")
_HOW_OFTEN_WORDS: dict[str, tuple[str, list[str], str]] = {
    **dict.fromkeys(("daily", "every day", "everyday", "each day", "day", "all days"), _DAILY),
    **dict.fromkeys(
        ("weekdays", "weekday", "week days", "school days", "monday to friday", "mon to fri", "mon fri"),
        ("specific_days", list(_DAYS[:5]), "weekly"),
    ),
    **dict.fromkeys(("weekends", "weekend"), ("specific_days", list(_DAYS[5:]), "weekly")),
    **dict.fromkeys(("weekly", "every week", "each week", "once a week", "week"), ("recurring", [], "weekly")),
    **dict.fromkeys(
        ("every 2 weeks", "every two weeks", "every other week", "fortnightly", "biweekly", "bi weekly"),
        ("recurring", [], "every_2_weeks"),
    ),
    **dict.fromkeys(("monthly", "every month", "each month", "once a month", "month"), ("recurring", [], "monthly")),
    **dict.fromkeys(("every 3 months", "every three months", "quarterly"), ("recurring", [], "every_3_months")),
    **dict.fromkeys(
        ("every 6 months", "every six months", "twice a year", "half yearly"), ("recurring", [], "every_6_months")
    ),
    **dict.fromkeys(("every other day", "every second day"), ("recurring", [], "every_2_days")),
    **dict.fromkeys(("once", "one off", "one time", "one shot", "single", "just once"), ("one_shot", [], "weekly")),
}
_EVERY_N_DAYS = re.compile(r"every (\d{1,3}) days?")
# One or two digits after the separator: "1,000" could be a thousand or one,
# so it is not guessed at.
_NUMBER = re.compile(r"[+-]?\d{1,12}(?:[.,]\d{1,2})?")
_ICON = re.compile(r"mdi:[a-z0-9-]{1,76}")
_WHO_SPLIT = re.compile(r"[,;/&+|]|\band\b", re.IGNORECASE)
_DAY_SPLIT = re.compile(r"[\s,;/&+|]+|\band\b")


# ── Reading the file ─────────────────────────────────────────────────────────


def clean_cell(value: Any) -> str:
    """One cell as plain one-line text: no control characters, no padding."""
    text = "".join(" " if (ord(ch) < 32 or ord(ch) == 127) else ch for ch in str(value or ""))
    return " ".join(text.split())


def _delimiter(line: str) -> str:
    """Comma or semicolon, whichever the header row uses more outside quotes."""
    counts = {",": 0, ";": 0}
    quoted = False
    for ch in line:
        if ch == '"':
            quoted = not quoted
        elif not quoted and ch in counts:
            counts[ch] += 1
    return ";" if counts[";"] > counts[","] else ","


def parse_csv(content: str) -> dict[str, Any]:
    """Split CSV text into a header row and data rows.

    Returns ``{"headers": [...], "rows": [(line_number, [cells]), ...]}`` or
    ``{"problem": code, ...}``. ``line_number`` is the row's number as a
    spreadsheet shows it (the header is row 1). Blank rows are dropped.
    """
    if not isinstance(content, str):
        return {"problem": "unreadable"}
    if len(content) > MAX_FILE_CHARS:
        return {"problem": "too_big", "max": MAX_FILE_KB}
    text = content.lstrip(BOM).replace("\x00", "")
    first = next((line for line in text.splitlines() if line.strip()), "")
    if not first:
        return {"problem": "empty"}
    try:
        table = list(csv.reader(io.StringIO(text, newline=""), delimiter=_delimiter(first)))
    except csv.Error:
        return {"problem": "unreadable"}
    rows = [
        (number, [clean_cell(cell) for cell in cells[:MAX_COLUMNS]])
        for number, cells in enumerate(table, start=1)
        if any(cell.strip() for cell in cells)
    ]
    if len(rows) < 2:
        return {"problem": "empty"}
    headers = [cell[:MAX_HEADER_LENGTH] for cell in rows[0][1]]
    data = rows[1:]
    if len(data) > MAX_ROWS:
        return {"problem": "too_many_rows", "count": len(data), "max": MAX_ROWS}
    return {"headers": headers, "rows": data}


def _header_key(header: str) -> str:
    return "".join(ch for ch in header.casefold() if ch.isalnum())


def guess_mapping(kind: str, headers: list[str]) -> dict[str, int]:
    """Match columns to fields by name. ``-1`` = no column for that field."""
    keys = [_header_key(h) for h in headers]
    mapping: dict[str, int] = {}
    taken: set[int] = set()
    for field in FIELDS[kind]:
        mapping[field] = -1
        for alias in _HEADER_ALIASES[kind][field]:
            index = next((i for i, key in enumerate(keys) if key == alias and i not in taken), -1)
            if index >= 0:
                mapping[field] = index
                taken.add(index)
                break
    return mapping


def clean_mapping(kind: str, mapping: Any, headers: list[str]) -> dict[str, int]:
    """The panel's column choices, reduced to known fields and real columns."""
    if not isinstance(mapping, dict):
        return guess_mapping(kind, headers)
    clean: dict[str, int] = {}
    for field in FIELDS[kind]:
        index = mapping.get(field, -1)
        usable = isinstance(index, int) and not isinstance(index, bool) and 0 <= index < len(headers)
        clean[field] = index if usable else -1
    return clean


# ── Reading one value ────────────────────────────────────────────────────────


def _whole_number(text: str) -> tuple[int | None, bool]:
    """``(number, exact)`` for a cell, or ``(None, False)`` when it isn't one.

    ``exact`` is False when the cell had a fraction that was rounded away.
    """
    compact = text.replace(" ", "")
    if not _NUMBER.fullmatch(compact):
        return None, False
    value = float(compact.replace(",", "."))
    whole = int(value + 0.5) if value >= 0 else -int(-value + 0.5)
    return whole, float(whole) == value


def _shown(text: str) -> str:
    return text[:MAX_CELL_SHOWN]


def read_how_often(text: str) -> tuple[str, list[str], str] | None:
    """``(schedule_mode, due_days, recurrence)`` for a "how often" cell, or None."""
    words = " ".join(text.casefold().replace("_", " ").replace("-", " ").split())
    if not words:
        return _DAILY
    if words in _HOW_OFTEN_WORDS:
        mode, days, recurrence = _HOW_OFTEN_WORDS[words]
        return mode, list(days), recurrence
    match = _EVERY_N_DAYS.fullmatch(words)
    if match:
        every = int(match.group(1))
        if every == 1:
            return _DAILY
        # Same bounds as the chore editor's "every N days".
        from .const import recurrence_interval_days

        recurrence = f"every_{every}_days"
        return ("recurring", [], recurrence) if recurrence_interval_days(recurrence) else None
    tokens = [t.rstrip(".") for t in _DAY_SPLIT.split(words) if t and t.rstrip(".")]
    if tokens and all(t in _DAY_ALIASES for t in tokens):
        named = {_DAY_ALIASES[t] for t in tokens}
        days = [day for day in _DAYS if day in named]
        # All seven days is simply every day.
        return "specific_days", ([] if len(days) == 7 else days), "weekly"
    return None


def _fold(name: str) -> str:
    return (name or "").strip().casefold()


# ── Checking the rows ────────────────────────────────────────────────────────


def _chore_row(cells: dict[str, str], children: dict[str, str], reasons: list[dict]) -> dict[str, Any]:
    """Turn one cleaned chore row into ``async_add_chore`` arguments."""
    item: dict[str, Any] = {"points": POINTS_DEFAULT, "assigned_to": [], "assignment_mode": "everyone", "icon": ""}

    raw_points = cells["points"]
    if raw_points:
        number, exact = _whole_number(raw_points)
        used = POINTS_DEFAULT if number is None else max(0, min(POINTS_MAX, number))
        if number is None or not exact or used != number:
            reasons.append({"code": "points_changed", "value": _shown(raw_points), "used": used})
        item["points"] = used

    raw_who = cells["who"]
    if raw_who and _fold(raw_who) not in _EVERYONE_WORDS:
        # A whole-cell match first, so a name with "and" or "&" in it still works.
        names = [raw_who] if _fold(raw_who) in children else [n.strip() for n in _WHO_SPLIT.split(raw_who)]
        found: list[str] = []
        unknown: list[str] = []
        for name in names:
            if not name or _fold(name) in _EVERYONE_WORDS:
                continue
            child_id = children.get(_fold(name))
            if child_id is None:
                unknown.append(name)
            elif child_id not in found:
                found.append(child_id)
        item["assigned_to"] = found
        if unknown:
            if not found:
                # Nobody the row names lives here: better nobody's chore than
                # every child's.
                item["assignment_mode"] = "unassigned"
            reasons.append({"code": "no_child" if found else "no_child_unassigned", "name": _shown(", ".join(unknown))})

    schedule = read_how_often(cells["how_often"])
    if schedule is None:
        reasons.append({"code": "bad_how_often", "value": _shown(cells["how_often"])})
        schedule = _DAILY
    item["schedule_mode"], item["due_days"], item["recurrence"] = schedule[0], list(schedule[1]), schedule[2]

    raw_icon = cells["icon"].casefold()
    if raw_icon:
        if len(raw_icon) <= ICON_MAX_LENGTH and _ICON.fullmatch(raw_icon):
            item["icon"] = raw_icon
        else:
            reasons.append({"code": "bad_icon"})
    return item


def _reward_row(cells: dict[str, str], reasons: list[dict]) -> dict[str, Any] | None:
    """Turn one cleaned reward row into ``async_add_reward`` arguments, or None to skip it."""
    raw_cost = cells["cost"]
    if not raw_cost:
        reasons.append({"code": "no_cost"})
        return None
    number, exact = _whole_number(raw_cost)
    if number is None or not exact or not 0 <= number <= COST_MAX:
        reasons.append({"code": "bad_cost", "value": _shown(raw_cost), "max": COST_MAX})
        return None
    return {"cost": number}


def plan_import(coordinator, kind: str, content: str, mapping: Any = None) -> dict[str, Any]:
    """Check a file and say what importing it would do. Writes nothing.

    Returns ``kind``, ``headers``, ``mapping``, the counts ``add`` /
    ``changed`` / ``skipped`` and one entry per row in ``rows``::

        {"row": 3, "name": "Wash the car", "status": "changed",
         "cells": {"points": "20", "who": "Sam", ...},
         "reasons": [{"code": "no_child_unassigned", "name": "Sam"}]}

    ``status`` is ``ok``, ``changed`` (imported, with something put right) or
    ``skipped``. A file that cannot be used at all comes back with ``problem``
    set and no rows. ``_items`` holds the arguments for each row to create.
    """
    if kind not in IMPORT_KINDS:
        raise ValueError(f"Unknown import kind: {kind}")
    plan: dict[str, Any] = {
        "kind": kind,
        "headers": [],
        "mapping": dict.fromkeys(FIELDS[kind], -1),
        "rows": [],
        "add": 0,
        "changed": 0,
        "skipped": 0,
        "max_rows": MAX_ROWS,
        "_items": [],
    }
    parsed = parse_csv(content)
    if parsed.get("problem"):
        plan.update(parsed)
        return plan
    headers = parsed["headers"]
    columns = clean_mapping(kind, mapping, headers)
    plan["headers"] = headers
    plan["mapping"] = columns
    for field in REQUIRED_FIELDS[kind]:
        if columns[field] < 0:
            plan["problem"] = f"no_{field}_column"
            return plan

    storage = coordinator.storage
    existing = storage.get_chores() if kind == IMPORT_CHORES else storage.get_rewards()
    have = {_fold(item.name) for item in existing}
    seen: set[str] = set()
    children: dict[str, str] = {}
    if kind == IMPORT_CHORES:
        for child in storage.get_children():
            children.setdefault(_fold(child.name), child.id)

    for number, row in parsed["rows"]:
        cells = {
            field: (row[index] if 0 <= index < len(row) else "") for field, index in columns.items() if field != "name"
        }
        raw_name = row[columns["name"]] if columns["name"] < len(row) else ""
        name = raw_name[:NAME_MAX_LENGTH].strip()
        reasons: list[dict] = []
        item: dict[str, Any] | None = None
        if not name:
            reasons.append({"code": "no_name"})
        elif _fold(name) in have:
            reasons.append({"code": "exists"})
        elif _fold(name) in seen:
            reasons.append({"code": "duplicate"})
        else:
            if len(raw_name) > NAME_MAX_LENGTH:
                reasons.append({"code": "name_cut", "max": NAME_MAX_LENGTH})
            item = _chore_row(cells, children, reasons) if kind == IMPORT_CHORES else _reward_row(cells, reasons)

        shown = {field: _shown(text) for field, text in cells.items()}
        if item is None:
            status = "skipped"
            plan["skipped"] += 1
        else:
            seen.add(_fold(name))
            item["name"] = name
            item["row"] = number
            plan["_items"].append(item)
            status = "changed" if reasons else "ok"
            plan["add"] += 1
            plan["changed"] += 1 if reasons else 0
            # Show the number that will be stored, not what was typed.
            for field in ("points", "cost"):
                if field in item:
                    shown[field] = str(item[field])
        plan["rows"].append({"row": number, "name": _shown(name), "status": status, "cells": shown, "reasons": reasons})
    return plan


def public_plan(plan: dict[str, Any]) -> dict[str, Any]:
    """The plan as sent to the panel (without the create arguments)."""
    return {key: value for key, value in plan.items() if not key.startswith("_")}


async def async_import_csv(coordinator, kind: str, content: str, mapping: Any = None) -> dict[str, Any]:
    """Check the file again and create what passes. One save, one refresh.

    Returns the plan with ``added`` set to how many items now exist because
    of this call. A file with a ``problem`` adds nothing.
    """
    plan = plan_import(coordinator, kind, content, mapping)
    result = public_plan(plan)
    result["added"] = 0
    if plan.get("problem"):
        return result
    try:
        for item in plan["_items"]:
            if kind == IMPORT_CHORES:
                chore = await coordinator.async_add_chore(
                    name=item["name"],
                    points=item["points"],
                    assigned_to=list(item["assigned_to"]),
                    schedule_mode=item["schedule_mode"],
                    due_days=list(item["due_days"]),
                    recurrence=item["recurrence"],
                    assignment_mode=item["assignment_mode"],
                    refresh=False,
                )
                if item["icon"]:
                    chore.icon = item["icon"]
                    await coordinator.async_update_chore(chore, refresh=False)
            else:
                # A fixed cost, like every reward.
                await coordinator.async_add_reward(name=item["name"], cost=item["cost"], refresh=False)
            result["added"] += 1
    finally:
        # Whatever was created is saved and shown, even if a later row failed.
        if result["added"]:
            await coordinator.storage.async_save()
            await coordinator.async_refresh()
    _LOGGER.info("CSV import added %d %s, skipped %d", result["added"], kind, result["skipped"])
    return result
