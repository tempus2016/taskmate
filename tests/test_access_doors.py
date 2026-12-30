"""The doors besides the services: to-do lists, buttons, bus events, photos, audit."""

from __future__ import annotations

import pathlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.components.todo import TodoItem, TodoItemStatus
from homeassistant.exceptions import Unauthorized

from custom_components.taskmate import entity_actions, photos
from custom_components.taskmate.authz import is_own_event
from custom_components.taskmate.errors import TaskMateError
from custom_components.taskmate.models import Child, Chore, ChoreCompletion
from custom_components.taskmate.todo import TaskMateChildTodoList

from .conftest import dt_util_mock
from .test_inspections import _system, run

COMPONENT = pathlib.Path(__file__).resolve().parent.parent / "custom_components" / "taskmate"
PHOTO = "/api/taskmate/photo/0123456789abcdef0123456789abcdef.jpg"


def _hass(**users):
    hass = MagicMock()
    hass.auth.async_get_user = AsyncMock(side_effect=lambda uid: users.get(uid))
    return hass


def _user(name, admin=False):
    return SimpleNamespace(name=name, is_admin=admin)


async def _todo(coord, child):
    ent = TaskMateChildTodoList(coord, MagicMock(entry_id="e1"), child)
    ent.hass = _hass(kid=_user("Mia"), sib=_user("Leo"), mum=_user("Mum", True))
    coord.async_complete_chore = AsyncMock()
    return ent


def _tick():
    return TodoItem(summary="Dishes", uid="ch1", status=TodoItemStatus.COMPLETED)


def test_todo_tick_without_a_caller_is_only_for_open_children():
    async def go():
        coord = await _system()
        linked = Child(name="Mia", id="c1", linked_user_id="kid")
        free = Child(name="Leo", id="c2")
        coord.storage.add_child(linked)
        coord.storage.add_child(free)
        ent = await _todo(coord, linked)
        with pytest.raises(Unauthorized):
            await ent.async_update_todo_item(_tick())
        coord.async_complete_chore.assert_not_awaited()

        ent = await _todo(coord, free)
        await ent.async_update_todo_item(_tick())
        coord.async_complete_chore.assert_awaited_once()

        coord.storage.set_setting("require_linked_child", True)
        ent = await _todo(coord, free)
        with pytest.raises(Unauthorized):
            await ent.async_update_todo_item(_tick())

    run(go())


def test_todo_context_is_used_once_and_audited():
    async def go():
        coord = await _system()
        child = Child(name="Mia", id="c1", linked_user_id="kid")
        coord.storage.add_child(child)
        ent = await _todo(coord, child)
        ent.async_set_context(SimpleNamespace(user_id="kid"))
        await ent.async_update_todo_item(_tick())
        assert coord.async_complete_chore.await_count == 1
        # The next caller gets nothing from the last one.
        with pytest.raises(Unauthorized):
            await ent.async_update_todo_item(_tick())
        ent.async_set_context(SimpleNamespace(user_id="sib"))
        with pytest.raises(Unauthorized):
            await ent.async_update_todo_item(_tick())
        return [(e["user_name"], e["action"]) for e in coord.storage._data["audit_log"]]

    log = run(go())
    assert log == [("Mia", "todo.complete_chore"), ("Leo", "todo.complete_chore (denied)")]


def test_entity_actions_share_one_brake_that_parents_and_automations_skip():
    async def go():
        coord = await _system()
        coord.storage.add_child(Child(name="Mia", id="c1", linked_user_id="kid"))
        hass = _hass(kid=_user("Mia"), mum=_user("Mum", True))
        act = AsyncMock()

        async def press(uid):
            await entity_actions.async_run_child_action(
                hass, coord, SimpleNamespace(user_id=uid), "c1", "button.complete_chore", act
            )

        for _ in range(120):
            await press("kid")
        with pytest.raises(TaskMateError):
            await press("kid")
        assert act.await_count == 120
        for _ in range(125):
            await press("mum")
            await press(None)
        assert act.await_count == 370

    run(go())


def test_repeated_refusals_become_one_summary_line():
    async def go():
        coord = await _system()
        for i in range(200):
            await coord.async_record_audit("kid", "Mia", "service.gift_points (denied)", f"{i}" + "x" * 5000)
        await coord.async_record_audit("mum", "Mum", "service.gift_points (denied)", "Leo")
        return coord.storage._data["audit_log"]

    log = run(go())
    assert len(log) == 22
    assert log[20]["target"] == "…"
    assert max(len(e["target"]) for e in log) == 120
    assert log[-1]["user_id"] == "mum"


def test_refusals_cannot_push_out_ordinary_entries():
    async def go():
        coord = await _system()
        for i in range(400):
            coord.storage.add_audit_entry({"id": f"r{i}", "ts": "", "user_id": "m", "action": "a", "target": str(i)})
        for i in range(600):
            coord.storage.add_audit_entry(
                {"id": "d", "ts": "", "user_id": "k", "action": "a (denied)", "target": str(i)}
            )
        return coord.storage._data["audit_log"]

    log = run(go())
    assert len(log) == 500
    assert sum(e["id"] != "d" for e in log) == 300


@pytest.mark.parametrize(
    ("event", "own"),
    [
        (SimpleNamespace(data={}), True),
        (SimpleNamespace(origin=SimpleNamespace(value="LOCAL"), context=SimpleNamespace(user_id=None)), True),
        (SimpleNamespace(origin=SimpleNamespace(value="REMOTE"), context=SimpleNamespace(user_id=None)), False),
        (SimpleNamespace(origin=SimpleNamespace(value="LOCAL"), context=SimpleNamespace(user_id="kid")), False),
    ],
)
def test_only_taskmates_own_bus_events_count(event, own):
    assert is_own_event(event) is own


def test_every_bus_listener_checks_whose_event_it_is():
    for name, listeners in (("event", 2), ("coord_house_celebrations", 1), ("outgoing_events", 1)):
        src = (COMPONENT / f"{name}.py").read_text(encoding="utf-8")
        assert src.count("not is_own_event(event)") == listeners, name


def _evidence(coord):
    coord.storage.add_child(Child(name="Mia", id="c1"))
    coord.storage.add_chore(Chore(name="Dishes", id="ch1"))
    coord.storage.add_completion(
        ChoreCompletion(id="x1", chore_id="ch1", child_id="c1", completed_at=dt_util_mock.now(), photo_url=PHOTO)
    )


def test_a_deleted_chores_photo_stays_taken_until_the_chore_is_forgotten(monkeypatch):
    gone = AsyncMock()
    monkeypatch.setattr(photos, "async_delete_photo", gone)

    async def go():
        coord = await _system()
        _evidence(coord)
        await coord.async_remove_chore("ch1")
        assert photos.is_photo_in_use(coord.storage, PHOTO)
        gone.assert_not_awaited()
        coord.storage._data["recently_deleted"][0]["deleted_at"] = "2020-01-01T00:00:00+00:00"
        await coord.async_purge_recently_deleted()
        gone.assert_awaited_once()

    run(go())


@pytest.mark.parametrize("what", ["chore", "child"])
def test_photos_go_with_records_that_cannot_come_back(monkeypatch, what):
    gone = AsyncMock()
    monkeypatch.setattr(photos, "async_delete_photo", gone)

    async def go():
        coord = await _system()
        _evidence(coord)
        if what == "chore":
            await coord.async_remove_chore("ch1", keep_deleted=False)
        else:
            coord._remove_child_entities = MagicMock()
            await coord.async_remove_child("c1")
        assert gone.await_args.args[1] == PHOTO

    run(go())


def test_one_account_uploads_one_photo_at_a_time():
    # aiohttp isn't in the test environment: wiring only, like test_photo_views.
    src = (COMPONENT / "http_photos.py").read_text(encoding="utf-8")
    assert "if self._slots.locked() or user_id in self._uploading:" in src
    assert src.index("self._uploading.add(user_id)") < src.index("async with self._slots:")
    assert "self._uploading.discard(user_id)" in src
