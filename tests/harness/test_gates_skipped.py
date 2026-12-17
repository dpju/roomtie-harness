"""Шлюз, пропущенный целиком, красит `verify`; пропуски прогона названы по причине (H-022).

Находка F-063: worktree собран без extras `manual` и `export`, модуль
`tests/gates/test_m2_scenarios.py` пропущен `importorskip` на импорте, а
`verify` зелёный — «N skipped» в итоге pytest сливается со штатными пропусками
по данным. Проверка `tools/check_gates.py` читает JUnit-отчёт шага pytest и:

* шлюз `tests/gates/*`, пропущенный при сборе или по зависимостям, — красный с
  именем модуля, причиной и командой установки;
* пропуск по данным (`fixture_required` без `INTERIOR_DATA_DIR`) — остаётся
  пропуском и назван как «данные»;
* итог называет число пропусков с разбивкой по причине.

Здесь — подложное дерево с модулями-образцами на каждый случай: один прогон
pytest даёт отчёт, проверка запускается на разных каталогах шлюзов.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from tools_import import load_file, tool

ROOT = Path(__file__).resolve().parents[2]
CHECKER = ROOT / "tools" / "check_gates.py"


def _load(name: str, relative: str) -> Any:
    return load_file(ROOT / relative, name)


gates = tool("tools/check_gates.py")
tasks = _load("tasks_gates_test", "tasks.py")


# --- подложное дерево -----------------------------------------------------------

EXTRAS_SKIP = (
    "import pytest\n"
    'pytest.importorskip("no_such_package_h022", reason="extra `export` не установлен")\n'
    "\n\ndef test_fills() -> None:\n    pass\n"
)
"""Ровно случай F-063: заголовок модуля, пакета extra нет — модуль пропущен при сборе."""

BARE_SKIP = (
    "import pytest\n"
    'pytest.importorskip("no_such_package_h022")\n'
    "\n\ndef test_fills() -> None:\n    pass\n"
)
"""Тот же пропуск без причины: extra не назван — команда установки общая."""

DATA_SKIP = (
    "import pytest\n\n\n"
    "@pytest.fixture\n"
    "def client_data_dir() -> str:\n"
    '    pytest.skip("INTERIOR_DATA_DIR не задан: реальные данные недоступны")\n'
    "\n\n@pytest.mark.fixture_required\n"
    "def test_plan_01(client_data_dir: str) -> None:\n    pass\n"
    "\n\n@pytest.mark.fixture_required\n"
    "def test_plan_02(client_data_dir: str) -> None:\n    pass\n"
)
"""Все тесты модуля пропущены по данным — решение владельца о данных, не красный."""

MARK_SKIP = (
    "import pytest\n\n"
    'pytestmark = pytest.mark.skip(reason="шлюз временно отключён")\n'
    "\n\ndef test_fills() -> None:\n    pass\n"
)
"""Пометка на уровне модуля: тесты есть в отчёте, но все пропущены не по данным."""

MIXED = (
    "import pytest\n\n\n"
    "def test_synthetic() -> None:\n    pass\n"
    '\n\n@pytest.mark.skip(reason="каталог данных D:/нет не найден")\n'
    "def test_plan_01() -> None:\n    pass\n"
    '\n\n@pytest.mark.skip(reason="git не найден в PATH")\n'
    "def test_git() -> None:\n    pass\n"
    '\n\n@pytest.mark.xfail(reason="F-000: эталон ждёт решения", strict=True)\n'
    "def test_known_defect() -> None:\n    raise AssertionError\n"
)
"""Исполненный шлюз: один тест прошёл, пропуски по данным и по прочей причине,
ожидаемое падение исполнено — не пропуск, хотя junit пишет его элементом `skipped`."""

INDIVIDUAL_EXTRAS = (
    "import pytest\n\n\n"
    "def test_synthetic() -> None:\n    pass\n"
    "\n\ndef test_plan_01() -> None:\n"
    '    pytest.importorskip("no_such_package_h022", reason="extra `parser` не установлен")\n'
)
"""Пропуск одного теста шлюза по зависимости — тоже не данные, тоже красный."""

SAMPLES: dict[str, str] = {
    "gate_extras": EXTRAS_SKIP,
    "gate_bare": BARE_SKIP,
    "gate_data": DATA_SKIP,
    "gate_mark": MARK_SKIP,
    "gate_mixed": MIXED,
    "gate_individual": INDIVIDUAL_EXTRAS,
}

PYPROJECT = (
    "[project]\nname = 'sample'\nversion = '0'\n\n"
    "[project.optional-dependencies]\n"
    "parser = ['pdfplumber']\nexport = ['openpyxl']\nmanual = ['pyyaml']\n\n"
    "[tool.pytest.ini_options]\naddopts = '-q'\n"
    "markers = ['fixture_required: тест требует реального файла']\n"
)


@pytest.fixture(scope="module")
def sample_tree(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Дерево с модулями-образцами и один прогон pytest с JUnit-отчётом."""
    tree = tmp_path_factory.mktemp("gates_tree")
    (tree / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    for folder, source in SAMPLES.items():
        target = tree / "tests" / folder
        target.mkdir(parents=True)
        # Имена модулей разные: одноимённые файлы в каталогах без `__init__.py`
        # pytest не собирает («import file mismatch»).
        (target / f"test_{folder}.py").write_text(source, encoding="utf-8")
    env = {**os.environ, "PYTHONUTF8": "1"}
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "no:cacheprovider",
            f"--junitxml={gates.DEFAULT_REPORT}",
            "tests",
        ],
        cwd=tree,
        env=env,
        capture_output=True,
        check=False,
    )
    assert (tree / gates.DEFAULT_REPORT).is_file(), "pytest не записал JUnit-отчёт"
    return tree


def _run(tree: Path, folder: str, *extra: str) -> subprocess.CompletedProcess[str]:
    """Шаг `verify` подпроцессом — так, как его зовёт `tasks.py`; отчёт не удаляется."""
    return subprocess.run(
        [
            sys.executable,
            str(CHECKER),
            "--root",
            str(tree),
            "--gates",
            f"tests/{folder}",
            "--keep",
            *extra,
        ],
        cwd=tree,
        env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


# --- критерий приёмки: пропуск шлюза красный -------------------------------------


def test_gate_skipped_on_import_is_red_with_module_and_install_command(sample_tree: Path) -> None:
    result = _run(sample_tree, "gate_extras")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "tests/gate_extras/test_gate_extras.py" in result.stdout
    assert "extra `export` не установлен" in result.stdout
    assert "uv sync --extra export" in result.stdout


# --- критерий приёмки: пропуск по данным не красный ------------------------------


def test_gate_skipped_for_missing_data_is_green_and_named_data(sample_tree: Path) -> None:
    result = _run(sample_tree, "gate_data")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "данные" in result.stdout
    assert "tests/gate_data/test_gate_data.py" in result.stdout


def test_executed_gate_with_mixed_skips_is_green_and_breaks_skips_down(
    sample_tree: Path,
) -> None:
    result = _run(sample_tree, "gate_mixed")
    assert result.returncode == 0, result.stdout + result.stderr
    # Разбивка считается по всему отчёту, не только по шлюзам: четыре образца
    # дают данные (2 + 1), extras (1 + 1 + 1) и прочее (1 git + 1 пометка).
    assert re.search(r"пропус\w*:\s*8", result.stdout), result.stdout
    assert re.search(r"данные\D*3", result.stdout), result.stdout
    assert re.search(r"extras\D*3", result.stdout), result.stdout
    assert re.search(r"прочее\D*2", result.stdout), result.stdout
    assert "git не найден в PATH" in result.stdout, "прочая причина печатается дословно"
    assert "F-000" not in result.stdout, "xfail — исполненный тест, а не пропуск"
    assert "tests/gate_mixed/test_gate_mixed.py: тестов 4, исполнено 2" in result.stdout


# --- отчёт как источник ----------------------------------------------------------


def test_gate_absent_from_report_is_red(sample_tree: Path) -> None:
    # Модуль есть на диске, но ни одного его теста в отчёте нет: дезелект,
    # чужой `--ignore` или опечатка в пути — шлюз не исполнялся.
    (sample_tree / "tests" / "gate_absent").mkdir()
    (sample_tree / "tests" / "gate_absent" / "test_gate_absent.py").write_text(
        "def test_x() -> None:\n    pass\n", encoding="utf-8"
    )
    result = _run(sample_tree, "gate_absent")
    assert result.returncode == 1, result.stdout
    assert "tests/gate_absent/test_gate_absent.py" in result.stdout
    assert "не исполнялся" in result.stdout


# --- прогон, оборванный INTERNALERROR (H-044, F-092) ------------------------------

INTERNAL_ERROR_REPORT = """\
<?xml version="1.0" encoding="utf-8"?><testsuites name="pytest tests"><testsuite name="pytest" \
errors="1" failures="0" skipped="0" tests="2" time="13.656"><testcase \
classname="tests.gates.test_gate" name="test_runs" time="0.001" /><testcase time="0.000" \
/><testcase classname="pytest" name="internal" time="0.000"><error message="internal error">\
Traceback (most recent call last):
  File "xdist\\dsession.py", line 163, in loop_once
    call(**kwargs)
KeyError: '&lt;WorkerController gw11&gt;'</error></testcase></testsuite></testsuites>
"""
"""JUnit-отчёт прогона, оборванного INTERNALERROR в контроллере xdist (pytest 9.1,
pytest-xdist 3.8; снят 31 октября 2026, трассировка сокращена). Две записи
рядом: `pytest::internal` с трассировкой и `<testcase time="0.000" />` без
`classname` и `name` — тест, на котором прогон оборвался. На второй
`_module_path` падал `ValueError: WindowsPath('.') has an empty name` (F-092)."""


def test_report_is_consumed_so_a_stale_one_cannot_pass_the_next_run(
    sample_tree: Path, tmp_path: Path
) -> None:
    # Без `--keep` отчёт удаляется: упавший до записи pytest оставит шаг без
    # отчёта, а не с прошлогодним зелёным.
    copy = tmp_path / "junit.xml"
    shutil.copy(sample_tree / gates.DEFAULT_REPORT, copy)
    args = ["--root", str(sample_tree), "--gates", "tests/gate_mixed", "--report", str(copy)]
    assert gates.main(args) == 0
    assert not copy.exists()
    assert (sample_tree / gates.DEFAULT_REPORT).exists(), "общий отчёт модуля не тронут"


# --- классификация причин --------------------------------------------------------


def test_reason_classification() -> None:
    for reason, kind in [
        ("INTERIOR_DATA_DIR не задан: реальные данные недоступны", gates.DATA),
        ("каталог данных D:/x не найден", gates.DATA),
        ("файла plan-01.pdf нет: план не принят в хранилище", gates.DATA),
        ("fixtures/cards/manifest.json пуст: настоящих карточек ещё нет", gates.DATA),
        ("plan-01: эталон мест не объявлен в манифесте", gates.DATA),
        ("extra `manual` не установлен", gates.EXTRAS),
        ("could not import 'yaml': No module named 'yaml'", gates.EXTRAS),
        ("git не найден в PATH", gates.OTHER),
    ]:
        assert gates.classify(reason) == kind


def test_extras_named_in_reason_must_exist_in_pyproject() -> None:
    known = frozenset({"manual", "export"})
    assert gates.extras_in("extra `manual` не установлен", known) == ["manual"]
    assert gates.extras_in("extra `nosuch` не установлен", known) == []
    assert gates.install_command(["manual", "export"]) == "uv sync --extra manual --extra export"
    assert gates.install_command([]) == "uv sync --all-extras"


# --- проводка в tasks.py ---------------------------------------------------------


def _steps(group: str) -> list[Any]:
    return list(tasks.GROUPS[group])


@pytest.mark.parametrize("group", ["verify"])
def test_pytest_writes_the_report_and_the_gate_step_reads_the_same_file(group: str) -> None:
    steps = _steps(group)
    pytest_steps = [cmd for _, cmd in steps if not callable(cmd) and cmd[0] == "pytest"]
    assert len(pytest_steps) == 1, steps
    flags = [arg for arg in pytest_steps[0] if arg.startswith("--junitxml=")]
    assert flags == [f"--junitxml={tasks.TEST_REPORT}"], pytest_steps[0]
    gate_steps = [cmd for _, cmd in steps if not callable(cmd) and "tools/check_gates.py" in cmd]
    assert len(gate_steps) == 1, steps
    assert gate_steps[0][gate_steps[0].index("--report") + 1] == tasks.TEST_REPORT
    assert tasks.TEST_REPORT == gates.DEFAULT_REPORT


TEMPLATE = ROOT / "docs" / "HANDOFF-TEMPLATE.md"
GATES_DIR = ROOT / "tests" / "gates"
UV_SYNC = re.compile(r"uv sync((?:\s+--(?:all-extras|extra\s+\w+))*)")
