"""Every entity lets Home Assistant change its entity id in place.

Home Assistant 2026.11+ only does so for a custom entity with its own
``async_added_to_hass`` (or the other add and remove hooks) when that class
also has ``async_entity_id_changed``. From 2027.11 it does so regardless.
"""

from __future__ import annotations

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent / "custom_components" / "taskmate"
HOOKS = {"async_prepare_to_add_to_hass", "async_added_to_hass", "async_will_remove_from_hass"}


def test_classes_with_add_or_remove_hooks_opt_in():
    found = []
    for path in PACKAGE.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.ClassDef):
                continue
            methods = {m.name for m in node.body if isinstance(m, ast.FunctionDef | ast.AsyncFunctionDef)}
            if methods & HOOKS:
                found.append(node.name)
                assert "async_entity_id_changed" in methods, f"{path.name}: {node.name}"
    assert sorted(found) == ["ChildWatchSensor", "TaskMateOverallStatsSensor"]
