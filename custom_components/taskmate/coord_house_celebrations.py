"""Light and speaker celebrations ("Around the house").

When a chore is approved, a badge is earned, a reward is approved or the
family goal is reached, the lights a parent chose flash twice in a colour and
a speaker says well done. Off by default; nothing here runs until an admin
switches it on in Settings.

The limits that keep this from becoming "TaskMate can do anything to your
house":

  * Only ``light.*`` entities are flashed and only a ``media_player.*`` is
    spoken through. The list is validated when it is saved and filtered again
    every time it is read.
  * The lights are captured first with Home Assistant's own ``scene.create``
    snapshot and put back with ``scene.turn_on``, whatever happens in between.
    If the snapshot can't be taken, nothing flashes.
  * The words are fixed sentences from the locale catalogue. The only things
    filled in are the child's name and the badge or reward name, each looked up
    in TaskMate's own data, never taken from the event or the caller.
  * One celebration runs at a time, so two can never fight over the same
    lights. A few wait in a short queue; a repeat of one already waiting, or
    anything past the queue's length, is dropped.

It listens to the bus events TaskMate already fires and does its work in a
background task, so an approval never waits for a light.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from collections import deque
from typing import Any

import voluptuous as vol
from homeassistant.core import callback
from homeassistant.util import dt as dt_util

from . import notify_strings
from .authz import is_own_event
from .timewindow import is_within_window

_LOGGER = logging.getLogger(__name__)

HOUSE_SETTING = "house_celebrations"

# Our name for each moment, and the bus event that announces it.
HOUSE_EVENTS = ("approved", "badge", "reward", "family_goal")
HOUSE_BUS_EVENTS = {
    "taskmate_chore_approved": "approved",
    "taskmate_badge_earned": "badge",
    "taskmate_reward_approved": "reward",
    "taskmate_family_goal_reached": "family_goal",
}
HOUSE_DEFAULT_COLORS = {
    "approved": "#2ecc71",
    "badge": "#f1c40f",
    "reward": "#9b59b6",
    "family_goal": "#3498db",
}
# The fixed sentence for each moment (``notify.<key>`` in the locale files).
_SPEECH_KEYS = {
    "approved": "house_approved",
    "badge": "house_badge",
    "reward": "house_reward",
    "family_goal": "house_family_goal",
}

HOUSE_MAX_LIGHTS = 20
HOUSE_MAX_QUEUE = 4
HOUSE_FLASHES = 2
HOUSE_FLASH_ON = 0.6  # seconds lit
HOUSE_FLASH_OFF = 0.4  # seconds dark between flashes
HOUSE_CALL_TIMEOUT = 10  # seconds for any one light or scene call
HOUSE_SPEAK_TIMEOUT = 30
HOUSE_SPEECH_GAP = 4  # seconds, so the next sentence doesn't cut this one off
HOUSE_NAME_MAX = 80
HOUSE_SCENE_ID = "taskmate_house_celebration"

_LIGHT_RE = re.compile(r"^light\.[a-z0-9_]+$")
_SPEAKER_RE = re.compile(r"^media_player\.[a-z0-9_]+$")
_COLOR_RE = re.compile(r"^#[0-9a-f]{6}$")
_COLOR_MODES = {"hs", "rgb", "rgbw", "rgbww", "xy"}
_ALLOWED_KEYS = {"enabled", "lights", "speaker", "quiet_hours", "child_colors", "events"}


def validate_house_celebrations(value: Any) -> dict[str, Any]:
    """Voluptuous validator for the saved setting. Strict: junk is refused."""
    if not isinstance(value, dict):
        raise vol.Invalid("expected the house celebration settings")
    unknown = set(value) - _ALLOWED_KEYS
    if unknown:
        raise vol.Invalid(f"unknown house celebration setting '{sorted(unknown)[0]}'")
    for key in ("enabled", "quiet_hours", "child_colors"):
        if key in value and not isinstance(value[key], bool):
            raise vol.Invalid(f"'{key}' must be on or off")

    lights = value.get("lights", [])
    if not isinstance(lights, list) or len(lights) > HOUSE_MAX_LIGHTS:
        raise vol.Invalid(f"choose at most {HOUSE_MAX_LIGHTS} lights")
    clean_lights: list[str] = []
    for entity_id in lights:
        if not isinstance(entity_id, str) or not _LIGHT_RE.match(entity_id):
            raise vol.Invalid(f"'{entity_id}' is not a light: only light entities can flash")
        if entity_id not in clean_lights:
            clean_lights.append(entity_id)

    speaker = value.get("speaker", "")
    if not isinstance(speaker, str) or (speaker and not _SPEAKER_RE.match(speaker)):
        raise vol.Invalid(f"'{speaker}' is not a speaker: only media_player entities can speak")

    events = value.get("events", {})
    if not isinstance(events, dict):
        raise vol.Invalid("expected a map of events")
    clean_events: dict[str, dict[str, Any]] = {}
    for kind, row in events.items():
        if kind not in HOUSE_EVENTS:
            raise vol.Invalid(f"unknown celebration event '{kind}'")
        if not isinstance(row, dict) or set(row) - {"on", "color"}:
            raise vol.Invalid(f"bad settings for the '{kind}' celebration")
        on = row.get("on", True)
        if not isinstance(on, bool):
            raise vol.Invalid(f"'{kind}' must be on or off")
        color = row.get("color", HOUSE_DEFAULT_COLORS[kind])
        if not isinstance(color, str) or not _COLOR_RE.match(color.strip().lower()):
            raise vol.Invalid(f"'{color}' is not a colour like #2ecc71")
        clean_events[kind] = {"on": on, "color": color.strip().lower()}

    return {
        "enabled": value.get("enabled", False),
        "lights": clean_lights,
        "speaker": speaker,
        "quiet_hours": value.get("quiet_hours", True),
        "child_colors": value.get("child_colors", False),
        "events": {
            kind: clean_events.get(kind, {"on": True, "color": HOUSE_DEFAULT_COLORS[kind]}) for kind in HOUSE_EVENTS
        },
    }


def normalise_house_celebrations(raw: Any) -> dict[str, Any]:
    """The setting as the code uses it. Tolerant: junk reads as off or default.

    Storage written before this feature has no such key, which reads as
    switched off. The entity filters are repeated here so a hand-edited
    store can't point a celebration at anything but lights and a speaker.
    """
    raw = raw if isinstance(raw, dict) else {}
    lights_raw = raw.get("lights")
    lights: list[str] = []
    for entity_id in lights_raw if isinstance(lights_raw, list) else []:
        if isinstance(entity_id, str) and _LIGHT_RE.match(entity_id) and entity_id not in lights:
            lights.append(entity_id)
    speaker = raw.get("speaker")
    speaker = speaker if isinstance(speaker, str) and _SPEAKER_RE.match(speaker) else ""
    events_raw = raw.get("events")
    events_raw = events_raw if isinstance(events_raw, dict) else {}
    events: dict[str, dict[str, Any]] = {}
    for kind in HOUSE_EVENTS:
        row = events_raw.get(kind)
        row = row if isinstance(row, dict) else {}
        color = row.get("color")
        events[kind] = {
            "on": row.get("on", True) is not False,
            "color": color if isinstance(color, str) and _COLOR_RE.match(color) else HOUSE_DEFAULT_COLORS[kind],
        }
    return {
        "enabled": raw.get("enabled") is True,
        "lights": lights[:HOUSE_MAX_LIGHTS],
        "speaker": speaker,
        "quiet_hours": raw.get("quiet_hours", True) is not False,
        "child_colors": raw.get("child_colors") is True,
        "events": events,
    }


def _rgb(color: str) -> list[int]:
    return [int(color[i : i + 2], 16) for i in (1, 3, 5)]


def _spoken_name(value: Any) -> str:
    """A name fit to be said: one line, no control characters, bounded."""
    text = "".join(ch if ch.isprintable() else " " for ch in str(value or ""))
    return " ".join(text.split())[:HOUSE_NAME_MAX].strip()


class HouseCelebrationsMixin:
    """Mixin that flashes chosen lights and speaks when something good happens."""

    # ── settings ─────────────────────────────────────────────────────────
    def house_celebrations_config(self) -> dict[str, Any]:
        return normalise_house_celebrations(self.storage.get_setting(HOUSE_SETTING, None))

    # ── listening ────────────────────────────────────────────────────────
    def async_start_house_celebrations(self) -> None:
        """Listen for the moments worth celebrating."""
        self.stop_house_celebrations()
        self._house_unsubs = [
            self.hass.bus.async_listen(event_type, self._house_event) for event_type in HOUSE_BUS_EVENTS
        ]

    def stop_house_celebrations(self) -> None:
        """Stop listening and stop the worker (it still restores the lights)."""
        for unsub in getattr(self, "_house_unsubs", None) or []:
            unsub()
        self._house_unsubs = []
        task = getattr(self, "_house_task", None)
        if task is not None and not task.done():
            task.cancel()
        self._house_task = None

    @callback
    def _house_event(self, event) -> None:
        """A TaskMate event arrived. Cheap and synchronous: only queues work."""
        try:
            kind = HOUSE_BUS_EVENTS.get(event.event_type)
            if kind is None or not is_own_event(event):
                return
            config = self.house_celebrations_config()
            if not config["enabled"] or not config["events"][kind]["on"]:
                return
            job = self._house_job(kind, config, dict(event.data or {}))
            if job is None:
                return
            if config["quiet_hours"] and self.house_quiet_now():
                _LOGGER.debug("House celebration for %s skipped: quiet hours", kind)
                return
            self._house_enqueue(job)
        except Exception:  # a celebration must never get in the way of an approval
            _LOGGER.exception("House celebration could not be queued")

    def house_quiet_now(self) -> bool:
        """True while anyone in the family is inside their quiet hours.

        The lights and the speaker are shared rooms, so one sleeping child is
        reason enough to stay quiet, whoever the celebration is for.
        """
        now = dt_util.now()
        return any(
            is_within_window(
                getattr(child, "quiet_hours_start", "") or "",
                getattr(child, "quiet_hours_end", "") or "",
                now,
            )
            for child in self.storage.get_children()
        )

    # ── building a celebration ───────────────────────────────────────────
    def _house_job(self, kind: str, config: dict[str, Any], data: dict[str, Any]) -> dict[str, Any] | None:
        """What to flash and say for one moment, or None when there is nothing to do."""
        if not config["lights"] and not config["speaker"]:
            return None
        child = None
        if kind != "family_goal":
            child = self.storage.get_child(str(data.get("child_id") or ""))
            if child is None:
                return None
        color = config["events"][kind]["color"]
        own = str(getattr(child, "color", "") or "").lower() if child is not None else ""
        if config["child_colors"] and _COLOR_RE.match(own):
            color = own

        # The names come from TaskMate's own records, never from the event.
        params: dict[str, str] = {}
        speech_key = _SPEECH_KEYS[kind]
        if child is not None:
            params["name"] = _spoken_name(child.name)
        if kind == "badge":
            badge = self.storage.get_badge(str(data.get("badge_id") or ""))
            params["badge_name"] = _spoken_name(getattr(badge, "name", ""))
        elif kind == "reward":
            reward = self.storage.get_reward(str(data.get("reward_id") or ""))
            params["reward_name"] = _spoken_name(getattr(reward, "name", ""))
        if (kind == "badge" and not params["badge_name"]) or (kind == "reward" and not params["reward_name"]):
            speech_key = _SPEECH_KEYS["approved"]
        if child is not None and not params["name"]:
            speech_key = ""

        return {
            "kind": kind,
            "child_id": child.id if child is not None else "",
            "lights": list(config["lights"]),
            "rgb": _rgb(color),
            "speaker": config["speaker"] if speech_key else "",
            "speech_key": speech_key,
            "speech_params": params,
            "future": None,
        }

    # ── the queue ────────────────────────────────────────────────────────
    def _house_enqueue(self, job: dict[str, Any]) -> bool:
        """Queue a celebration. False when it was dropped.

        A repeat of one already waiting (approve-all gives a child one flash,
        not eight) and anything past the queue's length are dropped.
        """
        queue: deque = getattr(self, "_house_queue", None)
        if queue is None:
            queue = self._house_queue = deque()
        key = (job["kind"], job["child_id"])
        if any((waiting["kind"], waiting["child_id"]) == key for waiting in queue):
            return False
        if len(queue) >= HOUSE_MAX_QUEUE:
            _LOGGER.debug("House celebration dropped: %d already waiting", len(queue))
            return False
        queue.append(job)
        task = getattr(self, "_house_task", None)
        if task is None or task.done():
            self._house_task = self.hass.async_create_background_task(
                self._house_worker(), "taskmate house celebrations"
            )
        return True

    async def _house_worker(self) -> None:
        """Run queued celebrations one after another, never two at once."""
        queue: deque = self._house_queue
        job: dict[str, Any] | None = None
        try:
            while queue:
                job = queue.popleft()
                result = await self._house_run(job)
                future = job.get("future")
                if future is not None and not future.done():
                    future.set_result(result)
                job = None
                if queue and result.get("spoke"):
                    await asyncio.sleep(HOUSE_SPEECH_GAP)
        finally:
            # Stopped part-way (unload, shutdown): nobody is left waiting.
            for left in ([job] if job else []) + list(queue):
                future = left.get("future")
                if future is not None and not future.done():
                    future.cancel()
            queue.clear()

    async def _house_run(self, job: dict[str, Any]) -> dict[str, Any]:
        """One celebration: lights and speech together. Never raises."""
        result: dict[str, Any] = {"lights": 0, "spoke": False, "speech_error": ""}
        flashed, spoken = await asyncio.gather(
            self._house_flash(job["lights"], job["rgb"]),
            self._house_speak(job),
            return_exceptions=True,
        )
        if isinstance(flashed, asyncio.CancelledError) or isinstance(spoken, asyncio.CancelledError):
            raise asyncio.CancelledError
        if isinstance(flashed, BaseException):
            _LOGGER.warning("House celebration lights failed: %s", flashed)
        else:
            result["lights"] = flashed
        if isinstance(spoken, BaseException):
            _LOGGER.warning("House celebration speech failed: %s", spoken)
            result["speech_error"] = str(spoken) or type(spoken).__name__
        else:
            result["spoke"] = bool(spoken)
        return result

    # ── lights ───────────────────────────────────────────────────────────
    async def _house_call(self, domain: str, service: str, data: dict[str, Any]) -> None:
        async with asyncio.timeout(HOUSE_CALL_TIMEOUT):
            await self.hass.services.async_call(domain, service, data, blocking=True)

    def _house_light_groups(self, lights: list[str]) -> tuple[list[str], list[str], list[str]]:
        """Split lights that are there into (colour, brightness only, on/off only)."""
        colour: list[str] = []
        dimmable: list[str] = []
        plain: list[str] = []
        for entity_id in lights:
            if not _LIGHT_RE.match(entity_id):
                continue
            state = self.hass.states.get(entity_id)
            if state is None or state.state in ("unavailable", "unknown"):
                continue
            modes = {str(mode) for mode in (state.attributes.get("supported_color_modes") or [])}
            if modes & _COLOR_MODES:
                colour.append(entity_id)
            elif modes - {"onoff"}:
                dimmable.append(entity_id)
            else:
                plain.append(entity_id)
        return colour, dimmable, plain

    async def _house_flash(self, lights: list[str], rgb: list[int]) -> int:
        """Flash the lights twice and put them back. Returns how many flashed."""
        colour, dimmable, plain = self._house_light_groups(lights)
        live = [*colour, *dimmable, *plain]
        if not live:
            return 0
        if not self.hass.services.has_service("scene", "create"):
            _LOGGER.warning("House celebration: no scene.create service, so the lights are left alone")
            return 0
        # Home Assistant remembers each light exactly: on or off, brightness,
        # colour or colour temperature, effect. No snapshot, no flash.
        await self._house_call("scene", "create", {"scene_id": HOUSE_SCENE_ID, "snapshot_entities": live})
        try:
            for _flash in range(HOUSE_FLASHES):
                if colour:
                    await self._house_call(
                        "light", "turn_on", {"entity_id": colour, "rgb_color": list(rgb), "brightness": 255}
                    )
                if dimmable:
                    await self._house_call("light", "turn_on", {"entity_id": dimmable, "brightness": 255})
                if plain:
                    await self._house_call("light", "turn_on", {"entity_id": plain})
                await asyncio.sleep(HOUSE_FLASH_ON)
                await self._house_call("light", "turn_off", {"entity_id": live})
                # Dark after the last flash too: a light that was on shows its
                # second flash only if it stays off for a moment before the restore.
                await asyncio.sleep(HOUSE_FLASH_OFF)
        except Exception as err:  # noqa: BLE001 - a flaky light must not skip the restore
            _LOGGER.warning("House celebration flash stopped early: %s", err)
        finally:
            await self._house_restore()
        return len(live)

    async def _house_restore(self) -> None:
        """Put every light back as the snapshot found it, then drop the snapshot."""
        scene = f"scene.{HOUSE_SCENE_ID}"
        for attempt in (1, 2):
            try:
                await self._house_call("scene", "turn_on", {"entity_id": scene})
                break
            except Exception as err:  # noqa: BLE001 - try once more, then say so
                if attempt == 2:
                    _LOGGER.error("House celebration could not restore the lights: %s", err)
        if self.hass.services.has_service("scene", "delete"):
            with contextlib.suppress(Exception):
                await self._house_call("scene", "delete", {"entity_id": scene})

    # ── speech ───────────────────────────────────────────────────────────
    def house_speech_text(self, job: dict[str, Any]) -> str:
        """The fixed sentence for a celebration, in Home Assistant's language."""
        if not job.get("speech_key"):
            return ""
        return notify_strings.render(self.hass, job["speech_key"], job.get("speech_params") or {}).strip()

    async def _house_speak(self, job: dict[str, Any]) -> bool:
        """Say well done on the chosen speaker, through the read-aloud path."""
        if not job.get("speaker") or not _SPEAKER_RE.match(job["speaker"]):
            return False
        await notify_strings.async_load(self.hass)
        text = self.house_speech_text(job)
        if not text:
            return False
        async with asyncio.timeout(HOUSE_SPEAK_TIMEOUT):
            await self.async_read_aloud(child_id=job["child_id"], media_player=job["speaker"], message=text)
        return True

    # ── "Try it" ─────────────────────────────────────────────────────────
    async def async_try_house_celebration(self, kind: str = "") -> dict[str, Any]:
        """Run one celebration now, the same way a real one runs.

        For the panel's "Try it" button. It ignores the master switch and
        quiet hours (a parent pressed it on purpose) and nothing else.
        """
        config = self.house_celebrations_config()
        if kind not in HOUSE_EVENTS:
            kind = next((k for k in HOUSE_EVENTS if config["events"][k]["on"]), "approved")
        if not config["lights"] and not config["speaker"]:
            return {"lights": 0, "spoke": False, "speech_error": "", "reason": "nothing_chosen"}

        people = list(self.storage.get_children())
        child = next((c for c in people if not getattr(c, "is_adult", False)), people[0] if people else None)
        data: dict[str, Any] = {"child_id": child.id if child is not None else ""}
        if kind == "badge":
            badge = next(iter(self.storage.get_badges()), None)
            data["badge_id"] = getattr(badge, "id", "")
        elif kind == "reward":
            reward = next(iter(self.storage.get_rewards()), None)
            data["reward_id"] = getattr(reward, "id", "")
        job = self._house_job(kind, config, data)
        if job is None:
            # No child to name yet: the family-goal celebration needs none.
            kind = "family_goal"
            job = self._house_job(kind, config, {})
        if job is None:
            return {"lights": 0, "spoke": False, "speech_error": "", "reason": "nothing_chosen"}

        job["future"] = asyncio.get_running_loop().create_future()
        if not self._house_enqueue(job):
            return {"lights": 0, "spoke": False, "speech_error": "", "reason": "busy"}
        try:
            result = await job["future"]
        except asyncio.CancelledError:
            if not job["future"].cancelled():
                raise
            # The worker was stopped (TaskMate is reloading), not this caller.
            return {"lights": 0, "spoke": False, "speech_error": "", "reason": "busy"}
        return {**result, "event": kind, "reason": ""}
