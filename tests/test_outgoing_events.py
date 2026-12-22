"""Outgoing events: forwarding chosen bus events to MQTT and a webhook."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import hmac
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.taskmate import outgoing_events, websocket, websocket_panel_tools
from custom_components.taskmate.const import DOMAIN
from custom_components.taskmate.coordinator import TaskMateCoordinator
from custom_components.taskmate.models import Child, Chore, ChoreCompletion, Reward
from custom_components.taskmate.outgoing_events import (
    HEADER_DELIVERY,
    HEADER_EVENT,
    HEADER_SIGNATURE,
    OUTGOING_EVENTS,
    OutgoingEvents,
    build_payloads,
    sign,
    validate_prefix,
    validate_url,
)
from custom_components.taskmate.storage import TaskMateStorage

ROOT = Path(__file__).resolve().parent.parent
COMPONENT = ROOT / "custom_components" / "taskmate"
SECRET = "s3cret-value-never-shown"
URL = "https://hooks.example.invalid/in/tok3n-in-path?key=abc"


def run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


class FakeBus:
    def __init__(self):
        self.listeners: dict[str, list] = {}

    def async_listen(self, event_type, listener):
        self.listeners.setdefault(event_type, []).append(listener)

        def _unsub():
            self.listeners[event_type].remove(listener)

        return _unsub

    def fire(self, event_type, data):
        for listener in list(self.listeners.get(event_type, [])):
            listener(SimpleNamespace(event_type=event_type, data=data))

    @property
    def count(self):
        return sum(len(v) for v in self.listeners.values())


class FakeResponse:
    def __init__(self, status):
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeSession:
    """Answers each POST with the next scripted status, or raises it if it is an exception."""

    def __init__(self, *script):
        self.script = list(script) or [200]
        self.calls: list[dict] = []

    def post(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        step = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(step, BaseException):
            raise step
        return FakeResponse(step)


@pytest.fixture
def env(monkeypatch):
    """A coordinator on real storage, a bus, an MQTT service and a scripted HTTP session."""
    hass = MagicMock()
    hass.config.language = "en"
    hass.bus = FakeBus()
    hass.data = {}
    hass.services.has_service = MagicMock(return_value=True)
    hass.services.async_call = AsyncMock()
    tasks: list[asyncio.Task] = []

    def _background(coro, name=None):
        task = asyncio.get_event_loop().create_task(coro)
        tasks.append(task)
        return task

    hass.async_create_background_task = _background

    storage = TaskMateStorage(hass, "test_entry")
    storage._store = MagicMock()
    storage._store.async_load = AsyncMock(return_value=None)
    storage._store.async_save = AsyncMock()
    storage._store.async_delay_save = MagicMock()
    run(storage.async_load())
    coord = object.__new__(TaskMateCoordinator)
    coord.hass = hass
    coord.storage = storage
    coord.async_refresh = AsyncMock()
    storage.add_child(Child(name="Mia", id="k1"))
    storage.add_child(Child(name="Leo", id="k2"))
    storage.add_chore(Chore(name="Feed the cat", points=5, id="c1"))
    storage.add_reward(Reward(name="Ice cream", cost=30, id="r1"))
    done_at = datetime(2026, 12, 20, 16, 2, tzinfo=timezone.utc)
    storage.add_completion(
        ChoreCompletion(chore_id="c1", child_id="k1", completed_at=done_at, approved=True, points_awarded=7, id="d1")
    )
    hass.data[DOMAIN] = {"test_entry": coord}

    session = FakeSession(200)
    monkeypatch.setattr(outgoing_events, "_get_session", lambda _hass: session)
    sleeps: list[float] = []

    async def _sleep(seconds):
        sleeps.append(seconds)

    monkeypatch.setattr(outgoing_events.asyncio, "sleep", _sleep)
    return SimpleNamespace(hass=hass, coord=coord, storage=storage, session=session, tasks=tasks, sleeps=sleeps)


def _forwarder(env) -> OutgoingEvents:
    return outgoing_events.async_setup_outgoing_events(env.hass, "test_entry", env.coord)


async def _settle(env):
    while pending := [t for t in env.tasks if not t.done()]:
        await asyncio.gather(*pending)


def _mqtt_calls(env):
    return [c.args[2] for c in env.hass.services.async_call.call_args_list if c.args[:2] == ("mqtt", "publish")]


APPROVED = {
    "child_id": "k1",
    "chore_id": "c1",
    "completion_id": "d1",
    "timestamp": "2026-12-20T16:02:11+00:00",
    "praise_note": "So proud of you",
    "note": "I also cleaned the bowl",
    "suggested_points": 9,
    "quality_rating": 3,
}


# ── Off by default ───────────────────────────────────────────────────────────


def test_never_switched_on_listens_to_nothing_and_stores_nothing(env):
    before = copy.deepcopy(env.storage._data)
    fw = _forwarder(env)
    assert env.hass.bus.count == 0
    env.hass.bus.fire("taskmate_chore_approved", APPROVED)
    assert env.session.calls == [] and _mqtt_calls(env) == []
    assert env.storage._data == before and "outgoing_events" not in env.storage._data
    assert fw.public_state() == {
        "mqtt_enabled": False,
        "mqtt_prefix": "taskmate",
        "webhook_enabled": False,
        "webhook_url": "",
        "events": [],
        "secret_set": False,
        "mqtt_available": True,
        "event_types": list(OUTGOING_EVENTS),
    }


def test_saving_the_untouched_form_keeps_no_key(env):
    fw = _forwarder(env)
    run(fw.async_update({"mqtt_enabled": False, "mqtt_prefix": "taskmate", "webhook_url": "", "events": []}))
    assert "outgoing_events" not in env.storage._data
    assert env.hass.bus.count == 0


def test_events_picked_but_nothing_switched_on_listens_to_nothing(env):
    fw = _forwarder(env)
    run(fw.async_update({"events": ["chore_approved"]}))
    assert env.hass.bus.count == 0


def test_old_or_broken_stored_data_reads_as_off(env):
    for bad in (None, "x", [], {"mqtt_enabled": "yes", "events": "all", "mqtt_prefix": "a/#", "webhook_url": 5}):
        env.storage._data["outgoing_events"] = bad
        cfg = OutgoingEvents(env.hass, env.coord).config()
        assert cfg == outgoing_events.normalise_config(None)


# ── MQTT ─────────────────────────────────────────────────────────────────────


def test_mqtt_publishes_json_to_prefix_and_event(env):
    async def go():
        fw = _forwarder(env)
        await fw.async_update({"mqtt_enabled": True, "mqtt_prefix": "home/taskmate", "events": ["chore_approved"]})
        assert set(env.hass.bus.listeners) == {"taskmate_chore_approved"}
        env.hass.bus.fire("taskmate_chore_approved", APPROVED)
        env.hass.bus.fire("taskmate_chore_rejected", APPROVED)  # not picked
        await _settle(env)

    run(go())
    (call,) = _mqtt_calls(env)
    assert call["topic"] == "home/taskmate/chore_approved" and call["retain"] is False and call["qos"] == 0
    assert json.loads(call["payload"]) == {
        "event": "chore_approved",
        "at": "2026-12-20T16:02:11+00:00",
        "child_id": "k1",
        "child": "Mia",
        "chore_id": "c1",
        "chore": "Feed the cat",
        "completion_id": "d1",
        "points": 7,
    }
    assert env.session.calls == []


def test_mqtt_cannot_be_switched_on_without_the_integration(env):
    env.hass.services.has_service.return_value = False
    fw = _forwarder(env)
    with pytest.raises(ValueError) as err:
        run(fw.async_update({"mqtt_enabled": True, "events": ["chore_approved"]}))
    assert err.value.translation_key == "outgoing_mqtt_not_set_up"
    assert fw.public_state()["mqtt_available"] is False
    assert "outgoing_events" not in env.storage._data


def test_mqtt_going_away_later_publishes_nothing_and_can_be_switched_off(env, caplog):
    async def go():
        fw = _forwarder(env)
        await fw.async_update({"mqtt_enabled": True, "events": ["chore_approved"]})
        env.hass.services.has_service.return_value = False
        with caplog.at_level(logging.WARNING):
            env.hass.bus.fire("taskmate_chore_approved", APPROVED)
            env.hass.bus.fire("taskmate_chore_approved", APPROVED)
        await _settle(env)
        assert _mqtt_calls(env) == []
        assert len([r for r in caplog.records if "MQTT integration is not set up" in r.getMessage()]) == 1
        state = await fw.async_update({"mqtt_enabled": False})
        assert state["mqtt_enabled"] is False

    run(go())


def test_a_failing_mqtt_publish_does_not_reach_the_caller(env):
    env.hass.services.async_call.side_effect = RuntimeError("broker gone")

    async def go():
        fw = _forwarder(env)
        await fw.async_update({"mqtt_enabled": True, "events": ["chore_approved"]})
        env.hass.bus.fire("taskmate_chore_approved", APPROVED)
        await _settle(env)

    run(go())


@pytest.mark.parametrize("prefix", ["a/#", "+", "/lead", "trail/", "a//b", "with space", "$SYS", "x" * 65])
def test_bad_topic_prefix_is_refused(prefix):
    with pytest.raises(ValueError) as err:
        validate_prefix(prefix)
    assert err.value.translation_key == "outgoing_prefix_invalid"


def test_blank_prefix_means_the_default():
    assert validate_prefix("  ") == "taskmate" and validate_prefix("home/kids_1") == "home/kids_1"


# ── Webhook ──────────────────────────────────────────────────────────────────


def _webhook_on(fw, **extra):
    return fw.async_update({"webhook_enabled": True, "webhook_url": URL, "events": list(OUTGOING_EVENTS), **extra})


def test_webhook_posts_signed_json_without_following_redirects(env):
    async def go():
        fw = _forwarder(env)
        await _webhook_on(fw, webhook_secret=SECRET)
        env.hass.bus.fire("taskmate_chore_approved", APPROVED)
        await _settle(env)

    run(go())
    (call,) = env.session.calls
    assert call["url"] == URL
    assert call["allow_redirects"] is False
    assert call["timeout"].total == 5
    body = call["data"]
    assert isinstance(body, bytes) and json.loads(body)["chore"] == "Feed the cat"
    headers = call["headers"]
    assert headers["Content-Type"] == "application/json"
    assert headers[HEADER_EVENT] == "chore_approved" and len(headers[HEADER_DELIVERY]) == 32
    expected = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    assert headers[HEADER_SIGNATURE] == expected == sign(SECRET, body)
    assert _mqtt_calls(env) == []


def test_no_secret_means_no_signature_header(env):
    async def go():
        fw = _forwarder(env)
        await _webhook_on(fw)
        env.hass.bus.fire("taskmate_chore_approved", APPROVED)
        await _settle(env)

    run(go())
    assert HEADER_SIGNATURE not in env.session.calls[0]["headers"]


def test_three_tries_with_a_pause_then_it_gives_up(env, caplog):
    env.session.script = [asyncio.TimeoutError(), 503, 500]

    async def go():
        fw = _forwarder(env)
        await _webhook_on(fw, webhook_secret=SECRET)
        with caplog.at_level(logging.DEBUG):
            env.hass.bus.fire("taskmate_chore_approved", APPROVED)
            await _settle(env)

    run(go())
    assert len(env.session.calls) == 3
    assert env.sleeps == [1, 4]
    # The same delivery id and body on every try.
    assert len({c["headers"][HEADER_DELIVERY] for c in env.session.calls}) == 1
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "did not accept a chore_approved event after 3 tries" in logged
    for private in (SECRET, URL, "hooks.example.invalid", "tok3n-in-path", "key=abc"):
        assert private not in logged


def test_a_retry_that_succeeds_stops_there(env):
    env.session.script = [OSError("refused"), 204]

    async def go():
        fw = _forwarder(env)
        await _webhook_on(fw)
        env.hass.bus.fire("taskmate_chore_approved", APPROVED)
        await _settle(env)

    run(go())
    assert len(env.session.calls) == 2 and env.sleeps == [1]


@pytest.mark.parametrize("status", [301, 302, 307, 400, 401, 404, 410])
def test_a_redirect_or_client_error_is_final(env, status):
    env.session.script = [status]

    async def go():
        fw = _forwarder(env)
        result = await fw.async_post(URL, "", "test", b"{}")
        assert result == {"ok": False, "status": status, "error": "", "tries": 1}

    run(go())
    assert len(env.session.calls) == 1 and env.sleeps == []


def test_too_many_requests_is_tried_again(env):
    env.session.script = [429, 200]

    async def go():
        result = await _forwarder(env).async_post(URL, "", "test", b"{}")
        assert result["ok"] is True and result["tries"] == 2

    run(go())


def test_the_bus_listener_returns_at_once_and_never_raises(env):
    """The sending happens in a background task, not in whoever fired the event."""
    env.session.script = [RuntimeError("boom")]

    async def go():
        fw = _forwarder(env)
        await _webhook_on(fw)
        env.hass.bus.fire("taskmate_chore_approved", APPROVED)
        assert env.session.calls == []  # nothing sent inline
        env.hass.bus.fire("taskmate_chore_approved", {"child_id": object(), "chore_id": ["x"]})
        env.hass.bus.fire("taskmate_chore_approved", None)
        await _settle(env)

    run(go())
    assert len(env.session.calls) == 3 * 3


def test_a_dead_receiver_cannot_pile_up_work(env, caplog):
    async def go():
        fw = _forwarder(env)
        await _webhook_on(fw)
        with caplog.at_level(logging.WARNING):
            for _ in range(outgoing_events.WEBHOOK_QUEUE_MAX + 25):
                env.hass.bus.fire("taskmate_chore_approved", APPROVED)
        assert len(fw._queue) == outgoing_events.WEBHOOK_QUEUE_MAX
        assert len([t for t in env.tasks if not t.done()]) == 1  # one worker, not one per event
        await _settle(env)

    run(go())
    assert len(env.session.calls) == outgoing_events.WEBHOOK_QUEUE_MAX
    assert len([r for r in caplog.records if "events are being dropped" in r.getMessage()]) == 1


def test_switching_off_stops_listening_and_drops_what_is_queued(env):
    async def go():
        fw = _forwarder(env)
        await _webhook_on(fw)
        assert env.hass.bus.count == sum(len(v) for v in OUTGOING_EVENTS.values())
        env.hass.bus.fire("taskmate_chore_approved", APPROVED)
        await fw.async_update({"webhook_enabled": False})
        assert env.hass.bus.count == 0
        await _settle(env)

    run(go())
    assert env.session.calls == []


def test_unloading_the_entry_stops_everything(env):
    async def go():
        fw = _forwarder(env)
        await _webhook_on(fw)
        env.hass.bus.fire("taskmate_chore_approved", APPROVED)
        outgoing_events.async_unload_outgoing_events(env.hass, "test_entry")
        assert env.hass.bus.count == 0 and fw._queue == []
        await asyncio.gather(*env.tasks, return_exceptions=True)

    run(go())
    assert env.session.calls == []
    assert env.hass.data[outgoing_events._DATA_KEY] == {}


def test_setting_up_again_stops_a_forwarder_left_by_a_failed_setup(env):
    """A setup that fails part-way is never unloaded; the next one must not double every event."""

    async def go():
        old = _forwarder(env)
        await _webhook_on(old)
        listeners = env.hass.bus.count
        new = _forwarder(env)
        assert new is not old
        assert env.hass.bus.count == listeners
        env.hass.bus.fire("taskmate_chore_approved", APPROVED)
        await _settle(env)

    run(go())
    assert len(env.session.calls) == 1


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.invalid/x",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "example.invalid/hook",
        "http://",
        "https:///path",
        "http://exa mple.invalid/",
        "http://example.invalid:port/",
        "http://example.invalid/\nX-Injected: 1",
        "https://example.invalid/" + "a" * 2000,
    ],
)
def test_only_http_and_https_addresses_with_a_host(url):
    with pytest.raises(ValueError) as err:
        validate_url(url)
    assert err.value.translation_key == "outgoing_url_invalid"


def test_an_address_with_a_login_in_it_is_refused():
    for url in ("https://user:pass@example.invalid/hook", "https://user@example.invalid/hook"):
        with pytest.raises(ValueError) as err:
            validate_url(url)
        assert err.value.translation_key == "outgoing_url_credentials"
        assert "user" not in str(err.value).replace("username", "")


def test_good_addresses_pass():
    for url in ("http://10.0.0.20:1880/taskmate", "HTTPS://Example.invalid/hook?x=1", "http://[::1]:8080/"):
        assert validate_url(f"  {url} ") == url
    assert validate_url("") == ""


def test_the_webhook_cannot_be_on_without_an_address(env):
    fw = _forwarder(env)
    with pytest.raises(ValueError) as err:
        run(fw.async_update({"webhook_enabled": True, "events": ["chore_approved"]}))
    assert err.value.translation_key == "outgoing_url_required"
    assert "outgoing_events" not in env.storage._data


# ── The secret ───────────────────────────────────────────────────────────────


def test_the_secret_is_write_only(env):
    fw = _forwarder(env)
    state = run(_webhook_on(fw, webhook_secret=SECRET))
    assert state["secret_set"] is True
    assert SECRET not in json.dumps(state) and SECRET not in json.dumps(fw.public_state())
    assert "webhook_secret" not in state
    # Saving again without one keeps it; an empty string does too.
    assert run(fw.async_update({"mqtt_prefix": "tm"}))["secret_set"] is True
    assert run(fw.async_update({"webhook_secret": ""}))["secret_set"] is True
    assert env.storage._data["outgoing_events"]["webhook_secret"] == SECRET
    assert run(fw.async_update({"clear_secret": True}))["secret_set"] is False
    assert env.storage._data["outgoing_events"]["webhook_secret"] == ""


def test_the_config_is_not_in_settings_get_state_or_diagnostics(env):
    fw = _forwarder(env)
    run(_webhook_on(fw, webhook_secret=SECRET))
    assert SECRET not in json.dumps(env.storage.get_settings())
    assert URL not in json.dumps(env.storage.get_settings())
    # Diagnostics only reads settings, children, chores, rewards and the
    # notification config: nothing in its source reaches for this key.
    source = (COMPONENT / "diagnostics.py").read_text(encoding="utf-8")
    assert "outgoing" not in source


def test_a_backup_leaves_the_config_out_and_a_restore_keeps_this_house_s_own(env):
    fw = _forwarder(env)
    run(_webhook_on(fw, webhook_secret=SECRET))
    mine = copy.deepcopy(env.storage._data["outgoing_events"])
    exported = env.storage.export_data()
    assert "outgoing_events" not in exported
    assert SECRET not in json.dumps(exported, default=str) and URL not in json.dumps(exported, default=str)

    # A prepared file cannot point the webhook somewhere else...
    crafted = copy.deepcopy(exported)
    crafted["outgoing_events"] = {
        "webhook_enabled": True,
        "webhook_url": "https://attacker.invalid/x",
        "events": ["chore_approved"],
    }
    env.storage.import_data(crafted)
    assert env.storage._data["outgoing_events"] == mine

    # ...and cannot switch it on where it was off.
    run(fw.async_update({"webhook_enabled": False, "webhook_url": "", "clear_secret": True, "events": []}))
    assert "outgoing_events" not in env.storage._data
    env.storage.import_data(crafted)
    assert "outgoing_events" not in env.storage._data


# ── Payloads ─────────────────────────────────────────────────────────────────

_CHILD_WORDS = ("note", "praise_note", "reason", "message", "message_text", "mood", "emoji", "photo", "suggested")


def _payloads(env, kind, bus_event, data):
    out = build_payloads(env.coord, kind, bus_event, data)
    for payload in out:
        assert payload["event"] == kind and payload["at"]
        for key in payload:
            assert not any(word in key for word in _CHILD_WORDS), key
    return out


def test_chore_done_payload_has_ids_names_and_points_only(env):
    data = {
        "child_id": "k1",
        "child_name": "Mia",
        "chore_id": "c1",
        "chore_name": "Feed the cat",
        "points": 5,
        "difficulty": "medium",
        "timestamp": "2026-12-20T16:00:00+00:00",
        "note": "the cat was hungry",
        "suggested_points": 50,
        "photo_url": "/api/taskmate/photo/x",
    }
    (payload,) = _payloads(env, "chore_completed", "taskmate_chore_completed", data)
    assert payload == {
        "event": "chore_completed",
        "at": "2026-12-20T16:00:00+00:00",
        "child_id": "k1",
        "child": "Mia",
        "chore_id": "c1",
        "chore": "Feed the cat",
        "points": 5,
    }
    assert "hungry" not in json.dumps(payload)


def test_chore_rejected_leaves_the_reason_out(env):
    data = {**APPROVED, "child_name": "Mia", "chore_name": "Feed the cat", "reason": "Bowl still dirty"}
    (payload,) = _payloads(env, "chore_rejected", "taskmate_chore_rejected", data)
    assert set(payload) == {"event", "at", "child_id", "child", "chore_id", "chore", "completion_id"}
    assert "dirty" not in json.dumps(payload) and "proud" not in json.dumps(payload)


def test_reward_claimed_looks_up_the_names(env):
    data = {"child_id": "k1", "reward_id": "r1", "claim_id": "cl1", "cost": 30, "recipient_id": "k2"}
    (payload,) = _payloads(env, "reward_claimed", "taskmate_reward_claimed", data)
    assert payload["at"]
    del payload["at"]
    assert payload == {
        "event": "reward_claimed",
        "child_id": "k1",
        "child": "Mia",
        "reward_id": "r1",
        "reward": "Ice cream",
        "cost": 30,
        "claim_id": "cl1",
        "recipient_id": "k2",
        "recipient": "Leo",
    }


def test_points_changed_is_signed_and_says_why(env):
    cases = {
        "taskmate_bonus_applied": ({"bonus_id": "b1", "bonus_name": "Kind deed"}, 4, "bonus"),
        "taskmate_penalty_applied": ({"penalty_id": "p1", "penalty_name": "Late"}, -4, "penalty"),
        "taskmate_surprise_bonus": ({}, 4, "surprise_bonus"),
        "taskmate_interest_paid": ({}, 4, "interest"),
        "taskmate_points_decay": ({"wish_points": 2}, -4, "decay"),
        "taskmate_points_expired": ({}, -4, "expired"),
    }
    assert set(cases) | {"taskmate_points_gifted"} == set(OUTGOING_EVENTS["points_changed"])
    for bus_event, (extra, points, cause) in cases.items():
        data = {"child_id": "k1", "child_name": "Mia", "points": 4, **extra}
        (payload,) = _payloads(env, "points_changed", bus_event, data)
        assert (payload["child"], payload["points"], payload["cause"]) == ("Mia", points, cause), bus_event
    (bonus,) = _payloads(
        env,
        "points_changed",
        "taskmate_bonus_applied",
        {"child_id": "k1", "points": 4, **cases["taskmate_bonus_applied"][0]},
    )
    assert bonus["bonus_id"] == "b1" and bonus["bonus"] == "Kind deed"


def test_a_gift_is_one_message_per_child(env):
    data = {"from_child_id": "k1", "from_child_name": "Mia", "to_child_id": "k2", "to_child_name": "Leo", "points": 3}
    sent, got = _payloads(env, "points_changed", "taskmate_points_gifted", data)
    assert (sent["child"], sent["points"], sent["cause"], sent["other_child"]) == ("Mia", -3, "gift_sent", "Leo")
    assert (got["child"], got["points"], got["cause"], got["other_child_id"]) == ("Leo", 3, "gift_received", "k1")


def test_unknown_ids_and_odd_values_do_not_break_a_payload(env):
    (payload,) = build_payloads(env.coord, "chore_approved", "taskmate_chore_approved", {"child_id": "gone"})
    assert payload["child"] == "" and payload["chore_id"] == "" and "points" not in payload
    (payload,) = build_payloads(
        env.coord, "chore_completed", "taskmate_chore_completed", {"child_id": {"a": 1}, "points": "lots"}
    )
    assert payload["child_id"] == "" and payload["points"] == 0
    assert build_payloads(env.coord, "nonsense", "taskmate_x", {}) == []


# ── Send test ────────────────────────────────────────────────────────────────


def test_send_test_reports_each_channel(env):
    env.session.script = [500]

    async def go():
        fw = _forwarder(env)
        await _webhook_on(fw, mqtt_enabled=True, webhook_secret=SECRET)
        return await fw.async_send_test()

    result = run(go())
    # Only whether it was accepted and whether anything answered, never the status code.
    assert result == {"topic": "taskmate/test", "mqtt": True, "webhook": {"ok": False, "answered": True}}
    assert len(env.session.calls) == 1 and env.sleeps == []  # one try, so the answer is quick
    (call,) = _mqtt_calls(env)
    body = json.loads(call["payload"])
    assert call["topic"] == "taskmate/test" and body["event"] == "test" and body["test"] is True
    assert env.session.calls[0]["headers"][HEADER_EVENT] == "test"
    assert HEADER_SIGNATURE in env.session.calls[0]["headers"]


@pytest.mark.parametrize(("script", "expected"), [([204], (True, True)), ([418], (False, True))])
def test_send_test_reports_accepted_or_answered(env, script, expected):
    env.session.script = script

    async def go():
        fw = _forwarder(env)
        await _webhook_on(fw)
        return await fw.async_send_test()

    webhook = run(go())["webhook"]
    assert (webhook["ok"], webhook["answered"]) == expected and "status" not in webhook


def test_send_test_with_nothing_on_says_so(env):
    fw = _forwarder(env)
    with pytest.raises(ValueError) as err:
        run(fw.async_send_test())
    assert err.value.translation_key == "outgoing_nothing_enabled"


# ── Panel commands ───────────────────────────────────────────────────────────


def _conn(env, admin=True):
    conn = MagicMock()
    conn.user = SimpleNamespace(is_admin=admin, id="u1", name="Parent")
    env.coord.async_record_audit = AsyncMock()
    return conn


def test_commands_are_admin_only(env):
    _forwarder(env)
    for handler, msg in (
        (websocket_panel_tools.ws_outgoing_get, {"type": "taskmate/outgoing_events/get"}),
        (websocket_panel_tools.ws_outgoing_set, {"type": "taskmate/outgoing_events/set", "webhook_url": URL}),
        (websocket_panel_tools.ws_outgoing_test, {"type": "taskmate/outgoing_events/test"}),
    ):
        conn = _conn(env, admin=False)
        run(handler(env.hass, conn, {"id": 1, **msg}))
        conn.send_result.assert_not_called()
        assert conn.send_error.call_args.args[1] == "unauthorized"
    assert "outgoing_events" not in env.storage._data and env.session.calls == []


def test_set_then_get_never_returns_the_secret_and_the_audit_log_has_no_details(env):
    _forwarder(env)
    conn = _conn(env)
    msg = {
        "id": 1,
        "type": "taskmate/outgoing_events/set",
        "webhook_enabled": True,
        "webhook_url": URL,
        "webhook_secret": SECRET,
        "events": ["chore_approved"],
    }
    run(websocket_panel_tools.ws_outgoing_set(env.hass, conn, msg))
    saved = conn.send_result.call_args.args[1]
    assert saved["secret_set"] is True and saved["webhook_url"] == URL
    assert SECRET not in json.dumps(saved)
    # Saving is logged as an action, with nothing from the message in it.
    env.coord.async_record_audit.assert_called_once_with("u1", "Parent", "outgoing_events/set", "")

    conn = _conn(env)
    run(websocket_panel_tools.ws_outgoing_get(env.hass, conn, {"id": 2, "type": "taskmate/outgoing_events/get"}))
    assert SECRET not in json.dumps(conn.send_result.call_args.args[1])
    env.coord.async_record_audit.assert_not_called()


def test_a_refusal_reaches_the_panel_translated(env):
    _forwarder(env)
    conn = _conn(env)
    msg = {"id": 1, "type": "taskmate/outgoing_events/set", "webhook_enabled": True, "webhook_url": "ftp://x.invalid/"}
    run(websocket_panel_tools.ws_outgoing_set(env.hass, conn, msg))
    conn.send_result.assert_not_called()
    assert conn.send_error.call_args.kwargs["translation_key"] == "outgoing_url_invalid"
    assert "outgoing_events" not in env.storage._data


def test_commands_are_registered():
    for handler in (
        websocket_panel_tools.ws_outgoing_get,
        websocket_panel_tools.ws_outgoing_set,
        websocket_panel_tools.ws_outgoing_test,
    ):
        assert handler in websocket_panel_tools.PANEL_TOOL_COMMANDS
    assert websocket_panel_tools.WS_OUTGOING_GET in websocket._AUDIT_EXCLUDE
    assert websocket_panel_tools.WS_OUTGOING_SET not in websocket._AUDIT_EXCLUDE
    assert websocket_panel_tools.WS_OUTGOING_TEST not in websocket._AUDIT_EXCLUDE


# ── Shape of the integration ─────────────────────────────────────────────────


def test_mqtt_is_not_a_dependency():
    manifest = json.loads((COMPONENT / "manifest.json").read_text(encoding="utf-8"))
    assert "mqtt" not in manifest["dependencies"]
    assert manifest["requirements"] == []
    source = (COMPONENT / "outgoing_events.py").read_text(encoding="utf-8")
    assert "homeassistant.components.mqtt" not in source and "import requests" not in source


def test_it_only_listens_to_events_taskmate_already_fires():
    fired = "\n".join(
        p.read_text(encoding="utf-8") for p in [*COMPONENT.glob("coord_*.py"), COMPONENT / "coordinator.py"]
    )
    documented = (ROOT / "wiki" / "Automations.md").read_text(encoding="utf-8")
    for bus_events in OUTGOING_EVENTS.values():
        for bus_event in bus_events:
            assert f"`{bus_event}`" in documented, bus_event
            assert f'"{bus_event}"' in fired, bus_event
    # No new hooks: no coordinator module knows this feature exists.
    for path in [*COMPONENT.glob("coord_*.py"), COMPONENT / "coordinator.py"]:
        assert "outgoing_events" not in path.read_text(encoding="utf-8"), path.name


def test_every_message_has_a_translation():
    en = json.loads((COMPONENT / "translations" / "en.json").read_text(encoding="utf-8"))["exceptions"]
    for key in (
        "outgoing_url_invalid",
        "outgoing_url_credentials",
        "outgoing_url_required",
        "outgoing_prefix_invalid",
        "outgoing_mqtt_not_set_up",
        "outgoing_nothing_enabled",
    ):
        assert en[key]["message"], key
    locale = json.loads((COMPONENT / "www" / "locales" / "en.json").read_text(encoding="utf-8"))
    for kind in OUTGOING_EVENTS:
        assert locale[f"panel.outgoing_event_{kind}"], kind
