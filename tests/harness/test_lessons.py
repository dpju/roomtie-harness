"""Уроки с оценками: карточка-урок, оценки в записях хендоффа, производный статус (H-115).

Эпизод: правила Н11–Н14 пришли из находок, но после записи правила никто не
проверял, помогает ли оно; правило брифа «замер ×3, вверх до минуты» (F-094)
жило в брифе координатора без подтверждения владельца и без оценки следующих
сессий. Урок — карточка `tasks/H-NNN-*.md` с разделом `## Урок`; оценки —
раздел «Оценки уроков» записи хендоффа; статус «к продвижению» / «к снятию»
считает `tools/lessons.py`, а не пишет человек.

Сценарии идут на синтетическом дереве (урок F-002: проверка, не проверенная на
подложных данных, молчит на всём), плюс сверка шаблонов и дерева проекта.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))


lessons = tool("tools/lessons.py")
tree_state = tool("tools/tree_state.py")

# Пути нарочно не те, что у Roomtie: модуль берёт их из настроек (H-104).
CONFIG = """[docs]
roadmap = "plan/roadmap.md"
tasks = "cards"
handoff = "notes/handoff"
findings = "docs/FINDINGS.md"
ideas = "docs/ideas.md"
backlogs = []

[registry]
dir = "docs/decisions"
stale_days = 7

[board]
dir = ".claude/board"
serve_port = 49256

[git]
main = "main"
implementation_commit = "tools/check_handoff.py:COMMIT_TASK_RE"
"""

LESSON = """# H-500. Замер ×3 перед порогом времени

**Статус:** урок — на оценке
**Источник:** находка F-094 — порог по одному замеру ронял verify под нагрузкой

## Урок

**Когда:** ставишь порог времени тесту или шагу по замеру.
**Инструкция:** замерь три раза под нагрузкой и округли максимум вверх до
минуты.
**Доказательство:** F-094 — порог по одному замеру падал на загруженной машине.

## Заметки

нет
"""

PLAIN = """# H-501. Обычная карточка

**Статус:** готово
**Источник:** находка F-001

## Контракт

Не урок.
"""


def _record(verdicts: str, task: str = "T-010") -> str:
    section = f"\n## Оценки уроков\n\n{verdicts}\n" if verdicts else ""
    return (
        f"# Хендофф: итог {task}\n\n## Сделано в этой сессии\n\n* Задача: {task}.\n"
        "\n## Открытые решения владельца\n\nнет\n"
        "\n## Следующая задача по карте\n\nнет\n"
        f"{section}"
        "\n## Технические заметки\n\nнет\n"
    )


def _tree(tmp_path: Path, cards: dict[str, str], records: dict[str, str] | None = None) -> Path:
    root = tmp_path / "repo"
    (root / ".harness").mkdir(parents=True)
    (root / ".harness" / "config.toml").write_text(CONFIG, encoding="utf-8")
    (root / "cards").mkdir()
    for name, text in cards.items():
        (root / "cards" / name).write_text(text, encoding="utf-8")
    (root / "notes" / "handoff").mkdir(parents=True)
    for name, text in (records or {}).items():
        (root / "notes" / "handoff" / name).write_text(text, encoding="utf-8")
    return root


def _state(root: Path, number: str = "H-500") -> Any:
    report = lessons.scan(root)
    return next(state for state in report.states if state.lesson.id == number)


# --- производный статус ----------------------------------------------------------------


def test_two_helped_from_different_records_is_to_promote(tmp_path: Path) -> None:
    root = _tree(
        tmp_path,
        {"H-500-zamer.md": LESSON},
        {
            "2026-12-01-T-010.md": _record("- H-500: помогло — порог T-010 выдержал нагрузку"),
            "2026-12-02-T-011.md": _record("- H-500: помогло — замер нашёл выброс", "T-011"),
        },
    )
    state = _state(root)
    assert state.derived == lessons.TO_PROMOTE
    assert state.helped == (
        "notes/handoff/2026-12-01-T-010.md",
        "notes/handoff/2026-12-02-T-011.md",
    )
    assert lessons.check(root) == []


def test_harmed_after_two_helped_is_to_withdraw(tmp_path: Path) -> None:
    root = _tree(
        tmp_path,
        {"H-500-zamer.md": LESSON},
        {
            "2026-12-01-T-010.md": _record("- H-500: помогло — выдержал"),
            "2026-12-02-T-011.md": _record("- H-500: помогло — выдержал", "T-011"),
            "2026-12-03-T-012.md": _record(
                "- H-500: навредило — три замера заняли 40 минут", "T-012"
            ),
        },
    )
    state = _state(root)
    assert state.derived == lessons.TO_WITHDRAW
    assert state.harmed == ("notes/handoff/2026-12-03-T-012.md",)


# --- проверка в verify ---------------------------------------------------------------


def _messages(root: Path) -> list[str]:
    return [problem.render() for problem in lessons.check(root)]


def test_lesson_without_evidence_is_an_error(tmp_path: Path) -> None:
    broken = LESSON.replace(
        "**Доказательство:** F-094 — порог по одному замеру падал на загруженной машине.\n", ""
    )
    root = _tree(tmp_path, {"H-500-zamer.md": broken})
    messages = _messages(root)
    assert len(messages) == 1, messages
    assert "cards/H-500-zamer.md" in messages[0]
    assert "Доказательство" in messages[0]


def test_verdict_with_unknown_number_is_an_error(tmp_path: Path) -> None:
    root = _tree(
        tmp_path,
        {"H-500-zamer.md": LESSON, "H-501-plain.md": PLAIN},
        {
            "2026-12-01-T-010.md": _record(
                "- H-777: помогло — такого урока нет\n- H-501: помогло — это не урок"
            )
        },
    )
    messages = _messages(root)
    assert len(messages) == 2, messages
    assert "notes/handoff/2026-12-01-T-010.md:" in messages[0]
    assert "H-777" in messages[0] and "H-501" in messages[1]


@pytest.mark.parametrize(
    ("line", "word"),
    [("- H-500: помогло", "доказательств")],
)
def test_broken_verdict_line_is_an_error(tmp_path: Path, line: str, word: str) -> None:
    root = _tree(tmp_path, {"H-500-zamer.md": LESSON}, {"2026-12-01-T-010.md": _record(line)})
    messages = _messages(root)
    assert len(messages) == 1 and word in messages[0], messages


# --- tasks.py state и командная строка -------------------------------------------------


def test_repository_lessons_are_in_order() -> None:
    assert lessons.check(ROOT) == []


# --- шаблоны ---------------------------------------------------------------------------
