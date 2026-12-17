"""Предел очереди харнесса узнаёт ветки, слитые в `main` копиями (H-137, F-227).

Эпизод 6.12.2026: `/harness-drain` закрыт пределом «несли́тых веток харнесса 2
(h/121-coordinator-succession; h/124-board-input-local-server)», хотя обе
ветки вошли в `main` волной 5 M-Harness2 — копиями через интеграционную ветку
(`dccc919`). `for-each-ref --no-merged main` видит родство, а не копии; у
одной из копий контекст патча разошёлся с оригиналом, и `git cherry` её тоже
не узнаёт. Cherry-pick сохраняет дату автора и сообщение — пара «дата автора
+ первая строка» узнаёт копию и там, где patch-id другой.

Тот же признак (одна функция `board.branch_in_main`) использует уборка
worktree (H-065): перенесённая и слитая ветка — «убрать» с причиной «слита
копиями в main».

Сценарии строятся в настоящем репозитории во временном каталоге; даты автора
и коммитера задаются явно — признак сравнивает даты, и совпадение секунды в
быстром тесте не должно решать за сценарий.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"


board = tool("tools/board.py")
clean = tool("tools/clean_worktrees.py")

BASE_LINES = [f"строка {n}" for n in range(1, 11)]


def _git(root: Path, *args: str, author: str | None = None, committer: str | None = None) -> str:
    # GIT_* окружения (например, из хука git) увели бы команды в чужой репозиторий.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(
        {
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
            "GIT_EDITOR": "true",
        }
    )
    if author is not None:
        env["GIT_AUTHOR_DATE"] = author
    if committer is not None:
        env["GIT_COMMITTER_DATE"] = committer
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=60,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {result.stderr}")
    return result.stdout.strip()


def _date(day: int) -> str:
    return f"2026-12-{day:02d}T12:00:00+03:00"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _commit(root: Path, message: str, day: int) -> str:
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message, author=_date(day), committer=_date(day))
    return _git(root, "rev-parse", "HEAD")


def _set_line(root: Path, index: int, text: str) -> None:
    path = root / "shared.txt"
    lines = path.read_text(encoding="utf-8").splitlines()
    lines[index] = text
    _write(path, "\n".join(lines) + "\n")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "core.autocrlf", "false")
    _git(root, "config", "commit.gpgsign", "false")
    _git(root, "config", "core.hooksPath", ".no-hooks")
    _write(root / "shared.txt", "\n".join(BASE_LINES) + "\n")
    _commit(root, "base", 1)
    return root


@pytest.fixture
def desk(repo: Path, tmp_path: Path) -> Any:
    return board.Board(base=tmp_path / "board", root=repo)


def _harness_branch(repo: Path, name: str, first_day: int) -> list[str]:
    """Ветка `name` от `main` с двумя коммитами: правка строки 6 и новый файл."""
    _git(repo, "switch", "-q", "-c", name, "main")
    _set_line(repo, 5, "строка 6 — правка ветки")
    first = _commit(repo, f"feat({name}): правка общего файла", first_day)
    _write(repo / f"{name.replace('/', '-')}.txt", "своё\n")
    second = _commit(repo, f"feat({name}): свой файл", first_day + 1)
    _git(repo, "switch", "-q", "main")
    return [first, second]


def _integrate(repo: Path, commits: list[str], day: int) -> None:
    """Волна: интеграционная ветка от `main`, перенос cherry-pick'ом, слияние
    `--no-ff` — как `integrate_wave.py` и скрипт слияния."""
    _git(repo, "switch", "-q", "-c", "m/M-TEST-waves", "main")
    for sha in commits:
        _git(repo, "cherry-pick", sha, committer=_date(day))
    _git(repo, "switch", "-q", "main")
    _git(
        repo,
        "merge",
        "-q",
        "--no-ff",
        "-m",
        "merge: m/M-TEST-waves",
        "m/M-TEST-waves",
        author=_date(day),
        committer=_date(day),
    )


def _patch_equal(repo: Path, branch: str) -> set[str]:
    return {
        line[2:]
        for line in _git(repo, "cherry", "main", branch).splitlines()
        if line.startswith("- ")
    }


def _limited(desk: Any) -> list[tuple[str, ...]]:
    return [tip.branches for tip in desk.unmerged_harness_tips()]


def test_branch_carried_with_shifted_context_is_not_counted(repo: Path, desk: Any) -> None:
    # Регрессия F-227: пока ветка ждала, `main` поправил строку рядом с её
    # правкой. Перенос прошёл, но контекст патча другой — `git cherry` копию
    # не узнаёт; узнаёт пара «дата автора + заголовок».
    commits = _harness_branch(repo, "h/121-succession", 2)
    _set_line(repo, 3, "строка 4 — правка main")
    _commit(repo, "fix: соседняя строка", 4)
    _integrate(repo, commits, 5)
    assert commits[0] not in _patch_equal(repo, "h/121-succession"), "сценарий F-227"
    assert _limited(desk) == []


def test_branch_with_one_commit_not_carried_is_counted(repo: Path, desk: Any) -> None:
    commits = _harness_branch(repo, "h/124-board-input", 2)
    _integrate(repo, commits[:1], 5)
    assert _limited(desk) == [("h/124-board-input",)]
