"""The automation blueprints: every file parses and is a complete blueprint.

Home Assistant only finds out a blueprint is broken when somebody imports it,
so the shape is pinned here: the metadata the import dialog needs, a selector
on every input, the plural automation keys, and no input that is declared but
never used (or used but never declared).

The device pack (washer, dishwasher, dryer, bin) is checked a little further:
it must raise its chore through ``taskmate.add_chore`` and must not raise a
second copy while one is still open.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
BLUEPRINT_DIR = REPO_ROOT / "blueprints" / "automation" / "taskmate"
BLUEPRINTS = sorted(BLUEPRINT_DIR.glob("*.yaml"))
SOURCE_URL = "https://github.com/tempus2016/taskmate/blob/main/blueprints/automation/taskmate/"

DEVICE_PACK = {
    "washer_finished.yaml": "Hang the washing",
    "dishwasher_finished.yaml": "Unload the dishwasher",
    "dryer_finished.yaml": "Fold the laundry",
    "bin_full.yaml": "Empty the bin",
}


class Input(str):
    """A ``!input name`` reference."""


class _Loader(yaml.SafeLoader):
    """SafeLoader that understands Home Assistant's ``!input`` tag."""


_Loader.add_constructor("!input", lambda loader, node: Input(loader.construct_scalar(node)))


def _load(path: Path) -> dict:
    return yaml.load(path.read_text(encoding="utf-8"), Loader=_Loader)  # noqa: S506 - a SafeLoader subclass


def _walk(node):
    """Every mapping key and every value in a parsed document."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from _walk(value)
    elif isinstance(node, list):
        for item in node:
            yield from _walk(item)
    else:
        yield node


def _ids(paths):
    return [p.name for p in paths]


def test_the_pack_is_there():
    names = {p.name for p in BLUEPRINTS}
    assert set(DEVICE_PACK) <= names
    assert {"chore_completed.yaml", "level_up.yaml", "reward_approved.yaml", "mandatory_missed.yaml"} <= names


@pytest.mark.parametrize("path", BLUEPRINTS, ids=_ids(BLUEPRINTS))
def test_blueprint_parses_with_required_keys(path):
    doc = _load(path)
    assert isinstance(doc, dict)
    meta = doc.get("blueprint")
    assert isinstance(meta, dict), "missing the blueprint: block"
    assert isinstance(meta.get("name"), str) and meta["name"].strip()
    assert isinstance(meta.get("description"), str) and meta["description"].strip()
    assert meta.get("domain") == "automation"
    # The import dialog re-fetches from source_url, so it must be this file.
    assert meta.get("source_url") == SOURCE_URL + path.name
    assert isinstance(meta.get("input"), dict) and meta["input"]


@pytest.mark.parametrize("path", BLUEPRINTS, ids=_ids(BLUEPRINTS))
def test_every_input_has_a_name_and_a_selector(path):
    for key, spec in _load(path)["blueprint"]["input"].items():
        assert isinstance(spec, dict), key
        assert isinstance(spec.get("name"), str) and spec["name"].strip(), key
        selector = spec.get("selector")
        assert isinstance(selector, dict) and len(selector) == 1, f"{key}: one selector per input"


@pytest.mark.parametrize("path", BLUEPRINTS, ids=_ids(BLUEPRINTS))
def test_blueprint_uses_plural_keys_and_entity_ids(path):
    doc = _load(path)
    assert doc.get("triggers"), "needs triggers:"
    assert doc.get("actions"), "needs actions:"
    for legacy in ("trigger", "condition", "action"):
        assert legacy not in doc, f"top-level {legacy}: is the old singular form"
    for trigger in doc["triggers"]:
        assert "trigger" in trigger and "platform" not in trigger
    body = {k: v for k, v in doc.items() if k != "blueprint"}
    keys = {item for item in _walk(body) if isinstance(item, str) and not isinstance(item, Input)}
    assert "device_id" not in keys
    assert "service" not in keys, "use action:, not service:"
    selectors = {next(iter(spec["selector"])) for spec in doc["blueprint"]["input"].values()}
    assert "device" not in selectors


@pytest.mark.parametrize("path", BLUEPRINTS, ids=_ids(BLUEPRINTS))
def test_inputs_declared_and_used_match(path):
    doc = _load(path)
    declared = set(doc["blueprint"]["input"])
    used = {str(item) for item in _walk({k: v for k, v in doc.items() if k != "blueprint"}) if isinstance(item, Input)}
    assert used == declared


@pytest.mark.parametrize("path", BLUEPRINTS, ids=_ids(BLUEPRINTS))
def test_blueprint_is_documented(path):
    assert path.name in (BLUEPRINT_DIR / "README.md").read_text(encoding="utf-8")
    assert path.name in (REPO_ROOT / "wiki" / "Automations.md").read_text(encoding="utf-8")


# ── The device pack ──────────────────────────────────────────────────────


def _pack(name: str) -> dict:
    return _load(BLUEPRINT_DIR / name)


@pytest.mark.parametrize("name", sorted(DEVICE_PACK))
def test_device_blueprint_states_its_minimum_version(name):
    # The plural keys and action: need 2024.10; saying so gives an older Home
    # Assistant a clear refusal instead of a schema error.
    assert _pack(name)["blueprint"]["homeassistant"]["min_version"] == "2024.10.0"


@pytest.mark.parametrize("name", sorted(DEVICE_PACK))
def test_device_blueprint_offers_a_reading_and_a_status_trigger(name):
    doc = _pack(name)
    inputs = doc["blueprint"]["input"]
    by_id = {t["id"]: t for t in doc["triggers"]}
    assert set(by_id) == {"reading", "status"}

    reading = by_id["reading"]
    assert reading["trigger"] == "numeric_state"
    assert ("below" in reading) != ("above" in reading)
    assert isinstance(reading["for"]["minutes"], Input)

    status = by_id["status"]
    assert status["trigger"] == "state"
    assert isinstance(status["to"], Input)
    assert set(status["not_from"]) == {"unavailable", "unknown"}

    # Either sensor may be left out, so both default to "none picked".
    for trigger in (reading, status):
        sensor = inputs[str(trigger["entity_id"])]
        assert sensor["default"] == []
        assert "entity" in sensor["selector"]


@pytest.mark.parametrize(("name", "chore"), sorted(DEVICE_PACK.items()))
def test_device_blueprint_raises_a_one_off_reactive_chore(name, chore):
    doc = _pack(name)
    inputs = doc["blueprint"]["input"]
    assert inputs["chore_name"]["default"] == chore
    assert inputs["assignment_mode"]["default"] == "first_come"
    assert inputs["assigned_to"]["default"] == []
    assert inputs["tell_action"]["default"] == []

    add = doc["actions"][0]
    assert add["action"] == "taskmate.add_chore"
    data = add["data"]
    assert data["one_shot"] is True
    assert {
        "name",
        "points",
        "assigned_to",
        "assignment_mode",
        "requires_approval",
        "expires_in_minutes",
        "speed_bonus_points",
    } <= set(data)
    # Nothing else in the pack calls a service: no new backend.
    actions = [v for k, v in _pairs(doc["actions"]) if k == "action"]
    assert actions == ["taskmate.add_chore"]
    assert doc["mode"] == "single"


def _pairs(node):
    if isinstance(node, dict):
        for key, value in node.items():
            yield key, value
            yield from _pairs(value)
    elif isinstance(node, list):
        for item in node:
            yield from _pairs(item)


def _open_copy(name: str, chore_name: str, states: dict) -> bool:
    """Render a device blueprint's ``open_copy`` variable against fake states."""
    jinja2 = pytest.importorskip("jinja2")
    doc = _pack(name)
    assert any("not open_copy" in str(c.get("value_template", "")) for c in doc["conditions"])
    env = jinja2.Environment(autoescape=False)  # noqa: S701 - renders to a bool, never to HTML
    env.globals["integration_entities"] = lambda domain: list(states) if domain == "taskmate" else []
    env.globals["state_attr"] = lambda entity_id, attr: states.get(entity_id, {}).get(attr)
    return env.from_string(doc["variables"]["open_copy"]).render(chore_name=chore_name).strip() == "True"


def _states(chores, done=()):
    return {
        "sensor.taskmate_overview": {"children": []},
        "sensor.kitchen_taskmate_chores": {"chores": list(chores), "todays_completions": list(done)},
    }


@pytest.mark.parametrize("name", sorted(DEVICE_PACK))
def test_no_second_copy_while_one_is_open(name):
    chore = DEVICE_PACK[name]
    open_one = {"id": "c1", "name": chore, "enabled": True}
    assert _open_copy(name, chore, _states([open_one])) is True
    # The name a parent typed need not match to the letter.
    assert _open_copy(name, f"  {chore.upper()} ", _states([open_one])) is True


@pytest.mark.parametrize("name", sorted(DEVICE_PACK))
def test_a_new_copy_once_the_last_one_is_finished_with(name):
    chore = DEVICE_PACK[name]
    assert _open_copy(name, chore, _states([])) is False
    # Expired or switched off.
    assert _open_copy(name, chore, _states([{"id": "c1", "name": chore, "enabled": False}])) is False
    # Done today (approved or waiting for approval), though still switched on.
    done = [{"chore_id": "c1", "child_id": "kid", "approved": False}]
    assert _open_copy(name, chore, _states([{"id": "c1", "name": chore, "enabled": True}], done)) is False
    # Another chore being open is no reason to hold this one back.
    assert _open_copy(name, chore, _states([{"id": "c2", "name": "Feed the cat", "enabled": True}])) is False
    # TaskMate not loaded: nothing to read, so the chore is raised.
    assert _open_copy(name, chore, {}) is False
