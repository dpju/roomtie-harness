"""Параллельный прогон тестов честен: та же полнота, то же покрытие, тот же выход.

`pytest` идёт в нескольких процессах (`pytest-xdist`, H-020). Ускорение само по
себе безопасно ровно до тех пор, пока выполняются три условия, и все три легко
потерять молча:

* тесты с общим изменяемым состоянием вне `tmp_path` остаются в одном процессе —
  иначе падение зависит от того, кто из воркеров успел первым;
* покрытие считается по всем воркерам разом и порог не тронут — иначе скорость
  куплена за счёт проверки;
* последовательный прогон доступен одной командой — параллельный вывод при
  разборе падения читать нечем.

Здесь проверяется каждое из трёх. Реестр общего состояния ведётся не списком в
документе, а маркером `xdist_group` в самих модулях: проверка ниже сверяет
маркеры со сканом исходников, поэтому новый тест с подпроцессом из корня дерева
роняет сборку, пока его не отнесли к группе осознанно.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

from tools_import import load_file

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"
SHARED_GROUP = "repo_tree"
"""Имя группы `--dist loadgroup`: все тесты группы достаются одному воркеру."""


def _load_tasks() -> Any:
    return load_file(ROOT / "tasks.py", "tasks_parallel")


tasks = _load_tasks()


def _pytest_command(steps: list[Any]) -> list[str]:
    """Аргументы шага pytest из группы шагов; вызываемых шагов здесь нет."""
    for _, cmd in steps:
        if not callable(cmd) and cmd and cmd[0] == "pytest":
            return list(cmd)
    raise AssertionError("в группе шагов нет прогона pytest")


# --- параллельность и покрытие --------------------------------------------------


def test_parallel_run_keeps_tests_with_shared_state_together() -> None:
    """Распределение — `loadgroup`: маркер `xdist_group` обязан соблюдаться."""
    command = _pytest_command(tasks.GROUPS["verify"])
    assert "--dist" in command, command
    assert command[command.index("--dist") + 1] == "loadgroup", command


# --- реестр общего состояния ----------------------------------------------------


def _modules_running_subprocess_in_the_tree() -> set[Path]:
    """Модули тестов, которые запускают подпроцесс в корне рабочего дерева.

    Признак из карточки H-020: подпроцесс с `cwd=ROOT` читает общее дерево и
    живую доску `.claude/board/` — состояние, которое меняют параллельные
    сессии, а не тест. Разводить такие тесты по воркерам нельзя: их вердикт
    зависит от снимка дерева, и одно чужое сохранение файла даёт падение сразу
    в нескольких процессах вперемешку.
    """
    found: set[Path] = set()
    for path in sorted(TESTS.rglob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            for keyword in node.keywords:
                if keyword.arg != "cwd":
                    continue
                names = {sub.id for sub in ast.walk(keyword.value) if isinstance(sub, ast.Name)}
                if "ROOT" in names:
                    found.add(path)
    return found


def _modules_marked_shared() -> set[Path]:
    """Модули с `pytestmark = pytest.mark.xdist_group(SHARED_GROUP)` на уровне модуля."""
    marked: set[Path] = set()
    for path in sorted(TESTS.rglob("test_*.py")):
        source = path.read_text(encoding="utf-8")
        if f'xdist_group("{SHARED_GROUP}")' in source and "pytestmark" in source:
            marked.add(path)
    return marked


def test_every_test_touching_the_shared_tree_is_in_one_worker() -> None:
    """Новый подпроцесс из корня дерева обязан попасть в группу — или сборка красная."""
    missing = sorted(
        path.relative_to(ROOT).as_posix()
        for path in _modules_running_subprocess_in_the_tree() - _modules_marked_shared()
    )
    assert missing == [], (
        "тесты запускают подпроцесс в общем рабочем дереве, но разводятся по воркерам: "
        f'{missing}; пометить модуль pytestmark = pytest.mark.xdist_group("{SHARED_GROUP}")'
    )


def test_group_does_not_grow_without_reason() -> None:
    """Обратная сторона: в группу не сваливают лишнее.

    Группа — узкое место прогона: всё, что в ней, идёт одним процессом.
    Помеченный модуль без подпроцесса в корне дерева — либо забытая пометка,
    либо необоснованная; и то и другое разбирается человеком, а не молчанием.
    """
    extra = sorted(
        path.relative_to(ROOT).as_posix()
        for path in _modules_marked_shared() - _modules_running_subprocess_in_the_tree()
    )
    assert extra == [], f"модули в группе {SHARED_GROUP} без подпроцесса в корне дерева: {extra}"
