"""Real-money ledger: what a parent still owes each child, and what was paid.

Off by default (``money_ledger_enabled``). While it is on:

* every allowance payout adds its cash amount to what the child is owed;
* a parent records money handed over ("paid": a date, a method and a note),
  which takes it down;
* a parent can add a manual plus or minus entry to put a mistake right.

Money only: nothing here reads or changes points.

The ledger counts from the moment it is switched on. Payouts recorded before
that (or while it is off) are never read, so nobody suddenly owes for old
payouts. Switching it off hides it and stops payouts adding to it; the stored
figures stay and carry on if it is switched on again.

Amounts are whole minor units (pence, cents) end to end, never float sums.
The family's currency is a free-text symbol with no decimals setting, so two
decimal places are assumed, the same as the allowance payout rounds to.

Stored as ``money_ledger = {"balances": {child_id: minor}, "entries": [...]}``.
The key is absent until the first entry. Entries are append-only and capped;
the balance is kept apart so dropping the oldest entries cannot change it.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from homeassistant.util import dt as dt_util

from .errors import TaskMateError

MONEY_LEDGER_SETTING = "money_ledger_enabled"
MONEY_SECTION = "money_ledger"

ENTRY_PAYOUT = "payout"
ENTRY_PAID = "paid"
ENTRY_ADD = "add"
ENTRY_SUBTRACT = "subtract"
# What a parent can record by hand; "payout" entries come from payouts only.
MONEY_ENTRY_TYPES: tuple[str, ...] = (ENTRY_PAID, ENTRY_ADD, ENTRY_SUBTRACT)
MONEY_METHODS: tuple[str, ...] = ("cash", "bank", "other")

MONEY_NOTE_MAX = 200
MONEY_ENTRIES_KEEP = 1000
# Largest single entry, in minor units (1,000,000.00).
MONEY_MAX_MINOR = 100_000_000
_HUNDRED = Decimal(100)


def to_minor(value: Any) -> int:
    """A money amount as whole minor units: ``"7.50"`` becomes ``750``.

    Goes through ``Decimal(str(...))`` so ``0.1 + 0.2`` style float noise
    never reaches the ledger. Raises ``ValueError`` for anything that is not
    a finite number with at most two decimal places.
    """
    if isinstance(value, bool):
        raise ValueError("not a money amount")
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as err:
        raise ValueError("not a money amount") from err
    if not amount.is_finite():
        raise ValueError("not a money amount")
    minor = amount * _HUNDRED
    if minor != minor.to_integral_value():
        raise ValueError("more than two decimal places")
    return int(minor)


def from_minor(minor: int) -> float:
    """Minor units as a plain number for sensor attributes (1250 is 12.5)."""
    return int(minor) / 100


class MoneyLedgerMixin:
    """Coordinator half of the real-money ledger."""

    def money_ledger_enabled(self) -> bool:
        return self._setting_enabled(MONEY_LEDGER_SETTING)

    # ── Reading (never creates the storage key) ──────────────────────────
    def _money_section(self) -> dict[str, Any]:
        section = self.storage.data.get(MONEY_SECTION)
        return section if isinstance(section, dict) else {}

    def money_owed_minor(self, child_id: str) -> int:
        """What ``child_id`` is owed, in minor units. Below zero: paid ahead."""
        balances = self._money_section().get("balances")
        if not isinstance(balances, dict):
            return 0
        try:
            return int(balances.get(child_id, 0) or 0)
        except (TypeError, ValueError):
            return 0

    def money_entries(self) -> list[dict[str, Any]]:
        """Every kept entry, oldest first."""
        entries = self._money_section().get("entries")
        return [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []

    def _money_currency(self) -> str:
        return str(self.storage.get_setting("allowance_currency", "") or "")

    def money_owed_attrs(self, child_id: str) -> dict[str, Any]:
        """Per-child sensor attributes; empty while the ledger is off."""
        if not self.money_ledger_enabled():
            return {}
        return {"money_owed": from_minor(self.money_owed_minor(child_id)), "money_currency": self._money_currency()}

    def money_owed_summary(self) -> dict[str, Any] | None:
        """Everyone's balance for the Parent Dashboard card; None while off."""
        if not self.money_ledger_enabled():
            return None
        return {
            "currency": self._money_currency(),
            "children": [
                {"child_id": c.id, "child_name": c.name, "owed": from_minor(self.money_owed_minor(c.id))}
                for c in self.storage.get_children()
            ],
        }

    def money_ledger_state(self) -> dict[str, Any] | None:
        """The admin panel's view (amounts in minor units); None while off."""
        if not self.money_ledger_enabled():
            return None
        return {
            "currency": self._money_currency(),
            "balances": {c.id: self.money_owed_minor(c.id) for c in self.storage.get_children()},
            "entries": list(reversed(self.money_entries()))[:100],  # newest first
        }

    # ── Writing ──────────────────────────────────────────────────────────
    def _money_append(
        self,
        child,
        entry_type: str,
        signed_minor: int,
        *,
        day: date,
        method: str = "",
        note: str = "",
        points: int = 0,
    ) -> dict[str, Any]:
        """Add one entry and move the child's balance. Caller saves."""
        from .models import generate_id

        section = self.storage.get_section(MONEY_SECTION, dict)
        balances = section.get("balances")
        if not isinstance(balances, dict):
            balances = section["balances"] = {}
        entries = section.get("entries")
        if not isinstance(entries, list):
            entries = section["entries"] = []

        balance = self.money_owed_minor(child.id) + int(signed_minor)
        balances[child.id] = balance
        entry: dict[str, Any] = {
            "id": generate_id(),
            "child_id": child.id,
            "child_name": child.name,
            "type": entry_type,
            "amount": int(signed_minor),
            "balance": balance,
            "currency": self._money_currency(),
            "date": day.isoformat(),
            "created_at": dt_util.now().isoformat(),
        }
        if method:
            entry["method"] = method
        if note:
            entry["note"] = note
        if points:
            entry["points"] = int(points)
        entries.append(entry)
        if len(entries) > MONEY_ENTRIES_KEEP:
            del entries[:-MONEY_ENTRIES_KEEP]
        return entry

    def money_note_payout(self, child, payout: dict[str, Any]) -> dict[str, Any] | None:
        """An allowance payout was recorded: add its cash to what is owed.

        Does nothing while the ledger is off. The caller saves.
        """
        if not self.money_ledger_enabled():
            return None
        try:
            minor = to_minor(payout.get("amount", 0))
        except ValueError:
            return None
        if minor <= 0:
            return None
        return self._money_append(
            child, ENTRY_PAYOUT, minor, day=dt_util.now().date(), points=int(payout.get("points", 0) or 0)
        )

    async def async_record_money_entry(
        self,
        child_id: str,
        entry_type: str,
        amount: Any,
        *,
        method: str = "",
        note: str = "",
        day: date | None = None,
    ) -> dict[str, Any]:
        """Record money handed over, or a manual plus or minus. Never touches points."""
        if not self.money_ledger_enabled():
            raise TaskMateError("money_ledger_not_enabled")
        child = self.get_child(child_id)
        if child is None:
            raise TaskMateError("child_not_found", child_id=child_id)
        if entry_type not in MONEY_ENTRY_TYPES:
            # The service schema only lets the three types through.
            raise ValueError(f"Unknown money entry type: {entry_type}")
        try:
            minor = to_minor(amount)
        except ValueError as err:
            raise TaskMateError("money_amount_invalid") from err
        if minor < 1 or minor > MONEY_MAX_MINOR:
            raise TaskMateError("money_amount_invalid")
        today = dt_util.now().date()
        day = day or today
        if day > today:
            raise TaskMateError("money_date_future")
        if entry_type == ENTRY_PAID:
            method = method or MONEY_METHODS[0]
            if method not in MONEY_METHODS:
                raise ValueError(f"Unknown payment method: {method}")
        else:
            method = ""
        note = str(note or "").strip()[:MONEY_NOTE_MAX]

        signed = minor if entry_type == ENTRY_ADD else -minor
        entry = self._money_append(child, entry_type, signed, day=day, method=method, note=note)
        await self.storage.async_save()
        await self.async_refresh()
        return entry

    def money_forget_child(self, child_id: str) -> None:
        """A child was deleted: drop their balance. Their entries stay as history."""
        balances = self._money_section().get("balances")
        if isinstance(balances, dict):
            balances.pop(child_id, None)
