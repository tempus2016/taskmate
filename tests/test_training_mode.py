"""Training mode: a child's first N approved goes at a chore are for learning."""

from __future__ import annotations

import datetime as dt
from datetime import UTC
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import voluptuous as vol

from custom_components.taskmate import sensor as sensor_module
from custom_components.taskmate import websocket as ws
from custom_components.taskmate.errors import TaskMateError
from custom_components.taskmate.models import MAX_TRAINING_TIMES, Chore, ChoreCompletion

from .test_completion_eligibility import _make_system, run

WED = dt.datetime(2024, 3, 20, 12, 0, 0, tzinfo=UTC)


def _at(offset=0, hour=12):
    return (WED + dt.timedelta(days=offset)).replace(hour=hour)


def _system(training=3, **chore_kw):
    coord, storage, mod = _make_system()
    coord.notifications = AsyncMock()
    coord.notifications._has_outstanding_chores_today = lambda _cid: True
    coord.hass.bus = MagicMock()
    coord.badges = None
    chore_kw.setdefault("requires_approval", False)
    with patch.object(mod.dt_util, "now", return_value=WED):
        kid = run(coord.async_add_child("Leo"))
        chore = run(coord.async_add_chore("Load the dishwasher", points=8, **chore_kw))
        chore.created_date = "2024-01-01"
        chore.training_times = training
        run(coord.async_update_chore(chore))
    return coord, storage, mod, kid, chore


def _complete(coord, mod, chore, kid, offset=0, **kw):
    with patch.object(mod.dt_util, "now", return_value=_at(offset)):
        return run(coord.async_complete_chore(chore.id, kid.id, **kw))


def _approve(coord, mod, comp, offset=0):
    with patch.object(mod.dt_util, "now", return_value=_at(offset)):
        run(coord.async_approve_chore(comp.id))


def _reject(coord, mod, comp, offset=0, event="taskmate_chore_rejected"):
    coord._async_notify_rejected = AsyncMock()
    with patch.object(mod.dt_util, "now", return_value=_at(offset)):
        run(coord.async_reject_chore(comp.id, event=event))


def _record(coord, mod):
    """The chore as the chores sensor carries it."""
    with patch.object(mod.dt_util, "now", return_value=WED):
        coord.data = run(coord._async_update_data())
        return sensor_module._build_chores_list(coord, sensor_module._compute_common(coord))[0]


class TestOffByDefault:
    def test_a_chore_without_training_behaves_as_before(self):
        coord, storage, mod, kid, chore = _system(training=0)
        comp = _complete(coord, mod, chore, kid)
        assert comp.approved and not comp.training
        assert "training" not in comp.to_dict()
        assert "chore_training" not in storage._data
        assert "training_times" not in chore.to_dict()

    def test_old_data_loads_with_training_off(self):
        chore = Chore.from_dict({"name": "Make bed", "points": 2})
        assert chore.training_times == 0
        comp = ChoreCompletion.from_dict({"chore_id": "a", "child_id": "b", "completed_at": WED.isoformat()})
        assert comp.training is False

    def test_the_number_is_clamped(self):
        assert Chore.from_dict({"name": "x", "training_times": 99}).training_times == MAX_TRAINING_TIMES
        assert Chore.from_dict({"name": "x", "training_times": -2}).training_times == 0
        assert Chore.from_dict({"name": "x", "training_times": "junk"}).training_times == 0

    def test_the_chores_sensor_gains_nothing(self):
        coord, _storage, mod, _kid, _chore = _system(training=0)
        assert "training" not in _record(coord, mod)


class TestWhileLearning:
    def test_a_no_approval_chore_still_waits_for_a_parent(self):
        coord, storage, mod, kid, chore = _system()
        comp = _complete(coord, mod, chore, kid)
        assert not comp.approved and comp.training
        assert storage.get_child(kid.id).points == 0

    def test_approval_pays_full_points_and_counts(self):
        coord, storage, mod, kid, chore = _system()
        comp = _complete(coord, mod, chore, kid)
        _approve(coord, mod, comp)
        assert storage.get_child(kid.id).points == 8
        assert coord.training_done(chore, kid.id) == 1
        assert coord.chore_in_training(chore, kid)

    def test_after_n_approvals_the_chore_behaves_as_set_up(self):
        coord, storage, mod, kid, chore = _system(training=2)
        for day in (0, 1):
            _approve(coord, mod, _complete(coord, mod, chore, kid, day), day)
        assert not coord.chore_in_training(chore, storage.get_child(kid.id))
        comp = _complete(coord, mod, chore, kid, 2)
        assert comp.approved and not comp.training
        assert coord.training_done(chore, kid.id) == 2

    def test_counted_per_child(self):
        coord, storage, mod, kid, chore = _system(training=1)
        with patch.object(mod.dt_util, "now", return_value=WED):
            sib = run(coord.async_add_child("Mia"))
        _approve(coord, mod, _complete(coord, mod, chore, kid))
        assert not coord.chore_in_training(chore, kid)
        assert coord.chore_in_training(chore, sib)
        assert not _complete(coord, mod, chore, sib).approved

    def test_a_parent_ticking_it_for_the_child_counts(self):
        coord, _storage, mod, kid, chore = _system()
        comp = _complete(coord, mod, chore, kid, as_parent=True)
        assert comp.approved and comp.training
        assert coord.training_done(chore, kid.id) == 1

    def test_an_adult_is_never_in_training(self):
        coord, storage, mod, kid, chore = _system()
        kid.is_adult = True
        storage.update_child(kid)
        assert not coord.chore_in_training(chore, kid)
        assert _complete(coord, mod, chore, kid).approved

    def test_the_auto_approve_timer_leaves_it_alone(self):
        coord, storage, mod, kid, chore = _system()
        storage.set_setting("auto_approve_hours", 1)
        _complete(coord, mod, chore, kid)
        with patch.object(mod.dt_util, "now", return_value=_at(2)):
            assert coord.overdue_completions() == []

    def test_a_sibling_cannot_check_it(self):
        coord, storage, mod, kid, chore = _system()
        with patch.object(mod.dt_util, "now", return_value=WED):
            big = run(coord.async_add_child("Mia"))
        storage.set_setting("sibling_check_enabled", True)
        storage.set_setting("sibling_check_pairs", {big.id: [kid.id]})
        _complete(coord, mod, chore, kid)
        assert coord.sibling_checks_for_child(big.id) == []

    def test_undoing_an_approval_takes_the_count_back(self):
        coord, _storage, mod, kid, chore = _system()
        comp = _complete(coord, mod, chore, kid)
        _approve(coord, mod, comp)
        with patch.object(mod.dt_util, "now", return_value=WED):
            run(coord.async_undo_chore_approval(comp.id))
        assert coord.training_done(chore, kid.id) == 0


class TestNotQuite:
    def test_a_rejection_does_not_count_and_costs_nothing(self):
        coord, storage, mod, kid, chore = _system()
        comp = _complete(coord, mod, chore, kid)
        _reject(coord, mod, comp)
        assert coord.training_done(chore, kid.id) == 0
        assert storage.get_child(kid.id).points == 0
        assert storage.get_completions() == []

    def test_a_rejection_never_raises_a_mandatory_miss(self):
        coord, _storage, mod, kid, chore = _system()
        coord.async_recheck_mandatory_miss = AsyncMock()
        _reject(coord, mod, _complete(coord, mod, chore, kid), 1)
        coord.async_recheck_mandatory_miss.assert_not_awaited()

    def test_outside_training_a_rejection_is_rechecked_as_before(self):
        coord, _storage, mod, kid, chore = _system(training=0, requires_approval=True)
        coord.async_recheck_mandatory_miss = AsyncMock()
        _reject(coord, mod, _complete(coord, mod, chore, kid), 1)
        coord.async_recheck_mandatory_miss.assert_awaited_once()

    def test_the_day_of_a_rejected_go_does_not_break_the_streak(self):
        coord, _storage, mod, kid, chore = _system()
        _reject(coord, mod, _complete(coord, mod, chore, kid, -1), -1)
        # Last approved completion two days ago, the learning go yesterday.
        last = (WED.date() - dt.timedelta(days=2)).isoformat()
        assert coord._unprotected_missed_days(last, WED.date(), kid) == []

    def test_without_training_that_day_is_missed(self):
        coord, _storage, mod, kid, chore = _system(training=0, requires_approval=True)
        _reject(coord, mod, _complete(coord, mod, chore, kid, -1), -1)
        last = (WED.date() - dt.timedelta(days=2)).isoformat()
        assert coord._unprotected_missed_days(last, WED.date(), kid) == [WED.date() - dt.timedelta(days=1)]

    def test_the_chores_own_streak_survives_a_rejected_go(self):
        coord, storage, mod, kid, chore = _system(training=5)
        for day in (-3, -2, 0):
            _complete(coord, mod, chore, kid, day)
        _reject(coord, mod, _complete(coord, mod, chore, kid, -1), -1)
        with patch.object(mod.dt_util, "now", return_value=WED):
            streaks = coord.chore_streaks(storage.get_children(), storage.get_chores(), storage.get_completions())
        assert streaks[kid.id] == {chore.id: 3}

    def test_a_childs_own_undo_is_not_a_learning_try(self):
        coord, _storage, mod, kid, chore = _system()
        _reject(coord, mod, _complete(coord, mod, chore, kid, -1), -1, event="taskmate_chore_undone")
        assert not coord.is_training_try_day(kid.id, WED.date() - dt.timedelta(days=1))


class TestRestartAndSwitchOff:
    def test_restart_for_one_child(self):
        coord, _storage, mod, kid, chore = _system(training=1)
        _approve(coord, mod, _complete(coord, mod, chore, kid))
        assert not coord.chore_in_training(chore, kid)
        assert run(coord.async_restart_training(chore.id, kid.id)) == 1
        assert coord.chore_in_training(chore, kid)

    def test_restart_for_everyone(self):
        coord, _storage, mod, kid, chore = _system(training=1)
        with patch.object(mod.dt_util, "now", return_value=WED):
            sib = run(coord.async_add_child("Mia"))
        _approve(coord, mod, _complete(coord, mod, chore, kid))
        _approve(coord, mod, _complete(coord, mod, chore, sib))
        assert run(coord.async_restart_training(chore.id)) == 2

    def test_restart_names_the_reason_when_training_is_off(self):
        coord, _storage, _mod, kid, chore = _system(training=0)
        with pytest.raises(TaskMateError) as err:
            run(coord.async_restart_training(chore.id, kid.id))
        assert err.value.translation_key == "chore_training_off"
        with pytest.raises(TaskMateError):
            run(coord.async_restart_training("nope"))

    def test_switching_training_off_drops_the_counts(self):
        coord, storage, mod, kid, chore = _system()
        _approve(coord, mod, _complete(coord, mod, chore, kid))
        chore.training_times = 0
        with patch.object(mod.dt_util, "now", return_value=WED):
            run(coord.async_update_chore(chore))
        assert storage.get_training(chore.id, kid.id)["done"] == 0
        assert storage.get_training(chore.id, kid.id)["tries"] == [WED.date().isoformat()]

    def test_deleting_the_chore_or_child_drops_the_progress(self):
        coord, storage, mod, kid, chore = _system()
        _approve(coord, mod, _complete(coord, mod, chore, kid))
        storage.remove_training_for_child(kid.id)
        assert "chore_training" not in storage._data
        storage.set_training(chore.id, kid.id, 2, [])
        storage.remove_training_for_chore(chore.id)
        assert "chore_training" not in storage._data


class TestWhatTheCardsAndPanelRead:
    def _record(self, coord, mod):
        return _record(coord, mod)

    def test_the_sensor_lists_only_children_still_learning(self):
        coord, _storage, mod, kid, chore = _system(training=2)
        with patch.object(mod.dt_util, "now", return_value=WED):
            sib = run(coord.async_add_child("Mia"))
        _approve(coord, mod, _complete(coord, mod, chore, kid))
        assert self._record(coord, mod)["training"] == {"times": 2, "done": {kid.id: 1, sib.id: 0}}
        _approve(coord, mod, _complete(coord, mod, chore, kid, 1), 1)
        assert self._record(coord, mod)["training"] == {"times": 2, "done": {sib.id: 0}}

    def test_nothing_once_everyone_has_finished(self):
        coord, _storage, mod, kid, chore = _system(training=1)
        _approve(coord, mod, _complete(coord, mod, chore, kid))
        assert "training" not in self._record(coord, mod)

    def test_the_reference_picture_rides_along(self):
        coord, storage, mod, _kid, chore = _system()
        chore.reference_image_url = "/api/taskmate/image/abc.jpg"
        storage.update_chore(chore)
        with patch.object(sensor_module.images, "sign_image_url", side_effect=lambda _h, url: url + "?sig"):
            training = self._record(coord, mod)["training"]
        assert training["reference_image_url"] == "/api/taskmate/image/abc.jpg?sig"

    def test_the_panel_gets_the_counts_only_for_training_chores(self):
        coord, storage, mod, kid, chore = _system()
        _approve(coord, mod, _complete(coord, mod, chore, kid))
        stored = next(c for c in storage.data["chores"] if c["id"] == chore.id)
        assert ws._chore_for_panel(coord, stored)["training_done"] == {kid.id: 1}
        assert "training_done" not in ws._chore_for_panel(coord, {"id": "other", "name": "x"})

    def test_the_restart_command_is_for_chore_managers(self):
        assert ws.WS_RESTART_CHORE_TRAINING == "taskmate/restart_chore_training"
        assert ws._ws_restart_chore_training in ws._COMMANDS
        src = Path(ws.__file__).read_text(encoding="utf-8")
        start = src.index('vol.Required("type"): WS_RESTART_CHORE_TRAINING')
        assert src[start : src.index("async def", start)].count("@_chore_manager") == 1

    def test_the_editor_field_is_accepted_and_bounded(self):
        assert "training_times" in ws._CHORE_EDITABLE_FIELDS
        schema = vol.Schema(ws._chore_payload_schema(require_name=False))
        assert schema({"training_times": 3})["training_times"] == 3
        with pytest.raises(vol.Invalid):
            schema({"training_times": MAX_TRAINING_TIMES + 1})
