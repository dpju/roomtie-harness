"""Браузер в тестах и инструментах поднимается только стендом (H-122, F-196).

3 декабря 2026 владелец нашёл в Alt-Tab десятки записей страниц Roomtie, на
которые нельзя переключиться: headless Edge стенда создаёт скрытое окно
верхнего уровня, Edge передаёт его вкладки в Alt-Tab, а Проводник их не
убирает — `explorer.exe` за 4 часа набрал 1173 с процессора и 12 666
дескрипторов. Стенд теперь запускает драйвер Playwright и браузер на своём
рабочем столе Windows (`tests/browser/bench_desktop.py`). Это свойство одной
точки запуска — `browser_bench.bench_playwright`, `launched`, `plain_browser`;
тест, поднявший браузер мимо неё, снова вывел бы его на рабочий стол человека.

Здесь закреплено: ни один модуль `tests/` и `tools/`, кроме самого стенда, не
запускает браузер сам. Запуском считается (поиск по AST, нарушение называется
файлом и строкой):

* имя `sync_playwright` / `async_playwright` — импорт или обращение: драйвер,
  запущенный не `bench_playwright`, живёт на рабочем столе человека, и браузеры
  от него — тоже;
* вызов `<…>.chromium|firefox|webkit.launch|launch_persistent_context|
  launch_server|connect_over_cdp(…)` — браузер мимо `launched`.

Браузер без Playwright (`plain_browser`) поиск по `subprocess` не ловит: путь
браузера в команде — переменная, а не литерал. Такой запуск в дереве один, он
в стенде, и его невидимость держит `tests/browser/test_bench_off_human_desktop.py`.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = Path(__file__).parent / "bad_samples" / "browser" / "test_direct_launch.pysrc"

BENCH = frozenset({"tests/browser/browser_bench.py"})
"""Единственная точка запуска браузера: там `sync_playwright` и
`launch_persistent_context` — по делу."""

SCANNED = ("tests", "tools")
SKIPPED_PARTS = frozenset({"bad_samples", "__pycache__"})

DRIVERS = frozenset({"sync_playwright", "async_playwright"})
ENGINES = frozenset({"chromium", "firefox", "webkit"})
LAUNCHES = frozenset({"launch", "launch_persistent_context", "launch_server", "connect_over_cdp"})

DRIVER = "драйвер Playwright мимо стенда — `browser_bench.bench_playwright()`"
LAUNCH = "браузер мимо стенда — `browser_bench.launched(…)`"


@dataclass(frozen=True)
class Violation:
    path: str
    line: int
    reason: str

    def render(self) -> str:
        return f"{self.path}:{self.line}: {self.reason}"


def _names_driver(node: ast.AST) -> bool:
    """Импорт драйвера, его имя или атрибут модуля с этим именем."""
    if isinstance(node, ast.ImportFrom):
        return any(alias.name in DRIVERS for alias in node.names)
    if isinstance(node, ast.Name):
        return node.id in DRIVERS
    return isinstance(node, ast.Attribute) and node.attr in DRIVERS


def violations_in(source: str, rel: str) -> list[Violation]:
    """Запуски браузера мимо стенда в исходнике `rel` (путь от корня)."""
    found: list[Violation] = []
    for node in ast.walk(ast.parse(source, filename=rel)):
        if isinstance(node, (ast.ImportFrom, ast.Name, ast.Attribute)) and _names_driver(node):
            found.append(Violation(rel, node.lineno, DRIVER))
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in LAUNCHES
            and isinstance(node.func.value, ast.Attribute)
            and node.func.value.attr in ENGINES
        ):
            found.append(Violation(rel, node.lineno, LAUNCH))
    return sorted(found, key=lambda item: item.line)


def scan(root: Path) -> list[Violation]:
    """Все запуски браузера мимо стенда в `tests/` и `tools/` дерева `root`."""
    found: list[Violation] = []
    for top in SCANNED:
        for path in sorted((root / top).rglob("*.py")):
            rel = path.relative_to(root).as_posix()
            if rel in BENCH or SKIPPED_PARTS & set(path.parts):
                continue
            found += violations_in(path.read_text(encoding="utf-8"), rel)
    return found


def test_tree_launches_browsers_only_through_the_bench() -> None:
    found = scan(ROOT)
    assert not found, "браузер поднят мимо стенда (H-122, F-196):\n" + "\n".join(
        item.render() for item in found
    )
