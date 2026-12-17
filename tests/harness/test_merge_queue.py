"""Очередь слияний харнесса 3.0: `tools/merge_queue.py` и `-Prd` скрипта слияния (H-168).

Эпизод — находка F-241 (гонка двух скриптов слияния стёрла слияние) и проект
3.0: тестировщик один, полный `verify` один; без пачек N PRD в QA ждут N
полных прогонов по ~11 мин (замер H-166). Здесь, с подменой прогона (полных
`verify` в тестах нет):

* порядок прихода — из статусов PRD в ветках `p/PRD-NNN`, а не из файла;
* пачка из трёх с одним красным — виновник найден за два деления;
* красный только из известных нестабильных (F-167, F-176, F-255) — один
  повтор до деления, и он назван;
* под замком деплоя (H-165) очередь стоит;
* `merge-branch.ps1 -Prd` вносит READY и запись журнала тестировщика в сам
  коммит слияния — без второго слияния (F-253, п. 3).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import textwrap
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]

queue = tool("tools/merge_queue.py")
main_lock = tool("tools/main_lock.py")
prd = tool("tools/prd.py")
model = tool("tools/prd_model.py")

DAY = "2026-12-10"
SCRIPT = ROOT / ".claude" / "outbox" / "merge-branch.ps1"
IDENTITY = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t",
}


def _git(cwd: Path, *args: str, when: str | None = None) -> str:
    env = {**os.environ, **IDENTITY}
    if when:
        env["GIT_COMMITTER_DATE"] = env["GIT_AUTHOR_DATE"] = when
    done = subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=True,
    )
    return done.stdout.strip()


# --- временное дерево с PRD в ветках -------------------------------------------------


def _set_status(path: Path, status: str) -> None:
    prd_path = path / model.PRD_FILE
    text = model.set_line(prd_path.read_text(encoding="utf-8"), model.F_STATUS, status)
    prd_path.write_text(text, encoding="utf-8", newline="\n")


def _fill(path: Path, status: str) -> None:
    prd_path = path / model.PRD_FILE
    text = prd_path.read_text(encoding="utf-8")
    for name, value in (
        (model.F_LAUNCH, "сразу"),
        (model.F_AUTODEPLOY, "нет"),
        (model.F_PROBLEM, "Заказчик не видит итог закупки"),
        (model.F_STORY, "Открываю проект и вижу смету"),
        (model.F_APPROVAL, "2026-12-09, «делаем»"),
        (model.F_STATUS, status),
    ):
        text = model.set_line(text, name, value)
    text = text.replace(
        "| --- | --- | --- |\n", "| --- | --- | --- |\n| смета видна | тест | так |\n", 1
    )
    prd_path.write_text(text, encoding="utf-8", newline="\n")
    design = path / model.DESIGN_FILE
    design.write_text(design.read_text(encoding="utf-8") + "\nКарточки: H-900.\n", encoding="utf-8")


def _tree(tmp_path: Path) -> Path:
    """Основное дерево: настройки и инструменты репозитория, пустой каталог PRD."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / ".harness").mkdir()
    shutil.copy(ROOT / ".harness" / "config.toml", repo / ".harness" / "config.toml")
    (repo / "prd").mkdir()
    (repo / "prd" / "ORDER").write_text("# порядок\n", encoding="utf-8", newline="\n")
    (repo / "prd" / "TEMPLATE.md").write_text(
        model.render_template(), encoding="utf-8", newline="\n"
    )
    (repo / ".gitignore").write_text(
        ".claude/board/\n__pycache__/\n", encoding="utf-8", newline="\n"
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "init", when="2026-12-01T10:00:00")
    return repo


def _prd_branch(repo: Path, number: int, status: str, when: str, extra: str = "") -> str:
    """PRD заводится в main (как у продакта, номер в `ORDER`); ветка `p/PRD-NNN`
    от main меняет статус и код — статус PRD в работе живёт в ветке (F-253)."""
    name = f"PRD-{number:03d}"
    branch = f"p/{name}"
    path = prd.new(
        repo, f"Смета {number}", "продукт", reserve=lambda: name, today=date(2026, 12, 9)
    )
    _fill(path, "R4D (2026-12-09)")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", f"{name}: заведён", when="2026-12-01T10:00:00")
    _git(repo, "switch", "-q", "-c", branch, "main")
    _set_status(path, status)
    (repo / f"code-{number}.txt").write_text(extra or name, encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", f"{name}: работа", when=when)
    _git(repo, "switch", "-q", "main")
    return branch


def test_waiting_is_in_order_of_arrival_from_prd_statuses(tmp_path: Path) -> None:
    repo = _tree(tmp_path)
    _prd_branch(repo, 3, "QA (2026-12-09)", "2026-12-09T15:00:00")
    _prd_branch(repo, 1, "QA (2026-12-10)", "2026-12-10T09:00:00")
    _prd_branch(repo, 2, "QA (2026-12-09)", "2026-12-09T11:00:00")
    _prd_branch(repo, 4, "IN PROGRESS (2026-12-09)", "2026-12-09T08:00:00")
    merged = _prd_branch(repo, 5, "QA (2026-12-08)", "2026-12-08T08:00:00")
    _git(repo, "merge", "-q", "--no-ff", "-m", "слита", merged)

    found = queue.waiting(repo)

    assert [e.number for e in found] == ["PRD-002", "PRD-003", "PRD-001"]
    step = queue.plan(repo, day=DAY, alive=lambda _pid: False)
    assert step.action == queue.CHECK
    assert step.branch == "q/2026-12-10-002-003-001"
    assert not list(repo.rglob("*.queue*")), "файла состояния очереди нет"


def test_batch_branch_merges_every_prd_branch_and_names_a_conflict(tmp_path: Path) -> None:
    repo = _tree(tmp_path)
    _prd_branch(repo, 1, "QA (2026-12-09)", "2026-12-09T09:00:00")
    _prd_branch(repo, 2, "QA (2026-12-09)", "2026-12-09T10:00:00")
    clash = _prd_branch(repo, 3, "QA (2026-12-09)", "2026-12-09T11:00:00")
    (repo / "code-3.txt").write_text("на main иначе", encoding="utf-8")
    _git(repo, "add", "code-3.txt")
    _git(repo, "commit", "-q", "-m", "main ушёл вперёд")
    entries = queue.waiting(repo)
    runner = queue.VerifyRunner(repo, DAY, tmp_path / "repo-queue")

    branch, tip, conflicts = runner.build(entries)

    assert branch == "q/2026-12-10-001-002-003"
    assert conflicts == {"PRD-003": ("code-3.txt",)}
    for good in ("p/PRD-001", "p/PRD-002", "main"):
        assert (
            subprocess.run(
                ["git", "-C", str(repo), "merge-base", "--is-ancestor", good, tip]
            ).returncode
            == 0
        )
    assert (
        subprocess.run(
            ["git", "-C", str(repo), "merge-base", "--is-ancestor", clash, tip]
        ).returncode
        != 0
    )


# --- окружение прогона: .venv worktree очереди первым в PATH (F-275, H-197) ------------


# --- деление пачки с подменой прогона ------------------------------------------------


def _entries(count: int) -> list[Any]:
    return [
        queue.Entry(f"PRD-{i:03d}", f"p/PRD-{i:03d}", f"{i:040x}", "2026-12-09", i)
        for i in range(1, count + 1)
    ]


class FakeRun:
    """Прогон группы: красный, если в ней виновник; сбой — сколько раз ещё."""

    def __init__(
        self, red: Sequence[str] = (), *, flaky_fails: int = 0, node: str = "tests/x/test_a.py::t"
    ) -> None:
        self.red = set(red)
        self.flaky_fails = flaky_fails
        self.node = node
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, group: Sequence[Any]) -> object:
        numbers = tuple(e.number for e in group)
        self.calls.append(numbers)
        tip = f"{len(self.calls):07x}"
        branch = f"q/{DAY}-" + "-".join(n[4:] for n in numbers)
        if self.flaky_fails:
            self.flaky_fails -= 1
            return queue.RunResult(False, "ПРОВАЛ: pytest", tip, branch, (self.node,))
        bad = self.red & set(numbers)
        if bad:
            node = f"tests/harness/test_{sorted(bad)[0][4:]}.py::test_bad"
            return queue.RunResult(False, "ПРОВАЛ: pytest", tip, branch, (node,))
        return queue.RunResult(True, model.VERIFY_FULL_OK, tip, branch)


@pytest.mark.parametrize("culprit", ["PRD-001"])
def test_batch_of_three_with_one_red_finds_the_culprit_in_two_splits(culprit: str) -> None:
    entries = _entries(3)
    run = FakeRun([culprit])

    outcome = queue.bisect(entries, run, frozenset())

    assert [c.entry.number for c in outcome.culprits] == [culprit]
    assert outcome.splits <= 2
    assert "ПРОВАЛ: pytest" in outcome.culprits[0].reason
    innocent = [e.number for e in entries if e.number != culprit]
    assert [e.number for e in outcome.merge] + [e.number for e in outcome.requeue] == innocent
    assert outcome.result is not None and outcome.result.green
    assert run.calls[0] == ("PRD-001", "PRD-002", "PRD-003"), "сначала вся пачка одним прогоном"


def test_red_of_known_flaky_only_is_retried_once_before_splitting() -> None:
    flaky = frozenset({"tests/harness/test_queue_wait.py"})
    node = "tests/harness/test_queue_wait.py::test_waiting_in_the_queue_does_not_eat_the_limit"
    run = FakeRun(flaky_fails=1, node=node)

    outcome = queue.bisect(_entries(3), run, flaky)

    assert len(run.calls) == 2 and outcome.splits == 0
    assert len(outcome.merge) == 3
    assert outcome.retries and node in outcome.retries[0] and "зелёный" in outcome.retries[0]


def test_failed_nodes_and_final_line_are_read_from_verify_output() -> None:
    output = textwrap.dedent(
        """\
        FAILED tests/harness/test_machine_lock.py::test_waiting - AssertionError
        ERROR tests/a/test_b.py::test_c[x] - boom
        INTERNALERROR> assert not 'tests/harness/test_worker.py::test_pump@time_limits'
        ПРОВАЛ: pytest (прогон оборван)
        """
    )
    assert queue.parse_failed(output) == (
        "tests/harness/test_machine_lock.py::test_waiting",
        "tests/a/test_b.py::test_c[x]",
        "tests/harness/test_worker.py::test_pump",
    )
    assert queue.parse_final(output) == "ПРОВАЛ: pytest (прогон оборван)"


# --- READY в коммите слияния: merge-branch.ps1 -Prd (F-253, п. 3) -------------------

STUB_TASKS = textwrap.dedent(
    """\
    import sys
    if sys.argv[1:2] == ["verified"]:
        print("verify полного уровня зелёный на " + sys.argv[2][:7])
        sys.exit(0)
    sys.exit(1)
    """
)

needs_powershell = pytest.mark.skipif(
    shutil.which("powershell") is None, reason="скрипт слияния — PowerShell Windows"
)


def _merge_tree(tmp_path: Path) -> tuple[Path, str]:
    """Дерево с origin, инструментами очереди и PRD-001 в QA на ветке."""
    repo = _tree(tmp_path)
    for name in (
        "merge_queue.py",
        "main_lock.py",
        "prd.py",
        "prd_model.py",
        "harness_config.py",
        "_write.py",
    ):
        (repo / "tools").mkdir(exist_ok=True)
        shutil.copy(ROOT / "tools" / name, repo / "tools" / name)
    (repo / "tasks.py").write_text(STUB_TASKS, encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "инструменты")
    origin = tmp_path / "origin.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    _git(repo, "remote", "add", "origin", str(origin))
    _git(repo, "push", "-q", "origin", "main")
    branch = _prd_branch(repo, 1, "QA (2026-12-09)", "2026-12-09T09:00:00")
    return repo, branch


def _script(repo: Path, args: str) -> subprocess.CompletedProcess[str]:
    run = (
        "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
        f"& '{SCRIPT}' {args}; exit $LASTEXITCODE"
    )
    env = {
        **os.environ,
        **IDENTITY,
        "HARNESS_MERGE_ROOT": str(repo),
        "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", ""),
    }
    env.pop(model.ROLE_ENV, None)
    done = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", run],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=120,
        check=False,
    )
    raw = done.stdout
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("cp866", errors="replace")
    return subprocess.CompletedProcess(done.args, done.returncode, text, "")


@needs_powershell
def test_merge_with_prd_refuses_without_a_full_verify_line_and_leaves_main(tmp_path: Path) -> None:
    repo, branch = _merge_tree(tmp_path)
    tip = _git(repo, "rev-parse", branch)
    before = _git(repo, "rev-parse", "main")

    result = _script(
        repo, f"-Branch {branch} -VerifiedTip {tip} -NoPush -Prd PRD-001 -PrdDone 'всё хорошо'"
    )

    assert result.returncode == 1, result.stdout
    assert "слияние отменено" in result.stdout
    assert _git(repo, "rev-parse", "main") == before
    assert not _git(repo, "status", "--porcelain")
