"""Доска сессий (H-001) и очередь харнесса (H-002).

Доска — код, который молчит, когда всё хорошо, то есть ломается незаметно
(та же природа, что у предохранителей, находка F-002). Проверяются три вещи:
резервирование номеров атомарно и не выдаёт занятого, сводка видит живых и
молчит о мёртвых, точка входа не падает на мусоре.

Логика — вызовом функций, точка входа — одним запуском процесса: подпроцессы
python на Windows дороги.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

# Модуль целиком идёт одним воркером `pytest-xdist` (`--dist loadgroup`).
# `tools/hooks/board_hook.py` запускается подпроцессом из корня дерева и читает
# живую доску `.claude/board/`, которую пишут параллельные сессии (H-020).
pytestmark = pytest.mark.xdist_group("repo_tree")

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"


board = tool("tools/board.py")
board_hook = tool("tools/hooks/board_hook.py")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Мини-репозиторий с занятыми номерами F-013, T-005, T-034, H-002."""
    (tmp_path / "docs").mkdir()
    (tmp_path / "tasks").mkdir()
    (tmp_path / "product").mkdir()
    (tmp_path / "docs" / "FINDINGS.md").write_text("## F-013. Пример находки\n", encoding="utf-8")
    (tmp_path / "tasks" / "T-005-calibration.md").write_text("# T-005\n", encoding="utf-8")
    (tmp_path / "product" / "roadmap.md").write_text(
        "| T-034 | инструмент place | `agent/tools.py` |\n", encoding="utf-8"
    )
    (tmp_path / "tasks" / "H-002-queue.md").write_text(
        "# H-002\n\n**Статус:** в работе\n", encoding="utf-8"
    )
    return tmp_path


@pytest.fixture
def desk(repo: Path) -> Any:
    return board.Board(base=repo / "board", root=repo)


# --- резервирование номеров ---------------------------------------------------


def test_reserve_skips_numbers_taken_in_repo(desk: Any) -> None:
    assert desk.reserve("F") == "F-014"
    assert desk.reserve("T") == "T-035"
    assert desk.reserve("H") == "H-003"


def test_reserve_skips_existing_reservation_marker(desk: Any) -> None:
    first = desk.reserve("F")
    second = desk.reserve("F")
    assert first == "F-014"
    assert second == "F-015"


def test_reserve_drops_marker_once_number_is_written(desk: Any, repo: Path) -> None:
    number = desk.reserve("H")
    (repo / "tasks" / f"{number}-slug.md").write_text("# карточка\n", encoding="utf-8")
    assert desk.reserve("H") == "H-004"
    assert not (desk.reservations_dir / number).exists()


def test_reserve_rejects_unknown_kind(desk: Any) -> None:
    with pytest.raises(ValueError, match="F, T, H, Q или PRD"):
        desk.reserve("X")


# --- занятость по веткам и worktree (H-066, находка F-170) ---------------------
#
# Номер, записанный на несли́той ветке или только в каталоге соседнего worktree,
# прежняя доска не видела: она читала одно текущее дерево. Сценарии строятся в
# настоящем репозитории во временном каталоге; доска лежит вне репозитория, как
# `.claude/board/` (в .gitignore) — переключение ветки её не трогает.


def _git(root: Path, *args: str) -> str:
    # Переменные GIT_* окружения (например, из хука git) увели бы команды в чужой
    # репозиторий — снимаются, подставляется только автор.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(
        {
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
        }
    )
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=60,
    )
    return result.stdout.strip()


def _commit_all(root: Path, message: str) -> None:
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    """Репозиторий на `main` с занятыми номерами F-013, T-005, H-002."""
    root = tmp_path / "repo"
    (root / "docs").mkdir(parents=True)
    (root / "tasks").mkdir()
    (root / "docs" / "FINDINGS.md").write_text("## F-013. Пример находки\n", encoding="utf-8")
    (root / "tasks" / "T-005-calibration.md").write_text("# T-005\n", encoding="utf-8")
    (root / "tasks" / "H-002-queue.md").write_text("# H-002\n", encoding="utf-8")
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "core.autocrlf", "false")
    _git(root, "config", "commit.gpgsign", "false")
    _git(root, "config", "core.hooksPath", ".no-hooks")
    _commit_all(root, "base")
    return root


@pytest.fixture
def git_desk(git_repo: Path, tmp_path: Path) -> Any:
    return board.Board(base=tmp_path / "board", root=git_repo)


def _drop_marker(desk: Any, number: str) -> None:
    """Маркер снят — прежним правилом «номер виден в дереве» или вместе с
    эфемерной доской. Так сценарий проверяет скан веток, а не защиту маркером."""
    (desk.reservations_dir / number).unlink()


def test_reserve_skips_number_committed_on_another_branch(git_desk: Any, git_repo: Path) -> None:
    number = git_desk.reserve("T")
    assert number == "T-006"
    _git(git_repo, "switch", "-q", "-c", "t/006")
    (git_repo / "tasks" / "T-006-slug.md").write_text("# T-006\n", encoding="utf-8")
    _commit_all(git_repo, "T-006")
    _git(git_repo, "switch", "-q", "main")
    _drop_marker(git_desk, number)
    assert git_desk.reserve("T") == "T-007"


def test_reserve_skips_number_written_in_another_worktree(
    git_desk: Any, git_repo: Path, tmp_path: Path
) -> None:
    worktree = tmp_path / "repo-wt"
    _git(git_repo, "worktree", "add", "-q", str(worktree), "-b", "t/006")
    # Только в рабочем каталоге второго worktree: не закоммичено, не в индексе.
    (worktree / "tasks" / "T-006-slug.md").write_text("# T-006\n", encoding="utf-8")
    assert git_desk.reserve("T") == "T-007"


REGISTRY_CONFIG = """[docs]
roadmap = "product/roadmap.md"
tasks = "tasks"
handoff = "docs/handoff"
findings = "docs/FINDINGS.md"
ideas = "docs/harness-ideas.md"
backlogs = []

[registry]
dir = "docs/decisions"
stale_days = 7

[board]
dir = ".claude/board"
serve_port = 49256

[git]
implementation_commit = "tools/check_handoff.py:COMMIT_TASK_RE"
"""
"""Настройки временного дерева: каталог реестра решений для номеров `Q` (H-108)."""


def test_reserve_q_skips_record_committed_on_another_branch(git_desk: Any, git_repo: Path) -> None:
    # Номер `Q` — файл `Q-NNN-*.md` в каталоге реестра из настроек проекта (H-108);
    # занятость по веткам — тот же скан, что у F/T/H (H-066).
    config = git_repo / ".harness" / "config.toml"
    config.parent.mkdir()
    config.write_text(REGISTRY_CONFIG, encoding="utf-8")
    (git_repo / "docs" / "decisions").mkdir()
    record = git_repo / "docs" / "decisions" / "Q-001-first.md"
    record.write_text("# Q-001\n", encoding="utf-8")
    _commit_all(git_repo, "Q-001")
    number = git_desk.reserve("Q")
    assert number == "Q-002"
    _git(git_repo, "switch", "-q", "-c", "h/q")
    (git_repo / "docs" / "decisions" / "Q-002-slug.md").write_text("# Q-002\n", encoding="utf-8")
    _commit_all(git_repo, "Q-002")
    _git(git_repo, "switch", "-q", "main")
    _drop_marker(git_desk, number)
    assert git_desk.reserve("Q") == "Q-003"


def test_reserve_prd_skips_directory_committed_on_another_branch(
    git_desk: Any, git_repo: Path
) -> None:
    # Номер `PRD` — каталог `PRD-NNN-<slug>/` в каталоге `[prd] dir` настроек
    # (H-154), а не файл `.md`; занятость по веткам — тот же скан (H-066).
    config = git_repo / ".harness" / "config.toml"
    config.parent.mkdir()
    config.write_text(
        REGISTRY_CONFIG.replace("[git]", '[prd]\ndir = "prd"\n\n[git]'), encoding="utf-8"
    )
    (git_repo / "prd" / "PRD-001-first").mkdir(parents=True)
    (git_repo / "prd" / "PRD-001-first" / "prd.md").write_text("# PRD-001\n", encoding="utf-8")
    _commit_all(git_repo, "PRD-001")
    number = git_desk.reserve("PRD")
    assert number == "PRD-002"
    _git(git_repo, "switch", "-q", "-c", "p/prd")
    (git_repo / "prd" / "PRD-002-slug").mkdir()
    (git_repo / "prd" / "PRD-002-slug" / "prd.md").write_text("# PRD-002\n", encoding="utf-8")
    _commit_all(git_repo, "PRD-002")
    _git(git_repo, "switch", "-q", "main")
    _drop_marker(git_desk, number)
    assert git_desk.reserve("PRD") == "PRD-003"


def test_reserve_without_git_warns_and_uses_tree(
    desk: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    # `repo` общей фикстуры — каталог без `.git`.
    assert desk.reserve("T") == "T-035"
    err_lines = [line for line in capsys.readouterr().err.splitlines() if line.strip()]
    assert len(err_lines) == 1, err_lines
    assert "git" in err_lines[0]


# --- сводка -------------------------------------------------------------------


# --- конфликты ----------------------------------------------------------------


def test_conflict_reported_for_foreign_live_touch(desk: Any, repo: Path) -> None:
    desk.register("aaaa1111")
    desk.touch("aaaa1111", str(repo / "docs" / "FINDINGS.md"))
    warning = board_hook.conflict_warning(desk, "bbbb2222", "docs/FINDINGS.md")
    assert warning is not None
    assert "docs/FINDINGS.md" in warning
    assert "aaaa1111"[:8] in warning


# --- очередь харнесса (H-002) --------------------------------------------------


# --- предел несли́тых веток харнесса (H-071) -------------------------------------
#
# 29 ноября 2026 в дереве стояли шесть несли́тых веток `h/…`, каждая — отдельный
# скрипт слияния для владельца. `queue` закрывает очередь на пределе: разбор не
# начинается, пока ветки не слиты. Сценарии — в настоящем репозитории во
# временном каталоге, CLI вызывается функцией `main` с доской этого репозитория.


def _branch_with_commit(root: Path, name: str, file_name: str) -> None:
    """Ветка `name` от `main` со своим коммитом; дерево возвращается на `main`."""
    _git(root, "switch", "-q", "-c", name, "main")
    (root / "tasks" / file_name).write_text(f"# {name}\n", encoding="utf-8")
    _commit_all(root, name)
    _git(root, "switch", "-q", "main")


def _queue(desk: Any, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = board.main(["queue"], board=desk)
    return code, capsys.readouterr().out


def test_queue_closed_at_limit_of_unmerged_harness_branches(
    git_desk: Any, git_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert board.HARNESS_WIP_LIMIT == 2
    _branch_with_commit(git_repo, "h/003-one", "H-003-one.md")
    _branch_with_commit(git_repo, "h/004-two", "H-004-two.md")
    # Карточка — после веток: коммит ветки забрал бы её с `main`.
    (git_repo / "tasks" / "H-005-queued.md").write_text(
        "# H-005\n\n**Статус:** в очереди\n", encoding="utf-8"
    )
    code, out = _queue(git_desk, capsys)
    assert code != 0
    # Очередь печатается и при закрытии — владелец видит, что ждёт.
    assert "tasks/H-005-queued.md" in out
    closing = [line for line in out.splitlines() if line.startswith("очередь закрыта")]
    assert len(closing) == 1, out
    assert "h/003-one" in closing[0]
    assert "h/004-two" in closing[0]
    assert "сначала слияние" in closing[0]
    assert " 2 " in closing[0]


# --- точка входа и подключение --------------------------------------------------


def test_hook_entry_point_fails_open_on_garbage() -> None:
    result = subprocess.run(
        [sys.executable, str(TOOLS / "hooks" / "board_hook.py")],
        input="не json вовсе",
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=60,
    )
    assert result.returncode == 0
