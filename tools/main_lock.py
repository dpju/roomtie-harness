"""Замок основной ветки: один держатель на слияние и на деплой (H-165, H-151).

    python tools/main_lock.py acquire --owner merge-branch --branch h/165-… --pid 1234
    python tools/main_lock.py acquire --owner scm --prd PRD-024 --pid session
    python tools/main_lock.py status
    python tools/main_lock.py release --owner scm --pid session

Источник — находка F-241: 8.12.2026 два скрипта слияния шли одновременно, и
откат красного `verify` одного стёр слияние другого; деплой с основной ветки,
в которую в это время сливают, выкатил бы непроверенную вершину. Замок —
файл с держателем (кто, PRD, ветка, номер процесса, время) в общем каталоге
git (`--git-common-dir`/harness): его видят основное дерево и все worktree
одной копии, а git его не хранит.

* Взять — создание файла с `O_EXCL`: из двух одновременных берёт один.
* Занят живым — отказ с именем держателя, код 3. Не ожидание: держатель —
  деплой или слияние с `verify` (минуты, полный — час), ожидание упёрлось бы
  в предел вызова инструмента; отказ называет, кого ждать (выбор H-165, H-151).
* Держатель умер (процесса с номером нет — проверка по номеру, не по имени,
  H-106) — замок снимается с записью в журнал замка и берётся.
* Отпустить может только держатель: та же роль и тот же номер процесса.

Номер процесса — того, кто держит окно целиком: скрипт слияния передаёт свой
`$PID`; сессия `claude -p` (роль SCM) — `--pid session`, ближайший предок с
именем `claude` (имя выбирает номер, жизнь проверяется по номеру). Без
`--pid` — родитель этого процесса.

Только stdlib (Р11 ADR-0059): код 3.0 — для будущего плагина.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCK_DIR = "harness"
LOCK_NAME = "main.lock"
LOG_NAME = "main-lock.log"
GUARD_STALE_SECONDS = 30.0
"""Страж снятия мёртвого старше этого — остаток упавшего снимающего."""
UNREADABLE_GRACE_SECONDS = 5.0
"""Файл замка без записи моложе этого — держатель ещё пишет себя; старше —
остаток процесса, упавшего между созданием и записью."""
EXIT_BUSY = 3
EXIT_NOT_HOLDER = 4
EXIT_ERROR = 2
SESSION = "session"
CLI_NAMES = frozenset({"claude", "claude.exe"})

Alive = Callable[[int], bool]


class LockError(Exception):
    """Отказ команды с причиной для человека."""


@dataclass(frozen=True)
class Holder:
    owner: str
    pid: int
    started: str
    prd: str = ""
    branch: str = ""

    def describe(self) -> str:
        what = ", ".join(part for part in (self.branch, self.prd) if part)
        return (
            f"{self.owner}"
            + (f" ({what})" if what else "")
            + (f", pid {self.pid}, с {self.started}")
        )


def lock_path(root: Path) -> Path:
    """Файл замка в общем каталоге git дерева `root`."""
    completed = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir"],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise LockError(f"{root} — не дерево git: {completed.stderr.strip()}")
    return Path(completed.stdout.strip()) / LOCK_DIR / LOCK_NAME


def pid_alive(pid: int) -> bool:
    """Жив ли процесс с номером. Windows — `OpenProcess` и код выхода (`os.kill`
    с сигналом 0 там — `TerminateProcess`), POSIX — сигнал 0."""
    if pid <= 0:
        return False
    return _windows_alive(pid) if sys.platform == "win32" else _posix_alive(pid)


def _windows_alive(pid: int) -> bool:
    import ctypes

    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined,unused-ignore]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    query_limited_information, still_active, access_denied = 0x1000, 259, 5
    handle = kernel32.OpenProcess(query_limited_information, False, pid)
    if not handle:
        return bool(kernel32.GetLastError() == access_denied)
    try:
        code = ctypes.c_ulong(0)
        if not kernel32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code)):
            return True
        return bool(code.value == still_active)
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def _posix_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _process_table() -> dict[int, tuple[int, str]]:
    """Номер → (родитель, имя исполняемого) всех процессов."""
    return _windows_table() if sys.platform == "win32" else _posix_table()


def _posix_table() -> dict[int, tuple[int, str]]:
    out = subprocess.run(
        ["ps", "-A", "-o", "pid=,ppid=,comm="], capture_output=True, text=True, check=False
    ).stdout
    table: dict[int, tuple[int, str]] = {}
    for line in out.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3:
            table[int(parts[0])] = (int(parts[1]), Path(parts[2]).name)
    return table


def _windows_table() -> dict[int, tuple[int, str]]:
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):
        _fields_ = [  # раскладка PROCESSENTRY32W
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    kernel = ctypes.windll.kernel32  # type: ignore[attr-defined,unused-ignore]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snapshot = kernel.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    found: dict[int, tuple[int, str]] = {}
    entry = Entry()
    entry.dwSize = ctypes.sizeof(Entry)
    try:
        ok = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            found[int(entry.th32ProcessID)] = (int(entry.th32ParentProcessID), entry.szExeFile)
            ok = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)
    return found


def session_pid(table: dict[int, tuple[int, str]] | None = None, start: int | None = None) -> int:
    """Ближайший предок с именем CLI `claude` — процесс сессии роли: он жив,
    пока идёт вся работа роли, а оболочка вызова инструмента выходит сразу."""
    processes = table if table is not None else _process_table()
    pid = start if start is not None else os.getpid()
    seen: set[int] = set()
    while pid in processes and pid not in seen:
        seen.add(pid)
        parent, _ = processes[pid]
        if parent in processes and processes[parent][1].lower() in CLI_NAMES:
            return parent
        pid = parent
    raise LockError("сессии claude среди предков нет — номер процесса задайте --pid N")


def read(path: Path) -> Holder | None:
    """Держатель из файла; нет файла или запись не разбирается — `None`."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return Holder(
            owner=str(data["owner"]),
            pid=int(data["pid"]),
            started=str(data["started"]),
            prd=str(data.get("prd", "")),
            branch=str(data.get("branch", "")),
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _log(path: Path, line: str) -> None:
    stamp = datetime.now().isoformat(timespec="seconds")
    with (path.parent / LOG_NAME).open("a", encoding="utf-8", newline="\n") as log:
        log.write(f"{stamp} {line}\n")


def _create(path: Path, holder: Holder) -> bool:
    try:
        handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
        json.dump(asdict(holder), stream, ensure_ascii=False)
    return True


def _remove_dead(path: Path, dead: Holder | None) -> bool:
    """Снять замок умершего под стражем: два снимающих одновременно не снимут
    замок, который успел взять третий."""
    guard = path.with_name(path.name + ".guard")
    try:
        os.close(os.open(guard, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        try:
            if time.time() - guard.stat().st_mtime > GUARD_STALE_SECONDS:
                guard.unlink()
        except OSError:
            pass
        return False
    try:
        if read(path) != dead:
            return False
        path.unlink()
        shown = dead.describe() if dead else "запись не разбирается"
        _log(path, f"снят замок умершего процесса: {shown}")
    except FileNotFoundError:
        return False
    else:
        return True
    finally:
        guard.unlink(missing_ok=True)


def acquire(
    path: Path, holder: Holder, *, alive: Alive = pid_alive, attempts: int = 20
) -> tuple[Holder | None, list[str]]:
    """Взять замок. `(None, заметки)` — взят; `(держатель, заметки)` — занят живым.
    Заметки — снятые замки умерших."""
    path.parent.mkdir(parents=True, exist_ok=True)
    notes: list[str] = []
    for _ in range(attempts):
        if _create(path, holder):
            _log(path, f"взят: {holder.describe()}")
            return None, notes
        current = read(path)
        if current is None:
            try:
                young = time.time() - path.stat().st_mtime < UNREADABLE_GRACE_SECONDS
            except FileNotFoundError:
                continue
            if young:
                time.sleep(0.1)
                continue
        elif alive(current.pid):
            _log(path, f"отказ {holder.describe()}: держит {current.describe()}")
            return current, notes
        if _remove_dead(path, current):
            shown = current.describe() if current else "запись не разбирается"
            notes.append(f"снят замок умершего процесса: {shown}")
        else:
            time.sleep(0.05)
    raise LockError(f"замок {path} не взят за {attempts} попыток: его берут и снимают наперебой")


def release(path: Path, owner: str, pid: int) -> str:
    """Отпустить свой замок; чужой — `LockError` с держателем."""
    current = read(path)
    if not path.exists():
        return "замок main уже свободен"
    if current is None or current.owner != owner or current.pid != pid:
        shown = current.describe() if current else "запись не разбирается"
        raise LockError(f"замок main не ваш ({owner}, pid {pid}): держит {shown}")
    path.unlink()
    _log(path, f"отпущен: {current.describe()}")
    return f"замок main отпущен: {current.describe()}"


def status(path: Path, *, alive: Alive = pid_alive) -> str:
    current = read(path)
    if not path.exists():
        return "замок main свободен"
    if current is None:
        return "замок main: запись не разбирается"
    gone = "" if alive(current.pid) else " — процесс не найден, следующий запрос снимет"
    return f"замок main держит: {current.describe()}{gone}"


def _pid(value: str | None) -> int:
    if value is None:
        return os.getppid()
    if value == SESSION:
        return session_pid()
    return int(value)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--root", type=Path, default=ROOT, help="дерево git")
    commands = parser.add_subparsers(dest="command", required=True)
    take = commands.add_parser("acquire", help="взять замок; занят живым — код 3")
    take.add_argument("--owner", required=True, help="кто: merge-branch, scm, …")
    take.add_argument("--prd", default="")
    take.add_argument("--branch", default="")
    take.add_argument("--pid", help=f"номер держателя, «{SESSION}» — сессия claude")
    give = commands.add_parser("release", help="отпустить свой замок")
    give.add_argument("--owner", required=True)
    give.add_argument("--pid", help=f"номер держателя, «{SESSION}» — сессия claude")
    commands.add_parser("status", help="кто держит")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = _parser().parse_args(argv)
    try:
        path = lock_path(args.root)
        if args.command == "status":
            print(status(path))
            return 0
        if args.command == "release":
            print(release(path, args.owner, _pid(args.pid)))
            return 0
        started = datetime.now().isoformat(timespec="seconds")
        holder = Holder(args.owner, _pid(args.pid), started, args.prd, args.branch)
        busy, notes = acquire(path, holder)
        for note in notes:
            print(note)
        if busy is not None:
            print(f"замок main занят: {busy.describe()}")
            return EXIT_BUSY
        print(f"замок main взят: {holder.describe()}")
    except LockError as error:
        print(f"СТОП: {error}")
        return EXIT_NOT_HOLDER if args.command == "release" else EXIT_ERROR
    except ValueError as error:
        print(f"СТОП: --pid — номер процесса или «{SESSION}»: {error}")
        return EXIT_ERROR
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
