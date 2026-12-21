"""Chore load balancer: the Suggestions part of the Fairness report.

The week ahead in estimated minutes, measured against a fair share weighted
by each child's stage, with up to three single-chore moves that narrow the
gap. Worked out only when asked for, and never written by the report itself.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from custom_components.taskmate.coord_reports import (
    LOAD_GAP_FLAG,
    LOAD_MAX_SUGGESTIONS,
    LOAD_WINDOW_DAYS,
)
from custom_components.taskmate.models import Child, Chore, ChoreTime

from .test_coordinator_logic import _make_coord


def _kids(**stages):
    return [
        Child(name="Mia", id="a", age_group=stages.get("a", "")),
        Child(name="Leo", id="b", age_group=stages.get("b", "")),
    ]


def _chore(cid, minutes, assigned, **kw):
    """A chore that comes up every day, done by everyone it is assigned to."""
    return Chore(name=kw.pop("name", cid), id=cid, estimated_minutes=minutes, assigned_to=list(assigned), **kw)


def _coord(chores=(), children=None, assignments=None):
    children = _kids() if children is None else children
    coord = _make_coord(children=list(children))
    coord.storage.get_chores = MagicMock(return_value=list(chores))
    coord.storage.get_children = MagicMock(return_value=list(children))
    coord.storage.get_completions = MagicMock(return_value=[])
    coord._compute_daily_assignments = MagicMock(return_value=dict(assignments or {}))
    return coord


def _row(load, child_id):
    return next(r for r in load["children"] if r["id"] == child_id)


# Mia has 25 minutes a day, Leo 10: moving the 5-minute job narrows the gap,
# moving the 20-minute one would only swap who is overloaded.
LOPSIDED = [
    _chore("stairs", 20, ["a"], name="Hoover the stairs"),
    _chore("plants", 5, ["a"], name="Water the plants"),
    _chore("table", 10, ["b"], name="Lay the table"),
]


class TestOnlyWhenAsked:
    def test_report_is_unchanged_without_the_flag(self):
        report = _coord(LOPSIDED).fairness_report()
        assert "load" not in report

    def test_flag_adds_the_week_ahead(self):
        report = _coord(LOPSIDED).fairness_report(suggestions=True)
        assert report["load"]["days"] == LOAD_WINDOW_DAYS
        assert report["load"]["threshold"] == LOAD_GAP_FLAG

    def test_nothing_is_written(self):
        coord = _coord(LOPSIDED)
        coord.load_balance()
        coord.storage.update_chore.assert_not_called()
        coord.storage.async_save.assert_not_called()
        assert LOPSIDED[1].assigned_to == ["a"]


class TestMinutes:
    def test_daily_chore_counts_every_day(self):
        load = _coord([_chore("c", 10, ["a"])]).load_balance()
        assert _row(load, "a")["minutes"] == 10 * LOAD_WINDOW_DAYS
        assert _row(load, "b")["minutes"] == 0
        assert load["total_minutes"] == 70

    def test_chores_without_an_estimate_do_not_count(self):
        load = _coord([_chore("c", 0, ["a"])]).load_balance()
        assert load["total_minutes"] == 0
        assert load["flagged"] is False
        assert load["suggestions"] == []

    def test_disabled_chores_do_not_count(self):
        load = _coord([_chore("c", 10, ["a"], enabled=False)]).load_balance()
        assert load["total_minutes"] == 0

    def test_chore_for_everyone_is_each_childs_in_full(self):
        load = _coord([_chore("c", 10, [])]).load_balance()
        assert _row(load, "a")["minutes"] == 70
        assert _row(load, "b")["minutes"] == 70

    def test_first_come_chore_is_shared_across_its_pool(self):
        load = _coord([_chore("c", 10, ["a", "b"], assignment_mode="first_come")]).load_balance()
        assert _row(load, "a")["minutes"] == 35
        assert _row(load, "b")["minutes"] == 35

    def test_rotating_chore_goes_to_the_days_pick(self):
        chore = _chore("c", 10, ["a", "b"], assignment_mode="alternating")
        load = _coord([chore], assignments={"c": "b"}).load_balance()
        assert _row(load, "b")["minutes"] == 70
        assert _row(load, "a")["minutes"] == 0

    def test_unassigned_chore_is_nobodys(self):
        load = _coord([_chore("c", 10, [], assignment_mode="unassigned")]).load_balance()
        assert load["total_minutes"] == 0

    def test_chore_done_twice_a_day_counts_twice(self):
        chore = _chore("c", 10, ["a"])
        chore.times = [ChoreTime(id="am"), ChoreTime(id="pm")]
        assert _row(_coord([chore]).load_balance(), "a")["minutes"] == 140

    def test_weekday_chore_counts_only_its_days(self):
        chore = _chore("c", 30, ["a"], due_days=["monday", "thursday"])
        assert _row(_coord([chore]).load_balance(), "a")["minutes"] == 60


class TestFairShare:
    def test_even_split_without_stages(self):
        load = _coord(LOPSIDED).load_balance()
        assert load["weighted"] is False
        assert _row(load, "a")["fair_minutes"] == _row(load, "b")["fair_minutes"]

    def test_younger_stage_is_given_a_smaller_share(self):
        chores = [_chore("x", 10, ["a"]), _chore("y", 10, ["b"])]
        load = _coord(chores, children=_kids(a="13_plus", b="3_5")).load_balance()
        assert load["weighted"] is True
        # 140 minutes split 1.0 : 0.4
        assert _row(load, "a")["fair_minutes"] == 100
        assert _row(load, "b")["fair_minutes"] == 40
        assert _row(load, "a")["status"] == "under"
        assert _row(load, "b")["status"] == "over"

    def test_load_matching_the_stages_is_balanced(self):
        chores = [_chore("x", 10, ["a"]), _chore("y", 4, ["b"])]
        load = _coord(chores, children=_kids(a="13_plus", b="3_5")).load_balance()
        assert load["gap"] == 0
        assert load["flagged"] is False

    def test_gap_is_percent_off_the_childs_own_share(self):
        load = _coord(LOPSIDED).load_balance()
        # 175 v 70 minutes, fair 122.5 each
        assert _row(load, "a")["gap"] == 43
        assert _row(load, "b")["gap"] == -43
        assert load["gap"] == 43
        assert load["flagged"] is True

    def test_gap_inside_the_threshold_is_not_flagged(self):
        chores = [_chore("x", 11, ["a"]), _chore("y", 9, ["b"])]
        load = _coord(chores).load_balance()
        assert load["gap"] == 10
        assert load["flagged"] is False
        assert load["suggestions"] == []
        assert {r["status"] for r in load["children"]} == {"balanced"}

    def test_archived_guest_is_left_out(self):
        guest = Child(name="Cousin", id="g", is_guest=True, availability_entity="__guest_archived__")
        load = _coord(LOPSIDED, children=[*_kids(), guest]).load_balance()
        assert {r["id"] for r in load["children"]} == {"a", "b"}

    def test_one_child_has_nothing_to_balance(self):
        load = _coord([_chore("c", 10, ["a"])], children=[Child(name="Mia", id="a")]).load_balance()
        assert load["flagged"] is False
        assert load["suggestions"] == []

    def test_no_children_does_not_divide_by_zero(self):
        load = _coord(LOPSIDED, children=[]).load_balance()
        assert load["children"] == []
        assert load["gap"] == 0


class TestSuggestions:
    def test_suggests_the_move_that_narrows_the_gap(self):
        load = _coord(LOPSIDED).load_balance()
        assert len(load["suggestions"]) == 1
        move = load["suggestions"][0]
        assert move["chore_id"] == "plants"
        assert (move["from_id"], move["to_id"]) == ("a", "b")
        assert (move["from_name"], move["to_name"]) == ("Mia", "Leo")
        assert move["minutes"] == 5
        assert move["occurrences"] == 7
        assert move["gap_before"] == 43
        assert move["gap_after"] == 14
        assert move["assigned_to"] == ["b"]

    def test_move_keeps_the_chores_other_children(self):
        kids = [*_kids(), Child(name="Kit", id="c")]
        chores = [_chore("both", 10, ["a", "b"]), _chore("extra", 10, ["a"]), _chore("small", 5, ["c"])]
        moves = {m["chore_id"]: m for m in _coord(chores, children=kids).load_balance()["suggestions"]}
        assert (moves["both"]["from_id"], moves["both"]["to_id"]) == ("a", "c")
        assert moves["both"]["assigned_to"] == ["c", "b"]

    def test_at_most_three_and_best_first(self):
        chores = [_chore(f"c{n}", 5, ["a"]) for n in range(6)] + [_chore("z", 5, ["b"])]
        moves = _coord(chores).load_balance()["suggestions"]
        assert len(moves) == LOAD_MAX_SUGGESTIONS
        assert len({m["chore_id"] for m in moves}) == LOAD_MAX_SUGGESTIONS
        assert [m["gap_after"] for m in moves] == sorted(m["gap_after"] for m in moves)

    def test_never_a_chore_marked_later_for_the_target(self):
        kids = _kids()
        kids[1].chore_stage = {"plants": "later"}
        assert _coord(LOPSIDED, children=kids).load_balance()["suggestions"] == []

    def test_practising_still_counts_as_able(self):
        kids = _kids()
        kids[1].chore_stage = {"plants": "practising"}
        assert _coord(LOPSIDED, children=kids).load_balance()["suggestions"][0]["chore_id"] == "plants"

    def test_rotating_and_shared_chores_are_never_suggested(self):
        chores = [
            _chore("rota", 5, ["a", "b"], assignment_mode="alternating"),
            _chore("pool", 5, ["a"], assignment_mode="first_come"),
            _chore("stairs", 20, ["a"]),
            _chore("table", 10, ["b"]),
        ]
        load = _coord(chores, assignments={"rota": "a"}).load_balance()
        assert load["flagged"] is True
        assert load["suggestions"] == []

    def test_chore_for_everyone_is_never_suggested(self):
        kids = [*_kids(), Child(name="Kit", id="c")]
        chores = [_chore("all", 5, []), _chore("stairs", 40, ["a"])]
        moves = _coord(chores, children=kids).load_balance()["suggestions"]
        assert "all" not in {m["chore_id"] for m in moves}

    def test_teamwork_chore_is_never_suggested(self):
        chores = [_chore("stairs", 20, ["a"]), _chore("plants", 5, ["a"], team_size=2), _chore("table", 10, ["b"])]
        assert _coord(chores).load_balance()["suggestions"] == []

    def test_only_moves_from_over_to_under(self):
        for move in _coord(LOPSIDED).load_balance()["suggestions"]:
            assert move["gap_after"] < move["gap_before"]
