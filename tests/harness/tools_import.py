"""Один способ получить модуль `tools/` в тестах харнесса (H-129).

Тест харнесса, загружавший модуль `tools/` по файлу (`spec_from_file_location`)
и клавший его в `sys.modules`, создавал вторую копию модуля. Под своим
настоящим именем копия подменяла запись, которую уже держали модули, собранные
раньше; под чужим — расходилась с той, которую импортируют сами модули
`tools/`. Классы и подмены расходились: `tree_state` не ловил `ConfigError`
чужой копии `decisions`, `monkeypatch` в `test_board_page` не доходил до
`board_refresh` (F-208, F-210, F-215). Проявлялось только под xdist и зависело
от порядка сбора.

Здесь — обычный импорт с `tools/` и `tools/hooks/` в `sys.path`: модуль
загружается один раз на процесс, и его получают все — тесты и сами модули
`tools/`. Путь пишется литералом `tools/<имя>.py`: по нему сканер чтений
(`test_levels.py`) видит, какой модуль читает тест группы.

Файл вне `tools/` (`tasks.py`, стенд `tests/browser`, модуль тестов) под
выбранным именем — `load_file`. Прямое `spec_from_file_location` и запись в
`sys.modules` в `tests/harness/` ловит сторож `test_tools_single_copy.py`.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import sys
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
HOOKS = TOOLS / "hooks"
SECTIONS_PACKAGE = "board_sections"
"""Пакет разделов доски (`tools/board_sections/`): модуль раздела — `board_sections.<имя>`."""


def _ensure_paths() -> None:
    # Так же кладут пути сами хуки: `tools/` — в начало, каталог хуков — в конец.
    if str(TOOLS) not in sys.path:
        sys.path.insert(0, str(TOOLS))
    if str(HOOKS) not in sys.path:
        sys.path.append(str(HOOKS))


def module_name(relative: str) -> str:
    """Имя импорта модуля `tools/` по его пути от корня дерева.

    `tools/<имя>.py` и `tools/hooks/<имя>.py` — `<имя>` (каталоги в `sys.path`),
    `tools/board_sections/<имя>.py` — `board_sections.<имя>`, `__init__.py`
    пакета — `board_sections`. Иной путь — `ValueError`: такого модуля помощник
    не отдаёт."""
    path = PurePosixPath(relative)
    parts = path.parts
    if path.suffix != ".py" or len(parts) < 2 or parts[0] != "tools":
        raise ValueError(f"{relative}: не модуль tools/<имя>.py")
    if len(parts) == 2:
        return path.stem
    if len(parts) == 3 and parts[1] == "hooks":
        return path.stem
    if len(parts) == 3 and parts[1] == SECTIONS_PACKAGE:
        return SECTIONS_PACKAGE if path.stem == "__init__" else f"{SECTIONS_PACKAGE}.{path.stem}"
    raise ValueError(f"{relative}: каталог модуля не в sys.path тестов харнесса")


def _same_file(first: str | os.PathLike[str] | None, second: Path) -> bool:
    if first is None:
        return False
    return os.path.normcase(str(Path(first).resolve())) == os.path.normcase(str(second.resolve()))


def tool(relative: str) -> Any:
    """Модуль `tools/` по пути от корня (`"tools/board.py"`) — одна копия на процесс.

    Модуль, уже загруженный под этим именем из другого файла (копия из
    временного дерева, подмена `sys.modules`), — `ImportError` с обоими путями:
    тест получил бы не тот модуль, который читает."""
    name = module_name(relative)
    target = ROOT / relative
    if not target.is_file():
        raise ImportError(f"{relative}: файла нет в дереве")
    _ensure_paths()
    module = importlib.import_module(name)
    if not _same_file(getattr(module, "__file__", None), target):
        raise ImportError(
            f"{relative}: под именем {name} загружен {getattr(module, '__file__', None)} —"
            " кто-то подменил sys.modules (H-129)"
        )
    return module


def load_file(path: Path, name: str) -> Any:
    """Файл вне `tools/` — модулем `name` в `sys.modules`.

    Под одним именем — одна копия: повторная загрузка того же файла отдаёт
    загруженный модуль, другой файл под занятым именем — `ImportError` (это и
    есть подмена). Модуль `tools/` — `ValueError`: его отдаёт `tool`."""
    if path.resolve().is_relative_to(TOOLS.resolve()):
        raise ValueError(f"{path}: модуль tools/ загружается через tool(), не по файлу")
    loaded = sys.modules.get(name)
    if loaded is not None:
        if _same_file(getattr(loaded, "__file__", None), path):
            return loaded
        raise ImportError(
            f"{name}: имя занято модулем {getattr(loaded, '__file__', None)}, а грузится {path}"
        )
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{path}: не загружается как модуль")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        del sys.modules[name]
        raise
    return module
