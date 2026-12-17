"""Проверка самого харнесса.

Контроль фиктивных реализаций ценен ровно настолько, насколько он сам
проверен: иначе через полгода окажется, что он молчит на всём. Поэтому здесь
подсовываются заведомо плохие фрагменты кода и проверяется, что каждый пойман.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]


checker = tool("tools/check_no_fakes.py")
FAKE_PATH = ROOT / "src" / "interior" / "domain" / "sample.py"


def _tree(source: str) -> ast.Module:
    return ast.parse(source)


def test_real_source_is_clean() -> None:
    assert checker.scan() == []


def test_empty_function_body_caught() -> None:
    found = checker.check_bodies(FAKE_PATH, _tree("def solve():\n    pass\n"))
    assert [f.rule for f in found] == ["Н1"]


def test_protocol_stub_allowed() -> None:
    source = "from typing import Protocol\n\nclass P(Protocol):\n    def solve(self) -> int: ...\n"
    assert checker.check_bodies(FAKE_PATH, _tree(source)) == []


def test_not_implemented_allowed() -> None:
    source = 'def solve():\n    raise NotImplementedError("контракт в docstring")\n'
    assert checker.check_bodies(FAKE_PATH, _tree(source)) == []


def test_swallowed_exception_caught() -> None:
    source = "def f():\n    try:\n        g()\n    except Exception:\n        return []\n"
    found = checker.check_handlers(FAKE_PATH, _tree(source))
    assert [f.rule for f in found] == ["Н3"]


def test_reraise_allowed() -> None:
    source = (
        "def f():\n    try:\n        g()\n    except ValueError as exc:\n"
        "        raise DomainError('нет') from exc\n"
    )
    assert checker.check_handlers(FAKE_PATH, _tree(source)) == []


def test_random_in_runtime_caught() -> None:
    found = checker.check_imports(FAKE_PATH, _tree("import random\n"), layer="domain")
    assert [f.rule for f in found] == ["Н2"]


def test_layer_violation_caught() -> None:
    source = "from interior.adapters.catalog_memory import InMemoryCatalogRepository\n"
    found = checker.check_imports(FAKE_PATH, _tree(source), layer="domain")
    assert [f.rule for f in found] == ["Н9"]
    assert "adapters" in found[0].message


@pytest.mark.parametrize("layer", ["domain"])
def test_reverse_import_of_interfaces_caught(layer: str) -> None:
    source = "from interior.interfaces.cli import main\n"
    found = checker.check_imports(FAKE_PATH, _tree(source), layer=layer)
    assert [f.rule for f in found] == ["Н9"]
    assert "interfaces" in found[0].message


def test_heavy_dependency_in_core_caught() -> None:
    found = checker.check_imports(FAKE_PATH, _tree("import ortools\n"), layer="application")
    assert [f.rule for f in found] == ["Н9"]


def test_blender_script_must_be_stdlib_only() -> None:
    found = checker.check_imports(FAKE_PATH, _tree("import pydantic\n"), layer="render")
    assert [f.rule for f in found] == ["Н10"]


def test_marker_without_task_caught() -> None:
    found = checker.check_markers(FAKE_PATH, "x = 1  # TODO разобраться\n")
    assert [f.rule for f in found] == ["Н5"]
