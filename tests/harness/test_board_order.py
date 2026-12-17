"""Поручение владельца на доске: сессии и агенты (H-140).

Эпизод 6.12.2026: по доске нельзя было понять, что каждая сессия делает для
владельца — номер карточки, чаще «задача не объявлена», тронутые файлы; у
агента — последний инструмент. Здесь проверяется то, чем доска может соврать:

* короткая реплика («да», «продолжай») подменяет поручение;
* в поручение попадают служебные вставки (`<system-reminder>`, вывод хуков);
* у сессии номер карточки без названия;
* поручения нет — и поле пустое, без причины (Н12);
* у агента снова «последнее действие» вместо задачи.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
SAMPLES = Path(__file__).parent / "bad_samples" / "transcripts"

SESSION = "11111111-2222-3333-4444-555555555555"
A1 = "a1000000000000001"

if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


board = tool("tools/board.py")
harness_config = tool("tools/harness_config.py")
owner_order = tool("tools/owner_order.py")
board_hook = tool("tools/hooks/board_hook.py")

_SECTIONS: dict[str, Any] = {}


def section(name: str) -> Any:
    """Модуль раздела — при первом вызове, не при сборе (F-208, как в test_board_agents)."""
    if name not in _SECTIONS:
        _SECTIONS[name] = tool(f"tools/board_sections/{name}.py")
    return _SECTIONS[name]


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    (path / ".harness").mkdir(parents=True)
    shutil.copy(ROOT / ".harness" / "config.toml", path / ".harness" / "config.toml")
    return path


@pytest.fixture
def config(repo: Path) -> Any:
    return harness_config.load(repo)


@pytest.fixture
def desk(repo: Path, config: Any) -> Any:
    return board.Board(base=repo / config.board.dir, root=repo)


def _prompt(desk: Any, text: str, transcript: str = "") -> None:
    payload: dict[str, Any] = {
        "hook_event_name": "UserPromptSubmit",
        "session_id": SESSION,
        "prompt": text,
    }
    if transcript:
        payload["transcript_path"] = transcript
    board_hook.handle(payload, desk)


ORDER = "Разбери очередь харнесса и слей готовые ветки после полного verify"


# --- хук: поручение и реплика -------------------------------------------------------


def test_short_reply_does_not_replace_order(desk: Any) -> None:
    _prompt(desk, ORDER)
    _prompt(desk, "да, продолжай")
    info = desk.session(SESSION)
    assert info.order["text"] == ORDER
    assert info.reply["text"] == "да, продолжай"


def test_first_message_is_order_even_if_short(desk: Any) -> None:
    _prompt(desk, "слей h/080 и h/084")
    info = desk.session(SESSION)
    assert info.order["text"] == "слей h/080 и h/084"
    assert info.reply is None


def test_long_message_replaces_order_and_drops_old_reply(desk: Any) -> None:
    _prompt(desk, ORDER)
    _prompt(desk, "продолжай")
    second = "Теперь подготовь карточки по замечаниям к доске: сессии, агенты, роадмап"
    _prompt(desk, second)
    info = desk.session(SESSION)
    assert info.order["text"] == second
    assert info.reply is None, "реплика относится к прежнему поручению"


def test_slash_command_is_order(desk: Any) -> None:
    _prompt(desk, ORDER)
    _prompt(
        desk,
        "<command-message>wave</command-message>\n<command-name>/wave</command-name>\n"
        "<command-args>1 docs/x.md</command-args>",
    )
    assert desk.session(SESSION).order["text"] == "/wave 1 docs/x.md"


# --- служебные вставки ---------------------------------------------------------------


def test_service_inserts_are_not_order_text(desk: Any) -> None:
    _prompt(
        desk,
        "<system-reminder>напоминание харнесса</system-reminder>\n"
        "Сделай карточку по доске сессий и агентов, с переходом между вкладками\n"
        "<ide_opened_file>The user opened the file x.py in the IDE.</ide_opened_file>",
    )
    text = desk.session(SESSION).order["text"]
    assert text == "Сделай карточку по доске сессий и агентов, с переходом между вкладками"
    assert "<" not in text and "напоминание" not in text


def test_long_order_is_clipped_with_mark(desk: Any) -> None:
    long = "поручение " * 500
    _prompt(desk, long)
    order = desk.session(SESSION).order
    assert len(order["text"]) <= owner_order.ORDER_LIMIT_CHARS + 1
    assert order["text"].endswith("…") and order["chars"] == len(long.strip())


# --- стенограмма: --resume без нового сообщения --------------------------------------


def _user(text: Any, **extra: Any) -> dict[str, Any]:
    return {
        "type": "user",
        "timestamp": "2026-12-06T10:00:00.000Z",
        "isSidechain": False,
        "message": {"role": "user", "content": text},
        **extra,
    }


def test_resume_reads_order_from_transcript(desk: Any, tmp_path: Path) -> None:
    path = tmp_path / f"{SESSION}.jsonl"
    records = [
        _user("<ide_opened_file>файл</ide_opened_file>", isMeta=True),
        _user([{"type": "text", "text": ORDER}]),
        {"type": "assistant", "message": {"role": "assistant", "content": []}},
        _user([{"type": "tool_result", "tool_use_id": "t", "content": "вывод"}]),
        _user("Сводка прежнего разговора " * 20, isCompactSummary=True),
        _user("Поручение субагента, длинное, его не брать " * 3, isSidechain=True),
        _user("продолжай"),
    ]
    path.write_text(
        "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
        encoding="utf-8",
    )
    board_hook.handle(
        {"hook_event_name": "SessionStart", "session_id": SESSION, "transcript_path": str(path)},
        desk,
    )
    info = desk.session(SESSION)
    assert info.order["text"] == ORDER and info.order["source"] == owner_order.SOURCE_TRANSCRIPT
    assert info.reply["text"] == "продолжай"


# --- раздел «Сессии» -----------------------------------------------------------------


def test_session_shows_card_number_with_title(repo: Path, config: Any, desk: Any) -> None:
    (repo / "tasks").mkdir()
    (repo / "tasks" / "H-140-board-order.md").write_text(
        "# H-140. Доска: поручение владельца\n\n**Статус:** в работе\n", encoding="utf-8"
    )
    _prompt(desk, "Исполни H-140: поручение владельца на доске сессий")
    [row] = section("sessions").collect(repo, config)["data"]["sessions"]
    assert row["card"] == {
        "number": "H-140",
        "title": "Доска: поручение владельца",
        "missing": None,
    }
    assert row["order"]["text"].startswith("Исполни H-140")
    assert row["key"] == SESSION


# --- раздел «Агенты» -----------------------------------------------------------------


def _walk(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for node in nodes:
        found.append(node)
        found.extend(_walk([*node["children"], *node["finished_children"]]))
    return found
