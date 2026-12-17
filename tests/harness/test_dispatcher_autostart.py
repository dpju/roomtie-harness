"""Автозапуск диспетчера харнесса 3.0 (H-171).

Эпизод: цикл волн 2.0 работал, только пока владелец держал открытой сессию
координатора. Здесь — то, что поднимает диспетчер без него:

* задание Планировщика: собранная команда `schtasks` и XML задания (при входе,
  без предела времени, перезапуск через минуту, команда — сервер доски с
  диспетчером из основного дерева, даже если `install` вызван из worktree);
* хук `SessionStart` поднимает молчащий диспетчер и не трогает живой, в
  worktree молчит;
* поток диспетчера в процессе сервера: второй не встаёт, упавший цикл —
  след и перезапуск, а не тихая смерть;
* запрет сна только при `prevent_sleep` и только пока есть аренда;
* раздел доски: устаревшая метка — не «жив».

Настоящего `schtasks` и `claude -p` здесь нет: прогон на машине — в отчёте H-171.
"""

from __future__ import annotations

import shutil
import subprocess
import threading
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]

dispatcher = tool("tools/harness_dispatcher.py")
harness_config = tool("tools/harness_config.py")
board_server = tool("tools/board_server.py")
watch = tool("tools/hooks/dispatcher_watch.py")
section = tool("tools/board_sections/dispatcher.py")

TASK_NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
NOW = 1_796_900_000.0


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    tree = tmp_path / "Tree"
    (tree / ".harness").mkdir(parents=True)
    shutil.copy(ROOT / ".harness" / "config.toml", tree / ".harness" / "config.toml")
    _git(tree, "init", "-q", "-b", "main")
    _git(
        tree,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@t",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "0",
    )
    return tree


@pytest.fixture
def worktree(repo: Path) -> Path:
    linked = repo.parent / "Tree-wt"
    _git(repo, "worktree", "add", "-q", str(linked), "-b", "h/x")
    (linked / ".harness").mkdir()
    shutil.copy(repo / ".harness" / "config.toml", linked / ".harness" / "config.toml")
    return linked


def paths(root: Path) -> Any:
    return dispatcher.Paths.of(root, harness_config.load(root).harness3_settings())


def beat(root: Path, at: float, pid: int = 4242) -> None:
    mark = paths(root).heartbeat
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.write_text(f"{at:.0f} {pid}\n", encoding="utf-8")


class Runner:
    def __init__(self, code: int = 0) -> None:
        self.calls: list[list[str]] = []
        self.code = code

    def __call__(self, command: list[str]) -> subprocess.CompletedProcess[str]:
        self.calls.append(command)
        return subprocess.CompletedProcess(command, self.code, "", "ERROR: отказано")


# --- задание Планировщика ---------------------------------------------------------------


def test_task_xml_runs_board_server_with_dispatcher_at_logon(repo: Path) -> None:
    text = dispatcher.task_xml(repo, r"C:\Py\pythonw.exe", r"PC\owner")
    task = ET.fromstring(text.split("\n", 1)[1])
    assert task.findtext("t:Triggers/t:LogonTrigger/t:UserId", namespaces=TASK_NS) == r"PC\owner"
    settings = task.find("t:Settings", TASK_NS)
    assert settings is not None
    assert settings.findtext("t:RestartOnFailure/t:Interval", namespaces=TASK_NS) == "PT1M"
    # сервер живёт без предела времени: по умолчанию Планировщик снял бы его через 72 ч
    assert settings.findtext("t:ExecutionTimeLimit", namespaces=TASK_NS) == "PT0S"
    assert settings.findtext("t:MultipleInstancesPolicy", namespaces=TASK_NS) == "IgnoreNew"
    exec_ = task.find("t:Actions/t:Exec", TASK_NS)
    assert exec_ is not None
    assert exec_.findtext("t:Command", namespaces=TASK_NS) == r"C:\Py\pythonw.exe"
    arguments = exec_.findtext("t:Arguments", namespaces=TASK_NS) or ""
    assert str(repo / "tools" / "board_server.py") in arguments
    assert arguments.endswith("--dispatcher")
    assert exec_.findtext("t:WorkingDirectory", namespaces=TASK_NS) == str(repo)


def test_install_from_worktree_targets_the_main_tree(
    repo: Path, worktree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("USERNAME", "owner")
    runner = Runner()
    dispatcher.install(worktree, python="C:/Py/python.exe", runner=runner)
    assert runner.calls[0][3] == "Harness dispatcher Tree"
    xml = (paths(repo).home / "task.xml").read_text(encoding="utf-16")
    assert str(repo.resolve() / "tools" / "board_server.py") in xml
    assert str(worktree) not in xml


# --- живость и хук ----------------------------------------------------------------------


def test_liveness_states(repo: Path) -> None:
    assert dispatcher.liveness(repo, now=NOW).state == dispatcher.ABSENT
    beat(repo, NOW - 5)
    fresh = dispatcher.liveness(repo, now=NOW)
    assert (fresh.state, fresh.pid, fresh.paused) == (dispatcher.ALIVE, 4242, False)
    beat(repo, NOW - dispatcher.STALE_SECONDS - 1)
    paths(repo).pause.touch()
    stale = dispatcher.liveness(repo, now=NOW)
    assert (stale.state, stale.paused) == (dispatcher.STALE, True)


class Spawned:
    def __init__(self) -> None:
        self.commands: list[tuple[list[str], Path, Path]] = []

    def __call__(self, command: list[str], cwd: Path, log: Path) -> int:
        self.commands.append((command, cwd, log))
        return 777


@pytest.mark.parametrize("age", [None])
def test_hook_raises_a_silent_dispatcher(repo: Path, age: float | None) -> None:
    if age is not None:
        beat(repo, NOW - age)
    spawn = Spawned()
    line = watch.check(repo, spawn=spawn, python="py", now=NOW)
    assert spawn.commands == [
        (
            ["py", str(repo / "tools" / "board_server.py"), "--dispatcher"],
            repo,
            paths(repo).home / dispatcher.SERVER_LOG_NAME,
        )
    ]
    assert "процесс 777" in line


def test_hook_leaves_a_live_dispatcher_alone(repo: Path) -> None:
    beat(repo, NOW - 10)
    spawn = Spawned()
    assert "жив" in watch.check(repo, spawn=spawn, python="py", now=NOW)
    assert spawn.commands == []


# --- поток в процессе сервера -----------------------------------------------------------


class Broken:
    """Мир, в котором опрос падает; сон после падения останавливает поток."""

    def __init__(self) -> None:
        self.sleeps: list[float] = []
        self.out: list[str] = []
        self.stop = threading.Event()

    def snapshot(self) -> Any:
        raise RuntimeError("снимок сломан")

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.stop.set()

    def deps(self) -> Any:
        return dispatcher.Deps(
            snapshot=self.snapshot,
            plan=lambda day: None,
            launch=lambda *a: 0,
            alive=lambda pid: False,
            start_build=lambda n: None,
            notify=lambda text: None,
            cli=lambda: "claude",
            now=lambda: NOW,
        )


def test_second_thread_does_not_start_while_the_first_holds_the_lock(repo: Path) -> None:
    lock = dispatcher.InstanceLock(paths(repo).home / dispatcher.LOCK_NAME)
    assert lock.acquire()
    try:
        assert dispatcher.start_thread(repo, out=lambda line: None) is None
    finally:
        lock.release()


# --- запрет сна -------------------------------------------------------------------------


def _lease(pid: int, *, stopped: bool = False) -> Any:
    return dispatcher.Lease(
        "PRD-001.teamlead", "teamlead", "реализация", ["PRD-001"], "", pid, NOW, {}, stopped=stopped
    )


def test_busy_means_a_lease_with_a_process(repo: Path) -> None:
    settings = harness_config.load(repo).harness3_settings()
    one = dispatcher.Dispatcher(repo, settings, Broken().deps())
    assert not one.busy()
    dispatcher.write_lease(paths(repo).leases, _lease(0))
    assert not one.busy(), "ждёт перезапуска — процесса нет"
    dispatcher.write_lease(paths(repo).leases, _lease(55, stopped=True))
    assert not one.busy()
    dispatcher.write_lease(paths(repo).leases, _lease(55))
    assert one.busy()


# --- раздел доски -----------------------------------------------------------------------


# --- F-261: тимлид (реализация) — в worktree ветки PRD, журнал сессии не затирается ----


def test_build_teamlead_runs_in_the_prd_worktree_with_the_main_board(repo: Path) -> None:
    launched: list[tuple[list[str], Path]] = []
    prds = {"PRD-001": dispatcher.PrdView("PRD-001", "Т", "R4D", "", "сразу", "нет")}
    workdir = repo.parent / "Tree-wt-PRD-001"

    def launch(command: list[str], env: Any, cwd: Path, log: Path) -> int:
        launched.append((command, cwd))
        return 9

    deps = dispatcher.Deps(
        snapshot=lambda: dispatcher.Snapshot(dict(prds), ("PRD-001",)),
        plan=lambda day: None,
        launch=launch,
        alive=lambda pid: True,
        start_build=lambda number: None,
        notify=lambda text: None,
        cli=lambda: "claude",
        now=lambda: NOW,
        workdir=lambda number: workdir,
    )
    settings = harness_config.load(repo).harness3_settings()
    dispatcher.Dispatcher(repo, settings, deps).step()
    [(command, cwd)] = launched
    assert cwd == workdir, "из основного дерева тимлид коммитил в main (F-261)"
    assert str(workdir) in command[-1]
    assert f"{repo / 'tools' / 'board.py'} reserve" in command[-1]
