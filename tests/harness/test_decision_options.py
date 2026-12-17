"""Варианты ответа в реестре и ответ одним действием с доски (H-141).

Раздел `## Варианты` записи (`decisions.py add --option`, `check`, разбор),
путь сервера `/api/decide` (вариант, свой ответ, умолчание, подтвердить и
оспорить допущение, отказ на закрытой записи) и данные раздела доски
(`options`, `actions`, строка неполноты). Дерево, сервер и ящики — временные,
из `test_board_server` (Н16: стенд один); реестр проекта тесты не трогают.
Страницу в браузере проверяет `test_board_server_decide_browser.py`.
"""

from __future__ import annotations

import importlib
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
for _path in (ROOT / "tools", Path(__file__).resolve().parent):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

# Стенд сервера — уже загруженной копией (F-215): фикстуры `tree`, `projects`,
# `served` и помощники запроса — оттуда.
stand = importlib.import_module("test_board_server")
decisions = stand.decisions
section = tool("tools/board_sections/decisions.py")
harness_config = tool("tools/harness_config.py")

tree = stand.tree
projects = stand.projects
served = stand.served

SESSION = stand.SESSION
AGENT = stand.AGENT
TODAY = stand.TODAY
OPTIONS = ("А. Недели — цена: дёшево, грубо", "Б. Дни — цена: вдвое дольше сборка")


def _question(root: Path, *, options: tuple[str, ...] = OPTIONS, default: str | None = None) -> str:
    path = decisions.add(
        root,
        "вопрос",
        "Какая ось времени у диаграммы?",
        source="план",
        blocks="H-002",
        task="H-002",
        session=SESSION,
        agent=AGENT,
        default=default,
        options=options,
        today=date(2026, 12, 4),
    )
    match = decisions.FILE_RE.match(path.name)
    assert match
    return str(match.group(1))


def _assumption(root: Path) -> str:
    path = decisions.add(
        root,
        "допущение",
        "Ось — недели, чтобы не стоять.",
        source="план",
        task="H-002",
        session=SESSION,
        default="недели",
        today=date(2026, 12, 4),
    )
    match = decisions.FILE_RE.match(path.name)
    assert match
    return str(match.group(1))


def _decide(server: Any, **body: Any) -> tuple[int, dict[str, Any]]:
    status, _headers, data = stand._request(server, "POST", "/api/decide", body)
    return status, json.loads(data)


def _mail(root: Path) -> list[dict[str, Any]]:
    path = stand._box(root) / f"{SESSION}.jsonl"
    if not path.is_file():
        return []
    messages: list[dict[str, Any]] = stand._messages(root)
    return messages


# --- раздел «Варианты» ----------------------------------------------------------------


def test_add_writes_options_section_and_check_accepts_it(tree: Path) -> None:
    stand._registry_tree(tree)
    number = _question(tree)
    record = decisions.Registry.open(tree).find(number)
    assert "## Варианты\n\n- А. Недели — цена: дёшево, грубо\n- Б. Дни" in record.text
    options, errors = decisions.record_options(record)
    assert errors == []
    assert [(o.key, o.text, o.cost) for o in options] == [
        ("А", "Недели", "дёшево, грубо"),
        ("Б", "Дни", "вдвое дольше сборка"),
    ]
    assert record.essence == "Какая ось времени у диаграммы?"
    assert decisions.check(tree) == []


BROKEN = {
    "не по форме": ("- Б. Дни — цена: вдвое дольше сборка", "- Б) Дни, дорого"),
    "без цены": ("- Б. Дни — цена: вдвое дольше сборка", "- Б. Дни"),
    "не пункт списка": ("- Б. Дни — цена: вдвое дольше сборка", "Б. Дни — цена: дорого"),
    "повтор ключа": ("- Б. Дни", "- А. Дни"),
    "один вариант": ("- Б. Дни — цена: вдвое дольше сборка\n", ""),
    "пустой раздел": (
        "- А. Недели — цена: дёшево, грубо\n- Б. Дни — цена: вдвое дольше сборка\n",
        "",
    ),
}


def test_broken_options_section_is_a_check_error(tree: Path) -> None:
    for case in sorted(BROKEN):
        stand._registry_tree(tree)
        number = _question(tree)
        path = decisions.Registry.open(tree).find(number).path
        old, new = BROKEN[case]
        text = path.read_text(encoding="utf-8")
        assert old in text, case
        path.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")
        rendered = "\n".join(problem.render() for problem in decisions.check(tree))
        assert f"{path.name}: раздел «## Варианты»" in rendered, (case, rendered)


@pytest.mark.parametrize(
    ("kind", "options", "expected"),
    [("допущение", OPTIONS, "только у вопроса")],
)
def test_add_refuses_bad_options(tree: Path, kind: str, options: Any, expected: str) -> None:
    stand._registry_tree(tree)
    with pytest.raises(decisions.RegistryError, match=expected):
        decisions.add(tree, kind, "Суть.", source="план", default="x", options=options)
    assert not list((tree / "docs" / "decisions").glob("Q-*.md"))


# --- ответ одним действием ------------------------------------------------------------


def test_accept_default_closes_question(served: Any, tree: Path) -> None:
    stand._registry_tree(tree)
    number = _question(tree, default="берём недели")
    status, reply = _decide(served, number=number, action="default")
    assert status == 200, reply
    assert reply["status"] == "принято умолчание (2026-12-05)" and reply["answer"] is None
    assert decisions.Registry.open(tree).find(number).status == "принято умолчание (2026-12-05)"
    [message] = _mail(tree)
    assert "принял умолчание" in message["text"] and "берём недели" in message["text"]


def test_assumption_confirm_and_dispute(served: Any, tree: Path) -> None:
    stand._registry_tree(tree)
    confirmed = _assumption(tree)
    disputed = _assumption(tree)
    status, reply = _decide(served, number=confirmed, action="confirm")
    assert status == 200, reply
    assert reply["status"] == "принято умолчание (2026-12-05)"
    path = decisions.Registry.open(tree).find(disputed).path
    before = path.read_bytes()
    status, reply = _decide(served, number=disputed, action="dispute", words="  ")
    assert status == 400 and "возражения" in reply["error"]
    assert path.read_bytes() == before
    status, reply = _decide(served, number=disputed, action="dispute", words="дни, а не недели")
    assert status == 200, reply
    assert reply["status"] == "отвечен (2026-12-05)"
    assert reply["answer"] == "«Оспорено: дни, а не недели» (2026-12-05)"
    confirm_message, dispute_message = _mail(tree)
    assert "подтвердил допущение" in confirm_message["text"]
    assert "оспорил допущение" in dispute_message["text"]
    assert "дни, а не недели" in dispute_message["text"]
    assert dispute_message["reply_to"] == disputed


@pytest.mark.parametrize(
    ("make", "body", "expected"),
    [("question", {"action": "confirm"}, "не из")],
)
def test_action_must_fit_the_kind(
    served: Any, tree: Path, make: str, body: dict[str, str], expected: str
) -> None:
    stand._registry_tree(tree)
    number = _question(tree) if make == "question" else _assumption(tree)
    path = decisions.Registry.open(tree).find(number).path
    before = path.read_bytes()
    status, reply = _decide(served, number=number, **body)
    assert status == 400 and expected in reply["error"], reply
    assert path.read_bytes() == before


# --- данные раздела доски ---------------------------------------------------------------
