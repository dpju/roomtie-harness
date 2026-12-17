"""Разделы доски 2.0 — подключаемые модули (H-114).

Каркас доски (`tools/board_data.py`, `tools/board_page.py`) находит разделы
**обходом этого пакета**, а не перечнем в общем файле: волна 4 вехи
M-Harness2 добавляет четыре раздела параллельно (агенты, решения, роадмап
продукта, роадмап харнесса), и общий перечень был бы местом конфликта всех
четырёх веток.

Модуль раздела — файл `<имя>.py` в этом каталоге (имя без `_` в начале) —
отдаёт:

* `NAME` — имя раздела: ключ в снимке, вкладка в `location.hash`, имя файлов
  фрагментов `tools/board_assets/sections/<NAME>.js|.css`;
* `TITLE` — заголовок вкладки;
* `ORDER` — порядок вкладки (меньше — левее);
* `collect(root, config) -> dict` — данные раздела: `{"data": …, "incomplete":
  [строки]}`. `incomplete` — чего раздел не увидел (Н12): «стенограмма не
  читается», «показаны 20 последних записей журнала». Данные — только
  JSON-совместимые значения; текст из файлов отдаётся как есть, экранирует
  его страница (`textContent`).

Фрагмент JS раздела регистрирует отрисовку: `Board.register(NAME, {render})`
(контракт — в `tools/board_assets/core.js`). Фрагмент CSS пишет только на
переменных `--board-*`: тема проекта подменяет их значения, а не правила.

Модуль, который не импортируется или не отдаёт обязательного, не роняет доску:
он становится разделом с полем `error` (Н3 — ошибка видна, а не проглочена).

Только stdlib: пакет импортирует асинхронный хук `board_refresh.py`.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SECTIONS_DIR = Path(__file__).resolve().parent
"""Каталог разделов по умолчанию — этот пакет."""

REQUIRED = ("NAME", "TITLE", "ORDER", "collect")
"""Что обязан отдать модуль раздела."""

Collect = Callable[[Path, Any], dict[str, Any]]


@dataclass(frozen=True)
class Discovered:
    """Найденный модуль раздела: либо `collect`, либо текст ошибки загрузки."""

    name: str
    title: str
    order: int
    collect: Collect | None
    error: str | None


def discover(directory: Path = SECTIONS_DIR) -> list[Discovered]:
    """Модули разделов каталога в порядке `ORDER`, затем имени.

    Ошибка загрузки модуля — раздел с `error` и именем файла вместо `NAME`:
    человек видит, какой раздел сломан, остальные собираются.
    """
    found: list[Discovered] = []
    for path in sorted(directory.glob("*.py")):
        if path.name.startswith("_"):
            continue
        found.append(_load(path))
    return sorted(found, key=lambda item: (item.order, item.name))


def _load(path: Path) -> Discovered:
    alias = f"board_sections_{path.parent.name}_{path.stem}"
    try:
        module = _import(path, alias)
        return Discovered(
            name=str(module.NAME),
            title=str(module.TITLE),
            order=int(module.ORDER),
            collect=module.collect,
            error=None,
        )
    except Exception as exc:  # noqa: BLE001 — ошибка раздела уходит в его поле `error`
        return Discovered(
            name=path.stem,
            title=path.stem,
            order=10_000,
            collect=None,
            error=f"{type(exc).__name__}: {exc}",
        )


def _import(path: Path, alias: str) -> Any:
    """Модуль раздела по пути файла; не модуль или без обязательного — исключение."""
    spec = importlib.util.spec_from_file_location(alias, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"не загружается как модуль: {path.name}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[alias] = module
    spec.loader.exec_module(module)
    missing = [attribute for attribute in REQUIRED if not hasattr(module, attribute)]
    if missing:
        raise AttributeError(f"модуль раздела не отдаёт {', '.join(missing)}")
    return module
