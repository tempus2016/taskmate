"""Button platform for TaskMate integration."""

from __future__ import annotations

import logging

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import TaskMateCoordinator, button_keys, chore_has_button
from .entity import taskmate_device_info
from .entity_actions import async_run_child_action
from .entity_names import TranslatedNameMixin
from .models import Child, Chore, Reward

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up TaskMate buttons."""
    coordinator: TaskMateCoordinator = hass.data[DOMAIN][entry.entry_id]

    entities: list[ButtonEntity] = []

    # Add complete chore buttons for each child/chore combination
    children = coordinator.data.get("children", [])
    chores = coordinator.data.get("chores", [])
    rewards = coordinator.data.get("rewards", [])

    for child in children:
        # Chore completion buttons
        entities.extend(
            CompleteChoreButton(coordinator, entry, child, chore)
            for chore in chores
            if chore_has_button(chore, child.id)
        )

        # Reward claim buttons
        entities.extend(ClaimRewardButton(coordinator, entry, child, reward) for reward in rewards)

    # Track which entity combos already exist
    tracked_combos: set[str] = button_keys(children, chores, rewards)

    async_add_entities(entities)

    # Set up listener to add buttons for new children/chores/rewards, and drop
    # those whose chore/reward was deleted or child unassigned (#960).
    @callback
    def async_update_entities() -> None:
        """Keep button entities in step with children, chores and rewards."""
        new_entities: list[ButtonEntity] = []
        current_children = coordinator.data.get("children", [])
        current_chores = coordinator.data.get("chores", [])
        current_rewards = coordinator.data.get("rewards", [])

        for child in current_children:
            for chore in current_chores:
                if chore_has_button(chore, child.id):
                    key = f"{child.id}_{chore.id}_complete"
                    if key not in tracked_combos:
                        new_entities.append(CompleteChoreButton(coordinator, entry, child, chore))
                        tracked_combos.add(key)
            for reward in current_rewards:
                key = f"{child.id}_{reward.id}_claim"
                if key not in tracked_combos:
                    new_entities.append(ClaimRewardButton(coordinator, entry, child, reward))
                    tracked_combos.add(key)

        # Forget stale keys too, so re-assigning a child brings the button back.
        stale = tracked_combos - button_keys(current_children, current_chores, current_rewards)
        if stale:
            tracked_combos.difference_update(stale)
            coordinator.remove_button_entities(stale)

        if new_entities:
            async_add_entities(new_entities)

    coordinator.async_add_listener(async_update_entities)


class TaskMateBaseButton(TranslatedNameMixin, CoordinatorEntity, ButtonEntity):
    """Base class for TaskMate buttons."""

    def __init__(
        self,
        coordinator: TaskMateCoordinator,
        entry: ConfigEntry,
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator)
        self._entry = entry

    @property
    def device_info(self) -> DeviceInfo:
        """Return device info."""
        return taskmate_device_info(self._entry.entry_id)

    async def _async_as_child(self, action: str, act, what: str) -> None:
        """Do ``act`` for this button's child, if whoever pressed it may."""

        async def _run() -> None:
            try:
                await act()
            except ValueError as err:
                _LOGGER.error("Failed to %s: %s", what, err)

        await async_run_child_action(
            getattr(self, "hass", None),
            self.coordinator,
            getattr(self, "_context", None),
            self.child_id,
            action,
            _run,
        )


class CompleteChoreButton(TaskMateBaseButton):
    """Button to mark a chore as completed."""

    def __init__(
        self,
        coordinator: TaskMateCoordinator,
        entry: ConfigEntry,
        child: Child,
        chore: Chore,
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator, entry)
        self.child_id = child.id
        self.chore_id = chore.id
        self._attr_unique_id = f"{entry.entry_id}_{child.id}_{chore.id}_complete"
        self._set_translated_name("button", "complete_chore", child=child.name, chore=chore.name)

    @property
    def icon(self) -> str:
        """Return the icon."""
        chore = self.coordinator.get_chore(self.chore_id)
        # Chores gained an optional icon in #683, defaulting to "". Fall back on
        # falsiness, not on the attribute being absent — otherwise every chore
        # without a picture gets a blank button icon.
        return (getattr(chore, "icon", "") or "mdi:check-circle") if chore else "mdi:check-circle"

    @property
    def extra_state_attributes(self) -> dict:
        """Return additional attributes."""
        child = self.coordinator.get_child(self.child_id)
        chore = self.coordinator.get_chore(self.chore_id)

        if not child or not chore:
            return {}

        return {
            "child_id": child.id,
            "child_name": child.name,
            "chore_id": chore.id,
            "chore_name": chore.name,
            "points": chore.points,
            "requires_approval": chore.requires_approval,
        }

    async def async_press(self) -> None:
        """Handle the button press."""
        await self._async_as_child(
            "button.complete_chore",
            lambda: self.coordinator.async_complete_chore(self.chore_id, self.child_id),
            "complete chore",
        )


class ClaimRewardButton(TaskMateBaseButton):
    """Button to claim a reward."""

    def __init__(
        self,
        coordinator: TaskMateCoordinator,
        entry: ConfigEntry,
        child: Child,
        reward: Reward,
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator, entry)
        self.child_id = child.id
        self.reward_id = reward.id
        self._attr_unique_id = f"{entry.entry_id}_{child.id}_{reward.id}_claim"
        self._set_translated_name("button", "claim_reward", child=child.name, reward=reward.name)

    @property
    def icon(self) -> str:
        """Return the icon."""
        reward = self.coordinator.get_reward(self.reward_id)
        return reward.icon if reward else "mdi:gift"

    def _get_committed_points(self, child_id: str) -> int:
        """Calculate points committed by pending reward claims for a child.

        Pool-mode pending claims are skipped because their cost was already
        deducted from child.points at allocation time.
        """
        committed = 0
        for c in self.coordinator.storage.get_pending_reward_claims():
            if c.child_id == child_id and not self.coordinator.is_pool_mode_claim(c):
                reward = self.coordinator.get_reward(c.reward_id)
                if reward:
                    committed += reward.cost
        return committed

    @property
    def available(self) -> bool:
        """Offer the button exactly when claiming would be allowed.

        Deciding this on the wallet balance alone disagreed with the claim
        itself in both directions: a jackpot or a filled savings jar is not
        paid from the wallet, and a sold-out, expired, time-locked or
        already-claimed reward cannot be claimed however many points a child
        has. One rule, asked the same way by both.
        """
        try:
            self.coordinator.validate_reward_claim(self.reward_id, self.child_id)
        except ValueError:
            return False
        return True

    @property
    def extra_state_attributes(self) -> dict:
        """Return additional attributes."""
        child = self.coordinator.get_child(self.child_id)
        reward = self.coordinator.get_reward(self.reward_id)

        if not child or not reward:
            return {}

        committed = self._get_committed_points(child.id)
        available_points = child.points - committed
        # A jackpot is paid from the shared pool and an ordinary reward may be
        # paid from a filled savings jar, so affordability is not a question
        # about the wallet.
        funding = self.coordinator.reward_claim_funding(reward, child.id)

        return {
            "child_id": child.id,
            "child_name": child.name,
            "reward_id": reward.id,
            "reward_name": reward.name,
            "cost": reward.cost,
            "child_points": child.points,
            "committed_points": committed,
            "available_points": available_points,
            "can_afford": funding >= reward.cost,
            "points_needed": max(0, reward.cost - funding),
        }

    async def async_press(self) -> None:
        """Handle the button press."""
        await self._async_as_child(
            "button.claim_reward",
            lambda: self.coordinator.async_claim_reward(self.reward_id, self.child_id),
            "claim reward",
        )
