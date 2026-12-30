"""Listed parents may manage chores once an admin allows it (#1324).

Off by default. With "Parents can manage chores" on, a non-admin Home
Assistant user in the parent list may add, edit, reorder and delete chores
from the panel (and the chore services). Everything else stays admin-only,
and the panel's state is cut down to what the Chores page reads.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import voluptuous as vol

from custom_components.taskmate import authz, panel
from custom_components.taskmate import websocket as ws
from custom_components.taskmate import websocket_panel_tools as tools
from custom_components.taskmate import websocket_setup as setup_ws
from custom_components.taskmate.const import DOMAIN
from custom_components.taskmate.storage import TaskMateStorage

PARENT = "parent-uid"
OTHER = "other-uid"


def _storage(on: bool, parents=(PARENT,)) -> TaskMateStorage:
    storage = TaskMateStorage.__new__(TaskMateStorage)
    storage._data = {"settings": {"parents_manage_chores": on, "parent_user_ids": list(parents)}}
    return storage


def _coordinator(on: bool, parents=(PARENT,)):
    coordinator = MagicMock()
    coordinator.storage = _storage(on, parents)
    coordinator.storage.get_chore = MagicMock(return_value=SimpleNamespace(id="ch1", name="Bins"))
    coordinator.async_remove_chore = AsyncMock()
    coordinator.async_record_audit = AsyncMock()
    return coordinator


def _connection(user_id: str, is_admin: bool = False):
    connection = MagicMock()
    connection.user.is_admin = is_admin
    connection.user.id = user_id
    connection.user.name = "Someone"
    return connection


def _refused(connection) -> bool:
    return (
        connection.send_error.called
        and connection.send_error.call_args.args[1] == ws.websocket_api.const.ERR_UNAUTHORIZED
        and not connection.send_result.called
    )


# --- storage ---------------------------------------------------------------


def test_off_by_default():
    storage = TaskMateStorage.__new__(TaskMateStorage)
    storage._data = {"settings": {"parent_user_ids": [PARENT]}}
    assert storage.get_parents_manage_chores() is False
    assert storage.user_manages_chores(PARENT) is False


def test_only_listed_parents_when_on():
    storage = _storage(True)
    assert storage.user_manages_chores(PARENT) is True
    assert storage.user_manages_chores(OTHER) is False
    assert storage.user_manages_chores("") is False
    assert _storage(False).user_manages_chores(PARENT) is False


def test_a_stored_non_bool_does_not_switch_it_on():
    storage = TaskMateStorage.__new__(TaskMateStorage)
    storage._data = {"settings": {"parents_manage_chores": "yes", "parent_user_ids": [PARENT]}}
    assert storage.user_manages_chores(PARENT) is False


def test_settings_schema_takes_the_switch():
    schema = vol.Schema(ws._UPDATE_SETTINGS_SCHEMA, extra=vol.ALLOW_EXTRA)
    schema({"type": ws.WS_UPDATE_SETTINGS, "id": 1, "parents_manage_chores": True})
    with pytest.raises(vol.Invalid):
        schema({"type": ws.WS_UPDATE_SETTINGS, "id": 1, "parents_manage_chores": "on"})
    assert "parents_manage_chores" in ws._SUBKEY_SETTINGS


# --- WebSocket gate --------------------------------------------------------


@pytest.mark.asyncio
async def test_parent_can_delete_a_chore_when_allowed(monkeypatch):
    coordinator = _coordinator(True)
    monkeypatch.setattr(ws, "_get_coordinator", lambda hass: coordinator)
    connection = _connection(PARENT)
    await ws._ws_remove_chore(MagicMock(), connection, {"id": 1, "type": ws.WS_REMOVE_CHORE, "chore_id": "ch1"})
    coordinator.async_remove_chore.assert_awaited_once_with("ch1")
    connection.send_result.assert_called_once()
    # The parent's change is in the audit log under their own user.
    assert coordinator.async_record_audit.await_args.args[0] == PARENT


@pytest.mark.asyncio
@pytest.mark.parametrize(("on", "user"), [(False, PARENT), (True, OTHER)])
async def test_chore_commands_refuse_everyone_else(monkeypatch, on, user):
    coordinator = _coordinator(on)
    monkeypatch.setattr(ws, "_get_coordinator", lambda hass: coordinator)
    connection = _connection(user)
    await ws._ws_remove_chore(MagicMock(), connection, {"id": 1, "type": ws.WS_REMOVE_CHORE, "chore_id": "ch1"})
    coordinator.async_remove_chore.assert_not_awaited()
    assert _refused(connection)


@pytest.mark.asyncio
async def test_other_admin_commands_stay_admin_only(monkeypatch):
    coordinator = _coordinator(True)
    coordinator.async_remove_reward = AsyncMock()
    monkeypatch.setattr(ws, "_get_coordinator", lambda hass: coordinator)
    connection = _connection(PARENT)
    await ws._ws_remove_reward(MagicMock(), connection, {"id": 1, "type": ws.WS_REMOVE_REWARD, "reward_id": "r1"})
    coordinator.async_remove_reward.assert_not_awaited()
    assert _refused(connection)
    connection = _connection(PARENT)
    await ws._ws_update_settings(
        MagicMock(), connection, {"id": 1, "type": ws.WS_UPDATE_SETTINGS, "parent_user_ids": []}
    )
    assert _refused(connection)


def test_every_chore_command_uses_the_chore_gate():
    import inspect

    src = inspect.getsource(ws)
    for const in (
        "WS_ADD_CHORE",
        "WS_UPDATE_CHORE",
        "WS_REMOVE_CHORE",
        "WS_CLONE_CHORE",
        "WS_BULK_CHORE_ACTION",
        "WS_BULK_EDIT_CHORES",
        "WS_ADD_CHORES_BULK",
        "WS_SET_GLOBAL_CHORE_ORDER",
        "WS_SET_CHORE_ORDER",
        "WS_SORT_CHORE_ORDERS",
        "WS_GET_STATE",
    ):
        start = src.index(f'vol.Required("type"): {const}')
        assert src[start : src.index("async def", start)].count("@_chore_manager") == 1, const


@pytest.mark.asyncio
async def test_parent_state_is_the_chores_page_only(monkeypatch):
    coordinator = _coordinator(True)
    monkeypatch.setattr(ws, "_get_coordinator", lambda hass: coordinator)
    full = {k: [k] for k in (*ws._CHORE_MANAGER_STATE_KEYS, "audit_log", "points_transactions", "rewards")}
    full["settings"] = {
        "points_name": "Stars",
        "time_morning_start": "06:00",
        "quality_rating_enabled": True,
        "ics_token": "x",
        "outgoing_events": [{"url": "http://example.test"}],
        "parent_user_ids": ["p1"],
    }
    full["children"] = [
        {"id": "c1", "name": "Mia", "avatar": "mdi:cat", "age_group": "6-8", "points": 40, "notify_service": "notify.x"}
    ]
    monkeypatch.setattr(ws, "_build_state_snapshot", lambda c: dict(full))

    connection = _connection(PARENT)
    await ws._ws_get_state(MagicMock(), connection, {"id": 1, "type": ws.WS_GET_STATE})
    sent = connection.send_result.call_args.args[1]
    assert sent["access"] == "chores"
    assert set(sent) == {*ws._CHORE_MANAGER_STATE_KEYS, "access"}
    # Only what the Chores page and the chore editor read.
    assert sent["settings"] == {"points_name": "Stars", "time_morning_start": "06:00", "quality_rating_enabled": True}
    assert sent["children"] == [{"id": "c1", "name": "Mia", "avatar": "mdi:cat", "age_group": "6-8"}]

    admin = _connection("admin-uid", is_admin=True)
    await ws._ws_get_state(MagicMock(), admin, {"id": 1, "type": ws.WS_GET_STATE})
    sent = admin.send_result.call_args.args[1]
    assert sent["access"] == "admin"
    assert "audit_log" in sent


@pytest.mark.asyncio
async def test_library_adds_chores_but_not_rewards_for_a_parent(monkeypatch):
    coordinator = _coordinator(True)
    coordinator.async_apply_setup_wizard = AsyncMock(return_value={"chores_added": 1})
    monkeypatch.setattr(ws, "_get_coordinator", lambda hass: coordinator)

    connection = _connection(PARENT)
    await setup_ws.ws_library_add(MagicMock(), connection, {"id": 1, "chores": [{"name": "x"}], "rewards": []})
    connection.send_result.assert_called_once()

    connection = _connection(PARENT)
    coordinator.async_apply_setup_wizard.reset_mock()
    await setup_ws.ws_library_add(MagicMock(), connection, {"id": 1, "chores": [], "rewards": [{"name": "y"}]})
    coordinator.async_apply_setup_wizard.assert_not_awaited()
    assert _refused(connection)


@pytest.mark.asyncio
async def test_parent_may_undo_a_chore_delete_only(monkeypatch):
    coordinator = _coordinator(True)
    coordinator.async_restore_deleted = AsyncMock(return_value={"ok": True})
    monkeypatch.setattr(ws, "_get_coordinator", lambda hass: coordinator)

    connection = _connection(PARENT)
    await tools.ws_trash_restore(MagicMock(), connection, {"id": 1, "kind": "chore", "item_id": "ch1"})
    coordinator.async_restore_deleted.assert_awaited_once_with("chore", "ch1")

    connection = _connection(PARENT)
    coordinator.async_restore_deleted.reset_mock()
    await tools.ws_trash_restore(MagicMock(), connection, {"id": 1, "kind": "reward", "item_id": "r1"})
    coordinator.async_restore_deleted.assert_not_awaited()
    assert _refused(connection)


# --- services --------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("on", "user", "is_admin", "allowed"),
    [
        (True, PARENT, False, True),
        (False, PARENT, False, False),
        (True, OTHER, False, False),
        (False, "admin-uid", True, True),
    ],
)
async def test_service_gate(on, user, is_admin, allowed):
    hass = SimpleNamespace(
        auth=SimpleNamespace(async_get_user=AsyncMock(return_value=SimpleNamespace(is_admin=is_admin)))
    )
    context = SimpleNamespace(user_id=user)
    assert await authz.async_context_manages_chores(hass, _coordinator(on), context) is allowed


@pytest.mark.asyncio
async def test_service_gate_trusts_automations():
    hass = SimpleNamespace(auth=SimpleNamespace(async_get_user=AsyncMock()))
    assert await authz.async_context_manages_chores(hass, _coordinator(False), SimpleNamespace(user_id=None)) is True


# --- sidebar panel ---------------------------------------------------------


def test_panel_opens_to_non_admins_only_with_the_switch_and_a_parent():
    assert panel.panel_requires_admin(None) is True
    assert panel.panel_requires_admin(_storage(False)) is True
    assert panel.panel_requires_admin(_storage(True, parents=())) is True
    assert panel.panel_requires_admin(_storage(True)) is False


@pytest.mark.asyncio
async def test_panel_is_registered_again_when_access_changes(monkeypatch):
    calls = []

    async def fake_register(hass, require_admin=True):
        calls.append(require_admin)
        hass.data[DOMAIN][panel.PANEL_REGISTERED] = True
        hass.data[DOMAIN][panel.PANEL_REQUIRE_ADMIN] = require_admin

    removed = []
    monkeypatch.setattr(panel, "async_register_panel", fake_register)
    monkeypatch.setattr(panel, "frontend", SimpleNamespace(async_remove_panel=lambda hass, path: removed.append(path)))
    hass = SimpleNamespace(data={DOMAIN: {panel.PANEL_REGISTERED: True, panel.PANEL_REQUIRE_ADMIN: True}})

    await panel.async_update_panel_access(hass, _storage(True))
    assert calls == [False]
    assert removed == [panel.PANEL_URL_PATH]

    # Nothing changed: no churn.
    await panel.async_update_panel_access(hass, _storage(True))
    assert calls == [False]

    await panel.async_update_panel_access(hass, _storage(False))
    assert calls == [False, True]


# --- panel -----------------------------------------------------------------


def test_panel_has_the_switch_and_the_chores_only_mode():
    import pathlib

    js = (
        pathlib.Path(__file__).resolve().parent.parent / "custom_components" / "taskmate" / "www" / "taskmate-panel.js"
    ).read_text(encoding="utf-8")
    assert 'data-setting="parents_manage_chores"' in js
    assert 'this._state.access === "chores"' in js
    # A refused get_state shows the no-access card, not a retry loop.
    assert 'err.code === "unauthorized"' in js
    assert "panel.no_access_title" in js
