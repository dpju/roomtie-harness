"""Враждебные имена файлов: фикстура и полнота прогона по ней (H-042, F-088).

31 октября 2026 `ProjectService.create` с именем файла от 193 знаков падал
`ValidationError`: запасное название «План — <имя файла>» выходило за предел
`Project.title` в 200 знаков, а тесты брали короткие имена. Исправлено в T-097
для названия; класс — значение из внешнего ввода без граничного теста у
сценария, который его принимает, — остался.

Здесь закреплено:

* **фикстура** — `hostile_file_names` в `tests/conftest.py` даёт семь видов
  имён (п. 1 карточки H-042); тест сверяет каждый вид по его признаку, а не
  повтором перечня;
* **полнота** — каждая публичная функция и метод `src/interior/` с параметром
  `file_name` или `filename` вызывается по имени в тесте, который принимает
  фикстуру; непокрытая — красный тест с файлом, строкой и именем. Исключения —
  `EXEMPT` с причиной; исключение, которому не отвечает ни одна функция, — тоже
  красное: список не копит мёртвых записей.

Ожидание на каждое имя (п. 3) — результат или доменный отказ с текстом — сверяет
`hostile_name_failures` из `tests/conftest.py` в тестах прогона рядом с
функциями: `tests/domain/test_naming_hostile_names.py`,
`tests/application/test_project_create_hostile_names.py`; маршрут загрузки `POST /projects`
параметра с именем файла не имеет (имя — поле формы), его прогон — в
`tests/interfaces/test_api_projects.py`.

Что правило по имени параметра не видит — функция, принимающая имя файла под
другим именем (`plan_file_name(original_name)`), поле модели или dataclass
(`PlanSummary.file_name`, `PlanUpload.file_name`): см. F-109.
"""

from __future__ import annotations

import ast
import re
import textwrap
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from conftest import HOSTILE_FILE_NAME_LENGTH, HostileFileName, HostileKind

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "interior"
TESTS = ROOT / "tests"

FIXTURE = "hostile_file_names"
PARAMETERS = frozenset({"file_name", "filename"})
"""Имена параметра, по которым функция считается принимающей имя файла (F-088)."""
NOT_TESTS = frozenset({"bad_samples"})
"""Каталоги `tests/` с образцами для проверок, а не с тестами."""

EXEMPT: dict[str, str] = {}
"""Функции с именем файла в параметре, которых прогон по фикстуре не касается:
`<путь от src>::<имя>` → причина. На 1 ноября 2026 исключений нет: единственный
непубличный случай — `_FixedTimeZip.write` (`adapters/exporter_xlsx.py`,
перекрытие `ZipFile.write`, путь к временному файлу самого выгрузчика) — отсеян
правилом публичности, а не списком."""

ORIGIN = "ProjectService.create"
"""Сценарий, на котором класс найден (F-088): обход обязан его видеть, иначе он
ослеп — переехал каталог, сменилось правило публичности."""

EXTENSION = re.compile(r"\.[A-Za-z0-9]{1,10}$")
WINDOWS_PATH = re.compile(r"^[A-Za-z]:\\")


# --- обход src: кто принимает имя файла -------------------------------------------------


@dataclass(frozen=True)
class Taker:
    """Публичная функция или метод `src/`, принимающие имя файла параметром."""

    path: str
    """Путь от каталога `src/`, через `/`: `interior/application/projects.py`."""
    line: int
    qualname: str
    """`base_name`, `ProjectService.create`, `PlanSummary.of`."""

    @property
    def key(self) -> str:
        return f"{self.path}::{self.qualname}"

    @property
    def owner(self) -> str | None:
        """Класс метода; у функции модуля — `None`."""
        head, _, _ = self.qualname.rpartition(".")
        return head.rpartition(".")[2] or None

    @property
    def callee(self) -> str:
        """Имя, по которому функцию вызывают: у конструктора — имя класса."""
        name = self.qualname.rpartition(".")[2]
        return self.owner if name == "__init__" and self.owner else name

    def covered_by(self, run: FixtureRun) -> bool:
        if self.callee not in run.calls:
            return False
        return self.owner is None or self.owner in run.module_names


def _is_public(name: str) -> bool:
    """Без подчёркивания в начале; специальные методы (`__init__`) — публичны."""
    return not name.startswith("_") or (name.startswith("__") and name.endswith("__"))


def _parameters(function: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    arguments = function.args
    return {arg.arg for arg in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs)}


def _definitions(
    body: Sequence[ast.stmt], prefix: str = ""
) -> Iterator[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]:
    """Публичные функции модуля и методы публичных классов, с вложенными классами.

    Функция внутри функции — замыкание (обработчик маршрута, помощник), снаружи
    её по имени не вызвать; метод непубличного класса — не интерфейс модуля.
    """
    for node in body:
        if isinstance(node, ast.ClassDef) and _is_public(node.name):
            yield from _definitions(node.body, f"{prefix}{node.name}.")
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and _is_public(node.name):
            yield f"{prefix}{node.name}", node


def file_name_takers(src: Path) -> list[Taker]:
    """Публичные функции и методы пакета `src` с параметром из `PARAMETERS`."""
    found: list[Taker] = []
    for path in sorted(src.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        relative = path.relative_to(src.parent).as_posix()
        for qualname, function in _definitions(tree.body):
            if _parameters(function) & PARAMETERS:
                found.append(Taker(relative, function.lineno, qualname))
    return found


# --- обход tests: кто прогоняет фикстуру ------------------------------------------------


@dataclass(frozen=True)
class FixtureRun:
    """Тест, принимающий фикстуру: что он вызывает и какие имена знает его модуль."""

    calls: frozenset[str]
    """Имена вызовов в теле теста, включая лямбды и вложенные функции:
    `f(...)` → `f`, `obj.f(...)` → `f`."""
    module_names: frozenset[str]
    """Имена, упомянутые в модуле теста: импорты и обращения. Метод покрыт, только
    если модуль знает его класс — иначе `create` любого класса засчитывался бы."""


def _called(function: ast.AST) -> Iterator[str]:
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                yield node.func.id
            elif isinstance(node.func, ast.Attribute):
                yield node.func.attr


def _mentioned(tree: ast.AST) -> Iterator[str]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            yield node.id
        elif isinstance(node, ast.Attribute):
            yield node.attr
        elif isinstance(node, ast.alias):
            yield node.asname or node.name.rpartition(".")[2]


def fixture_runs(tests: Path) -> list[FixtureRun]:
    """Тесты (`test*`) каталога `tests`, у которых фикстура — параметр."""
    runs: list[FixtureRun] = []
    for path in sorted(tests.rglob("*.py")):
        if NOT_TESTS & set(path.relative_to(tests).parts):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        names = frozenset(_mentioned(tree))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
                and node.name.startswith("test")
                and FIXTURE in _parameters(node)
            ):
                runs.append(FixtureRun(frozenset(_called(node)), names))
    return runs


def uncovered(src: Path, tests: Path, exempt: dict[str, str]) -> list[str]:
    """Принимающие имя файла без теста на фикстуре: `<путь>:<строка> <имя>`."""
    runs = fixture_runs(tests)
    return [
        f"{taker.path}:{taker.line} {taker.qualname}"
        for taker in file_name_takers(src)
        if taker.key not in exempt and not any(taker.covered_by(run) for run in runs)
    ]


# --- дерево репозитория -----------------------------------------------------------------


def test_every_file_name_taker_runs_on_the_hostile_names() -> None:
    missing = uncovered(SRC, TESTS, EXEMPT)
    assert not missing, (
        f"функции с параметром {'/'.join(sorted(PARAMETERS))} не прогнаны по фикстуре "
        f"`{FIXTURE}` (тест с фикстурой-параметром, вызывающий функцию по имени; у "
        f"метода модуль теста упоминает класс). Добавьте прогон с "
        f"`hostile_name_failures` из tests/conftest.py или исключение с причиной в "
        f"EXEMPT (H-042, F-088):\n" + "\n".join(missing)
    )


def test_exemptions_name_real_takers_with_a_reason() -> None:
    keys = {taker.key for taker in file_name_takers(SRC)}
    stale = sorted(set(EXEMPT) - keys)
    assert not stale, f"исключения EXEMPT без функции в src/: {stale}"
    silent = sorted(key for key, reason in EXEMPT.items() if not reason.strip())
    assert not silent, f"исключения EXEMPT без причины: {silent}"


# --- фикстура -------------------------------------------------------------------------


def _by_kind(names: Sequence[HostileFileName]) -> dict[HostileKind, list[str]]:
    grouped: dict[HostileKind, list[str]] = {}
    for entry in names:
        grouped.setdefault(entry.kind, []).append(entry.name)
    return grouped


def test_each_name_has_the_trait_of_its_kind(
    hostile_file_names: Sequence[HostileFileName],
) -> None:
    grouped = _by_kind(hostile_file_names)
    assert HOSTILE_FILE_NAME_LENGTH == 255
    for name in grouped[HostileKind.LONGEST]:
        assert len(name) == HOSTILE_FILE_NAME_LENGTH and EXTENSION.search(name), name
    for name in grouped[HostileKind.EXTENSION_ONLY]:
        assert EXTENSION.fullmatch(name), name
    for name in grouped[HostileKind.NO_EXTENSION]:
        assert "." not in name and "/" not in name and "\\" not in name, name
    for name in grouped[HostileKind.NEWLINE]:
        assert "\n" in name, name
    paths = grouped[HostileKind.PATH]
    assert any(WINDOWS_PATH.match(name) for name in paths), paths
    assert any(name.startswith("/") for name in paths), paths
    assert all(EXTENSION.search(name) for name in paths), paths
    ends = grouped[HostileKind.TRAILING_SEPARATOR]
    assert {name[-1] for name in ends} == {"/", "\\"}, ends
    for name in grouped[HostileKind.NON_ASCII]:
        assert any(ord(char) > 0x7F for char in name), name


# --- подложные деревья: обход краснеет на непокрытом ------------------------------------


def _tree(tmp_path: Path, source: str, test: str = "") -> tuple[Path, Path]:
    src = tmp_path / "src" / "interior"
    tests = tmp_path / "tests"
    src.mkdir(parents=True)
    tests.mkdir()
    (src / "importer.py").write_text(textwrap.dedent(source), encoding="utf-8")
    if test:
        (tests / "test_importer.py").write_text(textwrap.dedent(test), encoding="utf-8")
    return src, tests


PLANTED = """
    def import_plan(file_name: str) -> str:
        return file_name
"""


def test_planted_function_without_a_test_is_named(tmp_path: Path) -> None:
    src, tests = _tree(tmp_path, PLANTED)
    assert uncovered(src, tests, {}) == ["interior/importer.py:2 import_plan"]


METHODS = """
    class Importer:
        def __init__(self, *, filename: str) -> None:
            self.filename = filename

        def load(self, data: bytes, *, file_name: str) -> bytes:
            return data

        def _check(self, file_name: str) -> None:
            pass


    class _Zip:
        def write(self, filename: str) -> None:
            pass


    def _helper(file_name: str) -> None:
        def inner(file_name: str) -> None:
            pass
"""
