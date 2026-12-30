"""Home Assistant must be able to parse every backend translation string.

HA reads the placeholders of ``translations/*.json`` with
``string.Formatter().parse``. An ICU block such as ``{weekday, select, ...}``
breaks that parser, so HA logged "Error while parsing localized (...) string"
for five exception messages in nine languages.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TRANSLATIONS = ROOT / "custom_components" / "taskmate" / "translations"
LOCALES = sorted(p.stem for p in TRANSLATIONS.glob("*.json"))
SELECT = "{weekday, select, Monday {ce lundi-là} other {ce jour-là ({weekday})}}"


def _load_script():
    spec = importlib.util.spec_from_file_location("check_translations", ROOT / "scripts" / "check_translations.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _load_script()


def _write(directory: Path, locale: str, message: str, title: str = "Title") -> None:
    data = {"title": title, "exceptions": {"not_due": {"message": message}}}
    (directory / f"{locale}.json").write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize("locale", LOCALES)
def test_every_string_parses_and_exception_placeholders_match_english(locale):
    english = json.loads((TRANSLATIONS / "en.json").read_text(encoding="utf-8"))
    strings = json.loads((TRANSLATIONS / f"{locale}.json").read_text(encoding="utf-8"))
    assert script.message_problems(locale, strings, english) == []


def test_matching_placeholders_pass(tmp_path):
    _write(tmp_path, "en", "{name} wasn't due on {weekday}.")
    _write(tmp_path, "fr", "Le {weekday}, {name} n'était pas prévue.")
    assert script.check_messages("HA", tmp_path) == []


def test_select_block_is_reported_with_file_and_key(tmp_path):
    _write(tmp_path, "en", "{name} wasn't due on {weekday}.")
    _write(tmp_path, "fr", "{name} n'était pas prévue " + SELECT + ".")
    problems = script.check_messages("HA", tmp_path)
    assert len(problems) == 1
    assert "fr.json" in problems[0]
    assert "exceptions.not_due.message" in problems[0]


def test_unparseable_english_and_non_exception_strings_are_reported(tmp_path):
    _write(tmp_path, "en", "Not due.", title=SELECT)
    problems = script.check_messages("HA", tmp_path)
    assert len(problems) == 1
    assert "en.json" in problems[0]
    assert "'title'" in problems[0]


@pytest.mark.parametrize("message", ["{name} wasn't due.", "{name} {weekday} {child}", "{name} {day}"])
def test_placeholder_mismatch_is_reported(tmp_path, message):
    _write(tmp_path, "en", "{name} wasn't due on {weekday}.")
    _write(tmp_path, "de", message)
    problems = script.check_messages("HA", tmp_path)
    assert len(problems) == 1
    assert "de.json" in problems[0]
    assert "exceptions.not_due.message" in problems[0]


def test_main_fails_on_a_bad_home_assistant_string_only(tmp_path, monkeypatch, capsys):
    """The new check covers translations/, never the card locales."""
    backend = tmp_path / "translations"
    cards = tmp_path / "locales"
    backend.mkdir()
    cards.mkdir()
    for directory in (backend, cards):
        _write(directory, "en", "{name} wasn't due on {weekday}.")
        _write(directory, "fr", "{name}, {weekday}")
    monkeypatch.setattr(script, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(script, "HA_TRANSLATIONS", backend)
    monkeypatch.setattr(script, "CATALOGUES", (("HA", backend), ("Cards", cards)))

    _write(cards, "fr", SELECT)
    assert script.main() == 0
    _write(backend, "fr", SELECT)
    assert script.main() == 1
    assert "fr.json" in capsys.readouterr().out
