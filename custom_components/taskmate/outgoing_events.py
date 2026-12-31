"""Outgoing events: forward chosen TaskMate events to MQTT and a webhook.

TaskMate already fires ``taskmate_*`` events on Home Assistant's bus. This
module listens to a handful of them and passes each one on, so another system
can follow along without anybody writing an automation:

* **MQTT** — JSON published to ``<prefix>/<event>`` through Home Assistant's
  own MQTT integration, when that is set up. TaskMate does not depend on it.
* **Webhook** — a JSON ``POST`` to one address an admin typed in.

Off by default: with nothing switched on there is no bus listener at all.

The webhook is a request this server makes to an address somebody supplied,
so it is kept on a short lead: http/https only, Home Assistant's shared
client session, a 5 second timeout, three tries with a pause between them,
redirects not followed, a bounded queue worked by one background task so a
dead receiver can neither pile up work nor hold up the event loop. The body
can be signed with HMAC-SHA256. The signing secret and the address are never
logged, the secret is never sent back to the browser, and the whole config
lives outside ``settings`` so it stays out of get_state, the diagnostics
download and TaskMate's own backup file. It is still in TaskMate's storage
file, so Home Assistant's backups include it like the rest of TaskMate's data.

What is sent is built from an allowlist: ids, names and numbers. Notes,
photos, moods, reasons and anything else a child typed never leave.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import re
import uuid
from typing import Any
from urllib.parse import urlsplit

import aiohttp
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .authz import is_own_event
from .errors import TaskMateError

_LOGGER = logging.getLogger(__name__)

# What an admin can pick, and the bus events behind each choice. "Points
# changed" covers the changes that are not a chore or a reward: those have
# their own entries.
OUTGOING_EVENTS: dict[str, tuple[str, ...]] = {
    "chore_completed": ("taskmate_chore_completed",),
    "chore_approved": ("taskmate_chore_approved",),
    "chore_rejected": ("taskmate_chore_rejected",),
    "reward_claimed": ("taskmate_reward_claimed",),
    "points_changed": (
        "taskmate_bonus_applied",
        "taskmate_penalty_applied",
        "taskmate_points_gifted",
        "taskmate_surprise_bonus",
        "taskmate_interest_paid",
        "taskmate_points_decay",
        "taskmate_points_expired",
    ),
}
TEST_EVENT = "test"

# Why the points moved, by bus event, and whether the child lost them.
_POINTS_CAUSES: dict[str, tuple[str, int]] = {
    "taskmate_bonus_applied": ("bonus", 1),
    "taskmate_penalty_applied": ("penalty", -1),
    "taskmate_surprise_bonus": ("surprise_bonus", 1),
    "taskmate_interest_paid": ("interest", 1),
    "taskmate_points_decay": ("decay", -1),
    "taskmate_points_expired": ("expired", -1),
}

DEFAULT_PREFIX = "taskmate"
MAX_URL_LENGTH = 2000
MAX_SECRET_LENGTH = 200
MAX_PREFIX_LENGTH = 64
_MAX_TEXT = 200

WEBHOOK_TIMEOUT = 5  # seconds, for one try
WEBHOOK_TRIES = 3
WEBHOOK_BACKOFF = (1, 4)  # seconds to wait before the second and third try
WEBHOOK_QUEUE_MAX = 50

HEADER_SIGNATURE = "X-TaskMate-Signature"
HEADER_EVENT = "X-TaskMate-Event"
HEADER_DELIVERY = "X-TaskMate-Delivery"

# One or more levels of letters, digits, "-" and "_". No wildcards, no "$".
_PREFIX_RE = re.compile(r"^[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*$")

_DATA_KEY = "taskmate_outgoing_events"


def _get_session(hass: HomeAssistant):
    """Home Assistant's shared aiohttp session (imported late: tests stub it)."""
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    return async_get_clientsession(hass)


# ── Config ───────────────────────────────────────────────────────────────────


def normalise_config(raw: Any) -> dict[str, Any]:
    """The stored config with every field present and of the right type."""
    raw = raw if isinstance(raw, dict) else {}
    prefix = raw.get("mqtt_prefix")
    events = raw.get("events")
    return {
        "mqtt_enabled": raw.get("mqtt_enabled") is True,
        "mqtt_prefix": prefix if isinstance(prefix, str) and _PREFIX_RE.match(prefix) else DEFAULT_PREFIX,
        "webhook_enabled": raw.get("webhook_enabled") is True,
        "webhook_url": raw.get("webhook_url") if isinstance(raw.get("webhook_url"), str) else "",
        "webhook_secret": raw.get("webhook_secret") if isinstance(raw.get("webhook_secret"), str) else "",
        "events": [e for e in OUTGOING_EVENTS if isinstance(events, list) and e in events],
    }


def validate_url(value: Any) -> str:
    """A webhook address: http or https, a host, no login in it. Blank is allowed."""
    url = str(value or "").strip()
    if not url:
        return ""
    if len(url) > MAX_URL_LENGTH or any(ch.isspace() or ord(ch) < 32 for ch in url):
        raise TaskMateError("outgoing_url_invalid")
    try:
        parts = urlsplit(url)
        host = parts.hostname
        _ = parts.port  # raises on a port that is not a number
    except ValueError:
        raise TaskMateError("outgoing_url_invalid") from None
    if parts.scheme.lower() not in ("http", "https") or not host:
        raise TaskMateError("outgoing_url_invalid")
    if parts.username is not None or parts.password is not None:
        raise TaskMateError("outgoing_url_credentials")
    return url


def validate_prefix(value: Any) -> str:
    prefix = str(value or "").strip()
    if not prefix:
        return DEFAULT_PREFIX
    if len(prefix) > MAX_PREFIX_LENGTH or not _PREFIX_RE.match(prefix):
        raise TaskMateError("outgoing_prefix_invalid")
    return prefix


def mqtt_available(hass: HomeAssistant) -> bool:
    """Is Home Assistant's MQTT integration set up and able to publish?"""
    try:
        return hass.services.has_service("mqtt", "publish") is True
    except Exception:  # noqa: BLE001
        return False


# ── Payloads ─────────────────────────────────────────────────────────────────


def _text(value: Any) -> str:
    return str(value)[:_MAX_TEXT] if isinstance(value, (str, int)) and not isinstance(value, bool) else ""


def _number(value: Any) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return value


def _name(getter, item_id: str, given: Any = "") -> str:
    """A name from the event, or looked up by id when the event has none."""
    if isinstance(given, str) and given:
        return given[:_MAX_TEXT]
    if not item_id:
        return ""
    try:
        return _text(getattr(getter(item_id), "name", "") or "")
    except Exception:  # noqa: BLE001
        return ""


def _awarded_points(coordinator, completion_id: str) -> int | None:
    """What an approved completion paid, read from the stored record."""
    if not completion_id:
        return None
    try:
        for record in coordinator.storage.data.get("completions", []) or []:
            if isinstance(record, dict) and record.get("id") == completion_id:
                value = record.get("points_awarded")
                return value if isinstance(value, int) and not isinstance(value, bool) else None
    except Exception:  # noqa: BLE001
        return None
    return None


def _when(data: dict[str, Any]) -> str:
    stamp = data.get("timestamp")
    return stamp if isinstance(stamp, str) and stamp else dt_util.now().isoformat()


def build_payloads(coordinator, kind: str, bus_event: str, data: dict[str, Any]) -> list[dict[str, Any]]:
    """The messages to send for one bus event.

    Every field is picked by name from the event and coerced, so a field a
    future version adds to the bus event (or a note that is on it today) is
    never forwarded by accident. A gift of points becomes two messages, one
    per child.
    """
    data = data if isinstance(data, dict) else {}
    base: dict[str, Any] = {"event": kind, "at": _when(data)}

    def child(child_id: Any, given: Any = "") -> dict[str, Any]:
        cid = _text(child_id)
        return {"child_id": cid, "child": _name(coordinator.get_child, cid, given)}

    if kind in ("chore_completed", "chore_approved", "chore_rejected"):
        chore_id = _text(data.get("chore_id"))
        out = {
            **base,
            **child(data.get("child_id"), data.get("child_name")),
            "chore_id": chore_id,
            "chore": _name(coordinator.get_chore, chore_id, data.get("chore_name")),
        }
        completion_id = _text(data.get("completion_id"))
        if completion_id:
            out["completion_id"] = completion_id
        if kind == "chore_completed":
            out["points"] = _number(data.get("points"))
        elif kind == "chore_approved":
            points = _awarded_points(coordinator, completion_id)
            if points is not None:
                out["points"] = points
        return [out]

    if kind == "reward_claimed":
        reward_id = _text(data.get("reward_id"))
        out = {
            **base,
            **child(data.get("child_id"), data.get("child_name")),
            "reward_id": reward_id,
            "reward": _name(coordinator.get_reward, reward_id, data.get("reward_name")),
            "cost": _number(data.get("cost")),
        }
        claim_id = _text(data.get("claim_id"))
        if claim_id:
            out["claim_id"] = claim_id
        recipient_id = _text(data.get("recipient_id"))
        if recipient_id:
            out["recipient_id"] = recipient_id
            out["recipient"] = _name(coordinator.get_child, recipient_id)
        return [out]

    if kind == "points_changed":
        points = abs(_number(data.get("points")))
        if bus_event == "taskmate_points_gifted":
            giver = child(data.get("from_child_id"), data.get("from_child_name"))
            taker = child(data.get("to_child_id"), data.get("to_child_name"))
            return [
                {
                    **base,
                    **giver,
                    "points": -points,
                    "cause": "gift_sent",
                    "other_child_id": taker["child_id"],
                    "other_child": taker["child"],
                },
                {
                    **base,
                    **taker,
                    "points": points,
                    "cause": "gift_received",
                    "other_child_id": giver["child_id"],
                    "other_child": giver["child"],
                },
            ]
        cause, sign = _POINTS_CAUSES.get(bus_event, ("", 1))
        if not cause:
            return []
        out = {**base, **child(data.get("child_id"), data.get("child_name")), "points": sign * points, "cause": cause}
        for what in ("bonus", "penalty"):
            if cause == what and data.get(f"{what}_id"):
                out[f"{what}_id"] = _text(data.get(f"{what}_id"))
                out[what] = _text(data.get(f"{what}_name"))
        return [out]

    return []


def encode(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def sign(secret: str, body: bytes) -> str:
    """The value of the signature header: ``sha256=`` + HMAC-SHA256 of the body, in hex."""
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


# ── The forwarder ────────────────────────────────────────────────────────────


class OutgoingEvents:
    """Listens to the chosen bus events for one config entry and forwards them."""

    def __init__(self, hass: HomeAssistant, coordinator) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self._unsubs: list = []
        self._queue: list[tuple[str, bytes]] = []
        self._worker: asyncio.Task | None = None
        self._dropped_logged = False
        self._mqtt_missing_logged = False

    # -- config ------------------------------------------------------------

    def config(self) -> dict[str, Any]:
        return normalise_config(self.coordinator.storage.get_outgoing_events())

    def public_state(self) -> dict[str, Any]:
        """What the panel is given. The secret itself never leaves the server."""
        cfg = self.config()
        secret = cfg.pop("webhook_secret")
        return {
            **cfg,
            "secret_set": bool(secret),
            "mqtt_available": mqtt_available(self.hass),
            "event_types": list(OUTGOING_EVENTS),
        }

    async def async_update(self, changes: dict[str, Any]) -> dict[str, Any]:
        """Validate and store a change from the panel, then re-subscribe.

        ``webhook_secret`` is only replaced when a non-empty one is given;
        ``clear_secret`` removes it. Leaving both out keeps what is stored.
        """
        cfg = self.config()
        if "mqtt_prefix" in changes:
            cfg["mqtt_prefix"] = validate_prefix(changes["mqtt_prefix"])
        if "webhook_url" in changes:
            cfg["webhook_url"] = validate_url(changes["webhook_url"])
        if changes.get("clear_secret") is True:
            cfg["webhook_secret"] = ""
        secret = changes.get("webhook_secret")
        if isinstance(secret, str) and secret:
            cfg["webhook_secret"] = secret[:MAX_SECRET_LENGTH]
        if "events" in changes:
            picked = changes["events"] or []
            cfg["events"] = [e for e in OUTGOING_EVENTS if e in picked]
        if "webhook_enabled" in changes:
            cfg["webhook_enabled"] = changes["webhook_enabled"] is True
        if "mqtt_enabled" in changes:
            turning_on = changes["mqtt_enabled"] is True and not cfg["mqtt_enabled"]
            if turning_on and not mqtt_available(self.hass):
                raise TaskMateError("outgoing_mqtt_not_set_up")
            cfg["mqtt_enabled"] = changes["mqtt_enabled"] is True
        if cfg["webhook_enabled"] and not cfg["webhook_url"]:
            raise TaskMateError("outgoing_url_required")

        # Stored only when it differs from "never touched", so an install that
        # looked at the page and left it alone keeps no key at all.
        self.coordinator.storage.set_outgoing_events({} if cfg == normalise_config(None) else cfg)
        await self.coordinator.storage.async_save()
        self.async_start()
        return self.public_state()

    # -- listening ---------------------------------------------------------

    @callback
    def async_start(self) -> None:
        """(Re)subscribe to the bus events the current config needs, if any."""
        self._unsubscribe()
        cfg = self.config()
        if not (cfg["mqtt_enabled"] or cfg["webhook_enabled"]):
            return
        for kind in cfg["events"]:
            for bus_event in OUTGOING_EVENTS[kind]:
                self._unsubs.append(self.hass.bus.async_listen(bus_event, self._make_listener(kind, bus_event)))

    @callback
    def async_stop(self) -> None:
        """Stop listening and drop anything still waiting to be sent."""
        self._unsubscribe()
        self._queue.clear()
        if self._worker is not None and not self._worker.done():
            self._worker.cancel()
        self._worker = None

    def _unsubscribe(self) -> None:
        for unsub in self._unsubs:
            try:
                unsub()
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Outgoing events: a listener was already gone")
        self._unsubs = []

    def _make_listener(self, kind: str, bus_event: str):
        @callback
        def _on_event(event) -> None:
            # A bus listener: whatever goes wrong here must never reach the
            # code that fired the event.
            if not is_own_event(event):
                return
            try:
                for payload in build_payloads(self.coordinator, kind, bus_event, getattr(event, "data", None) or {}):
                    self._dispatch(kind, payload, self.config())
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Outgoing events: could not forward a %s event", kind)

        return _on_event

    # -- sending -----------------------------------------------------------

    @callback
    def _dispatch(self, kind: str, payload: dict[str, Any], cfg: dict[str, Any]) -> None:
        body = encode(payload)
        if cfg["mqtt_enabled"]:
            self._publish_mqtt(cfg["mqtt_prefix"], kind, body)
        if cfg["webhook_enabled"] and cfg["webhook_url"]:
            self._enqueue(kind, body.encode("utf-8"))

    def _mqtt_call(self, prefix: str, kind: str, body: str, *, blocking: bool):
        return self.hass.services.async_call(
            "mqtt",
            "publish",
            {"topic": f"{prefix}/{kind}", "payload": body, "qos": 0, "retain": False},
            blocking=blocking,
        )

    def _publish_mqtt(self, prefix: str, kind: str, body: str) -> None:
        if not mqtt_available(self.hass):
            if not self._mqtt_missing_logged:
                self._mqtt_missing_logged = True
                _LOGGER.warning(
                    "Outgoing events: MQTT is switched on but Home Assistant's MQTT integration is not set up; "
                    "nothing is published until it is"
                )
            return
        self._mqtt_missing_logged = False
        self._spawn(self._async_publish_mqtt(prefix, kind, body), "taskmate outgoing events mqtt")

    async def _async_publish_mqtt(self, prefix: str, kind: str, body: str) -> bool:
        try:
            await self._mqtt_call(prefix, kind, body, blocking=True)
        except asyncio.CancelledError:
            raise
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Outgoing events: MQTT publish of a %s event failed (%s)", kind, type(err).__name__)
            return False
        return True

    def _spawn(self, coro, name: str):
        return self.hass.async_create_background_task(coro, name)

    def _enqueue(self, kind: str, body: bytes) -> None:
        if len(self._queue) >= WEBHOOK_QUEUE_MAX:
            if not self._dropped_logged:
                self._dropped_logged = True
                _LOGGER.warning(
                    "Outgoing events: the webhook is not keeping up; events are being dropped until it answers again"
                )
            return
        self._queue.append((kind, body))
        if self._worker is None or self._worker.done():
            self._worker = self._spawn(self._drain(), "taskmate outgoing events webhook")

    async def _drain(self) -> None:
        """Send what is queued, one at a time, then finish."""
        while self._queue:
            kind, body = self._queue.pop(0)
            cfg = self.config()
            if not (cfg["webhook_enabled"] and cfg["webhook_url"]):
                continue
            try:
                result = await self.async_post(cfg["webhook_url"], cfg["webhook_secret"], kind, body)
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Outgoing events: webhook delivery failed (%s)", type(err).__name__)
                continue
            if result["ok"]:
                self._dropped_logged = False
            else:
                # Never the address: it can carry a token in its path or query.
                _LOGGER.warning(
                    "Outgoing events: the webhook did not accept a %s event after %d tries (%s)",
                    kind,
                    result["tries"],
                    result["status"] or result["error"] or "no answer",
                )

    async def async_post(
        self, url: str, secret: str, kind: str, body: bytes, *, tries: int = WEBHOOK_TRIES
    ) -> dict[str, Any]:
        """POST one message. Returns ``{ok, status, error, tries}``; never raises on a failed send.

        A network error, a timeout, a 429 or a 5xx is tried again, up to
        ``tries`` times in all. Anything else (a redirect, a 4xx) is final:
        the receiver has answered and asking again would not change it.
        """
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "TaskMate",
            HEADER_EVENT: kind,
            HEADER_DELIVERY: uuid.uuid4().hex,
        }
        if secret:
            headers[HEADER_SIGNATURE] = sign(secret, body)
        session = _get_session(self.hass)
        status = 0
        error = ""
        attempt = 0
        for attempt in range(1, max(1, tries) + 1):
            if attempt > 1:
                await asyncio.sleep(WEBHOOK_BACKOFF[min(attempt - 2, len(WEBHOOK_BACKOFF) - 1)])
            status, error = 0, ""
            try:
                async with session.post(
                    url,
                    data=body,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=WEBHOOK_TIMEOUT),
                    allow_redirects=False,
                ) as resp:
                    status = int(resp.status)
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001
                # The class name only: aiohttp's messages include the address.
                error = type(err).__name__
                continue
            if 200 <= status < 300:
                return {"ok": True, "status": status, "error": "", "tries": attempt}
            if status != 429 and status < 500:
                break
        return {"ok": False, "status": status, "error": error, "tries": attempt}

    async def async_send_test(self) -> dict[str, Any]:
        """Send one test message to whatever is switched on and say how it went.

        One try for the webhook, so the answer comes back within the timeout.
        """
        cfg = self.config()
        if not (cfg["mqtt_enabled"] or (cfg["webhook_enabled"] and cfg["webhook_url"])):
            raise TaskMateError("outgoing_nothing_enabled")
        body = encode({"event": TEST_EVENT, "at": dt_util.now().isoformat(), "test": True})
        result: dict[str, Any] = {"topic": "", "mqtt": None, "webhook": None}
        if cfg["mqtt_enabled"]:
            result["topic"] = f"{cfg['mqtt_prefix']}/{TEST_EVENT}"
            result["mqtt"] = mqtt_available(self.hass) and await self._async_publish_mqtt(
                cfg["mqtt_prefix"], TEST_EVENT, body
            )
        if cfg["webhook_enabled"] and cfg["webhook_url"]:
            sent = await self.async_post(
                cfg["webhook_url"], cfg["webhook_secret"], TEST_EVENT, body.encode("utf-8"), tries=1
            )
            # Whether it was accepted, and whether anything answered at all.
            result["webhook"] = {"ok": sent["ok"], "answered": bool(sent["status"])}
        return result


# ── Wiring ───────────────────────────────────────────────────────────────────


def async_setup_outgoing_events(hass: HomeAssistant, entry_id: str, coordinator) -> OutgoingEvents:
    """Create the forwarder for a config entry and start it (a no-op when off)."""
    store = hass.data.setdefault(_DATA_KEY, {})
    # A setup that failed part-way is never unloaded, so stop a forwarder left
    # behind by it: otherwise its listeners would send every event a second time.
    stale = store.pop(entry_id, None)
    if stale is not None:
        stale.async_stop()
    forwarder = OutgoingEvents(hass, coordinator)
    store[entry_id] = forwarder
    forwarder.async_start()
    return forwarder


def async_unload_outgoing_events(hass: HomeAssistant, entry_id: str) -> None:
    forwarder = (hass.data.get(_DATA_KEY) or {}).pop(entry_id, None)
    if forwarder is not None:
        forwarder.async_stop()


def get_outgoing_events(hass: HomeAssistant, coordinator) -> OutgoingEvents:
    """The forwarder that belongs to ``coordinator``."""
    store = hass.data.get(_DATA_KEY)
    if isinstance(store, dict):
        for forwarder in store.values():
            if isinstance(forwarder, OutgoingEvents) and forwarder.coordinator is coordinator:
                return forwarder
    raise TaskMateError("taskmate_not_initialised")
