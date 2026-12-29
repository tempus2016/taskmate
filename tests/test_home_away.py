"""Home and away: a repeating schedule for a child who lives in two homes.

A scheduled away day must behave like a sick day everywhere (chores hidden,
nothing missed, no mandatory chore owed, streak held), rotating and
first-come chores must skip the child, and an install that never sets a
schedule must see and store nothing new.
"""

from __future__ import annotations

import datetime as dt
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import voluptuous as vol

from custom_components.taskmate import sensor as sensor_module
from custom_components.taskmate import websocket_home_away as wh
from custom_components.taskmate.const import DOMAIN
from custom_components.taskmate.coord_home_away import HOME_AWAY_MAX_SWAPS, HOME_AWAY_SECTION
from custom_components.taskmate.coordinator import TaskMateCoordinator
from custom_components.taskmate.models import Child, Chore, ChoreCompletion
from custom_components.taskmate.storage import TaskMateStorage

from .conftest import dt_util_mock

UTC = dt.timezone.utc
# 2026-06-22 is a Monday. "Today" is Tuesday the 23rd.
MON = dt.date(2026, 6, 22)
TUE = dt.date(2026, 6, 23)
WED = dt.date(2026, 6, 24)
THU = dt.date(2026, 6, 25)
FRI = dt.date(2026, 6, 26)


@pytest.fixture(autouse=True)
def _clock():
    saved = dt_util_mock._now
    dt_util_mock._now = dt.datetime.combine(TUE, dt.time(9, 0), tzinfo=UTC)
    yield
    dt_util_mock._now = saved


async def _coord(hass, chores=()):
    storage = TaskMateStorage(hass, "home_away")
    await storage.async_load()
    storage.add_child(Child(name="Malia", id="malia"))
    storage.add_child(Child(name="Vaiha", id="vaiha"))
    for chore in chores:
        storage.add_chore(chore)
    coord = object.__new__(TaskMateCoordinator)
    coord.hass = hass
    coord.storage = storage
    coord.data = {}
    coord.async_refresh = AsyncMock()
    storage.async_save = AsyncMock()
    return coord


async def _away_tue_wed(coord, child_id="malia", **extra):
    """Week 1: away Tuesday and Wednesday. Week 2: away Monday only."""
    return await coord.async_set_home_away(child_id, enabled=True, start=MON, away=[[1, 2], [0]], **extra)


# ── Off by default ───────────────────────────────────────────────────────────


async def test_an_install_that_never_uses_it_stores_and_shows_nothing(hass):
    chore = Chore(name="Dishes", id="dishes")
    coord = await _coord(hass, [chore])
    assert coord.is_scheduled_away("malia") is False
    assert coord.is_child_day_off("malia", TUE) is False
    assert coord.is_chore_available_for_child(chore, "malia") is True
    assert coord.away_back_on("malia") is None
    assert coord.scheduled_away_ids(TUE) == []
    assert coord.home_away_state() == {}
    assert all("away" not in day for day in coord.week_plan(TUE)["days"])
    # Asking never creates the storage section.
    assert HOME_AWAY_SECTION not in coord.storage._data


async def test_fairness_report_is_unchanged_without_a_schedule(hass):
    coord = await _coord(hass)
    report = coord.fairness_report(14)
    assert report["fair_share"] == 50.0
    assert all("fair_share" not in row and "away_days" not in row for row in report["children"])


# ── The pattern ──────────────────────────────────────────────────────────────


async def test_the_pattern_repeats_from_its_start_date(hass):
    coord = await _coord(hass)
    await _away_tue_wed(coord)
    assert coord.is_scheduled_away("malia", MON) is False
    assert coord.is_scheduled_away("malia", TUE) is True
    assert coord.is_scheduled_away("malia", WED) is True
    assert coord.is_scheduled_away("malia", THU) is False
    # Week 2, then round again to week 1.
    assert coord.is_scheduled_away("malia", MON + dt.timedelta(days=7)) is True
    assert coord.is_scheduled_away("malia", TUE + dt.timedelta(days=7)) is False
    assert coord.is_scheduled_away("malia", TUE + dt.timedelta(days=14)) is True
    # The other child has no schedule.
    assert coord.is_scheduled_away("vaiha", TUE) is False


async def test_nothing_happens_before_the_start_date(hass):
    coord = await _coord(hass)
    await _away_tue_wed(coord)
    assert coord.is_scheduled_away("malia", TUE - dt.timedelta(days=7)) is False
    assert coord.is_scheduled_away("malia", TUE - dt.timedelta(days=14)) is False


async def test_the_start_date_moves_to_that_weeks_monday(hass):
    coord = await _coord(hass)
    record = await coord.async_set_home_away("malia", enabled=True, start=THU, away=[[1]])
    assert record["start"] == MON.isoformat()
    assert coord.is_scheduled_away("malia", TUE) is True


async def test_switched_off_keeps_the_pattern_but_does_nothing(hass):
    coord = await _coord(hass)
    await coord.async_set_home_away("malia", enabled=False, start=MON, away=[[1, 2]])
    assert coord.is_scheduled_away("malia", TUE) is False
    assert coord.home_away_state()["malia"]["away"] == [[1, 2]]


async def test_switched_off_with_nothing_to_keep_clears_the_record(hass):
    coord = await _coord(hass)
    await _away_tue_wed(coord)
    assert await coord.async_set_home_away("malia", enabled=False, away=[[]]) is None
    assert coord.home_away_state() == {}


async def test_a_bad_pattern_is_refused(hass):
    coord = await _coord(hass)
    for bad in ([], [[]] * 5, [[7]], [[-1]], [["monday"]], [[True]], "weekly"):
        with pytest.raises(ValueError) as refused:
            await coord.async_set_home_away("malia", enabled=True, start=MON, away=bad)
        assert refused.value.translation_key == "home_away_invalid"
    with pytest.raises(ValueError) as refused:
        await coord.async_set_home_away("nobody", enabled=True, start=MON, away=[[1]])
    assert refused.value.translation_key == "child_not_found"
    assert coord.home_away_state() == {}


# ── One-off swaps ────────────────────────────────────────────────────────────


async def test_a_swap_overrides_one_day_either_way(hass):
    coord = await _coord(hass)
    await _away_tue_wed(coord, swaps={WED.isoformat(): "here", THU.isoformat(): "away"})
    assert coord.is_scheduled_away("malia", TUE) is True
    assert coord.is_scheduled_away("malia", WED) is False
    assert coord.is_scheduled_away("malia", THU) is True
    # Only that one day: the same weekdays two weeks on follow the pattern.
    assert coord.is_scheduled_away("malia", WED + dt.timedelta(days=14)) is True
    assert coord.is_scheduled_away("malia", THU + dt.timedelta(days=14)) is False


async def test_set_away_day_swaps_and_goes_back_to_the_pattern(hass):
    coord = await _coord(hass)
    await _away_tue_wed(coord)
    assert await coord.async_set_away_day("malia", THU, True) is True
    assert coord.home_away_state()["malia"]["swaps"] == {THU.isoformat(): "away"}
    assert await coord.async_set_away_day("malia", TUE, False) is False
    assert coord.is_scheduled_away("malia", TUE) is False
    # Clearing puts both days back to what the pattern says.
    assert await coord.async_set_away_day("malia", THU, None) is False
    assert await coord.async_set_away_day("malia", TUE, None) is True
    assert coord.home_away_state()["malia"]["swaps"] == {}


async def test_a_swap_that_repeats_the_pattern_is_not_kept(hass):
    coord = await _coord(hass)
    await _away_tue_wed(coord)
    await coord.async_set_away_day("malia", TUE, True)
    await coord.async_set_away_day("malia", THU, False)
    assert coord.home_away_state()["malia"]["swaps"] == {}


async def test_set_away_day_works_without_a_pattern(hass):
    coord = await _coord(hass)
    assert await coord.async_set_away_day("malia", None, True) is True
    state = coord.home_away_state()["malia"]
    assert state["enabled"] is True and state["away"] == [[]] and state["swaps"] == {TUE.isoformat(): "away"}
    assert coord.is_scheduled_away("malia", WED) is False
    # Clearing a day for a child with no schedule stores nothing.
    assert await coord.async_set_away_day("vaiha", TUE, None) is False
    assert "vaiha" not in coord.home_away_state()


async def test_swaps_are_limited_in_range_and_number(hass):
    coord = await _coord(hass)
    for bad in (TUE - dt.timedelta(days=8), TUE + dt.timedelta(days=400)):
        with pytest.raises(ValueError) as refused:
            await coord.async_set_away_day("malia", bad, True)
        assert refused.value.translation_key == "home_away_swap_range"
    too_many = {(TUE + dt.timedelta(days=i)).isoformat(): "away" for i in range(HOME_AWAY_MAX_SWAPS + 1)}
    with pytest.raises(ValueError) as refused:
        await coord.async_set_home_away("malia", enabled=True, start=MON, away=[[]], swaps=too_many)
    assert refused.value.translation_key == "home_away_too_many_swaps"
    with pytest.raises(ValueError):
        await coord.async_set_home_away("malia", enabled=True, start=MON, away=[[]], swaps={"someday": "away"})
    with pytest.raises(ValueError):
        await coord.async_set_home_away("malia", enabled=True, start=MON, away=[[]], swaps={TUE.isoformat(): "off"})


async def test_saving_a_schedule_keeps_swaps_inside_the_same_window(hass):
    coord = await _coord(hass)
    for bad in (TUE - dt.timedelta(days=8), TUE + dt.timedelta(days=367), dt.date(9999, 12, 31)):
        with pytest.raises(ValueError) as refused:
            await _away_tue_wed(coord, swaps={bad.isoformat(): "away"})
        assert refused.value.translation_key == "home_away_swap_range"
    assert coord.home_away_state() == {}
    edges = {(TUE - dt.timedelta(days=7)).isoformat(): "away", (TUE + dt.timedelta(days=366)).isoformat(): "away"}
    record = await _away_tue_wed(coord, swaps=edges)
    assert record["swaps"] == edges


async def test_a_swap_already_saved_more_than_a_week_ago_still_saves(hass):
    coord = await _coord(hass)
    old = (TUE - dt.timedelta(days=30)).isoformat()
    coord.storage.get_section(HOME_AWAY_SECTION, dict)["malia"] = {
        "enabled": True,
        "start": MON.isoformat(),
        "away": [[1, 2], [0]],
        "swaps": {old: "here"},
    }
    record = await _away_tue_wed(coord, swaps={old: "here", THU.isoformat(): "away"})
    assert record["swaps"] == {old: "here", THU.isoformat(): "away"}
    # Changing it is a new swap that far back, which is refused.
    with pytest.raises(ValueError) as refused:
        await _away_tue_wed(coord, swaps={old: "away"})
    assert refused.value.translation_key == "home_away_swap_range"


async def test_a_far_future_swap_saved_before_the_check_is_dropped(hass):
    coord = await _coord(hass)
    coord.storage.get_section(HOME_AWAY_SECTION, dict)["malia"] = {
        "enabled": True,
        "start": MON.isoformat(),
        "away": [[]],
        "swaps": {"9999-12-31": "away"},
    }
    assert await coord.async_set_away_day("malia", THU, True) is True
    assert coord.home_away_state()["malia"]["swaps"] == {THU.isoformat(): "away"}


async def test_old_swaps_are_dropped_on_save(hass):
    coord = await _coord(hass)
    old = (TUE - dt.timedelta(days=200)).isoformat()
    record = await _away_tue_wed(coord, swaps={old: "away", THU.isoformat(): "away"})
    assert record["swaps"] == {THU.isoformat(): "away"}


# ── An away day is a day off, like a sick day ────────────────────────────────


async def test_chores_are_hidden_on_an_away_day_only_for_that_child(hass):
    chore = Chore(name="Dishes", id="dishes")
    coord = await _coord(hass, [chore])
    await _away_tue_wed(coord)
    assert coord.is_chore_available_for_child(chore, "malia") is False
    assert coord.is_chore_available_for_child(chore, "vaiha") is True
    assert coord._is_child_on_vacation(coord.storage.get_child("malia"), TUE) is True
    assert coord._is_child_on_vacation(coord.storage.get_child("malia"), THU) is False
    assert coord.tomorrow_chore_ids("malia") == []


async def test_an_away_day_is_never_a_missed_streak_day(hass):
    coord = await _coord(hass)
    await _away_tue_wed(coord)
    child = coord.storage.get_child("malia")
    # Last done Monday, back on Thursday: Tuesday and Wednesday were away.
    assert coord._unprotected_missed_days(MON.isoformat(), THU, child) == []
    # Friday with nothing done on Thursday is a real miss.
    assert coord._unprotected_missed_days(MON.isoformat(), FRI, child) == [THU]
    assert coord._unprotected_missed_days(MON.isoformat(), THU, coord.storage.get_child("vaiha")) == [TUE, WED]


async def test_an_away_day_beside_a_freeze_still_bridges_the_gap(hass):
    coord = await _coord(hass)
    await _away_tue_wed(coord)
    child = coord.storage.get_child("malia")
    child.streak_freeze_dates = [THU.isoformat()]
    assert coord._gap_bridged_by_freeze(child, MON, FRI) is True


async def test_the_streak_is_held_not_reset_while_away(hass):
    coord = await _coord(hass)
    await _away_tue_wed(coord)
    child = coord.storage.get_child("malia")
    child.current_streak = 4
    child.last_completion_date = (MON - dt.timedelta(days=3)).isoformat()
    coord.storage.update_child(child)
    await coord._async_check_streaks()
    held = coord.storage.get_child("malia")
    assert held.current_streak == 4 and held.streak_paused is True


async def test_no_mandatory_chore_is_owed_on_an_away_day(hass):
    coord = await _coord(hass)
    await _away_tue_wed(coord)
    assert coord._child_away("malia", TUE) is True
    assert coord._child_away("malia", THU) is False
    assert coord._child_away("vaiha", TUE) is False


async def test_a_per_chore_streak_survives_an_away_day(hass):
    coord = await _coord(hass)
    await _away_tue_wed(coord)
    assert coord._chore_streak_excused(coord.storage.get_child("malia"), TUE, True) is True
    assert coord._chore_streak_excused(coord.storage.get_child("malia"), THU, True) is False


async def test_a_job_cannot_be_logged_for_an_away_day(hass):
    chore = Chore(name="Dishes", id="dishes")
    coord = await _coord(hass, [chore])
    await coord.async_set_home_away("malia", enabled=True, start=MON, away=[[0]])
    refusal = coord._backdate_refusal(chore, coord.storage.get_child("malia"), MON)
    assert refusal is not None and refusal.translation_key == "backdate_away_day"
    assert "Malia" in str(refusal)
    assert coord._backdate_refusal(chore, coord.storage.get_child("vaiha"), MON) is None


# ── Rotating and first-come chores skip the child ────────────────────────────


def _rotation(mode="alternating", **fields):
    return Chore(
        name="Bins",
        id="bins",
        assignment_mode=mode,
        assigned_to=["malia", "vaiha"],
        assignment_rotation_anchor=MON.isoformat(),
        **fields,
    )


async def test_an_alternating_chore_goes_to_the_next_child_who_is_home(hass):
    coord = await _coord(hass, [_rotation()])
    chore = coord.storage.get_chore("bins")
    before = {day: coord._compute_active_children(chore, day) for day in (MON, TUE, WED, THU)}
    assert sorted({kids[0] for kids in before.values()}) == ["malia", "vaiha"]
    await _away_tue_wed(coord)
    for day in (TUE, WED):
        assert coord._compute_active_children(chore, day) == ["vaiha"]
    # Days at home keep their normal turn.
    for day in (MON, THU):
        assert coord._compute_active_children(chore, day) == before[day]


async def test_a_random_chore_skips_the_away_child(hass):
    coord = await _coord(hass, [_rotation("random")])
    await coord.async_set_home_away("malia", enabled=True, start=MON, away=[[0, 1, 2, 3, 4, 5, 6]])
    chore = coord.storage.get_chore("bins")
    for offset in range(14):
        assert coord._compute_active_children(chore, MON + dt.timedelta(days=offset)) == ["vaiha"]


async def test_a_rotation_chore_is_nobodys_when_everyone_is_away(hass):
    coord = await _coord(hass, [_rotation()])
    await _away_tue_wed(coord)
    await _away_tue_wed(coord, "vaiha")
    assert coord._compute_active_children(coord.storage.get_chore("bins"), TUE) == []


async def test_a_first_come_pool_leaves_the_away_child_out(hass):
    coord = await _coord(hass, [_rotation("first_come")])
    await _away_tue_wed(coord)
    chore = coord.storage.get_chore("bins")
    assert coord._compute_active_children(chore, TUE) == ["vaiha"]
    assert coord._compute_active_children(chore, THU) == ["malia", "vaiha"]


async def test_the_week_planner_is_told_who_is_away(hass):
    coord = await _coord(hass, [_rotation()])
    await _away_tue_wed(coord)
    days = {d["date"]: d for d in coord.week_plan(TUE)["days"]}
    assert days[TUE.isoformat()]["away"] == ["malia"]
    assert days[TUE.isoformat()]["picks"] == {"bins": "vaiha"}
    assert "away" not in days[THU.isoformat()]


# ── Reports, sensor, clean-up ────────────────────────────────────────────────


async def test_fair_share_follows_days_at_home(hass):
    coord = await _coord(hass)
    # Malia is away every day; Vaiha did all the work in the window.
    await coord.async_set_home_away("malia", enabled=True, start=MON, away=[[0, 1, 2, 3, 4, 5, 6]])
    coord.storage._data.setdefault("completions", []).append(
        ChoreCompletion(
            chore_id="x",
            child_id="vaiha",
            completed_at=dt.datetime.combine(TUE, dt.time(8, 0), tzinfo=UTC),
            approved=True,
            points_awarded=5,
            id="c1",
        ).to_dict()
    )
    report = coord.fairness_report(2)
    rows = {row["id"]: row for row in report["children"]}
    assert rows["malia"]["away_days"] == 2 and rows["malia"]["fair_share"] == 0.0
    assert rows["vaiha"]["fair_share"] == 100.0
    assert rows["malia"]["status"] == "balanced" and rows["vaiha"]["status"] == "balanced"
    assert report["balanced"] is True


async def test_the_child_summary_says_when_they_are_back(hass):
    coord = await _coord(hass)
    await _away_tue_wed(coord)
    assert coord.away_back_on("malia") == THU.isoformat()
    assert coord.away_back_on("vaiha") is None
    # Away every day: no day to promise.
    await coord.async_set_home_away("vaiha", enabled=True, start=MON, away=[[0, 1, 2, 3, 4, 5, 6]])
    assert coord.away_back_on("vaiha") == ""


def test_the_sensor_attribute_is_only_there_on_an_away_day_and_is_small():
    from .test_sensor_attributes import _stress_coordinator

    coord = _stress_coordinator()
    common = sensor_module._compute_common(coord)
    plain = sensor_module._build_children_summary(coord, common)
    assert all("away_today" not in child for child in plain)

    coord.away_back_on = MagicMock(side_effect=lambda cid: {"child-0": "2026-06-25", "child-1": ""}.get(cid))
    away = sensor_module._build_children_summary(coord, common)
    assert away[0]["away_today"] == "2026-06-25"
    assert away[1]["away_today"] is True
    assert "away_today" not in away[2]
    grown = len(json.dumps(away, default=str)) - len(json.dumps(plain, default=str))
    assert grown < 40 * 2


async def test_deleting_a_child_forgets_their_schedule(hass):
    coord = await _coord(hass)
    await _away_tue_wed(coord)
    coord.storage.remove_child_from_sections("malia")
    assert coord.home_away_state() == {}


async def test_old_data_without_the_section_loads_as_no_schedule(hass):
    coord = await _coord(hass)
    coord.storage._data.pop(HOME_AWAY_SECTION, None)
    assert coord.is_scheduled_away("malia", TUE) is False
    # A damaged record never breaks the checks.
    coord.storage._data[HOME_AWAY_SECTION] = {"malia": {"enabled": True, "start": "nonsense", "away": "x"}, "vaiha": 3}
    assert coord.is_scheduled_away("malia", TUE) is False
    assert coord.is_scheduled_away("vaiha", TUE) is False


# ── WebSocket command and service ────────────────────────────────────────────


def _ws_env(coord, admin=True):
    hass = MagicMock()
    hass.data = {DOMAIN: {"entry": coord}}
    conn = MagicMock()
    conn.user = SimpleNamespace(is_admin=admin, id="u1", name="Parent")
    coord.async_record_audit = AsyncMock()
    return hass, conn


def _msg(**fields):
    return {"id": 1, "type": wh.WS_HOME_AWAY_SET, "child_id": "malia", "enabled": True, **fields}


async def test_the_panel_command_saves_the_schedule(hass):
    coord = await _coord(hass)
    ws_hass, conn = _ws_env(coord)
    await wh.ws_home_away_set(
        ws_hass, conn, _msg(start=WED.isoformat(), away=[[1, 2], [0]], swaps={THU.isoformat(): "away"})
    )
    result = conn.send_result.call_args.args[1]
    assert result["home_away"]["start"] == MON.isoformat()
    assert coord.is_scheduled_away("malia", TUE) is True and coord.is_scheduled_away("malia", THU) is True
    coord.async_refresh.assert_awaited()


async def test_the_panel_command_is_admin_only(hass):
    coord = await _coord(hass)
    ws_hass, conn = _ws_env(coord, admin=False)
    await wh.ws_home_away_set(ws_hass, conn, _msg(start=MON.isoformat(), away=[[1]]))
    conn.send_error.assert_called_once()
    conn.send_result.assert_not_called()
    assert coord.home_away_state() == {}


async def test_the_panel_command_reports_a_refusal(hass):
    coord = await _coord(hass)
    ws_hass, conn = _ws_env(coord)
    await wh.ws_home_away_set(ws_hass, conn, _msg(child_id="nobody", away=[[1]]))
    conn.send_error.assert_called_once()
    conn.send_result.assert_not_called()


def test_the_panel_command_schema_bounds_the_pattern():
    week = wh._WEEK
    assert week([0, 6]) == [0, 6]
    for bad in ([7], [-1], ["monday"], list(range(8))):
        with pytest.raises(vol.Invalid):
            week(bad)


def _registered():
    from custom_components.taskmate.family_services import async_register_family_services

    hass = MagicMock()
    registered = {}
    hass.services.async_register = lambda d, name, handler, schema=None: registered.setdefault(name, (handler, schema))
    coord = MagicMock()
    coord.async_set_away_day = AsyncMock()
    parent_gated = []

    def parent_action(handler):
        parent_gated.append(handler)
        return handler

    async_register_family_services(
        hass,
        child_action=lambda h: h,
        parent_action=parent_action,
        get_coordinator=lambda: coord,
        require_linked_child=AsyncMock(),
    )
    return registered, coord, parent_gated


async def test_the_service_is_a_parent_action():
    from custom_components.taskmate.family_services import FAMILY_SERVICES

    registered, coord, parent_gated = _registered()
    assert "set_away_day" in FAMILY_SERVICES
    handler, _schema = registered["set_away_day"]
    assert handler in parent_gated
    await handler(MagicMock(data={"child_id": "malia", "date": THU}))
    coord.async_set_away_day.assert_awaited_with("malia", THU, True)
    await handler(MagicMock(data={"child_id": "malia", "away": False, "clear": False}))
    coord.async_set_away_day.assert_awaited_with("malia", None, False)
    await handler(MagicMock(data={"child_id": "malia", "date": THU, "away": True, "clear": True}))
    coord.async_set_away_day.assert_awaited_with("malia", THU, None)


# ── Weekly figures ───────────────────────────────────────────────────────────


def _done(child_id, day, chore_id="dishes"):
    return ChoreCompletion(
        chore_id=chore_id,
        child_id=child_id,
        completed_at=dt.datetime.combine(day, dt.time(8, 0), tzinfo=UTC),
        approved=True,
        points_awarded=5,
        id=f"{child_id}-{day.isoformat()}",
    )


async def test_a_perfect_week_does_not_need_the_away_days(hass):
    chore = Chore(name="Dishes", id="dishes", points=5)
    coord = await _coord(hass, [chore])
    await _away_tue_wed(coord)
    malia, vaiha = coord.storage.get_child("malia"), coord.storage.get_child("vaiha")
    home_days = [MON + dt.timedelta(days=i) for i in (0, 3, 4, 5, 6)]
    completions = [_done("malia", d) for d in home_days] + [_done("vaiha", d) for d in home_days]
    assert coord._perfect_week_met(malia, MON, completions, [chore], False) is True
    # Her sister had no days away, so five days out of seven is not perfect.
    assert coord._perfect_week_met(vaiha, MON, completions, [chore], False) is False
    # Missing a day at home still breaks it.
    assert coord._perfect_week_met(malia, MON, completions[:4], [chore], False) is False


async def test_a_week_spent_entirely_away_earns_no_perfect_week(hass):
    chore = Chore(name="Dishes", id="dishes", points=5)
    coord = await _coord(hass, [chore])
    await coord.async_set_home_away("malia", enabled=True, start=MON, away=[[0, 1, 2, 3, 4, 5, 6]])
    assert coord._perfect_week_met(coord.storage.get_child("malia"), MON, [], [chore], False) is False


async def test_the_weeks_available_points_leave_out_away_days(hass):
    chore = Chore(name="Dishes", id="dishes", points=5)
    coord = await _coord(hass, [chore])
    children = coord.storage.get_children()
    before = coord.week_progress(children, [chore], [])
    await _away_tue_wed(coord)
    after = coord.week_progress(children, [chore], [])
    assert after["vaiha"] == before["vaiha"]
    assert after["malia"]["available"] == before["malia"]["available"] - 2 * 5


async def test_a_moved_turn_checks_who_is_away_on_the_new_day(hass):
    # Whose turn it is comes from the original day (#1430); who is away, from the new one.
    def moved(origin, target):
        return Chore(
            name="Dishes",
            id="dishes",
            due_days=[["monday", "tuesday", "wednesday", "thursday"][origin.weekday()]],
            assignment_mode="alternating",
            assigned_to=["malia", "vaiha"],
            assignment_rotation_anchor=origin.isoformat(),
            moved_occurrences={origin.isoformat(): target.isoformat()},
        )

    coord = await _coord(hass)
    await _away_tue_wed(coord)
    # Malia's Monday turn, moved to a day she is away: passed over.
    assert coord._compute_active_children(moved(MON, TUE), TUE) == ["vaiha"]
    # Malia's Wednesday turn (away), moved to Thursday when she is back.
    assert coord._compute_active_children(moved(WED, THU), THU) == ["malia"]
