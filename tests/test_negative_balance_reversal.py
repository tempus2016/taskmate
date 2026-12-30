"""Taking points back never wipes out a debt, and a penalty never adds points."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from .test_completion_eligibility import run
from .test_family_care import _family


def _setup(points, allow="true", **chore_fields):
    coord, storage, _mod, kid, chore = _family(**chore_fields)
    coord._celebrate = AsyncMock()
    coord.badges = None
    storage.set_setting("allow_negative_balance", allow)
    child = storage.get_child(kid.id)
    child.points = points
    storage.update_child(child)
    return coord, storage, kid, chore


def _points(storage, kid):
    return storage.get_child(kid.id).points


def _last(storage):
    return storage.get_points_transactions()[-1]


@pytest.mark.parametrize("allow", ["true", "false"])
def test_undoing_a_penalty_keeps_the_rest_of_the_debt(allow):
    coord, storage, kid, _ = _setup(-30)
    run(coord.async_remove_points(kid.id, 10, reason="Penalty: Shouting"))
    assert _points(storage, kid) == -40
    storage.set_setting("allow_negative_balance", allow)
    run(coord.async_undo_transaction(_last(storage).id))
    assert _points(storage, kid) == -30


@pytest.mark.parametrize("allow", ["true", "false"])
def test_undoing_a_bonus_puts_a_child_in_debt_back_where_they_were(allow):
    coord, storage, kid, _ = _setup(-30, allow)
    run(coord.async_add_points(kid.id, 10, reason="Bonus: Kind"))
    run(coord.async_undo_transaction(_last(storage).id))
    assert _points(storage, kid) == -30


@pytest.mark.parametrize("allow", ["true", "false"])
def test_undoing_an_approval_puts_a_child_in_debt_back_where_they_were(allow):
    coord, storage, kid, chore = _setup(-30, allow, requires_approval=False)
    comp = run(coord.async_complete_chore(chore.id, kid.id))
    assert _points(storage, kid) > -30
    run(coord.async_reject_chore(comp.id))
    assert _points(storage, kid) == -30


@pytest.mark.parametrize(("allow", "left"), [("false", 0), ("true", -6)])
def test_undoing_a_spent_bonus_follows_the_setting(allow, left):
    coord, storage, kid, _ = _setup(0, allow)
    run(coord.async_add_points(kid.id, 10, reason="Bonus: Kind"))
    bonus = _last(storage)
    child = storage.get_child(kid.id)
    child.points = 4
    storage.update_child(child)
    run(coord.async_undo_transaction(bonus.id))
    assert _points(storage, kid) == left


def test_a_penalty_leaves_an_old_debt_alone_once_the_setting_is_off():
    coord, storage, kid, _ = _setup(-30, "false")
    run(coord.async_remove_points(kid.id, 10, reason="Penalty: Shouting"))
    child = storage.get_child(kid.id)
    assert (child.points, child.total_penalties_received) == (-30, 0)
    assert _last(storage).points == 0
