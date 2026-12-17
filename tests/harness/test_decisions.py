"""Реестр решений и вопросов владельцу `Q-NNN` (H-108) — на временном дереве.

Команда пишет файлы, бронирует номера и читает историю git, поэтому каждый
сценарий идёт в настоящем репозитории во временном каталоге: настройки
`.harness/config.toml`, карточки `tasks/`, каталог реестра. Номера `Q` в дереве
проекта тесты не заводят.
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))


decisions = tool("tools/decisions.py")
tree_state = tool("tools/tree_state.py")
check_handoff = tool("tools/check_handoff.py")

TODAY = date(2026, 12, 4)
REGISTRY = "docs/decisions"

CONFIG = f"""[docs]
roadmap = "product/roadmap.md"
tasks = "tasks"
handoff = "docs/handoff"
findings = "docs/FINDINGS.md"
ideas = "docs/harness-ideas.md"
backlogs = []

[registry]
dir = "{REGISTRY}"
stale_days = 7

[board]
dir = ".claude/board"
serve_port = 49256

[git]
implementation_commit = "tools/commit_re.py:COMMIT_TASK_RE"
"""
"""Настройки временного дерева. Признак коммита реализации — ссылкой на модуль
дерева, как у проекта; модуль пишется из выражения `check_handoff` (один
признак, Н16)."""


def _git(root: Path, *args: str) -> str:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(
        {
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
        }
    )
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=60,
    )
    return result.stdout.strip()


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _commit_all(root: Path, message: str) -> None:
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """Дерево на `main`: настройки, карточки T-001 и H-002 (её «Источник» называет
    Q-001), пустой каталог реестра."""
    root = tmp_path / "repo"
    _write(root / ".harness" / "config.toml", CONFIG)
    _write(
        root / "tools" / "commit_re.py",
        f"import re\nCOMMIT_TASK_RE = re.compile({check_handoff.COMMIT_TASK_RE.pattern!r})\n",
    )
    _write(root / "tasks" / "T-001-first.md", "# T-001. Первая\n\n**Источник:** план\n")
    _write(
        root / "tasks" / "H-002-second.md",
        "# H-002. Вторая\n\n**Статус:** в очереди\n**Источник:** ответ владельца\n"
        "по Q-001 (реестр)\n**Артефакт:** tools/x.py\n",
    )
    _write(root / ".gitignore", ".claude/\n")
    (root / REGISTRY).mkdir(parents=True)
    _write(root / REGISTRY / "README.md", "# Реестр\n")
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "core.autocrlf", "false")
    _git(root, "config", "commit.gpgsign", "false")
    _git(root, "config", "core.hooksPath", ".no-hooks")
    _commit_all(root, "base")
    return root


def _add_question(root: Path, **extra: Any) -> Path:
    params: dict[str, Any] = {
        "source": "docs/harness2/architecture.md, «Гант»",
        "blocks": "H-002",
        "task": "H-108",
        "session": "0b6371a7",
        "agent": "harness",
        "today": TODAY,
    }
    params.update(extra)
    path: Path = decisions.add(
        root,
        "вопрос",
        "Какая ось времени у диаграммы? Варианты: недели — дёшево; дни — дорого.",
        **params,
    )
    return path


# --- команды ------------------------------------------------------------------------


def test_add_writes_a_record_with_every_field(tree: Path) -> None:
    path = _add_question(tree)
    assert path.parent == tree / REGISTRY
    assert path.name.startswith("Q-001-")
    record = decisions.parse(path)
    assert record.number == "Q-001"
    assert list(record.fields) == list(decisions.FIELDS)
    assert record.fields["Вид"] == "вопрос"
    assert record.fields["Статус"] == "открыт"
    assert record.fields["Задан"] == "2026-12-04, H-108 (сессия 0b6371a7, агент harness)"
    assert record.fields["Блокирует"] == "H-002"
    assert record.fields["Умолчание"] == "нет — ждём"
    assert record.fields["Ответ владельца"] == "нет"
    assert record.fields["Реализация"] == "нет"
    assert "недели — дёшево" in record.essence
    assert record.title == "Какая ось времени у диаграммы?"
    assert decisions.check(tree) == []


def test_add_takes_the_next_free_number(tree: Path) -> None:
    assert _add_question(tree).name.startswith("Q-001-")
    assert _add_question(tree).name.startswith("Q-002-")


def test_answer_sets_words_and_status_and_keeps_manual_lines(tree: Path) -> None:
    path = _add_question(tree)
    text = path.read_text(encoding="utf-8")
    manual = "Ручная заметка владельца — должна пережить команду."
    path.write_text(text + "\n" + manual + "\n", encoding="utf-8", newline="\n")
    record = decisions.answer(tree, "Q-001", "недели", date(2026, 12, 6))
    assert record.status == "отвечен (2026-12-06)"
    assert record.fields["Ответ владельца"] == "«недели» (2026-12-06)"
    assert manual in path.read_text(encoding="utf-8")
    assert decisions.check(tree) == []
    with pytest.raises(decisions.RegistryError, match="уже"):
        decisions.answer(tree, "Q-001", "дни")


def test_implement_withdraw_and_default_change_the_record(tree: Path) -> None:
    _add_question(tree)
    record = decisions.implement(tree, "Q-001", "T-001")
    assert record.fields["Реализация"] == "T-001"
    record = decisions.implement(tree, "Q-001", "H-002")
    assert record.fields["Реализация"] == "T-001, H-002"
    with pytest.raises(decisions.RegistryError, match="T-404"):
        decisions.implement(tree, "Q-001", "T-404")

    second = _add_question(tree, default="недели")
    record = decisions.accept_default(tree, "Q-002", date(2026, 12, 12))
    assert record.status == "принято умолчание (2026-12-12)"
    assert decisions.parse(second).status == record.status

    _add_question(tree)
    with pytest.raises(decisions.RegistryError, match="умолчания нет"):
        decisions.accept_default(tree, "Q-003")
    record = decisions.withdraw(tree, "Q-003", "вопрос снят планом", TODAY)
    assert record.status == "снят — вопрос снят планом (2026-12-04)"
    record = decisions.implement(tree, "Q-003", not_needed="снят")
    assert record.fields["Реализация"] == "не требуется — снят"
    assert decisions.check(tree) == []


# --- снятие разом и темы продукта (H-157) ----------------------------------------------

REASON3 = "переезд на Харнесс 3.0 (ADR-0059, Р7)"
"""Причина, с которой реестр проекта снят при переезде на 3.0 (H-157)."""

STATUS_LINE = "**Статус:**"


TOPICS = ROOT / "docs" / "harness3" / "q-topics.md"
TOPIC_ROW_RE = decisions.re.compile(r"^\|\s*(Q-\d{3})\s*\|(.+?)\|\s*(T-\d{3}|—)\s*\|")


# --- поиск, список, показ -------------------------------------------------------------


# --- проверка формата -----------------------------------------------------------------

GOOD = """# Q-005. Образец

**Вид:** вопрос
**Статус:** открыт
**Задан:** 2026-12-01, T-001
**Блокирует:** ничего
**Умолчание:** нет — ждём
**Источник:** отчёт T-001
**Ответ владельца:** нет
**Реализация:** нет

## Суть

Вопрос.
"""

BROKEN: dict[str, tuple[str, str, str]] = {
    "нет поля": ("**Умолчание:** нет — ждём\n", "", "нет поля «Умолчание»"),
    "вид": ("**Вид:** вопрос", "**Вид:** просьба", "«Вид»"),
    "статус": ("**Статус:** открыт", "**Статус:** в работе", "«Статус»"),
    "отвечен без ответа": (
        "**Статус:** открыт",
        "**Статус:** отвечен (2026-12-02)",
        "«Ответ владельца» — «нет»",
    ),
    "ответ при открытом": (
        "**Ответ владельца:** нет",
        "**Ответ владельца:** «да» (2026-12-02)",
        "статус «открыт»",
    ),
    "блокирует несуществующую": ("**Блокирует:** ничего", "**Блокирует:** T-404", "T-404"),
    "реализация несуществующая": ("**Реализация:** нет", "**Реализация:** H-404", "H-404"),
    "реализация словами": ("**Реализация:** нет", "**Реализация:** потом", "«Реализация»"),
    "задан без даты": ("**Задан:** 2026-12-01, T-001", "**Задан:** вчера", "«Задан»"),
    "без сути": ("## Суть\n\nВопрос.\n", "", "Суть"),
}


def test_broken_record_names_path_and_field(tree: Path) -> None:
    for case in sorted(BROKEN):
        old, new, expected = BROKEN[case]
        assert old in GOOD, case
        _write(tree / REGISTRY / "Q-005-obrazets.md", GOOD.replace(old, new, 1))
        problems = decisions.check(tree)
        assert problems, case
        rendered = "\n".join(problem.render() for problem in problems)
        assert f"{REGISTRY}/Q-005-obrazets.md" in rendered, rendered
        assert expected in rendered, rendered


def test_foreign_file_and_duplicate_number_caught(tree: Path) -> None:
    _write(tree / REGISTRY / "Q-005-obrazets.md", GOOD)
    _write(tree / REGISTRY / "Q-005-dubl.md", GOOD)
    _write(tree / REGISTRY / "notes.txt", "x")
    rendered = "\n".join(problem.render() for problem in decisions.check(tree))
    assert "уже у" in rendered and "notes.txt" in rendered, rendered


# --- раздел `tasks.py state` -----------------------------------------------------------


def _put(root: Path, number: int, asked: date, blocks: str = "ничего", source: str = "x") -> None:
    """Открытая запись прямо файлом: 500 записей через `add` бронировали бы номера
    доской по одному, а раздел `state` читает только файлы."""
    values = dict.fromkeys(decisions.FIELDS, "нет")
    values.update(
        {
            decisions.F_KIND: decisions.KIND_QUESTION,
            decisions.F_STATUS: decisions.STATUS_OPEN,
            decisions.F_ASKED: asked.isoformat(),
            decisions.F_BLOCKS: blocks,
            decisions.F_DEFAULT: decisions.NO_DEFAULT,
            decisions.F_SOURCE: source,
        }
    )
    text = decisions.render_new(f"Q-{number:03d}", f"Вопрос {number}", values, f"Вопрос {number}?")
    _write(root / REGISTRY / f"Q-{number:03d}-q.md", text)


def test_state_orders_blocking_then_fresh_then_oldest(tree: Path) -> None:
    _put(tree, 1, date(2026, 10, 1))
    _put(tree, 2, date(2026, 12, 1))  # свежая, 3 дн.
    _put(tree, 3, date(2026, 11, 20), blocks="H-002")
    _put(tree, 4, date(2026, 11, 1), blocks="T-001")  # T-001 без статуса «в очереди»
    _put(tree, 5, date(2026, 12, 3))  # свежая, 1 дн.
    lines = decisions.open_lines(tree, TODAY, limit=10)
    numbers = [line.split()[0] for line in lines[1:]]
    assert numbers == ["Q-003", "Q-005", "Q-002", "Q-001", "Q-004"], lines
    assert "свежих (до 7 дн.) — 2" in lines[0], lines[0]


# --- хендофф называет номера реестра ------------------------------------------------------

RECORD = """# Хендофф: итог H-002

**Дата:** 2026-12-04

## Сделано в этой сессии

* Задача: H-002 — вторая.

## Открытые решения владельца

{decisions}

## Следующая задача по карте

нет

## Технические заметки

нет
"""
