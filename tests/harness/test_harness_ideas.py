"""Журнал идей харнесса: одна идея — один файл (H-190, класс находки F-272).

Таблица `docs/harness-ideas.md`, куда дописывали строку в конец, — общий
журнал того же класса, что журнал находок до H-190: две ветки с новыми
строками сливались с конфликтом. Тесты держат форму «идея на файл» в дереве и
то, что строка идеи в шапке снова не появится.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from tools_import import tool

ideas = tool("tools/harness_ideas.py")

ROOT = Path(__file__).resolve().parents[2]

IDEA = "**Дата:** 2026-12-16\n**Идея:** проверка.\n**Откуда:** тест.\n**Карточка:** —\n"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def test_real_ideas_journal_is_one_idea_per_file() -> None:
    assert ideas.problems(ROOT) == []
    assert len(ideas.idea_files(ROOT)) >= 25


def test_good_idea_passes_and_is_listed(tmp_path: Path) -> None:
    _write(tmp_path / ideas.HEADER, "# Журнал идей\n\nФорма — в файле.\n")
    _write(tmp_path / ideas.IDEAS_DIR / "2026-12-16-check-x.md", IDEA)
    assert ideas.problems(tmp_path) == []
    assert ideas.summary(tmp_path) == [
        "2026-12-16 — проверка. (карточка: —; 2026-12-16-check-x.md)"
    ]


@pytest.mark.parametrize(
    ("name", "text", "needle"),
    [
        ("2026-12-16-x.md", IDEA.replace("2026-12-16", "2026-12-15"), "не совпадает"),
        ("2026-12-16-x.md", IDEA + "**Идея:** вторая.\n", "полей «Идея» 2"),
        ("2026-12-16-x.md", IDEA.replace("**Откуда:** тест.\n", ""), "полей «Откуда» 0"),
        ("2026-12-16-Идея.md", IDEA, "имя не по форме"),
        ("idea.md", IDEA, "имя не по форме"),
    ],
)
def test_bad_idea_file_is_a_problem(tmp_path: Path, name: str, text: str, needle: str) -> None:
    _write(tmp_path / ideas.IDEAS_DIR / name, text)
    (problem,) = ideas.problems(tmp_path)
    assert needle in problem


def test_row_appended_to_the_header_is_a_problem(tmp_path: Path) -> None:
    _write(tmp_path / ideas.HEADER, "# Журнал идей\n\n| 2026-12-16 | идея | тест | |\n")
    (problem,) = ideas.problems(tmp_path)
    assert problem.startswith(ideas.HEADER) and ideas.IDEAS_DIR in problem
