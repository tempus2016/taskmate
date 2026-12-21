"""Mystery box rewards: a fixed cost, a prize drawn on the server."""

from __future__ import annotations

import random
from unittest.mock import patch

import pytest

from custom_components.taskmate import mystery_box, voucher
from custom_components.taskmate import sensor as sensor_module
from custom_components.taskmate.errors import TaskMateError
from custom_components.taskmate.models import Reward, RewardClaim

from .test_completion_eligibility import _now, run
from .test_reward_extras import _approve, _at, _claim, _fired, _stored, _system

ICE = {"id": "ice", "name": "Ice cream", "weight": 40, "points": 0}
GAME = {"id": "game", "name": "30 minutes extra game time", "weight": 40, "points": 0}
BACK = {"id": "back", "name": "60 points back", "weight": 15, "points": 60}
DAY = {"id": "day", "name": "Day out, you choose", "weight": 5, "points": 0}
PRIZES = [ICE, GAME, BACK, DAY]


def _box(storage, prizes=None, **kw):
    reward = Reward(
        name="Mystery box",
        cost=40,
        mystery_box=True,
        mystery_prizes=[dict(p) for p in (PRIZES if prizes is None else prizes)],
        **kw,
    )
    storage.add_reward(reward)
    return reward


def _draws(*ids):
    """Make the server's draw return these prizes in turn (whatever the pool allows)."""
    queue = list(ids)

    def fake(pool, rng=None):
        want = queue.pop(0)
        return next(p for p in pool if p["id"] == want)

    return patch("custom_components.taskmate.coord_rewards.draw_prize", side_effect=fake)


def _rewards_attr(coord):
    coord.data = coord._build_data_snapshot()
    with _at(_now()), patch("custom_components.taskmate.sensor.dt_util.now", return_value=_now()):
        return {r["name"]: r for r in sensor_module._build_rewards_list(sensor_module._compute_common(coord), coord)}


def _pending_attr(coord):
    coord.data = coord._build_data_snapshot()
    return sensor_module._build_pending_reward_claims(sensor_module._compute_common(coord))


# ── the pure part ────────────────────────────────────────────────────────


def test_the_draw_uses_the_operating_systems_random_source():
    assert isinstance(mystery_box._SYSTEM_RANDOM, random.SystemRandom)


def test_the_draw_follows_the_weights():
    rng = random.Random(7)
    counts = {"ice": 0, "day": 0}
    for _ in range(4000):
        counts[mystery_box.draw_prize([ICE, DAY], rng)["id"]] += 1
    # 40 : 5, so about 8 in 9 are ice cream.
    assert 3400 < counts["ice"] < 3700
    assert counts["day"] > 300


def test_a_prize_with_no_chance_is_never_drawn_and_nothing_draws_from_an_empty_box():
    zero = {**DAY, "weight": 0}
    assert {mystery_box.draw_prize([ICE, zero])["id"] for _ in range(200)} == {"ice"}
    assert mystery_box.draw_prize([zero]) is None
    assert mystery_box.draw_prize([]) is None


def test_saving_checks_the_prize_list():
    ok = mystery_box.validate_prizes(
        [{"name": " Ice cream ", "weight": 3}, {"name": "Points", "weight": 1, "points": 5}]
    )
    assert [(p["name"], p["weight"], p["points"]) for p in ok] == [("Ice cream", 3, 0), ("Points", 1, 5)]
    assert len({p["id"] for p in ok}) == 2

    with pytest.raises(TaskMateError, match="2 to 10 prizes"):
        mystery_box.validate_prizes([{"name": "Only one", "weight": 1}])
    with pytest.raises(TaskMateError, match="2 to 10 prizes"):
        mystery_box.validate_prizes([{"name": f"P{i}", "weight": 1} for i in range(11)])
    for bad in (
        {"name": "", "weight": 1},
        {"name": "Zero", "weight": 0},
        {"name": "Negative", "weight": -2},
        {"name": "Fraction", "weight": 1.5},
        {"name": "Text", "weight": "3"},
        {"name": "Bool", "weight": True},
        {"name": "Huge", "weight": 101},
        {"name": "Minus points", "weight": 1, "points": -1},
        {"name": "x" * 41, "weight": 1},
    ):
        with pytest.raises(TaskMateError, match="Every prize needs"):
            mystery_box.validate_prizes([ICE, bad])


def test_an_edit_keeps_prize_ids_so_a_held_prize_survives():
    again = mystery_box.validate_prizes([{**ICE, "name": "Big ice cream"}, GAME])
    assert [p["id"] for p in again] == ["ice", "game"]


def test_odds_are_words_measured_against_the_likeliest_prize():
    assert mystery_box.prize_tiers(PRIZES) == {
        "ice": "common",
        "game": "common",
        "back": "rare",
        "day": "very_rare",
    }
    assert set(mystery_box.prize_tiers([{**ICE, "weight": 1}, {**GAME, "weight": 1}]).values()) == {"common"}


def test_damaged_storage_loads_as_a_smaller_box():
    loaded = mystery_box.load_prizes(
        [
            ICE,
            "junk",
            {"name": ""},
            {"name": "No weight"},
            {"id": "ice", "name": "Same id", "weight": 500, "points": -3},
        ]
    )
    assert [(p["name"], p["weight"], p["points"]) for p in loaded] == [
        ("Ice cream", 40, 0),
        ("No weight", 0, 0),
        ("Same id", 100, 0),
    ]
    assert len({p["id"] for p in loaded}) == 3
    assert mystery_box.load_prizes(None) == []


# ── off = unchanged ──────────────────────────────────────────────────────


def test_an_ordinary_reward_stores_and_shows_nothing_new():
    coord, storage, _mod, vaiha, _malia = _system()
    reward = Reward(name="Ice cream", cost=40)
    storage.add_reward(reward)
    assert not [k for k in reward.to_dict() if k.startswith("mystery")]

    claim = _claim(coord, reward, vaiha)
    assert claim.prize is None
    assert "prize" not in claim.to_dict()
    assert "prize" not in _pending_attr(coord)[0]
    assert _pending_attr(coord)[0]["reward_name"] == "Ice cream"
    assert "mystery" not in _rewards_attr(coord)["Ice cream"]
    assert "prize_name" not in _fired(coord, "taskmate_reward_claimed")[0]

    _approve(coord, claim)
    assert storage.get_child(vaiha.id).points == 460
    assert not [k for k in storage.get_reward(reward.id).to_dict() if k.startswith("mystery")]
    assert not [t for t in storage.get_points_transactions() if t.reason_key == "mystery_box_prize"]


def test_old_stored_data_loads_without_the_new_keys():
    reward = Reward.from_dict({"name": "Old", "cost": 10, "id": "r1"})
    assert (reward.mystery_box, reward.mystery_prizes, reward.mystery_held, reward.mystery_won) == (False, [], {}, {})
    claim = RewardClaim.from_dict({"reward_id": "r1", "child_id": "c1", "claimed_at": "2026-01-01T10:00:00+00:00"})
    assert claim.prize is None


def test_a_box_round_trips_through_storage():
    reward = Reward(name="Box", mystery_box=True, mystery_prizes=[dict(ICE), dict(BACK)], mystery_no_repeats=True)
    reward.mystery_held = {"kid": "ice"}
    reward.mystery_won = {"kid": ["back"]}
    again = Reward.from_dict(reward.to_dict())
    assert again.mystery_box and again.mystery_no_repeats and not again.mystery_show_odds
    assert again.mystery_prizes == [ICE, BACK]
    assert again.mystery_held == {"kid": "ice"} and again.mystery_won == {"kid": ["back"]}


def test_a_box_is_never_a_jackpot_and_a_streak_freeze_is_never_a_box():
    assert Reward(name="Box", mystery_box=True, is_jackpot=True).is_jackpot is False
    assert Reward(name="Freeze", mystery_box=True, streak_freeze=True).mystery_box is False
    assert Reward(name="Screen", mystery_box=True, screen_minutes=30).mystery_box is False


# ── claim → draw → approval ──────────────────────────────────────────────


def test_claiming_draws_on_the_server_and_records_the_prize_on_the_claim():
    coord, storage, _mod, vaiha, _malia = _system()
    box = _box(storage)
    with _draws("ice"):
        claim = _claim(coord, box, vaiha)

    assert claim.prize == {"id": "ice", "name": "Ice cream", "points": 0}
    assert _stored(storage, claim.id).to_dict()["prize"] == claim.prize
    assert storage.get_reward(box.id).mystery_held == {vaiha.id: "ice"}
    # Nothing is paid until a parent approves, and the cost is the box's own.
    assert storage.get_child(vaiha.id).points == 500
    fired = _fired(coord, "taskmate_reward_claimed")[0]
    assert (fired["cost"], fired["prize_name"], fired["prize_points"]) == (40, "Ice cream", 0)
    # The parent is told what was won, in every approval list.
    row = _pending_attr(coord)[0]
    assert row["reward_name"] == "Mystery box: Ice cream"
    assert row["cost"] == 40
    assert row["prize"] == {"name": "Ice cream"}
    assert coord.notifications.fire.await_args.args[1]["reward_name"] == "Mystery box: Ice cream"


def test_approving_takes_the_fixed_cost_and_releases_the_hold():
    coord, storage, _mod, vaiha, _malia = _system(fulfilment=True)
    box = _box(storage)
    with _draws("ice"):
        claim = _claim(coord, box, vaiha)
    _approve(coord, claim)

    assert storage.get_child(vaiha.id).points == 460
    stored = _stored(storage, claim.id)
    assert stored.approved and stored.approved_cost == 40 and stored.prize["name"] == "Ice cream"
    assert storage.get_reward(box.id).mystery_held == {}
    assert storage.get_reward(box.id).cost == 40
    # A treat is owed like any reward, named by its prize.
    assert stored.needs_delivery is True
    with _at(_now()):
        assert coord.owed_rewards(vaiha.id)[0]["reward_name"] == "Mystery box: Ice cream"
    fired = _fired(coord, "taskmate_reward_approved")[0]
    assert (fired["cost"], fired["prize_name"]) == (40, "Ice cream")
    assert not [t for t in storage.get_points_transactions() if t.reason_key == "mystery_box_prize"]


def test_a_points_prize_is_paid_as_its_own_line_and_is_not_owed():
    coord, storage, _mod, vaiha, _malia = _system(fulfilment=True)
    box = _box(storage)
    with _draws("back"):
        claim = _claim(coord, box, vaiha)
    assert _pending_attr(coord)[0]["prize"] == {"name": "60 points back", "points": 60}
    _approve(coord, claim)

    # 500 - 40 (the cost) + 60 (the prize).
    assert storage.get_child(vaiha.id).points == 520
    lines = [t for t in storage.get_points_transactions() if t.reason_key == "mystery_box_prize"]
    assert [(t.child_id, t.points, t.reason_params["name"]) for t in lines] == [(vaiha.id, 60, "60 points back")]
    stored = _stored(storage, claim.id)
    assert stored.approved_cost == 40
    assert stored.needs_delivery is False


def test_a_rejected_claim_cannot_be_re_rolled():
    coord, storage, _mod, vaiha, _malia = _system()
    box = _box(storage)
    with _draws("ice"):
        first = _claim(coord, box, vaiha)
    with _at(_now()):
        run(coord.async_reject_reward(first.id, "Not today"))
    assert storage.get_child(vaiha.id).points == 500
    assert storage.get_rejections()[-1]["item_name"] == "Mystery box: Ice cream"

    # No patched draw now: the real one could pick anything, and never gets asked.
    with patch("custom_components.taskmate.coord_rewards.draw_prize", side_effect=AssertionError("re-rolled")):
        for _ in range(5):
            again = _claim(coord, box, vaiha)
            assert again.prize["id"] == "ice"
            with _at(_now()):
                run(coord.async_reject_reward(again.id))

    # Once it is paid for, the next box is a fresh draw.
    paid = _claim(coord, box, vaiha)
    _approve(coord, paid)
    with _draws("day"):
        assert _claim(coord, box, vaiha).prize["id"] == "day"


def test_each_child_has_their_own_held_prize():
    coord, storage, _mod, vaiha, malia = _system()
    box = _box(storage)
    with _draws("ice", "day"):
        assert _claim(coord, box, vaiha).prize["id"] == "ice"
        assert _claim(coord, box, malia).prize["id"] == "day"
    assert storage.get_reward(box.id).mystery_held == {vaiha.id: "ice", malia.id: "day"}


def test_a_held_prize_the_parent_removed_is_drawn_again():
    coord, storage, _mod, vaiha, _malia = _system()
    box = _box(storage)
    with _draws("day"):
        claim = _claim(coord, box, vaiha)
    with _at(_now()):
        run(coord.async_reject_reward(claim.id))
    box.mystery_prizes = [dict(ICE), dict(GAME)]
    storage.update_reward(box)
    with _draws("game"):
        assert _claim(coord, box, vaiha).prize["id"] == "game"


def test_the_approved_prize_is_the_one_the_child_was_shown():
    coord, storage, _mod, vaiha, _malia = _system()
    box = _box(storage)
    with _draws("back"):
        claim = _claim(coord, box, vaiha)
    # The parent rewrites the box while the claim waits.
    box.mystery_prizes = [dict(ICE), {**BACK, "points": 5}]
    box.cost = 40
    storage.update_reward(box)
    _approve(coord, claim)
    assert storage.get_child(vaiha.id).points == 520


def test_no_repeats_gives_every_prize_once_before_any_comes_round_again():
    coord, storage, _mod, vaiha, _malia = _system()
    box = _box(storage, prizes=[ICE, GAME, DAY], mystery_no_repeats=True)
    seen = []
    for _ in range(3):
        claim = _claim(coord, box, vaiha)
        seen.append(claim.prize["id"])
        _approve(coord, claim)
    assert sorted(seen) == ["day", "game", "ice"]
    # The round is over: the tally is cleared and everything is back in.
    assert storage.get_reward(box.id).mystery_won == {}
    assert _claim(coord, box, vaiha).prize["id"] in {"ice", "game", "day"}


def test_without_no_repeats_nothing_is_tallied():
    coord, storage, _mod, vaiha, _malia = _system()
    box = _box(storage)
    with _draws("ice"):
        _approve(coord, _claim(coord, box, vaiha))
    assert storage.get_reward(box.id).mystery_won == {}


# ── refusals ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("prizes", [[], [{**ICE, "weight": 0}, {**DAY, "weight": 0}]])
def test_an_empty_or_all_zero_box_cannot_be_claimed_and_says_why(prizes):
    coord, storage, _mod, vaiha, _malia = _system()
    box = _box(storage, prizes=prizes)
    with pytest.raises(TaskMateError, match="no prizes to win yet") as err:
        _claim(coord, box, vaiha)
    assert err.value.translation_key == "mystery_box_empty"
    assert storage.get_reward_claims() == []
    row = _rewards_attr(coord)["Mystery box"]
    assert row["mystery"] == {"empty": True}
    assert row["is_available"] is False


def test_a_box_cannot_be_bought_for_a_sibling():
    coord, storage, _mod, vaiha, malia = _system(gifting=True)
    box = _box(storage)
    with pytest.raises(TaskMateError) as err:
        _claim(coord, box, vaiha, recipient=malia.id)
    assert err.value.translation_key == "reward_gift_not_giftable"


def test_a_child_still_needs_the_fixed_cost():
    coord, storage, _mod, vaiha, _malia = _system()
    vaiha.points = 39
    storage.update_child(vaiha)
    box = _box(storage)
    with pytest.raises(TaskMateError) as err:
        _claim(coord, box, vaiha)
    assert err.value.translation_key == "reward_not_enough_points"
    assert storage.get_reward(box.id).mystery_held == {}


# ── what children can see ────────────────────────────────────────────────


def test_the_prize_list_stays_on_the_server_unless_the_parent_shows_it():
    coord, storage, _mod, _vaiha, _malia = _system()
    _box(storage)
    row = _rewards_attr(coord)["Mystery box"]
    assert row["mystery"] == {"count": 4}
    assert row["cost"] == 40 and set(row["calculated_costs"].values()) == {40}


def test_shown_odds_are_words_and_never_the_numbers():
    coord, storage, _mod, _vaiha, _malia = _system()
    _box(
        storage,
        prizes=[*PRIZES, {"id": "off", "name": "Switched off", "weight": 0, "points": 0}],
        mystery_show_odds=True,
    )
    mystery = _rewards_attr(coord)["Mystery box"]["mystery"]
    assert mystery["count"] == 4
    assert mystery["prizes"] == [
        {"name": "Ice cream", "tier": "common"},
        {"name": "30 minutes extra game time", "tier": "common"},
        {"name": "60 points back", "tier": "rare", "points": 60},
        {"name": "Day out, you choose", "tier": "very_rare"},
    ]
    assert "weight" not in str(mystery)


def test_history_and_the_voucher_name_the_prize():
    coord, storage, _mod, vaiha, _malia = _system()
    box = _box(storage)
    with _draws("ice"):
        claim = _claim(coord, box, vaiha)
    _approve(coord, claim)
    coord.data = coord._build_data_snapshot()
    feed = sensor_module._build_recent_transactions(sensor_module._compute_common(coord))
    assert [e["reward_name"] for e in feed if e.get("type") == "reward_approved"] == ["Mystery box: Ice cream"]
    stored = _stored(storage, claim.id)
    html = voucher.build_voucher(
        reward_name=mystery_box.claim_reward_name(box.name, stored),
        child_name=vaiha.name,
        cost=40,
        date_text="1 Jan 2026",
        points_name="Stars",
    )
    assert "Mystery box: Ice cream" in html


# ── saving from the panel ────────────────────────────────────────────────


def test_saving_a_box_needs_a_valid_prize_list():
    from custom_components.taskmate.websocket import _mystery_fields

    assert _mystery_fields({"name": "Plain"}) == {}
    saved = _mystery_fields({"mystery_box": True, "mystery_prizes": [dict(ICE), dict(DAY)], "mystery_show_odds": True})
    assert saved["mystery_box"] is True and saved["mystery_show_odds"] is True
    assert [p["id"] for p in saved["mystery_prizes"]] == ["ice", "day"]
    with pytest.raises(TaskMateError, match="2 to 10 prizes"):
        _mystery_fields({"mystery_box": True})
    with pytest.raises(TaskMateError, match="Every prize needs"):
        _mystery_fields({"mystery_box": True, "mystery_prizes": [dict(ICE), {"name": "Bad", "weight": 0}]})
    # Switching it off keeps the list for later without checking it.
    off = _mystery_fields({"mystery_box": False, "mystery_prizes": [{"name": "Draft", "weight": 0}]})
    assert off["mystery_box"] is False and off["mystery_prizes"][0]["name"] == "Draft"


def test_switching_a_box_on_without_sending_prizes_checks_the_stored_ones():
    from custom_components.taskmate.websocket import _mystery_fields

    stored = Reward(name="Box", mystery_prizes=[dict(ICE), dict(DAY)])
    assert _mystery_fields({"mystery_box": True}, stored)["mystery_prizes"] == [ICE, DAY]
    # A save that touches neither the switch nor the list is left alone.
    assert _mystery_fields({"cost": 50}, Reward(name="Box", mystery_box=True)) == {}
    empty = Reward(name="Box", mystery_prizes=[])
    with pytest.raises(TaskMateError, match="2 to 10 prizes"):
        _mystery_fields({"mystery_box": True}, empty)


def test_an_edit_turns_a_jackpot_box_into_an_ordinary_box():
    coord, storage, _mod, _vaiha, _malia = _system()
    reward = Reward(name="Trip", cost=100, is_jackpot=True)
    storage.add_reward(reward)
    reward.mystery_box = True
    reward.mystery_prizes = [dict(ICE), dict(DAY)]
    with _at(_now()):
        run(coord.async_update_reward(reward))
    assert storage.get_reward(reward.id).is_jackpot is False


def test_an_overturned_appeal_pays_out_the_prize_that_was_held():
    from .test_appeals import _clock, _setup

    coord, storage, mod, kid, _chore = _setup()
    kid.points = 100
    storage.update_child(kid)
    box = _box(storage)
    with _clock(mod):
        with _draws("back"):
            claim = run(coord.async_claim_reward(box.id, kid.id))
        run(coord.async_reject_reward(claim.id))
        item = next(i for i in coord.appealable_for_child(kid.id) if i["kind"] == "reward")
        appeal = run(coord.async_appeal(kid.id, "reward", item["target_id"]))
        with patch("custom_components.taskmate.coord_rewards.draw_prize", side_effect=AssertionError("re-rolled")):
            run(coord.async_decide_appeal(appeal["id"], overturn=True))
    approved = next(c for c in storage.get_reward_claims() if c.approved)
    assert approved.prize["id"] == "back"
    # 100 - 40 + 60
    assert storage.get_child(kid.id).points == 120
