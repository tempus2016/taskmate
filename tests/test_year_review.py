"""Year in review: a calendar year added up for a child or the family.

It reads the same daily ledger the recaps use, so it can only answer for the
days the ledger holds. These tests cover the figures, the plain "counted from"
date when the ledger starts part-way through a year, the frozen copy that keeps
a finished year openable, the January announcement (which rides on the Recap
ready notification and stays silent for a family without recaps), and the
websocket reads.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from custom_components.taskmate import websocket_recaps as wsr
from custom_components.taskmate.models import (
    AwardedBadge,
    Badge,
    Child,
    ParentRecipient,
    Reward,
    RewardClaim,
)
from tests.test_recaps import UTC, _at, _conn, _done, _make, clock  # noqa: F401


async def _year(hass, clock, *, frequencies=("monthly",)):  # noqa: F811
    """Malia and Vaiha with chores through 2026, seen on 20 December 2026."""
    coord = await _make(hass, frequencies=frequencies)
    # Malia: a five-day run in March, then July is her busiest month.
    for day in range(14, 19):
        _done(coord, "Malia", date(2026, 3, day))
    for day in (1, 2, 4, 5, 6, 7, 20):
        _done(coord, "Malia", date(2026, 7, day), chore=coord.other, points=20)
    # Vaiha: three days in a row in May.
    for day in (10, 11, 12):
        _done(coord, "Vaiha", date(2026, 5, day), points=5)
    clock(date(2026, 12, 20))
    await coord.async_run_recaps(date(2026, 12, 20))
    return coord


# ── the figures ──────────────────────────────────────────────────────────


async def test_child_year_adds_up_the_ledger(hass, clock):  # noqa: F811
    coord = await _year(hass, clock)
    kid = coord.kids["Malia"]
    badge = Badge(name="Early Riser", icon="mdi:weather-sunset-up")
    older = Badge(name="First Steps", icon="mdi:shoe-print")
    coord.storage.add_badge(badge)
    coord.storage.add_badge(older)
    coord.storage.add_awarded_badge(AwardedBadge(child_id=kid, badge_id=older.id, earned_at=_at(date(2026, 4, 2))))
    coord.storage.add_awarded_badge(AwardedBadge(child_id=kid, badge_id=badge.id, earned_at=_at(date(2026, 9, 9))))
    small = Reward(name="Ice cream", cost=40)
    big = Reward(name="Skateboard", cost=500)
    coord.storage.add_reward(small)
    coord.storage.add_reward(big)
    for reward, day in ((big, date(2026, 6, 1)), (small, date(2026, 8, 1))):
        coord.storage.add_reward_claim(
            RewardClaim(reward_id=reward.id, child_id=kid, claimed_at=_at(day), approved=True)
        )

    review = coord.year_review(kid, 2026)
    assert review["chores"] == 12
    assert review["points"] == 5 * 10 + 7 * 20
    assert review["streak"]["days"] == 5
    assert review["streak"]["start"] == "2026-03-14"
    assert review["top_chore"] == {"name": "Make my bed", "icon": "mdi:bed", "count": 7}
    assert review["busiest_month"] == {"month": 7, "chores": 7}
    assert review["badges"] == 2
    assert review["newest_badge"]["name"] == "Early Riser"
    assert review["rewards"] == 2
    assert review["biggest_reward"] == {"name": "Skateboard", "cost": 500, "icon": "mdi:gift"}
    assert review["complete"] is False
    assert review["end"] == "2026-12-20"


async def test_a_year_that_starts_part_way_says_from_when(hass, clock):  # noqa: F811
    """The ledger starts on 14 March: the card must not pass that off as a whole year."""
    coord = await _year(hass, clock)
    review = coord.year_review(coord.kids["Malia"], 2026)
    assert review["counted_from"] == "2026-03-14"
    assert review["start"] == "2026-03-14"


async def test_badges_and_rewards_share_the_counted_window(hass, clock):  # noqa: F811
    """A badge from before the ledger starts is left out, like the chores from then."""
    coord = await _year(hass, clock)
    kid = coord.kids["Malia"]
    badge = Badge(name="Early Riser")
    coord.storage.add_badge(badge)
    coord.storage.add_awarded_badge(AwardedBadge(child_id=kid, badge_id=badge.id, earned_at=_at(date(2026, 1, 9))))
    review = coord.year_review(kid, 2026)
    assert review["badges"] == 0
    assert review["newest_badge"] is None


async def test_a_whole_year_has_no_counted_from(hass, clock):  # noqa: F811
    coord = await _make(hass, names=("Malia",))
    _done(coord, "Malia", date(2025, 11, 3))
    _done(coord, "Malia", date(2026, 2, 3))
    clock(date(2026, 12, 20))
    await coord.async_run_recaps(date(2026, 12, 20))
    kid = coord.kids["Malia"]
    assert coord.year_review(kid, 2026)["counted_from"] is None
    assert coord.year_review(kid, 2025)["counted_from"] == "2025-11-03"
    assert coord.year_review(kid, 2025)["complete"] is True
    assert coord.year_review_years(kid) == [2026, 2025]
    # Nothing is kept for 2024, and next year has not happened.
    assert coord.year_review(kid, 2024) is None
    assert coord.year_review(kid, 2027) is None


async def test_today_counts_before_the_ledger_rolls_it(hass, clock):  # noqa: F811
    coord = await _year(hass, clock)
    _done(coord, "Vaiha", date(2026, 12, 20), points=5)
    assert coord.year_review(coord.kids["Vaiha"], 2026)["chores"] == 4


async def test_family_adds_the_children_and_leaves_adults_out(hass, clock):  # noqa: F811
    coord = await _make(hass)
    adult = Child(name="Dad", is_adult=True)
    coord.storage.add_child(adult)
    coord.kids["Dad"] = adult.id
    for day in range(14, 19):
        _done(coord, "Malia", date(2026, 3, day))
    for day in (10, 11, 12):
        _done(coord, "Vaiha", date(2026, 5, day), points=5)
    _done(coord, "Dad", date(2026, 5, 10), points=100)
    clock(date(2026, 12, 20))
    await coord.async_run_recaps(date(2026, 12, 20))

    family = coord.year_review("family", 2026)
    assert family["chores"] == 8
    assert family["points"] == 5 * 10 + 3 * 5
    assert family["days_active"] == 8
    assert family["streak"]["days"] == 5
    assert family["streak"]["child_name"] == "Malia"
    assert family["busiest_month"] == {"month": 3, "chores": 5}
    # An adult still has a review of their own.
    assert coord.year_review(adult.id, 2026)["points"] == 100


# ── an install that never opens it ───────────────────────────────────────


async def test_no_history_stores_nothing_and_shows_nothing(hass, clock):  # noqa: F811
    coord = await _make(hass, frequencies=None)
    clock(date(2027, 1, 1))
    await coord.async_start_recaps()
    assert "recap_years" not in coord.storage.data
    assert coord.year_review_years("family") == []
    assert coord.year_review(coord.kids["Malia"], 2026) is None
    clock(datetime(2027, 1, 1, 8, 0, tzinfo=UTC))
    assert await coord.async_send_year_review_notification() == 0
    assert "recap_years" not in coord.storage.data
    assert hass.services.async_call.call_count == 0


# ── keeping a finished year ──────────────────────────────────────────────


async def test_a_finished_year_is_frozen_and_outlives_the_ledger(hass, clock):  # noqa: F811
    coord = await _year(hass, clock)
    assert "recap_years" not in coord.storage.data  # 2026 is not over yet
    clock(date(2027, 1, 1))
    await coord.async_run_recaps(date(2027, 1, 1))
    frozen = coord.storage.data["recap_years"]["reviews"]["2026"]
    assert set(frozen) == {"family", coord.kids["Malia"], coord.kids["Vaiha"]}
    assert frozen["family"]["complete"] is True

    # Three years on the ledger has retired every day of 2026.
    clock(date(2029, 6, 1))
    await coord.async_run_recaps(date(2029, 6, 1))
    assert not any(
        day.startswith("2026") for days in coord.storage.data["recap_ledger"]["days"].values() for day in days
    )
    review = coord.year_review(coord.kids["Malia"], 2026)
    assert review["chores"] == 12
    assert 2026 in coord.year_review_years(coord.kids["Malia"])
    assert 2026 in coord.year_review_years("family")


async def test_a_late_approval_reaches_the_frozen_year(hass, clock):  # noqa: F811
    coord = await _year(hass, clock)
    _done(coord, "Malia", date(2026, 12, 31), approved=False)
    clock(date(2027, 1, 1))
    await coord.async_run_recaps(date(2027, 1, 1))
    kid = coord.kids["Malia"]
    assert coord.year_review(kid, 2026)["chores"] == 12
    for comp in coord.storage.get_completions():
        if not comp.approved:
            comp.approved = True
            coord.storage.update_completion(comp)
    clock(date(2027, 1, 3))
    await coord.async_run_recaps(date(2027, 1, 3))
    assert coord.year_review(kid, 2026)["chores"] == 13


async def test_retention_and_deleted_children(hass, clock):  # noqa: F811
    coord = await _year(hass, clock)
    clock(date(2027, 1, 1))
    await coord.async_run_recaps(date(2027, 1, 1))
    coord.storage.remove_child(coord.kids["Vaiha"])
    await coord.async_run_recaps(date(2027, 1, 20))
    frozen = coord.storage.data["recap_years"]["reviews"]["2026"]
    assert set(frozen) == {"family", coord.kids["Malia"]}

    coord.storage.set_setting("recap_retention", "1y")
    late = date(2027, 12, 31) + timedelta(days=2)
    clock(late)
    await coord.async_run_recaps(late)
    assert "2026" not in coord.storage.data["recap_years"]["reviews"]
    assert coord.year_review(coord.kids["Malia"], 2026) is None
    assert 2026 not in coord.year_review_years("family")


# ── the January announcement ─────────────────────────────────────────────


async def _january(hass, clock, **kwargs):  # noqa: F811
    coord = await _year(hass, clock, **kwargs)
    coord.storage.data["children"][0]["notify_service"] = "notify.mobile_app_malia"
    coord.storage.upsert_parent_recipient(ParentRecipient(name="John", notify_service="notify.mobile_app_john"))
    await coord.async_recap_settings_changed()
    clock(date(2027, 1, 1))
    await coord.async_run_recaps(date(2027, 1, 1))
    await coord.async_send_recap_notifications()  # December's monthly recap, out of the way
    clock(datetime(2027, 1, 1, 8, 0, tzinfo=UTC))
    hass.services.async_call.reset_mock()
    hass.bus.async_fire.reset_mock()
    return coord


async def test_one_january_announcement_through_recap_ready(hass, clock):  # noqa: F811
    coord = await _january(hass, clock)
    assert await coord.async_send_year_review_notification() == 2
    by_service = {c.args[1]: c.args[2] for c in hass.services.async_call.call_args_list}
    assert set(by_service) == {"mobile_app_malia", "mobile_app_john"}
    assert by_service["mobile_app_malia"]["message"] == "🎉 Your 2026 year in review is ready, Malia! Tap to see it."
    assert by_service["mobile_app_john"]["message"] == "🎉 The family's 2026 year in review is ready. Tap to see it."
    events = [c.args[1] for c in hass.bus.async_fire.call_args_list if c.args[0] == "taskmate_recap_ready"]
    assert events[0]["recaps"] == [{"id": "year-2026", "frequency": "year", "start": "2026-01-01", "end": "2026-12-31"}]

    hass.services.async_call.reset_mock()
    assert await coord.async_send_year_review_notification() == 0
    assert hass.services.async_call.call_count == 0


async def test_announcement_is_silent_without_recaps(hass, clock):  # noqa: F811
    coord = await _january(hass, clock, frequencies=None)
    assert await coord.async_send_year_review_notification() == 0
    assert hass.services.async_call.call_count == 0
    assert not any(c.args[0] == "taskmate_recap_ready" for c in hass.bus.async_fire.call_args_list)
    assert "announced" not in coord.storage.data["recap_years"]


async def test_announcement_respects_the_master_switch_and_quiet_hours(hass, clock):  # noqa: F811
    coord = await _january(hass, clock)
    coord.storage.set_setting("recap_notify_parents", False)
    coord.storage.data["children"][0]["quiet_hours_start"] = "07:00"
    coord.storage.data["children"][0]["quiet_hours_end"] = "09:00"
    await coord.async_send_year_review_notification()
    assert hass.services.async_call.call_count == 0

    other = await _january(hass, clock)
    other.storage.set_notification_master("recap_ready", False)
    await other.async_send_year_review_notification()
    assert hass.services.async_call.call_count == 0


async def test_a_child_with_yearly_recaps_is_not_told_twice(hass, clock):  # noqa: F811
    coord = await _january(hass, clock)
    coord.storage.set_setting("recap_child_frequencies", {coord.kids["Malia"]: ["yearly"]})
    assert await coord.async_send_year_review_notification() == 1
    services = {c.args[1] for c in hass.services.async_call.call_args_list}
    assert "mobile_app_malia" not in services


async def test_announcement_only_in_the_first_week_of_january(hass, clock):  # noqa: F811
    coord = await _january(hass, clock)
    clock(datetime(2027, 1, 9, 8, 0, tzinfo=UTC))
    assert await coord.async_send_year_review_notification() == 0
    clock(datetime(2027, 1, 5, 8, 0, tzinfo=UTC))
    assert await coord.async_send_year_review_notification() == 2


# ── websocket ────────────────────────────────────────────────────────────


async def test_ws_years_and_year(hass, clock):  # noqa: F811
    from custom_components.taskmate.const import DOMAIN

    coord = await _year(hass, clock)
    hass.data = {DOMAIN: {"recap_test": coord}}
    kid = coord.kids["Malia"]

    connection = _conn()
    await wsr.ws_recaps_years(hass, connection, {"id": 1, "type": wsr.WS_RECAPS_YEARS, "child_id": kid})
    assert connection.send_result.call_args.args[1] == {"years": [2026]}

    connection = _conn()
    await wsr.ws_recaps_year(hass, connection, {"id": 2, "type": wsr.WS_RECAPS_YEAR, "child_id": kid, "year": 2026})
    assert connection.send_result.call_args.args[1]["review"]["chores"] == 12

    # No child_id asks for the family.
    connection = _conn()
    await wsr.ws_recaps_year(hass, connection, {"id": 3, "type": wsr.WS_RECAPS_YEAR, "year": 2026})
    review = connection.send_result.call_args.args[1]["review"]
    assert review["who"] == "family"
    assert review["chores"] == 15

    connection = _conn()
    await wsr.ws_recaps_year(hass, connection, {"id": 4, "type": wsr.WS_RECAPS_YEAR, "child_id": kid, "year": 2019})
    assert connection.send_error.called
    assert not connection.send_result.called


async def test_ws_linked_child_rule_covers_the_year(hass, clock):  # noqa: F811
    from custom_components.taskmate.const import DOMAIN

    coord = await _year(hass, clock)
    hass.data = {DOMAIN: {"recap_test": coord}}
    coord.storage.data["children"][1]["linked_user_id"] = "u-vaiha"
    malia = coord.kids["Malia"]

    connection = _conn("u-vaiha")
    await wsr.ws_recaps_year(hass, connection, {"id": 5, "type": wsr.WS_RECAPS_YEAR, "child_id": malia, "year": 2026})
    assert connection.send_error.called
    assert not connection.send_result.called

    connection = _conn("u-vaiha")
    await wsr.ws_recaps_years(hass, connection, {"id": 6, "type": wsr.WS_RECAPS_YEARS, "child_id": malia})
    assert connection.send_error.called

    # The family totals are open to every signed-in user.
    connection = _conn("u-vaiha")
    await wsr.ws_recaps_year(hass, connection, {"id": 7, "type": wsr.WS_RECAPS_YEAR, "year": 2026})
    assert connection.send_result.call_args.args[1]["review"]["chores"] == 15


def test_year_commands_are_registered():
    assert wsr.ws_recaps_years in wsr.RECAP_COMMANDS
    assert wsr.ws_recaps_year in wsr.RECAP_COMMANDS
