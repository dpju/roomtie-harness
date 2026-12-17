"""Раздел доски «Решения и вопросы» (H-118) на синтетическом реестре.

Две части. Данные раздела (`tools/board_sections/decisions.py`) — на
временном git-дереве: настройки, карточки `tasks/`, записи `Q-NNN` всех видов
и статусов, коммит реализации одной карточки; проверяются поля строки,
порядок открытых (блокирующие карточку → новые, свежие первыми →
застоявшиеся, старшие первыми), метки «старше N дн.», «новое», «к
подтверждению», реализация со статусом и «ответ есть, реализации нет», записи
с ошибкой формата — строкой, а не пропуском.

Страница — в браузере стенда `tests/browser/browser_bench.py` (`file://`):
фильтр «открытые» по умолчанию, фильтр «Новые» со счётчиком, поиск находит
запись по ответу владельца — все слова, без регистра и «ё/е», — совпадение
подсвечено в каждом видимом поле строки (F-216), фильтр с поиском переживают
перечитывание снимка и перезагрузку страницы.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


# Модули `tools/` — обычным импортом: загрузка под настоящим именем подменила
# бы запись `sys.modules`, которую уже держат другие модули тестов (F-210).
harness_config: Any = tool("tools/harness_config.py")
board_data: Any = tool("tools/board_data.py")
board_page: Any = tool("tools/board_page.py")

check_handoff = tool("tools/check_handoff.py")


def _section() -> Any:
    """Модуль раздела — при первом тесте, а не при сборе: обход F-210 до H-129,
    когда модули тестов, собранные позже, подменяли `harness_config` в
    `sys.modules`. Копия модуля теперь одна (`tools_import.tool`)."""
    return tool("tools/board_sections/decisions.py")


TODAY = date.today()
REGISTRY = "docs/decisions"
XSS = '<img src=x onerror="window.__pwned = 1">'


def _git(root: Path, *args: str) -> None:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(
        {
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
        }
    )
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, env=env, timeout=60)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _record(
    root: Path,
    number: str,
    title: str,
    *,
    kind: str = "вопрос",
    status: str = "открыт",
    asked: date = TODAY,
    blocks: str = "ничего",
    default: str = "нет — ждём",
    source: str = "синтетика теста",
    answer: str = "нет",
    implementation: str = "нет",
    essence: str | None = None,
    skip: tuple[str, ...] = (),
) -> None:
    fields = {
        "Вид": kind,
        "Статус": status,
        "Задан": f"{asked.isoformat()}, H-118",
        "Блокирует": blocks,
        "Умолчание": default,
        "Источник": source,
        "Ответ владельца": answer,
        "Реализация": implementation,
    }
    lines = [f"# {number}. {title}", ""]
    lines += [f"**{name}:** {value}" for name, value in fields.items() if name not in skip]
    lines += ["", "## Суть", "", essence or f"{title}. Подробности записи {number}.", ""]
    slug = number.lower().replace("-", "")
    _write(root / REGISTRY / f"{number}-rec-{slug}.md", "\n".join(lines))


def make_tree(root: Path) -> Path:
    """Дерево с реестром всех видов и статусов; T-201 сдана коммитом реализации."""
    shutil.copytree(ROOT / ".harness", root / ".harness")
    _write(
        root / "tools" / "commit_re.py",
        f"import re\nCOMMIT_TASK_RE = re.compile({check_handoff.COMMIT_TASK_RE.pattern!r})\n",
    )
    config = (root / ".harness" / "config.toml").read_text(encoding="utf-8")
    config = config.replace(
        "tools/check_handoff.py:COMMIT_TASK_RE", "tools/commit_re.py:COMMIT_TASK_RE"
    )
    _write(root / ".harness" / "config.toml", config)
    # Тема — настоящая (файлы дизайн-системы и шрифты): по этим страницам
    # снимаются кадры для критика.
    settings = harness_config.load(root)
    for rel in settings.board.theme_files:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, root / rel)
    fonts = (ROOT / settings.board.theme_files[0]).parent / "fonts"
    if fonts.is_dir():
        shutil.copytree(fonts, (root / settings.board.theme_files[0]).parent / "fonts")
    cards = {
        "T-201": "в очереди",
        "H-202": "в работе",
        "T-203": "в очереди",
        "H-204": "в очереди",
    }
    for number, status in cards.items():
        source = "реестр Q-003" if number == "H-204" else "эпизод"
        _write(
            root / "tasks" / f"{number}-card.md",
            f"# {number}. Карточка\n\n**Статус:** {status}\n**Источник:** {source}\n",
        )
    _write(root / REGISTRY / "README.md", "# Реестр\n")
    _record(
        root,
        "Q-001",
        "Ось времени диаграммы",
        asked=TODAY - timedelta(days=10),
        blocks="H-202",
        essence="Ось времени диаграммы. Варианты: недели — дёшево; дни — дорого.",
    )
    _record(
        root,
        "Q-002",
        "Порог зазора у столика",
        kind="допущение",
        default="принят зазор 5 см до ответа",
    )
    _record(
        root,
        "Q-003",
        "Цвет фишки статуса",
        status="отвечен (2026-11-30)",
        asked=TODAY - timedelta(days=20),
        answer="«зелёная ёлочка для сданных» (2026-11-30)",
        implementation="T-201",
    )
    _record(
        root,
        "Q-004",
        "Порядок вкладок доски",
        status="отвечен (2026-12-01)",
        asked=TODAY - timedelta(days=5),
        answer="«агенты левее решений» (2026-12-01)",
        implementation="H-202",
    )
    _record(
        root,
        "Q-005",
        "Шрифт заголовков",
        status="отвечен (2026-12-02)",
        asked=TODAY - timedelta(days=4),
        answer="«как в приложении» (2026-12-02)",
    )
    _record(
        root,
        "Q-006",
        "Старая ветка",
        status="снят — ветка слита",
        asked=TODAY - timedelta(days=30),
    )
    _record(
        root,
        "Q-007",
        "Сломанная запись",
        status="непонятно",
        implementation="T-999",
        asked=TODAY - timedelta(days=1),
        skip=("Источник",),
        essence=f"Текст с разметкой {XSS}.",
    )
    _record(
        root,
        "Q-008",
        "Порог в коде",
        status="отвечен (2026-11-20)",
        asked=TODAY - timedelta(days=40),
        answer="«оставить» (2026-11-20)",
        implementation="не требуется — порог уже в коде",
    )
    # Открытые без блокировки — для порядка групп: новая на границе
    # `stale_days` (7 дн. — ещё новая) и две застоявшиеся.
    _record(root, "Q-009", "Подпись оси", asked=TODAY - timedelta(days=7))
    _record(root, "Q-010", "Отступ панели", asked=TODAY - timedelta(days=12))
    _record(root, "Q-011", "Толщина линии", asked=TODAY - timedelta(days=30))
    _write(root / REGISTRY / "notes.txt", "черновик\n")
    _write(root / ".gitignore", ".claude/\n")
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "core.autocrlf", "false")
    _git(root, "config", "commit.gpgsign", "false")
    _git(root, "config", "core.hooksPath", ".no-hooks")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    _write(root / "src.txt", "реализация\n")
    _git(root, "add", "src.txt")
    _git(root, "commit", "-q", "-m", "feat(T-201): фишка статуса зелёная")
    return root


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    return make_tree(tmp_path / "repo")


def _built(root: Path) -> dict[str, Any]:
    result: dict[str, Any] = _section().build(root, harness_config.load(root), TODAY)
    return result


def _by_number(result: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["number"]: item for item in result["data"]["records"]}


# --- данные раздела ----------------------------------------------------------------


def test_row_has_every_field_of_the_contract(tree: Path) -> None:
    rows = _by_number(_built(tree))
    first = rows["Q-001"]
    for key in (
        "number",
        "kind",
        "status",
        "state",
        "age_days",
        "phrase",
        "essence",
        "answer",
        "cards",
        "blocks",
        "stale",
        "fresh",
        "to_confirm",
        "awaiting",
    ):
        assert key in first, key
    assert first["kind"] == "вопрос"
    assert first["state"] == "open"
    assert first["age_days"] == 10
    assert first["phrase"] == "Ось времени диаграммы"
    assert "дни — дорого" in first["essence"]
    assert first["answer"] is None
    assert first["blocks"] == ["H-202"]
    assert rows["Q-003"]["answer"] == "«зелёная ёлочка для сданных» (2026-11-30)"
    assert rows["Q-003"]["answered_on"] == "2026-11-30"


OPEN_ORDER = ["Q-001", "Q-002", "Q-009", "Q-011", "Q-010"]
"""Блокирующая (10 дн.), новые от свежей (0 и 7 дн.), застоявшиеся от старшей
(30 и 12 дн.). До вердикта critic 4.12.2026 новые шли по убыванию возраста
вместе со всеми и на реестре после H-113 оказывались ниже 319 застоявшихся."""


def test_open_records_are_on_top_blocking_then_fresh_then_rest(tree: Path) -> None:
    result = _built(tree)
    order = [item["number"] for item in result["data"]["records"]]
    states = [item["state"] for item in result["data"]["records"]]
    assert order[: len(OPEN_ORDER)] == OPEN_ORDER
    assert all(state != "open" for state in states[len(OPEN_ORDER) :])
    assert result["data"]["count"] == len(OPEN_ORDER)  # число на вкладке — открытые


def test_stale_fresh_and_to_confirm_marks(tree: Path) -> None:
    rows = _by_number(_built(tree))
    assert rows["Q-001"]["stale"] is True  # 10 дн. > stale_days = 7
    assert rows["Q-001"]["fresh"] is False
    assert rows["Q-002"]["stale"] is False
    assert rows["Q-002"]["fresh"] is True
    assert rows["Q-002"]["to_confirm"] is True  # открытое допущение
    assert rows["Q-001"]["to_confirm"] is False
    assert rows["Q-008"]["stale"] is False  # закрытая не застаивается
    assert rows["Q-007"]["fresh"] is False  # «новое» — только у открытой


def test_implementation_has_state_and_link(tree: Path) -> None:
    rows = _by_number(_built(tree))
    cards = {card["id"]: card for card in rows["Q-003"]["cards"]}
    assert cards["T-201"]["state"] == _section().DELIVERED
    assert cards["T-201"]["commit"].endswith("feat(T-201): фишка статуса зелёная")
    assert cards["T-201"]["link"] == "../../tasks/T-201-card.md"
    assert cards["T-201"]["via"] == "field"
    assert cards["H-204"]["via"] == "source"  # «Источник» карточки называет Q-003
    assert cards["H-204"]["state"] == _section().NOT_STARTED
    assert rows["Q-004"]["cards"][0]["state"] == _section().ACTIVE
    assert rows["Q-007"]["cards"][0]["state"] == _section().MISSING
    assert rows["Q-008"]["not_needed"] == "порог уже в коде"
    assert rows["Q-008"]["cards"] == []


def test_format_errors_are_rows_not_silence(tree: Path) -> None:
    result = _built(tree)
    rows = _by_number(result)
    broken = rows["Q-007"]
    assert broken["state"] == "unknown"
    assert any("Источник" in problem for problem in broken["problems"])
    assert any("T-999" in problem for problem in broken["problems"])
    assert [item["file"] for item in result["data"]["broken"]] == ["notes.txt"]
    text = " ".join(result["incomplete"])
    assert "записей с ошибкой формата: 1" in text
    assert "не разобраны в запись: 1" in text


def test_section_is_discovered_in_snapshot(tree: Path) -> None:
    snapshot = board_data.build(tree, harness_config.load(tree))
    found = [item for item in snapshot["sections"] if item["name"] == "decisions"]
    assert len(found) == 1
    assert found[0]["error"] is None
    assert found[0]["title"] == "Решения и вопросы"
    assert found[0]["data"]["count"] == len(OPEN_ORDER)


# --- страница в браузере -------------------------------------------------------------


@pytest.fixture(scope="module")
def browser_path() -> Path:
    pytest.importorskip("playwright.sync_api", reason="dev-группа: playwright не установлен")
    sys.path.insert(0, str(ROOT / "tests" / "browser"))
    bench: Any = importlib.import_module("browser_bench")
    path: Path = bench.require_browser()
    return path


@pytest.fixture
def page(tmp_path: Path, browser_path: Path) -> Iterator[tuple[Any, Path, Any]]:
    bench: Any = importlib.import_module("browser_bench")

    repo = make_tree(tmp_path / "repo")
    config = harness_config.load(repo)
    path = board_page.refresh(repo, config)
    with (
        bench.bench_playwright() as playwright,
        bench.launched(playwright, browser_path, tmp_path / "profile") as context,
    ):
        tab = context.new_page()
        tab.goto(path.as_uri())
        tab.click("[data-tab='decisions']")
        tab.wait_for_selector("[data-section='decisions'] .board-dec")
        yield tab, repo, config


ROWS = "[data-section='decisions'] .board-dec[data-number]"
VISIBLE = ROWS + ":not([hidden])"


UNMARKED = """words => {
  const norm = t => t.toLowerCase().replace(/ё/g, 'е');
  const out = [];
  let hits = 0;
  const rows = "[data-section='decisions'] .board-dec[data-number]:not([hidden])";
  document.querySelectorAll(rows).forEach(row => {
    hits += 1;
    const walker = document.createTreeWalker(row, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) {
      const parent = node.parentElement;
      if (parent.closest('.board-dec-mark') || parent.closest('[hidden]')) continue;
      const details = parent.closest('details');
      if (details && !details.open && !parent.closest('summary')) continue;
      const text = norm(node.textContent);
      words.forEach(w => {
        if (!text.includes(w)) return;
        out.push(row.dataset.number + ': «' + w + '» в «' + node.textContent + '»');
      });
    }
  });
  return {hits: hits, unmarked: out};
}"""
"""Видимые вхождения слов поиска вне подсветки: текст в свёрнутом «подробнее» не
виден и не считается, раскрытый — считается."""

SEARCHED_FIELDS = {
    "порог": "первая фраза и «не требуется — порог уже в коде»",
    "t-201": "номер карточки реализации",
    "h-202": "«блокирует H-202» и карточка реализации",
    "q-003": "номер записи",
    "допущение": "вид",
    "отвечен": "статус",
    "работе": "состояние карточки «в работе»",
    "слита": "пояснение статуса «снят — ветка слита»",
}
