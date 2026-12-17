"""Предупреждения `verify`: у каждого класса — действие, число — в итоге (H-070).

Эпизод: `verify --full` 29 ноября 2026 напечатал 49 строк предупреждений — о
цитатах карточек (H-023) и о долгих тестах без группы уровня (H-054); ни одно
не роняло сборку, по ним никто не действовал, и новое среди них было не видно.
Решение владельца того же дня: каждый класс — ошибка или убран; правило на
будущее — класс вводится только с действием; итог печатает число предупреждений.

Здесь — строка итога и её счёт по выводу шагов (с пределом и без) и раннера,
реестр классов в `docs/RUNBOOK.md` против литералов `предупреждение:` в коде,
отчёт `python tasks.py slow`, куда ушли долгие тесты без группы.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import pytest
from tools_import import load_file, tool

ROOT = Path(__file__).resolve().parents[2]
RUNBOOK = ROOT / "docs" / "RUNBOOK.md"
REGISTRY_HEADING = "## Предупреждения `verify`: у каждого — действие"


def _load(name: str, path: Path) -> Any:
    return load_file(path, name)


tasks = _load("tasks_verify_warnings", ROOT / "tasks.py")
slow = tool("tools/slow_tests.py")


# --- строка итога ---------------------------------------------------------------


def test_warnings_line_names_the_count_even_at_zero() -> None:
    """Критерий приёмки: итог печатает число предупреждений одной строкой."""
    assert tasks.warnings_line(0) == "предупреждений: 0"
    line = tasks.warnings_line(3)
    assert line.startswith("предупреждений: 3 ")
    assert "docs/RUNBOOK.md" in line


@pytest.mark.parametrize(
    ("line", "expected"),
    [("предупреждение: pytest берётся из чужого дерева", True)],
)
def test_warning_is_a_line_that_starts_with_the_prefix(line: str, expected: bool) -> None:
    assert tasks.is_warning(line) is expected


@pytest.fixture
def runner_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "runner"
    (root / "src").mkdir(parents=True)
    monkeypatch.setattr(tasks, "ROOT", root)
    return root


def _plain(*lines: str, code: int = 0) -> list[str]:
    body = "".join(f"print({line!r})\n" for line in lines) + f"raise SystemExit({code})\n"
    return [sys.executable, "-c", body]


def test_run_counts_warnings_of_every_kind_of_step(
    runner_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Шаг без предела (`run_echoed`), шаг с пределом (`run_watched`) и строка
    самого раннера (`say`) — все в счёте; вывод шагов виден целиком; итог
    остаётся последней строкой, число — строкой перед ним."""

    def own() -> int:
        tasks.say("предупреждение: из раннера")
        return 0

    steps = [
        ("без предела", _plain("предупреждение: из шага без предела", "прочее")),
        ("с пределом", tasks.Limited(_plain("  предупреждение: из шага с пределом"), seconds=120)),
        ("раннер", own),
    ]
    code = tasks.run(steps)
    out = capsys.readouterr().out
    assert code == 0, out
    assert "предупреждение: из шага без предела" in out and "прочее" in out
    lines = out.rstrip().splitlines()
    assert lines[-1] == tasks.FULL_OK
    assert lines[-2] == tasks.warnings_line(3)


# --- реестр классов: правило на будущее (п. 3) ---------------------------------

WARNING_LITERAL_RE = re.compile(r"""[fFrRbB]*["']предупреждение: """)


def _emitters() -> list[str]:
    """Модули `tools/` и `tasks.py`, где строка начинается с `предупреждение: `."""
    # Раннер — последним: список вида `[<tasks.py>, *…]` сканер F-117 принял бы
    # за команду запуска раннера (`test_nested_xdist_workers.py`).
    paths = [*sorted((ROOT / "tools").rglob("*.py")), ROOT / "tasks.py"]
    return [
        path.relative_to(ROOT).as_posix()
        for path in paths
        if "__pycache__" not in path.parts
        and WARNING_LITERAL_RE.search(path.read_text(encoding="utf-8"))
    ]


def _registry() -> str:
    text = RUNBOOK.read_text(encoding="utf-8")
    start = text.index(REGISTRY_HEADING)
    end = text.find("\n## ", start + len(REGISTRY_HEADING))
    return text[start : end if end != -1 else len(text)]


def test_every_module_printing_warnings_is_in_the_registry() -> None:
    """Контракт п. 3: новый класс предупреждения — только с действием в
    таблице RUNBOOK. Модуль с литералом `предупреждение: ` без строки в первой
    колонке таблицы — красный тест: класс введён без названного действия."""
    section = _registry()
    rows = {match.group(1) for match in re.finditer(r"^\| `([^`]+)` \|", section, re.MULTILINE)}
    emitters = _emitters()
    assert "tasks.py" in emitters, "сканер литералов сломался: F-087 печатает tasks.py"
    missing = [module for module in emitters if module not in rows]
    assert missing == [], f"классы предупреждений без действия в RUNBOOK: {missing}"
    stale = sorted(rows - set(emitters))
    assert stale == [], f"строки таблицы без предупреждений в коде: {stale}"


# --- долгие тесты без группы: отчёт по запросу, не verify -------------------------


def test_slow_report_names_the_tests_and_the_action() -> None:
    lines = slow.render(
        {"threshold": 5.0, "durations": "", "slow": [["tests/x.py::test_slow", 9.5]]}
    )
    assert lines[0] == "долгий тест — tests/x.py::test_slow (9.5 с)"
    assert "ускоряет verify" in lines[-1]
    assert not any(tasks.is_warning(line) for line in lines), "отчёт, а не предупреждение"
    assert slow.render({"threshold": 5.0, "durations": "", "slow": []}) == [
        "долгих тестов нет (порог 5 с)"
    ]
    (unchecked,) = slow.render({"threshold": 5.0, "durations": "файла нет", "slow": []})
    assert "не сверены" in unchecked and "файла нет" in unchecked
