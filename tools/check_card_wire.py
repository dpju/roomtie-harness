"""Карточка «готово» с критерием на записанных ответах, а тесты артефакта — на предполагаемых.

Задача H-076, из находки F-179. Карточка T-170 требовала тестов адаптера
облачного финиша на записанных ответах; ключа не было (F-174), и тесты стояли
на ответе маршрута fal «по документации» — кадр в ответе на `POST`. Живой
маршрут шлюза — очередь: первый вызов каждой модели кончился бы отказом со
списанием цены кадра. Что ответы сочинены, было видно только из docstring
модуля тестов.

Происхождение ответа у двойника транспорта различают так (H-076, п. 1):
записанный ответ — файл в `tests/fixtures/<сервис>/` с датой снятия в имени или
в соседнем `README`; ответ, не снятый живым вызовом, — метка
`@pytest.mark.assumed_wire("причина")` у теста (`tests/conftest.py`).

Что проверяется:

* карточки `tasks/T-XXX-*.md` и `tasks/H-NNN-*.md`, **изменённые веткой** — тот
  же перечень, что у `tools/check_card_quotes.py` (`branch_cards`: `git diff`
  от `merge-base` с `main`). Момент действия — сдача карточки в ветке: её
  исполнитель и действует (H-070). `--all` — все карточки (разбор);
* из них — в статусе «готово» (строка `**Статус:**` начинается с этого слова,
  у T- и H-карточек одинаково — контракт H-076 называет статус);
* в разделе «Критерий приёмки» названы записанные ответы — «записанных
  ответах» в любом падеже и числе (`RECORDED_RE`: «записанные ответы»,
  «записанном ответе» — та же оговорка в карточках T-169, T-173). Фраза вне
  критерия (в «Заметках») не считается;
* модули тестов артефакта: пути в обратных кавычках строки `**Артефакт:**`
  (разбор `check_card_paths.artefact_text`). Путь `tests/…/*.py` — сам модуль
  тестов; путь модуля пакета (`adapters/finisher_cloud.py` — карточки пишут
  его от пакета, — или `src/interior/…`) — модули `tests/**/test_*.py`,
  которые импортируют его (`import interior.adapters.x`,
  `from interior.adapters.x import …`, `from interior.adapters import x`);
* в них — тесты с меткой `assumed_wire` у функции, класса или модуля
  (`pytestmark`).

Не прослеживаются: тест, получающий адаптер через помощник или фикстуру
другого модуля (`conftest.py`), и метка в `pytest.param(..., marks=…)` — так
меток в дереве нет; число меченых тестов во всём сборе печатает `verify`
строкой неполноты независимо от этой проверки.

Нарушение — **предупреждение** (`предупреждение:` в начале строки), код
возврата 0: так задано контрактом H-076. Действие — у исполнителя карточки
(`docs/RUNBOOK.md`, «Предупреждения verify»): снять ответ живым вызовом и
положить файлом в `tests/fixtures/<сервис>/` с датой снятия, сняв метку, либо
не сдавать карточку — статус «в работе» с причиной; критерий меняет только
автор карточки с владельцем.

Запуск: `python tools/check_card_wire.py [--root PATH] [--all]`. В `verify`
отдельного шага нет: предупреждения печатает шаг «цитаты карточек привязаны к
коду» (`tools/check_card_quotes.py` вызывает `check` этого модуля, как и
`check_card_data`, `check_card_paths`). Только stdlib.
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from dataclasses import dataclass
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

import check_card_paths  # noqa: E402
import check_card_quotes  # noqa: E402

MARK = "assumed_wire"
"""Имя метки — `ASSUMED_WIRE_MARK` в `tests/conftest.py` (сверяет тест; conftest
импортирует pytest, проверка — только stdlib)."""
DONE = "готово"
CRITERION = ("Критерий приёмки",)
RECORDED_RE = re.compile(r"записанн\w*\s+ответ", re.IGNORECASE)
"""«Записанных ответах», «записанные ответы», «записанном ответе»."""
PACKAGE = "interior"
PACKAGE_PREFIX = f"src/{PACKAGE}/"
TESTS = "tests"
SCOPE_ALL = "все карточки (--all)"


@dataclass(frozen=True)
class Notice:
    """Карточка «готово» на записанных ответах и меченые тесты её артефакта."""

    card: str
    tests: tuple[str, ...]

    def render(self) -> str:
        return (
            f"предупреждение: {self.card}: статус «{DONE}», критерий приёмки — на "
            f"записанных ответах, а тесты артефакта стоят на предполагаемых (метка {MARK}): "
            f"{', '.join(self.tests)} — снять ответ живым вызовом в tests/fixtures/<сервис>/ "
            f"с датой снятия и убрать метку либо вернуть карточку в работу (H-076, F-179)"
        )


def is_done(text: str) -> bool:
    status = check_card_quotes.card_status(text) or ""
    return status.lower().startswith(DONE)


def requires_recorded(text: str) -> bool:
    """В «Критерии приёмки» названы записанные ответы."""
    criterion = check_card_paths.section_text(text, CRITERION)
    return RECORDED_RE.search(" ".join(criterion.split())) is not None


def artefact_targets(text: str) -> tuple[list[str], list[str]]:
    """Из «Артефакта»: модули тестов (`tests/…/*.py`) и имена модулей пакета
    (`interior.adapters.x`) в порядке появления."""
    test_modules: list[str] = []
    modules: list[str] = []
    for match in check_card_paths.CODE_RE.finditer(check_card_paths.artefact_text(text)):
        token = match.group(1).strip()
        if not token.endswith(".py") or not check_card_paths.is_path(token, bare=False):
            continue
        if token.startswith(f"{TESTS}/"):
            if token not in test_modules:
                test_modules.append(token)
            continue
        relative = token.removeprefix(PACKAGE_PREFIX)
        if relative.split("/", 1)[0] in ("src", "tools", "docs", "fixtures", ".claude"):
            continue
        parts = relative.removesuffix(".py").split("/")
        if parts[-1] == "__init__":
            parts = parts[:-1]
        if parts and all(part.isidentifier() for part in parts):
            name = ".".join([PACKAGE, *parts])
            if name not in modules:
                modules.append(name)
    return test_modules, modules


def imports_any(tree: ast.Module, modules: list[str]) -> bool:
    """Модуль тестов импортирует один из `modules` (или подмодуль)."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if any(alias.name == m or alias.name.startswith(f"{m}.") for m in modules):
                    return True
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            if any(node.module == m or node.module.startswith(f"{m}.") for m in modules):
                return True
            for alias in node.names:
                if f"{node.module}.{alias.name}" in modules:
                    return True
    return False


def _marks(node: ast.AST) -> bool:
    """Выражение содержит `pytest.mark.assumed_wire` (`mark.assumed_wire`)."""
    return any(
        isinstance(sub, ast.Attribute)
        and sub.attr == MARK
        and isinstance(sub.value, ast.Attribute)
        and sub.value.attr == "mark"
        for sub in ast.walk(node)
    )


def _assigns_pytestmark(node: ast.stmt) -> bool:
    if isinstance(node, ast.Assign):
        targets = node.targets
    elif isinstance(node, ast.AnnAssign):
        targets = [node.target]
    else:
        return False
    return any(isinstance(target, ast.Name) and target.id == "pytestmark" for target in targets)


def _marked_in(body: list[ast.stmt], prefix: str, marked: bool) -> list[str]:
    found: list[str] = []
    for node in body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            if node.name.startswith("test") and (
                marked or any(_marks(decorator) for decorator in node.decorator_list)
            ):
                found.append(f"{prefix}{node.name}")
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            own = (
                marked
                or any(_marks(decorator) for decorator in node.decorator_list)
                or any(_assigns_pytestmark(stmt) and _marks(stmt) for stmt in node.body)
            )
            found += _marked_in(node.body, f"{prefix}{node.name}::", own)
    return found


def marked_tests(tree: ast.Module) -> list[str]:
    """Тесты модуля с меткой `assumed_wire` (имена `test_x`, `TestY::test_x`)."""
    module_marked = any(_assigns_pytestmark(node) and _marks(node) for node in tree.body)
    return _marked_in(tree.body, "", module_marked)


def _parse(path: Path) -> ast.Module | None:
    try:
        return ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, SyntaxError):
        return None


def artefact_marked_tests(root: Path, text: str) -> list[str]:
    """Меченые тесты в модулях тестов артефакта карточки: `путь::тест`."""
    test_modules, modules = artefact_targets(text)
    paths = [root / module for module in test_modules]
    if modules:
        tails = {module.rsplit(".", 1)[-1] for module in modules}
        for path in sorted((root / TESTS).rglob("test_*.py")):
            if path in paths:
                continue
            try:
                source = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            # Разбор всех модулей `tests/` дорог (замер H-068 — 8 с): без имени
            # модуля в тексте импорта быть не может.
            if not any(tail in source for tail in tails):
                continue
            tree = _parse(path)
            if tree is not None and imports_any(tree, modules):
                paths.append(path)
    found: list[str] = []
    for path in paths:
        tree = _parse(path) if path.is_file() else None
        if tree is None:
            continue
        relative = path.relative_to(root).as_posix()
        found += [f"{relative}::{name}" for name in marked_tests(tree)]
    return found


def check(root: Path = ROOT, only: frozenset[str] | None = None) -> list[Notice]:
    """Предупреждения по карточкам «готово» на записанных ответах. `only` —
    перечень карточек (`check_card_quotes.branch_cards`), `None` — все."""
    tasks = root / check_card_quotes.TASKS
    if not tasks.is_dir():
        return []
    notices: list[Notice] = []
    for path in sorted(tasks.glob("*.md")):
        if check_card_quotes.CARD_RE.match(path.name) is None:
            continue
        relative = path.relative_to(root).as_posix()
        if only is not None and relative not in only:
            continue
        text = path.read_text(encoding="utf-8")
        if not is_done(text) or not requires_recorded(text):
            continue
        tests = artefact_marked_tests(root, text)
        if tests:
            notices.append(Notice(relative, tuple(tests)))
    return notices


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root", type=Path, default=ROOT, help="корень дерева (по умолчанию — своё)"
    )
    parser.add_argument(
        "--all", action="store_true", help="все карточки, а не только изменённые веткой (разбор)"
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if args.all:
        only, note = None, SCOPE_ALL
    else:
        scope = check_card_quotes.branch_cards(root)
        only, note = scope.cards, scope.note
    print(note)
    for notice in check(root, only):
        print(notice.render())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
