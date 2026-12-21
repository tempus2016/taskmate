"""Approval by notification photo.

The approval push already carried the proof photo and Approve / Reject. This
covers what was added on top: the switch, the split "send back" buttons on a
photo push, buttons that work once, and a press only counting from a phone the
push went to.
"""

from __future__ import annotations

import datetime as dt
import re
from datetime import timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.taskmate import coord_notifications, notify_strings
from custom_components.taskmate import websocket as ws
from custom_components.taskmate.const import DOMAIN
from custom_components.taskmate.coord_notifications import (
    NOTIFICATION_TYPES_BY_ID,
    SETTING_PHOTO_APPROVAL,
    NotificationCoordinator,
)
from custom_components.taskmate.coord_rejections import clean_reject_reason
from custom_components.taskmate.coordinator import TaskMateCoordinator
from custom_components.taskmate.models import (
    REJECT_REASON_MAX,
    ChoreCompletion,
    NotificationRoute,
    ParentRecipient,
    RewardClaim,
)
from custom_components.taskmate.storage import TaskMateStorage

UTC = timezone.utc
SIGNED = "/api/taskmate/photo/" + "a" * 32 + ".jpg?authSig=tok"
CHORE = NOTIFICATION_TYPES_BY_ID["pending_chore_approval"]
REWARD = NOTIFICATION_TYPES_BY_ID["pending_reward_claim"]
MUM = "mobile_app_mums_phone"
DAD = "mobile_app_dads_phone"


class _StubCoordinator:
    def __init__(self, rated=False):
        self.async_approve_chore = AsyncMock()
        self.async_reject_chore = AsyncMock()
        self.async_approve_reward = AsyncMock()
        self.async_reject_reward = AsyncMock()
        self._rated = rated

    def quality_rating_enabled(self):
        return self._rated


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def _phone(device_id, device_name):
    return SimpleNamespace(data={"device_id": device_id, "device_name": device_name})


@pytest.fixture
async def notif(hass, monkeypatch):
    """A dispatcher with one pending completion, one pending claim and two parent phones."""
    monkeypatch.setattr(coord_notifications, "slugify", _slug)
    storage = TaskMateStorage(hass, "photo_approval")
    await storage.async_load()
    now = dt.datetime(2024, 3, 20, 12, 0, tzinfo=UTC)
    storage.add_completion(ChoreCompletion(chore_id="cho1", child_id="kid1", completed_at=now, id="comp1"))
    storage.add_reward_claim(RewardClaim(reward_id="rw1", child_id="kid1", claimed_at=now, id="claim1"))
    for pid, name, service in (("parent:mum", "Mum", MUM), ("parent:dad", "Dad", DAD)):
        storage.upsert_parent_recipient(ParentRecipient(name=name, notify_service=f"notify.{service}", id=pid))
        storage.set_notification_route("pending_chore_approval", pid, NotificationRoute(enabled=True))
    storage.set_notification_master("pending_chore_approval", True)
    hass.config_entries = MagicMock()
    hass.config_entries.async_entries = MagicMock(
        return_value=[_phone("dev-mum", "Mums Phone"), _phone("dev-dad", "Dads Phone"), _phone("dev-gran", "Gran")]
    )
    hass.services.has_service = MagicMock(return_value=True)
    n = NotificationCoordinator(hass, storage)
    n.coordinator = _StubCoordinator()
    return n


def _evt(action, device_id=None, **extra):
    data = {"action": action, **extra}
    if device_id:
        data["device_id"] = device_id
    return SimpleNamespace(data=data)


def _calls(notif):
    return [c.args for c in notif.hass.services.async_call.await_args_list]


async def _push(notif, service=MUM, photo=SIGNED, meta=CHORE, entry_id="comp1"):
    notif.hass.services.async_call.reset_mock()
    await notif._send_to(
        f"notify.{service}", "Mia finished Tidy room", meta, {"entry_id": entry_id, "photo_url": photo}
    )
    return notif.hass.services.async_call.await_args[0][2]


def _approve_in_storage(notif):
    """What the other parent did in the panel a moment ago."""
    completion = next(c for c in notif.storage.get_completions() if c.id == "comp1")
    completion.approved = True
    notif.storage.update_completion(completion)


# ── The push ────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_photo_push_gets_approve_send_back_and_send_back_with_reason(notif):
    data = (await _push(notif))["data"]
    assert [a["action"] for a in data["actions"]] == [
        "TASKMATE_APPROVE_comp1",
        "TASKMATE_SENDBACK_comp1",
        "TASKMATE_REJECT_comp1",
    ]
    assert [a["title"] for a in data["actions"]] == ["Approve", "Send back", "Send back with a reason…"]
    # Only the last one opens the reply box.
    assert "behavior" not in data["actions"][1]
    assert data["actions"][2]["behavior"] == "textInput"
    assert data["actions"][2]["textInputPlaceholder"] == "Reason (optional)"


@pytest.mark.asyncio
async def test_photo_is_the_signed_link_in_both_platform_forms(notif):
    data = (await _push(notif))["data"]
    assert data["image"] == SIGNED  # Android
    assert data["attachment"] == {"url": SIGNED, "content-type": "jpeg"}  # iOS


@pytest.mark.asyncio
async def test_push_without_a_photo_is_unchanged(notif):
    """An install that never uses photo proof sends exactly what it always did."""
    data = (await _push(notif, photo=""))["data"]
    assert [a["action"] for a in data["actions"]] == ["TASKMATE_APPROVE_comp1", "TASKMATE_REJECT_comp1"]
    assert [a["title"] for a in data["actions"]] == ["Approve", "Reject"]
    assert set(data) == {"tag", "actions"}


@pytest.mark.asyncio
async def test_reward_claim_push_is_unchanged(notif):
    data = (await _push(notif, photo="", meta=REWARD, entry_id="claim1"))["data"]
    assert [a["action"] for a in data["actions"]] == ["TASKMATE_APPROVE_claim1", "TASKMATE_REJECT_claim1"]


@pytest.mark.asyncio
async def test_switched_off_drops_the_photo_and_keeps_the_old_buttons(notif):
    await notif.set_photo_approval(False)
    data = (await _push(notif))["data"]
    assert "image" not in data
    assert "attachment" not in data
    assert [a["action"] for a in data["actions"]] == ["TASKMATE_APPROVE_comp1", "TASKMATE_REJECT_comp1"]


@pytest.mark.asyncio
async def test_star_ratings_keep_their_layout_with_a_photo(notif):
    """Android shows three buttons: the stars keep them, as before."""
    notif.coordinator = _StubCoordinator(rated=True)
    data = (await _push(notif))["data"]
    assert [a["action"] for a in data["actions"]] == [
        "TASKMATE_RATE_1_comp1",
        "TASKMATE_RATE_2_comp1",
        "TASKMATE_RATE_3_comp1",
        "TASKMATE_REJECT_comp1",
    ]
    assert data["image"] == SIGNED


@pytest.mark.asyncio
async def test_non_mobile_backend_gets_no_photo_and_no_buttons(notif):
    notif.hass.services.async_call.reset_mock()
    await notif._send_to("notify.telegram", "Mia finished", CHORE, {"entry_id": "comp1", "photo_url": SIGNED})
    data = notif.hass.services.async_call.await_args[0][2]
    assert "data" not in data
    assert "comp1" not in notif._approval_sent


def test_switch_is_on_until_turned_off_and_stores_nothing_by_default(notif):
    assert notif.photo_approval_enabled() is True
    assert SETTING_PHOTO_APPROVAL not in notif.storage.get_settings()


def test_new_strings_have_english_defaults():
    for key in ("action_send_back", "action_send_back_reason", "action_already_handled", "action_not_this_phone"):
        assert notify_strings.DEFAULTS[key]


# ── The buttons ─────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_plain_send_back_rejects_without_a_reason_even_if_text_came_along(notif):
    await notif.handle_mobile_action(_evt("TASKMATE_SENDBACK_comp1", reply_text="ignored"))
    notif.coordinator.async_reject_chore.assert_called_once_with("comp1", reason="")


@pytest.mark.asyncio
async def test_send_back_with_reason_passes_the_reply_on(notif):
    await notif.handle_mobile_action(_evt("TASKMATE_REJECT_comp1", reply_text="The bed isn't made"))
    notif.coordinator.async_reject_chore.assert_called_once_with("comp1", reason="The bed isn't made")


@pytest.mark.asyncio
async def test_a_reply_that_is_not_text_is_a_plain_send_back(notif):
    await notif.handle_mobile_action(_evt("TASKMATE_REJECT_comp1", reply_text={"x": 1}))
    notif.coordinator.async_reject_chore.assert_called_once_with("comp1", reason="")


def test_the_reason_gets_the_panel_limits():
    """A reason from the reply box lands in async_reject_chore, which runs it
    through the same clean-up as one typed in the panel: one line, capped."""
    long = "a\nb\t" + "x" * 500
    cleaned = clean_reject_reason(long)
    assert "\n" not in cleaned and "\t" not in cleaned
    assert len(cleaned) == REJECT_REASON_MAX


@pytest.mark.asyncio
async def test_non_string_action_is_ignored(notif):
    await notif.handle_mobile_action(SimpleNamespace(data={"action": ["TASKMATE_APPROVE_comp1"]}))
    notif.coordinator.async_approve_chore.assert_not_called()


# ── Buttons work once ───────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["TASKMATE_APPROVE_", "TASKMATE_SENDBACK_", "TASKMATE_REJECT_", "TASKMATE_RATE_3_"])
async def test_a_press_after_approval_does_nothing_and_says_already_handled(notif, action):
    await _push(notif)
    _approve_in_storage(notif)
    notif.hass.services.async_call.reset_mock()
    await notif.handle_mobile_action(_evt(f"{action}comp1", "dev-mum"))
    for review in ("async_approve_chore", "async_reject_chore", "async_approve_reward", "async_reject_reward"):
        getattr(notif.coordinator, review).assert_not_called()
    assert _calls(notif) == [
        (
            "notify",
            MUM,
            {
                "title": "TaskMate",
                "message": "Already handled. Nothing was changed.",
                "data": {"tag": "taskmate_approval_comp1"},
            },
        )
    ]


@pytest.mark.asyncio
async def test_a_press_for_something_sent_back_says_already_handled(notif):
    """A rejected completion is removed, so its id names nothing any more."""
    notif.storage.remove_completion("comp1")
    await notif.handle_mobile_action(_evt("TASKMATE_APPROVE_comp1", "dev-dad"))
    notif.coordinator.async_approve_chore.assert_not_called()
    notif.coordinator.async_approve_reward.assert_not_called()
    assert _calls(notif)[0][1] == DAD


@pytest.mark.asyncio
async def test_an_approved_reward_claim_is_already_handled(notif):
    claim = next(c for c in notif.storage.get_reward_claims() if c.id == "claim1")
    claim.approved = True
    notif.storage.update_reward_claim(claim)
    await notif.handle_mobile_action(_evt("TASKMATE_REJECT_claim1"))
    notif.coordinator.async_reject_reward.assert_not_called()


@pytest.mark.asyncio
async def test_two_presses_landing_together_only_act_once(notif):
    seen = []

    async def _slow_approve(completion_id):
        # The second press arrives while the first is still being applied.
        await notif.handle_mobile_action(_evt("TASKMATE_SENDBACK_comp1"))
        seen.append(completion_id)

    notif.coordinator.async_approve_chore = AsyncMock(side_effect=_slow_approve)
    await notif.handle_mobile_action(_evt("TASKMATE_APPROVE_comp1"))
    assert seen == ["comp1"]
    notif.coordinator.async_reject_chore.assert_not_called()
    assert notif._reviewing == set()


@pytest.mark.asyncio
async def test_already_handled_without_a_known_phone_sends_nothing(notif):
    notif.storage.remove_completion("comp1")
    await notif.handle_mobile_action(_evt("TASKMATE_APPROVE_comp1"))
    assert _calls(notif) == []


@pytest.mark.asyncio
async def test_a_junk_id_never_reaches_the_reply_tag(notif):
    await notif.handle_mobile_action(_evt("TASKMATE_APPROVE_<b>x</b> y", "dev-mum"))
    (call,) = _calls(notif)
    assert "data" not in call[2]


# ── Who may press ───────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_press_from_the_phone_the_push_went_to_counts(notif):
    await _push(notif, MUM)
    await notif.handle_mobile_action(_evt("TASKMATE_APPROVE_comp1", "dev-mum"))
    notif.coordinator.async_approve_chore.assert_called_once_with("comp1")


@pytest.mark.asyncio
async def test_a_press_from_a_phone_the_push_did_not_go_to_is_refused(notif):
    """Round-robin sent this one to Mum only; Dad's phone has no button for it."""
    await _push(notif, MUM)
    notif.hass.services.async_call.reset_mock()
    await notif.handle_mobile_action(_evt("TASKMATE_APPROVE_comp1", "dev-dad"))
    notif.coordinator.async_approve_chore.assert_not_called()
    (call,) = _calls(notif)
    assert call[1] == DAD
    assert call[2]["message"] == notify_strings.DEFAULTS["action_not_this_phone"]
    assert "data" not in call[2]


@pytest.mark.asyncio
async def test_after_a_restart_any_routed_parent_phone_counts(notif):
    """Nothing is remembered across a restart, so fall back to the routes."""
    assert notif._approval_sent == {}
    await notif.handle_mobile_action(_evt("TASKMATE_APPROVE_comp1", "dev-dad"))
    notif.coordinator.async_approve_chore.assert_called_once_with("comp1")


@pytest.mark.asyncio
async def test_after_a_restart_a_phone_that_is_no_recipient_is_refused(notif):
    await notif.handle_mobile_action(_evt("TASKMATE_APPROVE_comp1", "dev-gran"))
    notif.coordinator.async_approve_chore.assert_not_called()


@pytest.mark.asyncio
async def test_a_parent_whose_route_is_off_is_refused_after_a_restart(notif):
    notif.storage.set_notification_route("pending_chore_approval", "parent:dad", NotificationRoute(enabled=False))
    await notif.handle_mobile_action(_evt("TASKMATE_APPROVE_comp1", "dev-dad"))
    notif.coordinator.async_approve_chore.assert_not_called()


@pytest.mark.asyncio
async def test_an_unknown_device_falls_back_to_the_parent_check(notif):
    """An event with a device nobody registered can't be placed; as before, the
    parent check alone decides."""
    await _push(notif, MUM)
    await notif.handle_mobile_action(_evt("TASKMATE_APPROVE_comp1", "dev-nobody"))
    notif.coordinator.async_approve_chore.assert_called_once_with("comp1")


@pytest.mark.asyncio
async def test_a_phone_with_no_notify_service_falls_back_to_the_parent_check(notif):
    notif.hass.services.has_service = MagicMock(return_value=False)
    await _push(notif, MUM)
    await notif.handle_mobile_action(_evt("TASKMATE_APPROVE_comp1", "dev-dad"))
    notif.coordinator.async_approve_chore.assert_called_once_with("comp1")


@pytest.mark.asyncio
async def test_a_non_parent_is_still_refused_first(notif, monkeypatch):
    monkeypatch.setattr(coord_notifications.authz, "async_context_is_parent", AsyncMock(return_value=False))
    await _push(notif, MUM)
    notif.hass.services.async_call.reset_mock()
    await notif.handle_mobile_action(_evt("TASKMATE_APPROVE_comp1", "dev-mum"))
    notif.coordinator.async_approve_chore.assert_not_called()
    assert _calls(notif) == []


@pytest.mark.asyncio
async def test_reviewing_forgets_who_the_push_went_to(notif):
    await _push(notif, MUM)
    assert notif._approval_sent == {"comp1": {MUM}}
    await notif.clear_approval("pending_chore_approval", "comp1")
    assert notif._approval_sent == {}


@pytest.mark.asyncio
async def test_remembered_pushes_are_bounded(notif, monkeypatch):
    monkeypatch.setattr(coord_notifications, "_APPROVAL_SENT_MAX", 3)
    for i in range(6):
        notif._remember_approval_sent(f"c{i}", MUM)
    assert list(notif._approval_sent) == ["c3", "c4", "c5"]


# ── The switch over WebSocket ───────────────────────────────────────────────


@pytest.fixture
async def ws_coord(hass):
    coord = object.__new__(TaskMateCoordinator)
    coord.hass = hass
    coord.entry_id = "ws_photo"
    coord.storage = TaskMateStorage(hass, "ws_photo")
    await coord.storage.async_load()
    coord.notifications = NotificationCoordinator(hass, coord.storage)
    coord.notifications.coordinator = coord
    hass.data = {DOMAIN: {"ws_photo": coord}}
    return coord


@pytest.mark.asyncio
async def test_state_reports_the_switch_on_by_default(ws_coord, hass):
    connection = MagicMock()
    await ws.ws_notif_get_state(hass, connection, {"id": 1, "type": "taskmate/notifications/get_state"})
    assert connection.send_result.call_args[0][1]["settings"]["notification_photo_approval"] is True


@pytest.mark.asyncio
async def test_switch_can_be_turned_off_and_on(ws_coord, hass):
    connection = MagicMock()
    msg = {"id": 2, "type": "taskmate/notifications/set_photo_approval", "enabled": False}
    await ws.ws_notif_set_photo_approval(hass, connection, msg)
    assert connection.send_result.call_args[0][1] == {"ok": True}
    assert ws_coord.storage.get_setting(SETTING_PHOTO_APPROVAL) is False
    assert ws_coord.notifications.photo_approval_enabled() is False
    await ws.ws_notif_set_photo_approval(hass, connection, {**msg, "enabled": True})
    assert ws_coord.notifications.photo_approval_enabled() is True
