"""`verify` проверяет код того дерева, из которого запущен (H-006).

Editable-установка пакета привязана к одному каталогу: из любого worktree
`import interior` разрешался в основное дерево, и зелёный `verify` в worktree
говорил о чужом коде. Здесь `tasks.py` запускается подпроцессом из временной
копии дерева, чтобы проверить два свойства: пакет берётся из `src/` копии, а
если разрешился в чужой каталог — шаг падает и называет оба пути.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from tools_import import load_file

from runner_copy import copy_runner

ROOT = Path(__file__).resolve().parents[2]


def _load_tasks() -> Any:
    return load_file(ROOT / "tasks.py", "tasks_under_test")


def _make_tree(tmp_path: Path, *, with_package: bool) -> Path:
    """Копия дерева: только `tasks.py` и (по желанию) пустой пакет `src/interior`.

    Полное дерево не нужно — проверяется разрешение импорта, а не тесты.
    """
    tree = tmp_path / "tree"
    (tree / "src").mkdir(parents=True)
    copy_runner(tree)
    if with_package:
        pkg = tree / "src" / "interior"
        pkg.mkdir()
        (pkg / "__init__.py").write_text("", encoding="utf-8")
    return tree


def _run_tree_check(tree: Path, **env_extra: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", **env_extra}
    return subprocess.run(
        [sys.executable, "tasks.py", "tree"],
        cwd=tree,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def test_tree_check_fails_loudly_when_package_is_foreign(tmp_path: Path) -> None:
    # Копия без пакета, а в окружении лежит чужой `interior` — как при editable-
    # установке в другой каталог. Шаг обязан упасть и назвать оба пути.
    tree = _make_tree(tmp_path, with_package=False)
    foreign = tmp_path / "foreign" / "interior"
    foreign.mkdir(parents=True)
    (foreign / "__init__.py").write_text("", encoding="utf-8")
    result = _run_tree_check(tree, PYTHONPATH=str(tmp_path / "foreign"))
    assert result.returncode != 0, result.stdout + result.stderr
    output = result.stdout + result.stderr
    assert str((tree / "src").resolve()) in output, output
    assert str((foreign / "__init__.py").resolve()) in output, output


def test_every_step_gets_own_src_first_in_pythonpath() -> None:
    tasks = _load_tasks()
    env = tasks.build_env()
    own_src = str(tasks.ROOT / "src")
    assert env["PYTHONPATH"].split(os.pathsep)[0] == own_src
    assert env["PYTHONUTF8"] == "1"


# --- F-087: инструменты шагов из чужого окружения названы ---------------------
#
# `verify` в worktree при PATH на `.venv` основного дерева гонял тесты его
# python'ом и его плагинами: `--timeout` (H-037) был «unrecognized arguments»,
# хотя в `.venv` worktree плагин стоял. Шаг «код своего дерева» проверял только
# пакет, не интерпретатор. Пока — предупреждение; решение об адресации
# инструментов — владельца.


def _fake_tool_dir(folder: Path, names: tuple[str, ...]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        path = folder / (f"{name}.exe" if os.name == "nt" else name)
        path.write_text("", encoding="utf-8")
        path.chmod(0o755)
    return folder


def test_tools_outside_own_venv_are_named(tmp_path: Path) -> None:
    tasks = _load_tasks()
    root = tmp_path / "tree"
    _fake_tool_dir(root / ".venv" / "Scripts", ())
    foreign = _fake_tool_dir(tmp_path / "other" / "Scripts", ("pytest", "ruff", "mypy"))
    notes = tasks.tool_origin_notes(root, {"PATH": str(foreign), "PATHEXT": ".EXE"})
    assert len(notes) == 3
    assert all("F-087" in note for note in notes)
    assert any("pytest" in note and str(foreign) in note for note in notes)


# --- H-008: выборочный прогон через `tasks.py test <аргументы pytest>` -------
#
# После H-006 `verify` проверял код своего дерева, а `uv run pytest tests/domain`
# из RUNBOOK — по-прежнему код основного: подстановка `PYTHONPATH` жила только
# в `tasks.py`. Аргументы после `test` уходят в тот же подпроцесс с тем же
# окружением, контроль дерева остаётся первым, порог покрытия не применяется.

_OWN_TREE_TEST = '''\
"""Тест-заглушка: пакет должен разрешиться в `src/` этого же дерева."""

from pathlib import Path

import interior


def test_package_is_from_own_tree() -> None:
    tree = Path(__file__).resolve().parents[2]
    assert Path(interior.__file__).resolve().is_relative_to(tree / "src")
'''

_MUST_NOT_RUN_TEST = """\
def test_must_not_be_collected() -> None:
    raise AssertionError("этот файл не запрашивали — выборочный прогон запустил лишнее")
"""


def _make_tree_with_tests(tmp_path: Path) -> Path:
    """Копия дерева с пакетом и двумя тестовыми файлами: один запрашивается,
    второй обязан остаться незапущенным."""
    tree = _make_tree(tmp_path, with_package=True)
    domain = tree / "tests" / "domain"
    domain.mkdir(parents=True)
    (domain / "test_geometry.py").write_text(_OWN_TREE_TEST, encoding="utf-8")
    (domain / "test_other.py").write_text(_MUST_NOT_RUN_TEST, encoding="utf-8")
    return tree


def _run_tasks(tree: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    return subprocess.run(
        [sys.executable, "tasks.py", *args],
        cwd=tree,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def test_selected_file_runs_from_own_tree_without_coverage_floor(tmp_path: Path) -> None:
    # Критерий приёмки карточки: ровно этот файл, код своего дерева, exit 0,
    # одна строка о том, что покрытие не считается, и никакого порога.
    tree = _make_tree_with_tests(tmp_path)
    result = _run_tasks(tree, "test", "tests/domain/test_geometry.py")
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "1 passed" in output, output
    assert "test_must_not_be_collected" not in output, output
    assert "покрытие не считается" in output, output
    assert "Required test coverage" not in output, output
    assert "--cov" not in output, output
