"""Уборка worktree задач и вех после слияния (H-065).

К 29 ноября 2026 рядом с деревом накопилось 34 worktree (`..\\<дерево>-wt-T020`
… `-wt-M-Acc`), около 19 ГБ: координатор заводит их руками (изоляция Agent на
этой машине отказывает), `integrate_wave.py` создаёт копию вехи и не убирает,
а скрипт слияния владельца удаляет только ветки из `git branch --merged main` —
ветки задач, перенесённые cherry-pick'ом, туда не попадают.

`tools/clean_worktrees.py` выносит каждому worktree вердикт «убрать» или
«оставить» с причиной. Коммит ветки доказан как вошедший в `main`, если он
предок `main`, равный патч по `git cherry` или журнал переноса
`integrate_wave.py` называет его копию, ставшую предком `main`, или в `main`
есть коммит с той же датой автора и заголовком (H-137, общий признак
`board.branch_in_main`). Совпадение номера задачи в теме без даты автора — не
доказательство.

Все проверки — на подложном репозитории в копии заготовки (H-052): настоящие
worktree машины тест не видит и не трогает.
"""

from __future__ import annotations

import itertools
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

from template_repo import build_template, copy_template

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools" / "clean_worktrees.py"


clean = tool("tools/clean_worktrees.py")


def _git(root: Path, *args: str, check: bool = True) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if check and result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {result.stderr}")
    return result.stdout.strip()


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


_AUTHOR_SECONDS = itertools.count(1_780_000_000)


def _commit(root: Path, message: str) -> str:
    # Дата автора — своя у каждого коммита: копию узнаёт и пара «дата автора +
    # заголовок» (H-137), а два `feat(T-003)` в одну секунду быстрого теста
    # совпали бы по ней случайно. Cherry-pick дату автора сохраняет сам.
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message, f"--date={next(_AUTHOR_SECONDS)} +0300")
    return _git(root, "rev-parse", "HEAD")


def _build_repo(root: Path) -> None:
    """`main` с общим файлом и `.gitignore` (`.venv/`, доска)."""
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "test")
    _git(root, "config", "core.autocrlf", "false")
    _write(root / ".gitignore", ".venv/\n.claude/board/\n")
    _write(root / "shared.txt", "первая\nвторая\nтретья\n")
    _commit(root, "docs: начальное состояние")


@pytest.fixture(scope="session")
def repo_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Заготовка на прогон (H-052); worktree тест создаёт в своей копии."""
    return build_template(tmp_path_factory, "clean-worktrees", _build_repo)


@pytest.fixture
def repo(tmp_path: Path, repo_template: Path) -> Path:
    """Копия заготовки в `tmp_path / "repo"`; worktree — рядом, в `tmp_path`."""
    return copy_template(repo_template, tmp_path / "repo")


DAY = 24 * 60 * 60


def _worktree(
    repo: Path, name: str, branch: str, base: str = "main", age_days: float | None = 2
) -> Path:
    """Worktree на новой ветке. По умолчанию состарен на двое суток (H-130):
    свежая пустая ветка — заготовка исполнителя и не убирается, а проверки
    ниже говорят о слитости, не о свежести. `age_days=None` — как создан."""
    path = repo.parent / f"repo-wt-{name}"
    _git(repo, "worktree", "add", "-q", "-b", branch, str(path), base)
    if age_days is not None:
        _age(path, age_days)
    return path


def _age(wt: Path, days: float) -> None:
    """Сдвинуть время создания worktree в прошлое: метаданные `git worktree`
    (`commondir`, `gitdir` каталога worktree в общем git) и файл `.git` копии."""
    admin = Path(_git(wt, "rev-parse", "--absolute-git-dir"))
    stamp = time.time() - days * DAY
    for path in (admin / "commondir", admin / "gitdir", wt / ".git"):
        if path.exists():
            os.utime(path, (stamp, stamp))


def _card(repo: Path, number: str, status: str) -> None:
    """Карточка `tasks/<номер>-….md` со статусом, закоммиченная в `main`."""
    _write(repo / "tasks" / f"{number}-card.md", f"# {number}. Карточка\n\n**Статус:** {status}\n")
    _commit(repo, f"docs({number}): карточка")


def _task_commit(wt: Path, task: str, name: str, text: str = "x\n") -> str:
    _write(wt / name, text)
    return _commit(wt, f"feat({task}): работа")


def _verdicts(repo: Path) -> dict[str, Any]:
    return {Path(v.worktree.path).name: v for v in clean.survey(repo)}


def _listed(repo: Path) -> list[str]:
    return sorted(
        line for line in _git(repo, "worktree", "list", "--porcelain").splitlines() if line
    )


# --- вердикты ------------------------------------------------------------------------


def test_branch_merged_into_main_is_removed_and_branch_kept(repo: Path) -> None:
    wt = _worktree(repo, "T001", "t/001-a")
    _task_commit(wt, "T-001", "a.txt")
    _git(repo, "merge", "-q", "--no-ff", "-m", "merge: t/001-a", "t/001-a")

    verdict = _verdicts(repo)[wt.name]
    assert verdict.remove, verdict.reason

    assert clean.main(["--root", str(repo), "--apply"]) == 0
    assert not wt.exists()
    assert _git(repo, "branch", "--list", "t/001-a") != "", "ветка цела"


def test_uncommitted_tracked_change_keeps_worktree(repo: Path) -> None:
    wt = _worktree(repo, "T005", "t/005-e")
    _write(wt / "shared.txt", "правка без коммита\n")
    verdict = _verdicts(repo)[wt.name]
    assert not verdict.remove
    assert "незакоммич" in verdict.reason


def _live_session(repo: Path, touched: str) -> None:
    sessions = repo / ".claude" / "board" / "sessions"
    record = {
        "session_id": "live-session",
        "started": time.time(),
        "heartbeat": time.time(),
        "task": "T-008",
        "touched": {touched: time.time()},
        "closed": False,
    }
    _write(sessions / "live-session.json", json.dumps(record, ensure_ascii=False))


def test_worktree_touched_by_live_session_is_kept(repo: Path) -> None:
    wt = _worktree(repo, "T008", "t/008-h")
    _live_session(repo, (wt / "a.txt").as_posix())
    verdict = _verdicts(repo)[wt.name]
    assert not verdict.remove
    assert "live-ses" in verdict.reason


# --- пустая ветка: заготовка исполнителя (H-130, F-211) ---------------------------------


def test_fresh_empty_branch_with_queued_card_is_kept_and_reason_named(repo: Path) -> None:
    _card(repo, "H-201", "в очереди")
    wt = _worktree(repo, "H201", "h/201-new-check", age_days=None)
    verdict = _verdicts(repo)[wt.name]
    assert not verdict.remove
    assert "ветка без своих коммитов" in verdict.reason
    assert "H-201" in verdict.reason and "в очереди" in verdict.reason


def test_old_empty_branch_with_done_card_is_removed(repo: Path) -> None:
    _card(repo, "H-203", "готово")
    wt = _worktree(repo, "H203", "h/203-done", age_days=2)
    verdict = _verdicts(repo)[wt.name]
    assert verdict.remove, verdict.reason

    assert clean.main(["--root", str(repo), "--apply"]) == 0
    assert not wt.exists()


# --- режимы ----------------------------------------------------------------------------


def test_without_apply_nothing_changes(repo: Path) -> None:
    removable = _worktree(repo, "T011", "t/011-k")
    kept = _worktree(repo, "T012", "t/012-l")
    _task_commit(kept, "T-012", "l.txt")
    before = _listed(repo)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(repo)],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        env={**os.environ, "PYTHONUTF8": "1"},
    )
    assert result.returncode == 0, result.stderr
    assert _listed(repo) == before
    assert removable.exists() and kept.exists()
    assert "к уборке 1" in result.stdout
    assert "t/011-k" in result.stdout and "t/012-l" in result.stdout


# --- встраивания -----------------------------------------------------------------------
