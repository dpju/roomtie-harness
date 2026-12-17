"""Дочерние процессы фоновых инструментов без окна консоли (H-184, F-266).

Эпизод: сервер доски с диспетчером (H-171) работает заданием Планировщика под
`pythonw.exe` — у процесса нет консоли. Каждый `git`, которого диспетчер
зовёт на каждом проходе, получал от Windows **новую** консоль: окно мигало
каждые несколько секунд и мешало владельцу работать. То же у процессов,
поднятых с `DETACHED_PROCESS`: консоли нет — у их детей окно своё.

Два средства:

* `BACKGROUND_FLAGS` — флаги запуска фонового процесса: `CREATE_NO_WINDOW`
  вместо `DETACHED_PROCESS`. Процесс получает **скрытую** консоль, и её
  наследуют его дети — `git`, `python`, `claude` окон не открывают.
* `install` — в процессе без консоли (`pythonw`) каждому новому дочернему
  процессу добавляет `CREATE_NO_WINDOW`, если вызывающий сам не просил
  консоль (`CREATE_NEW_CONSOLE`) или её отсутствие (`DETACHED_PROCESS`).
  Правка одна на процесс, а не в каждом из десятков вызовов `subprocess.run`
  модулей `tools/`, — новый вызов не забудет флаг.

Только stdlib.
"""

from __future__ import annotations

import ctypes
import subprocess
import sys
from types import ModuleType
from typing import Any, Final

CREATE_NO_WINDOW: Final = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CREATE_NEW_CONSOLE: Final = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
DETACHED_PROCESS: Final = getattr(subprocess, "DETACHED_PROCESS", 0)
CREATE_NEW_PROCESS_GROUP: Final = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)

BACKGROUND_FLAGS: Final = (
    CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
)
"""Фоновый процесс, переживающий родителя, со скрытой консолью для своих детей."""

_MARK = "_quiet_children"


def quiet_flags(flags: int) -> int:
    """`flags` с `CREATE_NO_WINDOW`, если вызывающий не решил о консоли сам.

    С `CREATE_NEW_CONSOLE` или `DETACHED_PROCESS` Windows флаг не принимает
    (документация `CreateProcess`), и такой выбор — намеренный."""
    if flags & (CREATE_NEW_CONSOLE | DETACHED_PROCESS):
        return flags
    return flags | CREATE_NO_WINDOW


def has_console() -> bool:
    """Есть ли у процесса консоль; вне Windows — всегда «есть» (окон нет)."""
    # `getattr`, а не проверка `sys.platform`: mypy за другую платформу счёл бы
    # одну из ветвей недостижимой.
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return True
    return bool(windll.kernel32.GetConsoleWindow())


def install(module: ModuleType = subprocess, *, console: bool | None = None) -> bool:
    """В процессе без консоли — `Popen` модуля `module` с `quiet_flags`.

    Вернуть, поставлена ли правка. Повторный вызов ничего не меняет.
    `console` — для тестов; по умолчанию `has_console()`."""
    if not CREATE_NO_WINDOW:
        return False
    if console is None:
        console = has_console()
    original = module.Popen
    if console or getattr(original, _MARK, False):
        return False

    class QuietPopen(original):  # type: ignore[misc, valid-type]
        def __init__(self, *args: Any, creationflags: int = 0, **kwargs: Any) -> None:
            super().__init__(*args, creationflags=quiet_flags(creationflags), **kwargs)

    setattr(QuietPopen, _MARK, True)
    QuietPopen.__name__ = QuietPopen.__qualname__ = original.__name__
    # `subprocess.run` и `check_output` берут `Popen` из модуля при вызове —
    # подмены имени в модуле хватает всем, кто пишет `subprocess.run(...)`.
    setattr(module, "Popen", QuietPopen)  # noqa: B010 — mypy не даёт присвоить тип
    return True
