"""Todo platform — each child's outstanding chores as a native HA to-do list (FEAT-8).

Exposes one TodoListEntity per child, listing the chores they still need to do
today (via the shared get_due_chores_for_child). Checking an item off completes
the chore, so the native HA to-do card and voice assistants can drive TaskMate
without the custom cards.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import TaskMateCoordinator
from .entity import taskmate_device_info
from .entity_actions import async_run_child_action


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    """Set up a to-do list per child, adding new children as they appear."""
    coordinator: TaskMateCoordinator = hass.data[DOMAIN][entry.entry_id]
    tracked: set[str] = set()

    @callback
    def _add_new() -> None:
        new = []
        for child in coordinator.data.get("children", []):
            if child.id not in tracked:
                new.append(TaskMateChildTodoList(coordinator, entry, child))
                tracked.add(child.id)
        if new:
            async_add_entities(new)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class TaskMateChildTodoList(CoordinatorEntity, TodoListEntity):
    """A child's outstanding chores as a to-do list."""

    _attr_supported_features = TodoListEntityFeature.UPDATE_TODO_ITEM

    def __init__(self, coordinator, entry, child) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._child_id = child.id
        self._attr_unique_id = f"{entry.entry_id}_{child.id}_todo"
        self._attr_name = child.name

    @property
    def device_info(self) -> DeviceInfo:
        return taskmate_device_info(self._entry.entry_id)

    @property
    def todo_items(self) -> list[TodoItem]:
        if not self.coordinator.get_child(self._child_id):
            return []
        return [
            TodoItem(summary=chore.name, uid=chore.id, status=TodoItemStatus.NEEDS_ACTION)
            for chore in self.coordinator.get_due_chores_for_child(self._child_id)
            # A timed chore is finished by stopping its timer, not ticked off.
            if getattr(chore, "task_type", "standard") != "timed"
        ]

    @callback
    def async_set_context(self, context: Any) -> None:
        """Remember the context of the service call that is about to update an item.

        Home Assistant sets it immediately before the update, which consumes it
        at once, so one caller's context can never vouch for the next.
        """
        parent = getattr(super(), "async_set_context", None)
        if parent is not None:
            parent(context)
        self._item_context = context

    def _open_to_anyone(self) -> bool:
        """Whether this child may be ticked for by a caller nobody can name."""
        child = self.coordinator.get_child(self._child_id)
        return not getattr(child, "linked_user_id", "") and not self.coordinator.storage.get_require_linked_child()

    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Checking an item off completes the chore for this child."""
        ctx, self._item_context = getattr(self, "_item_context", None), None
        # Assist's own list sentences come straight here without saying who
        # spoke. That is fine for a child anyone may tick for, and only them.
        if ctx is None and not self._open_to_anyone():
            raise Unauthorized()

        async def _complete() -> None:
            if item.status == TodoItemStatus.COMPLETED and item.uid:
                await self.coordinator.async_complete_chore(item.uid, self._child_id)

        await async_run_child_action(
            getattr(self, "hass", None), self.coordinator, ctx, self._child_id, "todo.complete_chore", _complete
        )
