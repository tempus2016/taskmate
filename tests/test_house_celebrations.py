"""Light and speaker celebrations ("Around the house").

Chosen lights flash twice and a speaker says well done when a chore is
approved, a badge is earned, a reward is approved or the family goal is
reached. It touches household devices, so most of this file is about what it
must never do: run while switched off, flash anything that isn't a light,
leave a light changed, say words somebody else chose, or overlap itself.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import voluptuous as vol

from custom_components.taskmate import coord_house_celebrations as house
from custom_components.taskmate import notify_strings, websocket_house_celebrations
from custom_components.taskmate.const import DOMAIN
from custom_components.taskmate.coord_house_celebrations import (
    HOUSE_BUS_EVENTS,
    HOUSE_DEFAULT_COLORS,
    HOUSE_MAX_QUEUE,
    HOUSE_SCENE_ID,
    HOUSE_SETTING,
    normalise_house_celebrations,
    validate_house_celebrations,
)
from custom_components.taskmate.coordinator import TaskMateCoordinator
from custom_components.taskmate.models import Child

ON = {
    "enabled": True,
    "lights": ["light.kitchen", "light.hall"],
    "speaker": "media_player.kitchen",
}


def _state(state="on", modes=("hs",)):
    return SimpleNamespace(state=state, attributes={"supported_color_modes": list(modes)})


def _coord(config=None, children=None, states=None, badges=(), rewards=()):
    coord = object.__new__(TaskMateCoordinator)
    settings = {} if config is None else {HOUSE_SETTING: config}
    kids = children if children is not None else [Child(name="Mia", id="kid1")]
    by_id = {c.id: c for c in kids}

    storage = MagicMock()
    storage.get_setting = MagicMock(side_effect=lambda k, d="": settings.get(k, d))
    storage.get_children = MagicMock(return_value=kids)
    storage.get_child = MagicMock(side_effect=by_id.get)
    storage.get_badges = MagicMock(return_value=list(badges))
    storage.get_badge = MagicMock(side_effect=lambda bid: next((b for b in badges if b.id == bid), None))
    storage.get_rewards = MagicMock(return_value=list(rewards))
    storage.get_reward = MagicMock(side_effect=lambda rid: next((r for r in rewards if r.id == rid), None))
    coord.storage = storage

    lights = (
        states
        if states is not None
        else {
            "light.kitchen": _state(),
            "light.hall": _state("off"),
        }
    )
    hass = MagicMock()
    hass.states.get = MagicMock(side_effect=lights.get)
    hass.services.async_call = AsyncMock()
    hass.services.has_service = MagicMock(return_value=True)
    hass.async_create_background_task = MagicMock(side_effect=lambda coro, name: asyncio.ensure_future(coro))
    coord.hass = hass
    coord.async_read_aloud = AsyncMock(return_value="said")
    return coord


def _event(event_type, **data):
    return SimpleNamespace(event_type=event_type, data=data)


def _calls(coord):
    """(domain, service, data) of every Home Assistant service call so far."""
    return [(c.args[0], c.args[1], c.args[2]) for c in coord.hass.services.async_call.await_args_list]


async def _drain(coord):
    task = getattr(coord, "_house_task", None)
    if task is not None:
        await task


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    """No real waiting, daytime, and English words."""
    monkeypatch.setattr(house, "HOUSE_FLASH_ON", 0)
    monkeypatch.setattr(house, "HOUSE_FLASH_OFF", 0)
    monkeypatch.setattr(house, "HOUSE_SPEECH_GAP", 0)
    monkeypatch.setattr(house.dt_util, "now", lambda: datetime(2026, 12, 21, 15, 0))
    monkeypatch.setattr(notify_strings, "async_load", AsyncMock())
    monkeypatch.setattr(
        notify_strings,
        "render",
        lambda hass, key, params, language=None: notify_strings.DEFAULTS[key].format(**params),
    )


# ── what may be saved ────────────────────────────────────────────────────────


class TestValidator:
    def test_fills_in_the_defaults(self):
        clean = validate_house_celebrations({"enabled": True, "lights": ["light.a", "light.a"]})
        assert clean["lights"] == ["light.a"]
        assert clean["speaker"] == ""
        assert clean["quiet_hours"] is True
        assert clean["child_colors"] is False
        assert clean["events"]["badge"] == {"on": True, "color": HOUSE_DEFAULT_COLORS["badge"]}

    @pytest.mark.parametrize("entity", ["switch.kettle", "lock.front_door", "light.", "LIGHT.Kitchen", "light.a;b", 7])
    def test_only_lights_can_flash(self, entity):
        with pytest.raises(vol.Invalid):
            validate_house_celebrations({"lights": [entity]})

    @pytest.mark.parametrize("entity", ["light.kitchen", "switch.radio", "tts.piper", "media_player.", 3])
    def test_only_a_media_player_can_speak(self, entity):
        with pytest.raises(vol.Invalid):
            validate_house_celebrations({"speaker": entity})

    @pytest.mark.parametrize(
        "bad",
        [
            {"events": {"approved": {"color": "red"}}},
            {"events": {"approved": {"color": "#12345"}}},
            {"events": {"bedtime": {"on": True}}},
            {"events": {"approved": {"on": True, "service": "lock.unlock"}}},
            {"enabled": "yes"},
            {"service": "lock.unlock"},
            {"lights": [f"light.l{i}" for i in range(21)]},
            "on",
        ],
    )
    def test_anything_else_is_refused(self, bad):
        with pytest.raises(vol.Invalid):
            validate_house_celebrations(bad)

    def test_the_settings_command_uses_it(self):
        from custom_components.taskmate.websocket import _SUBKEY_SETTINGS, _UPDATE_SETTINGS_SCHEMA

        assert HOUSE_SETTING in _SUBKEY_SETTINGS
        schema = vol.Schema(_UPDATE_SETTINGS_SCHEMA, extra=vol.ALLOW_EXTRA)
        assert schema({"type": "taskmate/update_settings", HOUSE_SETTING: dict(ON)})[HOUSE_SETTING]["enabled"] is True
        with pytest.raises(vol.Invalid):
            schema({"type": "taskmate/update_settings", HOUSE_SETTING: {"lights": ["switch.kettle"]}})


class TestStoredSetting:
    def test_storage_from_before_the_feature_reads_as_off(self):
        config = normalise_house_celebrations(None)
        assert config["enabled"] is False
        assert config["lights"] == []
        assert config["speaker"] == ""

    def test_a_hand_edited_store_cannot_reach_other_devices(self):
        config = normalise_house_celebrations(
            {
                "enabled": True,
                "lights": ["light.ok", "switch.kettle", "lock.door", None],
                "speaker": "switch.siren",
                "events": {"approved": {"color": "url(x)"}},
            }
        )
        assert config["lights"] == ["light.ok"]
        assert config["speaker"] == ""
        assert config["events"]["approved"]["color"] == HOUSE_DEFAULT_COLORS["approved"]


# ── switched off ─────────────────────────────────────────────────────────────


class TestOff:
    @pytest.mark.parametrize("config", [None, {**ON, "enabled": False}])
    @pytest.mark.parametrize("event_type", list(HOUSE_BUS_EVENTS))
    def test_off_means_nothing_happens(self, config, event_type):
        coord = _coord(config)
        coord._house_event(_event(event_type, child_id="kid1"))
        coord.hass.async_create_background_task.assert_not_called()
        coord.hass.services.async_call.assert_not_called()
        coord.async_read_aloud.assert_not_called()

    def test_an_event_switched_off_is_left_alone(self):
        coord = _coord({**ON, "events": {"approved": {"on": False}}})
        coord._house_event(_event("taskmate_chore_approved", child_id="kid1"))
        coord.hass.async_create_background_task.assert_not_called()

    def test_nothing_chosen_means_nothing_happens(self):
        coord = _coord({"enabled": True})
        coord._house_event(_event("taskmate_chore_approved", child_id="kid1"))
        coord.hass.async_create_background_task.assert_not_called()

    def test_an_unknown_child_is_ignored(self):
        coord = _coord(ON)
        coord._house_event(_event("taskmate_chore_approved", child_id="nobody"))
        coord.hass.async_create_background_task.assert_not_called()


# ── listening ────────────────────────────────────────────────────────────────


class TestListening:
    def test_listens_to_the_four_existing_events_and_stops(self):
        coord = _coord(ON)
        unsub = MagicMock()
        coord.hass.bus.async_listen = MagicMock(return_value=unsub)
        coord.async_start_house_celebrations()
        assert {c.args[0] for c in coord.hass.bus.async_listen.call_args_list} == {
            "taskmate_chore_approved",
            "taskmate_badge_earned",
            "taskmate_reward_approved",
            "taskmate_family_goal_reached",
        }
        coord.stop_house_celebrations()
        assert unsub.call_count == 4

    def test_the_coordinator_starts_and_stops_it(self):
        from pathlib import Path

        src = (Path(house.__file__).parent / "coordinator.py").read_text(encoding="utf-8")
        assert "self.async_start_house_celebrations()" in src
        assert "self.stop_house_celebrations()" in src

    def test_the_handler_only_queues(self):
        """It runs inside the approval, so it must not wait for a light."""
        assert not asyncio.iscoroutinefunction(TaskMateCoordinator._house_event)

    def test_a_broken_setting_cannot_break_an_approval(self):
        coord = _coord(ON)
        coord.storage.get_setting = MagicMock(side_effect=RuntimeError("boom"))
        coord._house_event(_event("taskmate_chore_approved", child_id="kid1"))  # does not raise


# ── the lights ───────────────────────────────────────────────────────────────


class TestLights:
    @pytest.mark.asyncio
    async def test_snapshot_two_flashes_then_restore(self):
        coord = _coord({**ON, "speaker": ""})
        coord._house_event(_event("taskmate_chore_approved", child_id="kid1"))
        await _drain(coord)
        calls = _calls(coord)
        both = ["light.kitchen", "light.hall"]
        assert calls[0] == ("scene", "create", {"scene_id": HOUSE_SCENE_ID, "snapshot_entities": both})
        on = ("light", "turn_on", {"entity_id": both, "rgb_color": [46, 204, 113], "brightness": 255})
        off = ("light", "turn_off", {"entity_id": both})
        assert calls[1:5] == [on, off, on, off]
        assert calls[5] == ("scene", "turn_on", {"entity_id": f"scene.{HOUSE_SCENE_ID}"})
        assert calls[6] == ("scene", "delete", {"entity_id": f"scene.{HOUSE_SCENE_ID}"})
        assert len(calls) == 7
        # Every call waits for Home Assistant, so the order above is real.
        assert all(c.kwargs["blocking"] is True for c in coord.hass.services.async_call.await_args_list)

    @pytest.mark.asyncio
    async def test_a_light_without_colour_flashes_brightness_only(self):
        states = {
            "light.rgb": _state(modes=("color_temp", "xy")),
            "light.dim": _state(modes=("brightness",)),
            "light.warm": _state(modes=("color_temp",)),
            "light.plain": _state(modes=("onoff",)),
        }
        coord = _coord({"enabled": True, "lights": list(states)}, states=states)
        coord._house_event(_event("taskmate_badge_earned", child_id="kid1"))
        await _drain(coord)
        first = _calls(coord)[1:4]
        assert first[0][2] == {"entity_id": ["light.rgb"], "rgb_color": [241, 196, 15], "brightness": 255}
        assert first[1][2] == {"entity_id": ["light.dim", "light.warm"], "brightness": 255}
        assert first[2][2] == {"entity_id": ["light.plain"]}

    @pytest.mark.asyncio
    async def test_unavailable_and_missing_lights_are_skipped(self):
        states = {"light.kitchen": _state(), "light.hall": _state("unavailable")}
        coord = _coord({"enabled": True, "lights": ["light.kitchen", "light.hall", "light.gone"]}, states=states)
        coord._house_event(_event("taskmate_chore_approved", child_id="kid1"))
        await _drain(coord)
        assert _calls(coord)[0][2]["snapshot_entities"] == ["light.kitchen"]
        assert all("light.hall" not in str(c[2]) and "light.gone" not in str(c[2]) for c in _calls(coord))

    @pytest.mark.asyncio
    async def test_nothing_available_means_no_calls(self):
        coord = _coord({"enabled": True, "lights": ["light.kitchen"]}, states={"light.kitchen": _state("unavailable")})
        coord._house_event(_event("taskmate_chore_approved", child_id="kid1"))
        await _drain(coord)
        coord.hass.services.async_call.assert_not_called()

    @pytest.mark.asyncio
    async def test_lights_are_restored_even_when_a_flash_fails(self):
        coord = _coord({**ON, "speaker": ""})

        async def flaky(domain, service, data, **kwargs):
            if service == "turn_off":
                raise RuntimeError("bulb fell off the network")

        coord.hass.services.async_call = AsyncMock(side_effect=flaky)
        coord._house_event(_event("taskmate_chore_approved", child_id="kid1"))
        await _drain(coord)
        services = [(c[0], c[1]) for c in _calls(coord)]
        assert services == [
            ("scene", "create"),
            ("light", "turn_on"),
            ("light", "turn_off"),
            ("scene", "turn_on"),
            ("scene", "delete"),
        ]

    @pytest.mark.asyncio
    async def test_a_failed_restore_is_tried_again(self):
        coord = _coord({**ON, "speaker": ""})
        seen = []

        async def flaky(domain, service, data, **kwargs):
            seen.append((domain, service))
            if (domain, service) == ("scene", "turn_on") and seen.count(("scene", "turn_on")) == 1:
                raise RuntimeError("busy")

        coord.hass.services.async_call = AsyncMock(side_effect=flaky)
        coord._house_event(_event("taskmate_chore_approved", child_id="kid1"))
        await _drain(coord)
        assert seen.count(("scene", "turn_on")) == 2

    @pytest.mark.asyncio
    async def test_no_snapshot_means_no_flash(self):
        coord = _coord({**ON, "speaker": ""})
        coord.hass.services.async_call = AsyncMock(side_effect=RuntimeError("scene integration is off"))
        coord._house_event(_event("taskmate_chore_approved", child_id="kid1"))
        await _drain(coord)
        assert [(c[0], c[1]) for c in _calls(coord)] == [("scene", "create")]

    @pytest.mark.asyncio
    async def test_no_scene_service_leaves_the_lights_alone(self):
        coord = _coord({**ON, "speaker": ""})
        coord.hass.services.has_service = MagicMock(return_value=False)
        coord._house_event(_event("taskmate_chore_approved", child_id="kid1"))
        await _drain(coord)
        coord.hass.services.async_call.assert_not_called()

    @pytest.mark.asyncio
    async def test_a_cancelled_flash_still_restores(self):
        coord = _coord({**ON, "speaker": ""})
        gate = asyncio.Event()

        async def slow(domain, service, data, **kwargs):
            if service == "turn_off":
                gate.set()
                await asyncio.sleep(30)

        coord.hass.services.async_call = AsyncMock(side_effect=slow)
        task = asyncio.ensure_future(coord._house_flash(["light.kitchen"], [1, 2, 3]))
        await gate.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert ("scene", "turn_on") in [(c[0], c[1]) for c in _calls(coord)]

    @pytest.mark.asyncio
    async def test_a_childs_own_colour_is_optional(self):
        kid = Child(name="Mia", id="kid1", color="#ff0080")
        coord = _coord({**ON, "speaker": ""}, children=[kid])
        coord._house_event(_event("taskmate_chore_approved", child_id="kid1"))
        await _drain(coord)
        assert _calls(coord)[1][2]["rgb_color"] == [46, 204, 113]

        coord = _coord({**ON, "speaker": "", "child_colors": True}, children=[kid])
        coord._house_event(_event("taskmate_chore_approved", child_id="kid1"))
        await _drain(coord)
        assert _calls(coord)[1][2]["rgb_color"] == [255, 0, 128]

    @pytest.mark.asyncio
    async def test_each_event_has_its_own_colour(self):
        coord = _coord({**ON, "speaker": "", "events": {"reward": {"on": True, "color": "#010203"}}})
        coord._house_event(_event("taskmate_reward_approved", child_id="kid1"))
        await _drain(coord)
        assert _calls(coord)[1][2]["rgb_color"] == [1, 2, 3]


# ── never two at once ────────────────────────────────────────────────────────


class TestQueue:
    @pytest.mark.asyncio
    async def test_two_celebrations_never_overlap(self):
        coord = _coord({**ON, "speaker": ""}, children=[Child(name="Mia", id="kid1"), Child(name="Leo", id="kid2")])
        coord._house_event(_event("taskmate_chore_approved", child_id="kid1"))
        coord._house_event(_event("taskmate_chore_approved", child_id="kid2"))
        assert coord.hass.async_create_background_task.call_count == 1  # one worker
        await _drain(coord)
        services = [f"{c[0]}.{c[1]}" for c in _calls(coord)]
        one = ["scene.create", "light.turn_on", "light.turn_off", "light.turn_on", "light.turn_off"]
        one += ["scene.turn_on", "scene.delete"]
        # The second starts only after the first has put the lights back.
        assert services == one + one

    @pytest.mark.asyncio
    async def test_approve_all_gives_one_flash_not_eight(self):
        coord = _coord({**ON, "speaker": ""})
        # Hold the queue still so the repeats arrive while one is waiting.
        coord.hass.async_create_background_task = MagicMock(side_effect=lambda coro, name: coro.close())
        for _ in range(8):
            coord._house_event(_event("taskmate_chore_approved", child_id="kid1"))
        assert len(coord._house_queue) == 1

    @pytest.mark.asyncio
    async def test_the_queue_is_short(self):
        kids = [Child(name=f"Kid {i}", id=f"kid{i}") for i in range(10)]
        coord = _coord({**ON, "speaker": ""}, children=kids)
        coord.hass.async_create_background_task = MagicMock(side_effect=lambda coro, name: coro.close())
        for kid in kids:
            coord._house_event(_event("taskmate_chore_approved", child_id=kid.id))
        assert len(coord._house_queue) == HOUSE_MAX_QUEUE


# ── the speaker ──────────────────────────────────────────────────────────────


class TestSpeech:
    @pytest.mark.asyncio
    async def test_speaks_through_the_read_aloud_path(self):
        coord = _coord(ON)
        coord._house_event(_event("taskmate_chore_approved", child_id="kid1"))
        await _drain(coord)
        coord.async_read_aloud.assert_awaited_once_with(
            child_id="kid1", media_player="media_player.kitchen", message="Well done, Mia!"
        )

    @pytest.mark.asyncio
    async def test_no_speaker_chosen_means_silence(self):
        coord = _coord({**ON, "speaker": ""})
        coord._house_event(_event("taskmate_chore_approved", child_id="kid1"))
        await _drain(coord)
        coord.async_read_aloud.assert_not_called()

    @pytest.mark.asyncio
    async def test_names_come_from_taskmate_not_from_the_event(self):
        """Anything can fire a bus event; it must not get to choose the words."""
        badge = SimpleNamespace(id="b1", name="Tidy Star")
        reward = SimpleNamespace(id="r1", name="Film night")
        coord = _coord({**ON, "lights": []}, badges=[badge], rewards=[reward])
        coord._house_event(
            _event("taskmate_badge_earned", child_id="kid1", badge_id="b1", name="rude words", child_name="Nope")
        )
        coord._house_event(
            _event("taskmate_reward_approved", child_id="kid1", reward_id="r1", reward_name="rude words")
        )
        await _drain(coord)
        said = [c.kwargs["message"] for c in coord.async_read_aloud.await_args_list]
        assert said == [
            "Well done, Mia! You earned the Tidy Star badge.",
            "Well done, Mia! You have earned a reward: Film night.",
        ]

    @pytest.mark.asyncio
    async def test_an_unknown_badge_gets_the_plain_sentence(self):
        coord = _coord({**ON, "lights": []})
        coord._house_event(_event("taskmate_badge_earned", child_id="kid1", badge_id="gone", name="rude words"))
        await _drain(coord)
        assert coord.async_read_aloud.await_args.kwargs["message"] == "Well done, Mia!"

    @pytest.mark.asyncio
    async def test_the_family_goal_names_nobody(self):
        coord = _coord({**ON, "lights": []})
        coord._house_event(_event("taskmate_family_goal_reached", goal_name="rude words", goal_reward="x"))
        await _drain(coord)
        assert coord.async_read_aloud.await_args.kwargs["message"] == "Family goal reached. Well done, everyone!"

    @pytest.mark.asyncio
    async def test_a_name_is_one_bounded_line(self):
        kid = Child(name="Mia\n\tthe   Great " + "x" * 200, id="kid1")
        coord = _coord({**ON, "lights": []}, children=[kid])
        coord._house_event(_event("taskmate_chore_approved", child_id="kid1"))
        await _drain(coord)
        said = coord.async_read_aloud.await_args.kwargs["message"]
        assert said.startswith("Well done, Mia the Great x")
        assert "\n" not in said and len(said) < 100

    @pytest.mark.asyncio
    async def test_a_silent_speaker_does_not_stop_the_lights(self):
        coord = _coord(ON)
        coord.async_read_aloud = AsyncMock(side_effect=ValueError("No TTS entity"))
        coord._house_event(_event("taskmate_chore_approved", child_id="kid1"))
        await _drain(coord)
        assert ("scene", "turn_on") in [(c[0], c[1]) for c in _calls(coord)]

    def test_every_sentence_ships_in_english(self):
        for key in ("house_approved", "house_badge", "house_reward", "house_family_goal"):
            assert notify_strings.DEFAULTS[key]


# ── quiet hours ──────────────────────────────────────────────────────────────


class TestQuietHours:
    def _family(self):
        return [
            Child(name="Mia", id="kid1"),
            Child(name="Leo", id="kid2", quiet_hours_start="14:00", quiet_hours_end="16:00"),
        ]

    def test_skipped_while_any_child_is_in_quiet_hours(self):
        """The rooms are shared: Leo asleep is reason enough, even for Mia's chore."""
        coord = _coord(ON, children=self._family())
        assert coord.house_quiet_now() is True
        coord._house_event(_event("taskmate_chore_approved", child_id="kid1"))
        coord._house_event(_event("taskmate_family_goal_reached"))
        coord.hass.async_create_background_task.assert_not_called()

    def test_runs_outside_the_window(self, monkeypatch):
        monkeypatch.setattr(house.dt_util, "now", lambda: datetime(2026, 12, 21, 17, 0))
        coord = _coord(ON, children=self._family())
        coord.hass.async_create_background_task = MagicMock(side_effect=lambda coro, name: coro.close())
        coord._house_event(_event("taskmate_chore_approved", child_id="kid1"))
        coord.hass.async_create_background_task.assert_called_once()

    def test_the_switch_can_be_turned_off(self):
        coord = _coord({**ON, "quiet_hours": False}, children=self._family())
        coord.hass.async_create_background_task = MagicMock(side_effect=lambda coro, name: coro.close())
        coord._house_event(_event("taskmate_chore_approved", child_id="kid1"))
        coord.hass.async_create_background_task.assert_called_once()


# ── "Try it" ─────────────────────────────────────────────────────────────────


class TestTryIt:
    @pytest.mark.asyncio
    async def test_runs_the_same_code_as_a_real_one(self):
        real = _coord(ON)
        real._house_event(_event("taskmate_chore_approved", child_id="kid1"))
        await _drain(real)

        tried = _coord({**ON, "enabled": False})  # works before it is switched on
        result = await tried.async_try_house_celebration()
        assert _calls(tried) == _calls(real)
        assert tried.async_read_aloud.await_args == real.async_read_aloud.await_args
        assert result == {"lights": 2, "spoke": True, "speech_error": "", "event": "approved", "reason": ""}

    @pytest.mark.asyncio
    async def test_ignores_quiet_hours_because_a_parent_pressed_it(self):
        kid = Child(name="Mia", id="kid1", quiet_hours_start="14:00", quiet_hours_end="16:00")
        coord = _coord(ON, children=[kid])
        assert (await coord.async_try_house_celebration())["lights"] == 2

    @pytest.mark.asyncio
    async def test_nothing_chosen_says_so(self):
        coord = _coord({"enabled": True})
        assert (await coord.async_try_house_celebration())["reason"] == "nothing_chosen"
        coord.hass.services.async_call.assert_not_called()

    @pytest.mark.asyncio
    async def test_reports_a_speaker_that_would_not_speak(self):
        coord = _coord(ON)
        coord.async_read_aloud = AsyncMock(side_effect=ValueError("No TTS entity found"))
        result = await coord.async_try_house_celebration()
        assert result["spoke"] is False
        assert result["speech_error"] == "No TTS entity found"
        assert result["lights"] == 2

    @pytest.mark.asyncio
    async def test_with_no_children_it_tries_the_family_goal(self):
        coord = _coord(ON, children=[])
        result = await coord.async_try_house_celebration()
        assert result["event"] == "family_goal"
        assert coord.async_read_aloud.await_args.kwargs["message"] == "Family goal reached. Well done, everyone!"

    @pytest.mark.asyncio
    async def test_the_first_event_switched_on_is_tried(self):
        badge = SimpleNamespace(id="b1", name="Tidy Star")
        coord = _coord({**ON, "events": {"approved": {"on": False}}}, badges=[badge])
        result = await coord.async_try_house_celebration()
        assert result["event"] == "badge"
        assert "Tidy Star" in coord.async_read_aloud.await_args.kwargs["message"]


def _ws(coord, admin):
    hass = MagicMock()
    hass.data = {DOMAIN: {"entry": coord}}
    conn = MagicMock()
    conn.user = SimpleNamespace(is_admin=admin, id="u1", name="Parent")
    coord.async_record_audit = AsyncMock()
    return hass, conn


class TestCommand:
    @pytest.mark.asyncio
    async def test_try_it_is_admin_only(self):
        coord = _coord(ON)
        hass, conn = _ws(coord, admin=False)
        await websocket_house_celebrations.ws_house_celebration_try(
            hass, conn, {"id": 1, "type": "taskmate/house_celebrations/try"}
        )
        conn.send_error.assert_called_once()
        coord.hass.services.async_call.assert_not_called()
        coord.async_read_aloud.assert_not_called()

    @pytest.mark.asyncio
    async def test_try_it_answers_an_admin_and_is_not_logged_as_a_change(self):
        coord = _coord(ON)
        hass, conn = _ws(coord, admin=True)
        await websocket_house_celebrations.ws_house_celebration_try(
            hass, conn, {"id": 1, "type": "taskmate/house_celebrations/try", "event": ""}
        )
        assert conn.send_result.call_args.args[1]["lights"] == 2
        coord.async_record_audit.assert_not_called()

    def test_the_command_is_registered(self):
        from pathlib import Path

        src = (Path(house.__file__).parent / "websocket.py").read_text(encoding="utf-8")
        assert "*HOUSE_CELEBRATION_COMMANDS," in src
