"""PRD как данные: каталог `prd/`, поля `prd.md`, журнал, `prd.py new/list/check` (H-154).

Харнесс 3.0 (ADR-0059) делает единицей работы PRD — каталог, который пишут
продакт, тимлид и все роли журналом. Формат читают машины (диспетчер, доска,
`prd.py move`), поэтому закреплено:

* `new` заводит каталог из трёх файлов, номер — из резерва доски, строка —
  в конец `ORDER`, и заведённое сразу проходит `check`;
* `check` ловит каждый класс ошибки формата карточки (п. 6) и называет путь и
  поле;
* предел длины, обязательность и значения — один перечень `FIELDS`: шаблон и
  проверка читают его, подмена перечня видна обоим (Н16);
* шаг `verify` подключён, `prd/` репозитория проходит `check` молча.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]

prd = tool("tools/prd.py")
model = tool("tools/prd_model.py")
board = tool("tools/board.py")

CONFIG = """[docs]
roadmap = "product/roadmap.md"
tasks = "tasks"
handoff = "docs/handoff"
findings = "docs/FINDINGS.md"
ideas = "docs/harness-ideas.md"
backlogs = []

[registry]
dir = "docs/decisions"
stale_days = 7

[board]
dir = ".claude/board"
serve_port = 49256

[prd]
dir = "prd"

[git]
implementation_commit = "tools/check_handoff.py:COMMIT_TASK_RE"
"""
"""Настройки временного дерева: каталог PRD — `prd/`."""

DAY = date(2026, 12, 9)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """Пустое дерево с PRD: настройки, `ORDER` и шаблон, без каталогов PRD."""
    _write(tmp_path / ".harness" / "config.toml", CONFIG)
    _write(tmp_path / "prd" / "ORDER", "# порядок беклога\n")
    _write(tmp_path / "prd" / "TEMPLATE.md", model.render_template())
    return tmp_path


def _counter(start: int = 1) -> Any:
    numbers = iter(range(start, 1000))
    return lambda: f"PRD-{next(numbers):03d}"


def _new(tree: Path, title: str = "Заказчик видит смету", kind: str = "продукт") -> Path:
    path: Path = prd.new(tree, title, kind, today=DAY, reserve=_counter())
    return path


def _rendered(tree: Path) -> str:
    return "\n".join(problem.render() for problem in prd.check(tree))


def _set(path: Path, name: str, value: str) -> None:
    """Значение поля-строки `prd.md`."""
    lines = path.read_text(encoding="utf-8").splitlines()
    head = f"**{name}:**"
    index = next(i for i, line in enumerate(lines) if line.startswith(head))
    lines[index] = f"{head} {value}".rstrip()
    if name == "Название":
        # Заголовок `# PRD-NNN. Название` сверяется с полем — правится вместе.
        lines[0] = f"{lines[0].split('. ', 1)[0]}. {value}"
    _write(path, "\n".join(lines) + "\n")


def _approved(path: Path) -> None:
    """Заполнить поля «для R4D» продуктового PRD и перевести его в R4D."""
    _set(path, "Статус", "R4D (2026-12-10)")
    _set(path, "Одобрение владельца", "2026-12-10, «делаем»")
    _set(path, "Запуск", "сразу")
    _set(path, "Автодеплой", "нет")
    _set(path, "Проблема", "Заказчик не видит итог закупки")
    _set(path, "Пользовательская история", "Открываю проект и вижу смету")
    text = path.read_text(encoding="utf-8").replace(
        "| --- | --- | --- |\n", "| --- | --- | --- |\n| смета видна | тест | так |\n", 1
    )
    _write(path, text)


def _moved(path: Path, target: str, role: str = "product") -> None:
    """Запись журнала и отметка перехода, как их оставил бы `prd.py move`: статус
    дальше IDEA без отметки — ошибка `check` (H-170)."""
    journal = path / "journal.md"
    entry = (
        f"\n## 2026-12-10 — {role}\n\n**Сделано:** переход\n"
        "**Заметки для следующей роли:** нет\n**Пересечения с другими PRD:** нет\n"
        "**Действия владельца:** нет\n**Оценки уроков:** нет\n"
        f"**Переход:** IDEA (черновик) → {target} — {role}, 2026-12-10\n"
    )
    _write(journal, journal.read_text(encoding="utf-8") + entry)


# --- new (критерий приёмки, строка 1) ------------------------------------------------


def test_new_creates_directory_files_and_order_line(tree: Path) -> None:
    desk = board.Board(base=tree / "board", root=tree)
    path = prd.new(
        tree, "Заказчик видит смету", "продукт", today=DAY, reserve=lambda: desk.reserve("PRD")
    )
    assert path == tree / "prd" / "PRD-001-zakazchik-vidit-smetu"
    assert sorted(child.name for child in path.iterdir()) == ["design.md", "journal.md", "prd.md"]
    doc = model.parse_prd((path / "prd.md").read_text(encoding="utf-8"))
    assert doc.lines["Номер"] == "PRD-001"
    assert doc.lines["Тип"] == "продукт"
    assert doc.status == "IDEA" and doc.status_date == "2026-12-09"
    assert doc.lines["Этап IDEA"] == "черновик"
    assert (tree / "prd" / "ORDER").read_text(encoding="utf-8").splitlines()[-1] == "PRD-001"
    # Номер — из резерва доски: следующий не повторяет занятый каталогом.
    second = prd.new(tree, "Второй", "харнесс", today=DAY, reserve=lambda: desk.reserve("PRD"))
    assert second.name.startswith("PRD-002-")
    assert prd.check(tree) == []


def test_list_follows_order_and_filters(tree: Path) -> None:
    first = _new(tree, "Первый")
    prd.new(tree, "Второй", "исправление", today=DAY, reserve=_counter(2))
    _write(tree / "prd" / "ORDER", "PRD-002\nPRD-001\n")
    _approved(first / "prd.md")
    assert prd.listing(tree) == [
        "PRD-002 — Второй — IDEA (черновик) — 2026-12-09",
        "PRD-001 — Первый — R4D — 2026-12-10",
    ]
    assert prd.listing(tree, status="R4D") == ["PRD-001 — Первый — R4D — 2026-12-10"]
    assert prd.listing(tree, kind="исправление") == [
        "PRD-002 — Второй — IDEA (черновик) — 2026-12-09"
    ]


# --- check: каждый класс ошибки (критерий приёмки, строка 2) -------------------------


def test_unknown_field_is_named_with_path(tree: Path) -> None:
    path = _new(tree) / "prd.md"
    _write(
        path,
        path.read_text(encoding="utf-8").replace("**Запуск:**", "**Срок:** завтра\n**Запуск:**"),
    )
    out = _rendered(tree)
    assert "prd/PRD-001-zakazchik-vidit-smetu/prd.md: Срок — неизвестное поле" in out, out


def test_required_field_empty_for_status(tree: Path) -> None:
    path = _new(tree) / "prd.md"
    _set(path, "Статус", "R4D (2026-12-10)")
    out = _rendered(tree)
    for name in ("Одобрение владельца", "Запуск", "Автодеплой", "Проблема", "DoD"):
        assert f"prd.md: {name} — обязательно (для R4D) и пусто при статусе R4D" in out, out
    _approved(path)
    _moved(path.parent, "R4D")
    assert prd.check(tree) == [], _rendered(tree)


def test_rejected_needs_a_comment(tree: Path) -> None:
    path = _new(tree) / "prd.md"
    _set(path, "Статус", "REJECTED (2026-12-10)")
    assert "Комментарий к статусу — обязательно" in _rendered(tree)
    _set(path, "Комментарий к статусу", "владелец: не нужно")
    _moved(path.parent, "REJECTED")
    assert prd.check(tree) == [], _rendered(tree)


def test_number_field_must_match_directory(tree: Path) -> None:
    path = _new(tree) / "prd.md"
    _set(path, "Номер", "PRD-002")
    assert "Номер — «PRD-002» расходится с именем каталога PRD-001" in _rendered(tree)


def test_journal_entries_are_parsed_and_checked(tree: Path) -> None:
    journal = _new(tree) / "journal.md"
    entry = (
        "\n## 2026-12-09 — продакт\n\n"
        "**Сделано:** завёл PRD\n"
        "и описал проблему\n"
        "**Заметки для следующей роли:** нет\n"
        "**Пересечения с другими PRD:** нет\n"
        "**Действия владельца:** нет\n"
        "**Оценки уроков:** нет\n"
    )
    _write(journal, journal.read_text(encoding="utf-8") + entry)
    assert prd.check(tree) == [], _rendered(tree)
    entries, errors = model.parse_journal(journal.read_text(encoding="utf-8"))
    assert errors == []
    assert [(e.date, e.role) for e in entries] == [("2026-12-09", "продакт")]
    assert entries[0].fields["Сделано"] == "завёл PRD и описал проблему"
    _write(journal, journal.read_text(encoding="utf-8") + "\n## вчера тимлид\n\n**Итог:** x\n")
    out = _rendered(tree)
    assert "не «## ГГГГ-ММ-ДД — роль»" in out and "Итог" in out, out


# --- один перечень полей (критерий приёмки, строка 3) --------------------------------


def test_template_and_check_read_one_field_list(
    tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _new(tree) / "prd.md"
    _set(path, "Название", "я" * 11)
    assert prd.check(tree) == [], _rendered(tree)
    narrowed = tuple(
        model.Field(**{**spec.__dict__, "limit": 10}) if spec.name == "Название" else spec
        for spec in model.FIELDS
    )
    monkeypatch.setattr(model, "FIELDS", narrowed)
    # Подмена перечня видна и проверке, и шаблону: оба — из `FIELDS`.
    assert "| Название | строка | всегда | ≤ 10 символов |" in model.render_template()
    out = _rendered(tree)
    assert "Название — длина 11 символов, предел 10" in out, out
    assert "TEMPLATE.md — шаблон расходится с перечнем полей" in out, out


# --- verify и репозиторий (критерий приёмки, строки 4–5) -----------------------------


def test_repository_prd_passes_check_silently(capsys: pytest.CaptureFixture[str]) -> None:
    assert prd.main(["--root", str(ROOT), "check"]) == 0
    assert capsys.readouterr().out == ""
