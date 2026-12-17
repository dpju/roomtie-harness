"""Хук `SessionStart`: страховка автозапуска диспетчера харнесса 3.0 (H-171).

Эпизод: цикл волн 2.0 (`tools/run_waves.py`, волны 3–5 M-UI) работал, только
пока владелец держал открытой сессию координатора. Диспетчер 3.0 поднимает
задание Планировщика при входе (`harness_dispatcher.py install`); задание
могут не поставить, снять или убить его процесс — тогда первая же сессия
Claude Code в дереве поднимает диспетчер сама (проект
`docs/harness3/architecture.md`, «Диспетчер» → «Запуск», п. 2).

* Метка живости (`[harness3] heartbeat_file`) моложе
  `harness_dispatcher.STALE_SECONDS` — ничего.
* Старше или её нет — фоном `board_server.py --dispatcher` из этого дерева,
  вывод — в `server.log` каталога диспетчера. Второй экземпляр диспетчера
  не встанет: его держит блокировка ОС (`InstanceLock`).
* Только в основном дереве: в worktree задачи хук молчит — worktree
  убираются, а диспетчер один на репозиторий.

Хук асинхронный (`"async": true` в `.claude/settings.json`): старт сессии его
не ждёт. Внутренняя ошибка — след в stderr, сессии не мешает.

Только stdlib: запускается системным python.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

HOOKS_DIR = str(Path(__file__).resolve().parent)
if HOOKS_DIR not in sys.path:
    sys.path.append(HOOKS_DIR)

import hook_io  # noqa: E402 — вход и вывод хука в UTF-8 (H-147)

import harness_dispatcher  # noqa: E402
import quiet_children  # noqa: E402

Spawn = Callable[[list[str], Path, Path], int]


def spawn_detached(command: list[str], cwd: Path, log: Path) -> int:
    """Процесс со скрытой консолью, переживающий сессию; вывод — в журнал.

    Без `DETACHED_PROCESS`: с ним Windows не принимает `CREATE_NO_WINDOW`,
    консоли у сервера нет, и каждый `git` диспетчера мигал окном (F-266)."""
    flags = quiet_children.BACKGROUND_FLAGS
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8", newline="\n") as handle:
        process = subprocess.Popen(
            command,
            cwd=str(cwd),
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=subprocess.STDOUT,
            close_fds=True,
            creationflags=flags,
            start_new_session=sys.platform != "win32",
        )
    return process.pid


def check(
    root: Path,
    *,
    spawn: Spawn = spawn_detached,
    python: str = sys.executable,
    now: float | None = None,
) -> str:
    """Поднять диспетчер, если он молчит; вернуть строку о сделанном."""
    if not harness_dispatcher.is_main_tree(root):
        return f"не основное дерево ({root}) — диспетчер не поднимаю"
    beat = harness_dispatcher.liveness(root, now=now)
    if beat.alive:
        return f"диспетчер жив (метка {beat.age:.0f} с назад)"
    command = harness_dispatcher.server_command(root, python)
    pid = spawn(command, root, harness_dispatcher.server_log(root))
    return f"диспетчер {beat.state} — поднят фоном, процесс {pid}"


def main(argv: Sequence[str] | None = None) -> int:
    del argv
    hook_io.read_bytes()  # вход события не нужен: дерево — по месту скрипта
    try:
        print(check(ROOT), file=sys.stderr)
    except Exception as exc:  # noqa: BLE001 — хук открывается при отказе, след виден
        print(f"dispatcher_watch: {type(exc).__name__}: {exc}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
