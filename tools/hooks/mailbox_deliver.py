"""Доставка ящика агента в контекст: хук `PostToolUse` и `PostToolUseFailure` (H-123).

Владелец пишет работающему агенту (`python tools/agent_mailbox.py send`, позже —
поле на доске, H-124); агенту не нужно помнить о ящике: после каждого вызова
инструмента хук отдаёт недоставленные ему сообщения
`hookSpecificOutput.additionalContext` и ставит отметки доставки. Устройство
ящика — docstring `tools/agent_mailbox.py`.

Получатель — по входу хука: `session_id` и `agent_id`. Проба H-123 (4.12.2026,
Claude Code 2.1.334 и 2.1.335, `claude -p` на пустом проекте): у вызова
инструмента изнутри субагента во входе `PreToolUse`/`PostToolUse` есть
`agent_id` и `agent_type`, у главной нити их нет. Поэтому сообщения сессии
(без `agent_id`) уходят главной нити, сообщения агента — только субагенту с
этим `agent_id`.

Почему после вызова, а не до: на `PreToolUse` стоят отказы (`guard.py`,
бюджет контекста H-110), и судьба `additionalContext` рядом с отказом
документацией не описана; после вызова текст ложится рядом с результатом
инструмента, а отметка ставится, когда вызов уже состоялся. `PostToolUseFailure`
— чтобы сообщение не ждало, пока вызовы подряд падают.

**Быстрый путь.** Хук стоит на каждом вызове каждой сессии, а ящик почти всегда
пуст: каталог доски — одна строка `.harness/config.toml`, прочитанная без
`tomllib` и `harness_config`, ящик — одним `stat`, вход хука — без `json`; нет файла или он
пуст — выход без вывода. Модуль ящика импортируется, только когда в ящике
что-то есть. Предел карточки — 20 мс на пустом ящике (замер — отчёт H-123).
Значение `[board] dir` не простого вида — путь отдаёт проверенный
`harness_config.load`, а не догадка.

**Открывается при отказе**, как все хуки проекта: внутренняя ошибка не мешает
вызову (код 0, без вывода), но пишется в журнал доски `journal.jsonl` и в
stderr — молчать о ней нельзя (Н3).

Только stdlib: хук запускается системным python.
"""

from __future__ import annotations

import os
import sys

# `typing` — только для mypy: на быстром пути каждый импорт стоит десятки
# миллисекунд (замер H-123: `tomllib` +43 мс, `pathlib` +33 мс, `json` +26 мс к
# запуску интерпретатора 54 мс на машине проекта). Отсюда же `os.path` вместо
# `pathlib` (PTH) и чтение одной строки настроек без `tomllib`.
TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Any

HOOKS = os.path.dirname(os.path.abspath(__file__))  # noqa: PTH100, PTH120
TOOLS = os.path.dirname(HOOKS)  # noqa: PTH120
ROOT = os.path.dirname(TOOLS)  # noqa: PTH120
if HOOKS not in sys.path:
    sys.path.append(HOOKS)

import hook_io  # noqa: E402 — вход и вывод хука в UTF-8 (H-147); только `sys`

EVENTS = ("PostToolUse", "PostToolUseFailure")
CONFIG_RELATIVE = (".harness", "config.toml")
BOARD_SECTION = "[board]"
BOARD_KEY = "dir"
MAILBOX_DIRNAME = "mailbox"
"""Совпадает с `agent_mailbox.MAILBOX_DIRNAME`: сверяет тест `test_mailbox.py`."""

WHITESPACE_AND_COLON = (b" ", b"\t", b"\r", b"\n", b":")
"""Что стоит между ключом и значением в JSON входа хука."""

NEWLINE = b"\n"
BACKSLASH = b"\\"


def _safe(session: str) -> str:
    # То же, что `agent_mailbox.safe_name`, без импорта `re`: быстрый путь.
    return "".join(ch if (ch.isascii() and ch.isalnum()) or ch in "_-" else "_" for ch in session)


def box_file(board: str, session: str) -> str:
    """Путь ящика сессии — как `agent_mailbox.box_path` (сверяет тест)."""
    return os.path.join(board, MAILBOX_DIRNAME, f"{_safe(session)}.jsonl")  # noqa: PTH118


def simple_board_dir(text: str) -> str | None:
    """Значение `[board] dir` простого вида: `dir = "отн/путь"` и, может быть,
    комментарий. Иное (кавычки другого вида, экранирование, абсолютный путь,
    `..`, ключ в другой записи) — `None`, и путь отдаёт проверенный
    `harness_config.load`. Это не разборщик TOML: ошибиться он может только в
    сторону медленного пути, а совпадение с `harness_config` сверяет тест."""
    section = None
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("["):
            section = stripped.split("#", 1)[0].strip()
            continue
        if section != BOARD_SECTION:
            continue
        key, sep, rest = stripped.partition("=")
        if not sep or key.strip() != BOARD_KEY:
            continue
        value = rest.strip()
        end = value.find('"', 1)
        if not value.startswith('"') or end < 0:
            return None
        tail = value[end + 1 :].strip()
        candidate = value[1:end]
        if (tail and not tail.startswith("#")) or not candidate:
            return None
        if "\\" in candidate or candidate.startswith("/") or ":" in candidate:
            return None
        if ".." in candidate.split("/"):
            return None
        return candidate
    return None


def board_dir(root: Any) -> str:
    """Каталог доски по настройкам дерева: простое значение — без `tomllib`,
    прочее — через `harness_config` (ошибки настроек — его, с подсказкой)."""
    base = os.fspath(root)
    config_path = os.path.join(base, *CONFIG_RELATIVE)  # noqa: PTH118
    with open(config_path, encoding="utf-8") as handle:  # noqa: PTH123
        value = simple_board_dir(handle.read())
    if value is not None:
        return os.path.join(base, *value.split("/"))  # noqa: PTH118
    sys.path.insert(0, TOOLS)
    import harness_config

    config = harness_config.load(base)
    return str(config.resolve(config.board.dir))


def deliver_slow(board: str, session: str, payload: dict[str, Any]) -> str | None:
    """Ящик не пуст: разбор, доставка, отметки — модулем ящика."""
    from pathlib import Path

    sys.path.insert(0, TOOLS)
    import agent_mailbox

    agent = payload.get("agent_id")
    transcript = payload.get("transcript_path")
    return agent_mailbox.deliver(
        Path(board) / MAILBOX_DIRNAME,
        session,
        agent if isinstance(agent, str) and agent else None,
        transcript_path=transcript if isinstance(transcript, str) else None,
    )


def _log_failure(board: str | None, session: str, error: BaseException, root: Any) -> None:
    text = f"mailbox_deliver: ящик не доставлен — {type(error).__name__}: {error}"
    print(text, file=sys.stderr)
    if board is None:
        return
    try:
        from pathlib import Path

        sys.path.insert(0, TOOLS)
        import board as desk_module

        desk_module.Board(base=Path(board), root=Path(os.fspath(root))).say(session, text)
    except Exception as journal_error:  # noqa: BLE001
        print(f"mailbox_deliver: журнал доски не записан — {journal_error!r}", file=sys.stderr)


def handle(payload: dict[str, Any], root: Any = ROOT) -> str | None:
    """Строка JSON для stdout или `None`, если доставлять нечего."""
    event = payload.get("hook_event_name")
    session = payload.get("session_id")
    if event not in EVENTS or not isinstance(session, str) or not session:
        return None
    board: str | None = None
    try:
        board = board_dir(root)
        try:
            size = os.stat(box_file(board, session)).st_size  # noqa: PTH116
        except FileNotFoundError:
            return None
        if size == 0:
            return None
        text = deliver_slow(board, session, payload)
    except Exception as error:  # noqa: BLE001
        # Открывается при отказе, но видимо: журнал доски и stderr (Н3).
        _log_failure(board, session, error, root)
        return None
    if not text:
        return None
    import json

    return json.dumps(
        {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}},
        ensure_ascii=False,
    )


def _string_field(raw: bytes, key: bytes) -> str | None:
    """Строковое поле верхнего уровня без разбора JSON: `json` стоит миллисекунды
    импорта на каждом вызове, а `session_id` и имя события — uuid и латиница без
    экранирования. Не нашлось или есть экранирование — `None`, и вход
    разбирается `json` целиком."""
    start = raw.find(b'"' + key + b'"')
    if start < 0:
        return None
    position = start + len(key) + 2
    while position < len(raw) and raw[position : position + 1] in WHITESPACE_AND_COLON:
        position += 1
    if raw[position : position + 1] != b'"':
        return None
    end = raw.find(b'"', position + 1)
    value = raw[position + 1 : end] if end > 0 else b""
    if not value or BACKSLASH in value:
        return None
    return value.decode("ascii", errors="replace")


def main() -> int:
    raw = hook_io.read_bytes()
    if not raw.strip():
        return 0
    session = _string_field(raw, b"session_id")
    event = _string_field(raw, b"hook_event_name")
    if session and event in EVENTS:
        # Быстрый путь: пустой ящик — выход до разбора входа.
        try:
            if os.stat(box_file(board_dir(ROOT), session)).st_size == 0:  # noqa: PTH116
                return 0
        except FileNotFoundError:
            return 0
        except Exception:  # noqa: BLE001
            pass  # ошибку покажет полный путь `handle` — с журналом доски
    import json

    payload = json.loads(raw)
    if not isinstance(payload, dict):
        return 0
    output = handle(payload)
    if output:
        sys.stdout.buffer.write(output.encode("utf-8") + NEWLINE)
    return 0


if __name__ == "__main__":
    try:
        exit_code = main()
    except Exception as exc:  # noqa: BLE001
        print(f"mailbox_deliver: {type(exc).__name__}: {exc}", file=sys.stderr)
        exit_code = 0
    raise SystemExit(exit_code)
