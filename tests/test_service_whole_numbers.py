"""Points and stakes in the newer services take whole numbers only.

``vol.Coerce(int)`` turned ``1.5`` and ``true`` into 1, so an automation with
a typo moved points it never meant to. Whole numbers still arrive as YAML
integers, as floats like ``5.0`` and as strings like ``"5"`` (templates).
"""

from __future__ import annotations

import pytest
import voluptuous as vol

from custom_components.taskmate.family_services import whole_number

from .test_sibling_duels import TestServices as _DuelServices
from .test_wishlist import _registered

GOOD = [(5, 5), (0, 0), (5.0, 5), ("5", 5), (" 7 ", 7), ("5.0", 5)]
BAD = [1.5, True, False, "1.5", "five", "", None, [], float("nan"), float("inf")]


@pytest.mark.parametrize(("value", "expected"), GOOD)
def test_whole_numbers_are_taken(value, expected):
    result = whole_number(value)
    assert result == expected and type(result) is int


@pytest.mark.parametrize("value", BAD)
def test_anything_else_is_refused(value):
    with pytest.raises(vol.Invalid):
        whole_number(value)


def _validators(schema):
    return {str(k): v for k, v in schema.schema.items()}


@pytest.mark.parametrize(("service", "field"), [("start_duel", "stake"), ("give_points", "points")])
def test_family_services_refuse_fractions_and_booleans(service, field):
    registered, _coord, _gate = _DuelServices()._register()
    check = _validators(registered[service][1])[field]
    assert check(5) == 5 and check("5") == 5
    for bad in (1.5, True, "2.5"):
        with pytest.raises(vol.Invalid):
            check(bad)


@pytest.mark.parametrize("field", ["match_percent", "match_points"])
def test_the_savings_match_refuses_fractions_and_booleans(monkeypatch, field):
    registered, *_ = _registered(monkeypatch)
    schema = vol.Schema(registered["set_wish_match"][1])
    good = {"wish_id": "w1", "match_percent": 80, "match_points": 100}
    assert schema({**good, field: "50"})[field] == 50
    for bad in (1.5, True):
        with pytest.raises(vol.Invalid):
            schema({**good, field: bad})
