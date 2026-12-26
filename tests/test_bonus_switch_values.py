"""The perfect-week and streak-milestone switches, however they are stored.

The panel saves real booleans through ``taskmate/update_settings``; older data
and the defaults are "true"/"false" strings. Both must mean the same thing, and
a switch nobody has saved is on.
"""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.taskmate import websocket
from custom_components.taskmate.const import DOMAIN
from custom_components.taskmate.models import ChoreCompletion
from custom_components.taskmate.sensor import TaskMateOverallStatsSensor

from .test_completion_eligibility import run
from .test_family_care import _at, _family
from .test_sensor_attributes import _stress_coordinator

UTC = dt.timezone.utc
# The Monday after the week of 11-17 March 2024.
MONDAY = dt.datetime(2024, 3, 18, 12, tzinfo=UTC)

SWITCHES = ("perfect_week_enabled", "streak_milestones_enabled")
MISSING = object()
STORED = [
    pytest.param(True, True, id="bool-true"),
    pytest.param(False, False, id="bool-false"),
    pytest.param("true", True, id="string-true"),
    pytest.param("false", False, id="string-false"),
    pytest.param(MISSING, True, id="missing"),
]


def _system():
    """A real coordinator and storage, with the settings that would blur the sums fixed."""
    coord, storage, mod, kid, chore = _family()
    coord.badges = None
    coord._celebrate = AsyncMock()
    storage.set_setting("weekend_multiplier", "1")
    storage.set_setting("perfect_week_bonus", "50")
    storage.set_setting("streak_milestones", "3:5")
    return coord, storage, mod, kid, chore


def _store(storage, key, value):
    if value is MISSING:
        storage.get_settings().pop(key, None)
    else:
        storage.set_setting(key, value)


def _perfect_week_points(coord, storage, mod, kid, chore):
    """Points paid by the nightly check after a week with a chore done every day."""
    for day in range(11, 18):
        when = dt.datetime(2024, 3, day, 12, tzinfo=UTC)
        storage.add_completion(
            ChoreCompletion(chore_id=chore.id, child_id=kid.id, completed_at=when, approved=True, points_awarded=5)
        )
    with _at(mod, MONDAY):
        run(coord._async_check_perfect_week())
    return storage.get_child(kid.id).points


def _milestone_points(coord, storage, mod, kid):
    """Points paid on top of the chore's own when it takes the streak from 2 days to 3."""
    child = storage.get_child(kid.id)
    child.current_streak = 2
    child.last_completion_date = "2024-03-17"
    with _at(mod, MONDAY):
        run(coord._award_points(child, 10))
    return child.points - 10


def _overview(settings):
    coord = _stress_coordinator()
    coord.data["settings"] = settings
    return TaskMateOverallStatsSensor(coord, MagicMock())._build_attributes()


def _update_settings(coord, **fields):
    hass = MagicMock()
    hass.data = {DOMAIN: {"entry": coord}}
    conn = MagicMock()
    conn.user = SimpleNamespace(is_admin=True, id="u1", name="Parent")
    run(websocket._ws_update_settings(hass, conn, {"id": 1, "type": websocket.WS_UPDATE_SETTINGS, **fields}))
    conn.send_error.assert_not_called()


@pytest.mark.parametrize(("stored", "enabled"), STORED)
def test_perfect_week_bonus(stored, enabled):
    coord, storage, mod, kid, chore = _system()
    _store(storage, "perfect_week_enabled", stored)
    assert _perfect_week_points(coord, storage, mod, kid, chore) == (50 if enabled else 0)


@pytest.mark.parametrize(("stored", "enabled"), STORED)
def test_streak_milestone_bonus(stored, enabled):
    coord, storage, mod, kid, _chore = _system()
    _store(storage, "streak_milestones_enabled", stored)
    assert _milestone_points(coord, storage, mod, kid) == (5 if enabled else 0)


@pytest.mark.parametrize("key", SWITCHES)
@pytest.mark.parametrize(("stored", "enabled"), STORED)
def test_overview_attribute(key, stored, enabled):
    settings = {} if stored is MISSING else {key: stored}
    assert _overview(settings)[key] is enabled


@pytest.mark.parametrize("enabled", [True, False])
def test_saving_the_switches_from_the_panel(enabled):
    coord, storage, mod, kid, chore = _system()
    _update_settings(coord, perfect_week_enabled=enabled, streak_milestones_enabled=enabled)

    attrs = _overview(storage.get_settings())
    assert [attrs[key] for key in SWITCHES] == [enabled, enabled]
    assert _milestone_points(coord, storage, mod, kid) == (5 if enabled else 0)
    before = storage.get_child(kid.id).points
    assert _perfect_week_points(coord, storage, mod, kid, chore) - before == (50 if enabled else 0)
