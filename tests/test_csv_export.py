"""CSV export: points history, chore completions and allowance payouts."""

from __future__ import annotations

import asyncio
import copy
import csv
import io
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml

from custom_components.taskmate import csv_export, websocket, websocket_panel_tools
from custom_components.taskmate.const import DOMAIN
from custom_components.taskmate.coordinator import TaskMateCoordinator
from custom_components.taskmate.csv_export import BOM, build_export, escape_cell
from custom_components.taskmate.models import Child, Chore, ChoreCompletion, PointsTransaction, Reward, RewardClaim
from custom_components.taskmate.storage import TaskMateStorage

ROOT = Path(__file__).resolve().parent.parent
COMPONENT = ROOT / "custom_components" / "taskmate"


def run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _at(day: int, hour: int = 12, minute: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=timezone.utc)


@pytest.fixture
def coord(tmp_path):
    hass = MagicMock()
    hass.config.language = "en"
    hass.config.path = lambda *parts: str(tmp_path.joinpath(*parts))
    hass.async_add_executor_job = AsyncMock(side_effect=lambda fn, *a: fn(*a))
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
    storage.add_child(Child(name="Mia", id="k1"))
    storage.add_child(Child(name="Leo", id="k2"))
    storage.add_chore(Chore(name="Feed the cat", points=5, id="c1"))
    storage.add_chore(Chore(name='=HYPERLINK("http://x","hi")', points=3, id="c2"))
    storage.add_reward(Reward(name="Ice cream", cost=30, id="r1"))

    storage.add_completion(
        ChoreCompletion(
            chore_id="c1",
            child_id="k1",
            completed_at=_at(3, 16, 2),
            approved=True,
            approved_at=_at(3, 16, 2),
            points_awarded=5,
            id="d1",
        )
    )
    storage.add_completion(
        ChoreCompletion(
            chore_id="c2",
            child_id="k2",
            completed_at=_at(5, 9, 30),
            approved=True,
            approved_at=_at(5, 10, 0),
            points_awarded=3,
            note="@mum look, done",
            id="d2",
        )
    )
    storage.add_completion(ChoreCompletion(chore_id="c1", child_id="k2", completed_at=_at(20, 8, 0), id="d3"))
    storage.add_reward_claim(
        RewardClaim(
            reward_id="r1",
            child_id="k2",
            claimed_at=_at(3, 18, 0),
            approved=True,
            approved_at=_at(3, 18, 40),
            approved_cost=30,
            id="rc1",
        )
    )
    storage.add_reward_claim(RewardClaim(reward_id="r1", child_id="k1", claimed_at=_at(4), id="rc2"))
    storage.add_points_transaction(
        PointsTransaction(child_id="k1", points=-4, reason="Penalty: Shouting", created_at=_at(10), id="t1")
    )
    storage.add_points_transaction(
        PointsTransaction(child_id="k2", points=10, reason="+10 for helping", created_at=_at(12), id="t2")
    )
    storage.add_points_transaction(
        PointsTransaction(
            child_id="k1", points=-20, reason="Allowance payout", reason_key="allowance_payout", created_at=_at(15)
        )
    )
    storage.add_allowance_payout(
        {
            "id": "p1",
            "child_id": "k1",
            "child_name": "Mia",
            "points": 20,
            "amount": 2.0,
            "currency": "£",
            "date": _at(15).isoformat(),
        }
    )
    return c


def _rows(export: dict) -> list[list[str]]:
    assert export["content"].startswith(BOM)
    return list(csv.reader(io.StringIO(export["content"][len(BOM) :])))


# ── Cells ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("text", ["=1+1", "+SUM(A1)", "-2+3", "@cmd"])
def test_formula_looking_text_is_escaped(text):
    assert escape_cell(text) == "'" + text


@pytest.mark.parametrize("gap", ["\t", "\r"])
def test_a_formula_after_a_leading_tab_is_escaped_on_both_sides(gap):
    # Split at the tab or not, no cell starts with "=".
    assert escape_cell(gap + "=1") == "'" + gap + "'=1"


def test_numbers_and_plain_text_are_left_alone():
    assert escape_cell(-30) == -30
    assert escape_cell(2.5) == 2.5
    assert escape_cell("Feed the cat") == "Feed the cat"
    assert escape_cell("a=b") == "a=b"
    assert escape_cell(None) == ""


# ── The three files ──────────────────────────────────────────────────────────


def test_transactions_file(coord):
    export = build_export(coord, "transactions")
    rows = _rows(export)
    assert rows[0] == ["date", "child", "type", "item", "points"]
    assert rows[1:] == [
        ["2026-11-03T16:02", "Mia", "chore", "Feed the cat", "5"],
        ["2026-11-03T18:40", "Leo", "reward", "Ice cream", "-30"],
        ["2026-11-05T10:00", "Leo", "chore", '\'=HYPERLINK("http://x","hi")', "3"],
        ["2026-11-10T12:00", "Mia", "points_removed", "Penalty: Shouting", "-4"],
        ["2026-11-12T12:00", "Leo", "points_added", "'+10 for helping", "10"],
        ["2026-11-15T12:00", "Mia", "allowance_payout", "Allowance payout", "-20"],
    ]
    assert export["rows"] == 6
    assert export["filename"] == "taskmate-transactions-all.csv"


def test_pending_work_is_not_in_the_points_history(coord):
    items = [r[3] for r in _rows(build_export(coord, "transactions"))[1:]]
    # The pending completion (d3) and the unapproved claim (rc2) moved no points.
    assert items.count("Feed the cat") == 1
    assert items.count("Ice cream") == 1


def test_completions_file(coord):
    rows = _rows(build_export(coord, "completions"))
    assert rows[0] == ["date", "child", "chore", "status", "approved_at", "points", "note"]
    assert rows[1] == ["2026-11-03T16:02", "Mia", "Feed the cat", "approved", "2026-11-03T16:02", "5", ""]
    assert rows[2][2] == '\'=HYPERLINK("http://x","hi")'
    assert rows[2][6] == "'@mum look, done"
    assert rows[3] == ["2026-11-20T08:00", "Leo", "Feed the cat", "pending", "", "", ""]


def test_payouts_file(coord):
    rows = _rows(build_export(coord, "payouts"))
    assert rows == [["date", "child", "points", "amount", "currency"], ["2026-11-15T12:00", "Mia", "20", "2.0", "£"]]


def test_file_uses_crlf_and_a_bom(coord):
    content = build_export(coord, "payouts")["content"]
    assert content.encode("utf-8").startswith(b"\xef\xbb\xbf")
    assert content.endswith("\r\n")


# ── Filters ──────────────────────────────────────────────────────────────────


def test_date_range_includes_both_ends(coord):
    export = build_export(coord, "transactions", start=date(2026, 11, 5), end=date(2026, 11, 12))
    assert [r[0][:10] for r in _rows(export)[1:]] == ["2026-11-05", "2026-11-10", "2026-11-12"]
    assert export["filename"] == "taskmate-transactions-2026-11-05_to_2026-11-12.csv"


def test_open_ended_range(coord):
    assert build_export(coord, "transactions", start=date(2026, 11, 12))["rows"] == 2
    assert build_export(coord, "transactions", end=date(2026, 11, 3))["rows"] == 2
    assert build_export(coord, "completions", start=date(2026, 12, 1))["rows"] == 0


def test_one_child(coord):
    rows = _rows(build_export(coord, "transactions", child_id="k2"))[1:]
    assert rows and {r[1] for r in rows} == {"Leo"}


def test_range_the_wrong_way_round_is_refused(coord):
    with pytest.raises(ValueError):
        build_export(coord, "transactions", start=date(2026, 11, 30), end=date(2026, 11, 1))


def test_unknown_child_and_kind_are_refused(coord):
    with pytest.raises(ValueError):
        build_export(coord, "transactions", child_id="nobody")
    with pytest.raises(ValueError):
        build_export(coord, "everything")


def test_export_changes_no_stored_data(coord):
    before = copy.deepcopy(coord.storage._data)
    for kind in csv_export.EXPORT_KINDS:
        build_export(coord, kind)
    assert coord.storage._data == before
    coord.storage._store.async_save.assert_not_called()
    coord.async_refresh.assert_not_called()


# ── Panel command ────────────────────────────────────────────────────────────


def _ws_env(coord, admin=True):
    hass = MagicMock()
    hass.data = {DOMAIN: {"entry": coord}}
    conn = MagicMock()
    conn.user = SimpleNamespace(is_admin=admin, id="u1", name="Parent")
    coord.async_record_audit = AsyncMock()
    return hass, conn


def test_panel_command_returns_the_file(coord):
    hass, conn = _ws_env(coord)
    msg = {"id": 1, "type": "taskmate/export/csv", "kind": "payouts", "child_id": "k1"}
    run(websocket_panel_tools.ws_export_csv(hass, conn, msg))
    sent = conn.send_result.call_args.args[1]
    assert sent["rows"] == 1 and sent["filename"].endswith(".csv") and sent["content"].startswith(BOM)
    # Reading data out is not a change, so it stays out of the audit log.
    coord.async_record_audit.assert_not_called()


def test_panel_command_is_admin_only(coord):
    hass, conn = _ws_env(coord, admin=False)
    run(websocket_panel_tools.ws_export_csv(hass, conn, {"id": 1, "type": "taskmate/export/csv", "kind": "payouts"}))
    conn.send_result.assert_not_called()
    conn.send_error.assert_called_once()
    assert conn.send_error.call_args.args[1] == "unauthorized"


def test_panel_command_is_registered_and_not_audited():
    assert websocket_panel_tools.ws_export_csv in websocket_panel_tools.PANEL_TOOL_COMMANDS
    assert websocket_panel_tools.WS_EXPORT_CSV in websocket._AUDIT_EXCLUDE


# ── Service ──────────────────────────────────────────────────────────────────


def _service(coord, *, admin_ok=True):
    hass = coord.hass
    hass.services = MagicMock()
    audit = AsyncMock()

    async def require_admin(call):
        if not admin_ok:
            raise PermissionError("not an admin")

    csv_export.async_register_export_service(
        hass, require_admin=require_admin, record_audit=audit, get_coordinator=lambda: coord
    )
    args, kwargs = hass.services.async_register.call_args
    assert args[:2] == (DOMAIN, "export_csv")
    assert "supports_response" in kwargs
    return args[2], audit


def test_service_writes_the_file_and_returns_its_path(coord, tmp_path):
    handler, audit = _service(coord)
    call = SimpleNamespace(
        data={"kind": "transactions", "start_date": date(2026, 11, 1), "end_date": date(2026, 11, 30)}
    )
    result = run(handler(call))
    path = Path(result["path"])
    assert path == tmp_path / "taskmate_exports" / "taskmate-transactions-2026-11-01_to_2026-11-30.csv"
    assert result["filename"] == path.name and result["rows"] == 6
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and b"\r\r\n" not in raw
    assert (
        raw.decode("utf-8")
        == build_export(coord, "transactions", start=date(2026, 11, 1), end=date(2026, 11, 30))["content"]
    )
    audit.assert_awaited_once_with(call)


def test_service_refuses_a_non_admin_and_writes_nothing(coord, tmp_path):
    handler, audit = _service(coord, admin_ok=False)
    call = SimpleNamespace(data={"kind": "transactions"})
    with pytest.raises(PermissionError):
        run(handler(call))
    assert not (tmp_path / "taskmate_exports").exists()
    audit.assert_awaited_once_with(call, denied=True)


def test_service_is_described_registered_and_removed():
    services = yaml.safe_load((COMPONENT / "services.yaml").read_text(encoding="utf-8"))
    fields = services["export_csv"]["fields"]
    assert set(fields) == {"kind", "start_date", "end_date", "child_id"}
    assert fields["kind"]["selector"]["select"]["options"] == list(csv_export.EXPORT_KINDS)
    init = (COMPONENT / "__init__.py").read_text(encoding="utf-8")
    assert "async_register_export_service" in init and "services.append(SERVICE_EXPORT_CSV)" in init


def test_exports_folder_is_not_web_served():
    # <config>/www is served without a login; family data must not land there.
    assert "www" not in Path(csv_export.EXPORTS_DIR).parts
