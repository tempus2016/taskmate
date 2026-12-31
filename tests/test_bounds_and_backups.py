"""Amounts, exports and restored backups stay within what TaskMate can hold and show."""

from __future__ import annotations

import json

import pytest

from custom_components.taskmate.const import MAX_POINTS_PER_ACTION
from custom_components.taskmate.coord_ai_photo_check import _already_seen
from custom_components.taskmate.csv_export import escape_cell
from custom_components.taskmate.models import Child, _clamp_int

from .test_inspections import _approved, _system, run

MARKUP = '<img src=x onerror="x">'


def test_huge_amounts_are_held_to_the_limit():
    async def go():
        coord = await _system()
        coord.storage.add_child(Child(name="Mia", id="c1"))
        await coord.async_add_points("c1", 10**40)
        assert coord.get_child("c1").points == MAX_POINTS_PER_ACTION
        await coord.async_remove_points("c1", 10**40)
        assert coord.get_child("c1").points == 0

    run(go())
    assert _clamp_int(float("inf"), 0, 5) == 0


@pytest.mark.parametrize(
    ("text", "cell"),
    [
        ("Tidy room", "Tidy room"),
        ("a; b", "a; b"),
        ("5 - 3 = 2", "5 - 3 = 2"),
        ("=1+1", "'=1+1"),
        ("  =1+1", "'  =1+1"),
        ("ok;=1+1", "ok;'=1+1"),
        ('ok; "=1+1', "ok; \"'=1+1"),
        ("ok\t@SUM(A1)", "ok\t'@SUM(A1)"),
        ("ok\n+1", "ok\n'+1"),
    ],
)
def test_text_after_another_separator_is_not_a_formula(text, cell):
    assert escape_cell(text) == cell


def test_same_picture_again_is_noticed(tmp_path):
    new, ref, other = tmp_path / "a.jpg", tmp_path / "b.jpg", tmp_path / "c.jpg"
    new.write_bytes(b"12345")
    ref.write_bytes(b"12345")
    other.write_bytes(b"12346")
    assert _already_seen(new, [other, ref])
    assert not _already_seen(new, [other, tmp_path / "gone.jpg"])


def test_backup_with_wrong_shapes_still_loads():
    async def go():
        coord = await _system()
        await _approved(coord)
        good = coord.storage.export_data()
        for bad in ("text", 7, ["x"], {"a": "b"}, None):
            data = json.loads(json.dumps(good, default=str))
            for key in (
                "last_completed",
                "chore_steps",
                "career_score_history",
                "season_points",
                "recently_deleted",
                "raffles",
                "templates",
                "team_joins",
                "custom_sounds",
                "daily_progress",
            ):
                data[key] = bad
            coord.storage.import_data(data)
            assert len(coord.storage.get_children()) == 1
            child = coord.storage.get_children()[0]
            chore = coord.storage.get_chores()[0]
            coord.storage.get_last_completed(chore.id, child.id)
            assert coord.storage.get_career_score_history(child.id) == []
            assert coord.recently_deleted() == []
            assert coord.storage.get_custom_templates() == []
            await coord._async_update_data()

    run(go())


def test_backup_templates_and_raffles_get_the_same_checks_as_a_pack():
    async def go():
        coord = await _system()
        data = coord.storage.export_data()
        data["templates"] = [
            {"id": "t1", "name": "Morning", "icon": "mdi:x", "chores": [{"name": "Bed", "points": MARKUP, "evil": 1}]}
        ]
        data["raffles"] = [{"id": "r1", "name": "Trip", "ticket_cost": MARKUP, "max_tickets": MARKUP, "tickets": 3}]
        coord.storage.import_data(data)
        (tpl,) = coord.storage.get_custom_templates()
        assert tpl["chores"] == [{"name": "Bed", "points": 10}]
        (raffle,) = coord.storage._data["raffles"]
        assert (raffle["ticket_cost"], raffle["max_tickets"], raffle["tickets"]) == (0, 0, {})

    run(go())


def test_recently_deleted_comes_back_checked_and_still_restores():
    async def go():
        coord = await _system()
        _child, chore, completion = await _approved(coord)
        await coord.async_remove_chore(chore.id)
        data = json.loads(json.dumps(coord.storage.export_data(), default=str))
        entry = data["recently_deleted"][0]
        entry["item"]["points"] = MARKUP
        entry["extra"]["completions"][0]["photo_url"] = "https://example.test/x.jpg"
        data["recently_deleted"].append({"kind": "chore", "id": "z", "item": "nope"})
        coord.storage.import_data(data)
        # Checked along with the live records, but not among them.
        assert coord.storage.get_chores() == []
        assert coord.storage.get_completions() == []
        (kept,) = coord.storage._data["recently_deleted"]
        assert kept["item"]["points"] == 0
        assert kept["extra"]["completions"][0]["photo_url"] == ""
        await coord.async_restore_deleted("chore", chore.id)
        assert [c.id for c in coord.storage.get_chores()] == [chore.id]
        assert [c.id for c in coord.storage.get_completions()] == [completion.id]

    run(go())
