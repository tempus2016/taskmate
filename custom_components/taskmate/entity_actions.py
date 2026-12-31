"""One door for what a child can do through an entity instead of a service.

Pressing a button entity or ticking a to-do item reaches the same coordinator
methods as the ``taskmate.*`` services. This gives those actions the same
linked-child check, the same per-account limit and the same audit line.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from homeassistant.exceptions import Unauthorized

from . import authz, photos
from .errors import TaskMateError

_LOGGER = logging.getLogger(__name__)

# The same numbers as the services (CHILD_SERVICE_RATE_LIMIT).
_MAX_CALLS = 120
_WINDOW_SECONDS = 60


def _brake(coordinator: Any) -> photos.UploadRateLimiter:
    return coordinator.__dict__.setdefault(
        "_entity_action_brake", photos.UploadRateLimiter(_MAX_CALLS, _WINDOW_SECONDS)
    )


async def _async_record(hass, coordinator, context, child_id: str, action: str) -> None:
    """Write the audit line. Best-effort: it never blocks the action."""
    user_id = getattr(context, "user_id", "") or ""
    try:
        user = await hass.auth.async_get_user(user_id) if user_id else None
        child = coordinator.get_child(child_id)
        await coordinator.async_record_audit(
            user_id, getattr(user, "name", "") or "", action, getattr(child, "name", "") or child_id
        )
    except Exception:  # noqa: BLE001 - audit must never break the action
        _LOGGER.debug("Failed to record audit for %s", action, exc_info=True)


async def async_run_child_action(
    hass: Any,
    coordinator: Any,
    context: Any,
    child_id: str,
    action: str,
    run: Callable[[], Awaitable[Any]],
) -> None:
    """Run ``run`` as ``child_id`` if ``context`` may, and record it either way."""
    if not await authz.async_context_allows_child(hass, coordinator, context, child_id):
        await _async_record(hass, coordinator, context, child_id, f"{action} (denied)")
        raise Unauthorized(context=context)
    user_id = getattr(context, "user_id", "") or ""
    if (
        user_id
        and _brake(coordinator).check(user_id)
        and not await authz.async_context_is_parent(hass, coordinator, context)
    ):
        await _async_record(hass, coordinator, context, child_id, f"{action} (denied)")
        raise TaskMateError("rate_limited")
    await run()
    await _async_record(hass, coordinator, context, child_id, action)
