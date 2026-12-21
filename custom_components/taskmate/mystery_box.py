"""Mystery box rewards: a fixed cost, a random prize.

A parent turns a reward into a mystery box and lists 2 to 10 prizes, each
with a whole-number chance ("weight"). A child pays the reward's one fixed
cost and wins one prize. Nothing here ever changes a price.

The rules that keep it fair:

* **The draw happens on the server**, with the operating system's random
  source (``random.SystemRandom``), never in a browser.
* **The draw happens when the child claims**, so the box opens straight away
  and the parent approves a named prize. Points are only taken at approval,
  so a rejected claim costs nothing — which would let a child keep claiming
  until a better prize came up. To close that, the drawn prize is *held* for
  that child on the reward until a claim carrying it is approved (paid for).
  Claim again after a rejection and the same prize comes back.
* **The prize is copied onto the claim**, so approval, the owed list and
  history all show what was won even if the parent edits the box later.

This module is the pure part (checking, drawing, labelling); the claim and
approval steps live in ``coord_rewards.py``.
"""

from __future__ import annotations

import random
from typing import Any

from .errors import TaskMateError

MYSTERY_MIN_PRIZES = 2
MYSTERY_MAX_PRIZES = 10
MYSTERY_MAX_WEIGHT = 100
MYSTERY_MAX_POINTS = 10000
MYSTERY_NAME_MAX = 40
_PRIZE_ID_MAX = 40

# Rarity shown to children instead of numbers: a prize's chance compared with
# the most likely prize in the same box.
TIER_COMMON = "common"
TIER_RARE = "rare"
TIER_VERY_RARE = "very_rare"
_RARE_BELOW = 0.5
_VERY_RARE_BELOW = 0.15

_SYSTEM_RANDOM = random.SystemRandom()


def _whole(value: Any) -> int | None:
    """``value`` as a whole number, or None if it is not one (bools included)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def _new_prize_id(taken: set[str]) -> str:
    n = len(taken) + 1
    while f"p{n}" in taken:
        n += 1
    return f"p{n}"


def load_prizes(raw: Any) -> list[dict[str, Any]]:
    """Read stored prizes without ever raising.

    Anything unusable is dropped or clamped, so hand-edited or damaged
    storage loads as a smaller (possibly empty) box rather than failing the
    whole integration. A weight of 0 is kept: the prize stays listed in the
    editor but can never be drawn.
    """
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    taken: set[str] = set()
    for item in raw:
        if not isinstance(item, dict) or len(out) >= MYSTERY_MAX_PRIZES:
            continue
        name = str(item.get("name", "") or "").strip()[:MYSTERY_NAME_MAX]
        if not name:
            continue
        weight = _whole(item.get("weight"))
        points = _whole(item.get("points", 0))
        prize_id = str(item.get("id", "") or "")[:_PRIZE_ID_MAX]
        if not prize_id or prize_id in taken:
            prize_id = _new_prize_id(taken)
        taken.add(prize_id)
        out.append(
            {
                "id": prize_id,
                "name": name,
                "weight": max(0, min(MYSTERY_MAX_WEIGHT, weight or 0)),
                "points": max(0, min(MYSTERY_MAX_POINTS, points or 0)),
            }
        )
    return out


def validate_prizes(raw: Any) -> list[dict[str, Any]]:
    """Check a parent's prize list at save time; raises with the reason.

    2 to 10 prizes, each with a name, a whole-number chance from 1 to 100
    and whole-number points back from 0 (a treat somebody hands over) up.
    """
    if not isinstance(raw, list) or not MYSTERY_MIN_PRIZES <= len(raw) <= MYSTERY_MAX_PRIZES:
        raise TaskMateError("mystery_box_prizes_count", min=MYSTERY_MIN_PRIZES, max=MYSTERY_MAX_PRIZES)
    out: list[dict[str, Any]] = []
    taken: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            raise TaskMateError("mystery_box_prize_invalid", max=MYSTERY_MAX_WEIGHT, max_points=MYSTERY_MAX_POINTS)
        name = str(item.get("name", "") or "").strip()
        weight = _whole(item.get("weight"))
        points = _whole(item.get("points", 0))
        if (
            not name
            or len(name) > MYSTERY_NAME_MAX
            or weight is None
            or not 1 <= weight <= MYSTERY_MAX_WEIGHT
            or points is None
            or not 0 <= points <= MYSTERY_MAX_POINTS
        ):
            raise TaskMateError("mystery_box_prize_invalid", max=MYSTERY_MAX_WEIGHT, max_points=MYSTERY_MAX_POINTS)
        prize_id = str(item.get("id", "") or "")[:_PRIZE_ID_MAX]
        if not prize_id or prize_id in taken:
            prize_id = _new_prize_id(taken)
        taken.add(prize_id)
        out.append({"id": prize_id, "name": name, "weight": weight, "points": points})
    return out


def drawable_prizes(prizes: Any) -> list[dict[str, Any]]:
    """The prizes that can actually come out of the box (a chance above 0)."""
    return [p for p in (prizes or []) if isinstance(p, dict) and int(p.get("weight", 0) or 0) > 0]


def draw_prize(prizes: list[dict[str, Any]], rng: random.Random | None = None) -> dict[str, Any] | None:
    """Pick one prize by weight. None when nothing can be drawn."""
    pool = drawable_prizes(prizes)
    if not pool:
        return None
    chooser = rng or _SYSTEM_RANDOM
    return chooser.choices(pool, weights=[int(p["weight"]) for p in pool], k=1)[0]


def prize_tiers(prizes: list[dict[str, Any]]) -> dict[str, str]:
    """Prize id → "common" / "rare" / "very_rare", for showing odds as words."""
    pool = drawable_prizes(prizes)
    if not pool:
        return {}
    top = max(int(p["weight"]) for p in pool)
    tiers: dict[str, str] = {}
    for p in pool:
        share = int(p["weight"]) / top
        if share < _VERY_RARE_BELOW:
            tiers[p["id"]] = TIER_VERY_RARE
        elif share < _RARE_BELOW:
            tiers[p["id"]] = TIER_RARE
        else:
            tiers[p["id"]] = TIER_COMMON
    return tiers


def clean_claim_prize(raw: Any) -> dict[str, Any] | None:
    """The prize recorded on a claim, or None for an ordinary claim."""
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name", "") or "").strip()[:MYSTERY_NAME_MAX]
    if not name:
        return None
    points = _whole(raw.get("points", 0)) or 0
    return {
        "id": str(raw.get("id", "") or "")[:_PRIZE_ID_MAX],
        "name": name,
        "points": max(0, min(MYSTERY_MAX_POINTS, points)),
    }


def claim_reward_name(reward_name: str, claim: Any) -> str:
    """ "Mystery box: Ice cream" for a mystery claim, else the reward's name.

    Used wherever a claim is listed for a parent or in history, so every
    approval list, the owed list and the activity feed name the prize.
    """
    prize = getattr(claim, "prize", None)
    if not prize:
        return reward_name
    return f"{reward_name}: {prize['name']}"


def clean_id_map(raw: Any) -> dict[str, str]:
    """Stored child id → held prize id."""
    if not isinstance(raw, dict):
        return {}
    return {str(k): str(v) for k, v in raw.items() if k and v}


def clean_id_lists(raw: Any) -> dict[str, list[str]]:
    """Stored child id → prize ids already won this round."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, list[str]] = {}
    for child_id, ids in raw.items():
        if child_id and isinstance(ids, list) and ids:
            out[str(child_id)] = list(dict.fromkeys(str(i) for i in ids if i))[:MYSTERY_MAX_PRIZES]
    return out
