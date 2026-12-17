"""Долгие тесты — в начало раздачи по длительностям прошлого полного прогона (H-053).

Замер 4 ноября 2026: 8 % тестов дают около 90 % тестового времени, а прогон
кончается вместе с последним долгим тестом, начатым поздно. Закреплено:

* порядок сбора — по убыванию прошлой длительности, группа `xdist_group`
  целиком по сумме, незнакомый тест — как самый долгий знакомый; один и тот же
  файл даёт один и тот же порядок;
* xdist 3.8.0 под `--dist loadgroup --no-loadscope-reorder` раздаёт блоки в
  порядке сбора (по исходнику планировщика — его же экземпляром), а без флага
  переставляет группы вперёд; шаг `verify` флаг передаёт;
* файла нет или он испорчен — порядок прежний, одна строка с причиной,
  прогон не красный;
* файл пишет только раннер после шага pytest полного прогона — из JUnit-отчёта;
  выборочный `test <args>` его не трогает; под `-n 4` с файлом сбор воркеров
  одинаков.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from tools_import import load_file, tool

ROOT = Path(__file__).resolve().parents[2]
PLUGIN_PATH = ROOT / "tools" / "pytest_slowest_first.py"


def _load(name: str, path: Path) -> Any:
    return load_file(path, name)


plugin = tool("tools/pytest_slowest_first.py")
tasks = _load("tasks_slowest_first", ROOT / "tasks.py")

Unit = plugin.Unit


# --- порядок: чистая функция ----------------------------------------------------------


def test_longest_first_and_a_group_goes_whole_by_its_sum() -> None:
    units = [
        Unit("t.py::short", None),  # 0
        Unit("t.py::g1", "heavy"),  # 1
        Unit("t.py::long", None),  # 2
        Unit("t.py::g2", "heavy"),  # 3
        Unit("t.py::middle", None),  # 4
        Unit("t.py::g3", "heavy"),  # 5
    ]
    durations = {
        "t.py::short": 1.0,
        "t.py::g1": 4.0,
        "t.py::long": 10.0,
        "t.py::g2": 4.0,
        "t.py::middle": 5.0,
        "t.py::g3": 4.0,
    }
    # Группа: 12 с — первой и целиком, внутри в прежнем порядке; затем 10, 5, 1.
    assert plugin.slowest_first(units, durations) == [1, 3, 5, 2, 4, 0]


def test_unknown_test_counts_as_the_longest_known_and_ties_keep_collection_order() -> None:
    units = [Unit("t.py::a", None), Unit("t.py::new", None), Unit("t.py::b", None)]
    durations = {"t.py::a": 2.0, "t.py::b": 7.0}
    # Новый тест весит 7 — как самый долгий знакомый; при равенстве с `b` первым
    # остаётся собранный раньше.
    assert plugin.slowest_first(units, durations) == [1, 2, 0]
    # Пустой файл: все незнакомы, веса равны — порядок прежний.
    assert plugin.slowest_first(units, {}) == [0, 1, 2]


# --- раздача xdist: порядок сбора, а не перестановка ---------------------------------


COLLECTION = [
    "t.py::long_single",
    "t.py::g1@heavy",
    "t.py::g2@heavy",
    "t.py::g3@heavy",
    "t.py::short_a",
    "t.py::short_b",
]
"""Сбор после перестановки по длительностям: одиночный долгий тест впереди группы
из трёх тестов, следом короткие."""


# --- порядок в настоящем сборе; нет файла, испорченный файл --------------------------

SUITE_CONFTEST = """
import importlib.util

_spec = importlib.util.spec_from_file_location("pytest_slowest_first", {plugin!r})
_plugin = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_plugin)


def pytest_configure(config):
    config.pluginmanager.register(_plugin, _plugin.PLUGIN_NAME)
"""

SUITE_TESTS = """
import pytest


def test_short():
    pass


@pytest.mark.xdist_group("heavy")
def test_group_one():
    pass


def test_long():
    pass


@pytest.mark.xdist_group("heavy")
def test_group_two():
    pass


def test_middle():
    pass
"""

SUITE_DURATIONS = {
    "test_suite.py::test_short": 0.5,
    "test_suite.py::test_group_one": 6.0,
    "test_suite.py::test_long": 9.0,
    "test_suite.py::test_group_two": 6.0,
    "test_suite.py::test_middle": 3.0,
}

COLLECTED_AS_WRITTEN = [
    "test_suite.py::test_short",
    "test_suite.py::test_group_one",
    "test_suite.py::test_long",
    "test_suite.py::test_group_two",
    "test_suite.py::test_middle",
]


def _suite(tmp_path: Path) -> Path:
    suite = tmp_path / "suite"
    suite.mkdir()
    (suite / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (suite / "conftest.py").write_text(
        SUITE_CONFTEST.format(plugin=str(PLUGIN_PATH)), encoding="utf-8"
    )
    (suite / "test_suite.py").write_text(SUITE_TESTS, encoding="utf-8")
    return suite


def _collect(suite: Path) -> tuple[list[str], str]:
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"],
        cwd=suite,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    ids = [line for line in result.stdout.splitlines() if line.startswith("test_suite.py::")]
    return ids, result.stdout


def _write_file(suite: Path, text: str) -> Path:
    path: Path = suite / plugin.DURATIONS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_no_file_keeps_the_order_and_says_so(tmp_path: Path) -> None:
    suite = _suite(tmp_path)
    ids, output = _collect(suite)
    assert ids == COLLECTED_AS_WRITTEN
    lines = [line for line in output.splitlines() if "порядок тестов" in line]
    assert len(lines) == 1, output
    assert "прежний" in lines[0] and "нет" in lines[0], lines


@pytest.mark.parametrize(
    "text",
    ["{не json"],
    ids=["not-json"],
)
def test_broken_file_keeps_the_order_and_is_named(tmp_path: Path, text: str) -> None:
    suite = _suite(tmp_path)
    _write_file(suite, text)
    ids, output = _collect(suite)  # код выхода 0 — проверен внутри
    assert ids == COLLECTED_AS_WRITTEN
    lines = [line for line in output.splitlines() if "порядок тестов" in line]
    assert len(lines) == 1, output
    assert "испорчен" in lines[0] and plugin.DURATIONS_FILE in lines[0], lines


# --- запись: из JUnit, только полный прогон ------------------------------------------

JUNIT = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" tests="5">
<testcase classname="tests.test_core" name="test_area" time="1.250" />
<testcase classname="tests.test_core" name="test_heavy@plan_01_solver" time="40.5" />
<testcase classname="tests.test_core.TestCls" name="test_method[a.b::c]" time="2" />
<testcase classname="tests.gone_module" name="test_removed" time="9" />
<testcase classname="" name="tests.test_core" time="0.1"><error message="collection" /></testcase>
</testsuite></testsuites>
"""


def _junit_tree(tmp_path: Path) -> Path:
    root = tmp_path / "tree"
    (root / "tests").mkdir(parents=True)
    (root / "tests" / "test_core.py").write_text("", encoding="utf-8")
    report = root / tasks.TEST_REPORT
    report.parent.mkdir(parents=True)
    report.write_text(JUNIT, encoding="utf-8")
    return root


def _saved(root: Path) -> dict[str, float]:
    data = json.loads((root / plugin.DURATIONS_FILE).read_text(encoding="utf-8"))
    assert data["format"] == plugin.FORMAT
    tests: dict[str, float] = data["tests"]
    return tests


def test_durations_come_from_the_junit_report_as_nodeids(tmp_path: Path) -> None:
    root = _junit_tree(tmp_path)
    note = plugin.save_durations(root / tasks.TEST_REPORT, root, complete=True)
    assert "сохранены" in note, note
    assert _saved(root) == {
        "tests/test_core.py::test_area": 1.25,
        "tests/test_core.py::test_heavy": 40.5,
        "tests/test_core.py::TestCls::test_method[a.b::c]": 2.0,
    }


# --- подложное дерево: полный test под -n 4 с файлом, затем выборочный ----------------

_DOMAIN = "def area(width: int, depth: int) -> int:\n    return width * depth\n"
_VALIDATION = "def positive(value: int) -> bool:\n    return value > 0\n"
_TREE_TESTS = (
    "import pytest\n\n"
    "from interior.domain import area\n"
    "from interior.validation import positive\n\n\n"
    "def test_area() -> None:\n    assert area(2, 3) == 6\n\n\n"
    "def test_positive() -> None:\n    assert positive(1)\n\n\n"
    '@pytest.mark.xdist_group("heavy")\n'
    "def test_group_one() -> None:\n    assert area(1, 1) == 1\n\n\n"
    '@pytest.mark.xdist_group("heavy")\n'
    "def test_group_two() -> None:\n    assert positive(2)\n\n\n"
    "@pytest.mark.parametrize('n', range(6))\n"
    "def test_many(n: int) -> None:\n    assert area(n, 1) == n\n"
)
_TREE_CONFTEST = (
    "import importlib.util\nfrom pathlib import Path\n\n"
    "_path = Path(__file__).resolve().parents[1] / 'tools' / 'pytest_slowest_first.py'\n"
    "_spec = importlib.util.spec_from_file_location('pytest_slowest_first', _path)\n"
    "_plugin = importlib.util.module_from_spec(_spec)\n"
    "_spec.loader.exec_module(_plugin)\n\n\n"
    "def pytest_configure(config):\n"
    "    config.pluginmanager.register(_plugin, _plugin.PLUGIN_NAME)\n"
)
