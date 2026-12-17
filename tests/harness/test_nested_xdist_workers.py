"""Вложенный pytest в тестах не берёт `-n auto` (H-048, F-116).

4 ноября 2026 слияние волны 6 M-UI откатено: живой тест гибели воркера H-045
поднимал вложенный xdist с флагами `verify`, а там `-n auto`. Внутри внешнего
прогона `-n auto` на двадцати логических ядрах это двадцать внешних воркеров и
ещё двадцать вложенных интерпретаторов; подъём вложенных под такой нагрузкой
шёл 9–80 с, и тест стоял дольше своего предела 60 с. Число вложенных воркеров,
растущее с числом ядер, делает время теста свойством машины, а не теста.

Здесь закреплено: ни один тест в `tests/` не запускает вложенный pytest с
`-n auto` — ни явным флагом, ни флагами шага `verify` без своего `-n` поверх.
Поиск — по AST исходников, поэтому нарушение называется файлом и строкой.

Что считается запуском pytest (признак «запускается»):

* список-литерал с подряд идущими `"-m", "pytest"` — интерпретатор с модулем
  pytest (`[sys.executable, "-m", "pytest", …]`), так тесты дерева и поднимают
  вложенный прогон;
* список-литерал, начинающийся с `"pytest"`, первым аргументом вызова
  `subprocess.run/Popen/call/check_call/check_output`;
* вызов `nested_pytest(…)` из `test_crashed_worker_is_named.py` — его аргументы
  дописываются после флагов и перекрывают их.

Список `["pytest", "-n", "auto"]` вне вызова `subprocess` — данные: так
`tests/harness/test_time_limits.py` проверяет, что `Limited` остаётся списком,
и ничего не запускает. Строки исходников внутри строковых литералов (тесты,
которые тест пишет во временный каталог) не разбираются: вложенный pytest
внутри них — уровнем глубже, и запускает его уже не дерево.

Запуск самого раннера (H-049, F-117): `[интерпретатор, <путь к tasks.py>,
"test"|"verify"|*args, …]` поднимает шаг pytest копии с `-n PYTEST_WORKERS`,
то есть `-n auto` — флаги приходят из `tasks.py`, а не из списка в тесте. Путь к
раннеру — строка, деление пути, `str(…)`/`os.fspath(…)`/`Path(…)` или имя,
которому путь присвоен. Модуль с таким запуском обязан класть копию через
`copy_runner` (`tests/runner_copy.py`, `PYTEST_WORKERS = NESTED_WORKERS`) и не
копировать `tasks.py` через `shutil.copy*`. 4 ноября 2026 в полном `verify`
воркер вложенного прогона `test_coverage_file_per_run.py` («created: 20/20
workers») дважды из семи умер при старте с `access violation`.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

import pytest

import runner_copy

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"

VERIFY_FLAGS_SOURCES = frozenset({"verify_run_flags", "PARALLEL", "GROUPS"})
"""Имена, через которые тест берёт флаги шага `verify` (а там `-n auto`,
`tasks.PYTEST_WORKERS`): функция `verify_run_flags` живых тестов H-045, список
`tasks.PARALLEL` и группы шагов `tasks.GROUPS`. Развёрнутые (`*…`) в команду
запуска без собственного `-n` после них, они дают вложенный `-n auto`."""

WORKERS_FLAGS = ("-n", "--numprocesses")
SUBPROCESS_LAUNCHERS = frozenset({"run", "Popen", "call", "check_call", "check_output"})

AUTO = "вложенный pytest с `-n auto`"
VERIFY_AUTO = "вложенный pytest с флагами `verify` (`-n auto`) без своего `-n` после них"
NESTED_AUTO = "`nested_pytest` с `-n auto` в аргументах"


@dataclass(frozen=True)
class Violation:
    path: Path
    line: int
    reason: str

    def render(self, root: Path) -> str:
        return f"{self.path.relative_to(root).as_posix()}:{self.line}: {self.reason}"


def _const(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _names(node: ast.AST) -> set[str]:
    found: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            found.add(sub.id)
        elif isinstance(sub, ast.Attribute):
            found.add(sub.attr)
    return found


def _auto_workers(items: list[ast.expr]) -> bool:
    """Среди аргументов — `-n auto` в любом из написаний pytest-xdist."""
    values = [_const(item) for item in items]
    for index, value in enumerate(values):
        if value is None:
            continue
        if value in WORKERS_FLAGS and index + 1 < len(values) and values[index + 1] == "auto":
            return True
        if value in ("-nauto", "-n=auto", "--numprocesses=auto"):
            return True
    return False


def _verify_flags_without_own_workers(items: list[ast.expr]) -> bool:
    """Флаги `verify` развёрнуты в команду, а своего `-n` после них нет."""
    spliced = [
        index
        for index, item in enumerate(items)
        if isinstance(item, ast.Starred) and _names(item.value) & VERIFY_FLAGS_SOURCES
    ]
    if not spliced:
        return False
    after = items[spliced[-1] + 1 :]
    return not any(
        (value := _const(item)) is not None
        and (value in WORKERS_FLAGS or value.startswith(("-n", "--numprocesses=")))
        for item in after
    )


def _launches_module_pytest(node: ast.List) -> bool:
    values = [_const(item) for item in node.elts]
    return any(a == "-m" and b == "pytest" for a, b in pairwise(values))


def _subprocess_pytest_lists(tree: ast.AST) -> set[int]:
    """`id` списков `["pytest", …]`, переданных первым аргументом в `subprocess.*`."""
    found: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        func = node.func
        if not (
            isinstance(func, ast.Attribute)
            and func.attr in SUBPROCESS_LAUNCHERS
            and isinstance(func.value, ast.Name)
            and func.value.id == "subprocess"
        ):
            continue
        first = node.args[0]
        if isinstance(first, ast.List) and first.elts and _const(first.elts[0]) == "pytest":
            found.add(id(first))
    return found


def nested_auto_workers(root: Path) -> list[Violation]:
    """Запуски вложенного pytest с `-n auto` в модулях `root/tests`."""
    violations: list[Violation] = []
    for path in sorted((root / "tests").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        launched_by_subprocess = _subprocess_pytest_lists(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.List) and (
                _launches_module_pytest(node) or id(node) in launched_by_subprocess
            ):
                if _auto_workers(node.elts):
                    violations.append(Violation(path, node.lineno, AUTO))
                elif _verify_flags_without_own_workers(node.elts):
                    violations.append(Violation(path, node.lineno, VERIFY_AUTO))
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "nested_pytest"
                and _auto_workers(node.args)
            ):
                violations.append(Violation(path, node.lineno, NESTED_AUTO))
    return violations


# --- запуск раннера: `tasks.py test|verify` в подложном дереве (H-049, F-117) -------

RUNNER = "tasks.py"
RUNNER_PYTEST_COMMANDS = frozenset({"test", "verify"})
"""Команды раннера с шагом pytest под `PARALLEL` (`-n tasks.PYTEST_WORKERS`)."""

RUNNER_COPY_HELPER = "copy_runner"
"""Помощник `tests/runner_copy.py`: кладёт в подложное дерево копию `tasks.py`
с `PYTEST_WORKERS = NESTED_WORKERS`."""

COPY_FUNCTIONS = frozenset({"copy", "copy2", "copyfile"})

RUNNER_EXEMPT: dict[str, str] = {}
"""Модули, где копия `tasks.py` неизменна по замыслу теста (тест проверяет сам
раннер с `-n auto`): путь от корня дерева → причина. Пусто — таких тестов нет;
запись без причины не принимается (`test_runner_exemptions_have_reasons`)."""

RUNNER_AUTO = (
    f"`tasks.py test|verify` подпроцессом без копии раннера через `{RUNNER_COPY_HELPER}` "
    "— вложенный шаг pytest берёт `-n auto`"
)
RUNNER_RAW_COPY = (
    f"копия `tasks.py` без подмены числа воркеров (нужен `{RUNNER_COPY_HELPER}`) "
    "в модуле, который запускает раннер"
)


PATH_WRAPPERS = frozenset({"str", "fspath", "Path"})


def _mentions_runner(node: ast.AST, aliases: set[str]) -> bool:
    """Выражение — путь к `tasks.py`: строка (`"tasks.py"`, `"x/tasks.py"`), деление
    пути (`tree / "tasks.py"`), обёртка `str(…)`/`os.fspath(…)`/`Path(…)` или имя,
    которому такой путь присвоен (`TASKS`). Модуль раннера, загруженный в
    переменную (`tasks = _load(…, "tasks.py")`), — не путь."""
    value = _const(node)
    if value is not None:
        return value.replace("\\", "/").split("/")[-1] == RUNNER
    if isinstance(node, ast.Name):
        return node.id in aliases
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return _mentions_runner(node.right, aliases)
    if isinstance(node, ast.Call) and len(node.args) == 1:
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
        return name in PATH_WRAPPERS and _mentions_runner(node.args[0], aliases)
    return False


def test_no_test_of_the_tree_runs_a_nested_pytest_with_auto_workers() -> None:
    found = [violation.render(ROOT) for violation in nested_auto_workers(ROOT)]
    assert found == [], (
        "вложенный xdist с `-n auto` поднимает по воркеру на ядро поверх внешних "
        "воркеров verify, и время теста растёт с числом ядер (F-116); "
        "фиксированное число — `NESTED_WORKERS` из tests/runner_copy.py:\n" + "\n".join(found)
    )


# --- подложные деревья: проверка ловит то, что должна, и только это ----------------


def _tree(tmp_path: Path, source: str) -> Path:
    module = tmp_path / "tests" / "harness" / "test_sample.py"
    module.parent.mkdir(parents=True)
    module.write_text(source, encoding="utf-8")
    return module


def _found(tmp_path: Path) -> list[str]:
    return [violation.render(tmp_path) for violation in nested_auto_workers(tmp_path)]


@pytest.mark.parametrize(
    "launch",
    ['[sys.executable, "-m", "pytest", "-n", "auto", "test_x.py"]'],
)
def test_explicit_auto_workers_in_a_launch_are_named_with_file_and_line(
    tmp_path: Path, launch: str
) -> None:
    _tree(tmp_path, f"import subprocess, sys\n\n\ndef test_x():\n    subprocess.run({launch})\n")
    assert _found(tmp_path) == ["tests/harness/test_sample.py:5: вложенный pytest с `-n auto`"]


def test_verify_flags_without_own_workers_are_named(tmp_path: Path) -> None:
    # Код до H-048: `nested_pytest` разворачивал флаги `verify` и `-n` поверх не
    # ставил — вложенный прогон брал `-n auto` шага (F-116).
    _tree(
        tmp_path,
        "def nested_pytest(*args):\n"
        "    return [\n"
        '        sys.executable, "-m", "pytest",\n'
        "        *verify_run_flags(),\n"
        "        *args,\n"
        "    ]\n",
    )
    assert _found(tmp_path) == [
        "tests/harness/test_sample.py:2: вложенный pytest с флагами `verify` (`-n auto`) "
        "без своего `-n` после них"
    ]


# --- подложные деревья: запуск раннера (H-049, F-117) ------------------------------

_COPY_THEN_RUN = (
    "import shutil, subprocess, sys\n"
    "\n"
    "def test_x(tree):\n"
    '    shutil.copy(ROOT / "tasks.py", tree / "tasks.py")\n'
    "    subprocess.run({launch}, cwd=tree)\n"
)


# --- помощник `copy_runner`: подменяется одна строка копии ------------------------


def test_runner_copy_fails_instead_of_keeping_auto_workers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Строку переименовали или раздвоили — копия с `-n auto` не кладётся молча.
    runner = tmp_path / "tasks.py"
    runner.write_text('WORKERS = "auto"\n', encoding="utf-8")
    monkeypatch.setattr(runner_copy, "RUNNER", runner)
    with pytest.raises(AssertionError, match="ожидалась одна"):
        runner_copy.copy_runner(tmp_path / "tree")
