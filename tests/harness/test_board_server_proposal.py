"""Ответ на карточку-предложение харнесса с доски (H-144).

Эпизод: карточек «предложение» больше десяти (H-026…H-103), ответить на них с
доски было нельзя — владелец искал карточку и писал ответ в чат сессии. Путь
сервера `/api/proposal` (`decisions.answer_proposal`): «принять» → карточка
«в очереди», а если реализация уже в основной ветке — «готово» (решение
владельца 7.12.2026), «отклонить» → «закрыта решением владельца — ответ», свой ответ —
статус как был; ответ — запись реестра «решение» со связью в обе стороны.
Карточку не в статусе «предложение» путь не трогает, реестр — тоже.

Дерево, сервер и реестр — временные, из `test_board_server` (Н16: стенд один);
страницу в браузере проверяет `test_board_server_proposal_browser.py`.
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
for _path in (ROOT / "tools", Path(__file__).resolve().parent):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

stand = importlib.import_module("test_board_server")
decisions = stand.decisions
sources = tool("tools/check_harness_sources.py")

tree = stand.tree
projects = stand.projects
served = stand.served

TODAY = stand.TODAY

PROPOSAL = (
    "# H-012. Предложенная\n\n"
    "**Статус:** предложение (правка `CLAUDE.md`; содержание\n"
    "принято владельцем — слияние делает человек)\n"
    "**Источник:** находка F-001 — эпизод\n"
    "продолжение источника\n"
    "**Зависит от:** ничего\n\n## Контракт\n\nТекст.\n"
)
QUEUED = (
    "# H-013. Очередная\n\n**Статус:** в очереди\n"
    "**Источник:** находка F-002\n**Зависит от:** ничего\n"
)
SOURCE_FIRST = (
    "# H-014. Источник выше статуса\n\n"
    "**Источник:** находка F-003\n**Статус:** предложение\n**Зависит от:** ничего\n"
)


@pytest.fixture
def cards(tree: Path) -> Path:
    stand._write(tree / "tasks" / "H-012-proposal.md", PROPOSAL)
    stand._write(tree / "tasks" / "H-013-queued.md", QUEUED)
    stand._write(tree / "tasks" / "H-014-source-first.md", SOURCE_FIRST)
    stand._registry_tree(tree)
    return tree


def _post(server: Any, **body: Any) -> tuple[int, dict[str, Any]]:
    status, _headers, data = stand._request(server, "POST", "/api/proposal", body)
    return status, json.loads(data)


def _card(root: Path, name: str) -> str:
    return (root / "tasks" / name).read_text(encoding="utf-8")


def _records(root: Path) -> list[Any]:
    return list(decisions.Registry.open(root).records())


def test_accept_queues_card_and_records_decision(served: Any, cards: Path) -> None:
    status, data = _post(served, card="h-012", action="accept", words="берём, но после H-013")
    assert status == 200, data
    assert data["ok"] is True and data["card"] == "H-012"
    assert data["card_status"] == "в очереди"
    record = decisions.Registry.open(cards).find(data["number"])
    assert record.kind == "решение"
    assert record.status == "отвечен (2026-12-05)"
    assert data["answer"] == record.fields["Ответ владельца"]
    assert record.fields["Ответ владельца"] == (
        "«Принять предложение H-012: берём, но после H-013» (2026-12-05)"
    )
    # Связь в обе стороны: «Реализация» записи и номер записи в «Источнике» карточки.
    assert record.fields["Реализация"] == "H-012"
    text = _card(cards, "H-012-proposal.md")
    assert "**Статус:** в очереди\n**Источник:** находка F-001" in text
    assert "принято владельцем — слияние" not in text, "продолжение статуса заменено целиком"
    note = f"Решение владельца с доски — {record.number} (2026-12-05): принято в очередь."
    assert f"продолжение источника\n{note}\n**Зависит от:** ничего" in text
    assert decisions.back_references(decisions.Registry.open(cards), record.number)
    # Карточка в очереди с ответом владельца в источнике проходит проверку H-072.
    assert sources.check(cards) == []
    assert decisions.check(cards) == []


def test_reject_closes_card_with_answer(served: Any, cards: Path) -> None:
    status, data = _post(served, card="H-012", action="reject", words="не нужно: дублирует H-013")
    assert status == 200, data
    number = data["number"]
    expected = f"закрыта решением владельца — не нужно: дублирует H-013 ({number}, 2026-12-05)"
    assert data["card_status"] == expected
    assert f"**Статус:** {expected}\n" in _card(cards, "H-012-proposal.md")
    record = decisions.Registry.open(cards).find(number)
    assert record.fields["Реализация"] == "не требуется — предложение H-012 отклонено"
    assert decisions.check(cards) == []


def test_own_answer_keeps_status_and_records_words(served: Any, cards: Path) -> None:
    before = _card(cards, "H-012-proposal.md")
    status, data = _post(served, card="H-012", action="own", words="сначала замер, потом решу")
    assert status == 200, data
    assert data["card_status"].startswith("предложение (правка")
    text = _card(cards, "H-012-proposal.md")
    status_block = before.split("**Источник:**")[0]
    assert text.startswith(status_block), "статус не меняется"
    assert f"{data['number']} (2026-12-05): свой ответ, статус не менялся." in text
    record = decisions.Registry.open(cards).find(data["number"])
    assert record.fields["Ответ владельца"] == "«сначала замер, потом решу» (2026-12-05)"
    assert record.fields["Реализация"] == "H-012"


@pytest.mark.parametrize(
    ("body", "reason"),
    [({"card": "H-013", "action": "accept"}, "не «предложение»")],
)
def test_refusal_touches_no_file(
    served: Any, cards: Path, body: dict[str, Any], reason: str
) -> None:
    files = {path: path.read_bytes() for path in (cards / "tasks").iterdir()}
    count = len(_records(cards))
    status, data = _post(served, **body)
    assert status == 400, data
    assert data["ok"] is False and reason in data["error"], data["error"]
    assert {path: path.read_bytes() for path in (cards / "tasks").iterdir()} == files
    assert len(_records(cards)) == count


def _commit(root: Path, *args: str) -> None:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=root,
        check=True,
        capture_output=True,
        env=env,
    )


def test_accept_of_delivered_proposal_marks_done(served: Any, cards: Path) -> None:
    """Решение владельца 7.12.2026: реализация уже в основной ветке — «Принять»
    ставит «готово» (сделанное ждало одобрения), а не «в очереди»."""
    _commit(cards, "commit", "-q", "--allow-empty", "-m", "feat(H-012): реализация")
    status, data = _post(served, card="H-012", action="accept")
    assert status == 200, data
    assert data["card_status"] == "готово"
    text = _card(cards, "H-012-proposal.md")
    assert "**Статус:** готово\n**Источник:**" in text
    assert "принято, реализация уже в основной ветке (" in text
    record = decisions.Registry.open(cards).find(data["number"])
    assert record.fields["Реализация"] == "H-012"
    assert "итог — статус карточки — «готово»" in record.fields["Источник"]
    assert sources.check(cards) == []
    assert decisions.check(cards) == []
