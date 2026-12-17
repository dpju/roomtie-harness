"""Запись файлов, лежащих под git: UTF-8 и всегда LF (H-039, F-083).

`Path.write_text(text, encoding="utf-8")` без `newline` на Windows переводит
`\\n` в CRLF, а дерево хранит LF (`.gitattributes`: `* text=auto eol=lf`).
После такой записи `git status` показывает файл «изменённым» без
содержательного диффа, а в автономной сессии возврат файла предохранителем
может остановиться вопросом (эпизод F-083). Генераторы `tools/gen_*.py` с
H-035 передавали `newline="\\n"` каждый сам; здесь — один помощник на все
`tools/*.py`, пишущие под git, и тест `tests/harness/test_generators.py`
краснеет на `write_text(`/`open(…, "w")` без `newline="\\n"` в таких файлах.

Журналы `var/`, доска `.claude/board/`, отчёты `.claude/outbox/`, состояние
`.git/` под git не лежат — их писатели помощник не обязаны использовать.
"""

from __future__ import annotations

import contextlib
import os
import tempfile
from pathlib import Path


def write_text_lf(path: Path, text: str) -> None:
    """Записать `text` в `path` как UTF-8 с LF; каталог создаётся."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def replace_text_lf(path: Path, text: str) -> None:
    """Записать `text` в `path` атомарно: UTF-8, LF, временный файл рядом и
    `os.replace` (H-108).

    Файл, который правят командой поверх ручных правок (запись реестра решений
    `tools/decisions.py`), не должен остаться обрезанным, если запись прервали:
    читатель видит либо прежний текст, либо новый целиком. Временный файл — в
    том же каталоге: `Path.replace` (`os.replace`) атомарен только в пределах
    одного тома."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        temporary.replace(path)
    except BaseException:
        with contextlib.suppress(OSError):
            temporary.unlink()
        raise
