"""Раздел «Роадмап харнесса» (H-120) в настоящем браузере: поиск и фильтр уроков.

Критерий карточки: поиск находит карточку по тексту критерия приёмки — а
критерий свёрнут, и «Готово» свёрнут, так что находка, не раскрытая разделом,
осталась бы невидимой. Фильтр «только уроки» и строка поиска переживают
перечитывание снимка и перезагрузку страницы (каркас H-114).

Дерево — временное: копия настроек и темы проекта (вид проверяется настоящий),
карточки — синтетические. Помощник `make_repo` берёт и скрипт снимков для
критика.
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

# Быстрый уровень, как у стенда каркаса: без браузера — пропуск с причиной.
pytestmark = [pytest.mark.browser]

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"


def _load(path: Path, name: str) -> Any:
    return load_file(path, name)


# Модули харнесса — `import_module` (уже загруженная копия, если есть), без
# второй копии в `sys.modules`: копия `board_page`/`harness_config` разводила
# подмены соседних тестов процесса.
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
board_page: Any = tool("tools/board_page.py")
harness_config: Any = tool("tools/harness_config.py")

sys.path.insert(0, str(ROOT / "tests" / "browser"))
bench = _load(ROOT / "tests" / "browser" / "browser_bench.py", "browser_bench")

MARKER = "маркер-критерия-h120"

DOD = (
    "| Что | Как проверяется | Ожидание |\n"
    "| --- | --- | --- |\n"
    f"| поиск | стенд браузера | находит по {MARKER} \\| и только |\n"
    "| `verify` | `python tasks.py verify` | зелёный |\n"
)


def _card(number: str, title: str, status: str, *, dod: str | None = None, extra: str = "") -> str:
    text = (
        f"# {number}. {title}\n\n**Статус:** {status}\n"
        f"**Источник:** находка F-0{number[2:]} — эпизод: работа потеряла время\n"
        "**Зависит от:** H-101, H-102\n\n## Контракт\n\nТекст.\n"
    )
    if dod is not None:
        text += f"\n## Критерий приёмки\n\n{dod}"
    return text + extra


LESSON_BODY = """
## Урок

**Когда:** ставишь порог времени тесту.
**Инструкция:** замерь три раза под нагрузкой и округли вверх до минуты.
**Доказательство:** F-094 — порог по одному замеру падал под нагрузкой.
"""

CARDS = {
    "H-201-active.md": _card(
        "H-201",
        "Раздел агентов на доске",
        "в работе — веха M-Harness2, волна 4",
        dod=DOD.replace(MARKER, "иерархии агентов"),
    ),
    "H-202-queued.md": _card(
        "H-202",
        "Реестр решений на доске",
        "в очереди — веха M-Harness2, волна 4 (исполняет /wave)",
        dod=DOD.replace(MARKER, "вопросу реестра"),
    ),
    "H-203-proposal.md": _card(
        "H-203",
        "Правило замера в CLAUDE.md",
        "предложение (ждёт решения человека)",
        dod=DOD.replace(MARKER, "строке правила"),
    ),
    "H-204-done.md": _card("H-204", "Поиск по критерию", "готово — ветка `h/204`", dod=DOD),
    "H-205-closed.md": _card(
        "H-205", "Отменённая проверка", "закрыта решением владельца — не исполняется"
    ),
    "H-206-lesson.md": _card(
        "H-206", "Замер ×3 перед порогом", "урок — на оценке", extra=LESSON_BODY
    ),
    "H-207-lesson.md": _card(
        "H-207", "Снятый урок про таймауты", "урок — снят: не помог 2026-11-30", extra=LESSON_BODY
    ),
}


def _record(verdicts: str, task: str) -> str:
    return (
        f"# Хендофф: итог {task}\n\n## Сделано в этой сессии\n\n* Задача: {task}.\n"
        "\n## Открытые решения владельца\n\nнет\n"
        "\n## Следующая задача по карте\n\nнет\n"
        f"\n## Оценки уроков\n\n{verdicts}\n"
        "\n## Технические заметки\n\nнет\n"
    )


RECORDS = {
    "2026-11-20-T-301.md": _record("- H-206: помогло — порог выдержал нагрузку", "T-301"),
    "2026-11-21-T-302.md": _record(
        "- H-206: помогло — второй замер подтвердил\n- H-207: навредило — сорвал волну", "T-302"
    ),
    "2026-11-22-T-303.md": _record("- H-206: не различить — порогов не было", "T-303"),
}


def make_repo(tmp: Path) -> tuple[Path, Any]:
    """Временное дерево с темой проекта и H-карточками всех групп."""
    repo = tmp / "repo"
    (repo / ".harness").mkdir(parents=True)
    shutil.copy(ROOT / ".harness" / "config.toml", repo / ".harness" / "config.toml")
    config = harness_config.load(repo)
    for rel in (config.board.theme_css, *config.board.theme_files):
        if rel:
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / rel, repo / rel)
    fonts = (ROOT / config.board.theme_files[0]).parent / "fonts"
    if fonts.is_dir():
        shutil.copytree(fonts, repo / Path(config.board.theme_files[0]).parent / "fonts")
    files = {
        config.docs.roadmap: "# Дорожная карта\n",
        "tools/check_handoff.py": (TOOLS / "check_handoff.py").read_text(encoding="utf-8"),
        ".claude/outbox/H-204.md": "# отчёт\n",
        **{f"{config.docs.tasks}/{name}": text for name, text in CARDS.items()},
        **{f"{config.docs.handoff}/{name}": text for name, text in RECORDS.items()},
    }
    for rel, text in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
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
        tab.goto(path.as_uri() + "#tab=harness")
        tab.wait_for_selector("[data-section='harness'] .board-card")
        yield tab, repo, config


VISIBLE = "[data-section='harness'] .board-card:not([hidden])"


def test_sections_and_marks(page: tuple[Page, Path, Any]) -> None:
    tab, _repo, _config = page
    groups = tab.eval_on_selector_all(
        "[data-section='harness'] [data-group]", "els => els.map(e => e.dataset.group)"
    )
    assert groups == ["queue", "proposal", "done"]
    first = tab.locator("[data-group='queue'] .board-card").first
    assert first.get_attribute("data-id") == "H-201"
    assert "в работе" in first.inner_text()
    assert "M-Harness2 · волна 4" in first.inner_text()
    assert (
        tab.locator("[data-group='done'] details.board-harness-done").evaluate("d => d.open")
        is False
    )
    # Карточка — общий компонент роадмапа продукта (H-119) в рамке сетки.
    assert "board-card-framed" in (first.get_attribute("class") or "")
    assert first.locator(".board-card-title", has_text="Раздел агентов на доске").count() == 1
    closed = tab.locator(".board-card[data-id='H-205']")
    assert closed.locator(".board-card-chip", has_text="закрыта решением владельца").count() == 1
