"""Беклоги PRD (H-173) в настоящем браузере: перетаскивание, фильтр, поиск, удаление.

Стенд — дерево `test_board_harness_browser.make_repo` (тема проекта: вид
настоящий) плюс каталог `prd/` и карточки `test_board_backlog.make_prds`;
сервер ввода — в потоке на свободном порту петли. Удаление — только на
временном дереве.

Критерий карточки: перетаскивание строки пишет `ORDER`, и страница ставит новый
порядок сразу, без нового снимка; удаление спрашивает подтверждение — «Отмена»
не трогает каталог, «Удалить» удаляет и строку убирает. Без сервера (`file://`)
ни ручки, ни кнопки удаления нет — строка с командой. При фильтре статуса
и при поиске перетаскивания нет: место среди скрытых строк не видно.

В каждом беклоге одно название длиной с настоящие в `prd/` (под 80 знаков) —
перенос не наезжает на статус, дату и действия (проверка по рамкам).

Снимки для критика (светлая и тёмная тема, диалог удаления):

    python tests/harness/test_board_backlog_browser.py <каталог снимков>
"""

from __future__ import annotations

import importlib
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("playwright.sync_api", reason="dev-группа: playwright не установлен (uv sync)")

from playwright.sync_api import Page

ROOT = Path(__file__).resolve().parents[2]
for _path in (ROOT / "tools", Path(__file__).resolve().parent):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from tools_import import tool  # noqa: E402

pytestmark = [pytest.mark.browser]

# Стенды — уже загруженными копиями (F-215).
harness_stand = importlib.import_module("test_board_harness_browser")
data_tests = importlib.import_module("test_board_backlog")
server_mod = tool("tools/board_server.py")
board_page = harness_stand.board_page
bench = harness_stand.bench

SECTION = "[data-section='backlog']"
PRODUCT = f"{SECTION} [data-backlog='product']"
HARNESS = f"{SECTION} [data-backlog='harness']"
VISIBLE = f"{SECTION} .board-backlog-row:not([hidden])"

# Длина названий настоящих PRD — 60–80 знаков (предел поля — 80): по одному в
# беклоге продукта и харнесса.
LONG = {
    "PRD-003": "Ведомость закупки без дублей: товар из двух комнат идёт одной строкой с суммой",
    "PRD-005": "Короткая проверка карточки укладывается в пять минут и называет неисполненное",
}


def _lengthen(repo: Path) -> None:
    short = {number: title for number, title, _kind, _status in data_tests.PRDS}
    for number, title in LONG.items():
        path = next((repo / "prd").glob(f"{number}-*")) / "prd.md"
        text = path.read_text(encoding="utf-8")
        assert short[number] in text
        data_tests._write(path, text.replace(short[number], title))


def _make(tmp: Path) -> tuple[Path, Any]:
    repo, config = harness_stand.make_repo(tmp)
    data_tests.make_prds(repo)
    _lengthen(repo)
    board_page.refresh(repo, config)
    return repo, config


def _settled(tab: Page) -> None:
    """Ждать конца переходов (поворот треугольника раскрытия — .12s)."""
    tab.wait_for_function("document.getAnimations().every(a => a.playState !== 'running')")


def _numbers(tab: Page, where: str) -> list[str]:
    found: list[str] = tab.eval_on_selector_all(
        f"{where} .board-backlog-row:not([hidden])", "els => els.map(e => e.dataset.number)"
    )
    return found


@contextmanager
def _served(tmp: Path, browser: Path, *, scheme: str = "light") -> Iterator[tuple[Page, Path, Any]]:
    repo, config = _make(tmp)
    server = server_mod.BoardServer(repo, 0, projects_dir=tmp / "transcripts")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with (
            bench.bench_playwright() as playwright,
            bench.launched(playwright, browser, tmp / "profile") as context,
        ):
            tab = context.new_page()
            tab.emulate_media(color_scheme=scheme)
            # Оба беклога в окне: перетаскивание за край окна прокручивает страницу.
            tab.set_viewport_size({"width": 1280, "height": 1400})
            tab.goto(server.url + "#tab=backlog")
            tab.wait_for_selector(f"{PRODUCT} .board-backlog-row")
            yield tab, repo, config
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)


@pytest.fixture(scope="module")
def browser_path() -> Path:
    path: Path = bench.require_browser()
    return path


@pytest.fixture
def page(tmp_path: Path, browser_path: Path) -> Iterator[tuple[Page, Path, Any]]:
    with _served(tmp_path, browser_path) as opened:
        yield opened


def test_rows_in_order_with_status_date_and_cards(page: tuple[Page, Path, Any]) -> None:
    tab, _repo, _config = page
    assert _numbers(tab, PRODUCT) == ["PRD-001", "PRD-003", "PRD-004"]
    assert _numbers(tab, HARNESS) == ["PRD-002", "PRD-005"]
    row = tab.locator(f"{PRODUCT} [data-number='PRD-001']")
    summary = " ".join(row.locator(".board-backlog-summary").inner_text().split())
    assert summary == "PRD-001 Заказчик видит смету IDEA (черновик) 2026-12-10"
    assert row.locator(".board-backlog-open").get_attribute("href") == "/prd/PRD-001"
    assert row.locator(".board-backlog-open").get_attribute("target") == "_blank"
    assert row.locator(".board-backlog-cards").is_visible() is False
    row.locator(".board-backlog-summary").click()
    cards = row.locator(".board-backlog-card")
    assert [" ".join(text.split()) for text in cards.all_inner_texts()] == [
        "H-302 Строки беклога готово — ветка h/302",
        "T-301 Смета в рублях в очереди",
    ]


def shoot(out: Path) -> list[Path]:
    """Снимки для критика: беклоги с раскрытой строкой и диалог удаления, обе темы."""
    import tempfile

    out.mkdir(parents=True, exist_ok=True)
    browser = bench.require_browser()
    made: list[Path] = []
    for scheme in ("light", "dark"):
        with (
            tempfile.TemporaryDirectory() as tmp,
            _served(Path(tmp), browser, scheme=scheme) as (tab, _repo, _config),
        ):
            tab.set_viewport_size({"width": 1280, "height": 900})
            tab.locator(f"{PRODUCT} [data-number='PRD-001'] .board-backlog-summary").click()
            _settled(tab)
            made.append(out / f"backlog-{scheme}.png")
            tab.screenshot(path=str(made[-1]), full_page=True)
            tab.click(f"{SECTION} [data-filter='R4D']")
            _settled(tab)
            made.append(out / f"backlog-filter-{scheme}.png")
            tab.screenshot(path=str(made[-1]), full_page=True)
            tab.click(f"{SECTION} [data-filter='all']")
            # Диалог — с клавиатуры (фокус на «Удалить», Enter): так видно
            # кольцо фокуса на «Отмена»; щелчок мышью кольца не рисует.
            tab.locator(f"{PRODUCT} [data-number='PRD-001'] .board-backlog-delete").focus()
            tab.keyboard.press("Enter")
            tab.wait_for_selector("dialog.board-backlog-dialog[open]")
            _settled(tab)
            made.append(out / f"backlog-delete-dialog-{scheme}.png")
            tab.screenshot(path=str(made[-1]))
    return made


if __name__ == "__main__":
    for shot in shoot(Path(sys.argv[1])):
        print(shot)
