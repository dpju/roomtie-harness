"""Ввод на доске через локальный сервер в настоящем браузере (H-124).

Стенд — дерево раздела «Агенты» (`test_board_agents_browser.make_repo`: тема
проекта, живые сессии, открытый вопрос реестра) плюс сервер ввода
`tools/board_server.py` в потоке на свободном порту петли. Страница открыта с
сервера: поля ввода есть, отправка с карточки агента доходит до ящика H-123,
поиск, фильтр, черновик и фокус переживают перечитывание снимка, недоступный
сервер — плашка, а чтение продолжается. Режим `file://` без ввода сторожат
`test_board_page_browser.py` и `test_board_decisions.py`; здесь — контраст на
том же дереве.
"""

from __future__ import annotations

import importlib
import json
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("playwright.sync_api", reason="dev-группа: playwright не установлен (uv sync)")

from playwright.sync_api import Page
from tools_import import tool

pytestmark = [pytest.mark.browser]

ROOT = Path(__file__).resolve().parents[2]
for _path in (ROOT / "tools", Path(__file__).resolve().parent):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

# Стенд и модули харнесса — уже загруженной копией: повторное исполнение
# модуля стенда положило бы в sys.modules вторые копии board/board_page/
# harness_config (F-215).
stand = importlib.import_module("test_board_agents_browser")
server_mod = tool("tools/board_server.py")
board_page = stand.board_page
bench = stand.bench

WORKING = stand.WORKING
XSS = '<img src=x onerror="window.__pwned = 1">'


def make_stand(tmp: Path) -> tuple[Path, Any]:
    """Дерево раздела «Агенты» плюс запись с разметкой в реестре и в ящике."""
    repo, config = stand.make_repo(tmp)
    records = repo / config.registry.dir
    (records / "Q-002-razmetka.md").write_text(
        "# Q-002. Разметка в сути\n\n**Вид:** вопрос\n**Статус:** открыт\n"
        "**Задан:** 2026-12-04, H-118\n**Блокирует:** ничего\n**Умолчание:** нет — ждём\n"
        f"**Источник:** тест\n**Ответ владельца:** нет\n**Реализация:** нет\n\n## Суть\n\n{XSS}\n",
        encoding="utf-8",
    )
    box = repo / config.board.dir / "mailbox"
    box.mkdir(parents=True)
    line = {
        "id": "m-xss",
        "at": "2026-12-05T10:00:00+03:00",
        "from": XSS,
        "to_session": stand.IDLE,
        "to_agent": None,
        "text": XSS,
        "reply_to": None,
    }
    (box / f"{stand.IDLE}.jsonl").write_text(
        json.dumps(line, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return repo, config


@pytest.fixture(scope="module")
def browser_path() -> Path:
    path: Path = bench.require_browser()
    return path


@pytest.fixture
def served(tmp_path: Path) -> Iterator[tuple[Any, Path, Any]]:
    repo, config = make_stand(tmp_path)
    board_page.refresh(repo, config)
    server = server_mod.BoardServer(repo, 0, projects_dir=tmp_path / "transcripts")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server, repo, config
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)


@pytest.fixture
def page(
    served: tuple[Any, Path, Any], tmp_path: Path, browser_path: Path
) -> Iterator[tuple[Page, Any, Path, Any]]:
    server, repo, config = served
    with (
        bench.bench_playwright() as playwright,
        bench.launched(playwright, browser_path, tmp_path / "profile") as context,
    ):
        tab = context.new_page()
        tab.goto(server.url + "#tab=agents")
        tab.wait_for_selector("[data-section='agents'] .board-agent")
        yield tab, server, repo, config


def test_serve_mode_has_fields_and_file_mode_does_not(
    page: tuple[Page, Any, Path, Any],
) -> None:
    tab, _server, repo, config = page
    assert tab.evaluate("document.body.dataset.mode") == "serve"
    assert tab.evaluate("typeof Board.submit") == "function"
    assert (
        tab.locator(".board-agent .board-input-box").count() == tab.locator(".board-agent").count()
    )
    tab.goto(f"{_server.url}#tab=decisions")
    tab.wait_for_selector("[data-section='decisions'] .board-dec")
    assert tab.locator("[data-number='Q-001'] [data-decide='Q-001'] textarea").count() == 1
    tab.goto((repo / config.board.dir / "board.html").as_uri() + "#tab=agents")
    tab.wait_for_selector("[data-section='agents'] .board-agent")
    assert tab.evaluate("Board.submit") is None
    assert tab.locator("form, textarea").count() == 0
