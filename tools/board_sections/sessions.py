"""Раздел «Сессии» доски 2.0 (H-114): живые сессии и журнал доски.

Перенос нынешней панели H-003/H-004 в модуль раздела — образец для разделов
волны 4. Данные — с доски сессий (`tools/board.py`) в каталоге `[board] dir`
настроек; свежесть сессии (свежая / тёплая / холодная) страница считает сама
от `heartbeat`, чтобы точка не устаревала между сборками снимка.

**Поручение (H-140).** У карточки сессии — поручение владельца в его словах
(хук доски, `tools/owner_order.py`), последний короткий ответ владельца
отдельно и номер объявленной карточки с названием из `tasks/`. Поручения нет —
строка с причиной (Н12). `key` — полный id сессии: по нему кнопка «к агенту»
находит узел раздела «Агенты».

Путь файла вне дерева отдаётся хвостом (`tail`) с признаком `outside`, полный —
отдельным полем для подсказки: абсолютный путь ломал колонку (H-004).
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import Any

import board
import owner_order

NAME = "sessions"
TITLE = "Сессии"
ORDER = 10

FILES_PER_SESSION = 10
JOURNAL_ROWS = 20
FRESH_SECONDS = 5 * 60
WARM_SECONDS = 30 * 60
OUTSIDE_TAIL = 2
"""Сколько последних компонентов пути показывать для файла вне дерева."""


def is_outside_tree(path: str) -> bool:
    """Путь, который `Board.relative` не смог привести к корню дерева."""
    posix = path.replace("\\", "/")
    return (
        PurePosixPath(posix).is_absolute()
        or (len(posix) > 2 and posix[1] == ":" and posix[2] == "/")
        or posix == ".."
        or posix.startswith("../")
    )


def path_entry(path: str, touched: float) -> dict[str, Any]:
    posix = path.replace("\\", "/")
    if not is_outside_tree(path):
        return {"path": posix, "outside": False, "tail": posix, "ts": round(touched * 1000)}
    parts = [part for part in PurePosixPath(posix).parts if part not in ("/", "..", ".")]
    tail = "/".join(parts[-OUTSIDE_TAIL:]) if parts else posix
    return {"path": posix, "outside": True, "tail": f"…/{tail}", "ts": round(touched * 1000)}


ORDER_NONE = (
    "поручение не прочитано: запись сессии сделана до хука H-140 и без пути стенограммы — "
    "появится со следующим сообщением владельца"
)
"""Причина, когда хук не видел сообщения и не читал стенограмму (запись до H-140).

Утверждать «сообщений владельца не было» здесь нельзя: живая сессия, начатая до
H-140, их получала (вердикт critic по H-140, 7.12.2026)."""


def _order_from_transcript(
    info: board.SessionInfo,
) -> tuple[dict[str, object] | None, dict[str, object] | None, str | None]:
    """Поручение записи без `order` и `order_missing` — из стенограммы, только чтением.

    Запись, сделанная до H-140, не несёт ни поручения, ни причины; хук дочитает
    её на следующем событии, а до того страница читает стенограмму сама и не пишет
    в файл сессии. Возвращает поручение, реплику и причину неудачи."""
    if not info.transcript:
        return None, None, None
    try:
        found = owner_order.from_transcript(Path(info.transcript))
    except FileNotFoundError:
        return None, None, f"стенограммы нет по пути {info.transcript}"
    except OSError as error:
        return None, None, f"стенограмма не читается: {info.transcript} ({error})"
    if found.order is None:
        return None, None, "в стенограмме нет сообщения владельца"
    return found.order, found.reply, None


def order_view(info: board.SessionInfo) -> dict[str, Any]:
    """Поручение сессии для страницы: текст или причина его отсутствия — не пусто."""

    def entry(value: dict[str, object] | None) -> dict[str, Any] | None:
        if value is None:
            return None
        since = value.get("since")
        chars = value.get("chars")
        text = str(value.get("text", ""))
        return {
            "text": text,
            "chars": chars if isinstance(chars, int) else len(text),
            "since": round(since * 1000) if isinstance(since, int | float) and since else None,
            "source": str(value.get("source", "")),
        }

    raw_order, raw_reply, reason = info.order, info.reply, None
    if raw_order is None and info.order_missing is None:
        raw_order, found_reply, reason = _order_from_transcript(info)
        raw_reply = raw_reply or found_reply
    order = entry(raw_order)
    missing = None
    if order is None:
        if info.order_missing:
            missing = f"поручения нет: {info.order_missing}"
        elif reason:
            missing = f"поручения нет: {reason}"
        else:
            missing = ORDER_NONE
    return {"order": order, "reply": entry(raw_reply), "order_missing": missing}


def card_view(root: Path, number: str | None) -> dict[str, Any] | None:
    """Объявленная карточка: номер и название из `tasks/`; нет файла — причина."""
    if number is None:
        return None
    title = owner_order.card_title(root, number)
    return {
        "number": number,
        "title": title,
        "missing": None if title else f"карточки {number} в tasks/ нет",
    }


def collect(root: Path, config: Any) -> dict[str, Any]:
    desk = board.Board(base=root / config.board.dir, root=root)
    sessions = desk.others("")
    incomplete: list[str] = []
    rows: list[dict[str, Any]] = []
    for info in sessions:
        files = sorted(info.touched.items(), key=lambda item: item[1], reverse=True)
        if len(files) > FILES_PER_SESSION:
            incomplete.append(
                f"сессия {info.short_id}: показаны {FILES_PER_SESSION} последних файлов "
                f"из {len(files)}"
            )
        rows.append(
            {
                "id": info.short_id,
                "key": info.session_id,
                "task": info.task,
                "card": card_view(root, info.task),
                **order_view(info),
                "heartbeat": round(info.heartbeat * 1000),
                "files": [path_entry(path, ts) for path, ts in files[:FILES_PER_SESSION]],
            }
        )
    journal = desk.journal_tail(JOURNAL_ROWS)
    if len(journal) >= JOURNAL_ROWS:
        incomplete.append(f"журнал: показаны {JOURNAL_ROWS} последних записей")
    return {
        "data": {
            "count": len(rows),
            "fresh_seconds": FRESH_SECONDS,
            "warm_seconds": WARM_SECONDS,
            "sessions": rows,
            "journal": [
                {"id": entry.get("short_id", "?"), "text": entry.get("text", "")}
                for entry in reversed(journal)
            ],
        },
        "incomplete": incomplete,
    }
