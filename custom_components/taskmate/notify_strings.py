"""Localised text for TaskMate's push notifications (#1037).

The wording lives in the card/panel catalogue (``www/locales/<lang>.json``)
under ``notify.*`` keys, so translators keep one file per language. English is
also baked in here: it is the fallback for a missing locale, a missing key, or
a translation whose placeholders don't format, so a notification always goes
out with something readable.

Usage: ``await async_load(hass)`` once before building text (it reads the
locale file off the event loop and caches it), then ``render(hass, key, ...)``
synchronously with a dict of placeholders. Without a load — or on a hass with no language — render falls
back to English.
"""

from __future__ import annotations

import json
import logging
import string
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

from homeassistant.core import callback

_LOGGER = logging.getLogger(__name__)

_PREFIX = "notify."
_LOCALES_DIR = Path(__file__).parent / "www" / "locales"

# English source text, keyed without the ``notify.`` prefix. en.json carries
# the same strings (a test keeps the two in step).
DEFAULTS: dict[str, str] = {
    # Stand-ins when the real name is gone (a deleted chore, an unnamed parent).
    "fallback_chore": "chore",
    "fallback_parent": "Parent",
    "bedtime_reminder": "{child_name}, you still have chores to do before bedtime.",
    "streak_at_risk": "{child_name}, complete a chore today to keep your {streak}-day streak!",
    "all_chores_done": "{child_name} finished every chore today!",
    "badge_earned": "{child_name} earned the {badge_name} badge!",
    "pending_chore_approval": "{child_name} completed “{chore_name}” (+{points} {points_name}) — awaiting approval.",
    "pending_reward_claim": "{child_name} claimed “{reward_name}” ({cost} {points_name}) — awaiting approval.",
    "streak_milestone": "{child_name} hit a {days}-day streak — +{points} {points_name}!",
    "level_up": "{child_name} reached level {level}! 🎉",
    "weekly_digest": "TaskMate weekly digest:\n{summary}",
    "celebration": "🎉 {message}",
    "mandatory_reminder": "{child_name}, you still need to do “{chore_name}”.",
    "mandatory_parent_alert": "{child_name} still hasn't done the mandatory chore “{chore_name}”.",
    "monthly_report": "TaskMate {month} report:\n{summary}",
    "season_champion": "🏆 {child_name} won the {month} leaderboard with {points} {points_name}!",
    "family_goal_reached": "🎉 Family goal reached: {goal_name}! Time for {goal_reward}.",
    "birthday": "🎂 Happy birthday, {child_name}! Every chore pays {multiplier}× today.",
    "streak_freeze_used": "❄️ A streak freeze saved {child_name}'s {streak}-day streak ({freezes_left} left).",
    "presence_arrival": "🏠 You're home, {child_name} — {count} chores left today.",
    "wish_requested": "{child_name} wished for “{wish_name}” ({target} {points_name}) — waiting for your approval.",
    "wish_pledged": "💝 {pledger} added {points} {points_name} to your wish “{wish_name}”!",
    "bounty_posted": "🏁 New bounty: {bounty_name} — {points} {points_name}. First to claim it gets it!",
    "bounty_claim_lapsing": (
        "⏳ {child_name}, {minutes} minutes left to finish “{bounty_name}” before it goes back on the board."
    ),
    "recap_ready": "✨ Your {period} recap is ready, {child_name}! Tap to watch it.",
    "item_rejected": "↩️ {child_name}, “{item_name}” was sent back{reason_text}",
    "auction_opened": "🔨 New auction: {chore_name} on {date}, up to {max_points} {points_name}. Lowest bid wins!",
    "auction_closing": "⏳ {child_name}, bidding on “{chore_name}” closes in {minutes} minutes.",
    "auction_result": "🔨 Auction closed: {result_text}",
    "inspection_started": (
        "🔍 {child_name}, a grown-up is coming to inspect “{chore_name}” before {until}. "
        "Keep it looking great for +{bonus} {points_name}!"
    ),
    "inspection_passed": (
        "🌟 Inspection passed, {child_name}! “{chore_name}” looked great: +{bonus} {points_name}{note_text}"
    ),
    "inspection_reminder": (
        "🔍 {child_name}'s “{chore_name}” inspection closes in {minutes} minutes — pass or fail it before {until}."
    ),
    "help_requested": "🙋 {child_name} needs help with “{chore_name}”{message_text}",
    "mood_low": "{emoji} {child_name} had a tough day today. Maybe check in?",
    "weekly_goal_reached": "🎯 {child_name} reached their weekly goal of {target} {points_name} — +{bonus} bonus!",
    "reward_owed": "🎁 {child_name} is still waiting for “{reward_name}” — redeemed {days} days ago.",
    "personal_best": "🏆 New personal best! {child_name}: {record_label} — {value}.",
    "boost_started": "⚡ Boost! {chores_text} pay ×{multiplier} for the next {minutes} minutes.",
    "boost_all_chores": "All chores",
    "appeal_submitted": "⚖️ {child_name} is appealing “{item_name}”{message_text}",
    "appeal_decided": "⚖️ Your appeal about “{item_name}” was {outcome}{note_text}",
    "appeal_outcome_overturned": "accepted",
    "appeal_outcome_upheld": "turned down",
    "screen_time_low": "📺 {child_name} has {minutes} minutes of screen time left.",
    "screen_time_out": "📺 {child_name}'s screen time has run out.",
    "screen_time_jar_opened": "🫙 {child_name}'s screen-time jar is open: {minutes} minutes added.",
    "points_expiring": "⏳ {points} {points_name} expire on {date}. Spend them before they fade away!",
    "chore_self_reminder": "⏰ Time for {chore_name}, {child_name} — you asked me to remind you!",
    # Bin-day chore names (coord_bin_days.py); {bin} is the calendar event.
    "bin_day_put_out": "Put the {bin} out",
    "bin_day_bring_in": "Bring the {bin} in",
    # Personal best record names, used inside the personal_best message.
    "record_longest_streak": "longest streak (days)",
    "record_best_day_points": "most {points_name} in a day",
    "record_best_day_chores": "most chores in a day",
    "record_best_week_points": "most {points_name} in a week",
    "record_best_single_award": "biggest single award",
    "pet_evolved": "{news}",
    "pet_news_stage": "🐣 {pet_name} just grew up! Have a look at {child_name}'s pet.",
    "pet_news_legendary": "✨ {pet_name} turned legendary! {child_name}'s pet is shining gold.",
    "pet_news_egg": "🥚 {pet_name} laid an egg! {child_name} can hatch a new pet.",
    "pet_news_level": "💖 {pet_name} reached pet level {pet_level}!",
    "pet_item_requested": "🛍️ {child_name} wants to buy {item_name} for {pet_name} ({cost} {points_name}). Approve it in TaskMate.",
    "penalty_redeemed": "🤝 {child_name} made it right with “{chore_name}” and earned back {points} {points_name}.",
    "raffle_drawn": "🎟️ {raffle_name}: {winner_name} won! ({tickets} tickets in the draw)",
    # Voice assistant replies (intents.py).
    "voice_not_found": "I couldn't find anyone called {name}.",
    "voice_chores_left_none": "{child_name} has finished all their chores. Nice work!",
    "voice_chores_left_one": "{child_name} has 1 chore left today.",
    "voice_chores_left_many": "{child_name} has {count} chores left today.",
    "voice_points": "{child_name} has {points} {points_name}.",
    "voice_next": "{child_name}'s next job is {chore_name}.",
    "voice_reward_progress": "{child_name} needs {missing} more {points_name} for {reward_name}.",
    "voice_reward_ready": "{child_name} has enough for {reward_name}!",
    "voice_reward_not_found": "I couldn't find a reward called {reward_name}.",
    "voice_no_rewards": "There are no rewards for {child_name} yet.",
    "voice_not_allowed": "Sorry, you can't mark chores done for {child_name}.",
    "voice_chore_not_found": "I couldn't find a chore called {chore_name} that's due today.",
    "voice_already_done": "{chore_name} is already done for today, {child_name}.",
    "voice_needs_card": "{chore_name} needs a photo, a number or a few words, so do that one on your card.",
    "voice_done": "Done! {chore_name} is ticked off for {child_name}: +{points} {points_name}.",
    "voice_done_pending": "Done! {chore_name} is waiting for a grown-up to check it.",
    # Read-aloud defaults (coord_tts.py), used when no custom template is set.
    "read_aloud_many": "{name}, you have {count} things left: {chores}.",
    "read_aloud_one": "{name}, you have one thing left: {chores}.",
    "read_aloud_done": "{name}, you're all done. Nice one!",
    # Added after the list when a sibling left a handover note on a chore.
    "read_aloud_handover": "{from_name} left you a note on {chore}.",
    # Around the house (coord_house_celebrations.py): what the speaker says.
    # Fixed sentences; only the child's name and a badge or reward name go in.
    "house_approved": "Well done, {name}!",
    "house_badge": "Well done, {name}! You earned the {badge_name} badge.",
    "house_reward": "Well done, {name}! You have earned a reward: {reward_name}.",
    "house_family_goal": "Family goal reached. Well done, everyone!",
    # Printable weekly chart (printable.py).
    "print_chart_empty": "No chores to show for this week.",
    "print_chart_footer": "Tick each box as it's done. {points_name} are still awarded in TaskMate.",
    # Pieces that callers assemble into the messages above.
    "auction_won": "{child_name} won “{chore_name}” on {date} for {points} {points_name}.",
    "auction_no_bids": "no bids for “{chore_name}”, so it goes back to the normal rota.",
    "auction_called_off": "the auction for “{chore_name}” was called off. It goes back to the normal rota.",
    "weekly_digest_line": "• {child_name}: {chores} chores, {points} {points_name} earned",
    "monthly_report_line": "• {child_name}: {chores} chores, {points} {points_name}, level {level}, best streak {streak}",
    # Celebration messages (the celebration push and the taskmate_celebration
    # event), keyed celebrate_<kind>.
    "celebrate_all_chores_done": "{child_name} finished every chore today!",
    "celebrate_birthday": "Happy birthday, {child_name}!",
    "celebrate_challenge_completed": "{child_name} completed the challenge “{challenge_name}”!",
    "celebrate_inspection_passed": "{child_name}'s {chore_name} passed inspection!",
    "celebrate_level_up": "{child_name} reached level {level}!",
    "celebrate_perfect_week": "{child_name} earned a perfect week — +{bonus}!",
    "celebrate_weekly_target": "{child_name} reached the weekly target for “{chore_name}” — +{bonus}!",
    "celebrate_quest_completed": "{child_name} completed the quest “{quest_name}”!",
    "celebrate_streak_milestone": "{child_name} hit a {days}-day streak!",
    "celebrate_personal_best": "{child_name} set a new personal best: {record_label} — {value}!",
    # Recap announcements: the single-recap child push is recap_ready above.
    "recap_ready_many": "✨ {count} new recaps are ready, {child_name}! Tap to watch them.",
    "recap_parent_one": "✨ New {period} recaps are ready for {names}. Tap to see them.",
    "recap_parent_many": "✨ New recaps are ready for {names}. Tap to see them.",
    # The year in review, sent in the first days of January.
    "year_review_ready": "🎉 Your {year} year in review is ready, {child_name}! Tap to see it.",
    "year_review_parent": "🎉 The family's {year} year in review is ready. Tap to see it.",
    "period_weekly": "weekly",
    "period_range": "{start}–{end}",
    # Lists, dates and month names used inside messages.
    "names_and": "{names} and {last}",
    "month_year": "{month} {year}",
    "short_date": "{weekday} {day} {month}",
    **{
        f"month_{i}": name
        for i, name in enumerate(
            (
                "January",
                "February",
                "March",
                "April",
                "May",
                "June",
                "July",
                "August",
                "September",
                "October",
                "November",
                "December",
            ),
            1,
        )
    },
    **{
        f"month_short_{i}": name
        for i, name in enumerate(
            ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), 1
        )
    },
    # ISO weekday numbers: 1 = Monday.
    **{f"weekday_short_{i}": name for i, name in enumerate(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"), 1)},
    # Stand-in names for a test push from the panel.
    "sample_chore": "Tidy room",
    "sample_reward": "Movie night",
    "sample_badge": "Star Helper",
    "sample_goal": "Movie night fund",
    "sample_goal_reward": "a family movie night",
    "sample_wish": "Lego set",
    "sample_pledger": "Grandma",
    "sample_bounty": "Wash the car",
    "sample_reason": "Not finished",
    "sample_note": "Brilliant job!",
    "sample_penalty": "Slammed the door",
    "sample_raffle": "Saturday raffle",
    "sample_pet": "Sparky",
    # Approval push buttons and the hint for backends that can't show them.
    "action_approve": "Approve",
    "action_reject": "Reject",
    "action_reject_placeholder": "Reason (optional)",
    # Photo approval push: the two "send back" buttons, and the answers to a
    # press that can no longer do anything.
    "action_send_back": "Send back",
    "action_send_back_reason": "Send back with a reason…",
    "action_already_handled": "Already handled. Nothing was changed.",
    "action_not_this_phone": "This approval was not sent to this phone. Open TaskMate to review it.",
    "approve_in_panel_hint": "Open the TaskMate panel to approve or reject.",
    # Kid onboarding tour: shown on the cards AND spoken by taskmate/tour/speak.
    "tour_hello_title": "Hi {name}! This is your jobs page",
    "tour_hello_body": "Here's everything to do today. Let's take a quick look around.",
    "tour_tick_title": "Tap here when a job is done",
    "tour_tick_body": "Your {points_name} show up right away. Some jobs wait for a grown-up to check them first.",
    "tour_points_title": "{points_name} add up here",
    "tour_points_body": "Every job you finish earns {points_name}.",
    "tour_streak_title": "Do jobs every day for a streak",
    "tour_streak_body": "Keep going day after day and watch the number grow.",
    "tour_rewards_title": "Save {points_name} for rewards",
    "tour_rewards_body": "When you've saved enough, you can swap them for a treat.",
    "tour_pre_tick_title": "Tap your job!",
    "tour_pre_tick_body": "when you've done it",
    "tour_pre_points_title": "You get {points_name}!",
    "tour_pre_points_body": "for every job",
    "tour_pre_rewards_title": "Save up for a treat!",
    "tour_pre_rewards_body": "look how close you are",
}

_EVENT_CORE_CONFIG_UPDATE = "core_config_updated"

# language -> merged strings (DEFAULTS overlaid with the locale's own).
_cache: dict[str, dict[str, str]] = {}


class SafeDict(dict):
    """str.format_map dict that leaves missing keys as `{key}` literal."""

    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


class _PlainFormatter(string.Formatter):
    """``str.format`` without attribute or index access inside a placeholder.

    A parent-edited template is substituted with plain names only; a field
    such as ``{name.__class__}`` or ``{name[0]}`` is a ``ValueError``, which
    the callers already treat as "bad template, use the default".
    """

    def get_field(self, field_name: str, args, kwargs):
        if "." in field_name or "[" in field_name:
            raise ValueError(f"placeholder {{{field_name}}} may not use attributes or indexes")
        return super().get_field(field_name, args, kwargs)

    def format_field(self, value, format_spec: str):
        # A width is a memory allocation: ``{child_name:>999999999}`` pads to
        # a gigabyte. A notification only ever needs the bare ``{name}``.
        if format_spec:
            raise ValueError("placeholders may not carry a format spec")
        return super().format_field(value, format_spec)


_PLAIN = _PlainFormatter()


def safe_format(template: str, values: Mapping[str, Any], *, strict: bool = False) -> str:
    """Substitute ``{name}`` placeholders in a user-written template.

    Unknown names stay as ``{name}`` (``SafeDict``), or raise ``KeyError``
    when ``strict``; a placeholder that tries to reach into a value raises
    ``ValueError`` either way.
    """
    return _PLAIN.vformat(template, (), dict(values) if strict else SafeDict(values))


def _language(hass: Any) -> str:
    config = getattr(hass, "config", None)
    lang = getattr(config, "language", None)
    return lang if isinstance(lang, str) and lang else "en"


def _read_locale(lang: str) -> dict[str, str]:
    """English, overlaid with the base language (pt for pt-BR), then the exact one."""
    strings = dict(DEFAULTS)
    candidates = [lang.split("-", 1)[0], lang] if "-" in lang else [lang]
    for code in candidates:
        path = _LOCALES_DIR / f"{code}.json"
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _LOGGER.warning("Could not read TaskMate locale %s for notifications", path.name)
            continue
        for key, value in data.items():
            if key.startswith(_PREFIX) and isinstance(value, str) and value.strip():
                strings[key[len(_PREFIX) :]] = value
    return strings


async def async_load(hass: Any, language: str | None = None) -> None:
    """Cache the strings for ``language`` (default HA's current language)."""
    lang = language or _language(hass)
    if lang in _cache:
        return
    run: Any = getattr(hass, "async_add_executor_job", None)
    if not callable(run):
        return
    try:
        _cache[lang] = await run(_read_locale, lang)
    except Exception:  # noqa: BLE001 - wording is cosmetic; never block a notification
        _LOGGER.debug("Could not load TaskMate notification strings for %s", lang, exc_info=True)


def text(hass: Any, key: str, language: str | None = None) -> str:
    """The raw template for ``key`` in ``language`` or HA's (English if not loaded)."""
    return _cache.get(language or _language(hass), DEFAULTS).get(key) or DEFAULTS.get(key, "")


def render(hass: Any, key: str, params: Mapping[str, Any], language: str | None = None) -> str:
    """Format ``key`` with ``params``; a broken translation falls back to English."""
    tpl = text(hass, key, language)
    try:
        return tpl.format_map(SafeDict(params))
    except (ValueError, IndexError, KeyError, AttributeError):
        _LOGGER.warning("Malformed TaskMate notification text for %s, using English", key)
        return DEFAULTS.get(key, "").format_map(SafeDict(params))


def async_watch_language(hass: Any):
    """Reload the strings when HA's language changes; returns the unsubscribe."""

    @callback
    def _changed(_event) -> None:
        hass.async_create_task(async_load(hass))

    return hass.bus.async_listen(_EVENT_CORE_CONFIG_UPDATE, _changed)


def month_name(hass: Any, month: int) -> str:
    return text(hass, f"month_{month}")


def month_year(hass: Any, day: date) -> str:
    """Month and year, like "September 2026", in HA's language."""
    return render(hass, "month_year", {"month": month_name(hass, day.month), "year": day.year})


def short_date(hass: Any, day: date) -> str:
    """A short date, like "Sat 4 Oct", in HA's language."""
    return render(
        hass,
        "short_date",
        {
            "weekday": text(hass, f"weekday_short_{day.isoweekday()}"),
            "day": day.day,
            "month": text(hass, f"month_short_{day.month}"),
        },
    )


def join_names(hass: Any, names: list[str]) -> str:
    """A list of names, like "Malia, Vaiha and Alex", in HA's language."""
    if len(names) <= 1:
        return names[0] if names else ""
    return render(hass, "names_and", {"names": ", ".join(names[:-1]), "last": names[-1]})
