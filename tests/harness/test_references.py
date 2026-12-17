"""Сверка ссылок работает — и проверена на подложных данных.

Урок находки F-002: проверка, которую никто не проверил, однажды замолчит.
Поэтому здесь не только прогон на настоящем репозитории, но и подложная
дорожная карта с заведомыми расхождениями.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]


refs = tool("tools/check_references.py")


def test_repository_references_resolve() -> None:
    # Ошибок нет; предупреждения проверяет отдельный тест ниже (H-011).
    assert refs.check() == []


def test_artifact_match_and_mismatch() -> None:
    # Именно это расхождение и было находкой F-003.
    assert refs.artifact_matches(
        "adapters/placer_cpsat.py", "src/interior/adapters/placer_cpsat.py"
    )
    assert not refs.artifact_matches(
        "adapters/catalog_postgres.py", "src/interior/adapters/placer_cpsat.py"
    )


def test_duplicate_task_number_detected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    roadmap = tmp_path / "ROADMAP.md"
    roadmap.write_text(
        "| T-001 | Первая работа | `a.py` |\n| T-001 | Другая работа | `b.py` |\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(refs, "ROADMAP", roadmap)
    tasks, problems = refs.roadmap_tasks()
    assert list(tasks) == ["001"]
    assert len(problems) == 1
    assert "дважды" in problems[0].message


# --- H-011: порядок зависимостей карточек сверяется с дорожной картой (F-021) ---


def _fake_tree(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    roadmap: str,
    cards: dict[str, str],
) -> None:
    """Подставные карта и карточки: `cards` — номер → текст строки «Зависит от»."""
    (tmp_path / "ROADMAP.md").write_text(roadmap, encoding="utf-8")
    tasks = tmp_path / "tasks"
    tasks.mkdir()
    for number, depends in cards.items():
        (tasks / f"T-{number}-fake.md").write_text(
            f"# T-{number}. Подставная\n\n**Артефакт:** `x.py`\n"
            f"**Зависит от:** {depends}\n\n## Контракт\n",
            encoding="utf-8",
        )
    monkeypatch.setattr(refs, "ROADMAP", tmp_path / "ROADMAP.md")
    monkeypatch.setattr(refs, "TASKS", tasks)
    monkeypatch.setattr(refs, "ROOT", tmp_path)


def test_dependency_cycle_is_one_problem_listing_members(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_tree(
        tmp_path,
        monkeypatch,
        "### M1. Веха\n\n**Задачи:** T-001, T-002.\n",
        {"001": "T-002", "002": "T-001"},
    )
    problems = refs.check_dependencies()
    # Одна проблема: цикл. Нарушение порядка внутри цикла — следствие, не отдельная ошибка.
    assert len(problems) == 1
    assert "цикл" in problems[0].message
    assert "T-001" in problems[0].message and "T-002" in problems[0].message


def test_free_text_dependency_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_tree(
        tmp_path,
        monkeypatch,
        "**Задачи:** T-001.\n",
        {"001": "порт `CatalogRepository` уже описан"},
    )
    # H-070: было предупреждением «для карточек, писавшихся до проверки»; к
    # 29.11.2026 не срабатывало, новая карточка без перечня — дефект порядка волн.
    problems = refs.check_dependencies()
    assert len(problems) == 1
    assert problems[0].where == "tasks/T-001-fake.md:4"
    assert "Зависит от" in problems[0].message
    assert problems[0].render().startswith("tasks/T-001-fake.md:4: ")


# --- H-014: у каждой задачи открытой вехи есть карточка (F-031) ---


OPEN_ROADMAP = (
    "### M2. Сквозной прогон\n\n**Задачи:** T-030, T-031,\nT-013, T-017.\n\n"
    "### M4. Ширина этапов\n\n**Задачи:** T-003, T-037-T-041, остальные планы, 50 товаров.\n"
)
