"""CSV export of points history, chore completions, allowance payouts and the money ledger.

One place builds the files, for the admin panel's **Export data** box
(the browser downloads what the WebSocket command returns) and for the
``taskmate.export_csv`` service (which writes the same text to a file and
returns its path, for automations).

Nothing here changes stored data, and nothing runs unless somebody asks for
an export.

The files are meant to be opened in a spreadsheet, so:

* the text starts with a byte-order mark, which is what makes Excel read it
  as UTF-8;
* dates are ISO (``2026-11-03T16:02``), in Home Assistant's local time;
* a text cell that starts with ``=``, ``+``, ``-`` or ``@`` gets a leading
  apostrophe, so a chore called ``=HYPERLINK(...)`` is shown as text and not
  run as a formula. Number columns are written as numbers and left alone.

Column names and the ``type`` / ``status`` values are fixed English words so
a file reads the same whoever exports it.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .errors import TaskMateError
from .models import parse_datetime
from .mystery_box import claim_reward_name

SERVICE_EXPORT_CSV = "export_csv"

EXPORT_TRANSACTIONS = "transactions"
EXPORT_COMPLETIONS = "completions"
EXPORT_PAYOUTS = "payouts"
EXPORT_LEDGER = "ledger"
EXPORT_KINDS: tuple[str, ...] = (EXPORT_TRANSACTIONS, EXPORT_COMPLETIONS, EXPORT_PAYOUTS, EXPORT_LEDGER)

# Folder inside the Home Assistant config folder the service writes to. Not
# under ``www``: that folder is served without a login.
EXPORTS_DIR = "taskmate_exports"

BOM = "\ufeff"

# A cell starting with one of these is treated as a formula by Excel,
# LibreOffice and Google Sheets. Tab and carriage return are on the list
# because a spreadsheet strips them and then sees what follows.
_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")

_HEADERS: dict[str, tuple[str, ...]] = {
    EXPORT_TRANSACTIONS: ("date", "child", "type", "item", "points"),
    EXPORT_COMPLETIONS: ("date", "child", "chore", "status", "approved_at", "points", "note"),
    EXPORT_PAYOUTS: ("date", "child", "points", "amount", "currency"),
    EXPORT_LEDGER: ("date", "child", "type", "method", "note", "amount", "owed", "currency"),
}


# Where a spreadsheet set to another separator would start a new cell: opening
# the file with ";" or tabs splits the text there, whatever the quotes say.
_INNER_FORMULA = re.compile(r"([;|\t\r\n][\s\"']*)(?=[=+\-@])")


def escape_cell(value: Any) -> Any:
    """Make one cell safe to open in a spreadsheet.

    Numbers pass through so ``-30`` stays a number. Text that would be read
    as a formula gets a leading apostrophe.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return value
    text = _INNER_FORMULA.sub(r"\1'", str(value))
    if text.startswith(_FORMULA_STARTS) or text.lstrip().startswith(_FORMULA_STARTS):
        return "'" + text
    return text


def _local(value: datetime | str | None) -> datetime | None:
    """A stored timestamp in Home Assistant's local time, or None."""
    moment = parse_datetime(value) if not isinstance(value, datetime) else value
    if moment is None:
        return None
    try:
        return dt_util.as_local(moment)
    except (TypeError, ValueError):
        return moment


def _iso(moment: datetime | None) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M") if moment else ""


def _in_range(moment: datetime | None, start: date | None, end: date | None) -> bool:
    if moment is None:
        return False
    day = moment.date()
    if start and day < start:
        return False
    return not (end and day > end)


def _transaction_rows(coordinator, names: dict[str, str]) -> list[tuple[datetime | None, str, list]]:
    """Everything that moved points: adjustments, approved chores, bought rewards."""
    storage = coordinator.storage
    rows: list[tuple[datetime | None, str, list]] = []

    for txn in storage.get_points_transactions():
        when = _local(txn.created_at)
        kind = txn.reason_key or ("points_added" if txn.points > 0 else "points_removed")
        rows.append((when, txn.child_id, [_iso(when), names.get(txn.child_id, ""), kind, txn.reason or "", txn.points]))

    chore_names = {chore.id: chore.name for chore in storage.get_chores()}
    for done in storage.get_completions():
        if not done.approved or not done.points_awarded:
            continue
        when = _local(done.approved_at or done.completed_at)
        rows.append(
            (
                when,
                done.child_id,
                [
                    _iso(when),
                    names.get(done.child_id, ""),
                    "chore",
                    chore_names.get(done.chore_id, ""),
                    done.points_awarded,
                ],
            )
        )

    for claim in storage.get_reward_claims():
        if not claim.approved:
            continue
        reward = storage.get_reward(claim.reward_id)
        wish = storage.get_wish(claim.wish_id) if getattr(claim, "wish_id", "") and reward is None else None
        if claim.approved_cost is not None:
            cost = claim.approved_cost
        elif reward is not None:
            cost = reward.cost
        elif wish is not None:
            cost = wish.target
        else:
            cost = 0
        name = reward.name if reward is not None else (wish.name if wish is not None else "")
        # A mystery box: name the prize that was won.
        name = claim_reward_name(name, claim)
        when = _local(claim.approved_at or claim.claimed_at)
        rows.append(
            (
                when,
                claim.child_id,
                [_iso(when), names.get(claim.child_id, ""), "wish" if wish is not None else "reward", name, -int(cost)],
            )
        )
    return rows


def _completion_rows(coordinator, names: dict[str, str]) -> list[tuple[datetime | None, str, list]]:
    storage = coordinator.storage
    chore_names = {chore.id: chore.name for chore in storage.get_chores()}
    rows: list[tuple[datetime | None, str, list]] = []
    for done in storage.get_completions():
        when = _local(done.completed_at)
        rows.append(
            (
                when,
                done.child_id,
                [
                    _iso(when),
                    names.get(done.child_id, ""),
                    chore_names.get(done.chore_id, ""),
                    "approved" if done.approved else "pending",
                    _iso(_local(done.approved_at)) if done.approved else "",
                    done.points_awarded if done.approved else "",
                    done.note or "",
                ],
            )
        )
    return rows


def _payout_rows(coordinator, names: dict[str, str]) -> list[tuple[datetime | None, str, list]]:
    rows: list[tuple[datetime | None, str, list]] = []
    for entry in coordinator.storage.get_allowance_payouts():
        child_id = str(entry.get("child_id", "") or "")
        when = _local(entry.get("date"))
        rows.append(
            (
                when,
                child_id,
                [
                    _iso(when),
                    names.get(child_id) or str(entry.get("child_name", "") or ""),
                    entry.get("points", 0),
                    entry.get("amount", 0),
                    str(entry.get("currency", "") or ""),
                ],
            )
        )
    return rows


def _ledger_rows(coordinator, names: dict[str, str]) -> list[tuple[datetime | None, str, list]]:
    """The real-money ledger. ``owed`` is what was owed once the entry was recorded.

    Amounts are stored as whole pence or cents; the file shows them as
    ``7.50``, built with Decimal so no float arithmetic touches them.
    """
    rows: list[tuple[datetime | None, str, list]] = []
    for entry in coordinator.money_entries():
        child_id = str(entry.get("child_id", "") or "")
        # The day it happened, which a parent may have set to an earlier day.
        when = _local_day(entry.get("date")) or _local(entry.get("created_at"))
        rows.append(
            (
                when,
                child_id,
                [
                    when.strftime("%Y-%m-%d") if when else "",
                    names.get(child_id) or str(entry.get("child_name", "") or ""),
                    str(entry.get("type", "") or ""),
                    str(entry.get("method", "") or ""),
                    str(entry.get("note", "") or ""),
                    _money(entry.get("amount")),
                    _money(entry.get("balance")),
                    str(entry.get("currency", "") or ""),
                ],
            )
        )
    return rows


def _local_day(value: Any) -> datetime | None:
    """A stored ``YYYY-MM-DD`` as the start of that day in local time."""
    try:
        return dt_util.start_of_local_day(date.fromisoformat(str(value)))
    except (TypeError, ValueError):
        return None


def _money(minor: Any) -> float:
    """Whole minor units as a spreadsheet number: 750 becomes 7.5."""
    try:
        return float(Decimal(int(minor or 0)) / Decimal(100))
    except (TypeError, ValueError):
        return 0.0


_BUILDERS = {
    EXPORT_TRANSACTIONS: _transaction_rows,
    EXPORT_COMPLETIONS: _completion_rows,
    EXPORT_PAYOUTS: _payout_rows,
    EXPORT_LEDGER: _ledger_rows,
}


def _filename(kind: str, start: date | None, end: date | None) -> str:
    if start is None and end is None:
        span = "all"
    else:
        span = f"{start.isoformat() if start else 'start'}_to_{end.isoformat() if end else 'now'}"
    return f"taskmate-{kind}-{span}.csv"


def build_export(
    coordinator,
    kind: str,
    *,
    start: date | None = None,
    end: date | None = None,
    child_id: str = "",
) -> dict[str, Any]:
    """Build one CSV file.

    ``start`` and ``end`` are local days, both included; leave either out for
    no limit on that side. ``child_id`` keeps one child's rows; empty means
    everyone. Returns ``{"filename", "content", "rows"}`` where ``content``
    starts with the byte-order mark.
    """
    if kind not in _BUILDERS:
        raise ValueError(f"Unknown export kind: {kind}")
    if start and end and start > end:
        raise TaskMateError("export_range_invalid")
    child_id = child_id or ""
    if child_id and coordinator.storage.get_child(child_id) is None:
        raise TaskMateError("child_not_found", child_id=child_id)

    names = {child.id: child.name for child in coordinator.storage.get_children()}
    rows = [
        (when, cells)
        for when, owner, cells in _BUILDERS[kind](coordinator, names)
        if _in_range(when, start, end) and (not child_id or owner == child_id)
    ]
    rows.sort(key=lambda row: row[0])

    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(_HEADERS[kind])
    for _when, cells in rows:
        writer.writerow([escape_cell(cell) for cell in cells])
    return {"filename": _filename(kind, start, end), "content": BOM + buffer.getvalue(), "rows": len(rows)}


def _write(folder: Path, filename: str, content: str) -> str:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / filename
    # newline="" keeps the CRLF line ends the csv writer already put in.
    path.write_text(content, encoding="utf-8", newline="")
    return str(path)


async def async_write_export(hass: HomeAssistant, export: dict[str, Any]) -> str:
    """Write an export into ``<config>/taskmate_exports`` and return its path.

    A file of the same name (same kind and dates) is replaced.
    """
    folder = Path(hass.config.path(EXPORTS_DIR))
    return await hass.async_add_executor_job(_write, folder, export["filename"], export["content"])


EXPORT_SERVICE_SCHEMA = vol.Schema(
    {
        vol.Required("kind"): vol.In(EXPORT_KINDS),
        vol.Optional("start_date"): cv.date,
        vol.Optional("end_date"): cv.date,
        vol.Optional("child_id"): cv.string,
    }
)


def async_register_export_service(hass: HomeAssistant, *, require_admin, record_audit, get_coordinator) -> None:
    """Register ``taskmate.export_csv`` behind the caller's admin gate.

    The usual admin wrapper drops a handler's return value, and this service
    exists to return one, so the gate and the audit entry are applied here.
    """

    async def handle_export_csv(call: ServiceCall) -> dict[str, Any] | None:
        try:
            await require_admin(call)
        except Exception:
            await record_audit(call, denied=True)
            raise
        coordinator = get_coordinator()
        if not coordinator:
            raise TaskMateError("taskmate_not_initialised")
        export = build_export(
            coordinator,
            call.data["kind"],
            start=call.data.get("start_date"),
            end=call.data.get("end_date"),
            child_id=call.data.get("child_id", "") or "",
        )
        path = await async_write_export(hass, export)
        await record_audit(call)
        return {"path": path, "filename": export["filename"], "rows": export["rows"]}

    hass.services.async_register(
        DOMAIN,
        SERVICE_EXPORT_CSV,
        handle_export_csv,
        schema=EXPORT_SERVICE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
