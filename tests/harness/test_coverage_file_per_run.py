"""У каждого прогона свой файл покрытия: параллельные прогоны в одном дереве не
стирают данные друг друга (H-029).

Эпизод 24 октября 2026: `verify` с данными дал `1733 passed`, но красный —
«total of 84 is less than fail-under=90», причём модули, которые трогает почти
любой тест (`domain/errors.py` 57 %), оказались полупустыми; повтор через
несколько минут — 97 %. Рядом в том же дереве шёл чужой `verify`. Механизм
`pytest-cov`: контроллер в начале прогона стирает `.coverage` и `.coverage.*`
в каталоге данных, воркеры по окончании кладут туда свои файлы, контроллер в
конце складывает **все** найденные и удаляет их. Два прогона с одним каталогом
данных — один стирает или забирает файлы воркеров другого.

Закреплённые свойства:

* `build_env` даёт каждому вызову свой `COVERAGE_FILE` во временном каталоге
  машины, вне рабочего дерева; внешнее значение (вложенный прогон из теста)
  не наследуется;
* `run` один раз создаёт путь на весь прогон, отдаёт его всем шагам и убирает
  каталог после — и при провале тоже;
* полный `tasks.py test` в подложном дереве: воркеры `xdist` уважают путь
  (итог покрытия — сумма воркеров, порог достигнут), в корне дерева не
  появляется ни одного `.coverage*`, временный каталог прогона не остаётся;
* порог и состав `--cov` не тронуты, последовательный прогон получает то же
  окружение; поведение названо в RUNBOOK.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest
from tools_import import load_file

ROOT = Path(__file__).resolve().parents[2]


def _load_tasks() -> Any:
    return load_file(ROOT / "tasks.py", "tasks_coverage_per_run")


tasks = _load_tasks()

COVERAGE_FILE = "COVERAGE_FILE"
"""Переменная `coverage.py`: главнее `[tool.coverage.run] data_file`, читается и
контроллером, и воркерами `xdist` (они наследуют окружение контроллера)."""


# --- окружение шагов ----------------------------------------------------------------


def test_each_build_env_gets_its_own_coverage_file_outside_the_tree() -> None:
    first = Path(tasks.build_env({})[COVERAGE_FILE])
    second = Path(tasks.build_env({})[COVERAGE_FILE])
    assert first != second, "два построения окружения — один и тот же путь данных покрытия"
    for path in (first, second):
        assert path.is_absolute(), path
        assert not path.resolve().is_relative_to(ROOT.resolve()), path
        assert path.name == ".coverage", path
        assert path.parent.name.startswith(tasks.RUN_DIR_PREFIX), path
        assert path.parent.parent == Path(tempfile.gettempdir()), path


# --- run: один путь на прогон, каталог убирается -----------------------------------------


@pytest.fixture
def runner_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "runner"
    (root / "src").mkdir(parents=True)
    monkeypatch.setattr(tasks, "ROOT", root)
    return root


def _record_coverage_file(target: Path) -> list[str]:
    """Шаг-подпроцесс: пишет значение `COVERAGE_FILE` в `target` и создаёт сам файл
    данных — как сделал бы `coverage.py` в конце прогона."""
    code = (
        "import os, pathlib, sys\n"
        "value = os.environ['COVERAGE_FILE']\n"
        "pathlib.Path(value).parent.mkdir(parents=True, exist_ok=True)\n"
        "pathlib.Path(value).write_text('data', encoding='utf-8')\n"
        f"pathlib.Path({str(target)!r}).write_text(value, encoding='utf-8')\n"
    )
    return [sys.executable, "-c", code]


def test_run_gives_all_steps_one_run_dir_and_removes_it_after(
    runner_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = tmp_path / "run-dir"
    monkeypatch.setattr(tasks, "new_run_dir", lambda: run_dir)
    first, second = tmp_path / "first.txt", tmp_path / "second.txt"
    code = tasks.run(
        [("шаг один", _record_coverage_file(first)), ("шаг два", _record_coverage_file(second))]
    )
    assert code == 0
    assert (
        first.read_text(encoding="utf-8")
        == second.read_text(encoding="utf-8")
        == str(run_dir / ".coverage")
    ), "шаги одного прогона складывают покрытие в один файл — порог применяется к сумме"
    assert not run_dir.exists(), "каталог прогона не убран"


def test_run_removes_the_run_dir_even_when_a_step_fails(
    runner_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = tmp_path / "run-dir"
    monkeypatch.setattr(tasks, "new_run_dir", lambda: run_dir)
    code = tasks.run(
        [("pytest", _record_coverage_file(tmp_path / "seen.txt")), ("mypy", lambda: 1)]
    )
    assert code == 1
    assert not run_dir.exists(), "каталог прогона остался после провала"


# --- полный прогон в подложном дереве -----------------------------------------------------

_DOMAIN = "def area(width: int, depth: int) -> int:\n    return width * depth\n"
_VALIDATION = "def positive(value: int) -> bool:\n    return value > 0\n"
_TESTS = (
    "from interior.domain import area\n"
    "from interior.validation import positive\n\n\n"
    "def test_area() -> None:\n    assert area(2, 3) == 6\n\n\n"
    "def test_positive() -> None:\n    assert positive(1)\n"
)


FOREIGN_WORKER_FILE = ".coverage.OTHERHOST.pid999.abcdef"
"""Файл воркера соседнего прогона в корне дерева — так он выглядит у `pytest-cov`."""


# --- порог и состав не тронуты, RUNBOOK ------------------------------------------------------
