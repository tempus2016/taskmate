"""Binary sensor platform for TaskMate integration."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import TaskMateCoordinator
from .entity import taskmate_device_info
from .entity_names import TranslatedNameMixin


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up TaskMate binary sensors."""
    coordinator: TaskMateCoordinator = hass.data[DOMAIN][entry.entry_id]

    entities: list[BinarySensorEntity] = [
        HasPendingApprovalsBinarySensor(coordinator, entry),
    ]

    async_add_entities(entities)

    # School terms: "School Holiday" exists only while the feature is set up
    # (a holiday entered or a calendar chosen). It is added the moment that
    # happens and taken away again if the parent clears it all out.
    school_added = False
    school_uid = school_holiday_unique_id(entry)

    @callback
    def _sync_school_holiday() -> None:
        nonlocal school_added
        configured = coordinator.school_terms_configured() is True
        if configured and not school_added:
            school_added = True
            async_add_entities([SchoolHolidayBinarySensor(coordinator, entry)])
        elif not configured:
            school_added = False
            registry = er.async_get(hass)
            entity_id = registry.async_get_entity_id("binary_sensor", DOMAIN, school_uid)
            if entity_id:
                registry.async_remove(entity_id)

    _sync_school_holiday()
    entry.async_on_unload(coordinator.async_add_listener(_sync_school_holiday))


def school_holiday_unique_id(entry: ConfigEntry) -> str:
    return f"{entry.entry_id}_school_holiday"


class TaskMateBaseBinarySensor(TranslatedNameMixin, CoordinatorEntity, BinarySensorEntity):
    """Base class for TaskMate binary sensors."""

    def __init__(
        self,
        coordinator: TaskMateCoordinator,
        entry: ConfigEntry,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator)
        self._entry = entry

    @property
    def device_info(self) -> DeviceInfo:
        """Return device info."""
        return taskmate_device_info(self._entry.entry_id)


class HasPendingApprovalsBinarySensor(TaskMateBaseBinarySensor):
    """Binary sensor indicating if there are pending approvals."""

    def __init__(
        self,
        coordinator: TaskMateCoordinator,
        entry: ConfigEntry,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_has_pending_approvals"
        self._set_translated_name("binary_sensor", "has_pending_approvals")

    @property
    def is_on(self) -> bool:
        """Return true if there are pending approvals."""
        pending_completions = self.coordinator.data.get("pending_completions", [])
        pending_rewards = self.coordinator.data.get("pending_reward_claims", [])
        return (
            len(pending_completions) > 0
            or len(pending_rewards) > 0
            or self._pending_swaps() > 0
            or self._pending_wishes() > 0
        )

    def _pending_swaps(self) -> int:
        """Chore swap requests waiting for a parent (#1275)."""
        return sum(1 for r in self.coordinator.storage.get_swap_requests() if r.get("status") == "pending")

    def _pending_wishes(self) -> int:
        """New wishes waiting for a parent's yes or no (#1284)."""
        return sum(1 for w in self.coordinator.storage.get_wishes() if w.status == "pending")

    @property
    def icon(self) -> str:
        """Return the icon."""
        if self.is_on:
            return "mdi:bell-alert"
        return "mdi:bell-check"

    @property
    def extra_state_attributes(self) -> dict:
        """Return additional attributes."""
        pending_completions = self.coordinator.data.get("pending_completions", [])
        pending_rewards = self.coordinator.data.get("pending_reward_claims", [])

        pending_swaps = self._pending_swaps()
        pending_wishes = self._pending_wishes()
        return {
            "pending_chore_completions": len(pending_completions),
            "pending_reward_claims": len(pending_rewards),
            "pending_swap_requests": pending_swaps,
            "pending_wish_requests": pending_wishes,
            "total_pending": len(pending_completions) + len(pending_rewards) + pending_swaps + pending_wishes,
        }


class SchoolHolidayBinarySensor(TaskMateBaseBinarySensor):
    """On while today is a school holiday, for automations.

    Today is Home Assistant's local date. The state follows the coordinator,
    which refreshes just after midnight and whenever the holidays change.
    """

    def __init__(
        self,
        coordinator: TaskMateCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = school_holiday_unique_id(entry)
        self._set_translated_name("binary_sensor", "school_holiday")

    @property
    def is_on(self) -> bool:
        return self.coordinator.is_school_holiday()

    @property
    def icon(self) -> str:
        return "mdi:beach" if self.is_on else "mdi:school"

    @property
    def extra_state_attributes(self) -> dict:
        holiday = self.coordinator.school_holiday_on()
        upcoming = self.coordinator.next_school_holiday()
        return {
            "holiday_name": holiday["name"] if holiday else "",
            "holiday_start": holiday["start"] if holiday else "",
            "holiday_end": holiday["end"] if holiday else "",
            "next_holiday_name": upcoming["name"] if upcoming else "",
            "next_holiday_start": upcoming["start"] if upcoming else "",
            "next_holiday_end": upcoming["end"] if upcoming else "",
        }
