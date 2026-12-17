"""Раздел «Агенты» доски в настоящем браузере (H-117): страница `file://`.

Данные раздела проверяет `test_board_agents.py`; здесь — то, что видит
владелец: флагнутое первым (панель «Нужен владелец» над деревом, флагнутая
сессия — первой), счётчик на вкладке, модель на каждой карточке, свёрнутые
завершённые субагенты. Тема — настоящая (копия настроек, слоя темы и файлов
дизайн-системы), стенограммы — синтетические образцы H-105.
"""

from __future__ import annotations

import json
import shutil
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("playwright.sync_api", reason="dev-группа: playwright не установлен (uv sync)")

from playwright.sync_api import Page
from tools_import import load_file, tool

pytestmark = [pytest.mark.browser]

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
SAMPLES = Path(__file__).parent / "bad_samples" / "transcripts"

WORKING = "11111111-2222-3333-4444-555555555555"
IDLE = "44444444-0000-0000-0000-000000000000"
QUIET = "55555555-0000-0000-0000-000000000000"
LOOP = "77777777-6666-5555-4444-333333333333"
A1 = "a1000000000000001"


def _load(path: Path, name: str) -> Any:
    return load_file(path, name)


board = tool("tools/board.py")
harness_config = tool("tools/harness_config.py")
board_page = tool("tools/board_page.py")
sys.path.insert(0, str(ROOT / "tests" / "browser"))
bench = _load(ROOT / "tests" / "browser" / "browser_bench.py", "browser_bench")


def _assistant(session: str, model: str, entrypoint: str, tokens: int) -> str:
    record = {
        "type": "assistant",
        "timestamp": "2026-12-03T15:30:00.000Z",
        "isSidechain": False,
        "entrypoint": entrypoint,
        "sessionId": session,
        "message": {
            "role": "assistant",
            "model": model,
            "content": [
                {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "git log -1"}}
            ],
            "usage": {"input_tokens": 1, "cache_read_input_tokens": tokens},
        },
    }
    return json.dumps(record, ensure_ascii=False) + "\n"


def make_repo(tmp: Path) -> tuple[Path, Any]:
    """Дерево с темой проекта и четырьмя живыми сессиями: две ждут владельца."""
    repo = tmp / "repo"
    (repo / ".harness").mkdir(parents=True)
    shutil.copy(ROOT / ".harness" / "config.toml", repo / ".harness" / "config.toml")
    config = harness_config.load(repo)
    for rel in (config.board.theme_css, *config.board.theme_files):
        if rel:
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / rel, repo / rel)
    fonts = ROOT / config.board.theme_files[0]
    if (fonts.parent / "fonts").is_dir():
        shutil.copytree(
            fonts.parent / "fonts", repo / Path(config.board.theme_files[0]).parent / "fonts"
        )
    transcripts_dir = tmp / "transcripts"
    transcripts_dir.mkdir()
    shutil.copyfile(SAMPLES / "main-thread.jsonl", transcripts_dir / f"{WORKING}.jsonl")
    shutil.copytree(SAMPLES / "subagents", transcripts_dir / WORKING / "subagents")
    (transcripts_dir / f"{IDLE}.jsonl").write_text(
        _assistant(IDLE, "claude-opus-5-5", "claude-vscode", 520_000), encoding="utf-8"
    )
    (transcripts_dir / f"{QUIET}.jsonl").write_text(
        _assistant(QUIET, "<synthetic>", "claude-vscode", 10_000), encoding="utf-8"
    )
    (transcripts_dir / f"{LOOP}.jsonl").write_text(
        _assistant(LOOP, "claude-sonnet-5-5", "sdk-cli", 90_000), encoding="utf-8"
    )
    records = repo / config.registry.dir
    records.mkdir(parents=True)
    (records / "Q-001-os-vremeni.md").write_text(
        "# Q-001. Ось времени диаграммы\n\n**Вид:** вопрос\n**Статус:** открыт\n"
        "**Задан:** 2026-12-04, H-118\n**Блокирует:** ничего\n**Умолчание:** нет — ждём\n"
        "**Источник:** тест\n**Ответ владельца:** нет\n**Реализация:** нет\n\n## Суть\n\nВопрос.\n",
        encoding="utf-8",
    )
    desk = board.Board(base=repo / config.board.dir, root=repo)
    for session, task in ((QUIET, "T-201"), (LOOP, None), (IDLE, "H-118"), (WORKING, "H-117")):
        desk.register(session)
        if task:
            desk.note_task(session, task)
        desk.note_transcript(session, str(transcripts_dir / f"{session}.jsonl"))
    desk.set_waiting(
        WORKING, A1, board.WAITING_PERMISSION, event="PermissionRequest", detail="Bash: git push"
    )
    desk.set_waiting(IDLE, None, board.WAITING_INPUT, event="Notification", detail="ждёт ввода")
    return repo, config


@pytest.fixture(scope="module")
def browser_path() -> Path:
    path: Path = bench.require_browser()
    return path


@pytest.fixture
def page(tmp_path: Path, browser_path: Path) -> Iterator[Page]:
    repo, config = make_repo(tmp_path)
    path = board_page.refresh(repo, config)
    with (
        bench.bench_playwright() as playwright,
        bench.launched(playwright, browser_path, tmp_path / "profile") as context,
    ):
        tab = context.new_page()
        tab.goto(path.as_uri() + "#tab=agents")
        tab.wait_for_selector("[data-section='agents'] .board-agent")
        yield tab


def test_flagged_first_and_counted_on_tab(page: Page) -> None:
    count = page.inner_text("[data-tab='agents'] .board-tab-count")
    # Блоки: субагент ждёт разрешения, сессия ждёт ответа. Q-001 сессия спросила
    # без объявленного ожидания — работает дальше, в счётчик не входит (H-142).
    assert count == "2"
    assert page.locator(".board-agents-owner-row").count() == 2
    asked = page.locator(".board-agents-asked")
    assert asked.evaluate("node => node.open") is False, "спрос — свёрнутым списком"
    assert "Спросили, работают дальше: 1" in asked.locator("summary").inner_text()
    first_panel = page.locator("[data-section='agents'] .board-panel").first
    assert "Нужен владелец" in first_panel.inner_text()
    sessions = page.locator(".board-agents-tree").first
    top = sessions.locator(":scope > .board-agent").first
    assert top.get_attribute("data-agent") in (WORKING, IDLE)
    assert page.locator(".board-agent-flagged").count() == 2
    flagged = page.locator(f"[data-agent='{WORKING}/{A1}']")
    assert "board-agent-flagged" in (flagged.get_attribute("class") or "")
