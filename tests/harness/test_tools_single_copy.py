"""Сторож H-129: модуль `tools/` в тестах харнесса — одна копия на процесс.

Тест харнесса, загружавший модуль `tools/` по файлу и клавший копию в
`sys.modules`, разводил классы и подмены соседних модулей тестов того же
процесса: `tree_state` не ловил `ConfigError` чужой копии `decisions`,
`monkeypatch` в `test_board_page` не доходил до `board_refresh`. Под xdist и
только в некоторых порядках сбора — четыре красных прогона `verify` у трёх
исполнителей волны 4 M-Harness2 (F-208, F-210, F-215).

Модуль `tools/` тест получает через `tools_import.tool`, файл вне `tools/` —
через `tools_import.load_file`. Сторож читает модули `tests/harness/*.py`
синтаксическим деревом и называет файл и строку каждого прямого
`spec_from_file_location` и каждой записи в `sys.modules` (присваивание,
`monkeypatch.setitem(sys.modules, …)`, `sys.modules.update/setdefault`).
Исключение — копия под другим именем намеренно (хук во временном дереве,
модуль тестов вложенного прогона): строка с вызовом несёт пометку
`# module-copy: <почему>`. Текст в строковых литералах — сценарии вложенных
прогонов и подпроцессов — сторож не читает: это другой процесс.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest
from tools_import import tool

HERE = Path(__file__).resolve().parent
HELPER = HERE / "tools_import.py"
SAMPLE = HERE / "bad_samples" / "tools_import" / "tools_module_copy.pysrc"
MARK = re.compile(r"#\s*module-copy:\s*\S")
"""Пометка намеренной копии под другим именем — с причиной после двоеточия."""


def _is_sys_modules(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "modules"
        and isinstance(node.value, ast.Name)
        and node.value.id == "sys"
    )


def _end(node: ast.AST) -> int:
    end = getattr(node, "end_lineno", None)
    if isinstance(end, int):
        return end
    line: int = getattr(node, "lineno", 0)
    return line


def _offences(tree: ast.AST) -> list[tuple[int, int, str]]:
    """Строка начала, строка конца и что найдено — для каждой записи в `sys.modules`."""
    found: list[tuple[int, int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if name == "spec_from_file_location":
                found.append((node.lineno, _end(node), "загрузка по файлу spec_from_file_location"))
            elif name == "setitem" and node.args and _is_sys_modules(node.args[0]):
                found.append((node.lineno, _end(node), "запись в sys.modules через setitem"))
            elif (
                isinstance(func, ast.Attribute)
                and func.attr in ("update", "setdefault")
                and _is_sys_modules(func.value)
            ):
                found.append((node.lineno, _end(node), f"запись в sys.modules через {func.attr}"))
        targets: list[ast.expr] = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign | ast.AugAssign):
            targets = [node.target]
        for target in targets:
            if isinstance(target, ast.Subscript) and _is_sys_modules(target.value):
                found.append((target.lineno, _end(node), "присваивание sys.modules[...]"))
    return sorted(found)


def check_source(label: str, text: str) -> list[str]:
    """Ошибки сторожа модуля: `<файл>:<строка>: <что>` — без помеченных строк."""
    lines = text.splitlines()
    problems: list[str] = []
    for line, end, what in _offences(ast.parse(text)):
        # Пометка — в любой строке записи: форматер переносит хвостовой комментарий.
        if any(MARK.search(lines[number - 1]) for number in range(line, end + 1)):
            continue
        problems.append(
            f"{label}:{line}: {what} — модуль tools/ брать через tools_import.tool, "
            "файл вне tools/ — через tools_import.load_file; копия под другим именем "
            "намеренно — пометка `# module-copy: <почему>` в строке"
        )
    return problems


def _modules() -> list[Path]:
    return sorted(path for path in HERE.glob("*.py") if path != HELPER)


def test_guard_names_file_and_line_of_each_substitution_in_the_sample() -> None:
    problems = check_source("образец", SAMPLE.read_text(encoding="utf-8"))
    assert [problem.split(": ", 1)[0] for problem in problems] == [
        "образец:13",
        "образец:15",
        "образец:20",
    ], problems
    assert "spec_from_file_location" in problems[0]
    assert "sys.modules[...]" in problems[1]
    assert "setitem" in problems[2]


def test_harness_tests_take_tools_modules_only_through_the_helper() -> None:
    problems: list[str] = []
    for path in _modules():
        label = path.relative_to(HERE.parents[1]).as_posix()
        problems += check_source(label, path.read_text(encoding="utf-8"))
    assert problems == [], "\n".join(problems)


def test_tool_refuses_a_substituted_module(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    stranger = tmp_path / "owner_order.py"
    stranger.write_text("X = 1\n", encoding="utf-8")
    fake = type(sys)("owner_order")
    fake.__file__ = str(stranger)
    monkeypatch.setitem(sys.modules, "owner_order", fake)  # module-copy: проверка отказа
    with pytest.raises(ImportError, match="подменил"):
        tool("tools/owner_order.py")
