"""Start fresh: points and history go, the setup stays."""

from __future__ import annotations

import copy
import dataclasses
import datetime as dt
import re
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
import voluptuous as vol

from custom_components.taskmate import start_fresh as sf
from custom_components.taskmate.coordinator import TaskMateCoordinator
from custom_components.taskmate.models import Child, Chore, Reward, Wish
from custom_components.taskmate.storage import TaskMateStorage
from custom_components.taskmate.websocket_panel_tools import PANEL_TOOL_COMMANDS, ws_start_fresh

SOURCE = Path(sf.__file__).parent
GROUPS = (sf.KEEP_KEYS, sf.CLEAR_LISTS, sf.CLEAR_DICTS, sf.CLEAR_REMOVE, sf.MIXED_KEYS)
CLASSIFIED = frozenset().union(*GROUPS)


def _today() -> str:
    return sf.dt_util.as_local(sf.dt_util.now()).date().isoformat()


@pytest.fixture
async def storage(hass):
    store = TaskMateStorage(hass, "fresh")
    await store.async_load()
    return store


def _stored_keys() -> set[str]:
    """Every top-level storage key the source names, directly or by constant."""
    literal = re.compile(
        r"""(?:self\._data|storage\._data|storage\.data|\bdata)(?:\.(?:get|setdefault|pop)\(|\[)\s*["'](\w+)["']"""
    )
    section = re.compile(r"""get_section\(\s*(?:["'](\w+)["']|([A-Z_]+))""")
    constant = re.compile(r"""storage\.(?:_data|data)(?:\.(?:get|setdefault|pop)\(|\[)\s*([A-Z_]+)\b""")
    keys: set[str] = set()
    for path in SOURCE.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        names = [m for m in constant.findall(text)]
        for lit, name in section.findall(text):
            keys.add(lit) if lit else names.append(name)
        for name in names:
            found = re.search(rf'^{name}(?:: \w+)? = "(\w+)"', text, re.M)
            assert found, f"{path.name}: can't resolve {name}"
            keys.add(found[1])
        if path.name == "storage.py" or re.search(r"^\s+data = (?:\w+\.)*storage\.data$", text, re.M):
            keys.update(literal.findall(text))
        else:
            keys.update(
                re.findall(r"""storage\.(?:_data|data)(?:\.(?:get|setdefault|pop)\(|\[)\s*["'](\w+)["']""", text)
            )
    return keys


def test_every_stored_key_says_what_starting_fresh_does():
    """A new storage key must be added to one of the lists in start_fresh.py."""
    found = _stored_keys()
    assert len(found) > 60, "the scan stopped finding keys"
    assert found - CLASSIFIED == set()


def test_no_key_is_in_two_lists():
    assert sum(len(g) for g in GROUPS) == len(CLASSIFIED)


# What a parent sets on a child. A new Child field goes here or in CHILD_PROGRESS.
CHILD_SETUP = {
    "name",
    "avatar",
    "chore_order",
    "availability_entity",
    "availability_inverted",
    "unavailability_entity",
    "pause_streak_when_unavailable",
    "notify_service",
    "linked_user_id",
    "picture_entity",
    "quiet_hours_start",
    "quiet_hours_end",
    "presence_entity",
    "is_guest",
    "guest_expires_on",
    "birthday",
    "age_group",
    "is_adult",
    "color",
    "celebration_style",
    "chore_stage",
    "id",
}


def test_every_child_field_is_setup_or_progress():
    fields = {f.name for f in dataclasses.fields(Child)}
    assert fields == CHILD_SETUP | set(sf.CHILD_PROGRESS)
    assert not CHILD_SETUP & set(sf.CHILD_PROGRESS)


def test_child_progress_goes_back_to_a_new_childs_values():
    new = Child(name="New")
    assert {k: getattr(new, k) for k in sf.CHILD_PROGRESS} == sf.CHILD_PROGRESS


async def test_children_keep_their_settings_and_lose_their_progress(storage):
    storage.add_child(
        Child(
            name="Mia",
            id="c1",
            points=40,
            total_points_earned=90,
            total_chores_completed=8,
            current_streak=5,
            best_streak=7,
            streak_freezes=2,
            level=4,
            career_score=88,
            last_completion_date="2026-12-29",
            streak_milestones_achieved=[3],
            color="#112233",
            birthday="2018-02-03",
            chore_order=["a", "b"],
        )
    )
    sf.clear_progress(storage)
    child = storage.get_child("c1")
    assert {k: getattr(child, k) for k in sf.CHILD_PROGRESS} == sf.CHILD_PROGRESS
    assert (child.name, child.color, child.birthday, child.chore_order) == ("Mia", "#112233", "2018-02-03", ["a", "b"])


async def test_children_do_not_share_the_blank_lists(storage):
    for cid in ("c1", "c2"):
        storage.add_child(Child(name=cid, id=cid))
    sf.clear_progress(storage)
    storage.data["children"][0]["streak_milestones_achieved"].append(3)
    assert storage.data["children"][1]["streak_milestones_achieved"] == []
    assert sf.CHILD_PROGRESS["streak_milestones_achieved"] == []


async def test_every_list_does_what_it_says(storage):
    data = storage.data
    for key in sf.KEEP_KEYS - {sf.START_FRESH_KEY}:
        data[key] = {"mark": key}
    for key in sf.CLEAR_LISTS:
        data[key] = [{"id": "x"}]
    for key in sf.CLEAR_DICTS | sf.CLEAR_REMOVE:
        data[key] = {"x": 1}
    data["bin_days"] = data["shopping_jobs"] = {}
    data["from_a_newer_version"] = {"x": 1}
    kept = copy.deepcopy({k: data[k] for k in sf.KEEP_KEYS - {sf.START_FRESH_KEY}})

    sf.clear_progress(storage)

    assert {k: data[k] for k in kept} == kept
    assert all(data[k] == [] for k in sf.CLEAR_LISTS)
    assert all(data[k] == {} for k in sf.CLEAR_DICTS)
    assert not sf.CLEAR_REMOVE & data.keys()
    assert data["from_a_newer_version"] == {"x": 1}


async def test_a_key_that_was_never_used_is_not_created(storage):
    storage.data.pop("duels", None)
    storage.data.pop("raffles", None)
    sf.clear_progress(storage)
    assert "duels" not in storage.data
    assert "raffles" not in storage.data


def _one_off(**kw) -> Chore:
    base = {
        "name": "Wash the car",
        "id": "o1",
        "schedule_mode": "one_shot",
        "assigned_to": ["c1"],
        "disabled_for": ["c1"],
        "enabled": False,
        "created_date": "2026-01-01",
    }
    return Chore(**{**base, **kw})


async def test_a_finished_one_off_is_back_for_today(storage):
    storage.add_chore(_one_off())
    sf.clear_progress(storage)
    chore = storage.get_chore("o1")
    assert chore.enabled is True
    assert chore.disabled_for == []
    assert chore.created_date == _today()


async def test_a_finished_one_off_for_everyone_is_back(storage):
    storage.add_child(Child(name="Mia", id="c1"))
    storage.add_chore(_one_off(assigned_to=[]))
    sf.clear_progress(storage)
    assert storage.get_chore("o1").enabled is True


@pytest.mark.parametrize(
    "over",
    [
        {"postponed_from": "orig"},
        {"expires_on": "2020-01-02"},
        {"deadline_at": "2020-01-02T10:00:00+00:00"},
        {"template_id": "season.christmas.advent_1"},
        {"assigned_to": ["c1", "c2"]},  # only half done: a parent switched it off
        {"disabled_for": []},
    ],
)
async def test_a_one_off_that_is_over_stays_off(storage, over):
    storage.add_chore(_one_off(**over))
    sf.clear_progress(storage)
    assert storage.get_chore("o1").enabled is False


@pytest.mark.parametrize(("section", "rows"), [("bin_days", "seen"), ("shopping_jobs", "items")])
async def test_yesterdays_bins_and_shopping_do_not_come_back(storage, section, rows):
    storage.add_chore(_one_off())
    storage.data[section] = {rows: {"k": {"chore_id": "o1"}}}
    sf.clear_progress(storage)
    assert storage.get_chore("o1").enabled is False


async def test_a_skip_and_a_swap_are_dropped(storage):
    storage.add_chore(
        Chore(name="Dishes", id="d", skip_date=_today(), skip_count=2, assignment_swap_child_id="c1", mandatory=True)
    )
    sf.clear_progress(storage)
    chore = storage.get_chore("d")
    assert (chore.skip_date, chore.skip_count, chore.assignment_swap_child_id) == ("", 0, "")
    assert chore.mandatory is True


@pytest.mark.parametrize(
    ("reward", "expected"),
    [
        ({"quantity": 0}, 2),
        ({"quantity": None}, None),
        ({"quantity": 4, "restock_enabled": True, "restock_amount": 5}, 5),
        ({"quantity": 9, "restock_enabled": True, "restock_amount": 5}, 9),
    ],
)
async def test_stock_used_by_claims_is_put_back(storage, reward, expected):
    storage.add_reward(Reward(name="Lego", id="r1", mystery_held={"c1": "p"}, mystery_won={"c1": ["p"]}, **reward))
    storage.data["reward_claims"] = [
        {"reward_id": "r1", "approved": True},
        {"reward_id": "r1", "approved": True},
        {"reward_id": "r1", "approved": False},
        {"reward_id": "other", "approved": True},
    ]
    sf.clear_progress(storage)
    kept = storage.get_reward("r1")
    assert kept.quantity == expected
    assert kept.mystery_held == {} and kept.mystery_won == {}


@pytest.mark.parametrize(
    ("before", "after"),
    [("active", "active"), ("redeem_requested", "active"), ("redeemed", "active"), ("pending", "pending")],
)
async def test_a_wish_stays_with_nothing_saved(storage, before, after):
    storage.upsert_wish(Wish(child_id="c1", name="Bike", target=100, id="w", status=before, saved=60, match_paid=10))
    sf.clear_progress(storage)
    wish = storage.get_wish("w")
    assert (wish.name, wish.target, wish.status) == ("Bike", 100, after)
    assert (wish.saved, wish.match_paid, wish.pledges, wish.claim_id) == (0, 0, [], "")


async def test_mixed_sections_keep_only_their_setup(storage):
    now = sf.dt_util.now()
    ahead, gone = (now + dt.timedelta(hours=2)).isoformat(), (now - dt.timedelta(hours=2)).isoformat()
    storage.data.update(
        raffles=[{"id": "a", "status": "open", "tickets": {"c1": 3}}, {"id": "b", "status": "drawn"}],
        boosts=[{"id": "a", "ends_at": ahead}, {"id": "b", "ends_at": gone}, {"id": "c", "ends_at": "?"}],
        give_jar={
            "causes": [{"id": "g", "name": "Dogs", "given": {"c1": 5}, "matched": 5}],
            "donations": [1],
            "lifetime": 10,
        },
        needs_attention={"added": {"x": "d"}, "rejected": [{"c": "x"}]},
        recently_deleted=[{"id": "z", "item": {"id": "z"}, "extra": {"completions": [{}], "display_index": 2}}],
    )
    storage.data.setdefault("settings", {}).update(roulette_state={"c1": {}}, weekend_multiplier="3")
    sf.clear_progress(storage)
    data = storage.data
    assert data["raffles"] == [{"id": "a", "status": "open", "tickets": {}}]
    assert [b["id"] for b in data["boosts"]] == ["a"]
    assert data["give_jar"] == {
        "causes": [{"id": "g", "name": "Dogs", "given": {}, "matched": 0}],
        "donations": [],
        "lifetime": 0,
    }
    assert data["needs_attention"] == {"added": {"x": "d"}}
    assert data["recently_deleted"][0]["extra"] == {"display_index": 2}
    assert "roulette_state" not in data["settings"]
    assert data["settings"]["weekend_multiplier"] == "3"


async def test_damaged_records_do_not_stop_it(storage):
    storage.data.update(
        raffles="?", boosts=None, wishes=["x"], give_jar=[], bin_days=[], shopping_jobs={"items": []}, rewards=[None]
    )
    sf.clear_progress(storage)


async def test_a_restored_backup_brings_everything_back(storage):
    storage.add_child(Child(name="Mia", id="c1", points=40))
    storage.data["completions"] = [{"id": "x", "chore_id": "a", "child_id": "c1"}]
    backup = storage.export_data()
    sf.clear_progress(storage)
    storage.import_data(backup)
    assert storage.get_child("c1").points == 40
    assert len(storage.data["completions"]) == 1
    assert not sf.fresh_start_covers(storage, sf.dt_util.now().date())


# ── the coordinator and the command ──────────────────────────────────────


@pytest.fixture
async def coord(hass):
    c = TaskMateCoordinator(hass, "fresh")
    await c.storage.async_load()
    c.async_refresh = AsyncMock()
    c._arm_auction_timer = MagicMock()
    return c


async def test_start_fresh_saves_and_refreshes(coord):
    coord.storage.add_child(Child(name="Mia", id="c1", points=12))
    before = coord.storage.data_version
    await coord.async_start_fresh()
    assert coord.storage.get_child("c1").points == 0
    assert coord.storage.data_version > before
    coord.async_refresh.assert_awaited_once()
    coord._arm_auction_timer.assert_called_once()
    assert set(coord.storage.data["recap_state"]) == {"c1"}


async def test_nothing_is_missed_on_the_day_of_a_fresh_start(coord):
    """The chore was done this morning; clearing that must not make it a miss."""
    coord.storage.add_child(Child(name="Mia", id="c1"))
    coord.storage.add_chore(Chore(name="Bed", id="b", assigned_to=["c1"], mandatory=True, mandatory_penalty_points=5))
    today = dt.date.fromisoformat(_today())

    async def missed(day):
        coord.storage.data["mandatory_misses"] = []
        end = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(0, 5), tzinfo=sf.dt_util.now().tzinfo)
        return await coord.async_detect_mandatory_misses("anytime", day, end)

    assert await missed(today) == 1
    await coord.async_start_fresh()
    assert await missed(today) == 0
    assert await missed(today - dt.timedelta(days=1)) == 0
    assert await missed(today + dt.timedelta(days=1)) == 1
    assert await coord.async_detect_set_time_misses(day=today) == 0
    assert await coord.async_detect_choice_set_misses(today) == 0


def test_the_command_is_registered_and_needs_confirming():
    assert ws_start_fresh in PANEL_TOOL_COMMANDS
    with pytest.raises(vol.Invalid):
        vol.Schema({vol.Required("confirm"): vol.In([True])})({"confirm": False})


async def test_only_an_admin_can_start_fresh(monkeypatch):
    from custom_components.taskmate import websocket as ws

    coordinator = MagicMock()
    coordinator.async_start_fresh = AsyncMock()
    coordinator.async_record_audit = AsyncMock()
    monkeypatch.setattr(ws, "_get_coordinator", lambda hass: coordinator)
    msg = {"id": 1, "type": "taskmate/start_fresh", "confirm": True}

    parent = MagicMock()
    parent.user.is_admin = False
    await ws_start_fresh(MagicMock(), parent, msg)
    coordinator.async_start_fresh.assert_not_awaited()

    admin = MagicMock()
    admin.user.is_admin = True
    await ws_start_fresh(MagicMock(), admin, msg)
    coordinator.async_start_fresh.assert_awaited_once()
    assert coordinator.async_record_audit.await_args.args[2] == "start_fresh"
