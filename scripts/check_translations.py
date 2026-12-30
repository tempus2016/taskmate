#!/usr/bin/env python3
"""Check that every locale carries exactly the same keys as English.

TaskMate ships two independent string catalogues:

  custom_components/taskmate/translations/  — nested, used by Home Assistant
                                              (config flow, services, entities)
  custom_components/taskmate/www/locales/   — flat dotted keys, used by the
                                              Lovelace cards and admin panel

Both must stay in lockstep with ``en.json``. A missing key renders as a raw
key (or English) in the UI; a stray key is dead weight that hides a typo.
This script is the CI gate behind "new strings ship translated in the same PR".

Home Assistant reads the placeholders of its own catalogue with Python's
``string.Formatter().parse``, so every string there must also parse (no ICU
``{x, select, ...}`` blocks), and each ``exceptions`` message must use the same
placeholders as English.

Run: python3 scripts/check_translations.py
Exit code 0 = all locales match English, 1 = drift found.
"""

from __future__ import annotations

import json
import string
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BASE_LOCALE = "en"

HA_TRANSLATIONS = REPO_ROOT / "custom_components" / "taskmate" / "translations"

CATALOGUES = (
    ("Home Assistant translations", HA_TRANSLATIONS),
    ("Card/panel locales", REPO_ROOT / "custom_components" / "taskmate" / "www" / "locales"),
)


def flatten(obj, prefix=""):
    """Flatten a nested dict into dotted key paths, so both catalogue shapes compare alike."""
    keys = set()
    if isinstance(obj, dict):
        for key, value in obj.items():
            path = f"{prefix}.{key}" if prefix else key
            if isinstance(value, dict):
                keys |= flatten(value, path)
            else:
                keys.add(path)
    return keys


def load_keys(path: Path) -> set[str]:
    with path.open(encoding="utf-8") as handle:
        return flatten(json.load(handle))


def check_catalogue(label: str, directory: Path) -> list[str]:
    problems: list[str] = []
    base_file = directory / f"{BASE_LOCALE}.json"

    if not base_file.is_file():
        return [f"{label}: missing base locale {base_file.relative_to(REPO_ROOT)}"]

    base_keys = load_keys(base_file)
    locales = sorted(p for p in directory.glob("*.json") if p.stem != BASE_LOCALE)

    print(f"\n{label} ({directory.relative_to(REPO_ROOT)})")
    print(f"  {BASE_LOCALE}.json: {len(base_keys)} keys (reference)")

    for locale_file in locales:
        try:
            locale_keys = load_keys(locale_file)
        except json.JSONDecodeError as err:
            problems.append(f"{label}: {locale_file.name} is not valid JSON — {err}")
            print(f"  {locale_file.name}: INVALID JSON")
            continue

        missing = sorted(base_keys - locale_keys)
        extra = sorted(locale_keys - base_keys)

        if not missing and not extra:
            print(f"  {locale_file.name}: OK ({len(locale_keys)} keys)")
            continue

        print(f"  {locale_file.name}: {len(missing)} missing, {len(extra)} extra")
        for key in missing:
            print(f"      missing: {key}")
            problems.append(f"{label}: {locale_file.name} is missing key '{key}'")
        for key in extra:
            print(f"      extra:   {key}")
            problems.append(f"{label}: {locale_file.name} has key '{key}' not present in {BASE_LOCALE}.json")

    return problems


def flatten_strings(obj, prefix="") -> dict[str, str]:
    """Every string value in a nested dict, by dotted key path."""
    strings: dict[str, str] = {}
    for key, value in obj.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            strings |= flatten_strings(value, path)
        elif isinstance(value, str):
            strings[path] = value
    return strings


def placeholders(text: str) -> set[str]:
    """The placeholder names in ``text``, read as Home Assistant reads them.

    Raises ValueError when Home Assistant could not parse the string.
    """
    return {name for _, name, _, _ in string.Formatter().parse(text) if name is not None}


def message_problems(locale: str, data: dict, base: dict) -> list[str]:
    """Strings Home Assistant can't parse, or exceptions whose placeholders differ from English."""
    problems: list[str] = []
    base_strings = flatten_strings(base)
    for key, text in flatten_strings(data).items():
        try:
            names = placeholders(text)
        except ValueError as err:
            problems.append(f"{locale}.json key '{key}' can't be parsed by Home Assistant: {err}")
            continue
        if not key.startswith("exceptions.") or key not in base_strings:
            continue
        try:
            expected = placeholders(base_strings[key])
        except ValueError:
            continue  # reported against the base locale itself
        if names != expected:
            problems.append(
                f"{locale}.json key '{key}' has placeholders {sorted(names)}, {BASE_LOCALE}.json has {sorted(expected)}"
            )
    return problems


def check_messages(label: str, directory: Path) -> list[str]:
    """Run ``message_problems`` on every locale; missing or invalid files are check_catalogue's to report."""
    locales = {}
    for path in sorted(directory.glob("*.json")):
        try:
            locales[path.stem] = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
    base = locales.get(BASE_LOCALE, {})
    problems = [
        f"{label}: {problem}" for locale, data in locales.items() for problem in message_problems(locale, data, base)
    ]
    for problem in problems:
        print(f"      {problem}")
    return problems


def main() -> int:
    problems: list[str] = []
    for label, directory in CATALOGUES:
        if not directory.is_dir():
            problems.append(f"{label}: directory {directory} not found")
            continue
        problems += check_catalogue(label, directory)
        if directory == HA_TRANSLATIONS:
            problems += check_messages(label, directory)

    print()
    if problems:
        print(f"FAIL — {len(problems)} translation key problem(s).")
        print("Every user-facing string must ship translated into all locales in the same PR.")
        print("Home Assistant strings take plain {name} placeholders only, the same ones as English.")
        return 1

    print("PASS — all locales match English key-for-key, and Home Assistant can parse every message.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
