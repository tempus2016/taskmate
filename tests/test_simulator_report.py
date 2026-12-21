"""What-if simulator: the base figures behind Insights → Simulator.

The report only reads. It reuses the week-ahead projection for scheduled
points and measures how often each child really did their chores.
"""

from __future__ import annotations

import copy
import datetime as dt
import inspect
from unittest.mock import patch

from custom_components.taskmate import websocket_panel_tools
from custom_components.taskmate.coord_reports import (
    SIMULATOR_DEFAULT_RATE,
    SIMULATOR_HISTORY_DAYS,
    SIMULATOR_QUICK_DAYS,
    SIMULATOR_SLOW_WEEKS,
)
from custom_components.taskmate.models import ChoreCompletion

from .test_completion_eligibility import _make_system, _now, run

REPORTS = "custom_components.taskmate.coord_reports.dt_util.now"


def _system():
    coord, storage, mod = _make_system()
    with patch.object(mod.dt_util, "now", return_value=_now()):
        mia = run(coord.async_add_child("Mia"))
        leo = run(coord.async_add_child("Leo"))
        with patch("custom_components.taskmate.coord_rewards.dt_util.now", return_value=_now()):
            skateboard = run(coord.async_add_reward("Skateboard", cost=900))
            ice_cream = run(coord.async_add_reward("Ice cream", cost=30))
    return coord, storage, mia, leo, skateboard, ice_cream


def _daily_chore(coord, mod, name, points, kids):
    with patch.object(mod.dt_util, "now", return_value=_now()):
        return run(coord.async_add_chore(name, points=points, assigned_to=[k.id for k in kids]))


def _done(storage, kid, days_ago, count=1, **extra):
    for _ in range(count):
        storage.add_completion(
            ChoreCompletion(
                chore_id="c",
                child_id=kid.id,
                completed_at=_now() - dt.timedelta(days=days_ago),
                approved=True,
                points_awarded=10,
                **extra,
            )
        )


def _report(coord):
    with patch(REPORTS, return_value=_now()):
        return coord.simulator_report()


def _kid(report, child):
    return next(r for r in report["children"] if r["id"] == child.id)


def test_scheduled_points_are_the_week_ahead_projections_own_figures():
    coord, storage, mia, leo, *_ = _system()
    import custom_components.taskmate.coordinator as mod

    _daily_chore(coord, mod, "Make bed", 10, [mia])
    _daily_chore(coord, mod, "Feed cat", 4, [mia, leo])
    with patch(REPORTS, return_value=_now()):
        projection = {r["id"]: r for r in coord.projection_report(7)["children"]}
    report = _report(coord)
    for child in (mia, leo):
        assert _kid(report, child)["scheduled_points"] == projection[child.id]["points"]
        assert _kid(report, child)["scheduled_chores"] == projection[child.id]["chores"]
    assert _kid(report, mia)["scheduled_points"] == 7 * 14
    assert _kid(report, leo)["scheduled_points"] == 7 * 4


def test_no_history_assumes_the_default_rate():
    coord, storage, mia, leo, *_ = _system()
    import custom_components.taskmate.coordinator as mod

    _daily_chore(coord, mod, "Make bed", 10, [mia, leo])
    report = _report(coord)
    assert report["default_rate"] == SIMULATOR_DEFAULT_RATE == 80
    assert report["history_days"] == SIMULATOR_HISTORY_DAYS == 30
    assert report["slow_weeks"] == SIMULATOR_SLOW_WEEKS == 12
    assert report["quick_days"] == SIMULATOR_QUICK_DAYS == 2
    for child in (mia, leo):
        row = _kid(report, child)
        assert row["has_history"] is False and row["rate"] == 80 and row["completed"] == 0


def test_rate_is_chores_done_against_chores_scheduled_over_the_window():
    coord, storage, mia, leo, *_ = _system()
    import custom_components.taskmate.coordinator as mod

    _daily_chore(coord, mod, "Make bed", 10, [mia, leo])
    # Mia: on record for the whole window, did 15 of 30 daily chores.
    _done(storage, mia, 45)
    for d in range(15):
        _done(storage, mia, d * 2)
    # Leo: every day, plus extras that must not push him past 100%.
    for d in range(30):
        _done(storage, leo, d, count=2)
    report = _report(coord)
    assert _kid(report, mia) == {
        "id": mia.id,
        "name": "Mia",
        "scheduled_points": 70,
        "scheduled_chores": 7,
        "completed": 15,
        "has_history": True,
        "rate": 50,
    }
    assert _kid(report, leo)["rate"] == 100


def test_a_child_who_started_part_way_is_judged_on_their_own_days():
    coord, storage, mia, leo, *_ = _system()
    import custom_components.taskmate.coordinator as mod

    _daily_chore(coord, mod, "Make bed", 10, [mia])
    for d in range(5):  # first chore five days ago, one a day since
        _done(storage, mia, d)
    assert _kid(_report(coord), mia)["rate"] == 100


def test_only_approved_non_bonus_chores_in_the_window_count():
    coord, storage, mia, leo, *_ = _system()
    import custom_components.taskmate.coordinator as mod

    _daily_chore(coord, mod, "Make bed", 10, [mia])
    _done(storage, mia, 40)  # before the window
    _done(storage, mia, 1, bonus_subtask_id="b1")
    storage.add_completion(
        ChoreCompletion(chore_id="c", child_id=mia.id, completed_at=_now(), approved=False, points_awarded=10)
    )
    row = _kid(_report(coord), mia)
    assert row["completed"] == 0 and row["has_history"] is False and row["rate"] == 80


def test_rewards_are_listed_at_their_stored_cost_cheapest_first():
    coord, storage, mia, leo, skateboard, ice_cream = _system()
    skateboard.assigned_to = [leo.id, "gone"]
    skateboard.is_jackpot = True
    storage.update_reward(skateboard)
    report = _report(coord)
    assert report["rewards"] == [
        {"id": ice_cream.id, "name": "Ice cream", "cost": 30, "assigned_to": [], "restricted": False, "shared": False},
        {
            "id": skateboard.id,
            "name": "Skateboard",
            "cost": 900,
            "assigned_to": [leo.id],
            "restricted": True,
            "shared": True,
        },
    ]


def test_an_expired_reward_is_left_out():
    coord, storage, mia, leo, skateboard, ice_cream = _system()
    ice_cream.expires_at = (_now().date() - dt.timedelta(days=1)).isoformat()
    storage.update_reward(ice_cream)
    assert [r["name"] for r in _report(coord)["rewards"]] == ["Skateboard"]


def test_adults_are_left_out():
    coord, storage, mia, leo, *_ = _system()
    leo.is_adult = True
    storage.update_child(leo)
    assert [r["name"] for r in _report(coord)["children"]] == ["Mia"]


def test_the_report_changes_nothing_stored():
    coord, storage, mia, leo, *_ = _system()
    import custom_components.taskmate.coordinator as mod

    _daily_chore(coord, mod, "Make bed", 10, [mia, leo])
    _done(storage, mia, 1)
    before = copy.deepcopy(storage._data)
    coord.async_refresh.reset_mock()
    _report(coord)
    _report(coord)
    assert storage._data == before
    coord.async_refresh.assert_not_called()


def test_the_command_is_admin_only_and_registered():
    command = websocket_panel_tools.ws_report_simulator
    assert command in websocket_panel_tools.PANEL_TOOL_COMMANDS
    source = inspect.getsource(websocket_panel_tools)
    block = source[source.index("WS_REPORT_SIMULATOR}") : source.index("async def ws_report_simulator")]
    assert "@_admin_only" in block
    assert websocket_panel_tools.WS_REPORT_SIMULATOR == "taskmate/reports/simulator"
