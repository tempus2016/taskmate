"""``taskmate.*`` services for help requests, moods, sick days, weekly goals, raffles, duels, pets and the family goal.

The pet shop's two child services (``buy_pet_item``, ``equip_pet_item``) sit
behind the same linked-child gate: a child buys and dresses only their own pet.
So does ``show_pet``: a child picks which of their own pets the cards show.

Kept out of ``__init__.py`` like the wishlist and inspection services. A child
may ask for help, save screen time in their jar, log a mood, set their own weekly goal and buy raffle
tickets and give points to a cause for themselves (through the same linked-child gate as completing a
chore); answering help, sick days and running raffles are parent actions.

Sibling duels: a child starts, accepts or declines their own duel (``child_id``
is the child acting, behind the linked-child gate); approving and cancelling
one are parent actions.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv

from . import authz
from .const import DOMAIN
from .coord_appeals import APPEAL_KINDS, APPEAL_MESSAGE_MAX, APPEAL_NOTE_MAX
from .coord_boosts import BOOST_MAX_MINUTES, BOOST_MAX_MULTIPLIER, BOOST_MIN_MULTIPLIER, BOOST_NAME_MAX
from .coord_duels import DUEL_LENGTHS, DUEL_STAKE_MAX
from .coord_give_jar import GIVE_POINTS_MAX
from .coord_goals import WEEKLY_GOAL_MAX
from .coord_pets import PET_FAMILY_LIMIT, PET_NAME_MAX, PET_SPECIES
from .coord_screen_time import SCREEN_TIME_MAX_MINUTES
from .coord_sibling_checks import SIBLING_CHECK_VERDICTS
from .coord_wellbeing import HELP_MESSAGE_MAX, MOODS
from .models import PRAISE_NOTE_MAX

_LOGGER = logging.getLogger(__name__)


def whole_number(value) -> int:
    """A whole number of points: ``5``, ``5.0`` or ``"5"``; never ``1.5`` or ``true``.

    ``vol.Coerce(int)`` would quietly turn ``1.5`` into 1 and ``true`` into 1,
    so an automation with a typo would move points it never meant to.
    """
    if isinstance(value, bool):
        raise vol.Invalid("expected a whole number")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        value = value.strip()
        try:
            return int(value)
        except ValueError:
            pass
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise vol.Invalid("expected a whole number") from None
    if not number.is_integer():
        raise vol.Invalid("expected a whole number")
    return int(number)


SERVICE_REQUEST_HELP = "request_help"
SERVICE_ANSWER_HELP = "answer_help"
SERVICE_LOG_MOOD = "log_mood"
SERVICE_SET_SICK_DAY = "set_sick_day"
SERVICE_SET_AWAY_DAY = "set_away_day"
SERVICE_SET_WEEKLY_GOAL = "set_weekly_goal"
SERVICE_BUY_RAFFLE_TICKETS = "buy_raffle_tickets"
SERVICE_DRAW_RAFFLE = "draw_raffle"
SERVICE_GIVE_POINTS = "give_points"
SERVICE_ADOPT_PET = "adopt_pet"
SERVICE_BUY_PET_ITEM = "buy_pet_item"
SERVICE_EQUIP_PET_ITEM = "equip_pet_item"
SERVICE_SHOW_PET = "show_pet"
SERVICE_MARK_REWARD_DELIVERED = "mark_reward_delivered"
SERVICE_START_BOOST = "start_boost"
SERVICE_APPEAL = "appeal"
SERVICE_DECIDE_APPEAL = "decide_appeal"
SERVICE_END_BOOST = "end_boost"
SERVICE_ADJUST_SCREEN_TIME = "adjust_screen_time"
SERVICE_SAVE_SCREEN_TIME = "save_screen_time"
SERVICE_RATE_REWARD = "rate_reward"
SERVICE_SIBLING_CHECK = "sibling_check"
SERVICE_SET_CHORE_REMINDER = "set_chore_reminder"
SERVICE_RESET_FAMILY_GOAL = "reset_family_goal"
SERVICE_START_DUEL = "start_duel"
SERVICE_ACCEPT_DUEL = "accept_duel"
SERVICE_DECLINE_DUEL = "decline_duel"
SERVICE_APPROVE_DUEL = "approve_duel"
SERVICE_CANCEL_DUEL = "cancel_duel"
SERVICE_REQUEST_LOAN = "request_loan"
SERVICE_APPROVE_LOAN = "approve_loan"
SERVICE_DECLINE_LOAN = "decline_loan"
SERVICE_FORGIVE_LOAN = "forgive_loan"

FAMILY_SERVICES: tuple[str, ...] = (
    SERVICE_MARK_REWARD_DELIVERED,
    SERVICE_START_BOOST,
    SERVICE_END_BOOST,
    SERVICE_ADJUST_SCREEN_TIME,
    SERVICE_SAVE_SCREEN_TIME,
    SERVICE_RATE_REWARD,
    SERVICE_SIBLING_CHECK,
    SERVICE_SET_CHORE_REMINDER,
    SERVICE_APPEAL,
    SERVICE_DECIDE_APPEAL,
    SERVICE_REQUEST_HELP,
    SERVICE_ANSWER_HELP,
    SERVICE_LOG_MOOD,
    SERVICE_SET_SICK_DAY,
    SERVICE_SET_AWAY_DAY,
    SERVICE_SET_WEEKLY_GOAL,
    SERVICE_BUY_RAFFLE_TICKETS,
    SERVICE_DRAW_RAFFLE,
    SERVICE_GIVE_POINTS,
    SERVICE_ADOPT_PET,
    SERVICE_BUY_PET_ITEM,
    SERVICE_EQUIP_PET_ITEM,
    SERVICE_SHOW_PET,
    SERVICE_RESET_FAMILY_GOAL,
    SERVICE_START_DUEL,
    SERVICE_ACCEPT_DUEL,
    SERVICE_DECLINE_DUEL,
    SERVICE_APPROVE_DUEL,
    SERVICE_CANCEL_DUEL,
    SERVICE_REQUEST_LOAN,
    SERVICE_APPROVE_LOAN,
    SERVICE_DECLINE_LOAN,
    SERVICE_FORGIVE_LOAN,
)

Handler = Callable[[ServiceCall], Awaitable[None]]
Wrapper = Callable[[Handler], Handler]


def async_register_family_services(
    hass: HomeAssistant,
    *,
    child_action: Wrapper,
    parent_action: Wrapper,
    get_coordinator: Callable[[], object],
    require_linked_child: Callable[..., Awaitable[None]],
    require_parent: Callable[..., Awaitable[None]] | None = None,
) -> None:
    """Register the services behind the caller's child and parent gates."""

    def _wrap(action, *, child: bool):
        async def handler(call: ServiceCall) -> None:
            coordinator = get_coordinator()
            if not coordinator:
                _LOGGER.error("No TaskMate coordinator available")
                return
            if child:
                await require_linked_child(hass, call, coordinator, call.data["child_id"])
            await action(coordinator, call)

        return child_action(handler) if child else parent_action(handler)

    async def request_help(coordinator, call):
        await coordinator.async_request_help(call.data["child_id"], call.data["chore_id"], call.data.get("message", ""))

    async def answer_help(coordinator, call):
        await coordinator.async_answer_help(call.data["request_id"])

    async def log_mood(coordinator, call):
        await coordinator.async_log_mood(call.data["child_id"], call.data["mood"])

    async def set_sick_day(coordinator, call):
        await coordinator.async_set_sick_day(call.data["child_id"], call.data.get("date"), call.data.get("sick", True))

    async def set_away_day(coordinator, call):
        # ``clear`` puts the day back to what the repeating pattern says.
        away = None if call.data.get("clear") else call.data.get("away", True)
        await coordinator.async_set_away_day(call.data["child_id"], call.data.get("date"), away)

    async def set_weekly_goal(coordinator, call):
        # A child's own goal is held to the self-pay rules; a parent's isn't.
        as_parent = await authz.async_context_is_parent(hass, coordinator, call.context)
        await coordinator.async_set_weekly_goal(call.data["child_id"], call.data["target"], as_parent=as_parent)

    async def buy_raffle_tickets(coordinator, call):
        await coordinator.async_buy_raffle_tickets(call.data["raffle_id"], call.data["child_id"], call.data["tickets"])

    async def give_points(coordinator, call):
        await coordinator.async_give_points(call.data["child_id"], call.data["cause_id"], call.data["points"])

    async def adopt_pet(coordinator, call):
        await coordinator.async_adopt_pet(
            call.data["child_id"], call.data["species"], call.data["name"], hatch_egg=call.data.get("hatch_egg", False)
        )

    async def buy_pet_item(coordinator, call):
        await coordinator.async_buy_pet_item(call.data["child_id"], call.data["item_id"])

    async def equip_pet_item(coordinator, call):
        await coordinator.async_equip_pet_item(call.data["child_id"], call.data["item_id"], call.data.get("wear", True))

    async def show_pet(coordinator, call):
        await coordinator.async_show_pet(call.data["child_id"], call.data.get("family_index"))

    async def draw_raffle(coordinator, call):
        await coordinator.async_draw_raffle(call.data["raffle_id"])

    async def reset_family_goal(coordinator, call):
        await coordinator.async_reset_family_goal()

    # Sibling duels: ``child_id`` is the child acting, so the gate is theirs.
    async def start_duel(coordinator, call):
        await coordinator.async_start_duel(
            call.data["child_id"], call.data["opponent_id"], call.data["length"], call.data["stake"]
        )

    async def accept_duel(coordinator, call):
        await coordinator.async_accept_duel(call.data["duel_id"], call.data["child_id"])

    async def decline_duel(coordinator, call):
        await coordinator.async_decline_duel(call.data["duel_id"], call.data["child_id"])

    async def approve_duel(coordinator, call):
        await coordinator.async_approve_duel(call.data["duel_id"])

    async def cancel_duel(coordinator, call):
        await coordinator.async_cancel_duel(call.data["duel_id"])

    # Points loans: a child asks for themselves; the answer is a parent's.
    async def request_loan(coordinator, call):
        await coordinator.async_request_loan(call.data["child_id"], call.data["reward_id"])

    async def approve_loan(coordinator, call):
        await coordinator.async_approve_loan(call.data["child_id"])

    async def decline_loan(coordinator, call):
        await coordinator.async_decline_loan(call.data["child_id"])

    async def forgive_loan(coordinator, call):
        await coordinator.async_forgive_loan(call.data["child_id"])

    async def start_boost(coordinator, call):
        await coordinator.async_start_boost(
            multiplier=call.data["multiplier"],
            minutes=call.data["minutes"],
            chore_ids=call.data.get("chore_ids") or [],
            child_ids=call.data.get("child_ids") or [],
            starts_at=call.data.get("starts_at"),
            name=call.data.get("name", ""),
            notify=call.data.get("notify", True),
        )

    async def end_boost(coordinator, call):
        await coordinator.async_end_boost(call.data["boost_id"])

    async def adjust_screen_time(coordinator, call):
        await coordinator.async_adjust_screen_time(
            call.data["child_id"], call.data["minutes"], call.data.get("reason", "") or "automation"
        )

    async def save_screen_time(coordinator, call):
        await coordinator.async_save_screen_time(call.data["child_id"], call.data.get("minutes"))

    async def rate_reward(coordinator, call):
        await coordinator.async_rate_reward(call.data["claim_id"], call.data["child_id"], call.data["stars"])

    # Sibling check: ``child_id`` is the CHECKER, so the linked-child gate is
    # theirs; the coordinator checks they may check that completion's child.
    async def sibling_check(coordinator, call):
        await coordinator.async_sibling_check(
            call.data["child_id"], call.data["completion_id"], call.data["verdict"], call.data.get("note", "")
        )

    async def set_chore_reminder(coordinator, call):
        await coordinator.async_set_chore_reminder(
            call.data["child_id"], call.data["chore_id"], call.data.get("time", "")
        )

    async def appeal(coordinator, call):
        await coordinator.async_appeal(
            call.data["child_id"], call.data["kind"], call.data["target_id"], call.data.get("message", "")
        )

    async def decide_appeal(coordinator, call):
        await coordinator.async_decide_appeal(call.data["appeal_id"], call.data["overturn"], call.data.get("note", ""))

    # Reward fulfilment (#1098): a parent marks a reward handed over, or the
    # child confirms their own with ``child_id`` — so the one service has two
    # gates and picks by who is calling.
    async def mark_reward_delivered(call: ServiceCall) -> None:
        coordinator = get_coordinator()
        if not coordinator:
            _LOGGER.error("No TaskMate coordinator available")
            return
        child_id = call.data.get("child_id")
        if child_id:
            await require_linked_child(hass, call, coordinator, child_id)
            await coordinator.async_mark_reward_delivered(call.data["claim_id"], by="child", child_id=child_id)
            return
        if require_parent is not None:
            await require_parent(hass, call)
        await coordinator.async_mark_reward_delivered(call.data["claim_id"])

    hass.services.async_register(
        DOMAIN,
        SERVICE_MARK_REWARD_DELIVERED,
        child_action(mark_reward_delivered),
        schema=vol.Schema({vol.Required("claim_id"): cv.string, vol.Optional("child_id"): cv.string}),
    )

    registrations = (
        (
            SERVICE_REQUEST_HELP,
            request_help,
            True,
            {
                vol.Required("child_id"): cv.string,
                vol.Required("chore_id"): cv.string,
                vol.Optional("message", default=""): vol.All(cv.string, vol.Length(max=HELP_MESSAGE_MAX)),
            },
        ),
        (SERVICE_ANSWER_HELP, answer_help, False, {vol.Required("request_id"): cv.string}),
        (
            SERVICE_LOG_MOOD,
            log_mood,
            True,
            {vol.Required("child_id"): cv.string, vol.Required("mood"): vol.In(MOODS)},
        ),
        (
            SERVICE_SET_SICK_DAY,
            set_sick_day,
            False,
            {
                vol.Required("child_id"): cv.string,
                vol.Optional("date"): cv.date,
                vol.Optional("sick", default=True): cv.boolean,
            },
        ),
        (
            SERVICE_SET_AWAY_DAY,
            set_away_day,
            False,
            {
                vol.Required("child_id"): cv.string,
                vol.Optional("date"): cv.date,
                vol.Optional("away", default=True): cv.boolean,
                vol.Optional("clear", default=False): cv.boolean,
            },
        ),
        (
            SERVICE_SET_WEEKLY_GOAL,
            set_weekly_goal,
            True,
            {
                vol.Required("child_id"): cv.string,
                vol.Required("target"): vol.All(vol.Coerce(int), vol.Range(min=0, max=WEEKLY_GOAL_MAX)),
            },
        ),
        (
            SERVICE_BUY_RAFFLE_TICKETS,
            buy_raffle_tickets,
            True,
            {
                vol.Required("raffle_id"): cv.string,
                vol.Required("child_id"): cv.string,
                vol.Required("tickets"): vol.All(vol.Coerce(int), vol.Range(min=1, max=100)),
            },
        ),
        (SERVICE_DRAW_RAFFLE, draw_raffle, False, {vol.Required("raffle_id"): cv.string}),
        (
            SERVICE_START_DUEL,
            start_duel,
            True,
            {
                vol.Required("child_id"): cv.string,
                vol.Required("opponent_id"): cv.string,
                vol.Optional("length", default="today"): vol.In(DUEL_LENGTHS),
                vol.Optional("stake", default=0): vol.All(whole_number, vol.Range(min=0, max=DUEL_STAKE_MAX)),
            },
        ),
        (
            SERVICE_ACCEPT_DUEL,
            accept_duel,
            True,
            {vol.Required("duel_id"): cv.string, vol.Required("child_id"): cv.string},
        ),
        (
            SERVICE_DECLINE_DUEL,
            decline_duel,
            True,
            {vol.Required("duel_id"): cv.string, vol.Required("child_id"): cv.string},
        ),
        (SERVICE_APPROVE_DUEL, approve_duel, False, {vol.Required("duel_id"): cv.string}),
        (SERVICE_CANCEL_DUEL, cancel_duel, False, {vol.Required("duel_id"): cv.string}),
        # Give jar: a child moves their own points into one of the family's causes.
        (
            SERVICE_GIVE_POINTS,
            give_points,
            True,
            {
                vol.Required("child_id"): cv.string,
                vol.Required("cause_id"): cv.string,
                vol.Required("points"): vol.All(whole_number, vol.Range(min=1, max=GIVE_POINTS_MAX)),
            },
        ),
        # Starting the family goal again (#1282) is a parent action from the card.
        (SERVICE_RESET_FAMILY_GOAL, reset_family_goal, False, {}),
        (
            SERVICE_REQUEST_LOAN,
            request_loan,
            True,
            {vol.Required("child_id"): cv.string, vol.Required("reward_id"): cv.string},
        ),
        (SERVICE_APPROVE_LOAN, approve_loan, False, {vol.Required("child_id"): cv.string}),
        (SERVICE_DECLINE_LOAN, decline_loan, False, {vol.Required("child_id"): cv.string}),
        (SERVICE_FORGIVE_LOAN, forgive_loan, False, {vol.Required("child_id"): cv.string}),
        (
            SERVICE_START_BOOST,
            start_boost,
            False,
            {
                vol.Required("multiplier"): vol.All(
                    vol.Coerce(float), vol.Range(min=BOOST_MIN_MULTIPLIER, max=BOOST_MAX_MULTIPLIER)
                ),
                vol.Required("minutes"): vol.All(vol.Coerce(int), vol.Range(min=1, max=BOOST_MAX_MINUTES)),
                vol.Optional("chore_ids", default=[]): vol.All(cv.ensure_list, [cv.string]),
                vol.Optional("child_ids", default=[]): vol.All(cv.ensure_list, [cv.string]),
                vol.Optional("starts_at"): cv.datetime,
                vol.Optional("name", default=""): vol.All(cv.string, vol.Length(max=BOOST_NAME_MAX)),
                vol.Optional("notify", default=True): cv.boolean,
            },
        ),
        (SERVICE_END_BOOST, end_boost, False, {vol.Required("boost_id"): cv.string}),
        (
            SERVICE_ADJUST_SCREEN_TIME,
            adjust_screen_time,
            False,
            {
                vol.Required("child_id"): cv.string,
                vol.Required("minutes"): vol.All(
                    vol.Coerce(int), vol.Range(min=-SCREEN_TIME_MAX_MINUTES, max=SCREEN_TIME_MAX_MINUTES)
                ),
                vol.Optional("reason", default=""): vol.All(cv.string, vol.Length(max=60)),
            },
        ),
        (
            SERVICE_SAVE_SCREEN_TIME,
            save_screen_time,
            True,
            {
                vol.Required("child_id"): cv.string,
                vol.Optional("minutes"): vol.All(vol.Coerce(int), vol.Range(min=1, max=SCREEN_TIME_MAX_MINUTES)),
            },
        ),
        (
            SERVICE_RATE_REWARD,
            rate_reward,
            True,
            {
                vol.Required("child_id"): cv.string,
                vol.Required("claim_id"): cv.string,
                vol.Required("stars"): vol.All(vol.Coerce(int), vol.Range(min=1, max=3)),
            },
        ),
        (
            SERVICE_SIBLING_CHECK,
            sibling_check,
            True,
            {
                vol.Required("child_id"): cv.string,
                vol.Required("completion_id"): cv.string,
                vol.Required("verdict"): vol.In(SIBLING_CHECK_VERDICTS),
                vol.Optional("note", default=""): vol.All(cv.string, vol.Length(max=PRAISE_NOTE_MAX)),
            },
        ),
        (
            SERVICE_SET_CHORE_REMINDER,
            set_chore_reminder,
            True,
            {
                vol.Required("child_id"): cv.string,
                vol.Required("chore_id"): cv.string,
                vol.Optional("time", default=""): vol.Any("", vol.Match(r"^([01]\d|2[0-3]):[0-5]\d$")),
            },
        ),
        (
            SERVICE_APPEAL,
            appeal,
            True,
            {
                vol.Required("child_id"): cv.string,
                vol.Required("kind"): vol.In(APPEAL_KINDS),
                vol.Required("target_id"): cv.string,
                vol.Optional("message", default=""): vol.All(cv.string, vol.Length(max=APPEAL_MESSAGE_MAX)),
            },
        ),
        (
            SERVICE_DECIDE_APPEAL,
            decide_appeal,
            False,
            {
                vol.Required("appeal_id"): cv.string,
                vol.Required("overturn"): cv.boolean,
                vol.Optional("note", default=""): vol.All(cv.string, vol.Length(max=APPEAL_NOTE_MAX)),
            },
        ),
        (
            SERVICE_ADOPT_PET,
            adopt_pet,
            True,
            {
                vol.Required("child_id"): cv.string,
                vol.Required("species"): vol.In(PET_SPECIES),
                vol.Required("name"): vol.All(cv.string, vol.Length(min=1, max=PET_NAME_MAX)),
                vol.Optional("hatch_egg", default=False): cv.boolean,
            },
        ),
        (
            SERVICE_BUY_PET_ITEM,
            buy_pet_item,
            True,
            {vol.Required("child_id"): cv.string, vol.Required("item_id"): cv.string},
        ),
        (
            SERVICE_EQUIP_PET_ITEM,
            equip_pet_item,
            True,
            {
                vol.Required("child_id"): cv.string,
                vol.Required("item_id"): cv.string,
                vol.Optional("wear", default=True): cv.boolean,
            },
        ),
        # Which pet the cards show (#1323): a child picks their own.
        (
            SERVICE_SHOW_PET,
            show_pet,
            True,
            {
                vol.Required("child_id"): cv.string,
                vol.Optional("family_index"): vol.All(vol.Coerce(int), vol.Range(min=0, max=PET_FAMILY_LIMIT - 1)),
            },
        ),
    )
    for name, action, child, schema in registrations:
        hass.services.async_register(DOMAIN, name, _wrap(action, child=child), schema=vol.Schema(schema))
