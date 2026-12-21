"""Green bonus: extra points for doing a chore while the home's power is green.

One family-wide source says "green now": a binary_sensor (on = green) or a
number sensor with a threshold (below it, or above it). Per chore:
``green_bonus_points``. What counts is the source's reading when the child
marks the chore done. The bonus is paid on approval as its own transaction
line and comes back off when the chore is undone. With no source chosen the
feature does not exist.
"""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import voluptuous as vol

from custom_components.taskmate import sensor as sensor_module
from custom_components.taskmate.coord_green_bonus import green_bonus_of, reading_is_green
from custom_components.taskmate.models import Chore, ChoreCompletion, ChoreTime

from .test_boosts import _clock
from .test_completion_eligibility import _now, run
from .test_family_care import _family

NOON = _now(hour=12)
BINARY = "binary_sensor.cheap_power"
PRICE = "sensor.electricity_price"


def _source(coord, storage, entity=BINARY, state="on", direction=None, threshold=None):
    """Choose the green source and give it a state in Home Assistant."""
    storage.set_setting("green_source_entity", entity)
    if direction is not None:
        storage.set_setting("green_source_direction", direction)
    if threshold is not None:
        storage.set_setting("green_source_threshold", threshold)
    _state(coord, entity, state)


def _state(coord, entity, state):
    states = {} if state is None else {entity: SimpleNamespace(entity_id=entity, state=state)}
    coord.hass.states = MagicMock()
    coord.hass.states.get = lambda eid: states.get(eid)


def _setup(source=True, **chore_fields):
    fields = {"green_bonus_points": 4, **chore_fields}
    coord, storage, mod, kid, chore = _family(**fields)
    coord._celebrate = AsyncMock()
    coord.badges = None
    if source:
        _source(coord, storage)
    return coord, storage, mod, kid, chore


def _points(storage, kid):
    return storage.get_child(kid.id).points


def _lines(storage, key):
    return [t for t in storage.get_points_transactions() if t.reason_key == key]


# ── the fields ───────────────────────────────────────────────────────────────


def test_off_by_default_and_absent_on_old_data():
    assert Chore(name="Dishwasher", id="a").green_bonus_points == 0
    old = Chore.from_dict({"name": "Dishwasher", "id": "a", "points": 5})
    assert old.green_bonus_points == 0 and green_bonus_of(old) == 0
    comp = ChoreCompletion.from_dict({"chore_id": "a", "child_id": "c1", "completed_at": NOON.isoformat()})
    assert comp.green_bonus_points == 0
    # An ordinary completion stores no key for it.
    assert "green_bonus_points" not in comp.to_dict()


def test_fields_round_trip_through_storage():
    chore = Chore(name="Dishwasher", id="a", green_bonus_points=4)
    assert Chore.from_dict(chore.to_dict()).green_bonus_points == 4
    comp = ChoreCompletion(chore_id="a", child_id="c1", completed_at=NOON, green_bonus_points=4)
    assert ChoreCompletion.from_dict(comp.to_dict()).green_bonus_points == 4


@pytest.mark.parametrize(
    "fields",
    [
        {"green_bonus_points": 0},
        {"green_bonus_points": 4, "task_type": "timed"},
        {"green_bonus_points": 4, "times": [ChoreTime(id="t1", start="07:00", end="09:00", points=1)]},
    ],
)
def test_needs_a_bonus_on_an_ordinary_chore(fields):
    assert green_bonus_of(Chore(name="Dishwasher", id="a", **fields)) == 0


def test_websocket_schemas_accept_and_bound_the_fields():
    from custom_components.taskmate.websocket import (
        _CHORE_EDITABLE_FIELDS,
        _SUBKEY_SETTINGS,
        _UPDATE_SETTINGS_SCHEMA,
        _chore_payload_schema,
    )

    assert "green_bonus_points" in _CHORE_EDITABLE_FIELDS
    chore = vol.Schema(_chore_payload_schema(require_name=True))
    assert chore({"name": "Dishwasher", "green_bonus_points": 4})["green_bonus_points"] == 4
    for bad in (-1, 100000):
        with pytest.raises(vol.Invalid):
            chore({"name": "Dishwasher", "green_bonus_points": bad})

    keys = {"green_source_entity", "green_source_direction", "green_source_threshold"}
    assert keys <= set(_SUBKEY_SETTINGS)
    settings = vol.Schema({k: v for k, v in _UPDATE_SETTINGS_SCHEMA.items() if str(k) in keys})
    assert settings(
        {"green_source_entity": PRICE, "green_source_direction": "below", "green_source_threshold": "0.15"}
    )["green_source_threshold"] == pytest.approx(0.15)
    # "" switches the feature off again.
    assert settings({"green_source_entity": ""})["green_source_entity"] == ""
    for bad in (
        {"green_source_entity": "switch.kettle"},
        {"green_source_entity": "sensor.Bad Id"},
        {"green_source_direction": "sideways"},
        {"green_source_threshold": "cheap"},
    ):
        with pytest.raises(vol.Invalid):
            settings(bad)


# ── is it green ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("entity", "value", "direction", "threshold", "green"),
    [
        (BINARY, "on", "below", 0, True),
        (BINARY, "off", "below", 0, False),
        (BINARY, "unavailable", "below", 0, False),
        (BINARY, "unknown", "below", 0, False),
        (BINARY, None, "below", 0, False),
        (PRICE, "0.12", "below", 0.15, True),
        (PRICE, "0.15", "below", 0.15, False),
        (PRICE, "0.30", "below", 0.15, False),
        (PRICE, "-0.02", "below", 0, True),
        (PRICE, "1800", "above", 1500, True),
        (PRICE, "1500", "above", 1500, False),
        (PRICE, "200", "above", 1500, False),
        (PRICE, "unavailable", "below", 0.15, False),
        (PRICE, "unknown", "above", 0.15, False),
        (PRICE, "cheap", "below", 0.15, False),
        (PRICE, "", "below", 0.15, False),
        (PRICE, "nan", "below", 0.15, False),
        (PRICE, "inf", "above", 0.15, False),
        (PRICE, None, "below", 0.15, False),
        # A number sensor that happens to say "on" is not a binary sensor.
        (PRICE, "on", "below", 0.15, False),
    ],
)
def test_reading_is_green(entity, value, direction, threshold, green):
    assert reading_is_green(entity, value, direction, threshold) is green


def test_no_source_means_the_feature_is_off():
    coord, storage, _mod, _kid, _chore = _setup(source=False)
    assert coord.green_source() is None
    assert not coord.green_bonus_enabled() and not coord.green_now()
    # Rubbish in the setting is no source either.
    for junk in ("switch.kettle", "sensor.", 7, None):
        storage.set_setting("green_source_entity", junk)
        assert coord.green_source() is None


def test_green_now_reads_the_chosen_source_and_never_raises():
    coord, storage, _mod, _kid, _chore = _setup()
    assert coord.green_now()
    _state(coord, BINARY, "off")
    assert not coord.green_now()
    # The entity is gone from Home Assistant.
    _state(coord, BINARY, None)
    assert not coord.green_now()
    # Home Assistant itself misbehaves.
    coord.hass.states.get = MagicMock(side_effect=RuntimeError("boom"))
    assert not coord.green_now()

    _source(coord, storage, PRICE, "0.12", "below", 0.15)
    assert coord.green_source() == (PRICE, "below", 0.15) and coord.green_now()
    _state(coord, PRICE, "unavailable")
    assert not coord.green_now()
    # A broken threshold falls back to 0, a broken direction to "below".
    storage.set_setting("green_source_threshold", "oops")
    storage.set_setting("green_source_direction", "sideways")
    assert coord.green_source() == (PRICE, "below", 0.0)


# ── earning it ───────────────────────────────────────────────────────────────


def test_no_source_leaves_a_completion_exactly_as_before():
    coord, storage, mod, kid, chore = _setup(source=False, requires_approval=False)
    with _clock(mod, NOON):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
    assert comp.green_bonus_points == 0 and comp.points_awarded == 5
    assert _points(storage, kid) == 5
    assert _lines(storage, "green_bonus") == []
    assert "green_bonus_points" not in comp.to_dict()


def test_a_chore_without_a_bonus_earns_nothing_while_green():
    coord, storage, mod, kid, chore = _setup(green_bonus_points=0, requires_approval=False)
    with _clock(mod, NOON):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
    assert comp.green_bonus_points == 0 and _points(storage, kid) == 5
    assert "green_bonus_points" not in comp.to_dict()


def test_done_while_green_pays_the_bonus_as_its_own_line():
    coord, storage, mod, kid, chore = _setup(requires_approval=False)
    with _clock(mod, NOON):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
    # The chore's own award is untouched; the bonus rides beside it.
    assert comp.points_awarded == 5 and comp.green_bonus_points == 4
    assert _points(storage, kid) == 9
    (line,) = _lines(storage, "green_bonus")
    assert line.points == 4 and line.child_id == kid.id
    assert line.reason == "Green bonus: Tidy room" and line.reason_params == {"name": "Tidy room"}


@pytest.mark.parametrize("state", ["off", "unavailable", "unknown", None])
def test_done_while_not_green_earns_no_bonus(state):
    coord, storage, mod, kid, chore = _setup(requires_approval=False)
    _state(coord, BINARY, state)
    with _clock(mod, NOON):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
    assert comp.green_bonus_points == 0 and _points(storage, kid) == 5
    assert _lines(storage, "green_bonus") == []


@pytest.mark.parametrize(
    ("direction", "threshold", "reading", "bonus"),
    [
        ("below", 0.15, "0.10", 4),
        ("below", 0.15, "0.40", 0),
        ("above", 1500, "2100", 4),
        ("above", 1500, "300", 0),
        ("below", 0.15, "unavailable", 0),
    ],
)
def test_a_number_sensor_is_judged_against_its_threshold(direction, threshold, reading, bonus):
    coord, storage, mod, kid, chore = _setup(source=False, requires_approval=False)
    _source(coord, storage, PRICE, reading, direction, threshold)
    with _clock(mod, NOON):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
    assert comp.green_bonus_points == bonus and _points(storage, kid) == 5 + bonus


def test_counts_when_marked_done_not_when_approved():
    coord, storage, mod, kid, chore = _setup()
    with _clock(mod, NOON):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
    # Stamped at once, paid nothing while it waits.
    assert comp.green_bonus_points == 4 and not comp.approved
    assert _points(storage, kid) == 0 and _lines(storage, "green_bonus") == []
    # Approved after the green window has closed: still paid.
    _state(coord, BINARY, "off")
    with _clock(mod, NOON + dt.timedelta(hours=6)):
        run(coord.async_approve_chore(comp.id))
    assert _points(storage, kid) == 9
    assert [t.points for t in _lines(storage, "green_bonus")] == [4]


def test_marked_done_while_not_green_but_approved_while_green_earns_nothing():
    coord, storage, mod, kid, chore = _setup()
    _state(coord, BINARY, "off")
    with _clock(mod, NOON):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
    _state(coord, BINARY, "on")
    with _clock(mod, NOON + dt.timedelta(hours=1)):
        run(coord.async_approve_chore(comp.id))
    assert _points(storage, kid) == 5 and _lines(storage, "green_bonus") == []


def test_the_bonus_stamped_at_completion_survives_a_later_edit():
    coord, storage, mod, kid, chore = _setup()
    with _clock(mod, NOON):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
    chore.green_bonus_points = 50
    storage.update_chore(chore)
    storage.set_setting("green_source_entity", "")
    with _clock(mod, NOON):
        run(coord.async_approve_chore(comp.id))
    assert _points(storage, kid) == 9


def test_only_the_first_green_completion_of_the_day_earns_it():
    coord, storage, mod, kid, chore = _setup(requires_approval=False, daily_limit=3)
    with _clock(mod, NOON):
        first = run(coord.async_complete_chore(chore.id, kid.id))
        second = run(coord.async_complete_chore(chore.id, kid.id))
    assert (first.green_bonus_points, second.green_bonus_points) == (4, 0)
    assert _points(storage, kid) == 14
    # A new day earns it again.
    with _clock(mod, NOON + dt.timedelta(days=1)):
        third = run(coord.async_complete_chore(chore.id, kid.id))
    assert third.green_bonus_points == 4


def test_a_job_logged_afterwards_for_an_earlier_day_earns_nothing():
    coord, storage, mod, kid, chore = _setup(requires_approval=False)
    with _clock(mod, NOON):
        comp = run(coord.async_complete_chore_on_date(chore.id, kid.id, (NOON - dt.timedelta(days=1)).date()))
    assert comp.green_bonus_points == 0 and _lines(storage, "green_bonus") == []


def test_it_stacks_with_the_early_bird_bonus_as_two_lines():
    coord, storage, mod, kid, chore = _setup(requires_approval=False, early_bird_time="13:00", early_bird_points=3)
    with _clock(mod, NOON):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
    assert (comp.early_bird_points, comp.green_bonus_points) == (3, 4)
    assert _points(storage, kid) == 12
    assert len(_lines(storage, "early_bird_bonus")) == 1 and len(_lines(storage, "green_bonus")) == 1


# ── taking it back ───────────────────────────────────────────────────────────


def test_a_child_undoing_the_chore_gives_the_bonus_back():
    coord, storage, mod, kid, chore = _setup(requires_approval=False)
    storage.set_setting("chore_undo_seconds", 600)
    with _clock(mod, NOON):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
        assert _points(storage, kid) == 9
        run(coord.async_undo_chore(comp.id))
    child = storage.get_child(kid.id)
    assert child.points == 0 and child.total_points_earned == 0
    (line,) = _lines(storage, "green_bonus_reversed")
    assert line.points == -4 and line.reason == "Green bonus reversed: Tidy room"
    assert [c for c in storage.get_completions() if c.id == comp.id] == []


def test_undo_is_refused_once_the_bonus_has_been_spent():
    from tests.conftest import FakeServiceValidationError

    coord, storage, mod, kid, chore = _setup(requires_approval=False)
    storage.set_setting("chore_undo_seconds", 600)
    with _clock(mod, NOON):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
        child = storage.get_child(kid.id)
        child.points = 6  # three of the nine are gone
        storage.update_child(child)
        with pytest.raises(FakeServiceValidationError) as refused:
            run(coord.async_undo_chore(comp.id))
    assert refused.value.translation_key == "undo_points_spent"


def test_undoing_a_pending_completion_takes_nothing():
    coord, storage, mod, kid, chore = _setup()
    storage.set_setting("chore_undo_seconds", 600)
    with _clock(mod, NOON):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
        run(coord.async_undo_chore(comp.id))
    assert _points(storage, kid) == 0
    assert _lines(storage, "green_bonus_reversed") == []


def test_rejecting_an_approved_completion_takes_the_bonus_back():
    coord, storage, mod, kid, chore = _setup(requires_approval=False)
    with _clock(mod, NOON):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
        run(coord.async_reject_chore(comp.id))
    assert _points(storage, kid) == 0
    assert [t.points for t in _lines(storage, "green_bonus_reversed")] == [-4]


def test_undoing_an_approval_takes_it_back_and_approving_again_pays_it_once():
    coord, storage, mod, kid, chore = _setup()
    with _clock(mod, NOON):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
        run(coord.async_approve_chore(comp.id))
        assert _points(storage, kid) == 9
        run(coord.async_undo_chore_approval(comp.id))
        assert _points(storage, kid) == 0
        pending = next(c for c in storage.get_completions() if c.id == comp.id)
        assert not pending.approved and pending.green_bonus_points == 4
        run(coord.async_approve_chore(comp.id))
    assert _points(storage, kid) == 9
    assert [t.points for t in _lines(storage, "green_bonus")] == [4, 4]
    assert [t.points for t in _lines(storage, "green_bonus_reversed")] == [-4]


def test_the_bonus_line_cannot_be_undone_on_its_own():
    from tests.conftest import FakeServiceValidationError

    coord, storage, mod, kid, chore = _setup(requires_approval=False)
    with _clock(mod, NOON):
        run(coord.async_complete_chore(chore.id, kid.id))
        (line,) = _lines(storage, "green_bonus")
        with pytest.raises(FakeServiceValidationError) as refused:
            run(coord.async_undo_transaction(line.id))
    assert refused.value.translation_key == "undo_not_undoable"
    assert _points(storage, kid) == 9


# ── what the cards get ───────────────────────────────────────────────────────


def _chore_record(coord, storage, chore):
    coord.data = {"chores": storage.get_chores(), "children": storage.get_children()}
    records = sensor_module._build_chores_list(coord, {"chores": coord.data["chores"], "hass": coord.hass})
    return next(r for r in records if r["id"] == chore.id)


def test_chores_sensor_carries_the_bonus_only_while_a_source_is_chosen():
    coord, storage, _mod, _kid, chore = _setup(source=False)
    hidden = _chore_record(coord, storage, chore)
    assert "green_bonus_points" not in hidden
    _source(coord, storage)
    shown = _chore_record(coord, storage, chore)
    assert shown["green_bonus_points"] == 4
    # Choosing a source adds that one key and nothing else.
    assert set(shown) - set(hidden) == {"green_bonus_points"}
    # A chore with no bonus stays as it was.
    chore.green_bonus_points = 0
    storage.update_chore(chore)
    assert "green_bonus_points" not in _chore_record(coord, storage, chore)


def _chores_sensor_attrs(coord, storage):
    coord.data = {"chores": storage.get_chores(), "children": storage.get_children()}
    sensor = sensor_module.TaskMateChoresSensor(coord, MagicMock(entry_id="e1"))
    return sensor._build_attributes()


def test_chores_sensor_has_no_green_flag_until_a_source_is_chosen():
    coord, storage, _mod, _kid, _chore = _setup(source=False)
    assert "green_now" not in _chores_sensor_attrs(coord, storage)


def test_chores_sensor_green_flag_follows_the_source():
    coord, storage, _mod, _kid, _chore = _setup()
    assert _chores_sensor_attrs(coord, storage)["green_now"] is True
    _state(coord, BINARY, "off")
    assert _chores_sensor_attrs(coord, storage)["green_now"] is False
    _state(coord, BINARY, "unavailable")
    assert _chores_sensor_attrs(coord, storage)["green_now"] is False


# ── following the source ─────────────────────────────────────────────────────


def _tracked(coord, storage, entity=PRICE, state="0.30"):
    _source(coord, storage, entity, state, "below", 0.15)
    coord.async_update_listeners = MagicMock()
    coord.async_refresh = AsyncMock()
    coord.external_state_version = 0
    coord._refresh_tracked_availability_entities()
    return coord.external_state_version


def _event(entity, state):
    new = None if state is None else SimpleNamespace(entity_id=entity, state=state)
    return SimpleNamespace(data={"entity_id": entity, "new_state": new})


def test_a_noisy_source_republishes_only_when_green_flips():
    coord, storage, _mod, _kid, _chore = _setup(source=False)
    version = _tracked(coord, storage)
    # Ticks that stay on the same side of the threshold cost nothing.
    for reading in ("0.31", "0.29", "0.16", "0.15", "unavailable", "0.40"):
        coord._availability_state_changed(_event(PRICE, reading))
    assert coord.external_state_version == version
    coord.async_update_listeners.assert_not_called()
    # Crossing it republishes the sensors once.
    coord._availability_state_changed(_event(PRICE, "0.14"))
    assert coord.external_state_version == version + 1
    coord.async_update_listeners.assert_called_once()
    for reading in ("0.10", "0.05", "-0.01"):
        coord._availability_state_changed(_event(PRICE, reading))
    coord.async_update_listeners.assert_called_once()
    # And once more when it stops being green: an outage counts as not green.
    coord._availability_state_changed(_event(PRICE, "unavailable"))
    assert coord.external_state_version == version + 2
    assert coord.async_update_listeners.call_count == 2
    coord._availability_state_changed(_event(PRICE, None))
    assert coord.async_update_listeners.call_count == 2
    # Never a full coordinator refresh.
    coord.async_refresh.assert_not_called()


def test_other_entities_are_ignored():
    coord, storage, _mod, _kid, _chore = _setup(source=False)
    version = _tracked(coord, storage)
    coord._availability_state_changed(_event("sensor.some_other_price", "0.01"))
    coord._availability_state_changed(_event(BINARY, "on"))
    assert coord.external_state_version == version
    coord.async_update_listeners.assert_not_called()


def test_no_source_tracks_nothing():
    coord, storage, _mod, _kid, _chore = _setup(source=False)
    coord.async_update_listeners = MagicMock()
    coord.external_state_version = 0
    coord._refresh_tracked_availability_entities()
    version = coord.external_state_version
    assert coord._green_tracked_entity == ""
    coord._availability_state_changed(_event(PRICE, "0.01"))
    coord._availability_state_changed(_event("", "on"))
    assert coord.external_state_version == version
    coord.async_update_listeners.assert_not_called()


def test_changing_the_source_or_threshold_drops_the_sensors_cached_flag():
    coord, storage, _mod, _kid, _chore = _setup(source=False)
    version = _tracked(coord, storage)  # 0.30, green below 0.15: not green
    # The parent raises the threshold: the same reading is now green.
    storage.set_setting("green_source_threshold", 0.50)
    coord._refresh_tracked_availability_entities()
    assert coord.external_state_version == version + 1
    # A refresh with nothing changed leaves the cache alone.
    coord._refresh_tracked_availability_entities()
    assert coord.external_state_version == version + 1
    # Switching the feature off is a change too.
    storage.set_setting("green_source_entity", "")
    coord._refresh_tracked_availability_entities()
    assert coord.external_state_version == version + 2 and coord._green_tracked_entity == ""
