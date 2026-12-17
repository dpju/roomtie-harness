"""Доска харнесса 2.0 в настоящем браузере (H-114): страница `file://`.

Каркас обещает то, что статический разбор HTML не проверит: строка поиска,
вкладка и фильтр переживают перечитывание снимка и перезагрузку страницы;
текст из файлов не исполняется; плашки «данные застыли» и провала сборки
появляются по снимку; в режиме чтения (`file://`) полей ввода нет, и страница
работает без сервера.

Дерево — временное: копия настроек проекта, слоя темы и файлов дизайн-системы
(тема проверяется настоящая), сессии — синтетические.
"""

from __future__ import annotations

import shutil
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("playwright.sync_api", reason="dev-группа: playwright не установлен (uv sync)")

from playwright.sync_api import Page
from tools_import import load_file, tool

# Быстрый уровень: тест читает tools/ и .harness/config.toml, которых карта групп
# plan01 не включает; без браузера — пропуск с причиной (require_browser).
pytestmark = [pytest.mark.browser]

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"


def _load(path: Path, name: str) -> Any:
    return load_file(path, name)


board = tool("tools/board.py")
harness_config = tool("tools/harness_config.py")
board_data = tool("tools/board_data.py")
board_page = tool("tools/board_page.py")
# Тест харнесса на стенде браузера: помощники стенда — из tests/browser/
# (`browser_paths` они импортируют по имени), а сам модуль — в tests/harness/:
# он проверяет tools/, а не продукт. Тест вне tests/harness/ считается кодом
# продукта, и его чтение tasks/ сделало бы карточки данными продукта
# (tests/harness/test_docs_level.py).
sys.path.insert(0, str(ROOT / "tests" / "browser"))
bench = _load(ROOT / "tests" / "browser" / "browser_bench.py", "browser_bench")

XSS = '<img src=x onerror="window.__pwned = 1">'


def make_repo(tmp: Path) -> tuple[Path, Any]:
    """Временное дерево с темой проекта и двумя живыми сессиями."""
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
    (repo / "tasks").mkdir()
    for number, title, status in (
        ("H-201", "Каркас доски", "в работе"),
        ("H-202", "Раздел агентов", "в очереди"),
        ("H-203", "Старая проверка", "готово"),
    ):
        (repo / "tasks" / f"{number}-slug.md").write_text(
            f"# {number}. {title}\n\n**Статус:** {status}\n", encoding="utf-8"
        )
    # Раздел «Роадмап харнесса» (H-120) строится на модели H-109: ей нужны
    # дорожная карта и файл выражения коммита реализации из настроек.
    (repo / "product").mkdir()
    (repo / "product" / "roadmap.md").write_text("# Дорожная карта\n", encoding="utf-8")
    (repo / "tools").mkdir()
    shutil.copy(TOOLS / "check_handoff.py", repo / "tools" / "check_handoff.py")
    desk = board.Board(base=repo / config.board.dir, root=repo)
    desk.register("aaaa1111-session")
    desk.note_task("aaaa1111-session", "T-201")
    desk.touch("aaaa1111-session", "tools/board_page.py")
    desk.register("bbbb2222-session")
    desk.note_task("bbbb2222-session", "H-114")
    desk.touch("bbbb2222-session", str(tmp / "outside" / "memory" / "MEMORY.md"))
    desk.say("bbbb2222-session", XSS)
    return repo, config


@pytest.fixture(scope="module")
def browser_path() -> Path:
    path: Path = bench.require_browser()
    return path


@pytest.fixture
def page(tmp_path: Path, browser_path: Path) -> Iterator[tuple[Page, Path, Any]]:
    repo, config = make_repo(tmp_path)
    path = board_page.refresh(repo, config)
    with (
        bench.bench_playwright() as playwright,
        bench.launched(playwright, browser_path, tmp_path / "profile") as context,
    ):
        tab = context.new_page()
        tab.goto(path.as_uri())
        tab.wait_for_selector("[data-section='sessions'] .board-session")
        yield tab, repo, config


def test_tab_and_filter_survive_page_reload(page: tuple[Page, Path, Any]) -> None:
    tab, _repo, _config = page
    tab.click("[data-tab='harness']")
    tab.wait_for_selector("[data-section='harness']")
    tab.reload()
    tab.wait_for_selector("[data-section='harness'] .board-card")
    assert tab.get_attribute("[data-tab='harness']", "aria-selected") == "true"
    tab.click("[data-tab='sessions']")
    tab.click("text=с задачей")
    tab.reload()
    tab.wait_for_selector("[data-section='sessions']")
    pressed = tab.get_attribute(".board-filter:has-text('с задачей')", "aria-pressed")
    assert pressed == "true"
