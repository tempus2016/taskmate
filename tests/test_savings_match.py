"""Parent match on savings goals.

A parent promises a fixed top-up on a wish or a savings jar: "when it reaches
X% of its target, we add Y points". The rules these tests pin down:

* it is paid once, INTO the wish or jar, when the mark is first reached;
* the target (a wish's target, a reward's cost) never changes;
* the match is never the child's: it can't be taken back out, no refund pays
  it, and a declined, deleted or emptied goal voids it;
* taking savings out and putting them back does not earn it a second time;
* nothing changes, in storage or on a sensor, for a wish or reward without one.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
import voluptuous as vol

from custom_components.taskmate import sensor as sensor_module
from custom_components.taskmate.coord_points import PointsMixin
from custom_components.taskmate.models import PoolAllocation, Reward, Wish, WishPledge, match_mark

from .test_completion_eligibility import _now, run
from .test_reward_extras import _approve, _at, _claim, _system
from .test_wishlist import _coord, _go, _kids, _points, _registered, _txns, _wish

# Skateboard: 500 to save, "reach 80% (400) and we add 100".
MATCH = {"match_pct": 80, "match_points": 100}


def _board(**kw) -> Wish:
    return _wish(name="Skateboard", target=500, **{**MATCH, **kw})


def _stored(coord, wish_id="w1") -> Wish:
    return coord.storage.get_wish(wish_id)


def _matched_events(coord):
    return [c.args[1] for c in coord.hass.bus.async_fire.call_args_list if c.args[0] == "taskmate_savings_match_paid"]


# ── the mark ─────────────────────────────────────────────────────────────


def test_the_mark_is_a_share_of_the_target_rounded_up():
    assert match_mark(500, 80) == 400
    assert match_mark(10, 33) == 4  # 3.3 rounds up: never a point early
    assert match_mark(500, 0) == 0 and match_mark(0, 80) == 0


# ── wishes ───────────────────────────────────────────────────────────────


def test_a_wish_without_a_match_is_stored_and_shown_exactly_as_before():
    wish = _wish()
    assert not {"match_pct", "match_points", "match_paid"} & set(wish.to_dict())
    coord = _coord(wishes=[wish])
    _go(coord.async_move_points_to_wish("w1", "mia", 80))
    row = coord.wishlist_sensor_rows("mia")[0]
    assert set(row) == {"id", "name", "target", "status", "saved"}
    assert "match_at" not in coord.wishlist_state()[0]
    assert _matched_events(coord) == []


def test_old_stored_wishes_load_with_no_match():
    wish = Wish.from_dict({"child_id": "mia", "name": "Bike", "target": 100, "status": "active", "saved": 40})
    assert (wish.match_pct, wish.match_points, wish.match_paid) == (0, 0, 0)
    assert wish.remaining == 60 and not wish.funded


def test_setting_a_match_shows_the_promise_up_front():
    coord = _coord(_kids(points=600), wishes=[_wish(name="Skateboard", target=500)])
    _go(coord.async_set_wish_match("w1", 80, 100))
    row = coord.wishlist_sensor_rows("mia")[0]
    assert row["match"] == {"at": 400, "points": 100}
    assert "matched" not in row
    assert row["target"] == 500  # the target is not touched
    assert coord.wishlist_state()[0]["match_at"] == 400


def test_reaching_the_mark_pays_the_match_into_the_wish_once():
    coord = _coord(_kids(points=600), wishes=[_board()])
    _go(coord.async_move_points_to_wish("w1", "mia", 300))
    assert _stored(coord).match_paid == 0
    _go(coord.async_move_points_to_wish("w1", "mia", 100))
    wish = _stored(coord)
    assert (wish.saved, wish.match_paid, wish.target) == (400, 100, 500)
    assert wish.funded
    # The child paid 400 of their own; the 100 never touched their balance.
    assert _points(coord) == 200
    assert ("mia", 0, "Wish match (+100): Skateboard") in _txns(coord)
    assert [e["points"] for e in _matched_events(coord)] == [100]
    row = coord.wishlist_sensor_rows("mia")[0]
    assert row["matched"] == 100 and "match" not in row


def test_the_child_never_has_to_save_the_part_the_parents_add():
    coord = _coord(_kids(points=600), wishes=[_board()])
    assert _stored(coord).remaining == 400
    # Asking to move more than that stops at the mark, where the match fills the rest.
    assert _go(coord.async_move_points_to_wish("w1", "mia", 500)) == 400
    wish = _stored(coord)
    assert wish.saved + wish.match_paid == wish.target == 500


def test_points_taken_back_out_before_the_mark_do_not_count():
    coord = _coord(_kids(points=600), wishes=[_board()])
    _go(coord.async_move_points_to_wish("w1", "mia", 399))
    _go(coord.async_take_points_from_wish("w1", "mia", 399))
    _go(coord.async_move_points_to_wish("w1", "mia", 399))
    assert _stored(coord).match_paid == 0  # 798 moved in all, but never 400 at once
    _go(coord.async_move_points_to_wish("w1", "mia", 1))
    assert _stored(coord).match_paid == 100


def test_taking_savings_out_after_the_match_cannot_withdraw_or_re_earn_it():
    coord = _coord(_kids(points=600), wishes=[_board()])
    _go(coord.async_move_points_to_wish("w1", "mia", 400))
    # Only the child's own 400 can come out, however much is asked for.
    assert _go(coord.async_take_points_from_wish("w1", "mia", 500)) == 400
    wish = _stored(coord)
    assert (wish.saved, wish.match_paid) == (0, 100)
    assert _points(coord) == 600  # exactly what they started with: no gain
    with pytest.raises(ValueError):
        _go(coord.async_take_points_from_wish("w1", "mia", 1))
    # Saving back up to the mark is not a second match.
    _go(coord.async_move_points_to_wish("w1", "mia", 400))
    assert _stored(coord).match_paid == 100
    assert len(_matched_events(coord)) == 1
    assert sum(1 for t in _txns(coord) if t[2].startswith("Wish match (")) == 1


def test_a_pledge_can_be_what_reaches_the_mark():
    coord = _coord(_kids(points=600), wishes=[_board()])
    _go(coord.async_move_points_to_wish("w1", "mia", 350))
    pledge = _go(coord.async_pledge_to_wish("w1", "Leo", 50))
    wish = _stored(coord)
    assert (wish.saved, wish.pledged, wish.match_paid) == (350, 50, 100)
    assert wish.funded
    # Removing that pledge later leaves the match where it is, paid once.
    _go(coord.async_remove_wish_pledge("w1", pledge.id))
    wish = _stored(coord)
    assert (wish.pledged, wish.match_paid) == (0, 100)
    assert not wish.funded and wish.remaining == 50


def test_a_pledge_is_capped_so_the_match_still_fits():
    coord = _coord(_kids(points=600), wishes=[_board()])
    pledge = _go(coord.async_pledge_to_wish("w1", "Grandma", 500))
    assert pledge.points == 400
    wish = _stored(coord)
    assert wish.pledged + wish.match_paid == wish.target


def test_declining_voids_the_match_and_refunds_only_the_childs_own_points():
    coord = _coord(_kids(points=600), wishes=[_board()])
    _go(coord.async_move_points_to_wish("w1", "mia", 400))
    _go(coord.async_decline_wish("w1", "Not this year"))
    wish = _stored(coord)
    assert (wish.saved, wish.match_paid, wish.status) == (0, 0, "declined")
    assert _points(coord) == 600
    assert ("mia", 0, "Wish match voided (100): Skateboard") in _txns(coord)
    assert "matched" not in coord.wishlist_sensor_rows("mia")[0]
    assert "match" not in coord.wishlist_sensor_rows("mia")[0]


def test_deleting_a_wish_refunds_only_the_childs_own_points():
    coord = _coord(_kids(points=600), wishes=[_board()])
    _go(coord.async_move_points_to_wish("w1", "mia", 400))
    _go(coord.async_remove_wish("w1"))
    assert _points(coord) == 600
    assert ("mia", 0, "Wish match voided (100): Skateboard") in _txns(coord)


def test_a_redeemed_wish_costs_the_child_only_what_they_saved():
    coord = _coord(_kids(points=600), wishes=[_board()])
    _go(coord.async_move_points_to_wish("w1", "mia", 400))
    claim = _go(coord.async_request_wish_redeem("w1", "mia"))
    with patch("custom_components.taskmate.coord_rewards.dt_util.now", return_value=_now()):
        _go(coord.async_approve_reward(claim.id))
    assert _stored(coord).status == "redeemed"
    assert next(c for c in coord.storage.get_reward_claims() if c.id == claim.id).approved_cost == 400
    assert _points(coord) == 200


def test_a_rejected_redeem_keeps_the_match_in_the_wish():
    coord = _coord(_kids(points=600), wishes=[_board()])
    _go(coord.async_move_points_to_wish("w1", "mia", 400))
    claim = _go(coord.async_request_wish_redeem("w1", "mia"))
    _go(coord.async_reject_reward(claim.id))
    wish = _stored(coord)
    assert (wish.status, wish.saved, wish.match_paid) == ("active", 400, 100)


@pytest.mark.parametrize(
    ("pct", "points", "key"),
    [
        (80, 0, "match_incomplete"),
        (0, 100, "match_incomplete"),
        (80, 101, "match_too_big"),  # 400 + 101 would go past 500
        (99, 10, "match_too_big"),
    ],
)
def test_a_match_that_does_not_fit_is_refused_with_the_reason(pct, points, key):
    coord = _coord(wishes=[_wish(name="Skateboard", target=500)])
    with pytest.raises(ValueError) as err:
        _go(coord.async_set_wish_match("w1", pct, points))
    assert err.value.translation_key == key
    assert _stored(coord).match_pct == 0


def test_a_match_has_to_be_promised_before_the_mark_is_reached():
    coord = _coord(wishes=[_wish(name="Skateboard", target=500, saved=300, pledges=[WishPledge("Gran", 100)])])
    with pytest.raises(ValueError) as err:
        _go(coord.async_set_wish_match("w1", 80, 100))
    assert err.value.translation_key == "wish_match_mark_passed"
    # A higher mark is still ahead of it.
    _go(coord.async_set_wish_match("w1", 81, 50))
    assert _stored(coord).match_mark == 405


def test_a_match_can_be_changed_or_removed_until_it_is_paid():
    coord = _coord(_kids(points=600), wishes=[_board()])
    _go(coord.async_set_wish_match("w1", 50, 50))
    assert (_stored(coord).match_mark, _stored(coord).remaining) == (250, 450)
    _go(coord.async_set_wish_match("w1", 0, 0))
    wish = _stored(coord)
    assert not wish.has_match and wish.remaining == 500
    assert "match" not in coord.wishlist_sensor_rows("mia")[0]

    _go(coord.async_set_wish_match("w1", 80, 100))
    _go(coord.async_move_points_to_wish("w1", "mia", 400))
    with pytest.raises(ValueError) as err:
        _go(coord.async_set_wish_match("w1", 0, 0))
    assert err.value.translation_key == "wish_match_already_paid"


def test_a_match_can_only_be_set_on_a_wish_that_is_open_for_saving():
    coord = _coord(wishes=[_wish(target=500, status="pending")])
    with pytest.raises(ValueError) as err:
        _go(coord.async_set_wish_match("w1", 80, 100))
    assert err.value.translation_key == "wish_match_not_open"


def test_decay_before_the_mark_does_not_pay_and_after_it_leaves_the_match_alone():
    coord = _coord(_kids(points=600), wishes=[_board()])
    _go(coord.async_move_points_to_wish("w1", "mia", 400))
    assert coord._decay_wish_savings("mia", 50) == 200
    wish = _stored(coord)
    assert (wish.saved, wish.match_paid) == (200, 100)


def test_match_rows_cannot_be_undone_on_their_own():
    deny = PointsMixin._UNDO_DENY_PREFIXES
    for reason in ("Wish match (+100): Skateboard", "Wish match voided (100): Skateboard", "Pool match (+20): Lego"):
        assert reason.startswith(deny)


def test_set_wish_match_is_a_parent_service(monkeypatch):
    registered, coordinator, linked, _marks = _registered(monkeypatch)
    handler, schema = registered["set_wish_match"]
    from unittest.mock import MagicMock

    call = MagicMock()
    call.data = vol.Schema(schema)({"wish_id": "w1", "match_percent": "80", "match_points": 100})
    run(handler(call))
    linked.assert_not_awaited()
    coordinator.async_set_wish_match.assert_awaited_once_with("w1", 80, 100)
    with pytest.raises(vol.Invalid):
        vol.Schema(schema)({"wish_id": "w1", "match_percent": 100, "match_points": 10})


# ── savings jars ─────────────────────────────────────────────────────────


def _jar(storage, **kw) -> Reward:
    reward = Reward(name="Lego", cost=500, pool_enabled=True, **{**MATCH, **kw})
    storage.add_reward(reward)
    return reward


def _deposit(coord, reward, kid, points):
    with _at(_now()):
        return run(coord.async_allocate_points_to_pool(kid.id, reward.id, points))


def _reasons(storage, kid):
    return [(t.points, t.reason) for t in storage.get_points_transactions() if t.child_id == kid.id]


def _reward_rows(coord):
    coord.data = coord._build_data_snapshot()
    with _at(_now()), patch("custom_components.taskmate.sensor.dt_util.now", return_value=_now()):
        common = sensor_module._compute_common(coord)
        return {r["name"]: r for r in sensor_module._build_rewards_list(common, coord)}, common


def test_a_reward_without_a_match_is_stored_and_shown_exactly_as_before():
    coord, storage, _mod, vaiha, _malia = _system()
    plain = Reward(name="Lego", cost=500, pool_enabled=True)
    storage.add_reward(plain)
    assert not {"match_pct", "match_points"} & set(plain.to_dict())
    alloc = _deposit(coord, plain, vaiha, 450)
    assert alloc.allocated_points == 450 and "match_points" not in alloc.to_dict()
    rows, _common = _reward_rows(coord)
    assert "match" not in rows["Lego"] and "pool_matched" not in rows["Lego"]
    assert rows["Lego"]["pool_allocations"][vaiha.id] == 450
    assert [r for _p, r in _reasons(storage, vaiha)] == ["Allocated to pool: Lego"]


def test_old_stored_rewards_and_jars_load_with_no_match():
    reward = Reward.from_dict({"name": "Lego", "cost": 500, "pool_enabled": True})
    assert not reward.has_match and reward.match_mark == 0
    jar = PoolAllocation.from_dict({"child_id": "a", "reward_id": "b", "allocated_points": 40})
    assert jar.match_points == 0 and jar.own_points == 40


def test_a_match_only_lives_on_a_childs_own_jar():
    assert not Reward(name="Wallet", cost=500, **MATCH).has_match
    assert not Reward(name="Jackpot", cost=500, is_jackpot=True, **MATCH).has_match
    assert Reward(name="Jar", cost=500, pool_enabled=True, **MATCH).match_mark == 400


def test_a_deposit_that_reaches_the_mark_pays_the_match_into_the_jar():
    coord, storage, _mod, vaiha, malia = _system()
    lego = _jar(storage)
    _deposit(coord, lego, vaiha, 300)
    rows, _ = _reward_rows(coord)
    assert rows["Lego"]["match"] == {"at": 400, "points": 100}
    assert "pool_matched" not in rows["Lego"]

    alloc = _deposit(coord, lego, vaiha, 100)
    assert (alloc.allocated_points, alloc.match_points, alloc.own_points) == (500, 100, 400)
    assert storage.get_child(vaiha.id).points == 100  # 500 - 400 of their own
    assert storage.get_reward(lego.id).cost == 500  # the cost never moves
    assert (0, "Pool match (+100): Lego") in _reasons(storage, vaiha)
    assert [e["kind"] for e in _matched(coord)] == ["jar"]

    rows, common = _reward_rows(coord)
    assert rows["Lego"]["pool_matched"] == {vaiha.id: 100}
    assert rows["Lego"]["pool_allocations"] == {vaiha.id: 500, malia.id: 0}
    # "Put away" counts the child's own points only.
    assert common["total_allocated_by_child"][vaiha.id] == 400


def _matched(coord):
    return [c.args[1] for c in coord.hass.bus.async_fire.call_args_list if c.args[0] == "taskmate_savings_match_paid"]


def test_deposits_stop_where_the_match_takes_over():
    coord, storage, _mod, vaiha, _malia = _system()
    lego = _jar(storage)
    alloc = _deposit(coord, lego, vaiha, 500)
    assert (alloc.allocated_points, alloc.match_points) == (500, 100)
    assert storage.get_child(vaiha.id).points == 100
    with pytest.raises(ValueError, match="already full"):
        _deposit(coord, lego, vaiha, 1)


def test_a_matched_jar_redeems_and_the_next_jar_starts_fresh():
    coord, storage, _mod, vaiha, _malia = _system()
    lego = _jar(storage)
    _deposit(coord, lego, vaiha, 400)
    _approve(coord, _claim(coord, lego, vaiha))
    assert storage.get_pool_allocation(vaiha.id, lego.id) is None
    assert storage.get_child(vaiha.id).points == 100
    # A new jar for the same reward is a new saving goal with the same promise.
    assert _deposit(coord, lego, vaiha, 50).match_points == 0


def test_a_refund_never_pays_the_match_out():
    coord, storage, _mod, vaiha, _malia = _system()
    lego = _jar(storage)
    _deposit(coord, lego, vaiha, 400)
    with _at(_now()):
        run(coord.async_remove_reward(lego.id))
    assert storage.get_child(vaiha.id).points == 500  # their own 400 back, not 500
    reasons = _reasons(storage, vaiha)
    assert (400, "Pool refund (reward deleted): Lego") in reasons
    assert (0, "Pool match voided (100): Lego") in reasons


def test_restoring_a_deleted_reward_brings_the_matched_jar_back():
    coord, storage, _mod, vaiha, _malia = _system()
    lego = _jar(storage)
    _deposit(coord, lego, vaiha, 400)
    with _at(_now()):
        run(coord.async_remove_reward(lego.id))
        run(coord.async_restore_deleted("reward", lego.id))
    jar = storage.get_pool_allocation(vaiha.id, lego.id)
    assert (jar.allocated_points, jar.match_points) == (500, 100)
    assert storage.get_child(vaiha.id).points == 100


def test_lowering_the_cost_returns_the_childs_points_first_and_keeps_the_match():
    coord, storage, _mod, vaiha, _malia = _system()
    lego = _jar(storage)
    _deposit(coord, lego, vaiha, 400)
    edited = storage.get_reward(lego.id)
    edited.cost = 450
    edited.match_pct, edited.match_points = 80, 90  # 360 + 90 fits 450
    with _at(_now()):
        run(coord.async_update_reward(edited))
    jar = storage.get_pool_allocation(vaiha.id, lego.id)
    assert (jar.allocated_points, jar.match_points, jar.own_points) == (450, 100, 350)
    assert storage.get_child(vaiha.id).points == 150


def test_an_edit_that_makes_the_match_too_big_is_refused_before_anything_changes():
    coord, storage, _mod, vaiha, _malia = _system()
    lego = _jar(storage)
    _deposit(coord, lego, vaiha, 400)
    edited = storage.get_reward(lego.id)
    edited.cost = 450  # 80% of 450 is 360; 360 + 100 no longer fits
    with _at(_now()), pytest.raises(ValueError) as err:
        run(coord.async_update_reward(edited))
    assert err.value.translation_key == "match_too_big"
    assert storage.get_reward(lego.id).cost == 500
    assert storage.get_pool_allocation(vaiha.id, lego.id).allocated_points == 500


def test_turning_a_jar_into_a_jackpot_drops_the_match_and_refunds_own_points():
    coord, storage, _mod, vaiha, _malia = _system()
    lego = _jar(storage)
    _deposit(coord, lego, vaiha, 400)
    edited = storage.get_reward(lego.id)
    edited.is_jackpot = True
    with _at(_now()):
        run(coord.async_update_reward(edited))
    assert not storage.get_reward(lego.id).has_match
    assert storage.get_pool_allocation(vaiha.id, lego.id) is None
    assert storage.get_child(vaiha.id).points == 500


def test_a_jar_already_past_the_mark_when_the_match_is_added_does_not_earn_it():
    coord, storage, _mod, vaiha, malia = _system()
    lego = _jar(storage, match_pct=0, match_points=0)
    _deposit(coord, lego, vaiha, 450)
    edited = storage.get_reward(lego.id)
    edited.match_pct, edited.match_points = 80, 100
    with _at(_now()):
        run(coord.async_update_reward(edited))
    # Vaiha was past 400 before the promise existed: her jar fills as normal.
    alloc = _deposit(coord, edited, vaiha, 50)
    assert (alloc.allocated_points, alloc.match_points) == (500, 0)
    # Malia starts below it, so the promise is hers to earn.
    assert _deposit(coord, edited, malia, 400).match_points == 100


def test_the_panel_is_told_why_a_reward_cannot_carry_a_match():
    from custom_components.taskmate import websocket as ws

    with pytest.raises(ValueError) as err:
        ws._reward_match_must_fit("Pizza night", True, True)
    assert err.value.translation_key == "reward_match_not_jackpot"
    with pytest.raises(ValueError) as err:
        ws._reward_match_must_fit("Sweets", False, False)
    assert err.value.translation_key == "reward_match_needs_pool"
    ws._reward_match_must_fit("Lego", False, True)

    schema = vol.Schema(ws._reward_payload_schema(require_name=False))
    assert schema({"match_pct": "80", "match_points": 100}) == {"match_pct": 80, "match_points": 100}
    with pytest.raises(vol.Invalid):
        schema({"match_pct": 100})
    assert {"match_pct", "match_points"} <= ws._REWARD_FIELDS
