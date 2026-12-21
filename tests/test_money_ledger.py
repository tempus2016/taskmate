"""Real-money ledger: what is owed, what was paid, and nothing else changes."""

from __future__ import annotations

import asyncio
import csv
import io
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml
from homeassistant.util import dt as dt_util

from custom_components.taskmate.coord_money import (
    MONEY_ENTRIES_KEEP,
    MONEY_ENTRY_TYPES,
    MONEY_METHODS,
    from_minor,
    to_minor,
)
from custom_components.taskmate.coordinator import TaskMateCoordinator
from custom_components.taskmate.csv_export import BOM, EXPORT_KINDS, build_export
from custom_components.taskmate.models import Child
from custom_components.taskmate.sensor import ChildPointsSensor
from custom_components.taskmate.storage import TaskMateStorage
from custom_components.taskmate.websocket import (
    _CHORE_MANAGER_STATE_KEYS,
    _SUBKEY_SETTINGS,
    _UPDATE_SETTINGS_SCHEMA,
)

COMPONENT = Path(__file__).resolve().parent.parent / "custom_components" / "taskmate"


def run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _coord(*, ledger: bool, tmp_path=None) -> TaskMateCoordinator:
    hass = MagicMock()
    hass.config.language = "en"
    storage = TaskMateStorage(hass, "test_entry")
    storage._store = MagicMock()
    storage._store.async_load = AsyncMock(return_value=None)
    storage._store.async_save = AsyncMock()
    storage._store.async_delay_save = MagicMock()
    run(storage.async_load())
    c = object.__new__(TaskMateCoordinator)
    c.hass = hass
    c.storage = storage
    c.async_refresh = AsyncMock()
    # Points are not this feature's business: the payout's deduction is stubbed
    # so any change to a child's points below would be the ledger's doing.
    c.async_remove_points = AsyncMock()
    storage.add_child(Child(name="Mia", id="k1", points=500))
    storage.add_child(Child(name="Leo", id="k2", points=500))
    storage.set_setting("allowance_enabled", True)
    storage.set_setting("allowance_rate", 10)
    storage.set_setting("allowance_currency", "£")
    if ledger:
        storage.set_setting("money_ledger_enabled", True)
    return c


@pytest.fixture
def on():
    return _coord(ledger=True)


@pytest.fixture
def off():
    return _coord(ledger=False)


# ── amounts ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("value", "minor"),
    [("7.50", 750), ("7.5", 750), (7.5, 750), (6, 600), ("0.01", 1), (0.1, 10), (" 12 ", 1200), (1234.56, 123456)],
)
def test_to_minor_reads_money_exactly(value, minor):
    assert to_minor(value) == minor


@pytest.mark.parametrize("value", ["", "abc", "1.234", 0.001, float("nan"), float("inf"), None, True])
def test_to_minor_refuses_what_is_not_money(value):
    with pytest.raises(ValueError):
        to_minor(value)


def test_from_minor():
    assert from_minor(1250) == 12.5
    assert from_minor(-200) == -2.0
    assert from_minor(0) == 0.0


# ── off = unchanged ──────────────────────────────────────────────────────


def test_off_a_payout_leaves_no_ledger_behind(off):
    entry = run(off.async_record_allowance_payout("k1", 50))
    assert entry["amount"] == 5.0
    assert "money_ledger" not in off.storage.data
    assert len(off.storage.get_allowance_payouts()) == 1


def test_off_nothing_is_published(off):
    assert off.money_owed_attrs("k1") == {}
    assert off.money_owed_summary() is None
    assert off.money_ledger_state() is None
    # Reading never creates the storage key.
    assert "money_ledger" not in off.storage.data


def test_off_an_entry_is_refused_with_the_real_reason(off):
    with pytest.raises(ValueError) as err:
        run(off.async_record_money_entry("k1", "paid", "5.00"))
    assert "switched off" in str(err.value)
    assert "money_ledger" not in off.storage.data


def test_child_points_sensor_gains_attributes_only_while_on(on, off):
    def attrs(coordinator):
        sensor = object.__new__(ChildPointsSensor)
        sensor.coordinator = coordinator
        sensor.child_id = "k1"
        coordinator.child_avatar_image = MagicMock(return_value="")
        return sensor.extra_state_attributes

    plain = attrs(off)
    assert "money_owed" not in plain and "money_currency" not in plain
    run(on.async_record_allowance_payout("k1", 125))
    with_ledger = attrs(on)
    assert with_ledger["money_owed"] == 12.5
    assert with_ledger["money_currency"] == "£"
    assert {k: v for k, v in with_ledger.items() if not k.startswith("money_")} == plain


# ── on ───────────────────────────────────────────────────────────────────


def test_a_payout_adds_to_what_is_owed(on):
    run(on.async_record_allowance_payout("k1", 50))
    run(on.async_record_allowance_payout("k1", 75))
    assert on.money_owed_minor("k1") == 1250
    assert on.money_owed_minor("k2") == 0
    entries = on.money_entries()
    assert [e["type"] for e in entries] == ["payout", "payout"]
    assert [e["amount"] for e in entries] == [500, 750]
    assert [e["balance"] for e in entries] == [500, 1250]
    assert entries[0]["points"] == 50
    assert entries[0]["currency"] == "£"
    assert entries[0]["date"] == dt_util.now().date().isoformat()


def test_a_payout_that_rounds_matches_the_payout_amount(on):
    on.storage.set_setting("allowance_rate", 3)
    payout = run(on.async_record_allowance_payout("k1", 10))
    assert payout["amount"] == 3.33
    assert on.money_owed_minor("k1") == 333


def test_old_payouts_do_not_become_a_debt_when_the_ledger_is_switched_on(off):
    run(off.async_record_allowance_payout("k1", 200))
    run(off.async_record_allowance_payout("k2", 100))
    off.storage.set_setting("money_ledger_enabled", True)
    assert off.money_owed_minor("k1") == 0
    assert off.money_ledger_state() == {"currency": "£", "balances": {"k1": 0, "k2": 0}, "entries": []}
    run(off.async_record_allowance_payout("k1", 10))
    assert off.money_owed_minor("k1") == 100


def test_payouts_while_switched_off_again_are_not_counted_and_the_balance_is_kept(on):
    run(on.async_record_allowance_payout("k1", 50))
    on.storage.set_setting("money_ledger_enabled", False)
    run(on.async_record_allowance_payout("k1", 50))
    assert on.money_owed_summary() is None
    on.storage.set_setting("money_ledger_enabled", True)
    assert on.money_owed_minor("k1") == 500


def test_paid_takes_it_down_with_date_method_and_note(on):
    run(on.async_record_allowance_payout("k2", 60))
    yesterday = dt_util.now().date() - timedelta(days=1)
    entry = run(on.async_record_money_entry("k2", "paid", "6.00", method="bank", note="  half term  ", day=yesterday))
    assert entry["type"] == "paid"
    assert entry["amount"] == -600
    assert entry["balance"] == 0
    assert entry["method"] == "bank"
    assert entry["note"] == "half term"
    assert entry["date"] == yesterday.isoformat()
    assert on.money_owed_minor("k2") == 0


def test_paid_defaults_to_cash_and_today(on):
    entry = run(on.async_record_money_entry("k1", "paid", 2))
    assert entry["method"] == "cash"
    assert entry["date"] == dt_util.now().date().isoformat()
    # Paid ahead: owed goes below zero rather than being refused.
    assert on.money_owed_minor("k1") == -200
    assert on.money_owed_attrs("k1")["money_owed"] == -2.0


def test_manual_plus_and_minus(on):
    plus = run(on.async_record_money_entry("k1", "add", "3.25", method="bank", note="birthday money"))
    minus = run(on.async_record_money_entry("k1", "subtract", "1.05"))
    assert plus["amount"] == 325 and "method" not in plus
    assert minus["amount"] == -105 and minus["balance"] == 220
    assert on.money_owed_minor("k1") == 220


def test_sums_never_drift(on):
    for _ in range(3):
        run(on.async_record_money_entry("k1", "add", 0.1))
    run(on.async_record_money_entry("k1", "add", 0.2))
    assert on.money_owed_minor("k1") == 50
    run(on.async_record_money_entry("k1", "paid", "0.50"))
    assert on.money_owed_minor("k1") == 0
    assert on.money_owed_attrs("k1")["money_owed"] == 0.0


def test_money_entries_never_touch_points(on):
    before = {c.id: c.points for c in on.storage.get_children()}
    transactions = len(on.storage.get_points_transactions())
    run(on.async_record_money_entry("k1", "paid", "5"))
    run(on.async_record_money_entry("k1", "add", "5"))
    run(on.async_record_money_entry("k2", "subtract", "5"))
    assert {c.id: c.points for c in on.storage.get_children()} == before
    assert len(on.storage.get_points_transactions()) == transactions
    on.async_remove_points.assert_not_awaited()


@pytest.mark.parametrize("amount", ["0", "-5", "1.234", "abc", "", 100_000_000])
def test_bad_amounts_are_refused(on, amount):
    with pytest.raises(ValueError):
        run(on.async_record_money_entry("k1", "paid", amount))
    assert on.money_entries() == []


def test_future_date_unknown_child_and_unknown_type_are_refused(on):
    tomorrow = dt_util.now().date() + timedelta(days=1)
    with pytest.raises(ValueError) as err:
        run(on.async_record_money_entry("k1", "paid", "1", day=tomorrow))
    assert "future" in str(err.value)
    with pytest.raises(ValueError):
        run(on.async_record_money_entry("ghost", "paid", "1"))
    with pytest.raises(ValueError):
        run(on.async_record_money_entry("k1", "payout", "1"))
    with pytest.raises(ValueError):
        run(on.async_record_money_entry("k1", "paid", "1", method="cheque"))
    assert on.money_entries() == []


def test_dropping_old_entries_keeps_the_balance(on):
    for _ in range(MONEY_ENTRIES_KEEP + 5):
        on._money_append(on.get_child("k1"), "add", 1, day=dt_util.now().date())
    assert len(on.money_entries()) == MONEY_ENTRIES_KEEP
    assert on.money_owed_minor("k1") == MONEY_ENTRIES_KEEP + 5


def test_state_for_the_panel_and_the_card(on):
    run(on.async_record_allowance_payout("k1", 50))
    run(on.async_record_money_entry("k1", "paid", "2"))
    state = on.money_ledger_state()
    assert state["currency"] == "£"
    assert state["balances"] == {"k1": 300, "k2": 0}
    assert [e["type"] for e in state["entries"]] == ["paid", "payout"]  # newest first
    assert on.money_owed_summary() == {
        "currency": "£",
        "children": [
            {"child_id": "k1", "child_name": "Mia", "owed": 3.0},
            {"child_id": "k2", "child_name": "Leo", "owed": 0.0},
        ],
    }


def test_a_deleted_child_leaves_history_but_no_balance(on):
    run(on.async_record_money_entry("k1", "add", "4"))
    on.money_forget_child("k1")
    assert on.money_owed_minor("k1") == 0
    assert len(on.money_entries()) == 1


def test_damaged_storage_reads_as_empty(on):
    on.storage.data["money_ledger"] = ["not", "a", "dict"]
    assert on.money_owed_minor("k1") == 0
    assert on.money_entries() == []
    on.storage.data["money_ledger"] = {"balances": {"k1": "x"}, "entries": "nope"}
    assert on.money_owed_minor("k1") == 0
    assert on.money_entries() == []


# ── CSV export ───────────────────────────────────────────────────────────


def test_ledger_csv(on):
    run(on.async_record_allowance_payout("k1", 75))
    run(on.async_record_money_entry("k1", "paid", "6.00", method="cash", note="=SUM(A1)"))
    out = build_export(on, "ledger")
    assert out["filename"] == "taskmate-ledger-all.csv"
    assert out["content"].startswith(BOM)
    rows = list(csv.reader(io.StringIO(out["content"][len(BOM) :])))
    today = dt_util.now().date().isoformat()
    assert rows == [
        ["date", "child", "type", "method", "note", "amount", "owed", "currency"],
        [today, "Mia", "payout", "", "", "7.5", "7.5", "£"],
        [today, "Mia", "paid", "cash", "'=SUM(A1)", "-6.0", "1.5", "£"],
    ]
    assert build_export(on, "ledger", child_id="k2")["rows"] == 0


def test_ledger_csv_is_empty_without_a_ledger(off):
    assert build_export(off, "ledger")["rows"] == 0
    assert "ledger" in EXPORT_KINDS


# ── wiring ───────────────────────────────────────────────────────────────


def test_only_admins_get_the_ledger_in_the_panel_state():
    assert "money_ledger" not in _CHORE_MANAGER_STATE_KEYS


def test_the_setting_is_a_plain_switch():
    assert "money_ledger_enabled" in _SUBKEY_SETTINGS
    schema = {str(key): value for key, value in _UPDATE_SETTINGS_SCHEMA.items()}
    assert schema["money_ledger_enabled"] is bool


def test_service_is_described_and_translated():
    services = yaml.safe_load((COMPONENT / "services.yaml").read_text(encoding="utf-8"))
    fields = services["record_money_entry"]["fields"]
    assert set(fields) == {"child_id", "type", "amount", "method", "note", "date"}
    assert tuple(fields["type"]["selector"]["select"]["options"]) == MONEY_ENTRY_TYPES
    assert tuple(fields["method"]["selector"]["select"]["options"]) == MONEY_METHODS


def test_entries_are_admin_only():
    source = (COMPONENT / "__init__.py").read_text(encoding="utf-8")
    assert "_admin(handle_record_money_entry)" in source
    assert "_parent(handle_record_money_entry)" not in source
