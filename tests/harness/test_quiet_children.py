"""H-184, F-266: дочерние процессы фоновых инструментов без окна консоли.

Эпизод: сервер доски с диспетчером под `pythonw` (задание Планировщика) звал
`git` на каждом проходе, и каждый открывал своё окно консоли — оно мигало
раз в несколько секунд.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path
from typing import Any, ClassVar

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import quiet_children  # noqa: E402

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="консоли и окна — Windows")


class _Recorder:
    """`Popen`, запоминающий флаги вместо запуска."""

    seen: ClassVar[list[int]] = []

    def __init__(self, *args: Any, creationflags: int = 0, **kwargs: Any) -> None:
        del args, kwargs
        type(self).seen.append(creationflags)


def _fake_module() -> types.ModuleType:
    module = types.ModuleType("fake_subprocess")
    _Recorder.seen = []
    module.Popen = _Recorder  # type: ignore[attr-defined]
    return module


@windows_only
def test_without_console_every_child_gets_no_window() -> None:
    module = _fake_module()
    assert quiet_children.install(module, console=False) is True
    module.Popen(["git", "status"])
    module.Popen(["git", "status"], creationflags=quiet_children.CREATE_NEW_PROCESS_GROUP)
    assert _Recorder.seen == [
        quiet_children.CREATE_NO_WINDOW,
        quiet_children.CREATE_NO_WINDOW | quiet_children.CREATE_NEW_PROCESS_GROUP,
    ]


@windows_only
def test_background_flags_hide_the_console_instead_of_dropping_it() -> None:
    # С `DETACHED_PROCESS` консоли нет вовсе, и Windows не принимает
    # `CREATE_NO_WINDOW` — дети фонового процесса снова мигали бы окнами.
    flags = quiet_children.BACKGROUND_FLAGS
    assert flags & quiet_children.CREATE_NO_WINDOW
    assert not flags & quiet_children.DETACHED_PROCESS


_PROBE = """
import subprocess, sys
sys.path.insert(0, sys.argv[1])
import quiet_children
if sys.argv[3] == "fix":
    quiet_children.install()
child = (
    "import ctypes, sys; h = ctypes.windll.kernel32.GetConsoleWindow();"
    "open(sys.argv[1], 'w').write(str(bool(h and ctypes.windll.user32.IsWindowVisible(h))))"
)
subprocess.run([sys.argv[4], "-c", child, sys.argv[2]], check=True)
"""
