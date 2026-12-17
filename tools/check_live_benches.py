"""Живой замер пишет итог по ходу — иначе ошибка (модули замеров ветки).

Задача H-080, находка F-181. Этап 2 живого замера чистового кадра T-170
(52 платных вызова) писал итог в файл одним куском в конце; внешний предел
прогона оборвал его, и на диск не попало ничего — итог восстанавливали повтором
по хранилищу кадров и доплачивали живыми вызовами. Итог, записанный после
каждой единицы работы (кадр, эскиз), переживает обрыв любой причины: предел,
сбой сети, закрытую консоль.

Что проверяется:

* **модули замеров**: `tests/**/*_live.py`, где есть строка — имя переменной
  заказа `INTERIOR_…_BENCH` (`ORDER_RE`, та же форма, что у отказа
  `tasks.py test`; сверяет тест). Живые тесты Blender без заказа — не замеры;
* **тесты замера**: функции `test_*` модуля, из которых достижима проверка
  заказа — сам тест, вызванные им функции, фикстуры по имени параметра и
  помощники, импортированные из соседних модулей `tests/`. Офлайн-тест в модуле
  замера заказа не ждёт и денег не тратит;
* **нарушение**: тест замера пишет итог (`write_text`, `json.dump`, вызов
  `save…`/`write…`, кроме `write_bytes`, в достижимом коде), в достижимом коде
  есть цикл, и ни один такой цикл итога не пишет — ни сам, ни через функцию,
  которая пишет. Это и есть форма F-181: единицы в цикле, запись после цикла;
* **исключение**: строка `# итог в конце: <причина>` в теле теста или над ним
  (среди декораторов, строкой выше `def`) — цикл без платных единиц (разметка
  на синтетике, сборка листа), причина непустая.

Проверка эвристическая: что вызов в цикле — платная единица, по исходнику не
узнать. Поэтому ошибка — только у модулей, **которые пишет ветка** (`git diff`
от `merge-base` с `main` до рабочего дерева плюс неотслеживаемые; тот же
перечень, что у `tools/check_card_quotes.py`): действие есть у автора замера
(H-070) — итог по ходу или пометка с причиной. Сданные модули на `main` не
красят чужую ветку; `--all` — все модули замеров (разбор).

Запуск: `python tools/check_live_benches.py [--root PATH] [--all]` (шаг `verify`
«живые замеры пишут итог по ходу»). Только stdlib.
"""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

STEP_TITLE = "живые замеры пишут итог по ходу"
"""Имя шага `verify` в `tasks.py:HARNESS` (сверяет тест)."""

ORDER_RE = re.compile(r"INTERIOR_[A-Z0-9_]*_BENCH")
"""Имя переменной заказа замера — то же, что `tasks.BENCH_ORDER_RE`."""

LIVE_SUFFIX = "_live.py"
TESTS = "tests"

SUMMARY_CALLS = frozenset({"write_text", "dump"})
SAVE_CALL_RE = re.compile(r"_?(?:save|write)(?:_[a-z0-9_]+)?")
NOT_SUMMARY = frozenset({"write_bytes"})
"""Запись итога: `Path.write_text(…)`, `json.dump(…, файл)` и вызов с именем
`save…`/`write…` — помощник модуля (`_save`, `write`) или прикладного слоя
(`save_outcome`), чьё тело проверке не видно. `write_bytes` — кадры и фото, не
итог: скачанное фото в цикле итог по ходу не делает."""

EXEMPT_MARK = "# итог в конце:"
EXEMPT_RE = re.compile(r"#\s*итог в конце:\s*\S")

BASE_BRANCH = "main"

SCOPE_ALL = "все модули живых замеров (--all)"
SCOPE_BRANCH = "модулей живых тестов, изменённых веткой от merge-base {base} с {branch}: {count}"
SCOPE_ON_BASE = "дерево на {branch}: модулей ветки нет — живые замеры не проверялись"
SCOPE_NO_BASE = (
    "merge-base с {branch} не найден ({reason}): модули ветки неизвестны — не проверялись"
)

VIOLATION = (
    "{where}: тест замера {test} пишет итог только после цикла — при обрыве на "
    "диске не останется ничего (F-181); писать итог после каждой единицы работы "
    "(кадр, эскиз) или пометить «{mark} <причина>», если в цикле нет платных единиц"
)
SUMMARY = "живых замеров без итога по ходу: {count} (H-080)"
QUIET = "живые замеры: каждый тест замера с циклом пишет итог по ходу"

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)
LOOPS = (ast.For, ast.AsyncFor, ast.While)


@dataclass(frozen=True)
class Violation:
    """Тест замера без итога по ходу: место (`путь:строка def`) и имя теста."""

    where: str
    test: str

    def render(self) -> str:
        return VIOLATION.format(where=self.where, test=self.test, mark=EXEMPT_MARK)


@dataclass(frozen=True)
class Scope:
    """Какие модули проверяются: относительные пути, `None` — все."""

    modules: frozenset[str] | None
    note: str


def is_live_path(path: str) -> bool:
    """`tests/…/test_x_live.py` — путь от корня дерева с прямыми косыми."""
    return path.startswith(f"{TESTS}/") and path.endswith(LIVE_SUFFIX)


def own_nodes(statements: Iterable[ast.AST]) -> Iterator[ast.AST]:
    """Узлы операторов без вложенных функций и классов: у них свой разбор."""
    stack = list(statements)
    while stack:
        node = stack.pop()
        yield node
        stack.extend(child for child in ast.iter_child_nodes(node) if not isinstance(child, SCOPES))


def is_summary_call(name: str) -> bool:
    """Вызов, который сам по имени — запись итога."""
    if name in NOT_SUMMARY:
        return False
    return name in SUMMARY_CALLS or SAVE_CALL_RE.fullmatch(name) is not None


def call_name(node: ast.Call) -> str | None:
    """Имя вызова: `f(…)` → `f`, `obj.f(…)` → `f`."""
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


Key = tuple[Path, str]
"""Функция: файл модуля и имя (одноимённые определения модуля — одна запись)."""


@dataclass
class Namespace:
    """Функции модуля, импортированные из соседних модулей имена и имена
    констант модуля, равных имени переменной заказа."""

    path: Path
    tree: ast.Module
    functions: dict[str, list[ast.FunctionDef | ast.AsyncFunctionDef]] = field(default_factory=dict)
    imports: dict[str, tuple[Path, str]] = field(default_factory=dict)
    order_names: set[str] = field(default_factory=set)
    order_literals: bool = False


class Index:
    """Разбор модулей замеров и их соседей по требованию."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._spaces: dict[Path, Namespace | None] = {}

    def space(self, path: Path) -> Namespace | None:
        path = path.resolve()
        if path not in self._spaces:
            self._spaces[path] = self._parse(path)
        return self._spaces[path]

    def _parse(self, path: Path) -> Namespace | None:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (OSError, SyntaxError, UnicodeDecodeError):
            return None
        space = Namespace(path, tree)
        for node in ast.walk(tree):
            if isinstance(node, FUNCTIONS):
                space.functions.setdefault(node.name, []).append(node)
            elif isinstance(node, ast.expr) and _is_order(node):
                space.order_literals = True
        for node in tree.body:
            if isinstance(node, ast.Assign) and _is_order(node.value):
                space.order_names.update(t.id for t in node.targets if isinstance(t, ast.Name))
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                if _is_order(node.value) and isinstance(node.target, ast.Name):
                    space.order_names.add(node.target.id)
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                target = self._module_file(path, node.module)
                if target is not None:
                    for alias in node.names:
                        space.imports[alias.asname or alias.name] = (target, alias.name)
        return space

    def _module_file(self, near: Path, module: str) -> Path | None:
        """Соседний модуль `tests/`: `test_x_live` — рядом или выше до `tests/`;
        `tests.a.b` — от корня дерева."""
        relative = Path(*module.split(".")).with_suffix(".py")
        tests = (self.root / TESTS).resolve()
        folders = [near.parent, *near.parent.parents]
        within = [folder for folder in folders if folder == tests or tests in folder.parents]
        for candidate in [*(folder / relative for folder in within), self.root / relative]:
            resolved = candidate.resolve()
            if resolved.is_file() and tests in resolved.parents:
                return resolved
        return None

    def resolve(self, space: Namespace, name: str) -> list[Key]:
        """Определения имени в пространстве модуля: своя функция или импорт."""
        if name in space.functions:
            return [(space.path, name)]
        if name in space.imports:
            target, original = space.imports[name]
            other = self.space(target)
            if other is not None and original in other.functions:
                return [(other.path, original)]
        return []

    def definitions(self, key: Key) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
        space = self.space(key[0])
        return [] if space is None else space.functions.get(key[1], [])


def _is_order(value: ast.expr) -> bool:
    return (
        isinstance(value, ast.Constant)
        and isinstance(value.value, str)
        and ORDER_RE.fullmatch(value.value) is not None
    )


def _callees(index: Index, key: Key, node: ast.FunctionDef | ast.AsyncFunctionDef) -> set[Key]:
    """Функции, достижимые из тела: вызовы и фикстуры по имени параметра."""
    space = index.space(key[0])
    if space is None:
        return set()
    found: set[Key] = set()
    for inner in own_nodes(node.body):
        if isinstance(inner, ast.Call) and (name := call_name(inner)) is not None:
            found.update(index.resolve(space, name))
    # Замыкания (`def write(): …` внутри теста) — часть тела теста.
    for inner in ast.walk(node):
        if isinstance(inner, FUNCTIONS) and inner is not node:
            found.update(index.resolve(space, inner.name))
    for argument in [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]:
        found.update(index.resolve(space, argument.arg))
    return found


def _reach(index: Index, start: Key) -> set[Key]:
    seen: set[Key] = set()
    todo = [start]
    while todo:
        key = todo.pop()
        if key in seen:
            continue
        seen.add(key)
        for node in index.definitions(key):
            todo.extend(_callees(index, key, node) - seen)
    return seen


def _checks_order(index: Index, key: Key) -> bool:
    space = index.space(key[0])
    if space is None:
        return False
    for node in index.definitions(key):
        for inner in own_nodes(node.body):
            if isinstance(inner, ast.Name) and inner.id in space.order_names:
                return True
            if isinstance(inner, ast.expr) and _is_order(inner):
                return True
    return False


def _writes_directly(
    statements: Iterable[ast.AST], index: Index, space: Namespace, writers: set[Key]
) -> bool:
    for inner in own_nodes(statements):
        if not isinstance(inner, ast.Call) or (name := call_name(inner)) is None:
            continue
        if is_summary_call(name) or any(k in writers for k in index.resolve(space, name)):
            return True
    return False


def _writers(index: Index, keys: set[Key]) -> set[Key]:
    """Функции из `keys`, которые пишут итог сами или через другую из них."""
    writers: set[Key] = set()
    changed = True
    while changed:
        changed = False
        for key in keys - writers:
            space = index.space(key[0])
            if space is None:
                continue
            if any(_writes_directly(n.body, index, space, writers) for n in index.definitions(key)):
                writers.add(key)
                changed = True
    return writers


def _exempt(lines: list[str], node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    first = min([node.lineno, *(d.lineno for d in node.decorator_list)]) - 1
    last = node.end_lineno or node.lineno
    return any(EXEMPT_RE.search(line) for line in lines[max(first - 1, 0) : last])


def check_module(index: Index, path: Path, rel: str) -> list[Violation]:
    space = index.space(path)
    if space is None or not space.order_literals:
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    found: list[Violation] = []
    for name, nodes in space.functions.items():
        if not name.startswith("test_"):
            continue
        for node in nodes:
            if node.col_offset != 0:
                continue
            key = (space.path, name)
            reach = _reach(index, key)
            if not any(_checks_order(index, k) for k in reach):
                continue
            writers = _writers(index, reach)
            if key not in writers:
                continue
            loops: list[tuple[Namespace, ast.For | ast.AsyncFor | ast.While]] = []
            for k in reach:
                owner = index.space(k[0])
                if owner is None:
                    continue
                for definition in index.definitions(k):
                    loops.extend(
                        (owner, n) for n in own_nodes(definition.body) if isinstance(n, LOOPS)
                    )
            if not loops:
                continue
            if any(_writes_directly(loop.body, index, owner, writers) for owner, loop in loops):
                continue
            if _exempt(lines, node):
                continue
            found.append(Violation(f"{rel}:{node.lineno}", name))
    return found


def check(root: Path, modules: Iterable[str]) -> list[Violation]:
    """Нарушения в модулях `modules` (пути от `root`); не модули замеров —
    пропускаются."""
    index = Index(root)
    found: list[Violation] = []
    for rel in sorted(set(modules)):
        path = root / rel
        if is_live_path(rel) and path.is_file():
            found.extend(check_module(index, path, rel))
    return found


def _git_lines(root: Path, *args: str) -> list[str]:
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise OSError(result.stderr.strip() or f"git {' '.join(args)}: код {result.returncode}")
    separator = "\0" if "-z" in args else "\n"
    return [line for line in result.stdout.split(separator) if line.strip()]


def branch_modules(root: Path, base_branch: str = BASE_BRANCH) -> Scope:
    """Модули живых тестов, изменённые веткой (как `branch_cards` проверки
    цитат). Дерево на `base_branch`, нет git или `merge-base` — пусто и причина."""
    try:
        branch = _git_lines(root, "rev-parse", "--abbrev-ref", "HEAD")
        if branch == [base_branch]:
            return Scope(frozenset(), SCOPE_ON_BASE.format(branch=base_branch))
        (base,) = _git_lines(root, "merge-base", "HEAD", base_branch)
        diff = _git_lines(root, "diff", "--name-only", "--no-renames", "-z", base)
        untracked = _git_lines(root, "ls-files", "--others", "--exclude-standard", "-z")
    except (OSError, ValueError) as exc:
        reason = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        return Scope(frozenset(), SCOPE_NO_BASE.format(branch=base_branch, reason=reason))
    modules = frozenset(p for p in {*diff, *untracked} if is_live_path(p) and (root / p).is_file())
    note = SCOPE_BRANCH.format(base=base[:7], branch=base_branch, count=len(modules))
    return Scope(modules, note)


def all_modules(root: Path) -> Scope:
    found = frozenset(
        path.relative_to(root).as_posix() for path in (root / TESTS).rglob(f"*{LIVE_SUFFIX}")
    )
    return Scope(found, SCOPE_ALL)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument(
        "--root", type=Path, default=ROOT, help="корень дерева (по умолчанию — своё)"
    )
    parser.add_argument(
        "--all", action="store_true", help="все модули живых замеров, а не только изменённые веткой"
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    scope = all_modules(root) if args.all else branch_modules(root)
    print(scope.note)
    found = check(root, scope.modules or ())
    for violation in found:
        print(violation.render())
    if found:
        print("\n" + SUMMARY.format(count=len(found)))
        return 1
    print(QUIET)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
