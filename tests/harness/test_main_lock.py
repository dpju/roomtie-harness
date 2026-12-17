"""Замок основной ветки (H-165, H-151): `tools/main_lock.py` и скрипт слияния под ним.

Эпизод — находка F-241: 8.12.2026 скрипты слияния H-149 и `t/204` шли
одновременно, откат красного `verify` одного стёр слияние другого (~40 мин
разбора и повторный полный `verify`). Здесь:

* замок — взять, отказ второму с именем держателя, снять замок умершего
  процесса с записью в журнал, отпустить только своё;
* скрипт `.claude/outbox/merge-branch.ps1` на временном репозитории: второй
  запуск при занятом замке отказывает без `git merge`; замок умершего процесса
  не держит; откат красного `verify` — только со своего коммита слияния.

Тесты скрипта — на временном репозитории с заглушкой `tasks.py`, не на
основном дереве (`HARNESS_MERGE_ROOT`). Группы уровня у них нет: путь скрипта
(`.claude/`) и `tools/main_lock.py` ни одной группы не включают, и тест под
группой не исполнялся бы при правке скрипта — поэтому быстрый уровень (~15 с).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import main_lock  # noqa: E402

SCRIPT = ROOT / ".claude" / "outbox" / "merge-branch.ps1"


def _git(cwd: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return completed.stdout.strip()


def _holder(owner: str = "merge-branch", pid: int = 101, branch: str = "t/a") -> main_lock.Holder:
    return main_lock.Holder(owner, pid, "2026-12-09T10:00:00", "", branch)


def _dead_pid() -> int:
    """Номер процесса, который уже вышел."""
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    return child.pid


# --- замок -----------------------------------------------------------------------------


def test_first_takes_second_is_refused_with_the_holder(tmp_path: Path) -> None:
    lock = tmp_path / "harness" / "main.lock"
    first = _holder(branch="t/first")
    assert main_lock.acquire(lock, first, alive=lambda _pid: True) == (None, [])
    busy, notes = main_lock.acquire(lock, _holder("scm", 202), alive=lambda _pid: True)
    assert busy == first and notes == []
    assert "t/first" in busy.describe() and "pid 101" in busy.describe()
    assert main_lock.read(lock) == first


def test_dead_holder_is_removed_with_a_record(tmp_path: Path) -> None:
    lock = tmp_path / "harness" / "main.lock"
    dead = _holder(pid=_dead_pid(), branch="t/dead")
    main_lock.acquire(lock, dead, alive=lambda _pid: True)
    taker = _holder("scm", os.getpid())
    busy, notes = main_lock.acquire(lock, taker)  # жизнь — по номеру, настоящая проверка
    assert busy is None
    assert notes == [f"снят замок умершего процесса: {dead.describe()}"]
    assert main_lock.read(lock) == taker
    log = (lock.parent / main_lock.LOG_NAME).read_text(encoding="utf-8")
    assert f"снят замок умершего процесса: {dead.describe()}" in log


def test_lock_is_shared_by_the_main_tree_and_its_worktrees(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "init")
    _git(repo, "worktree", "add", "-q", str(tmp_path / "wt"), "-b", "h/1")
    assert main_lock.lock_path(repo) == main_lock.lock_path(tmp_path / "wt")


# --- скрипт слияния под замком ---------------------------------------------------------

STUB_TASKS = textwrap.dedent(
    """\
    import os, subprocess, sys, time
    from pathlib import Path
    mode = os.environ.get("STUB_VERIFY", "ok")
    if sys.argv[1:2] == ["verify"]:
        if mode.startswith("wait:"):
            flag = Path(mode[5:])
            Path(str(flag) + ".started").touch()
            for _ in range(600):
                if flag.exists():
                    break
                time.sleep(0.1)
            sys.exit(0)
        if mode == "move":
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit",
                            "-q", "--allow-empty", "-m", "чужое поверх"], check=True)
            sys.exit(1)
        sys.exit(0 if mode == "ok" else 1)
    sys.exit(1)
    """
)

needs_powershell = pytest.mark.skipif(
    shutil.which("powershell") is None, reason="скрипт слияния — PowerShell Windows"
)
