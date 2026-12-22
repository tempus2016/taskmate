"""Bulk add chores (#1392).

The admin panel's bulk add always sent ``depends_on`` and ``icon``, which the
``add_chores_bulk`` schema did not declare, so every call was refused. Its
difficulty, expiry, due time, bonus/penalty and photo inputs were never sent,
and the coordinator dropped the icon it was given. The schema now takes these
keys and the coordinator puts them on every chore it builds.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
import voluptuous as vol

from custom_components.taskmate import websocket as ws
from custom_components.taskmate.const import DOMAIN
from custom_components.taskmate.coordinator import TaskMateCoordinator
from custom_components.taskmate.models import Chore

from .test_completion_eligibility import _make_system, run


def _schema():
    return vol.Schema(ws._ADD_CHORES_BULK_SCHEMA)


def _msg(**extra):
    return {"type": ws.WS_ADD_CHORES_BULK, "chore_names": ["Feed the fish", "Water plants"], **extra}


# ── schema ───────────────────────────────────────────────────────────────────


def test_schema_accepts_an_old_panel_payload():
    # A cached panel still sends both keys; they must not fail the call.
    out = _schema()(_msg(depends_on=[], icon=""))
    assert out["depends_on"] == []
    assert out["icon"] == ""


def test_schema_accepts_the_dialog_fields():
    out = _schema()(
        _msg(
            difficulty="hard",
            expires_on="2027-01-31",
            due_time="08:00",
            early_bonus=2,
            late_penalty=1,
            require_photo=True,
        )
    )
    assert out["difficulty"] == "hard"
    assert out["early_bonus"] == 2


@pytest.mark.parametrize(
    "bad",
    [
        {"difficulty": "impossible"},
        {"early_bonus": -1},
        {"late_penalty": -3},
        {"require_photo": "yes"},
        {"depends_on": "c1"},
    ],
)
def test_schema_still_rejects_bad_values(bad):
    with pytest.raises(vol.Invalid):
        _schema()(_msg(**bad))


# ── coordinator ──────────────────────────────────────────────────────────────


def test_bulk_add_defaults_match_the_model():
    coord, _storage, _mod = _make_system()
    chores = run(coord.async_add_chores_bulk(["Feed the fish", "  ", "Water plants"]))
    assert [c.name for c in chores] == ["Feed the fish", "Water plants"]
    model = Chore(name="x")
    for c in chores:
        assert c.points == 10
        assert c.requires_approval is True
        assert c.time_category == "anytime"
        assert c.daily_limit == 1
        assert c.completion_sound == "coin"
        for f in (
            "icon",
            "depends_on",
            "difficulty",
            "expires_on",
            "due_time",
            "early_bonus",
            "late_penalty",
            "require_photo",
        ):
            assert getattr(c, f) == getattr(model, f), f


def test_bulk_add_puts_every_setting_on_every_chore():
    coord, storage, _mod = _make_system()
    chores = run(
        coord.async_add_chores_bulk(
            ["Feed the fish", "Water plants"],
            icon="mdi:fish",
            depends_on=["c-first"],
            difficulty="hard",
            expires_on="2027-01-31",
            due_time="08:00",
            early_bonus=2,
            late_penalty=1,
            require_photo=True,
        )
    )
    assert len(chores) == 2
    for c in chores:
        stored = storage.get_chore(c.id)
        assert stored.icon == "mdi:fish"
        assert stored.depends_on == ["c-first"]
        assert stored.difficulty == "hard"
        assert stored.expires_on == "2027-01-31"
        assert stored.due_time == "08:00"
        assert stored.early_bonus == 2
        assert stored.late_penalty == 1
        assert stored.require_photo is True


def test_bulk_add_does_not_share_lists_between_chores():
    coord, _storage, _mod = _make_system()
    deps, days, kids = ["c-first"], ["monday"], ["kid1"]
    a, b = run(
        coord.async_add_chores_bulk(["Feed the fish", "Water plants"], depends_on=deps, due_days=days, assigned_to=kids)
    )
    a.depends_on.append("other")
    a.due_days.append("tuesday")
    a.assigned_to.append("kid2")
    assert b.depends_on == ["c-first"]
    assert b.due_days == ["monday"]
    assert b.assigned_to == ["kid1"]
    assert deps == ["c-first"]


# ── websocket handler ────────────────────────────────────────────────────────


def _connection():
    connection = MagicMock()
    connection.user.is_admin = True
    return connection


def _hass_with(coordinator):
    hass = MagicMock()
    hass.data = {DOMAIN: {"entry1": coordinator}}
    return hass


@pytest.mark.asyncio
async def test_ws_passes_the_dialog_fields_through():
    coordinator = MagicMock(spec=TaskMateCoordinator)
    coordinator.async_add_chores_bulk = AsyncMock(return_value=[Chore(name="a", id="1"), Chore(name="b", id="2")])
    connection = _connection()
    msg = {
        "id": 1,
        **_msg(
            difficulty="hard",
            expires_on="2027-01-31",
            due_time="08:00",
            early_bonus=2,
            late_penalty=1,
            require_photo=True,
            depends_on=["c-first"],
            icon="mdi:fish",
        ),
    }
    await ws._ws_add_chores_bulk(_hass_with(coordinator), connection, msg)
    kw = coordinator.async_add_chores_bulk.call_args.kwargs
    assert kw["difficulty"] == "hard"
    assert kw["expires_on"] == "2027-01-31"
    assert kw["due_time"] == "08:00"
    assert kw["early_bonus"] == 2
    assert kw["late_penalty"] == 1
    assert kw["require_photo"] is True
    assert kw["depends_on"] == ["c-first"]
    assert kw["icon"] == "mdi:fish"
    connection.send_result.assert_called_once_with(1, {"created": ["1", "2"], "count": 2})


@pytest.mark.asyncio
async def test_ws_uses_model_defaults_when_keys_are_absent():
    coordinator = MagicMock(spec=TaskMateCoordinator)
    coordinator.async_add_chores_bulk = AsyncMock(return_value=[])
    await ws._ws_add_chores_bulk(_hass_with(coordinator), _connection(), {"id": 1, **_msg()})
    kw = coordinator.async_add_chores_bulk.call_args.kwargs
    model = Chore(name="x")
    for f in (
        "icon",
        "depends_on",
        "difficulty",
        "expires_on",
        "due_time",
        "early_bonus",
        "late_penalty",
        "require_photo",
    ):
        assert kw[f] == getattr(model, f), f
