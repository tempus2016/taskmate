"""An optional room on a chore, for filtering a dashboard card to one room.

A room is only a label: free text on the chore, stored and published only when
it is set, so a family that never uses rooms sees nothing change.
"""

from __future__ import annotations

import inspect
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import voluptuous as vol
import yaml

import custom_components.taskmate as tm
from custom_components.taskmate import chore_services as cs
from custom_components.taskmate import sensor as sensor_module
from custom_components.taskmate import websocket as ws
from custom_components.taskmate.models import CHORE_ROOM_MAX_LENGTH, Chore

from .test_chore_services import _call as _service_call
from .test_chore_services import _registered
from .test_watch import _make_system

INTEGRATION = Path(__file__).resolve().parent.parent / "custom_components" / "taskmate"
TOO_LONG = "x" * (CHORE_ROOM_MAX_LENGTH + 1)


def _connection():
    return MagicMock(user=SimpleNamespace(is_admin=True, id="admin"))


async def _call(handler, coord, msg):
    connection = _connection()
    await inspect.unwrap(handler)(MagicMock(), connection, {"id": 1, **msg}, coord)
    return connection


# ── the model ────────────────────────────────────────────────────────────────


def test_a_room_survives_a_round_trip():
    stored = Chore(name="Bins", room="Kitchen").to_dict()
    assert stored["room"] == "Kitchen"
    assert Chore.from_dict(stored).room == "Kitchen"


def test_a_chore_without_a_room_is_stored_as_before():
    assert "room" not in Chore(name="Bins").to_dict()
    assert Chore.from_dict({"name": "Bins"}).room == ""


@pytest.mark.parametrize(
    ("raw", "room"),
    [
        ("  Kitchen ", "Kitchen"),
        ("x" * 60, "x" * CHORE_ROOM_MAX_LENGTH),
        # A cut that lands on a space leaves no space behind.
        ("x" * (CHORE_ROOM_MAX_LENGTH - 1) + " yz", "x" * (CHORE_ROOM_MAX_LENGTH - 1)),
        ("   ", ""),
        (None, ""),
        (0, ""),
        (12, "12"),
        ([], ""),
        ({}, ""),
    ],
)
def test_from_dict_tidies_whatever_it_finds(raw, room):
    assert Chore.from_dict({"name": "Bins", "room": raw}).room == room


# ── the chores sensor ────────────────────────────────────────────────────────


async def test_the_sensor_carries_a_room_only_when_set():
    coord, storage = await _make_system()
    await coord.async_add_chore("Bins", room="Kitchen")
    await coord.async_add_chore("Bed")
    records = {
        r["name"]: r
        for r in sensor_module._build_chores_list(coord, {"chores": storage.get_chores(), "hass": coord.hass})
    }
    assert records["Bins"]["room"] == "Kitchen"
    assert "room" not in records["Bed"]


# ── the coordinator ──────────────────────────────────────────────────────────


async def test_add_and_update_tidy_the_room():
    coord, storage = await _make_system()
    chore = await coord.async_add_chore("Bins", room="  Kitchen ")
    assert storage.get_chore(chore.id).room == "Kitchen"
    edited = storage.get_chore(chore.id)
    edited.room = " Bathroom" + " " * 50
    await coord.async_update_chore(edited)
    assert storage.get_chore(chore.id).room == "Bathroom"


async def test_bulk_add_gives_every_chore_the_room():
    coord, storage = await _make_system()
    await coord.async_add_chores_bulk(["Sink", "Mirror"], room=" Bathroom ")
    assert [c.room for c in storage.get_chores()] == ["Bathroom", "Bathroom"]


async def test_bulk_edit_sets_and_clears_the_room_only():
    coord, storage = await _make_system()
    one = await coord.async_add_chore("Sink", points=3, time_category="morning")
    two = await coord.async_add_chore("Mirror", points=8, room="Hall")
    before = {c.id: c.to_dict() for c in storage.get_chores()}
    ids = [one.id, two.id]

    assert await coord.async_bulk_edit_chores(ids, {"room": "Bathroom"}) == {"count": 2, "skipped": []}
    for cid in ids:
        assert storage.get_chore(cid).to_dict() == {**before[cid], "room": "Bathroom"}

    await coord.async_bulk_edit_chores(ids, {"room": ""})
    for cid in ids:
        assert storage.get_chore(cid).to_dict() == {k: v for k, v in before[cid].items() if k != "room"}


async def test_a_clone_keeps_the_room():
    coord, storage = await _make_system()
    chore = await coord.async_add_chore("Sink", room="Bathroom")
    await coord.async_clone_chore(chore.id)
    assert [c.room for c in storage.get_chores()] == ["Bathroom", "Bathroom"]


# ── WebSocket ────────────────────────────────────────────────────────────────


async def test_add_update_and_clear_over_websocket():
    coord, storage = await _make_system()
    await _call(ws._ws_add_chore, coord, {"name": "Sink", "room": "Bathroom"})
    chore = storage.get_chores()[0]
    assert chore.room == "Bathroom"
    await _call(ws._ws_update_chore, coord, {"chore_id": chore.id, "room": "Kitchen"})
    assert storage.get_chore(chore.id).room == "Kitchen"
    # An edit that doesn't mention the room leaves it alone.
    await _call(ws._ws_update_chore, coord, {"chore_id": chore.id, "points": 4})
    assert storage.get_chore(chore.id).room == "Kitchen"
    await _call(ws._ws_update_chore, coord, {"chore_id": chore.id, "room": ""})
    assert "room" not in storage.get_chore(chore.id).to_dict()


async def test_bulk_add_over_websocket_passes_the_room_on():
    coord, storage = await _make_system()
    await _call(ws._ws_add_chores_bulk, coord, {"chore_names": ["Sink", "Mirror"], "room": "Bathroom"})
    assert {c.room for c in storage.get_chores()} == {"Bathroom"}


@pytest.mark.parametrize(
    "schema",
    [
        vol.Schema(ws._chore_payload_schema(require_name=False)),
        ws._BULK_EDIT_CHANGES_SCHEMA,
    ],
)
def test_websocket_schemas_take_a_room_and_refuse_a_long_one(schema):
    assert schema({"room": ""}) == {"room": ""}
    assert schema({"room": "y" * CHORE_ROOM_MAX_LENGTH})["room"] == "y" * CHORE_ROOM_MAX_LENGTH
    for bad in (TOO_LONG, 5, None):
        with pytest.raises(vol.Invalid):
            schema({"room": bad})


# ── services ─────────────────────────────────────────────────────────────────


async def test_add_chore_service_passes_the_room_on(monkeypatch):
    coordinator = MagicMock()
    coordinator.storage.get_children = MagicMock(return_value=[])
    coordinator.async_add_chore = AsyncMock(return_value=Chore(name="x"))
    coordinator.async_record_audit = AsyncMock()
    monkeypatch.setattr(tm, "_get_coordinator", lambda hass: coordinator)
    monkeypatch.setattr(tm, "cv", MagicMock(string=str))
    handler, schema = (await _registered())["add_chore"]
    await handler(_service_call("add_chore", {"name": "Sink", "room": "Bathroom"}))
    assert coordinator.async_add_chore.await_args.kwargs["room"] == "Bathroom"
    rule = next(v for k, v in schema.schema.items() if str(getattr(k, "schema", k)) == "room")
    assert rule(" Bathroom ") == "Bathroom"
    with pytest.raises(vol.Invalid):
        rule(TOO_LONG)


async def test_update_chore_service_sets_and_clears_the_room():
    schema = vol.Schema(cs.UPDATE_FIELDS)
    assert "room" not in {str(k) for k in cs.SCHEDULE_FIELDS}
    coord, storage = await _make_system()
    chore = await coord.async_add_chore("Sink")
    await cs.async_update_chore_from_call(coord, schema({"chore_id": chore.id, "room": " Bathroom "}))
    assert storage.get_chore(chore.id).room == "Bathroom"
    await cs.async_update_chore_from_call(coord, schema({"chore_id": chore.id, "room": ""}))
    assert storage.get_chore(chore.id).room == ""
    with pytest.raises(vol.Invalid):
        schema({"chore_id": chore.id, "room": TOO_LONG})


@pytest.mark.parametrize("service", ["add_chore", "update_chore"])
def test_the_services_declare_room_everywhere(service):
    fields = yaml.safe_load((INTEGRATION / "services.yaml").read_text(encoding="utf-8"))[service]["fields"]
    assert fields["room"]["selector"] == {"text": None}
    for path in [INTEGRATION / "strings.json", *sorted((INTEGRATION / "translations").glob("*.json"))]:
        entry = json.loads(path.read_text(encoding="utf-8"))["services"][service]["fields"]["room"]
        assert entry["name"] and entry["description"], path.name
