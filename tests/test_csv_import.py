"""CSV import of chores and rewards."""

from __future__ import annotations

import asyncio
import copy
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.taskmate import csv_import, websocket, websocket_panel_tools
from custom_components.taskmate.const import DOMAIN
from custom_components.taskmate.coordinator import TaskMateCoordinator
from custom_components.taskmate.csv_import import (
    MAX_FILE_CHARS,
    MAX_ROWS,
    async_import_csv,
    guess_mapping,
    parse_csv,
    plan_import,
    read_how_often,
)
from custom_components.taskmate.models import Child, Chore, Reward
from custom_components.taskmate.storage import TaskMateStorage

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday"]


def run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


@pytest.fixture
def coord():
    hass = MagicMock()
    hass.config.language = "en"
    storage = TaskMateStorage(hass, "test_entry")
    storage._store = MagicMock()
    storage._store.async_load = AsyncMock(return_value=None)
    storage._store.async_save = AsyncMock()
    storage._store.async_delay_save = MagicMock()
    run(storage.async_load())
    c = object.__new__(TaskMateCoordinator)
    c.hass = hass
    c.storage = storage
    c.async_refresh = AsyncMock()
    c._publish_chore_to_calendars = AsyncMock()
    storage.add_child(Child(name="Mia", id="k1"))
    storage.add_child(Child(name="Leo", id="k2"))
    storage.add_chore(Chore(name="Feed the cat", points=5, id="c1"))
    storage.add_reward(Reward(name="Ice cream", cost=30, id="r1"))
    return c


CHORES = (
    "Name,Points,Who,How often,Icon\r\n"
    "Feed the dog,5,Mia,Daily,mdi:dog\r\n"
    "Hoover the stairs,15,Leo,Sat,\r\n"
    "Wash the car,20,Sam,Weekly,\r\n"
    "feed the CAT,5,Leo,Daily,\r\n"
)


def _by_name(plan):
    return {row["name"]: row for row in plan["rows"]}


def _codes(row):
    return [reason["code"] for reason in row["reasons"]]


# ── Reading the file ─────────────────────────────────────────────────────────


def test_byte_order_mark_is_stripped():
    parsed = parse_csv("\ufeffname,points\nA,1\n")
    assert parsed["headers"] == ["name", "points"]
    assert parsed["rows"] == [(2, ["A", "1"])]


def test_semicolons_are_accepted():
    parsed = parse_csv("name;points;who\nTidy, then dust;5;Mia\n")
    assert parsed["headers"] == ["name", "points", "who"]
    assert parsed["rows"] == [(2, ["Tidy, then dust", "5", "Mia"])]


def test_quoted_fields_keep_their_separators_quotes_and_line_breaks():
    parsed = parse_csv('name,points\n"Tidy, then ""dust""",5\n"Two\nlines",3\n')
    assert parsed["rows"] == [(2, ['Tidy, then "dust"', "5"]), (3, ["Two lines", "3"])]


def test_a_quoted_semicolon_in_the_header_does_not_pick_the_separator():
    assert parse_csv('"a;b;c",points\nX,1\n')["headers"] == ["a;b;c", "points"]


def test_blank_rows_are_dropped_and_rows_keep_their_spreadsheet_number():
    parsed = parse_csv("name\n\nA\n,,\nB\n")
    assert parsed["rows"] == [(3, ["A"]), (5, ["B"])]


def test_control_characters_are_removed_from_cells():
    assert parse_csv("name\nA\x00B\x07C\tD\n")["rows"] == [(2, ["AB C D"])]


@pytest.mark.parametrize("content", ["", "   \n\n", "name,points\n", "\ufeff"])
def test_a_file_with_no_rows_is_refused(content):
    assert parse_csv(content) == {"problem": "empty"}


def test_a_file_over_the_size_limit_is_refused_before_it_is_read():
    assert parse_csv("name\n" + "x" * MAX_FILE_CHARS)["problem"] == "too_big"


def test_500_rows_pass_and_501_are_refused():
    assert MAX_ROWS == 500
    head = "name\n"
    assert len(parse_csv(head + "".join(f"Chore {i}\n" for i in range(500)))["rows"]) == 500
    refused = parse_csv(head + "".join(f"Chore {i}\n" for i in range(501)))
    assert refused == {"problem": "too_many_rows", "count": 501, "max": 500}


def test_text_that_is_not_a_string_is_refused():
    assert parse_csv(None) == {"problem": "unreadable"}


# ── Matching columns ─────────────────────────────────────────────────────────


def test_columns_are_matched_by_name_whatever_the_case_or_order():
    assert guess_mapping("chores", ["Icon", "HOW OFTEN", "Assigned To", "Task", "pts", "Notes"]) == {
        "name": 3,
        "points": 4,
        "who": 2,
        "how_often": 1,
        "icon": 0,
    }
    assert guess_mapping("rewards", ["Reward", "Price"]) == {"name": 0, "cost": 1}


def test_an_unknown_column_is_left_for_the_mapping_step(coord):
    plan = plan_import(coord, "chores", "Aufgabe,Punkte\nFeed the dog,5\n")
    assert plan["problem"] == "no_name_column"
    assert plan["headers"] == ["Aufgabe", "Punkte"] and plan["rows"] == []
    plan = plan_import(coord, "chores", "Aufgabe,Punkte\nFeed the dog,5\n", {"name": 0, "points": 1})
    assert "problem" not in plan
    assert plan["rows"][0]["name"] == "Feed the dog" and plan["rows"][0]["cells"]["points"] == "5"


def test_a_chosen_column_that_is_not_in_the_file_counts_as_not_chosen(coord):
    plan = plan_import(coord, "chores", "name\nFeed the dog\n", {"name": 0, "points": 9, "who": True, "icon": "2"})
    assert plan["mapping"] == {"name": 0, "points": -1, "who": -1, "how_often": -1, "icon": -1}
    assert plan["rows"][0]["status"] == "ok"


def test_rewards_need_a_cost_column(coord):
    assert plan_import(coord, "rewards", "name\nCinema\n")["problem"] == "no_cost_column"


def test_unknown_kind_is_refused(coord):
    with pytest.raises(ValueError):
        plan_import(coord, "children", "name\nA\n")


# ── "How often" ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", ("specific_days", [], "weekly")),
        ("Daily", ("specific_days", [], "weekly")),
        ("every day", ("specific_days", [], "weekly")),
        ("Sat", ("specific_days", ["saturday"], "weekly")),
        ("Wed, Mon and Fri", ("specific_days", ["monday", "wednesday", "friday"], "weekly")),
        ("tues/thurs", ("specific_days", ["tuesday", "thursday"], "weekly")),
        ("Weekdays", ("specific_days", WEEKDAYS, "weekly")),
        ("weekend", ("specific_days", ["saturday", "sunday"], "weekly")),
        ("mon tue wed thu fri sat sun", ("specific_days", [], "weekly")),
        ("Weekly", ("recurring", [], "weekly")),
        ("Fortnightly", ("recurring", [], "every_2_weeks")),
        ("Every-2-weeks", ("recurring", [], "every_2_weeks")),
        ("monthly", ("recurring", [], "monthly")),
        ("Quarterly", ("recurring", [], "every_3_months")),
        ("every 6 months", ("recurring", [], "every_6_months")),
        ("every other day", ("recurring", [], "every_2_days")),
        ("Every 10 days", ("recurring", [], "every_10_days")),
        ("every 1 day", ("specific_days", [], "weekly")),
        ("Once", ("one_shot", [], "weekly")),
        ("one_off", ("one_shot", [], "weekly")),
    ],
)
def test_how_often_words(text, expected):
    assert read_how_often(text) == expected


@pytest.mark.parametrize("text", ["sometimes", "every 999 days", "every 0 days", "mon, never", "=1+1", "yearly"])
def test_how_often_not_understood(text):
    assert read_how_often(text) is None


# ── The check ────────────────────────────────────────────────────────────────


def test_check_marks_each_row_ok_changed_or_skipped(coord):
    plan = plan_import(coord, "chores", CHORES)
    rows = _by_name(plan)
    assert rows["Feed the dog"]["status"] == "ok" and rows["Feed the dog"]["reasons"] == []
    assert rows["Hoover the stairs"]["status"] == "ok"
    assert rows["Wash the car"]["status"] == "changed"
    assert rows["Wash the car"]["reasons"] == [{"code": "no_child_unassigned", "name": "Sam"}]
    assert rows["feed the CAT"]["status"] == "skipped" and _codes(rows["feed the CAT"]) == ["exists"]
    assert (plan["add"], plan["changed"], plan["skipped"]) == (3, 1, 1)
    assert [row["row"] for row in plan["rows"]] == [2, 3, 4, 5]
    assert rows["Wash the car"]["cells"] == {"points": "20", "who": "Sam", "how_often": "Weekly", "icon": ""}


def test_check_writes_nothing(coord):
    before = copy.deepcopy(coord.storage._data)
    coord.storage._store.async_delay_save.reset_mock()
    plan = plan_import(coord, "chores", CHORES)
    assert plan["add"] == 3
    assert coord.storage._data == before
    coord.storage._store.async_delay_save.assert_not_called()
    coord.async_refresh.assert_not_called()


def test_a_name_listed_twice_is_imported_once(coord):
    plan = plan_import(coord, "chores", "name\nTidy room\n  tidy ROOM \nTidy room\n")
    assert [row["status"] for row in plan["rows"]] == ["ok", "skipped", "skipped"]
    assert _codes(plan["rows"][1]) == ["duplicate"]


def test_a_row_with_no_name_is_skipped(coord):
    plan = plan_import(coord, "chores", "name,points\n,5\n")
    assert plan["rows"][0]["status"] == "skipped" and _codes(plan["rows"][0]) == ["no_name"]


def test_a_long_name_is_cut_and_said_so(coord):
    plan = plan_import(coord, "chores", "name\n" + "x" * 250 + "\n")
    assert plan["rows"][0]["status"] == "changed"
    assert plan["rows"][0]["reasons"] == [{"code": "name_cut", "max": 200}]
    assert len(plan["_items"][0]["name"]) == 200


@pytest.mark.parametrize(
    ("cell", "used", "flagged"),
    [
        ("5", 5, False),
        ("", 10, False),
        (" 12 ", 12, False),
        ("5.0", 5, False),
        ("0", 0, False),
        ("2.5", 3, True),
        ("2,5", 3, True),
        ("lots", 10, True),
        ("-4", 0, True),
        ("99999", 10000, True),
        ("1,000", 10, True),
        ("=5+5", 10, True),
        ("1e3", 10, True),
    ],
)
def test_points_are_a_whole_number_in_range(coord, cell, used, flagged):
    plan = plan_import(coord, "chores", f'name,points\nDust,"{cell}"\n')
    row = plan["rows"][0]
    assert plan["_items"][0]["points"] == used
    assert row["cells"]["points"] == str(used)
    assert (_codes(row) == ["points_changed"]) is flagged
    if flagged:
        assert row["reasons"][0]["used"] == used


def test_who_matches_children_by_name(coord):
    content = 'name,who\nA,mia\nB,Mia & Leo\nC,everyone\nD,\nE,"Leo, Sam"\nF,Sam and Alex\nG,LEO; leo\nH,All\n'
    plan = plan_import(coord, "chores", content)
    items = {item["name"]: item for item in plan["_items"]}
    assert items["A"]["assigned_to"] == ["k1"]
    assert items["B"]["assigned_to"] == ["k1", "k2"]
    for everyone in ("C", "D", "H"):
        assert items[everyone]["assigned_to"] == [] and items[everyone]["assignment_mode"] == "everyone"
    assert items["E"]["assigned_to"] == ["k2"] and items["E"]["assignment_mode"] == "everyone"
    assert _by_name(plan)["E"]["reasons"] == [{"code": "no_child", "name": "Sam"}]
    assert items["F"]["assigned_to"] == [] and items["F"]["assignment_mode"] == "unassigned"
    assert _by_name(plan)["F"]["reasons"] == [{"code": "no_child_unassigned", "name": "Sam, Alex"}]
    assert items["G"]["assigned_to"] == ["k2"]


def test_a_child_whose_name_holds_and_is_matched_whole(coord):
    coord.storage.add_child(Child(name="Ant and Dec", id="k3"))
    plan = plan_import(coord, "chores", "name,who\nA,ant and dec\n")
    assert plan["_items"][0]["assigned_to"] == ["k3"] and plan["rows"][0]["status"] == "ok"


def test_how_often_not_understood_becomes_every_day(coord):
    plan = plan_import(coord, "chores", "name,how often\nDust,whenever\n")
    assert plan["rows"][0]["reasons"] == [{"code": "bad_how_often", "value": "whenever"}]
    assert plan["_items"][0]["schedule_mode"] == "specific_days" and plan["_items"][0]["due_days"] == []


@pytest.mark.parametrize(
    "icon", ["home", "mdi:", "mdi:a b", "javascript:alert(1)", "<img src=x>", "/local/x.png", "mdi:" + "a" * 90]
)
def test_an_icon_that_is_not_an_mdi_name_is_not_used(coord, icon):
    plan = plan_import(coord, "chores", f'name,icon\nDust,"{icon}"\n')
    assert plan["_items"][0]["icon"] == ""
    assert _codes(plan["rows"][0]) == ["bad_icon"]


def test_an_mdi_icon_is_kept(coord):
    plan = plan_import(coord, "chores", "name,icon\nDust,MDI:Broom\n")
    assert plan["_items"][0]["icon"] == "mdi:broom" and plan["rows"][0]["status"] == "ok"


@pytest.mark.parametrize(
    ("cell", "code"),
    [
        ("", "no_cost"),
        ("free", "bad_cost"),
        ("2.5", "bad_cost"),
        ("-1", "bad_cost"),
        ("1000001", "bad_cost"),
        ("1,000", "bad_cost"),
        ("=A1*2", "bad_cost"),
        ("50%", "bad_cost"),
    ],
)
def test_a_reward_without_a_usable_cost_is_skipped(coord, cell, code):
    plan = plan_import(coord, "rewards", f'name,cost\nCinema,"{cell}"\n')
    assert plan["rows"][0]["status"] == "skipped" and _codes(plan["rows"][0]) == [code]
    assert plan["_items"] == []


def test_reward_costs_are_plain_numbers(coord):
    plan = plan_import(coord, "rewards", "Reward;Price\nCinema;120\nPark;0\nBook;25.0\nice CREAM;10\n")
    assert [(i["name"], i["cost"]) for i in plan["_items"]] == [("Cinema", 120), ("Park", 0), ("Book", 25)]
    assert all(set(item) == {"name", "cost", "row"} for item in plan["_items"])
    assert _codes(plan["rows"][3]) == ["exists"]


def test_long_cells_are_shortened_in_the_answer(coord):
    plan = plan_import(coord, "chores", "name,who\nDust," + "z" * 500 + "\n")
    assert len(plan["rows"][0]["cells"]["who"]) == 80
    assert len(plan["rows"][0]["reasons"][0]["name"]) == 80


# ── The import ───────────────────────────────────────────────────────────────


def test_import_creates_the_chores_with_one_refresh(coord):
    result = run(async_import_csv(coord, "chores", CHORES))
    assert (result["added"], result["skipped"], result["changed"]) == (3, 1, 1)
    assert "_items" not in result
    chores = {chore.name: chore for chore in coord.storage.get_chores()}
    assert set(chores) == {"Feed the cat", "Feed the dog", "Hoover the stairs", "Wash the car"}
    dog = chores["Feed the dog"]
    assert (dog.points, dog.assigned_to, dog.schedule_mode, dog.due_days, dog.icon) == (
        5,
        ["k1"],
        "specific_days",
        [],
        "mdi:dog",
    )
    assert dog.assignment_mode == "everyone" and dog.requires_approval is True
    stairs = chores["Hoover the stairs"]
    assert (stairs.points, stairs.assigned_to, stairs.due_days) == (15, ["k2"], ["saturday"])
    car = chores["Wash the car"]
    assert (car.schedule_mode, car.recurrence, car.assigned_to, car.assignment_mode) == (
        "recurring",
        "weekly",
        [],
        "unassigned",
    )
    # The chore that was already there is untouched.
    assert chores["Feed the cat"].id == "c1" and chores["Feed the cat"].points == 5
    coord.async_refresh.assert_awaited_once()


def test_import_goes_through_the_coordinators_own_add_calls(coord):
    coord.async_add_chore = AsyncMock(side_effect=TaskMateCoordinator.async_add_chore.__get__(coord))
    coord.async_add_reward = AsyncMock(side_effect=TaskMateCoordinator.async_add_reward.__get__(coord))
    run(async_import_csv(coord, "chores", CHORES))
    run(async_import_csv(coord, "rewards", "name,cost\nCinema,120\nPark,40\n"))
    assert coord.async_add_chore.await_count == 3 and coord.async_add_reward.await_count == 2
    for call in (*coord.async_add_chore.await_args_list, *coord.async_add_reward.await_args_list):
        assert call.kwargs["refresh"] is False
    assert coord.async_refresh.await_count == 2


def test_import_creates_rewards_with_fixed_costs(coord):
    result = run(async_import_csv(coord, "rewards", "name,cost\nCinema,120\nIce cream,5\nPark,\n"))
    assert (result["added"], result["skipped"]) == (1, 2)
    rewards = {reward.name: reward for reward in coord.storage.get_rewards()}
    assert rewards["Cinema"].cost == 120 and rewards["Ice cream"].cost == 30
    assert "Park" not in rewards
    coord.async_refresh.assert_awaited_once()


def test_importing_the_same_file_twice_adds_nothing_the_second_time(coord):
    run(async_import_csv(coord, "chores", CHORES))
    coord.async_refresh.reset_mock()
    again = run(async_import_csv(coord, "chores", CHORES))
    assert (again["added"], again["skipped"]) == (0, 4)
    assert len(coord.storage.get_chores()) == 4
    coord.async_refresh.assert_not_called()


def test_a_file_with_a_problem_adds_nothing(coord):
    before = copy.deepcopy(coord.storage._data)
    for content in (
        "",
        "name\n" + "x\n" * 0,
        "task name here\nDust\n",
        "name\n" + "".join(f"C{i}\n" for i in range(501)),
    ):
        result = run(async_import_csv(coord, "chores", content))
        assert result["added"] == 0 and result["problem"]
    assert coord.storage._data == before
    coord.async_refresh.assert_not_called()


def test_what_was_created_is_refreshed_even_if_a_later_row_fails(coord):
    real = TaskMateCoordinator.async_add_chore.__get__(coord)
    calls = []

    async def flaky(**kwargs):
        calls.append(kwargs["name"])
        if len(calls) == 2:
            raise RuntimeError("boom")
        return await real(**kwargs)

    coord.async_add_chore = flaky
    with pytest.raises(RuntimeError):
        run(async_import_csv(coord, "chores", CHORES))
    assert "Feed the dog" in {chore.name for chore in coord.storage.get_chores()}
    coord.async_refresh.assert_awaited_once()


def test_a_formula_looking_name_is_stored_as_plain_text(coord):
    run(async_import_csv(coord, "chores", 'name,points\n"=HYPERLINK(""http://x"",""hi"")",5\n'))
    assert '=HYPERLINK("http://x","hi")' in {chore.name for chore in coord.storage.get_chores()}


def test_full_500_row_file_is_imported_with_one_refresh(coord):
    content = "name,points\n" + "".join(f"Chore {i},{i % 20}\n" for i in range(500))
    result = run(async_import_csv(coord, "chores", content))
    assert result["added"] == 500 and len(result["rows"]) == 500
    coord.async_refresh.assert_awaited_once()


# ── Nothing changes for an install that never imports ────────────────────────


def test_import_adds_no_storage_keys_and_no_settings(coord):
    keys = set(coord.storage._data)
    run(async_import_csv(coord, "chores", CHORES))
    assert set(coord.storage._data) == keys
    # An imported chore is an ordinary chore: the same fields as one added by hand.
    by_hand = run(coord.async_add_chore(name="By hand"))
    imported = next(c for c in coord.storage.get_chores() if c.name == "Hoover the stairs")
    assert set(imported.to_dict()) == set(by_hand.to_dict())


# ── Panel commands ───────────────────────────────────────────────────────────


def _ws_env(coord, admin=True):
    hass = MagicMock()
    hass.data = {DOMAIN: {"entry": coord}}
    conn = MagicMock()
    conn.user = SimpleNamespace(is_admin=admin, id="u1", name="Parent")
    coord.async_record_audit = AsyncMock()
    return hass, conn


def test_preview_command_answers_without_writing_or_auditing(coord):
    hass, conn = _ws_env(coord)
    before = copy.deepcopy(coord.storage._data)
    msg = {"id": 1, "type": "taskmate/import/csv_preview", "kind": "chores", "content": CHORES}
    run(websocket_panel_tools.ws_import_csv_preview(hass, conn, msg))
    sent = conn.send_result.call_args.args[1]
    assert sent["add"] == 3 and sent["headers"][0] == "Name" and "_items" not in sent
    assert coord.storage._data == before
    coord.async_record_audit.assert_not_called()
    assert websocket_panel_tools.WS_IMPORT_CSV_PREVIEW in websocket._AUDIT_EXCLUDE


def test_import_command_imports_and_is_audited(coord):
    hass, conn = _ws_env(coord)
    msg = {"id": 1, "type": "taskmate/import/csv", "kind": "rewards", "content": "name,cost\nCinema,120\n"}
    run(websocket_panel_tools.ws_import_csv(hass, conn, msg))
    assert conn.send_result.call_args.args[1]["added"] == 1
    coord.async_record_audit.assert_awaited_once()
    assert websocket_panel_tools.WS_IMPORT_CSV not in websocket._AUDIT_EXCLUDE


@pytest.mark.parametrize("command", ["ws_import_csv_preview", "ws_import_csv"])
def test_both_commands_are_admin_only(coord, command):
    hass, conn = _ws_env(coord, admin=False)
    # Not even a parent who may manage chores: an import is admin work.
    coord.storage.user_manages_chores = lambda user_id: True
    before = copy.deepcopy(coord.storage._data)
    msg = {"id": 1, "type": "x", "kind": "chores", "content": CHORES}
    run(getattr(websocket_panel_tools, command)(hass, conn, msg))
    conn.send_result.assert_not_called()
    assert conn.send_error.call_args.args[1] == "unauthorized"
    assert coord.storage._data == before


def test_commands_are_registered():
    for command in (websocket_panel_tools.ws_import_csv_preview, websocket_panel_tools.ws_import_csv):
        assert command in websocket_panel_tools.PANEL_TOOL_COMMANDS


def test_command_schema_limits_the_column_choices():
    import voluptuous as vol

    schema = vol.Schema(websocket_panel_tools._IMPORT_PAYLOAD)
    base = {"kind": "chores", "content": "name\nA\n"}
    schema({**base, "mapping": {"name": 0, "points": -1}})
    schema({**base, "mapping": None})
    for bad in ({"description": 0}, {"name": 99}, {"name": "0"}, {"name": -2}, [0, 1]):
        with pytest.raises(vol.Invalid):
            schema({**base, "mapping": bad})
    with pytest.raises(vol.Invalid):
        schema({**base, "kind": "children"})
    with pytest.raises(vol.Invalid):
        schema({**base, "content": ["name"]})


def test_fields_match_the_spec():
    assert csv_import.FIELDS == {
        "chores": ("name", "points", "who", "how_often", "icon"),
        "rewards": ("name", "cost"),
    }
