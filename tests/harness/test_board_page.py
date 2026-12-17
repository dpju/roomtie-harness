"""Страница доски 2.0 (H-114, наследует H-003/H-004): каркас без данных внутри.

Страница — шаблон, ядро и фрагменты разделов; данные — внешним скриптом
`board-data.js`. Проверяется то, что обещает каркас: нет `meta refresh` и сети,
данные не впечатаны, разделы находятся без правки каркаса, тема — отдельный
слой (без неё страница собирается), два режима, честность о свежести в ядре
скрипта, частота сборки в хуке. Поведение в браузере (поиск переживает
перечитывание данных, экранирование, плашки) —
`tests/harness/test_board_page_browser.py`.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
HARNESS = Path(__file__).resolve().parent
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))

from test_board_data import (  # noqa: E402
    board,
    board_data,
    board_page,
    card,
    write_config,
)

board_hook = tool("tools/hooks/board_hook.py")
board_refresh = tool("tools/hooks/board_refresh.py")

REFRESH_EVENTS = (
    "SessionStart",
    "UserPromptSubmit",
    "PostToolUse",
    "SubagentStart",
    "SubagentStop",
    "Notification",
    "Stop",
    "SessionEnd",
)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "tasks").mkdir()
    card(tmp_path, "H-010", "Очередная", "в очереди")
    return tmp_path


@pytest.fixture
def config(repo: Path) -> Any:
    return write_config(repo, theme_css="", theme_files="theme_files = []")


def page(repo: Path, config: Any, **kwargs: Any) -> str:
    text: str = board_page.render(repo, config, **kwargs)[0]
    return text


def test_page_has_no_meta_refresh_and_no_network(repo: Path, config: Any) -> None:
    text = page(repo, config)
    assert "http-equiv" not in text
    assert "http://" not in text
    assert "https://" not in text
    assert "<link" not in text, "всё инлайном: страница не тянет файлов, кроме снимка"


# Критерий H-117: флаг «нужен владелец» — на странице не позже 15 с. Худший
# случай — период перечитывания плюс сборка снимка (~1,8 с замером H-117, до
# ~2–5 с под нагрузкой verify): при 15 с замер дал 15,2 с.
FLAG_DEADLINE_SECONDS = 15
BUILD_UNDER_LOAD_SECONDS = 5


def test_data_comes_from_external_script(repo: Path, config: Any) -> None:
    desk = board.Board(base=repo / config.board.dir, root=repo)
    desk.register("aaaa1111")
    desk.say("aaaa1111", "сообщение-маркер")
    text = page(repo, config)
    assert 'data-file="board-data.js"' in text
    assert "createElement('script')" in text
    assert "window.__BOARD__" in text
    # Данные не впечатаны: сессия и журнал — только в снимке.
    assert "aaaa1111" not in text
    assert "сообщение-маркер" not in text
    assert f'data-refresh="{config.board.refresh_seconds}"' in text


def test_page_rewritten_only_when_template_changes(repo: Path, config: Any) -> None:
    path, digest = board_page.ensure_page(repo, config)
    assert f'data-template="{digest}"' in path.read_text(encoding="utf-8")
    path.write_text(path.read_text(encoding="utf-8") + "<!-- след -->", encoding="utf-8")
    board_page.ensure_page(repo, config)
    assert "<!-- след -->" in path.read_text(encoding="utf-8"), "тот же шаблон — без записи"

    (repo / "theme.css").write_text(":root { --board-ink: #000; }", encoding="utf-8")
    themed = write_config(repo, theme_css="theme.css", theme_files="theme_files = []")
    _, new_digest = board_page.ensure_page(repo, themed)
    assert new_digest != digest
    assert "<!-- след -->" not in path.read_text(encoding="utf-8")


def test_section_found_without_touching_the_shell(tmp_path: Path, repo: Path, config: Any) -> None:
    sections = tmp_path / "sections"
    assets = tmp_path / "assets"
    sections.mkdir()
    assets.mkdir()
    (sections / "probe.py").write_text(
        'NAME = "probe"\nTITLE = "Проба"\nORDER = 5\n'
        'def collect(root, config):\n    return {"data": {"count": 1}, "incomplete": []}\n',
        encoding="utf-8",
    )
    (assets / "probe.js").write_text("Board.register('probe', {render: function () {}});", "utf-8")
    (assets / "probe.css").write_text(".board-probe { color: var(--board-ink); }", "utf-8")
    text = page(repo, config, sections_dir=sections, section_assets_dir=assets)
    assert "Board.register('probe'" in text
    assert ".board-probe" in text
    board_page.refresh(repo, config, sections_dir=sections, section_assets_dir=assets)
    snapshot = board_data.read(board_data.data_path(repo, config))
    assert snapshot and [item["name"] for item in snapshot["sections"]] == ["probe"]


def test_theme_files_inlined_with_urls_from_board_dir(repo: Path) -> None:
    (repo / "ds").mkdir()
    (repo / "ds" / "tokens.css").write_text(
        '@font-face { src: url("fonts/a.woff2"); } .x { fill: url(#hatch); '
        "background: url(data:image/png;base64,AA); }",
        encoding="utf-8",
    )
    (repo / "theme.css").write_text(':root { --board-class-tab: "tabs__item"; }', "utf-8")
    config = write_config(
        repo, theme_css="theme.css", theme_files='theme_files = ["ds/tokens.css"]'
    )
    text = page(repo, config)
    depth = len(Path(config.board.dir).parts)
    assert f'url("{"../" * depth}ds/fonts/a.woff2")' in text
    assert "url(#hatch)" in text
    assert "url(data:image/png;base64,AA)" in text
    assert '--board-class-tab: "tabs__item"' in text


# --- хуки ----------------------------------------------------------------------


def _event(name: str = "PostToolUse") -> dict[str, Any]:
    return {"hook_event_name": name, "session_id": "aaaa1111"}


def test_refresh_hook_throttles_to_three_seconds(repo: Path, config: Any) -> None:
    assert board_refresh.handle(_event(), repo, now=1_000.0) == "built"
    data = board_data.data_path(repo, config)
    assert data.exists()
    assert (repo / config.board.dir / "board.html").exists()
    assert board_refresh.handle(_event("Stop"), repo, now=1_002.5) == "skipped"
    assert board_refresh.handle(_event(), repo, now=1_003.1) == "built"
    assert board_refresh.handle({"hook_event_name": "PreToolUse"}, repo, now=2_000.0) == "ignored"
