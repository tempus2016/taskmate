"""Tests for mandatory period-end scheduling (#532)."""

from __future__ import annotations

import asyncio
import datetime as dt
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.taskmate.coordinator import TaskMateCoordinator


def run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _coord():
    c = object.__new__(TaskMateCoordinator)
    c.get_time_periods = MagicMock(
        return_value=[
            {"id": "morning", "start": "06:00", "end": "12:00"},
            {"id": "afternoon", "start": "12:00", "end": "17:00"},
            {"id": "evening", "start": "17:00", "end": "21:00"},
        ]
    )
    # Choice sets (#1259) ride the same midnight / startup checks.
    c.async_detect_choice_set_misses = AsyncMock(return_value=0)
    c.async_catchup_choice_set_misses = AsyncMock(return_value=None)
    # No chore has a claim allowance (#1326) unless a test adds one.
    c.storage = MagicMock()
    c.storage.get_chores = MagicMock(return_value=[])
    return c


def test_period_end_times():
    c = _coord()
    ends = c._mandatory_period_end_times()
    assert (12, 0, "morning") in ends
    assert (17, 0, "afternoon") in ends
    assert (21, 0, "evening") in ends


def test_anytime_detection_targets_yesterday_and_clears_overrides():
    c = _coord()
    c.mandatory_postpone = {"c1:k1:2026-06-20": "afternoon"}
    c.async_detect_mandatory_misses = AsyncMock(return_value=0)
    now = dt.datetime(2026, 6, 21, 0, 0, 5)
    with patch("homeassistant.util.dt.now", return_value=now):
        run(c.async_detect_anytime_mandatory_misses())
    c.async_detect_mandatory_misses.assert_awaited_once()
    args = c.async_detect_mandatory_misses.await_args.args
    assert args[0] == "anytime"
    assert args[1] == dt.date(2026, 6, 20)
    assert c.mandatory_postpone == {}


def test_catchup_runs_for_passed_periods_only():
    c = _coord()
    c.async_detect_mandatory_misses = AsyncMock(return_value=0)
    now = dt.datetime(2026, 6, 21, 13, 0)  # 13:00 — morning(12:00) passed; afternoon(17:00)/evening(21:00) ahead
    with patch("homeassistant.util.dt.now", return_value=now):
        run(c.async_catchup_mandatory_misses())
    called_periods = [call.args[0] for call in c.async_detect_mandatory_misses.await_args_list]
    assert called_periods == ["morning"]


# ── claim allowance (#1326) ─────────────────────────────────────────────────

_UTC = dt.timezone.utc


def _allowance_coord(allowance, category="evening"):
    from custom_components.taskmate.models import Chore

    c = _coord()
    c.get_time_periods = MagicMock(
        return_value=[
            {"id": "morning", "start": "06:00", "end": "12:00"},
            {"id": "evening", "start": "17:00", "end": "21:00"},
            {"id": "night", "start": "21:00", "end": "23:00"},
        ]
    )
    chore = Chore(
        name="Bins",
        mandatory=True,
        time_category=category,
        assigned_to=["k1"],
        claim_allowance_minutes=allowance,
        id="c1",
    )
    c.storage = MagicMock()
    c.storage.get_chores = MagicMock(return_value=[chore])
    c.async_detect_mandatory_misses = AsyncMock(return_value=0)
    c.async_detect_set_time_misses = AsyncMock(return_value=0)
    c.async_escalate_mandatory_misses = AsyncMock(return_value=0)
    c.mandatory_postpone = {}
    return c


def _calls(c):
    return [(call.args[0], call.kwargs.get("only_chores")) for call in c.async_detect_mandatory_misses.await_args_list]


def test_tick_detects_once_the_allowance_runs_out():
    c = _allowance_coord(120)
    with patch("homeassistant.util.dt.now", return_value=dt.datetime(2026, 6, 21, 22, 0, tzinfo=_UTC)):
        run(c._async_set_time_then_escalate(dt.datetime(2026, 6, 21, 22, 0, tzinfo=_UTC)))
    # Morning's deadline passed long ago too: checked once, like the period end.
    assert _calls(c) == [("morning", {"c1"})]
    c.async_detect_mandatory_misses.reset_mock()
    run(c._async_set_time_then_escalate(dt.datetime(2026, 6, 21, 23, 0, 30, tzinfo=_UTC)))
    assert _calls(c) == [("evening", {"c1"})]
    # Each chore/period is checked once a day: a postponed miss stays gone.
    c.async_detect_mandatory_misses.reset_mock()
    run(c._async_set_time_then_escalate(dt.datetime(2026, 6, 21, 23, 5, 30, tzinfo=_UTC)))
    assert _calls(c) == []
    c.async_escalate_mandatory_misses.assert_awaited()


def test_tick_skips_detection_without_allowance_chores():
    c = _allowance_coord(0)
    run(c._async_set_time_then_escalate(dt.datetime(2026, 6, 21, 23, 0, 30, tzinfo=_UTC)))
    c.async_detect_mandatory_misses.assert_not_awaited()


def test_midnight_sweep_checks_allowance_that_runs_to_midnight():
    c = _allowance_coord(120, "night")
    c.mandatory_postpone = {"c1:k1:2026-06-20": "night"}
    seen = {}

    async def _detect(period_id, day, now=None, *, only_chores=None):
        seen.setdefault("postpone", dict(c.mandatory_postpone))
        return 0

    c.async_detect_mandatory_misses = AsyncMock(side_effect=_detect)
    with patch("homeassistant.util.dt.now", return_value=dt.datetime(2026, 6, 21, 0, 0, 5, tzinfo=_UTC)):
        run(c.async_detect_anytime_mandatory_misses())
    calls = _calls(c)
    assert ("anytime", None) in calls
    # Night ends 23:00 + 120 min runs to midnight; evening/morning do not.
    assert ("night", {"c1"}) in calls
    assert len(calls) == 2
    assert c.async_detect_mandatory_misses.await_args_list[-1].args[1] == dt.date(2026, 6, 20)
    # Detection ran while the postpone map was still intact.
    assert seen["postpone"] == {"c1:k1:2026-06-20": "night"}
    assert c.mandatory_postpone == {}


def test_midnight_sweep_ignores_chores_without_allowance():
    c = _allowance_coord(0, "night")
    with patch("homeassistant.util.dt.now", return_value=dt.datetime(2026, 6, 21, 0, 0, 5, tzinfo=_UTC)):
        run(c.async_detect_anytime_mandatory_misses())
    assert _calls(c) == [("anytime", None)]
