"""Долгие тесты по длительностям прошлого полного прогона — отчёт по запросу (H-070).

С H-054 полный уровень печатал «предупреждение: долгий тест без группы уровня»
для каждого теста без маркера от порога по файлу длительностей. Эпизод H-070
(29.11.2026): 12 таких строк в прогоне ветки, 24 — по файлу основного дерева
того же дня; ни одна не роняла сборку и ни по одной никто не действовал.
Ошибкой класс стать не может: длительность зависит от нагрузки машины, и тест у
порога краснел бы через раз. Поэтому строки ушли из `verify`, а список — сюда,
к тому, у кого есть действие: кто ускоряет `verify`. Групп и маркеров уровня с
H-206 нет: отчёт просто называет тесты не короче порога по убыванию.

Как считается: файл длительностей `.pytest_cache/test-durations.json` (формат
H-053, его пишет полный `test`/`verify`), порог `THRESHOLD_SECONDS`. Тесты не
собираются и не исполняются.

Запуск: `python tasks.py slow` (окружение дерева задаёт `tasks.py`) или
`python tools/slow_tests.py`. Код возврата 0 — это отчёт; 1 — файла нет или
он не читается. Только stdlib.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

DURATIONS_FILE = ".pytest_cache/test-durations.json"
"""Файл длительностей прошлого полного прогона (H-053) относительно корня дерева."""
DURATIONS_FORMAT = 1

THRESHOLD_SECONDS = 5.0
"""Порог «долгого» теста. Замер 5 ноября 2026 (файл длительностей полного
прогона): тестов от 5 с — 80 из 3583, они дают 2534 с из 3323 тестового времени;
от 1 с — 306 тестов. Ниже 5 с тест стоит меньше разброса времени прогона."""

LINE = "долгий тест — {test} ({seconds:g} с)"
NONE = "долгих тестов нет (порог {threshold:g} с)"
UNCHECKED = "долгие тесты не сверены — {reason}"
SUMMARY = (
    "\nдолгих тестов: {count} (порог {threshold:g} с, длительности прошлого полного "
    "прогона). Действие — у того, кто ускоряет verify: docs/RUNBOOK.md"
)


def read_durations(path: Path) -> tuple[dict[str, float] | None, str]:
    """Длительности и пустая строка; файла нет или он испорчен — `None` и причина."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, f"файла длительностей {DURATIONS_FILE} нет — его пишет полный test/verify"
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"файл длительностей {DURATIONS_FILE} не читается ({exc})"
    tests = data.get("tests") if isinstance(data, dict) else None
    if (
        not isinstance(data, dict)
        or data.get("format") != DURATIONS_FORMAT
        or not isinstance(tests, dict)
    ):
        return None, f'файл длительностей {DURATIONS_FILE}: ожидался "format": {DURATIONS_FORMAT}'
    durations: dict[str, float] = {}
    for nodeid, seconds in tests.items():
        if isinstance(seconds, bool) or not isinstance(seconds, int | float):
            continue
        if math.isfinite(seconds) and seconds >= 0:
            durations[str(nodeid)] = float(seconds)
    return durations, ""


def slow_tests(durations: dict[str, float], threshold: float) -> list[tuple[str, float]]:
    """Тесты с длительностью не меньше порога — по убыванию."""
    found = [(nodeid, seconds) for nodeid, seconds in durations.items() if seconds >= threshold]
    return sorted(found, key=lambda pair: (-pair[1], pair[0]))


def render(data: dict[str, Any]) -> list[str]:
    """Строки отчёта: `threshold`, `durations` (причина, если файла нет) и `slow`
    — пары `[тест, секунды]`."""
    threshold = float(data.get("threshold", 0))
    if data.get("durations"):
        return [UNCHECKED.format(reason=data["durations"])]
    slow = data.get("slow", [])
    if not slow:
        return [NONE.format(threshold=threshold)]
    lines = [LINE.format(test=test, seconds=seconds) for test, seconds in slow]
    return [*lines, SUMMARY.format(count=len(slow), threshold=threshold)]


def report(root: Path) -> dict[str, Any]:
    durations, note = read_durations(root / DURATIONS_FILE)
    slow = slow_tests(durations, THRESHOLD_SECONDS) if durations is not None else []
    return {
        "threshold": THRESHOLD_SECONDS,
        "durations": note,
        "slow": [[nodeid, round(seconds, 1)] for nodeid, seconds in slow],
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    del argv
    data = report(ROOT)
    for line in render(data):
        print(line)
    return 1 if data["durations"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
