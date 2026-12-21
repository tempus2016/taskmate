"""Give jar: children give points to a cause, the family matches, a parent marks it donated."""

from __future__ import annotations

import datetime as dt
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from .test_completion_eligibility import _make_system, _now, run

NOW = "custom_components.taskmate.coord_give_jar.dt_util.now"


def _setup(points=120, *, enabled=True, match=None):
    coord, storage, mod = _make_system()
    coord.notifications = AsyncMock()
    coord.hass.bus = MagicMock()
    with patch.object(mod.dt_util, "now", return_value=_now()):
        a = run(coord.async_add_child("Mia"))
        b = run(coord.async_add_child("Noah"))
    for kid in (a, b):
        kid = storage.get_child(kid.id)
        kid.points = points
        storage.update_child(kid)
    if enabled:
        storage.set_setting("give_jar_enabled", True)
    if match is not None:
        storage.set_setting("give_jar_match_percent", match)
    return coord, storage, a, b


def _cause(coord, name="Dog shelter", **over):
    with patch(NOW, return_value=_now()):
        return run(coord.async_save_give_cause(name=name, **over))


def _give(coord, child, cause, points, when=None):
    with patch(NOW, return_value=when or _now()):
        return run(coord.async_give_points(child.id, cause["id"], points))


def _txn(storage, child):
    return next(t for t in storage.get_points_transactions() if t.child_id == child.id and t.reason_key == "give_jar")


class TestOffByDefault:
    def test_an_untouched_install_stores_and_publishes_nothing(self):
        coord, storage, _a, _b = _setup(enabled=False)
        assert coord.give_jar_enabled() is False
        assert coord.give_jar_state() is None
        assert coord.give_jar_admin_state() == {"causes": [], "donations": [], "lifetime": 0}
        assert "give_jar" not in storage.data

    def test_giving_is_refused_while_off_and_names_the_reason(self):
        coord, storage, a, _b = _setup(enabled=False)
        cause = _cause(coord)
        with pytest.raises(ValueError, match="switched off"):
            _give(coord, a, cause, 10)
        assert storage.get_child(a.id).points == 120
        assert storage.get_points_transactions() == []

    def test_old_data_without_the_section_loads_as_empty(self):
        coord, storage, _a, _b = _setup()
        storage.data.pop("give_jar", None)
        assert coord.give_jar_state() == {"causes": []}
        assert coord.get_give_cause("nope") is None


class TestGiving:
    def test_points_leave_the_balance_and_reach_the_cause(self):
        coord, storage, a, _b = _setup()
        cause = _cause(coord)
        assert _give(coord, a, cause, 20) == {"points": 20, "matched": 0}
        child = storage.get_child(a.id)
        assert child.points == 100
        txn = _txn(storage, a)
        assert (txn.points, txn.reason, txn.link_id) == (-20, "Give jar: Dog shelter", cause["id"])
        assert txn.reason_params == {"name": "Dog shelter"}
        state = coord.give_jar_state()
        assert state == {
            "causes": [
                {"id": cause["id"], "name": "Dog shelter", "icon": "mdi:hand-heart", "total": 20, "by": {a.id: 20}}
            ],
            "given": 20,
        }

    def test_giving_earns_nothing(self):
        coord, storage, a, _b = _setup()
        before = storage.get_child(a.id)
        earned, career = before.total_points_earned, before.career_score
        _give(coord, a, _cause(coord), 30)
        after = storage.get_child(a.id)
        assert (after.total_points_earned, after.career_score) == (earned, career)
        assert after.total_penalties_received == 0

    def test_the_match_goes_to_the_cause_and_never_touches_the_child(self):
        coord, storage, a, b = _setup(match=50)
        cause = _cause(coord)
        assert _give(coord, a, cause, 20) == {"points": 20, "matched": 10}
        assert storage.get_child(a.id).points == 100
        assert storage.get_child(b.id).points == 120
        # One row in the log, for what the child gave: no row for the match.
        rows = storage.get_points_transactions()
        assert [(t.child_id, t.points) for t in rows] == [(a.id, -20)]
        assert rows[0].reason_params == {"name": "Dog shelter", "matched": 10}
        state = coord.give_jar_state()
        assert state["match"] == 50
        assert state["given"] == 30
        assert state["causes"][0]["total"] == 30
        assert state["causes"][0]["matched"] == 10

    @pytest.mark.parametrize(
        ("pct", "points", "matched"), [(0, 20, 0), (50, 5, 2), (100, 7, 7), (200, 9, 18), (33, 2, 0)]
    )
    def test_the_match_is_one_fixed_rate_rounded_down(self, pct, points, matched):
        coord, _s, a, _b = _setup(match=pct)
        assert _give(coord, a, _cause(coord), points)["matched"] == matched

    @pytest.mark.parametrize(("stored", "used"), [(250, 200), (-5, 0), ("75", 75), ("junk", 0), (None, 0)])
    def test_the_match_rate_is_held_between_0_and_200(self, stored, used):
        coord, storage, _a, _b = _setup()
        storage.set_setting("give_jar_match_percent", stored)
        assert coord.give_jar_match_percent() == used

    def test_not_enough_points_is_refused_with_the_real_numbers(self):
        coord, storage, a, _b = _setup(points=15)
        with pytest.raises(ValueError, match="Mia has 15 to give, not 20"):
            _give(coord, a, _cause(coord), 20)
        assert storage.get_child(a.id).points == 15

    def test_an_unknown_cause_or_child_is_refused(self):
        coord, _s, a, _b = _setup()
        cause = _cause(coord)
        with pytest.raises(ValueError, match="cause was not found"):
            _give(coord, a, {"id": "nope"}, 5)
        with patch(NOW, return_value=_now()), pytest.raises(ValueError, match="not found"):
            run(coord.async_give_points("ghost", cause["id"], 5))

    @pytest.mark.parametrize(("points", "message"), [(0, "at least 1"), (-3, "at least 1"), (10001, "at most 10000")])
    def test_the_amount_must_be_sensible(self, points, message):
        coord, _s, a, _b = _setup(points=50000)
        with pytest.raises(ValueError, match=message):
            _give(coord, a, _cause(coord), points)

    def test_points_promised_to_a_pending_reward_cannot_be_given(self):
        coord, storage, a, _b = _setup(points=100)
        with patch.object(coord, "_pet_shop_spendable", return_value=30):
            with pytest.raises(ValueError, match="Mia has 30 to give"):
                _give(coord, a, _cause(coord), 40)
        assert storage.get_child(a.id).points == 100

    def test_a_gift_fires_an_event(self):
        coord, _s, a, _b = _setup(match=100)
        cause = _cause(coord)
        _give(coord, a, cause, 5)
        name, data = coord.hass.bus.async_fire.call_args.args
        assert name == "taskmate_points_given"
        assert (data["child_id"], data["cause_id"], data["cause_name"]) == (a.id, cause["id"], "Dog shelter")
        assert (data["points"], data["matched"]) == (5, 5)


class TestNotSpending:
    def test_a_gift_is_not_counted_as_spent(self):
        coord, _s, a, _b = _setup()
        _give(coord, a, _cause(coord), 50)
        assert coord._spent_in_period(a.id) == 0
        report = coord.economy_report()
        assert sum(week["spent"] for week in report["weeks"]) == 0
        assert sum(week["earned"] for week in report["weeks"]) == 0

    def test_the_spending_cap_does_not_stop_a_gift(self):
        coord, storage, a, _b = _setup()
        storage.set_setting("spend_cap_enabled", True)
        storage.set_setting("spend_cap_amount", "5")
        _give(coord, a, _cause(coord), 50)
        assert storage.get_child(a.id).points == 70

    def test_interest_is_paid_on_what_is_left(self):
        coord, storage, a, _b = _setup(points=100)
        _give(coord, a, _cause(coord), 40)
        storage.set_setting("interest_enabled", True)
        storage.set_setting("interest_percent", "10")
        monday = dt.datetime(2026, 12, 21, 9, 0, tzinfo=dt.timezone.utc)
        coord.badges = None
        with patch("custom_components.taskmate.coord_points.dt_util.now", return_value=monday):
            run(coord._async_apply_interest())
        assert storage.get_child(a.id).points == 66


class TestCauses:
    def test_add_rename_and_target(self):
        coord, _s, _a, _b = _setup()
        cause = _cause(coord, icon="🐶", target=300)
        assert coord.give_jar_state()["causes"][0] == {
            "id": cause["id"],
            "name": "Dog shelter",
            "icon": "🐶",
            "total": 0,
            "target": 300,
        }
        with patch(NOW, return_value=_now()):
            run(coord.async_save_give_cause(cause["id"], name="Cat shelter", icon="mdi:cat"))
        row = coord.give_jar_state()["causes"][0]
        assert (row["name"], row["icon"]) == ("Cat shelter", "mdi:cat")
        assert "target" not in row

    def test_a_cause_needs_a_name_and_there_is_a_limit(self):
        coord, _s, _a, _b = _setup()
        with pytest.raises(ValueError, match="name"):
            _cause(coord, name="   ")
        for i in range(12):
            _cause(coord, name=f"Cause {i}")
        with pytest.raises(ValueError, match="at most 12"):
            _cause(coord, name="One too many")
        with patch(NOW, return_value=_now()), pytest.raises(ValueError, match="not found"):
            run(coord.async_save_give_cause("nope", name="x"))

    def test_a_cause_holding_points_cannot_be_removed(self):
        coord, _s, a, _b = _setup()
        cause = _cause(coord)
        _give(coord, a, cause, 10)
        with pytest.raises(ValueError, match="Mark it as donated first"):
            run(coord.async_remove_give_cause(cause["id"]))
        with patch(NOW, return_value=_now()):
            run(coord.async_mark_cause_donated(cause["id"]))
        run(coord.async_remove_give_cause(cause["id"]))
        assert coord.give_jar_state()["causes"] == []
        with pytest.raises(ValueError, match="not found"):
            run(coord.async_remove_give_cause(cause["id"]))


class TestMarkAsDonated:
    def test_it_resets_the_total_and_logs_the_donation(self):
        coord, storage, a, b = _setup(match=50)
        cause = _cause(coord)
        _give(coord, a, cause, 20)
        _give(coord, b, cause, 40)
        with patch(NOW, return_value=_now()):
            entry = run(coord.async_mark_cause_donated(cause["id"]))
        assert (entry["points"], entry["matched"], entry["name"]) == (60, 30, "Dog shelter")
        admin = coord.give_jar_admin_state()
        assert admin["causes"][0]["total"] == 0
        assert admin["causes"][0]["by"] == {}
        assert [d["id"] for d in admin["donations"]] == [entry["id"]]
        # What the family has given over time is not reset.
        assert admin["lifetime"] == 90
        assert coord.give_jar_state()["given"] == 90
        # The children's balances are not touched by it.
        assert (storage.get_child(a.id).points, storage.get_child(b.id).points) == (100, 80)
        name, data = coord.hass.bus.async_fire.call_args.args
        assert name == "taskmate_give_jar_donated"
        assert data["total"] == 90

    def test_an_empty_cause_has_nothing_to_donate(self):
        coord, _s, _a, _b = _setup()
        cause = _cause(coord)
        with patch(NOW, return_value=_now()), pytest.raises(ValueError, match="no points to donate"):
            run(coord.async_mark_cause_donated(cause["id"]))
        with patch(NOW, return_value=_now()), pytest.raises(ValueError, match="not found"):
            run(coord.async_mark_cause_donated("nope"))

    def test_the_log_keeps_the_latest_fifty_newest_first(self):
        coord, _s, a, _b = _setup(points=1000)
        cause = _cause(coord)
        for _ in range(52):
            _give(coord, a, cause, 1)
            with patch(NOW, return_value=_now()):
                last = run(coord.async_mark_cause_donated(cause["id"]))
        donations = coord.give_jar_admin_state()["donations"]
        assert len(donations) == 50
        assert donations[0]["id"] == last["id"]


class TestUndo:
    def test_a_parent_can_undo_a_gift_that_is_not_donated_yet(self):
        coord, storage, a, b = _setup(match=50)
        cause = _cause(coord)
        _give(coord, a, cause, 20)
        _give(coord, b, cause, 10)
        run(coord.async_undo_transaction(_txn(storage, a).id))
        assert storage.get_child(a.id).points == 120
        assert [t.child_id for t in storage.get_points_transactions()] == [b.id]
        admin = coord.give_jar_admin_state()
        assert admin["causes"][0]["by"] == {b.id: 10}
        assert (admin["causes"][0]["matched"], admin["causes"][0]["total"], admin["lifetime"]) == (5, 15, 15)
        # Undo hands back what was given, not a bonus: nothing counts as earned.
        assert storage.get_child(a.id).total_points_earned == 0

    def test_a_donated_gift_cannot_be_undone(self):
        coord, storage, a, _b = _setup()
        cause = _cause(coord)
        _give(coord, a, cause, 20, when=_now())
        with patch(NOW, return_value=_now() + dt.timedelta(hours=1)):
            run(coord.async_mark_cause_donated(cause["id"]))
        # A later gift to the same cause must not make the donated one undoable.
        _give(coord, a, cause, 20, when=_now() + dt.timedelta(hours=2))
        first, second = sorted(
            (t for t in storage.get_points_transactions() if t.reason_key == "give_jar"), key=lambda t: t.created_at
        )
        with pytest.raises(ValueError, match="already been donated"):
            run(coord.async_undo_transaction(first.id))
        assert storage.get_child(a.id).points == 80
        run(coord.async_undo_transaction(second.id))
        assert storage.get_child(a.id).points == 100
        assert coord.give_jar_admin_state()["causes"][0]["total"] == 0

    def test_a_gift_to_a_removed_cause_cannot_be_undone(self):
        coord, storage, a, _b = _setup()
        cause = _cause(coord)
        _give(coord, a, cause, 20)
        with patch(NOW, return_value=_now() + dt.timedelta(hours=1)):
            run(coord.async_mark_cause_donated(cause["id"]))
        run(coord.async_remove_give_cause(cause["id"]))
        with pytest.raises(ValueError, match="already been donated"):
            run(coord.async_undo_transaction(_txn(storage, a).id))
        assert storage.get_child(a.id).points == 100


class TestDeletedChild:
    def test_what_a_deleted_child_gave_stays_in_the_total(self):
        coord, storage, a, b = _setup()
        cause = _cause(coord)
        _give(coord, a, cause, 20)
        _give(coord, b, cause, 5)
        run(coord.async_remove_child(a.id))
        assert coord.get_child(a.id) is None
        row = coord.give_jar_state()["causes"][0]
        assert row["total"] == 25
        # Only children who still exist are named on the card.
        assert row["by"] == {b.id: 5}
        assert coord.give_jar_admin_state()["causes"][0]["given"] == 25


class TestService:
    def _register(self):
        from custom_components.taskmate.family_services import async_register_family_services

        hass = MagicMock()
        registered = {}
        hass.services.async_register = lambda d, name, handler, schema=None: registered.setdefault(
            name, (handler, schema)
        )
        coord = MagicMock()
        coord.async_give_points = AsyncMock()
        gate = AsyncMock()
        async_register_family_services(
            hass,
            child_action=lambda h: h,
            parent_action=lambda h: h,
            get_coordinator=lambda: coord,
            require_linked_child=gate,
        )
        return registered, coord, gate

    def test_give_points_goes_through_the_linked_child_gate(self):
        registered, coord, gate = self._register()
        handler, schema = registered["give_points"]
        run(handler(MagicMock(data={"child_id": "mia", "cause_id": "c1", "points": 20})))
        assert gate.await_args.args[3] == "mia"
        coord.async_give_points.assert_awaited_once_with("mia", "c1", 20)
        assert schema({"child_id": "mia", "cause_id": "c1", "points": "20"})["points"] == 20
        for bad in (0, 10001):
            with pytest.raises(Exception):  # noqa: B017, PT011 - voluptuous range error
                schema({"child_id": "mia", "cause_id": "c1", "points": bad})

    def test_a_refused_gate_gives_nothing(self):
        registered, coord, gate = self._register()
        gate.side_effect = PermissionError("nope")
        handler, _schema = registered["give_points"]
        with pytest.raises(PermissionError):
            run(handler(MagicMock(data={"child_id": "mia", "cause_id": "c1", "points": 20})))
        coord.async_give_points.assert_not_awaited()

    def test_the_service_is_unregistered_with_the_rest(self):
        from custom_components.taskmate.family_services import FAMILY_SERVICES

        assert "give_points" in FAMILY_SERVICES


class TestSettingsAndCommands:
    def test_the_settings_are_accepted_and_range_checked(self):
        from custom_components.taskmate import websocket as ws

        source = open(ws.__file__, encoding="utf-8").read()
        assert '"give_jar_enabled",' in source
        assert 'vol.Optional("give_jar_match_percent"): vol.All(vol.Coerce(int), vol.Range(min=0, max=200))' in source

    def test_the_panel_commands_are_admin_only(self):
        import inspect

        from custom_components.taskmate import websocket_give_jar as mod

        assert len(mod.GIVE_JAR_COMMANDS) == 3
        source = inspect.getsource(mod)
        assert source.count("@_admin_only") == 3
