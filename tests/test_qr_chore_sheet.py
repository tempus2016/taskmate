"""QR chore sheet: a printable sheet of QR codes, one per chore.

The feature is all in the browser (www/taskmate-qr.js, the admin panel and a
class on the Child card and Kiosk), so the behaviour is tested in
tests/frontend/taskmate-qr.test.cjs. These pin down what the backend must NOT
gain: an install that never prints a sheet loads and stores nothing new.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INTEGRATION = ROOT / "custom_components" / "taskmate"
WWW = INTEGRATION / "www"

# The link's query parameter, as distinct from event names like taskmate_chore_completed.
LINK_PARAM = re.compile(r"taskmate_chore(?![A-Za-z0-9_])")

QR_KEYS = [
    "qr_btn",
    "qr_btn_hint",
    "qr_dialog_title",
    "qr_intro",
    "qr_base",
    "qr_base_hint",
    "qr_path",
    "qr_path_hint",
    "qr_per_page",
    "qr_chores",
    "qr_all",
    "qr_none",
    "qr_print",
    "qr_example",
    "qr_err_address",
    "qr_err_path",
    "qr_err_long",
    "qr_err_none",
    "qr_err_load",
    "qr_popup_blocked",
    "qr_sheet_title",
    "qr_sheet_scan",
    "qr_sheet_foot",
]


def _python_sources() -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in INTEGRATION.glob("*.py")}


def test_the_encoder_is_loaded_on_demand_not_as_a_lovelace_resource():
    """Dashboards must not fetch it: only the panel does, when a sheet is opened."""
    assert (WWW / "taskmate-qr.js").is_file()
    assert "taskmate-qr.js" not in (INTEGRATION / "frontend.py").read_text(encoding="utf-8")


def test_the_backend_gains_nothing():
    """No service, WebSocket command, storage key or sensor attribute: a scan completes nothing."""
    for name, src in _python_sources().items():
        assert not LINK_PARAM.search(src), name
        assert "qr_sheet" not in src and "qr-sheet" not in src, name
    services = (INTEGRATION / "services.yaml").read_text(encoding="utf-8").lower()
    assert "qr_sheet" not in services and "qr sheet" not in services


def test_no_outside_service_draws_the_codes():
    src = (WWW / "taskmate-qr.js").read_text(encoding="utf-8")
    code = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    code = re.sub(r"^\s*//.*$", "", code, flags=re.M)
    assert set(re.findall(r"https?://[^\"'\s`\\]+", code)) == {"http://www.w3.org/2000/svg"}
    assert not re.search(r"fetch\(|XMLHttpRequest|import\(", code)


def test_the_cards_only_read_the_scanned_chore():
    """The link's parameter is read in one place and never turned into a service call."""
    users = sorted(p.name for p in WWW.glob("*.js") if LINK_PARAM.search(p.read_text(encoding="utf-8")))
    # The reader, the panel that explains the link, and the module that builds it.
    assert users == ["taskmate-attr-resolver.js", "taskmate-panel.js", "taskmate-qr.js"]
    for card in ("taskmate-child-card.js", "taskmate-kiosk-card.js"):
        src = (WWW / card).read_text(encoding="utf-8")
        start = src.index("  _revealScanned() {")
        body = src[start : src.index("\n  }\n", start)]
        assert "callService" not in body and "callWS" not in body, card


def test_every_language_has_every_string():
    english = json.loads((WWW / "locales" / "en.json").read_text(encoding="utf-8"))
    files = sorted((WWW / "locales").glob("*.json"))
    assert len(files) == 20
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        for key in QR_KEYS:
            text = data.get(f"panel.{key}")
            assert text, f"{path.name}: panel.{key}"
            assert re.findall(r"\{\w+\}", text) == re.findall(r"\{\w+\}", english[f"panel.{key}"]), (
                f"{path.name}: {key}"
            )
        if path.stem not in ("en", "en-GB"):
            same = [k for k in QR_KEYS if data[f"panel.{k}"] == english[f"panel.{k}"]]
            assert not same, f"{path.name} is not translated: {same}"


def test_the_panel_uses_only_strings_that_exist():
    english = json.loads((WWW / "locales" / "en.json").read_text(encoding="utf-8"))
    src = (WWW / "taskmate-panel.js").read_text(encoding="utf-8")
    used = set(re.findall(r'"panel\.(qr_\w+)"', src))
    # The link errors are looked up by name: panel.qr_err_<address|path|long>.
    assert "`panel.qr_err_${link.error}`" in src
    used |= {"qr_err_address", "qr_err_path", "qr_err_long"}
    assert used == set(QR_KEYS)
    assert all(f"panel.{k}" in english for k in used)


def test_the_page_is_in_the_docs():
    assert '"QR Chore Sheet": "QR-Chore-Sheet.md"' in (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    assert (ROOT / "wiki" / "QR-Chore-Sheet.md").is_file()
