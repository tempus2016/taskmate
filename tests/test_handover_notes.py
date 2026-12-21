"""Handover notes: a note from the child finishing a shared chore to the next one.

On a chore that passes between children (rotation or first-come) with the
per-chore switch on, the child finishing can leave one short note. The next
note replaces it, a different child completing without one clears it, and a
parent can remove it. The text is a child's, shown to another child, so it
is cut to 140 characters and flattened to one plain line on the server.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from custom_components.taskmate import sensor as sensor_module
from custom_components.taskmate.const import HANDOVER_NOTE_MAX_LENGTH
from custom_components.taskmate.coord_handover import chore_hands_over
from custom_components.taskmate.errors import TaskMateError
from custom_components.taskmate.models import Chore, ChoreCompletion, clean_handover_note

from .test_first_come_shared_limit import _make_system, _now, run


def _system(mode="first_come", handover=True, daily_limit=5, **chore_kwargs):
    coord, storage, mod = _make_system()
    with patch.object(mod.dt_util, "now", return_value=_now()):
        mia = run(coord.async_add_child("Mia"))
        leo = run(coord.async_add_child("Leo"))
        chore = run(
            coord.async_add_chore(
                "Take the bins out",
                points=10,
                requires_approval=False,
                assignment_mode=mode,
                assigned_to=[mia.id, leo.id],
                daily_limit=daily_limit,
                **chore_kwargs,
            )
        )
        if handover:
            chore.handover_notes = True
            run(coord.async_update_chore(chore))
    return coord, storage, mod, chore, mia, leo


def _complete(coord, mod, chore, child_id, **kwargs):
    with patch.object(mod.dt_util, "now", return_value=_now()):
        return run(coord.async_complete_chore(chore.id, child_id, **kwargs))


def _record(coord, storage, chore):
    common = {"chores": storage.get_chores(), "hass": coord.hass}
    return {c["id"]: c for c in sensor_module._build_chores_list(coord, common)}[chore.id]


# ── cleaning ─────────────────────────────────────────────────────────────


def test_note_is_cut_to_140_characters():
    assert HANDOVER_NOTE_MAX_LENGTH == 140
    assert len(clean_handover_note("x" * 500)) == 140


def test_note_is_flattened_to_one_plain_line():
    assert clean_handover_note("  Bin bag\nroll\t is   empty \r\n") == "Bin bag roll is empty"
    assert clean_handover_note("a\x00b\x1bc\x7fd\u202ee\u2066f") == "abcdef"


def test_note_keeps_markup_as_text_and_emoji_joiners():
    assert clean_handover_note("<b>hi</b> & <script>") == "<b>hi</b> & <script>"
    family = "\U0001f468\u200d\U0001f469\u200d\U0001f467"
    assert clean_handover_note(family) == family


@pytest.mark.parametrize("value", [None, 5, ["a"], {"a": 1}, "", "   \n "])
def test_anything_but_text_is_no_note(value):
    assert clean_handover_note(value) == ""


# ── which chores hand over ───────────────────────────────────────────────


@pytest.mark.parametrize("mode", ["alternating", "random", "balanced", "first_come"])
def test_shared_modes_hand_over_when_switched_on(mode):
    assert chore_hands_over(Chore(name="c", assignment_mode=mode, handover_notes=True)) is True
    assert chore_hands_over(Chore(name="c", assignment_mode=mode)) is False


@pytest.mark.parametrize("mode", ["everyone", "unassigned"])
def test_other_modes_never_hand_over(mode):
    assert chore_hands_over(Chore(name="c", assignment_mode=mode, handover_notes=True)) is False


def test_switch_is_off_by_default_and_absent_on_old_data():
    assert Chore(name="c").handover_notes is False
    assert Chore.from_dict({"name": "c", "assignment_mode": "first_come"}).handover_notes is False
    assert Chore.from_dict({"name": "c", "handover_notes": "yes"}).handover_notes is False
    assert Chore.from_dict(Chore(name="c", handover_notes=True).to_dict()).handover_notes is True


# ── feature off = unchanged ──────────────────────────────────────────────


def test_switched_off_chore_ignores_a_note_and_stores_nothing():
    coord, storage, mod, chore, mia, _leo = _system(handover=False)
    coord.hass.bus = MagicMock()
    comp = _complete(coord, mod, chore, mia.id, handover_note="Lid is cracked")
    assert comp is not None and comp.handover_note == ""
    assert "handover_note" not in comp.to_dict()
    assert "handover_notes" not in storage._data
    assert coord.handover_notes_state() == []
    (data,) = [c.args[1] for c in coord.hass.bus.async_fire.call_args_list if c.args[0] == "taskmate_chore_completed"]
    assert "handover_note" not in data
    record = _record(coord, storage, chore)
    assert "handover" not in record and "handover_note" not in record


def test_everyone_chore_with_the_switch_left_on_stays_quiet():
    coord, storage, mod, chore, mia, _leo = _system(mode="everyone", daily_limit=1)
    comp = _complete(coord, mod, chore, mia.id, handover_note="Lid is cracked")
    assert comp.handover_note == ""
    assert "handover_notes" not in storage._data
    assert "handover" not in _record(coord, storage, chore)


def test_switched_on_without_a_note_adds_only_the_flag():
    coord, storage, mod, chore, mia, _leo = _system()
    comp = _complete(coord, mod, chore, mia.id)
    assert "handover_note" not in comp.to_dict()
    assert "handover_notes" not in storage._data
    record = _record(coord, storage, chore)
    assert record["handover"] is True and "handover_note" not in record


# ── writing, replacing, clearing ─────────────────────────────────────────


def test_note_is_stored_on_the_chore_and_the_completion():
    coord, storage, mod, chore, mia, _leo = _system()
    coord.hass.bus = MagicMock()
    comp = _complete(coord, mod, chore, mia.id, handover_note="  Bin bag roll\nis empty ")
    assert comp.handover_note == "Bin bag roll is empty"
    stored = next(c for c in storage.get_completions() if c.id == comp.id)
    assert stored.handover_note == "Bin bag roll is empty"
    note = coord.handover_note_for(storage.get_chore(chore.id))
    assert (note["text"], note["from"]) == ("Bin bag roll is empty", mia.id)
    assert _record(coord, storage, chore)["handover_note"] == {"text": "Bin bag roll is empty", "from": mia.id}
    (data,) = [c.args[1] for c in coord.hass.bus.async_fire.call_args_list if c.args[0] == "taskmate_chore_completed"]
    assert data["handover_note"] == "Bin bag roll is empty"


def test_over_long_note_is_cut_on_the_server_not_refused():
    coord, storage, mod, chore, mia, _leo = _system()
    comp = _complete(coord, mod, chore, mia.id, handover_note="y" * 1000)
    assert comp is not None and len(comp.handover_note) == 140
    assert len(_record(coord, storage, chore)["handover_note"]["text"]) == 140


def test_next_note_replaces_the_last():
    coord, storage, mod, chore, mia, leo = _system()
    _complete(coord, mod, chore, mia.id, handover_note="First")
    _complete(coord, mod, chore, leo.id, handover_note="Second")
    assert coord.handover_notes_state() == [
        {"chore_id": chore.id, "text": "Second", "from": leo.id, "at": coord.handover_notes_state()[0]["at"]}
    ]


def test_next_child_completing_without_a_note_clears_it():
    coord, storage, mod, chore, mia, leo = _system()
    _complete(coord, mod, chore, mia.id, handover_note="Lid is cracked")
    _complete(coord, mod, chore, leo.id)
    assert coord.handover_notes_state() == []
    assert "handover_note" not in _record(coord, storage, chore)


def test_writer_completing_again_leaves_their_note_for_the_next_child():
    coord, _storage, mod, chore, mia, _leo = _system()
    _complete(coord, mod, chore, mia.id, handover_note="Lid is cracked")
    assert _complete(coord, mod, chore, mia.id) is not None
    assert [n["text"] for n in coord.handover_notes_state()] == ["Lid is cracked"]


def test_refused_completion_changes_nothing():
    coord, _storage, mod, chore, mia, leo = _system(daily_limit=1)
    _complete(coord, mod, chore, mia.id, handover_note="Lid is cracked")
    assert _complete(coord, mod, chore, leo.id, handover_note="Mine now") is None
    assert [n["text"] for n in coord.handover_notes_state()] == ["Lid is cracked"]


def test_rotating_chore_takes_a_note_from_the_child_whose_turn_it_is():
    coord, storage, mod, chore, mia, leo = _system(mode="alternating", daily_limit=1)
    with patch.object(mod.dt_util, "now", return_value=_now()):
        (turn,) = coord._compute_active_children(storage.get_chore(chore.id))
    other = leo.id if turn == mia.id else mia.id
    assert _complete(coord, mod, chore, other, handover_note="Not my turn") is None
    assert coord.handover_notes_state() == []
    assert _complete(coord, mod, chore, turn, handover_note="Green bin next") is not None
    assert coord.handover_notes_state()[0]["from"] == turn


def test_undoing_the_completion_takes_its_note_back():
    coord, _storage, mod, chore, mia, _leo = _system()
    comp = _complete(coord, mod, chore, mia.id, handover_note="Lid is cracked")
    with patch.object(mod.dt_util, "now", return_value=_now()):
        run(coord.async_reject_chore(comp.id))
    assert coord.handover_notes_state() == []


def test_rejecting_another_completion_keeps_the_note():
    coord, _storage, mod, chore, mia, _leo = _system()
    _complete(coord, mod, chore, mia.id, handover_note="Lid is cracked")
    second = _complete(coord, mod, chore, mia.id)
    with patch.object(mod.dt_util, "now", return_value=_now()):
        run(coord.async_reject_chore(second.id))
    assert [n["text"] for n in coord.handover_notes_state()] == ["Lid is cracked"]


# ── parents ──────────────────────────────────────────────────────────────


def test_parent_can_remove_the_note():
    coord, storage, mod, chore, mia, _leo = _system()
    _complete(coord, mod, chore, mia.id, handover_note="Lid is cracked")
    assert run(coord.async_clear_handover_note(chore.id)) is True
    assert coord.handover_notes_state() == []
    assert "handover_note" not in _record(coord, storage, chore)
    assert run(coord.async_clear_handover_note(chore.id)) is False


def test_clearing_an_unknown_chore_names_the_reason():
    coord, *_ = _system()
    with pytest.raises(TaskMateError) as err:
        run(coord.async_clear_handover_note("nope"))
    assert err.value.translation_key == "chore_not_found"


def test_note_stays_in_history_after_it_is_cleared():
    coord, storage, mod, chore, mia, leo = _system()
    comp = _complete(coord, mod, chore, mia.id, handover_note="Lid is cracked")
    _complete(coord, mod, chore, leo.id)
    stored = next(c for c in storage.get_completions() if c.id == comp.id)
    assert stored.handover_note == "Lid is cracked"
    assert stored.child_note_fields() == {"handover_note": "Lid is cracked"}


# ── housekeeping ─────────────────────────────────────────────────────────


def test_switching_it_off_hides_the_note():
    coord, storage, mod, chore, mia, _leo = _system()
    _complete(coord, mod, chore, mia.id, handover_note="Lid is cracked")
    stored = storage.get_chore(chore.id)
    stored.handover_notes = False
    with patch.object(mod.dt_util, "now", return_value=_now()):
        run(coord.async_update_chore(stored))
    assert coord.handover_notes_state() == []
    record = _record(coord, storage, chore)
    assert "handover" not in record and "handover_note" not in record


def test_deleting_the_writer_or_the_chore_drops_the_note():
    coord, storage, mod, chore, mia, _leo = _system()
    _complete(coord, mod, chore, mia.id, handover_note="Lid is cracked")
    with patch.object(mod.dt_util, "now", return_value=_now()):
        run(coord.async_remove_child(mia.id))
    assert storage._data["handover_notes"] == {}

    coord, storage, mod, chore, mia, _leo = _system()
    _complete(coord, mod, chore, mia.id, handover_note="Lid is cracked")
    with patch.object(mod.dt_util, "now", return_value=_now()):
        run(coord.async_remove_chore(chore.id))
    assert storage._data["handover_notes"] == {}


def test_stored_note_is_cleaned_again_when_loaded():
    comp = ChoreCompletion.from_dict(
        {"chore_id": "c", "child_id": "k", "completed_at": _now().isoformat(), "handover_note": "a\nb" + "z" * 500}
    )
    assert comp.handover_note.startswith("a b") and len(comp.handover_note) == 140
    assert ChoreCompletion.from_dict({"chore_id": "c", "child_id": "k"}).handover_note == ""


# ── read-aloud ───────────────────────────────────────────────────────────


def test_read_aloud_says_there_is_a_note_but_never_what_it_says():
    coord, storage, mod, chore, mia, leo = _system()
    _complete(coord, mod, chore, mia.id, handover_note="SECRET WORDS")
    coord.get_due_chores_for_child = MagicMock(return_value=[storage.get_chore(chore.id)])
    coord.storage.get_setting = MagicMock(side_effect=lambda k, d="": d)
    for_leo = coord.build_read_aloud_message(leo.id)
    assert for_leo == "Leo, you have one thing left: Take the bins out. Mia left you a note on Take the bins out."
    assert "SECRET" not in for_leo
    # The writer is not told about their own note.
    assert coord.build_read_aloud_message(mia.id) == "Mia, you have one thing left: Take the bins out."


# ── event entities ───────────────────────────────────────────────────────


def test_the_note_is_kept_off_the_event_entities():
    from custom_components.taskmate.event import _SKIP_ATTRS

    assert "handover_note" in _SKIP_ATTRS
