"""Копия раннера для подложного дерева теста — с фиксированным числом воркеров
(H-049, F-117).

Тесты, запускающие `tasks.py test|verify` подпроцессом в подложном дереве,
кладут туда копию `tasks.py` этим помощником, а не `shutil.copy`: в копии шаг
pytest берёт `-n NESTED_WORKERS`, а не `-n auto`. Внутри внешнего прогона
`verify` с `-n auto` вложенный `-n auto` поднимал по интерпретатору на ядро
поверх внешних воркеров — двадцать и двадцать на двадцати логических ядрах, — и
воркер вложенного прогона умирал при старте (`access violation` /
`0x80070006` в `subprocess._execute_child`, F-117). `tasks.py` самого дерева,
`PYTEST_WORKERS` и флаги шага `verify` не меняются: подменяется одна строка в
копии. Что тесты дерева копируют раннер только так, сверяет
`tests/harness/test_nested_xdist_workers.py`.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "tasks.py"

NESTED_WORKERS = "4"
"""Число воркеров вложенного прогона (H-048, F-116; H-049, F-117). Вложенным
прогонам дерева ядра не нужны: подложным деревьям `tasks.py` — несколько
тестов, а тесту гибели воркера (`test_crashed_worker_is_named.py`) нужно, чтобы
у упавшего воркера к гибели были исполненные блоки работы (условие F-095): с
четырьмя воркерами на 41 тесте `LATE_CRASH_TESTS` это по ~10 тестов на воркер.
Число, растущее с числом ядер, делает время теста свойством машины, а не
теста: подъём двадцати вложенных интерпретаторов поверх двадцати внешних шёл
9–80 с (F-116) и ронял воркер при старте (F-117)."""

WORKERS_LINE = re.compile(r"^PYTEST_WORKERS = .*$", re.MULTILINE)
"""Строка `PYTEST_WORKERS = …` раннера — ровно одна; иначе подмена не на месте,
и помощник падает, а не кладёт копию с `-n auto`."""


def runner_text(workers: str = NESTED_WORKERS) -> str:
    """Текст `tasks.py` дерева с `PYTEST_WORKERS = "<workers>"`."""
    source = RUNNER.read_text(encoding="utf-8")
    replaced, count = WORKERS_LINE.subn(
        f'PYTEST_WORKERS = "{workers}"  # копия раннера в подложном дереве теста (H-049)',
        source,
    )
    if count != 1:
        raise AssertionError(
            f"в {RUNNER} строк `PYTEST_WORKERS = …` — {count}, ожидалась одна: "
            "копия раннера осталась бы с числом воркеров дерева (F-117)"
        )
    return replaced


def copy_runner(tree: Path, workers: str = NESTED_WORKERS) -> Path:
    """Кладёт в `tree` копию `tasks.py` с фиксированным числом воркеров шага pytest."""
    target = tree / "tasks.py"
    target.write_text(runner_text(workers), encoding="utf-8", newline="")
    return target
