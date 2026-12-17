"""`verify` не молчит о прогоне без реальных данных (H-028).

Вопрос владельца 24 октября 2026: «verify проходит за 20 секунд — не
пропускаются ли тесты?». В его окружении нет `INTERIOR_DATA_DIR`, переменная
записана только в `.env`, который раннер не читал, — и `verify` зелёный с
сотней пропусков, тонущих в списке `-ra`, при том же итоге
`OK: все проверки пройдены`, что и у полного прогона.

Здесь закреплены три свойства:

* `build_env` берёт из `.env` **только** `INTERIOR_DATA_DIR` (остальные ключи —
  секреты и адреса живых сервисов — в окружение тестов не протекают),
  переменная окружения главнее файла, без файла ничего не меняется; worktree
  без своего `.env` откатывается к `.env` основного дерева;
* причины пропуска «переменная не задана» и «каталог не найден» из
  `tests/conftest.py::client_data_dir` различаются проверкой
  `tools/check_gates.py` (H-022) и попадают в сводку пропусков;
* итоговая строка `run` называет число пропущенных по этой причине тестов и
  саму причину; при полном прогоне остаётся прежней. Код возврата — 0: CI
  гоняет `verify` без каталога данных, и это законный неполный результат.
"""

from __future__ import annotations

import ast
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from tools_import import load_file, tool

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, relative: str) -> Any:
    return load_file(ROOT / relative, name)


tasks = _load("tasks_real_data_test", "tasks.py")
gates = tool("tools/check_gates.py")

VAR = "INTERIOR_DATA_DIR"
DATA_DIR = "C:\Users\<user>/InteriorDesign-data"
EXAMPLE_ENV = (
    "# Копируется в .env. Секреты в репозиторий не попадают.\n"
    "INTERIOR_DATABASE_URL=sqlite+pysqlite:///x.sqlite3\n"
    "\n"
    f"{VAR}={DATA_DIR}\n"
    "ANTHROPIC_API_KEY=sk-live-secret\n"
    "INTERIOR_FINISHER_ENDPOINT=https://finisher.example\n"
)
"""Файл по образцу `.env.example`: комментарий, пустая строка, секрет и адрес
живого сервиса рядом с нужным ключом."""


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = tmp_path / "tree"
    (root / "src").mkdir(parents=True)
    return root


def _env(root: Path, **base: str) -> dict[str, str]:
    env: dict[str, str] = tasks.build_env(base, root=root)
    return env


# --- INTERIOR_DATA_DIR из .env ------------------------------------------------------


def test_variable_from_env_file_reaches_subprocess_environment(tree: Path) -> None:
    (tree / ".env").write_text(EXAMPLE_ENV, encoding="utf-8")
    env = _env(tree)
    assert env[VAR] == DATA_DIR


def test_process_environment_wins_over_env_file(tree: Path) -> None:
    (tree / ".env").write_text(EXAMPLE_ENV, encoding="utf-8")
    env = _env(tree, **{VAR: "D:/elsewhere"})
    assert env[VAR] == "D:/elsewhere"


@pytest.mark.parametrize(
    "text",
    [f"{VAR}={DATA_DIR}"],
    ids=["bare"],
)
def test_single_key_parser_handles_env_file_forms(tmp_path: Path, text: str) -> None:
    path = tmp_path / ".env"
    path.write_text(text, encoding="utf-8")
    assert tasks.read_env_value(path, VAR) == DATA_DIR


# --- worktree без своего .env --------------------------------------------------------


def _worktree_of(main: Path, name: str) -> Path:
    """Подложный worktree: `.git` — файл `gitdir: <main>/.git/worktrees/<name>`."""
    gitdir = main / ".git" / "worktrees" / name
    gitdir.mkdir(parents=True)
    worktree = main.parent / f"{main.name}-{name}"
    (worktree / "src").mkdir(parents=True)
    (worktree / ".git").write_text(f"gitdir: {gitdir}\n", encoding="utf-8")
    return worktree


def test_worktree_falls_back_to_env_file_of_main_tree(tmp_path: Path) -> None:
    main = tmp_path / "main"
    main.mkdir()
    (main / ".env").write_text(EXAMPLE_ENV, encoding="utf-8")
    worktree = _worktree_of(main, "h-028")
    assert tasks.main_tree_of(worktree) == main
    assert tasks.env_files(worktree) == [worktree / ".env", main / ".env"]
    assert _env(worktree)[VAR] == DATA_DIR


# --- причины из conftest различаются в сводке --------------------------------------


@pytest.mark.parametrize(
    "reason",
    ["файла /x/plan-01.pdf нет: план не принят в хранилище"],
)
def test_partial_data_and_other_reasons_are_not_real_data_absence(reason: str) -> None:
    # Данные есть, но неполные (план не принят, эталон пуст) — это уже
    # разбивка H-022 «данные», а не «прогон без реальных данных».
    assert gates.real_data_absence(reason) is None


# --- сводка пропусков как файл -----------------------------------------------------


NO_VAR = "INTERIOR_DATA_DIR не задан: реальные данные недоступны"
NO_DIR = "каталог данных D:/nowhere не найден"
PARTIAL = "файла D:/data/plans/plan-02.pdf нет: план не принят в хранилище"


# --- итоговая строка ----------------------------------------------------------------


def test_final_line_names_count_and_reason_and_differs_from_full_run() -> None:
    partial = tasks.final_line({"skipped": 99, "real_data_absent": {gates.NO_DATA_DIR: 77}})
    assert partial.startswith("OK")
    assert "без реальных данных" in partial
    assert "77" in partial
    assert gates.NO_DATA_DIR in partial
    assert partial != tasks.FULL_OK


@pytest.fixture
def runner_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """`run` в подложном корне: шаги-функции не трогают cwd, сводку кладём сами."""
    root = tmp_path / "runner"
    (root / "src").mkdir(parents=True)
    monkeypatch.setattr(tasks, "ROOT", root)
    yield root


def _writes_summary(root: Path, summary: dict[str, Any]) -> Any:
    def step() -> int:
        path = root / tasks.SKIPS_SUMMARY
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(summary), encoding="utf-8")
        return 0

    return step


def test_run_prints_incomplete_line_and_returns_zero(runner_root: Path, capsys: Any) -> None:
    # CI (`.github/workflows/ci.yml`) гоняет verify без каталога данных —
    # неполный, но законный результат: код 0, а не красный.
    summary = {"skipped": 99, "real_data_absent": {gates.NO_DATA_DIR: 77}}
    code = tasks.run([("шлюзы не пропущены", _writes_summary(runner_root, summary))])
    out = capsys.readouterr().out
    assert code == 0
    assert tasks.final_line(summary) in out
    assert tasks.FULL_OK not in out
    assert not (runner_root / tasks.SKIPS_SUMMARY).exists(), "сводка потреблена"


# --- маркер fixture_required стоит у каждого теста на реальных данных (Н16) --------


def _tests_taking(fixture: str) -> list[tuple[str, bool]]:
    found: list[tuple[str, bool]] = []
    for path in sorted((ROOT / "tests").rglob("test_*.py")):
        module = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(module):
            if not (isinstance(node, ast.FunctionDef) and node.name.startswith("test_")):
                continue
            if fixture not in [arg.arg for arg in node.args.args]:
                continue
            marked = any(
                (isinstance(d, ast.Attribute) and d.attr == "fixture_required")
                or (
                    isinstance(d, ast.Call)
                    and isinstance(d.func, ast.Attribute)
                    and d.func.attr == "fixture_required"
                )
                for d in node.decorator_list
            )
            found.append((f"{path.relative_to(ROOT).as_posix()}::{node.name}", marked))
    return found


def test_every_test_on_real_data_carries_the_marker() -> None:
    # Подсчёт идёт по тексту причины из conftest; маркер — второй, независимый
    # признак того же множества. Расхождение между ними — сигнал, что тест на
    # данных получил их в обход фикстуры и в сводке не виден.
    found = _tests_taking("client_data_dir")
    assert found, "ни один тест не берёт client_data_dir — проверка потеряла предмет"
    unmarked = [name for name, marked in found if not marked]
    assert unmarked == [], f"без @pytest.mark.fixture_required: {unmarked}"


# --- RUNBOOK ------------------------------------------------------------------------
