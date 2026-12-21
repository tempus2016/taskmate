"""Skill tracks: chores belong to a skill, approved completions level it up."""

from __future__ import annotations

import datetime as dt
from datetime import UTC
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import voluptuous as vol

from custom_components.taskmate import sensor as sensor_module
from custom_components.taskmate import websocket as ws
from custom_components.taskmate import websocket_skills as ws_skills
from custom_components.taskmate.coord_skills import skill_level_for
from custom_components.taskmate.errors import TaskMateError
from custom_components.taskmate.models import MAX_SKILLS, SKILL_LEVEL_STEPS, Chore, ChoreCompletion

from .test_completion_eligibility import _make_system, run

WED = dt.datetime(2024, 3, 20, 12, 0, 0, tzinfo=UTC)


def _at(offset=0):
    return WED + dt.timedelta(days=offset)


def _system(skill=True, level=0, **chore_kw):
    """A family with one child and one chore, on a Kitchen skill unless ``skill`` is False."""
    coord, storage, mod = _make_system()
    coord.notifications = AsyncMock()
    coord.notifications._has_outstanding_chores_today = lambda _cid: True
    coord.hass.bus = MagicMock()
    coord.badges = None
    chore_kw.setdefault("requires_approval", False)
    with patch.object(mod.dt_util, "now", return_value=WED):
        kid = run(coord.async_add_child("Mia"))
        chore = run(coord.async_add_chore("Wash up", points=5, **chore_kw))
        chore.created_date = "2024-01-01"
        kitchen = None
        if skill:
            kitchen = run(coord.async_save_skill("Kitchen", "mdi:silverware-fork-knife"))
            chore.skill_id = kitchen["id"]
            chore.skill_level = level
        run(coord.async_update_chore(chore))
    return coord, storage, mod, kid, storage.get_chore(chore.id), kitchen


def _complete(coord, mod, chore, kid, offset=0, **kw):
    with patch.object(mod.dt_util, "now", return_value=_at(offset)):
        return run(coord.async_complete_chore(chore.id, kid.id, **kw))


def _approve(coord, mod, comp, offset=0):
    with patch.object(mod.dt_util, "now", return_value=_at(offset)):
        run(coord.async_approve_chore(comp.id))


def _reject(coord, mod, comp, offset=0):
    coord._async_notify_rejected = AsyncMock()
    with patch.object(mod.dt_util, "now", return_value=_at(offset)):
        run(coord.async_reject_chore(comp.id))


def _common(coord, mod):
    coord.data = run(coord._async_update_data())
    return sensor_module._compute_common(coord)


def _chore_record(coord, mod, chore_id):
    with patch.object(mod.dt_util, "now", return_value=WED):
        records = sensor_module._build_chores_list(coord, _common(coord, mod))
    return next(r for r in records if r["id"] == chore_id)


def _child_summary(coord, mod, child_id):
    with patch.object(mod.dt_util, "now", return_value=WED):
        summary = sensor_module._build_children_summary(coord, _common(coord, mod))
    return next(c for c in summary if c["id"] == child_id)


class TestLevels:
    def test_the_fixed_steps(self):
        assert SKILL_LEVEL_STEPS == (5, 15, 30, 60, 100)
        assert [skill_level_for(n) for n in (0, 4, 5, 14, 15, 29, 30, 59, 60, 99, 100, 500)] == [
            0,
            0,
            1,
            1,
            2,
            2,
            3,
            3,
            4,
            4,
            5,
            5,
        ]


class TestOffUntilASkillExists:
    def test_nothing_is_stored_or_counted(self):
        coord, storage, mod, kid, chore, _ = _system(skill=False)
        comp = _complete(coord, mod, chore, kid)
        assert comp.approved
        assert "skill_id" not in comp.to_dict()
        assert "skills" not in storage._data
        assert "skill_progress" not in storage._data
        assert "skill_id" not in chore.to_dict()
        assert "skill_level" not in chore.to_dict()

    def test_old_data_loads_without_a_skill(self):
        chore = Chore.from_dict({"name": "Make bed", "points": 2})
        assert chore.skill_id == "" and chore.skill_level == 0
        comp = ChoreCompletion.from_dict({"chore_id": "a", "child_id": "b", "completed_at": WED.isoformat()})
        assert comp.skill_id == ""

    def test_the_sensors_gain_nothing(self):
        coord, _storage, mod, kid, chore, _ = _system(skill=False)
        _complete(coord, mod, chore, kid)
        record = _chore_record(coord, mod, chore.id)
        assert "skill_id" not in record and "skill_level" not in record
        assert "skills" not in _child_summary(coord, mod, kid.id)
        assert coord.skills() == []
        assert coord.skill_progress_state() == {}

    def test_a_skill_that_does_not_exist_is_dropped_on_save(self):
        coord, storage, mod, _kid, chore, _ = _system(skill=False)
        chore.skill_id = "nope"
        chore.skill_level = 3
        with patch.object(mod.dt_util, "now", return_value=WED):
            run(coord.async_update_chore(chore))
        stored = storage.get_chore(chore.id)
        assert stored.skill_id == "" and stored.skill_level == 0

    def test_needs_level_is_clamped(self):
        assert Chore.from_dict({"name": "x", "skill_id": "s", "skill_level": 99}).skill_level == len(SKILL_LEVEL_STEPS)
        assert Chore.from_dict({"name": "x", "skill_id": "s", "skill_level": -1}).skill_level == 0
        assert Chore.from_dict({"name": "x", "skill_id": "s", "skill_level": "junk"}).skill_level == 0


class TestCounting:
    def test_an_approved_completion_counts_once_and_is_stamped(self):
        coord, storage, mod, kid, chore, kitchen = _system()
        comp = _complete(coord, mod, chore, kid)
        assert comp.approved
        assert storage.get_skill_count(kid.id, kitchen["id"]) == 1
        stored = next(c for c in storage.get_completions() if c.id == comp.id)
        assert stored.skill_id == kitchen["id"]

    def test_a_pending_completion_does_not_count_until_approved(self):
        coord, storage, mod, kid, chore, kitchen = _system(requires_approval=True)
        comp = _complete(coord, mod, chore, kid)
        assert not comp.approved
        assert storage.get_skill_count(kid.id, kitchen["id"]) == 0
        _approve(coord, mod, comp)
        assert storage.get_skill_count(kid.id, kitchen["id"]) == 1

    def test_no_points_are_attached(self):
        coord, storage, mod, kid, chore, kitchen = _system()
        storage.set_skill_count(kid.id, kitchen["id"], 4)
        _complete(coord, mod, chore, kid)
        assert coord.skill_level(kid.id, kitchen["id"]) == 1
        assert storage.get_child(kid.id).points == 5  # the chore's own points, nothing for the level

    def test_a_rejection_takes_the_count_back_and_the_level_follows(self):
        coord, storage, mod, kid, chore, kitchen = _system()
        storage.set_skill_count(kid.id, kitchen["id"], 4)
        comp = _complete(coord, mod, chore, kid)
        assert coord.skill_level(kid.id, kitchen["id"]) == 1
        _reject(coord, mod, comp)
        assert storage.get_skill_count(kid.id, kitchen["id"]) == 4
        assert coord.skill_level(kid.id, kitchen["id"]) == 0

    def test_undoing_an_approval_takes_it_back_and_a_new_approval_counts_again(self):
        coord, storage, mod, kid, chore, kitchen = _system(requires_approval=True)
        comp = _complete(coord, mod, chore, kid)
        _approve(coord, mod, comp)
        with patch.object(mod.dt_util, "now", return_value=WED):
            run(coord.async_undo_chore_approval(comp.id))
        assert storage.get_skill_count(kid.id, kitchen["id"]) == 0
        assert "skill_progress" not in storage._data
        assert next(c for c in storage.get_completions() if c.id == comp.id).skill_id == ""
        _approve(coord, mod, comp)
        assert storage.get_skill_count(kid.id, kitchen["id"]) == 1

    def test_rejecting_a_pending_completion_changes_nothing(self):
        coord, storage, mod, kid, chore, kitchen = _system(requires_approval=True)
        storage.set_skill_count(kid.id, kitchen["id"], 7)
        _reject(coord, mod, _complete(coord, mod, chore, kid))
        assert storage.get_skill_count(kid.id, kitchen["id"]) == 7

    def test_counted_per_child(self):
        coord, storage, mod, kid, chore, kitchen = _system()
        with patch.object(mod.dt_util, "now", return_value=WED):
            sib = run(coord.async_add_child("Leo"))
        _complete(coord, mod, chore, kid)
        assert storage.get_skill_count(sib.id, kitchen["id"]) == 0

    def test_a_parent_done_for_everyone_tick_counts_for_nobody(self):
        coord, storage, mod, _kid, chore, _kitchen = _system()
        with patch.object(mod.dt_util, "now", return_value=WED):
            comp = run(coord.async_parent_complete_chore(chore.id))
        assert comp.child_id == "__parent__"
        assert "skill_progress" not in storage._data

    def test_an_adult_profile_earns_levels_too(self):
        coord, storage, mod, _kid, chore, kitchen = _system(requires_approval=True)
        with patch.object(mod.dt_util, "now", return_value=WED):
            mum = run(coord.async_add_child("Mum", is_adult=True))
        comp = _complete(coord, mod, chore, mum)
        assert comp.approved
        assert storage.get_skill_count(mum.id, kitchen["id"]) == 1

    def test_a_chore_moved_to_another_skill_keeps_what_it_earned(self):
        coord, storage, mod, kid, chore, kitchen = _system()
        first = _complete(coord, mod, chore, kid)
        with patch.object(mod.dt_util, "now", return_value=WED):
            pets = run(coord.async_save_skill("Pets"))
            chore.skill_id = pets["id"]
            run(coord.async_update_chore(chore))
        _complete(coord, mod, chore, kid, 1)
        assert storage.get_skill_counts(kid.id) == {kitchen["id"]: 1, pets["id"]: 1}
        # Taking the first approval back comes off Kitchen, where it was counted.
        _reject(coord, mod, first, 1)
        assert storage.get_skill_counts(kid.id) == {pets["id"]: 1}

    def test_deleting_the_chore_keeps_the_progress(self):
        coord, storage, mod, kid, chore, kitchen = _system()
        _complete(coord, mod, chore, kid)
        with patch.object(mod.dt_util, "now", return_value=WED):
            run(coord.async_remove_chore(chore.id))
        assert storage.get_skill_count(kid.id, kitchen["id"]) == 1

    def test_deleting_the_child_drops_their_progress(self):
        coord, storage, mod, kid, chore, _kitchen = _system()
        _complete(coord, mod, chore, kid)
        storage.remove_skill_progress_for_child(kid.id)
        assert "skill_progress" not in storage._data

    def test_old_history_is_not_counted(self):
        coord, storage, mod, kid, chore, _ = _system(skill=False)
        _complete(coord, mod, chore, kid)
        with patch.object(mod.dt_util, "now", return_value=WED):
            kitchen = run(coord.async_save_skill("Kitchen"))
            chore.skill_id = kitchen["id"]
            run(coord.async_update_chore(chore))
        assert storage.get_skill_count(kid.id, kitchen["id"]) == 0


class TestNeedsLevel:
    def test_the_chore_is_shut_until_the_level_is_reached(self):
        coord, storage, mod, kid, chore, kitchen = _system(level=1)
        with patch.object(mod.dt_util, "now", return_value=WED):
            assert coord.skill_locked(chore, kid.id)
            assert not coord.is_chore_available_for_child(chore, kid.id)
            assert coord.chore_next_open(chore, kid.id) is None
        assert _complete(coord, mod, chore, kid) is None
        storage.set_skill_count(kid.id, kitchen["id"], 5)
        with patch.object(mod.dt_util, "now", return_value=WED):
            assert not coord.skill_locked(chore, kid.id)
            assert coord.is_chore_available_for_child(chore, kid.id)
        assert _complete(coord, mod, chore, kid).approved

    def test_a_chore_with_a_skill_but_no_level_is_never_locked(self):
        coord, _storage, mod, kid, chore, _ = _system()
        with patch.object(mod.dt_util, "now", return_value=WED):
            assert coord.is_chore_available_for_child(chore, kid.id)

    def test_a_level_without_a_skill_is_dropped(self):
        coord, storage, mod, _kid, chore, _ = _system()
        chore.skill_id = ""
        chore.skill_level = 4
        with patch.object(mod.dt_util, "now", return_value=WED):
            run(coord.async_update_chore(chore))
        assert storage.get_chore(chore.id).skill_level == 0

    def test_a_locked_mandatory_chore_is_not_a_miss_until_it_unlocks(self):
        coord, storage, mod, kid, chore, kitchen = _system(level=1)
        chore.mandatory = True
        with patch.object(mod.dt_util, "now", return_value=WED):
            run(coord.async_update_chore(chore))
            assert run(coord.async_detect_mandatory_misses("anytime", _at(-1).date())) == 0
            run(coord.async_set_skill_level(kid.id, kitchen["id"], 1))
            assert run(coord.async_detect_mandatory_misses("anytime", _at(-1).date())) == 1
        assert [m.child_id for m in storage.get_mandatory_misses()] == [kid.id]


class TestManagingSkills:
    def test_add_rename_and_the_default_icon(self):
        coord, storage, _mod, _kid, _chore, kitchen = _system()
        assert kitchen["name"] == "Kitchen" and kitchen["icon"] == "mdi:silverware-fork-knife"
        renamed = run(coord.async_save_skill("  Cooking  ", "", kitchen["id"]))
        assert renamed == {"id": kitchen["id"], "name": "Cooking", "icon": "mdi:star-four-points"}
        assert storage.get_skills() == [renamed]

    def test_a_name_is_needed_and_the_reason_is_named(self):
        coord, _storage, _mod, _kid, _chore, _ = _system(skill=False)
        with pytest.raises(TaskMateError) as err:
            run(coord.async_save_skill("   "))
        assert err.value.translation_key == "skill_name_required"
        with pytest.raises(TaskMateError) as err:
            run(coord.async_save_skill("Pets", "", "nope"))
        assert err.value.translation_key == "skill_not_found"

    def test_at_most_twelve(self):
        coord, storage, _mod, _kid, _chore, _ = _system(skill=False)
        for n in range(MAX_SKILLS):
            run(coord.async_save_skill(f"Skill {n}"))
        with pytest.raises(TaskMateError) as err:
            run(coord.async_save_skill("One too many"))
        assert err.value.translation_key == "skill_limit_reached"
        assert len(storage.get_skills()) == MAX_SKILLS == 12

    def test_deleting_a_skill_clears_progress_and_frees_its_chores(self):
        coord, storage, mod, kid, chore, kitchen = _system(level=2)
        storage.set_skill_count(kid.id, kitchen["id"], 3)
        with patch.object(mod.dt_util, "now", return_value=WED):
            assert run(coord.async_delete_skill(kitchen["id"])) == 1
            stored = storage.get_chore(chore.id)
            assert stored.skill_id == "" and stored.skill_level == 0
            assert coord.is_chore_available_for_child(stored, kid.id)
        assert "skills" not in storage._data
        assert "skill_progress" not in storage._data
        with pytest.raises(TaskMateError):
            run(coord.async_delete_skill(kitchen["id"]))

    def test_taking_back_an_approval_counted_on_a_deleted_skill_is_harmless(self):
        coord, storage, mod, kid, chore, kitchen = _system()
        comp = _complete(coord, mod, chore, kid)
        with patch.object(mod.dt_util, "now", return_value=WED):
            run(coord.async_delete_skill(kitchen["id"]))
        _reject(coord, mod, comp)
        assert "skill_progress" not in storage._data

    def test_a_parent_sets_a_level_by_hand(self):
        coord, storage, _mod, kid, _chore, kitchen = _system()
        assert run(coord.async_set_skill_level(kid.id, kitchen["id"], 3)) == 30
        assert coord.skill_level(kid.id, kitchen["id"]) == 3
        # The level the child already has: their progress towards the next is kept.
        storage.set_skill_count(kid.id, kitchen["id"], 41)
        assert run(coord.async_set_skill_level(kid.id, kitchen["id"], 3)) == 41
        assert run(coord.async_set_skill_level(kid.id, kitchen["id"], 0)) == 0
        assert "skill_progress" not in storage._data
        with pytest.raises(TaskMateError):
            run(coord.async_set_skill_level("nope", kitchen["id"], 1))
        with pytest.raises(TaskMateError):
            run(coord.async_set_skill_level(kid.id, "nope", 1))


class TestWhatTheCardsAndPanelRead:
    def test_the_chore_record_carries_the_skill_and_the_level_only_when_set(self):
        coord, _storage, mod, _kid, chore, kitchen = _system()
        record = _chore_record(coord, mod, chore.id)
        assert record["skill_id"] == kitchen["id"]
        assert "skill_level" not in record
        chore.skill_level = 2
        with patch.object(mod.dt_util, "now", return_value=WED):
            run(coord.async_update_chore(chore))
        assert _chore_record(coord, mod, chore.id)["skill_level"] == 2

    def test_a_child_carries_only_counts_above_zero(self):
        coord, storage, mod, kid, chore, kitchen = _system()
        assert "skills" not in _child_summary(coord, mod, kid.id)
        _complete(coord, mod, chore, kid)
        assert _child_summary(coord, mod, kid.id)["skills"] == {kitchen["id"]: 1}
        # Progress on a skill that no longer exists is not published.
        storage.set_skill_count(kid.id, "gone", 9)
        assert _child_summary(coord, mod, kid.id)["skills"] == {kitchen["id"]: 1}

    def test_the_panel_snapshot_keys(self):
        assert "skills" in ws._CHORE_MANAGER_STATE_KEYS
        assert "skill_progress" not in ws._CHORE_MANAGER_STATE_KEYS

    def test_the_settings_commands_are_admin_only(self):
        src = Path(ws_skills.__file__).read_text(encoding="utf-8")
        assert len(ws_skills.SKILL_COMMANDS) == 3
        assert src.count("@_admin_only") == 3
        assert "SKILL_COMMANDS" in Path(ws.__file__).read_text(encoding="utf-8")

    def test_the_editor_fields_are_accepted_and_bounded(self):
        assert {"skill_id", "skill_level"} <= ws._CHORE_EDITABLE_FIELDS
        schema = vol.Schema(ws._chore_payload_schema(require_name=False))
        assert schema({"skill_id": "abc", "skill_level": 5}) == {"skill_id": "abc", "skill_level": 5}
        with pytest.raises(vol.Invalid):
            schema({"skill_level": len(SKILL_LEVEL_STEPS) + 1})
        with pytest.raises(vol.Invalid):
            schema({"skill_level": -1})

    def test_the_overview_stays_under_the_cap_with_every_skill_levelled(self):
        """Twelve skills, every child at the top of each: about 20 bytes a skill a child."""
        from .test_sensor_attributes import _assert_slice_under_limit, _stress_coordinator

        coord = _stress_coordinator()
        ids = [s["id"] for s in coord.skills()]
        assert len(ids) == MAX_SKILLS
        coord.skill_counts_for_child = MagicMock(return_value=dict.fromkeys(ids, 100))
        common = sensor_module._compute_common(coord)
        children = sensor_module._build_children_summary(coord, common)
        assert children[0]["skills"] == dict.fromkeys(ids, 100)
        _assert_slice_under_limit("taskmate_overview", {"children": children})

    def test_a_skill_id_is_short(self):
        coord, _storage, _mod, _kid, _chore, kitchen = _system()
        assert len(kitchen["id"]) == 8
