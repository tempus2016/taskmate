"""Points loans: a child borrows what a reward is short by and chores pay it back.

Off unless ``loans_enabled`` is set. The loan is credited to the balance and
kept as a separate "owed" figure; a share of every approved chore's points
(``loan_repay_percent``) pays it back as its own transaction line. Borrowed
points are never earned points, and a loan never changes a reward's price.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import voluptuous as vol

from custom_components.taskmate import family_services
from custom_components.taskmate import sensor as sensor_module
from custom_components.taskmate.models import ChoreCompletion

from .conftest import FakeServiceValidationError
from .test_boosts import _clock
from .test_completion_eligibility import _now, run
from .test_family_care import _family

# A Wednesday, so no weekend bonus muddies the sums.
NOW = _now()


def _setup(*, enabled=True, points=90, cost=150, loan_max=100, share=None, **chore_fields):
    fields = {"points": 10, "requires_approval": False, "daily_limit": 20, **chore_fields}
    coord, storage, mod, kid, chore = _family(**fields)
    coord._celebrate = AsyncMock()
    coord.badges = None
    if enabled:
        storage.set_setting("loans_enabled", True)
        storage.set_setting("loan_max", loan_max)
    if share is not None:
        storage.set_setting("loan_repay_percent", share)
    kid = storage.get_child(kid.id)
    kid.points = points
    storage.update_child(kid)
    with patch.object(mod.dt_util, "now", return_value=NOW):
        reward = run(coord.async_add_reward("Cinema trip", cost=cost))
    return coord, storage, mod, kid, chore, reward


def _kid(storage, kid):
    return storage.get_child(kid.id)


def _lines(storage, key):
    return [t for t in storage.get_points_transactions() if t.reason_key == key]


def _refused(call):
    with pytest.raises(FakeServiceValidationError) as refused:
        run(call)
    return refused.value.translation_key


def _borrow(coord, kid, reward):
    run(coord.async_request_loan(kid.id, reward.id))
    run(coord.async_approve_loan(kid.id))


def _do(coord, mod, chore, kid, when=NOW):
    with _clock(mod, when):
        return run(coord.async_complete_chore(chore.id, kid.id))


# ── off by default ───────────────────────────────────────────────────────────


def test_off_by_default_and_nothing_changes():
    coord, storage, mod, kid, chore, reward = _setup(enabled=False)
    assert coord.loans_enabled() is False
    assert _refused(coord.async_request_loan(kid.id, reward.id)) == "loans_off"
    comp = _do(coord, mod, chore, kid)
    assert comp.points_awarded == 10 and comp.loan_repaid == 0
    assert "loan_repaid" not in comp.to_dict()
    assert _kid(storage, kid).points == 100
    # No storage key, no sensor attributes.
    assert "loans" not in storage._data
    assert coord.loan_state(kid.id) is None
    assert coord.loan_card_settings() is None
    assert coord.loan_requests() == []


def test_old_data_loads_without_the_field():
    comp = ChoreCompletion.from_dict({"chore_id": "a", "child_id": "c1", "completed_at": NOW.isoformat()})
    assert comp.loan_repaid == 0
    stamped = ChoreCompletion(chore_id="a", child_id="c1", completed_at=NOW, loan_repaid=5)
    assert ChoreCompletion.from_dict(stamped.to_dict()).loan_repaid == 5


def test_an_open_loan_is_frozen_while_the_feature_is_off():
    coord, storage, mod, kid, chore, reward = _setup()
    _borrow(coord, kid, reward)
    storage.set_setting("loans_enabled", False)
    comp = _do(coord, mod, chore, kid)
    assert comp.loan_repaid == 0
    assert storage.get_loan(kid.id)["owed"] == 60
    assert coord.loan_state(kid.id) is None
    # Back on: it carries on where it stopped.
    storage.set_setting("loans_enabled", True)
    assert coord.loan_state(kid.id)["owed"] == 60


# ── asking ───────────────────────────────────────────────────────────────────


def test_request_is_for_exactly_what_the_reward_is_short_by():
    coord, storage, _mod, kid, _chore, reward = _setup()
    loan = run(coord.async_request_loan(kid.id, reward.id))
    assert (loan["status"], loan["amount"], loan["owed"]) == ("pending", 60, 0)
    # Asking moves no points and leaves the reward's price alone.
    assert _kid(storage, kid).points == 90
    assert coord.get_reward(reward.id).cost == 150
    assert coord.loan_state(kid.id) == {
        "status": "pending",
        "amount": 60,
        "reward_id": reward.id,
        "reward_name": "Cinema trip",
    }
    assert [(r["child_id"], r["amount"], r["reward_name"]) for r in coord.loan_requests()] == [
        (kid.id, 60, "Cinema trip")
    ]


def test_points_held_by_a_waiting_claim_do_not_count_as_spendable():
    coord, storage, mod, kid, _chore, reward = _setup(points=90, cost=150)
    with patch.object(mod.dt_util, "now", return_value=NOW):
        small = run(coord.async_add_reward("Sweets", cost=40))
        run(coord.async_claim_reward(small.id, kid.id))
    # 90 on the balance, 40 already promised to the waiting claim.
    assert run(coord.async_request_loan(kid.id, reward.id))["amount"] == 100


def test_refusals_name_the_reason():
    coord, storage, mod, kid, _chore, reward = _setup(loan_max=50)
    # 60 short, the family allows 50.
    assert _refused(coord.async_request_loan(kid.id, reward.id)) == "loan_over_max"
    storage.set_setting("loan_max", 100)
    assert _refused(coord.async_request_loan("nobody", reward.id)) == "child_not_found"
    assert _refused(coord.async_request_loan(kid.id, "no-reward")) == "reward_not_found"
    with patch.object(mod.dt_util, "now", return_value=NOW):
        cheap = run(coord.async_add_reward("Sticker", cost=20))
        jar = run(coord.async_add_reward("Bike", cost=150, pool_enabled=True))
        other = run(coord.async_add_child("Sibling"))
        theirs = run(coord.async_add_reward("Theirs", cost=150, assigned_to=[other.id]))
    assert _refused(coord.async_request_loan(kid.id, cheap.id)) == "loan_not_short"
    assert _refused(coord.async_request_loan(kid.id, jar.id)) == "loan_reward_not_borrowable"
    assert _refused(coord.async_request_loan(kid.id, theirs.id)) == "reward_not_available_to"


def test_adults_cannot_borrow():
    coord, storage, _mod, kid, _chore, reward = _setup()
    grown = _kid(storage, kid)
    grown.is_adult = True
    storage.update_child(grown)
    assert _refused(coord.async_request_loan(kid.id, reward.id)) == "loan_children_only"


def test_one_loan_per_child():
    coord, _storage, _mod, kid, _chore, reward = _setup()
    run(coord.async_request_loan(kid.id, reward.id))
    assert _refused(coord.async_request_loan(kid.id, reward.id)) == "loan_already_asked"
    run(coord.async_approve_loan(kid.id))
    assert _refused(coord.async_request_loan(kid.id, reward.id)) == "loan_already_open"
    assert _refused(coord.async_approve_loan(kid.id)) == "loan_none_waiting"


# ── a parent's answer ────────────────────────────────────────────────────────


def test_approval_credits_the_balance_but_not_earned_points():
    coord, storage, _mod, kid, _chore, reward = _setup()
    before = _kid(storage, kid)
    earned, career, level = before.total_points_earned, before.career_score, before.level
    seasons = dict(storage._data.get("season_points", {}))
    _borrow(coord, kid, reward)
    after = _kid(storage, kid)
    assert after.points == 150
    assert (after.total_points_earned, after.career_score, after.level) == (earned, career, level)
    assert storage._data.get("season_points", {}) == seasons
    (line,) = _lines(storage, "loan_approved")
    assert line.points == 60 and line.reason == "Loan: Cinema trip"
    assert coord.loan_state(kid.id)["owed"] == 60
    assert coord.loan_requests() == []
    # The reward is claimed the ordinary way, at its ordinary price.
    claim = run(coord.async_claim_reward(reward.id, kid.id))
    run(coord.async_approve_reward(claim.id))
    assert _kid(storage, kid).points == 0
    assert storage.get_loan(kid.id)["owed"] == 60


def test_decline_removes_the_request_and_moves_nothing():
    coord, storage, _mod, kid, _chore, reward = _setup()
    run(coord.async_request_loan(kid.id, reward.id))
    run(coord.async_decline_loan(kid.id))
    assert storage.get_loan(kid.id) is None and "loans" not in storage._data
    assert _kid(storage, kid).points == 90
    assert storage.get_points_transactions() == []
    assert _refused(coord.async_decline_loan(kid.id)) == "loan_none_waiting"
    # Free to ask again.
    assert run(coord.async_request_loan(kid.id, reward.id))["status"] == "pending"


def test_forgive_writes_off_what_is_owed_and_leaves_the_balance():
    coord, storage, mod, kid, chore, reward = _setup()
    assert _refused(coord.async_forgive_loan(kid.id)) == "loan_none_open"
    _borrow(coord, kid, reward)
    _do(coord, mod, chore, kid)
    balance = _kid(storage, kid).points
    assert run(coord.async_forgive_loan(kid.id)) == 55
    assert _kid(storage, kid).points == balance
    assert coord.loan_state(kid.id) is None
    (line,) = _lines(storage, "loan_forgiven")
    assert line.points == 0 and line.reason_params == {"points": 55}
    # Nothing more is taken, and the child may borrow again.
    assert _do(coord, mod, chore, kid).loan_repaid == 0
    assert coord.child_has_open_loan(kid.id) is False


# ── paying it back ───────────────────────────────────────────────────────────


def test_half_of_every_chore_pays_the_loan_back_as_its_own_line():
    coord, storage, mod, kid, chore, reward = _setup()
    _borrow(coord, kid, reward)
    earned = _kid(storage, kid).total_points_earned
    comp = _do(coord, mod, chore, kid)
    assert (comp.points_awarded, comp.loan_repaid) == (10, 5)
    after = _kid(storage, kid)
    assert after.points == 150 + 10 - 5
    # The chore still counts in full as earned.
    assert after.total_points_earned == earned + 10
    (line,) = _lines(storage, "loan_repayment")
    assert line.points == -5 and line.reason == "Loan repayment: Tidy room"
    assert coord.loan_state(kid.id) == {
        "status": "open",
        "amount": 60,
        "owed": 55,
        "last_points": 10,
        "last_repaid": 5,
        "reward_id": reward.id,
        "reward_name": "Cinema trip",
    }


def test_the_share_is_the_familys_setting():
    coord, storage, mod, kid, chore, reward = _setup(share=30)
    _borrow(coord, kid, reward)
    assert _do(coord, mod, chore, kid).loan_repaid == 3
    storage.set_setting("loan_repay_percent", 100)
    assert _do(coord, mod, chore, kid).loan_repaid == 10
    # Out of range falls back inside 1..100.
    storage.set_setting("loan_repay_percent", 0)
    assert coord.loan_repay_percent() == 1
    storage.set_setting("loan_repay_percent", "oops")
    assert coord.loan_repay_percent() == 50


def test_the_last_repayment_takes_only_what_is_left_and_closes_the_loan():
    coord, storage, mod, kid, chore, reward = _setup(points=144, cost=150)
    _borrow(coord, kid, reward)  # borrows 6
    assert _do(coord, mod, chore, kid).loan_repaid == 5
    assert _do(coord, mod, chore, kid).loan_repaid == 1
    assert storage.get_loan(kid.id)["status"] == "repaid"
    assert coord.loan_state(kid.id) is None
    assert _do(coord, mod, chore, kid).loan_repaid == 0
    assert _kid(storage, kid).points == 150 + 30 - 6
    events = [c.args[0] for c in coord.hass.bus.async_fire.call_args_list]
    assert events.count("taskmate_loan_repaid") == 1


def test_a_chore_approved_by_a_parent_repays_too():
    coord, storage, mod, kid, chore, reward = _setup(requires_approval=True)
    _borrow(coord, kid, reward)
    comp = _do(coord, mod, chore, kid)
    assert storage.get_loan(kid.id)["owed"] == 60  # nothing until approved
    with _clock(mod, NOW):
        run(coord.async_approve_chore(comp.id))
    stored = next(c for c in storage.get_completions() if c.id == comp.id)
    assert stored.loan_repaid == 5
    assert storage.get_loan(kid.id)["owed"] == 55


def test_penalties_and_bonuses_leave_the_loan_alone():
    coord, storage, mod, kid, _chore, reward = _setup()
    _borrow(coord, kid, reward)
    with patch.object(mod.dt_util, "now", return_value=NOW):
        penalty = run(coord.async_add_penalty("Rude", 20))
        run(coord.async_apply_penalty(penalty.id, kid.id))
        run(coord.async_add_points(kid.id, 40, reason="Bonus: Kind"))
    assert storage.get_loan(kid.id)["owed"] == 60
    assert _lines(storage, "loan_repayment") == []
    assert _kid(storage, kid).points == 150 - 20 + 40


# ── taking a chore back ──────────────────────────────────────────────────────


def test_rejecting_a_chore_hands_its_repayment_back_and_restores_the_debt():
    coord, storage, mod, kid, chore, reward = _setup()
    _borrow(coord, kid, reward)
    comp = _do(coord, mod, chore, kid)
    with _clock(mod, NOW):
        run(coord.async_reject_chore(comp.id))
    assert _kid(storage, kid).points == 150
    assert storage.get_loan(kid.id)["owed"] == 60
    (line,) = _lines(storage, "loan_repayment_returned")
    assert line.points == 5
    assert "last_repaid" not in coord.loan_state(kid.id)


def test_undoing_an_approval_clears_the_stamp_and_a_new_approval_repays_again():
    coord, storage, mod, kid, chore, reward = _setup()
    _borrow(coord, kid, reward)
    comp = _do(coord, mod, chore, kid)
    with _clock(mod, NOW):
        run(coord.async_undo_chore_approval(comp.id))
    stored = next(c for c in storage.get_completions() if c.id == comp.id)
    assert (stored.approved, stored.loan_repaid) == (False, 0)
    assert storage.get_loan(kid.id)["owed"] == 60 and _kid(storage, kid).points == 150
    with _clock(mod, NOW):
        run(coord.async_approve_chore(comp.id))
    assert storage.get_loan(kid.id)["owed"] == 55 and _kid(storage, kid).points == 155


def test_reversing_the_chore_that_cleared_the_loan_reopens_it():
    coord, storage, mod, kid, chore, reward = _setup(points=145, cost=150)
    _borrow(coord, kid, reward)  # borrows 5
    comp = _do(coord, mod, chore, kid)
    assert storage.get_loan(kid.id)["status"] == "repaid"
    with _clock(mod, NOW):
        run(coord.async_reject_chore(comp.id))
    loan = storage.get_loan(kid.id)
    assert (loan["status"], loan["owed"]) == ("open", 5)
    assert _kid(storage, kid).points == 150


def test_reversing_a_chore_after_the_loan_was_forgiven_does_not_bring_the_debt_back():
    coord, storage, mod, kid, chore, reward = _setup()
    _borrow(coord, kid, reward)
    comp = _do(coord, mod, chore, kid)
    run(coord.async_forgive_loan(kid.id))
    with _clock(mod, NOW):
        run(coord.async_reject_chore(comp.id))
    loan = storage.get_loan(kid.id)
    assert (loan["status"], loan["owed"]) == ("forgiven", 0)
    # Back to where they stood before the chore.
    assert _kid(storage, kid).points == 150


def _repaid_then(coord, storage, mod, kid, chore, reward):
    """Borrow 5, a chore clears it (balance 155), then the balance drops to 100."""
    _borrow(coord, kid, reward)
    comp = _do(coord, mod, chore, kid)
    assert storage.get_loan(kid.id)["status"] == "repaid"
    k = _kid(storage, kid)
    k.points = 100
    storage.update_child(k)
    return comp


def test_reversing_an_old_repayment_while_a_new_loan_is_asked_for_mints_nothing():
    coord, storage, mod, kid, chore, reward = _setup(points=145, cost=150)
    comp = _repaid_then(coord, storage, mod, kid, chore, reward)
    with patch.object(mod.dt_util, "now", return_value=NOW):
        run(coord.async_request_loan(kid.id, reward.id))  # asks for 50
    with _clock(mod, NOW):
        run(coord.async_reject_chore(comp.id))
    # The old debt has nowhere to go back to, so the repayment stands and
    # only the chore's own points come off.
    assert _kid(storage, kid).points == 90
    loan = storage.get_loan(kid.id)
    assert (loan["status"], loan["amount"], loan["owed"]) == ("pending", 50, 0)
    assert _lines(storage, "loan_repayment_returned") == []


def test_reversing_an_old_repayment_after_a_declined_request_mints_nothing():
    coord, storage, mod, kid, chore, reward = _setup(points=145, cost=150)
    comp = _repaid_then(coord, storage, mod, kid, chore, reward)
    with patch.object(mod.dt_util, "now", return_value=NOW):
        run(coord.async_request_loan(kid.id, reward.id))
        run(coord.async_decline_loan(kid.id))
    assert storage.get_loan(kid.id) is None
    with _clock(mod, NOW):
        run(coord.async_undo_chore_approval(comp.id))
    assert _kid(storage, kid).points == 90
    assert storage.get_loan(kid.id) is None
    # The stamp is cleared, so approving it again repays nothing twice.
    stored = next(c for c in storage.get_completions() if c.id == comp.id)
    assert (stored.approved, stored.loan_repaid) == (False, 0)


def test_reversing_an_old_repayment_adds_the_debt_to_a_new_open_loan():
    coord, storage, mod, kid, chore, reward = _setup(points=145, cost=150)
    comp = _repaid_then(coord, storage, mod, kid, chore, reward)
    with patch.object(mod.dt_util, "now", return_value=NOW):
        _borrow(coord, kid, reward)  # 50 more, balance 150
    with _clock(mod, NOW):
        run(coord.async_reject_chore(comp.id))
    loan = storage.get_loan(kid.id)
    assert (loan["status"], loan["owed"]) == ("open", 55)
    assert _kid(storage, kid).points == 145


def test_reversing_an_old_repayment_reopens_a_new_loan_that_was_paid_off():
    coord, storage, mod, kid, chore, reward = _setup(points=145, cost=150)
    first = _repaid_then(coord, storage, mod, kid, chore, reward)
    k = _kid(storage, kid)
    k.points = 145
    storage.update_child(k)
    with patch.object(mod.dt_util, "now", return_value=NOW):
        _borrow(coord, kid, reward)  # 5 more, balance 150
    _do(coord, mod, chore, kid)  # clears the new loan too, balance 155
    assert storage.get_loan(kid.id)["status"] == "repaid"
    with _clock(mod, NOW):
        run(coord.async_reject_chore(first.id))
    loan = storage.get_loan(kid.id)
    assert (loan["status"], loan["owed"]) == ("open", 5)
    assert _kid(storage, kid).points == 150


def test_a_childs_undo_of_an_old_repayment_needs_the_whole_award():
    coord, storage, mod, kid, chore, reward = _setup(points=145, cost=150)
    storage.set_setting("chore_undo_seconds", 600)
    comp = _repaid_then(coord, storage, mod, kid, chore, reward)
    stored = next(c for c in storage.get_completions() if c.id == comp.id)
    assert coord._undo_points_owed(stored, storage.get_completions()) == 5
    with patch.object(mod.dt_util, "now", return_value=NOW):
        run(coord.async_request_loan(kid.id, reward.id))
    assert coord._undo_points_owed(stored, storage.get_completions()) == 10


def test_a_childs_undo_only_needs_the_points_they_kept():
    coord, storage, mod, kid, chore, reward = _setup(points=0, cost=60)
    storage.set_setting("chore_undo_seconds", 600)
    _borrow(coord, kid, reward)  # 60 on the balance, 60 owed
    claim = run(coord.async_claim_reward(reward.id, kid.id))
    run(coord.async_approve_reward(claim.id))  # balance 0
    with _clock(mod, NOW):
        comp = run(coord.async_complete_chore(chore.id, kid.id))
    assert _kid(storage, kid).points == 5  # 10 earned, 5 repaid
    stored = next(c for c in storage.get_completions() if c.id == comp.id)
    assert coord._undo_points_owed(stored, storage.get_completions()) == 5
    with _clock(mod, NOW):
        run(coord.async_undo_chore(comp.id))
    assert _kid(storage, kid).points == 0
    assert storage.get_loan(kid.id)["owed"] == 60


# ── the rest of the points system ────────────────────────────────────────────


def test_a_child_with_a_loan_cannot_gift_points():
    coord, storage, mod, kid, _chore, reward = _setup()
    with patch.object(mod.dt_util, "now", return_value=NOW):
        sibling = run(coord.async_add_child("Sibling"))
    _borrow(coord, kid, reward)
    assert _refused(coord.async_gift_points(kid.id, sibling.id, 10)) == "gift_loan_open"
    # Receiving one is fine, and so is giving once the loan is gone.
    sib = storage.get_child(sibling.id)
    sib.points = 30
    storage.update_child(sib)
    with patch.object(mod.dt_util, "now", return_value=NOW):
        run(coord.async_gift_points(sibling.id, kid.id, 10))
        run(coord.async_forgive_loan(kid.id))
        run(coord.async_gift_points(kid.id, sibling.id, 10))
    assert _kid(storage, kid).points == 150


def test_a_child_with_a_loan_cannot_buy_a_sibling_a_reward():
    coord, storage, mod, kid, _chore, reward = _setup()
    storage.set_setting("reward_gifting_enabled", True)
    with patch.object(mod.dt_util, "now", return_value=NOW):
        sibling = run(coord.async_add_child("Sibling"))
        sweets = run(coord.async_add_reward("Sweets", cost=20))
    _borrow(coord, kid, reward)
    assert _refused(coord.async_claim_reward(sweets.id, kid.id, sibling.id)) == "gift_loan_open"
    # Their own claim is untouched.
    assert run(coord.async_claim_reward(sweets.id, kid.id)).reward_id == sweets.id


def test_loan_lines_cannot_be_undone_on_their_own():
    coord, storage, mod, kid, chore, reward = _setup()
    _borrow(coord, kid, reward)
    _do(coord, mod, chore, kid)
    for key in ("loan_approved", "loan_repayment"):
        (line,) = _lines(storage, key)
        assert _refused(coord.async_undo_transaction(line.id)) == "undo_not_undoable"


def test_loan_lines_are_not_earnings():
    from custom_components.taskmate.coord_reward_extras import _NOT_EARNINGS

    assert "Loan: Cinema trip".startswith(_NOT_EARNINGS)
    assert "Loan repayment returned: Tidy room".startswith(_NOT_EARNINGS)


def test_deleting_the_child_drops_the_loan():
    coord, storage, mod, kid, _chore, reward = _setup()
    _borrow(coord, kid, reward)
    with patch.object(mod.dt_util, "now", return_value=NOW):
        run(coord.async_remove_child(kid.id))
    assert storage.get_loan(kid.id) is None and "loans" not in storage._data


# ── sensors, settings, services ──────────────────────────────────────────────


def test_children_summary_only_carries_a_loan_while_there_is_one():
    coord, storage, _mod, kid, _chore, reward = _setup()
    coord.data = {"children": storage.get_children()}

    def summary():
        common = sensor_module._compute_common(coord)
        return next(c for c in sensor_module._build_children_summary(coord, common) if c["id"] == kid.id)

    assert "loan" not in summary()
    _borrow(coord, kid, reward)
    assert summary()["loan"]["owed"] == 60
    storage.set_setting("loans_enabled", False)
    assert "loan" not in summary()


def test_rewards_and_approvals_sensors_stay_clean_while_off():
    rewards = object.__new__(sensor_module.TaskMateRewardsSensor)
    rewards.coordinator = SimpleNamespace(loan_card_settings=lambda: None)
    assert rewards._loan_settings() is None
    rewards.coordinator = SimpleNamespace(loan_card_settings=lambda: {"max": 50, "share": 50})
    assert rewards._loan_settings() == {"max": 50, "share": 50}
    # A stand-in coordinator must not leak a mock into the attributes.
    rewards.coordinator = MagicMock()
    assert rewards._loan_settings() is None
    approvals = object.__new__(sensor_module.PendingApprovalsSensor)
    approvals.coordinator = MagicMock()
    assert approvals._loan_details() == []


def test_settings_schema_accepts_and_bounds_the_keys():
    from custom_components.taskmate.websocket import _SUBKEY_SETTINGS, _UPDATE_SETTINGS_SCHEMA

    assert {"loans_enabled", "loan_max", "loan_repay_percent"} <= _SUBKEY_SETTINGS
    schema = vol.Schema(
        {k: v for k, v in _UPDATE_SETTINGS_SCHEMA.items() if getattr(k, "schema", "").startswith("loan")}
    )
    assert schema({"loans_enabled": True, "loan_max": 80, "loan_repay_percent": 25})["loan_max"] == 80
    for bad in ({"loan_max": 0}, {"loan_repay_percent": 0}, {"loan_repay_percent": 101}, {"loans_enabled": "yes"}):
        with pytest.raises(vol.Invalid):
            schema(bad)


def test_services_are_registered_behind_the_right_gates():
    hass = MagicMock()
    registered = {}
    hass.services.async_register = lambda domain, name, handler, schema=None: registered.__setitem__(name, handler)
    parent_wrapped, child_wrapped = [], []

    def parent_action(handler):
        parent_wrapped.append(handler)
        return handler

    def child_action(handler):
        child_wrapped.append(handler)
        return handler

    family_services.async_register_family_services(
        hass,
        child_action=child_action,
        parent_action=parent_action,
        get_coordinator=lambda: None,
        require_linked_child=AsyncMock(),
    )
    assert registered["request_loan"] in child_wrapped
    for name in ("approve_loan", "decline_loan", "forgive_loan"):
        assert registered[name] in parent_wrapped
    assert {"request_loan", "approve_loan", "decline_loan", "forgive_loan"} <= set(family_services.FAMILY_SERVICES)
