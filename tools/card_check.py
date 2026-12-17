"""Проверка карточки — уровень программиста без `verify` (H-156, решение Р13).

`python tasks.py check-card <карточка>`: карточка — путь `tasks/T-NNN-*.md`,
`tasks/H-NNN-*.md` или номер (`T-NNN`, `H-NNN`).

Почему не `verify`. Каждый `verify` раздаёт тесты по всем логическим
процессорам машины (`tasks.PYTEST_WORKERS`), четыре одновременных делят те же
ядра; в волнах 2.0 исполнители ждали блокировку машины (`MACHINE_LOCK`, H-050).
В Харнессе 3.0 ([проект](../docs/harness3/architecture.md), «Уровни проверки»)
короткий `verify` — у тимлида, один на шаг декомпозиции, полный — у
тестировщика; программист проверяет только свою карточку:

* **тесты**: модули тестов, которые изменены веткой или ссылаются на изменённый
  модуль (`module_tests`), и тесты, названные в карточке путём
  `tests/…/test_*.py` или именем модуля (`named_tests`, критерий приёмки,
  «Артефакт»). Изменения — от `merge-base` с веткой PRD (`p/PRD-NNN`,
  `PRD_BRANCHES`), без неё — с `main`, вместе с незакоммиченным
  (`tasks.changed_paths`);
* **pytest** не больше чем в `CARD_CHECK_WORKERS` процессах, с пределами на
  тест и на прогон из `tasks.py`; `ruff` (линтер и формат) и `mypy` — на
  изменённых файлах `.py`.

Блокировку машины проверка не берёт и места короткого `verify` не занимает:
команды идут через `tasks.run_limited` (предел времени и снятие дерева
процессов), а не через `tasks.run_step`, который берёт блокировку у любого
шага pytest с `-n`.

Итог — одна строка: `OK_LINE` либо `FAIL_LINE` с перечнем упавшего. Пустой
выбор тестов — ошибка с подсказкой назвать тесты в карточке (Н3), а не тихий
успех. Засчёта готовности нет: запись проверенной вершины не пишется,
готовность карточки принимает тимлид, строки `verify` в отчёте программиста не
требуется (Р13).

Коды выхода: 0 — зелёная, 1 — красная или пустой выбор, 2 — карточка не найдена
или нет git.
"""

from __future__ import annotations

import argparse
import fnmatch
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable
from pathlib import Path, PurePosixPath
from typing import NamedTuple

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(ROOT))

import tasks as runner  # noqa: E402

CARD_CHECK_WORKERS = 2
"""Сколько процессов pytest у проверки карточки, не больше (Р13, «Уровни
проверки»: до 2 процессов). Станет настройкой `card_check_workers` раздела
`[harness3]` в `.harness/config.toml` с H-155; до её слияния — эта константа."""

PRD_BRANCHES: tuple[str, ...] = ("p/PRD-*",)
"""Ветки PRD (Харнесс 3.0): от них программист ответвляет ветку карточки."""

MAIN_BRANCH = runner.LEVEL_BASE_BRANCH

CARD_RE = re.compile(r"^[TH]-\d{3,}-.+\.md$")
CARD_ID_RE = re.compile(r"^[TH]-\d{3,}$")
TEST_PATH_RE = re.compile(r"(?<![\w./-])(tests/(?:[\w.-]+/)*test_\w*\.py)(?:::[\w\[\]-]+)*")
"""Тест, названный в карточке путём: `tests/…/test_x.py` с узлом `::test_y` или без."""
TEST_NAME_RE = re.compile(r"(?<![\w./-])(test_\w+\.py)\b")
"""Тест, названный только именем модуля: ищется под `tests/`."""
TEST_MODULE_GLOB = "test_*.py"
TESTS_DIR = "tests"
MYPY_SCOPE: tuple[str, ...] = ("src/", "tools/", "tests/")
ROOT_CONFTEST = "tests/conftest.py"
"""Фикстуры корня `tests/`: модуль тестов импортирует их неявно, и `mypy` одного
модуля без `conftest` падает на неизвестных именах (F-270, H-188)."""
"""Где действует `mypy` (`[tool.mypy] files` в `pyproject.toml`): `tasks.py` и
прочее вне этих каталогов строгую типизацию не проходит и здесь тоже."""

OK_LINE = "проверка карточки: OK (тестов {tests}, файлов {files})"
FAIL_LINE = "проверка карточки: ПРОВАЛ — {failed}"
EMPTY_LINE = (
    "проверка карточки: тесты не выбраны — изменения ветки от {base} не задевают"
    " ни одного модуля тестов, и карточка тестов не называет. Назовите тесты в"
    " карточке (критерий приёмки, «Артефакт»): путь tests/…/test_*.py"
)
NOT_COUNTED_NOTE = (
    "засчёта готовности нет: готовность карточки принимает тимлид, verify — у тимлида (Р13)"
)
MISSING_NAMED = "в карточке назван тест, которого нет в дереве: {name}"
NO_TESTS_COLLECTED = "pytest: тесты не собраны"
PYTEST_EXIT_NO_TESTS = 5

Runner = Callable[[list[str], Path], int]
"""Исполнитель команды шага: аргументы, корень дерева → код выхода."""


class Selection(NamedTuple):
    """Выбор проверки карточки."""

    base: str
    """От чего считались изменения: ветка PRD или `main`."""
    changed: tuple[str, ...]
    """Изменённые пути ветки (существующие)."""
    tests: tuple[str, ...]
    """Модули или узлы тестов для pytest, без повторов, по порядку."""
    missing: tuple[str, ...]
    """Названные в карточке тесты, которых в дереве нет."""


# --- карточка и база изменений ---------------------------------------------------------


def find_card(root: Path, name: str) -> Path:
    """Путь карточки по аргументу: путь к файлу `tasks/[TH]-NNN-*.md` или номер.
    Не найдена, не карточка или номер неоднозначен — `ValueError`."""
    if CARD_ID_RE.match(name):
        found = sorted((root / "tasks").glob(f"{name}-*.md"))
        if len(found) != 1:
            raise ValueError(f"карточка {name}: в tasks/ найдено {len(found)}, нужна одна")
        return found[0]
    path = Path(name)
    if not path.is_absolute():
        path = root / path
    if not path.is_file():
        raise ValueError(f"карточки нет: {name}")
    if not CARD_RE.match(path.name) or path.parent.resolve() != (root / "tasks").resolve():
        raise ValueError(f"{name}: не карточка tasks/T-NNN-*.md или tasks/H-NNN-*.md")
    return path


def _matches(name: str, patterns: Iterable[str]) -> bool:
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)


def change_base(root: Path) -> tuple[str, str]:
    """`(имя базы, точка ответвления)`: ближайшая ветка PRD, от которой
    ответвлена ветка карточки, иначе `main`.

    Ветка PRD засчитывается, если общий предок с ней — потомок общего предка с
    `main` (ответвились от PRD, а не от `main` до неё); из нескольких —
    самый новый предок. Сама ветка PRD считается от `main`. Нет git или
    `main` — `OSError`."""
    (branch,) = runner._git_lines(root, "rev-parse", "--abbrev-ref", "HEAD")
    (main_fork,) = runner._git_lines(root, "merge-base", "HEAD", MAIN_BRANCH)
    if _matches(branch, PRD_BRANCHES):
        return MAIN_BRANCH, main_fork
    names = runner._git_lines(root, "for-each-ref", "--format=%(refname:short)", "refs/heads/")
    found: list[tuple[str, str]] = []
    for name in names:
        if name == branch or not _matches(name, PRD_BRANCHES):
            continue
        try:
            (fork,) = runner._git_lines(root, "merge-base", "HEAD", name)
        except (OSError, ValueError):
            continue  # нет общего предка — не база этой ветки
        if runner._is_ancestor(root, main_fork, fork):
            found.append((name, fork))
    newest = [
        (name, fork)
        for name, fork in found
        if all(runner._is_ancestor(root, other, fork) for _, other in found)
    ]
    return newest[0] if newest else (MAIN_BRANCH, main_fork)


# --- выбор тестов ----------------------------------------------------------------------


def is_test_module(path: str) -> bool:
    return bool(runner.TEST_MODULE_RE.match(path))


def test_modules(root: Path) -> list[str]:
    """Модули тестов дерева, пути от корня, по порядку."""
    tests = root / TESTS_DIR
    if not tests.is_dir():
        return []
    return sorted(path.relative_to(root).as_posix() for path in tests.rglob(TEST_MODULE_GLOB))


def named_tests(root: Path, text: str) -> tuple[list[str], list[str]]:
    """Тесты, названные в тексте карточки: `(найденные, ненайденные)`.

    Путь `tests/…/test_x.py` (с узлом `::test_y` — узлом) берётся, если модуль
    есть в дереве; имя `test_x.py` без пути — все модули с этим именем под
    `tests/`."""
    found: list[str] = []
    missing: list[str] = []
    paths: set[str] = set()
    for match in TEST_PATH_RE.finditer(text):
        module = match.group(1)
        paths.add(module)
        target = found if (root / module).is_file() else missing
        target.append(match.group(0))
    modules = test_modules(root)
    for match in TEST_NAME_RE.finditer(text):
        name = match.group(1)
        if any(PurePosixPath(path).name == name for path in paths):
            continue
        same = [path for path in modules if PurePosixPath(path).name == name]
        if same:
            found.extend(same)
        else:
            missing.append(name)
    return found, missing


def reference_patterns(path: str) -> list[re.Pattern[str]]:
    """Как тест называет изменённый модуль `path` (путь от корня).

    Путь литералом (`tools/x.py`, `tasks.py` — так тесты харнесса берут модули
    `tools/` и раннер, H-129) и, у модулей пакетов, имя импорта:
    `interior.a.b` и `from interior.a import b`; у `__init__.py` — имя пакета
    без подмодулей."""
    patterns = [re.compile(r"(?<![\w./-])" + re.escape(path) + r"(?!\w)")]
    pure = PurePosixPath(path)
    parts = list(pure.with_suffix("").parts)
    if parts and parts[0] == "src":
        parts = parts[1:]
    elif not parts or parts[0] != TESTS_DIR:
        return patterns  # tools/, корень: модули не пакетов, импорт по имени не однозначен
    if parts[-1] == "__init__":
        package = ".".join(parts[:-1])
        if package:
            patterns.append(re.compile(r"(?<![\w.])" + re.escape(package) + r"(?![\w.])"))
        return patterns
    dotted = ".".join(parts)
    patterns.append(re.compile(r"(?<![\w.])" + re.escape(dotted) + r"(?!\w)"))
    if len(parts) > 1:
        package = re.escape(".".join(parts[:-1]))
        name = re.escape(parts[-1])
        patterns.append(
            re.compile(
                rf"from\s+{package}\s+import\s+(?:\([^)]*\b{name}\b[^)]*\)|[^\n]*\b{name}\b)"
            )
        )
    return patterns


def module_tests(root: Path, changed: Iterable[str]) -> list[str]:
    """Модули тестов изменённых модулей: изменённые модули тестов и модули тестов,
    ссылающиеся на изменённый модуль `.py` (`reference_patterns`)."""
    changed = list(changed)
    selected = [path for path in changed if is_test_module(path)]
    sources = [path for path in changed if path.endswith(".py") and not is_test_module(path)]
    if not sources:
        return selected
    patterns = [pattern for path in sources for pattern in reference_patterns(path)]
    for module in test_modules(root):
        if module in selected:
            continue
        text = (root / module).read_text(encoding="utf-8", errors="replace")
        if any(pattern.search(text) for pattern in patterns):
            selected.append(module)
    return selected


def select(root: Path, card: Path, base: tuple[str, str] | None = None) -> Selection:
    """Выбор проверки карточки: база изменений, изменённые пути, тесты."""
    name, fork = change_base(root) if base is None else base
    changed = [path for path in runner.changed_paths(root, fork) if (root / path).exists()]
    tests = module_tests(root, changed)
    found, missing = named_tests(root, card.read_text(encoding="utf-8"))
    ordered = list(dict.fromkeys([*tests, *found]))
    # Узел `tests/x.py::test_y` лишний, если модуль выбран целиком.
    modules = {test for test in ordered if "::" not in test}
    ordered = [test for test in ordered if "::" not in test or test.split("::")[0] not in modules]
    return Selection(name, tuple(changed), tuple(ordered), tuple(missing))


# --- команды ---------------------------------------------------------------------------


def pytest_command(tests: list[str], junit: Path, workers: int = CARD_CHECK_WORKERS) -> list[str]:
    """pytest выбранных тестов: процессов `min(workers, число тестов)`, раздача
    `loadgroup` (модули с общим состоянием — одному воркеру), упавший воркер не
    заменяется, пределы на тест — как у `verify`; итог по тестам — в `junit`."""
    count = max(1, min(workers, len(tests)))
    return [
        sys.executable,
        "-m",
        "pytest",
        "-n",
        str(count),
        "--dist",
        "loadgroup",
        f"--max-worker-restart={runner.WORKER_RESTARTS}",
        *runner.TIMEOUT,
        f"--junit-xml={junit}",
        *tests,
    ]


def python_files(changed: Iterable[str]) -> list[str]:
    return [path for path in changed if path.endswith(".py")]


def lint_commands(files: list[str]) -> list[tuple[str, list[str]]]:
    """`ruff` и `mypy` на изменённых файлах `.py`; `mypy` — только в его области
    (`MYPY_SCOPE`). Исключения `ruff` из `pyproject.toml` соблюдаются
    (`--force-exclude`): явно названный файл иначе проверился бы."""
    if not files:
        return []
    ruff = [sys.executable, "-m", "ruff"]
    steps = [
        ("ruff lint", [*ruff, "check", "--force-exclude", *files]),
        ("ruff format --check", [*ruff, "format", "--check", "--force-exclude", *files]),
    ]
    typed = [path for path in files if path.startswith(MYPY_SCOPE)]
    if any(is_test_module(path) for path in typed) and ROOT_CONFTEST not in typed:
        typed.append(ROOT_CONFTEST)
    if typed:
        steps.append(("mypy", [sys.executable, "-m", "mypy", *typed]))
    return steps


def failed_tests(junit: Path) -> tuple[int, list[str]]:
    """Число исполненных тестов и упавшие (`класс::тест`) из отчёта JUnit."""
    if not junit.is_file():
        return 0, []
    tree = ET.parse(junit)
    total = 0
    failed: list[str] = []
    for case in tree.iter("testcase"):
        total += 1
        if case.find("failure") is not None or case.find("error") is not None:
            failed.append(f"{case.get('classname', '')}::{case.get('name', '')}")
    return total, failed


def child_env() -> dict[str, str]:
    """Окружение команд: признак вложенного прогона (`tasks.OUTER_RUN_VAR`) с pid
    этого процесса — тесты харнесса, запускающие `tasks.py` в подложных деревьях,
    иначе ждали бы блокировку машины за чужим `verify`; так же ставит его
    выборочный прогон раннера."""
    return {**os.environ, runner.OUTER_RUN_VAR: str(os.getpid())}


def run_limited(cmd: list[str], root: Path) -> int:
    """Команда с пределом прогона `verify`, без блокировки машины (H-050 её не
    касается: это не шаг `tasks.run_step`)."""
    result = runner.run_limited(cmd, runner.PYTEST_RUN_TIMEOUT_SECONDS, cwd=root, env=child_env())
    if result.expired:
        limit = runner.limit_text(runner.PYTEST_RUN_TIMEOUT_SECONDS)
        print(runner.TIME_LIMIT_EXPIRED.format(limit=limit), flush=True)
    return result.code


def check(root: Path, card: Path, *, run: Runner = run_limited) -> int:
    """Проверка карточки целиком: выбор, pytest, ruff, mypy, итоговая строка."""
    selection = select(root, card)
    print(f"карточка: {card.relative_to(root).as_posix()}; изменения от {selection.base}")
    for name in selection.missing:
        print(MISSING_NAMED.format(name=name))
    if not selection.tests:
        print(EMPTY_LINE.format(base=selection.base))
        return 1
    files = python_files(selection.changed)
    failed: list[str] = []
    with tempfile.TemporaryDirectory(prefix="interior-card-check-") as tmp:
        junit = Path(tmp) / "junit.xml"
        print(f"\n=== pytest, тестов выбрано: {len(selection.tests)} ===", flush=True)
        code = run(pytest_command(list(selection.tests), junit), root)
        total, broken = failed_tests(junit)
    if code == PYTEST_EXIT_NO_TESTS:
        failed.append(NO_TESTS_COLLECTED)
    elif code != 0:
        failed.append("pytest" + (": упали " + ", ".join(broken) if broken else ""))
    for title, cmd in lint_commands(files):
        print(f"\n=== {title} ===", flush=True)
        if run(cmd, root) != 0:
            failed.append(title)
    print(NOT_COUNTED_NOTE)
    if failed:
        print(FAIL_LINE.format(failed="; ".join(failed)))
        return 1
    print(OK_LINE.format(tests=total, files=len(files)))
    return 0


def main(argv: list[str] | None = None, *, root: Path = ROOT, run: Runner = run_limited) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        prog="python tasks.py check-card", description=__doc__.splitlines()[0]
    )
    parser.add_argument("card", help="tasks/T-NNN-*.md, tasks/H-NNN-*.md или номер T-NNN/H-NNN")
    args = parser.parse_args(argv)
    try:
        card = find_card(root, args.card)
    except ValueError as exc:
        print(f"проверка карточки: {exc}")
        return 2
    try:
        return check(root, card, run=run)
    except OSError as exc:
        print(f"проверка карточки: изменения ветки не определены — {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
