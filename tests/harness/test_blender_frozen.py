"""Тесты Blender вне `verify` (H-068; ADR-0048 п. 6 — Blender заморожен).

Живые тесты Blender стоили времени каждого `verify` и требовали бинарника, а
тесты очереди долгоживущего процесса падали на Windows через раз (F-167).
Закреплено:

* тест с маркером `blender` не исполняется ни на одном уровне `verify` — ни по
  затронутому, ни `--full` — **даже с заданным `INTERIOR_BLENDER_BIN`** (в
  окружении и в `.env`): проверяется настоящим `tests/conftest.py` в подложном
  дереве с поддельным бинарником, шагом pytest, который строит сам
  `tasks.verify_steps`; число снятых под xdist приходит контроллеру через
  `workeroutput`, раннер читает строку итога pytest (H-206);
* `python tasks.py test --blender` исполняет только их и берёт путь к Blender
  и из `.env`;
* итог `verify` называет исключение: «не исполнялись: тесты Blender
  (заморожен, ADR-0048)»;
* тест, читающий `INTERIOR_BLENDER_BIN`, без маркера находит проверка
  (`blender_scan` здесь же) — по всем модулям `tests/` и на плохом
  образце `bad_samples/blender/`; тесты кода рендера без Blender маркера не
  несут и остаются в `verify`;
* узел, названный провалом в записи F-167 («Найдено»), в `verify` не
  отбирается, даже если его модуль в целом остаётся (H-135, F-224): исключение
  нестабильного теста — по узлу, а не по модулю.
"""

from __future__ import annotations

import ast
import os
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from tools_import import load_file, tool

import conftest as plugin  # настоящий tests/conftest.py: маркер blender (H-206)

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"
CONFTEST_PATH = ROOT / "tests" / "conftest.py"
ADAPTER = ROOT / "src" / "interior" / "adapters" / "renderer_blender.py"
SAMPLE = Path(__file__).parent / "bad_samples" / "blender" / "test_live_without_mark.pysrc"


def _load(name: str, path: Path) -> Any:
    return load_file(path, name)


tasks = _load("tasks_blender_frozen", ROOT / "tasks.py")


def _adapter_env_name() -> str:
    """Литерал `ENV_BLENDER_BIN` адаптера — по тексту, без импорта продукта."""
    for node in ast.parse(ADAPTER.read_text(encoding="utf-8")).body:
        targets = node.targets if isinstance(node, ast.Assign) else []
        if isinstance(node, ast.AnnAssign):
            targets = [node.target]
        if any(
            isinstance(target, ast.Name) and target.id == "ENV_BLENDER_BIN" for target in targets
        ):
            assert isinstance(node, ast.Assign | ast.AnnAssign) and isinstance(
                node.value, ast.Constant
            )
            return str(node.value.value)
    raise AssertionError("в адаптере нет константы ENV_BLENDER_BIN")


# --- раннер и плагин говорят одно и то же -------------------------------------------


def test_runner_and_plugin_share_the_flag_the_variable_and_the_line() -> None:
    assert tasks.BLENDER_FLAG == plugin.BLENDER_OPTION
    assert tasks.BLENDER_ENV_VAR == plugin.BLENDER_ENV == _adapter_env_name()
    assert {"ENV_BLENDER_BIN"} == plugin.BLENDER_ENV_NAMES, "имя константы адаптера"
    assert tasks.BLENDER_OFF_NOTE == plugin.BLENDER_OFF_LINE
    command = f"python tasks.py test {tasks.BLENDER_FLAG}"
    assert command == plugin.BLENDER_COMMAND


def test_explicit_command_runs_blender_tests_alone_with_limits_and_the_lock() -> None:
    for args in ([tasks.BLENDER_FLAG], [tasks.BLENDER_FLAG, "tests/adapters", "-s"]):
        steps = tasks.steps_for("test", args)
        assert [title for title, _ in steps] == [
            *(title for title, _ in tasks.OWN_TREE),
            tasks.BLENDER_TITLE,
        ], args
    cmd = tasks.blender_command()
    assert cmd[0] == "pytest" and tasks.BLENDER_FLAG in cmd
    assert f"--timeout={tasks.TEST_TIMEOUT_SECONDS}" in cmd
    assert cmd.seconds == tasks.PYTEST_RUN_TIMEOUT_SECONDS
    assert "-n" not in cmd, "Blender на гигабайт с лишним — по одному"
    assert not any(arg.startswith("--cov") for arg in cmd), "покрытие меряет ядро"
    assert tasks.takes_machine_lock(cmd), "долгий прогон занимает машину (H-050)"
    narrowed = tasks.blender_command(["tests/application/test_render_bench_live.py", "--timeout=0"])
    assert narrowed.index(f"--timeout={tasks.TEST_TIMEOUT_SECONDS}") < narrowed.index("--timeout=0")
    assert tasks.takes_machine_lock(narrowed)


# --- итог verify называет исключение --------------------------------------------------


# --- тест с Blender без маркера ловится (п. 5) ----------------------------------------


class BlenderScan(NamedTuple):
    """Разбор модуля тестов: тесты с маркером `blender` и тесты, которые читают
    `INTERIOR_BLENDER_BIN` (сами, фикстурой или помощником модуля) без него."""

    marked: frozenset[str]
    unmarked: tuple[str, ...]


Function = ast.FunctionDef | ast.AsyncFunctionDef


def _is_environ(node: ast.expr) -> bool:
    return (isinstance(node, ast.Attribute) and node.attr == "environ") or (
        isinstance(node, ast.Name) and node.id == "environ"
    )


def _names_blender_env(node: ast.expr) -> bool:
    if isinstance(node, ast.Constant):
        return node.value == plugin.BLENDER_ENV
    if isinstance(node, ast.Name):
        return node.id in plugin.BLENDER_ENV_NAMES
    return isinstance(node, ast.Attribute) and node.attr in plugin.BLENDER_ENV_NAMES


def _reads_blender_env(node: ast.AST) -> bool:
    """`os.environ.get(X)`, `os.environ[X]`, `os.getenv(X)`, `environ.get(X)`, где
    `X` — литерал `INTERIOR_BLENDER_BIN` или имя `ENV_BLENDER_BIN`. Запись в
    окружение поддельному исполнителю (`environ={ENV_BLENDER_BIN: …}`) — не чтение."""
    for sub in ast.walk(node):
        if (
            isinstance(sub, ast.Subscript)
            and _is_environ(sub.value)
            and _names_blender_env(sub.slice)
        ):
            return True
        if isinstance(sub, ast.Call) and sub.args and _names_blender_env(sub.args[0]):
            func = sub.func
            if isinstance(func, ast.Attribute) and (
                (func.attr == "get" and _is_environ(func.value)) or func.attr == "getenv"
            ):
                return True
            if isinstance(func, ast.Name) and func.id == "getenv":
                return True
    return False


def _marks_blender(node: ast.AST) -> bool:
    """Выражение содержит `pytest.mark.blender` (декоратор, `pytestmark`)."""
    return any(
        isinstance(sub, ast.Attribute)
        and sub.attr == plugin.BLENDER_MARK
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


def _fixture_name(function: Function) -> str | None:
    """Имя фикстуры (`name=` декоратора или имя функции); не фикстура — `None`."""
    for decorator in function.decorator_list:
        call = decorator if isinstance(decorator, ast.Call) else None
        target = call.func if call is not None else decorator
        if not (
            (isinstance(target, ast.Attribute) and target.attr == "fixture")
            or (isinstance(target, ast.Name) and target.id == "fixture")
        ):
            continue
        for keyword in call.keywords if call is not None else ():
            if keyword.arg == "name" and isinstance(keyword.value, ast.Constant):
                return str(keyword.value.value)
        return function.name
    return None


def _functions(body: list[ast.stmt], marked: bool) -> Iterator[tuple[Function, bool]]:
    """Функции модуля и методы классов — с признаком «маркер стоит выше»."""
    for node in body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            yield node, marked
        elif isinstance(node, ast.ClassDef):
            own = (
                marked
                or any(_marks_blender(decorator) for decorator in node.decorator_list)
                or any(_assigns_pytestmark(stmt) and _marks_blender(stmt) for stmt in node.body)
            )
            yield from _functions(node.body, own)


def blender_scan(source: str) -> BlenderScan:
    """Какие тесты модуля помечены `blender` и какие запускают Blender без маркера.

    Тест «запускает Blender», если сам читает `INTERIOR_BLENDER_BIN`, берёт
    фикстуру модуля, которая её читает, зовёт по имени такой помощник модуля или
    ссылается на имя модуля, связанное с чтением (`BLENDER = os.environ.get(…)`);
    отношение замыкается — фикстура на такой фикстуре тоже. Чтение переменной и
    есть признак: тест берёт путь к бинарнику, чтобы запустить его. Фикстуры
    `conftest.py` и чужих модулей не прослеживаются: таких фикстур Blender в
    дереве нет, а появится — её тест прочтёт переменную в своём модуле только
    через неё, и проверка её не увидит (ограничение названо в RUNBOOK)."""
    tree = ast.parse(source)
    module_marked = any(_assigns_pytestmark(node) and _marks_blender(node) for node in tree.body)
    bound = {
        target.id
        for node in tree.body
        if isinstance(node, ast.Assign) and _reads_blender_env(node.value)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    functions = list(_functions(tree.body, module_marked))
    launching: set[str] = set()
    fixtures: set[str] = set()
    changed = True
    while changed:
        changed = False
        for function, _outer in functions:
            if function.name in launching:
                continue
            params = {arg.arg for arg in [*function.args.args, *function.args.kwonlyargs]}
            used = {sub.id for sub in ast.walk(function) if isinstance(sub, ast.Name)}
            if _reads_blender_env(function) or params & fixtures or used & (launching | bound):
                launching.add(function.name)
                fixture = _fixture_name(function)
                if fixture is not None:
                    fixtures.add(fixture)
                changed = True
    marked: set[str] = set()
    unmarked: list[str] = []
    for function, outer in functions:
        if not function.name.startswith("test"):
            continue
        if outer or any(_marks_blender(decorator) for decorator in function.decorator_list):
            marked.add(function.name)
        elif function.name in launching:
            unmarked.append(function.name)
    return BlenderScan(frozenset(marked), tuple(unmarked))


def unmarked_blender_tests(source: str, name: str) -> list[str]:
    """Нарушения п. 5 H-068 строками с именем файла.

    Модуль, где нет ни `INTERIOR_BLENDER_BIN`, ни `ENV_BLENDER_BIN`, не
    разбирается: чтения, которое видит `blender_scan`, в нём быть не может, а
    разбор всех модулей `tests/` стоил 8 с времени тестов (замер H-068)."""
    if not any(name in source for name in (plugin.BLENDER_ENV, *plugin.BLENDER_ENV_NAMES)):
        return []
    return [
        f"{name}::{test}: читает {plugin.BLENDER_ENV} и запускает Blender без маркера "
        f"{plugin.BLENDER_MARK} — verify исполнил бы его ({plugin.BLENDER_REASON}, H-068)"
        for test in blender_scan(source).unmarked
    ]


def _test_modules() -> list[Path]:
    return sorted(TESTS.rglob("test_*.py"))


def test_every_test_reading_the_blender_binary_carries_the_mark() -> None:
    problems: list[str] = []
    for path in _test_modules():
        rel = path.relative_to(ROOT).as_posix()
        problems += unmarked_blender_tests(path.read_text(encoding="utf-8"), rel)
    assert problems == [], "\n".join(problems)


def test_bad_sample_is_caught_with_its_file_name() -> None:
    source = SAMPLE.read_text(encoding="utf-8")
    problems = unmarked_blender_tests(source, SAMPLE.name)
    assert problems, f"образец {SAMPLE.name} не пойман"
    assert all(line.startswith(f"{SAMPLE.name}::") for line in problems), problems
    assert {line.split("::", 1)[1].split(":", 1)[0] for line in problems} == {
        "test_renders_through_a_fixture",
        "test_reads_the_variable_itself",
        "test_through_a_helper",
    }, "тест кода рендера без чтения переменной в образце не назван"


READS = {
    "литерал, environ.get": 'os.environ.get("INTERIOR_BLENDER_BIN")',
    "константа адаптера, getenv": "os.getenv(ENV_BLENDER_BIN)",
    "подписка": "os.environ[ENV_BLENDER_BIN]",
    "атрибут модуля": "os.environ.get(renderer_blender.ENV_BLENDER_BIN)",
}


# --- что вышло и что осталось (п. 1, 4) -----------------------------------------------

LIVE_MODULES = (
    "tests/adapters/test_renderer_blender_live.py",
    "tests/adapters/test_asset_parametric_live.py",
    "tests/application/test_render_lights_live.py",
    "tests/application/test_render_sun_live.py",
    "tests/application/test_render_bench_live.py",
    # F-167: очередь долгоживущего процесса нестабильна на Windows — модуль целиком,
    # и с поддельным исполнителем тоже.
    "tests/adapters/test_renderer_blender_serve.py",
)
"""Модули, выходящие из `verify` целиком (карточка H-068, кандидаты)."""

STAYING = (
    "tests/adapters/test_renderer_blender.py",
    "tests/interfaces/test_api_render_orders.py",
    "tests/render/test_blender_script.py",
    "tests/render/test_blender_lights.py",
    "tests/render/test_blender_sun.py",
)
"""Код рендера без настоящего Blender: сборка задания, кэш, маска, заказы с
поддельным исполнителем — остаются в `verify` (п. 4)."""


def _tests_of(path: Path) -> set[str]:
    import ast

    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        node.name
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test")
    }


journal = tool("tools/findings.py")
FLAKY_FINDING = "F-167"
"""Находка о нестабильных тестах очереди; решение владельца 29.11.2026 — они
выходят из `verify` (H-068), узлами, а не модулем (H-135, F-224)."""

_NODE = re.compile(r"`(tests/[\w/]+\.py)::(test_\w+)`")


def flaky_nodes(findings: str, number: str = FLAKY_FINDING) -> list[tuple[str, str]]:
    """Узлы `tests/…::test_…`, названные провалами в разделе «Найдено» записи
    `number`. Предложение и разбор той же записи могут называть устойчивые
    тесты (сверку протокола очереди) — они не провалы и в `verify` остаются."""
    head = re.search(rf"^## {re.escape(number)}\.", findings, re.MULTILINE)
    assert head, f"записи {number} нет ни в одной части журнала находок"
    body = findings[head.end() :]
    nxt = re.search(r"^## ", body, re.MULTILINE)
    body = body[: nxt.start()] if nxt else body
    found = re.search(r"\*\*Найдено:\*\*(.*?)\n\*\*", body, re.DOTALL)
    assert found, f"у записи {number} нет раздела «Найдено»"
    return [(match[1], match[2]) for match in _NODE.finditer(found[1])]


def nodes_left_in_verify(nodes: list[tuple[str, str]], root: Path = ROOT) -> list[str]:
    """Узлы без маркера `blender` — `verify` исполнил бы их."""
    left: list[str] = []
    for rel, name in nodes:
        path = root / rel
        if not path.is_file():
            left.append(f"{rel}::{name}: модуля нет")
            continue
        scan = blender_scan(path.read_text(encoding="utf-8"))
        if name not in _tests_of(path):
            left.append(f"{rel}::{name}: теста нет")
        elif name not in scan.marked:
            left.append(f"{rel}::{name}: без маркера {plugin.BLENDER_MARK} — verify его исполнит")
    return left


def test_every_flaky_node_of_f167_is_out_of_verify() -> None:
    nodes = flaky_nodes(journal.journal_text(ROOT))
    assert len(nodes) >= 4, f"разбор «Найдено» F-167 обеднел: {nodes}"
    assert nodes_left_in_verify(nodes) == [], "\n".join(nodes_left_in_verify(nodes))


QUEUE_MODULE = """
import pytest


@pytest.mark.blender
def test_out():
    pass


def test_flaky():
    pass


def test_stable():
    pass
"""

QUEUE_RECORD = """
## F-167. Очередь

**Найдено:** провалы:
1. `tests/render/test_queue.py::test_out`;
2. `tests/render/test_queue.py::test_flaky` — новый.

**Предложение:** сверка `tests/render/test_queue.py::test_stable`.

## F-168. Другая

**Найдено:** `tests/render/test_queue.py::test_stable`.
**Класс:** x
"""


# --- подложное дерево: поддельный Blender и шаг pytest самого раннера ------------------

FAKE_BLENDER = """
import sys
from pathlib import Path

Path(sys.argv[1]).write_text("Blender запущен", encoding="utf-8")
"""

CONFTEST = f"""
import importlib.util
import sys

_spec = importlib.util.spec_from_file_location("interior_tests_conftest", {str(CONFTEST_PATH)!r})
_module = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _module
_spec.loader.exec_module(_module)

from interior_tests_conftest import *  # noqa: F403 — хуки и маркеры настоящего conftest
"""
"""Conftest подложного дерева — настоящий `tests/conftest.py` (H-206): проверяется
тот отбор Blender, что работает в `verify`."""

LIVE = """
import os
import subprocess
from pathlib import Path

import pytest

pytestmark = [pytest.mark.blender]

STAMP = Path(__file__).parent / "blender-ran.txt"


def test_renders_with_the_binary():
    subprocess.run([os.environ["INTERIOR_BLENDER_BIN"], str(STAMP)], check=True)


def test_long_lived_process_queue():
    pass
"""

RENDER_CODE = """
from pathlib import Path

import pytest

STAMP = Path(__file__).parent / "render-code-ran.txt"


def test_job_is_built():
    STAMP.write_text("ok", encoding="utf-8")


def test_fast():
    pass
"""


def _launcher(folder: Path) -> Path:
    script = folder / "fake_blender.py"
    script.write_text(FAKE_BLENDER, encoding="utf-8")
    if os.name == "nt":
        launcher = folder / "blender.cmd"
        launcher.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        launcher = folder / "blender"
        launcher.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8"
        )
        launcher.chmod(0o755)
    return launcher


@pytest.fixture
def fake_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Подложное дерево с настоящим conftest, поддельным Blender в окружении и в
    `.env`; раннер смотрит в него (`tasks.ROOT`)."""
    root = tmp_path / "tree"
    root.mkdir(parents=True)
    (root / "pytest.ini").write_text("[pytest]\naddopts = -rA --strict-markers\n", encoding="utf-8")
    (root / "conftest.py").write_text(CONFTEST, encoding="utf-8")
    (root / "test_live.py").write_text(LIVE, encoding="utf-8")
    (root / "test_render_code.py").write_text(RENDER_CODE, encoding="utf-8")
    launcher = _launcher(tmp_path)
    (root / ".env").write_text(f"INTERIOR_BLENDER_BIN={launcher}\n", encoding="utf-8")
    monkeypatch.setenv(tasks.BLENDER_ENV_VAR, str(launcher))
    monkeypatch.setattr(tasks, "ROOT", root)
    return root


def _nested(cmd: Any) -> Any:
    """Шаг pytest раннера для подложного дерева: два воркера вместо `auto`
    (F-117), без покрытия и JUnit — в дереве нет пакета; флаги плагина — как есть."""
    drop = {*tasks.COVERAGE, *tasks.REPORT}
    args = ["2" if arg == tasks.PYTEST_WORKERS else arg for arg in cmd if arg not in drop]
    return tasks.Limited(args, seconds=cmd.seconds, level=cmd.level)


@pytest.mark.parametrize(
    "level",
    [tasks.full_level("флаг --full")],
    ids=["full"],
)
def test_verify_pytest_step_runs_no_blender_test_with_the_binary_set(
    fake_tree: Path, level: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    ((title, cmd),) = [step for step in tasks.verify_steps(level) if step[0].startswith("pytest")]
    assert "-n" in cmd, "шаг verify раздаёт по воркерам — отбор идёт в воркерах"
    code = tasks.run([(title, _nested(cmd))], level=level)
    out = capsys.readouterr().out
    assert code == 0, out
    assert not (fake_tree / "blender-ran.txt").exists(), "verify запустил Blender"
    assert (fake_tree / "render-code-ran.txt").exists(), "тест кода рендера не исполнился"
    assert tasks.BLENDER_OFF_NOTE.format(count=2) in out
    assert out.rstrip().splitlines()[-1] == tasks.final_line(None, level, blender_off=2)
