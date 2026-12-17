"""Беклоги PRD на доске 3.0 (H-173): данные раздела, удаление PRD, формы сервера.

Критерий карточки: перетаскивание меняет `ORDER` (тест сервера — здесь,
перетаскивание в браузере — `test_board_backlog_browser.py`); фильтр и поиск —
тест данных: у строки есть статус и название, у раздела — перечень статусов с
числами в порядке модели. Удаление — только на временном дереве.

Дерево — синтетическое (урок F-002): свои настройки, свой каталог `prd/`,
карточки со строкой `**PRD:**`.
"""

from __future__ import annotations

import importlib
import json
import sys
import threading
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
for _path in (TOOLS, Path(__file__).resolve().parent):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

prd = tool("tools/prd.py")
model = tool("tools/prd_model.py")
harness_config = tool("tools/harness_config.py")
board_sections = tool("tools/board_sections/__init__.py")
# Помощники запросов и настройки сервера — уже загруженной копией (F-215).
server_tests = importlib.import_module("test_board_server")
server_mod = server_tests.server_mod

CONFIG = server_tests.CONFIG + '\n[prd]\ndir = "prd"\n'
TOKEN = server_tests.TOKEN
DAY = date(2026, 12, 10)

PRDS = (
    # номер, название, тип, статус
    ("PRD-001", "Заказчик видит смету", "продукт", "IDEA"),
    ("PRD-002", "Доска ведёт беклог", "харнесс", "R4D"),
    ("PRD-003", "Ведомость без дублей", "исправление", "IN PROGRESS"),
    ("PRD-004", "План читается с эскиза", "продукт", "R4D"),
    ("PRD-005", "Проверка быстрее вдвое", "харнесс", "READY"),
)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _card(number: str, title: str, status: str, prd_line: str) -> str:
    return (
        f"# {number}. {title}\n\n**Статус:** {status}\n**PRD:** {prd_line}\n\n"
        "## Контракт\n\n**PRD:** PRD-005 — строка раздела, не поле\n"
    )


def make_prds(root: Path) -> None:
    """Каталог `prd/` с пятью PRD трёх типов и карточки со строкой `**PRD:**`."""
    _write(root / "prd" / model.ORDER_FILE, "# Порядок беклога PRD.\n")
    for number, title, kind, status in PRDS:
        made = prd.new(root, title, kind, reserve=lambda n=number: n, today=DAY)
        if status != model.IDEA:
            path = made / model.PRD_FILE
            text = model.set_line(
                path.read_text(encoding="utf-8"), model.F_STATUS, f"{status} ({DAY.isoformat()})"
            )
            _write(path, text)
    _write(
        root / "tasks" / "T-301-smeta.md", _card("T-301", "Смета в рублях", "в очереди", "PRD-001")
    )
    _write(
        root / "tasks" / "H-302-board.md",
        _card("H-302", "Строки беклога", "готово — ветка h/302", "PRD-002, PRD-001"),
    )
    _write(root / "tasks" / "H-303-lost.md", _card("H-303", "Потерянная", "в очереди", "PRD-099"))
    _write(root / "tasks" / "README.md", "# не карточка\n**PRD:** PRD-001\n")


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    _write(root / ".harness" / "config.toml", CONFIG)
    _write(root / "var" / "desk" / "board.html", server_tests.PAGE)
    _write(root / "var" / "desk" / "board-data.js", server_tests.DATA)
    _write(root / "ds" / "tokens.css", "/* тема */\n")
    make_prds(root)
    return root


def _section() -> Any:
    found = {item.name: item for item in board_sections.discover()}
    item = found["backlog"]
    assert item.error is None, item.error
    return item


def _collect(root: Path) -> dict[str, Any]:
    result: dict[str, Any] = _section().collect(root, harness_config.load(root))
    json.dumps(result, ensure_ascii=False)
    return result


def _numbers(result: dict[str, Any], key: str) -> list[str]:
    backlog = next(b for b in result["data"]["backlogs"] if b["key"] == key)
    return [row["number"] for row in backlog["rows"]]


def _order(root: Path) -> list[str]:
    numbers: list[str] = model.read_order(
        (root / "prd" / model.ORDER_FILE).read_text(encoding="utf-8")
    )[0]
    return numbers


# --- данные раздела ------------------------------------------------------------------


def test_section_is_discovered_with_assets() -> None:
    item = _section()
    assert (item.title, item.order) == ("Беклоги PRD", 15)
    assets = TOOLS / "board_assets" / "sections"
    assert (assets / "backlog.js").is_file() and (assets / "backlog.css").is_file()


def test_two_backlogs_follow_order_and_split_by_type(tree: Path) -> None:
    prd.order(tree, "PRD-004", top=True)
    prd.order(tree, "PRD-005", before="PRD-002")
    result = _collect(tree)
    assert [b["key"] for b in result["data"]["backlogs"]] == ["product", "harness"]
    assert [b["title"] for b in result["data"]["backlogs"]] == [
        "Беклог продукта",
        "Беклог харнесса",
    ]
    # Исправление чинит продукт — его строка в беклоге продукта.
    assert _numbers(result, "product") == ["PRD-004", "PRD-001", "PRD-003"]
    assert _numbers(result, "harness") == ["PRD-005", "PRD-002"]
    assert result["data"]["count"] == 5
    assert result["incomplete"] == ["H-303: строка «PRD: PRD-099» — каталога PRD-099 нет"]


def test_expanded_row_lists_cards_of_its_prd(tree: Path) -> None:
    result = _collect(tree)
    rows = {row["number"]: row for backlog in result["data"]["backlogs"] for row in backlog["rows"]}
    assert [card["id"] for card in rows["PRD-001"]["cards"]] == ["H-302", "T-301"]
    first = rows["PRD-001"]["cards"][1]
    assert first == {
        "id": "T-301",
        "title": "Смета в рублях",
        "status": "в очереди",
        "file": "../../tasks/T-301-smeta.md",
    }
    # Строка `**PRD:**` в разделе карточки — не поле: PRD-005 карточек нет.
    assert [card["id"] for card in rows["PRD-002"]["cards"]] == ["H-302"]
    assert rows["PRD-005"]["cards"] == []


def test_order_gaps_and_missing_prd_file_are_incomplete(tree: Path) -> None:
    order = tree / "prd" / model.ORDER_FILE
    text = order.read_text(encoding="utf-8").replace("PRD-002\n", "")
    _write(order, text + "PRD-077\nне номер\n")
    (next((tree / "prd").glob("PRD-003-*")) / model.PRD_FILE).unlink()
    result = _collect(tree)
    assert _numbers(result, "harness") == ["PRD-005", "PRD-002"]
    assert "PRD-002 нет в ORDER — показан в конце беклога" in result["incomplete"]
    assert "PRD-077 стоит в ORDER, каталога нет" in result["incomplete"]
    assert any("«не номер» — не номер PRD-NNN" in line for line in result["incomplete"])
    assert "PRD-003: нет prd.md" in result["incomplete"]
    rows = {r["number"]: r for b in result["data"]["backlogs"] for r in b["rows"]}
    assert rows["PRD-002"]["in_order"] is False
    assert rows["PRD-003"]["shown_status"] == ""


# --- удаление (prd.py) ---------------------------------------------------------------


def test_delete_removes_dir_and_order_line_only(tree: Path) -> None:
    target = next((tree / "prd").glob("PRD-003-*"))
    (target / model.PRD_FILE).chmod(0o444)  # только для чтения — как бывает у git на Windows
    order = prd.delete(tree, "PRD-003")
    assert order == ["PRD-001", "PRD-002", "PRD-004", "PRD-005"]
    assert not target.exists()
    text = (tree / "prd" / model.ORDER_FILE).read_text(encoding="utf-8")
    assert text.startswith("# Порядок беклога PRD.\n")
    assert "PRD-003" not in text
    assert [line.split(" — ")[0] for line in prd.listing(tree)] == order


def test_delete_refuses_unknown_and_malformed(tree: Path) -> None:
    before = (tree / "prd" / model.ORDER_FILE).read_text(encoding="utf-8")
    with pytest.raises(prd.PrdError, match="нет каталога"):
        prd.delete(tree, "PRD-099")
    with pytest.raises(prd.PrdError, match="не номер"):
        prd.delete(tree, "../PRD-001")
    assert (tree / "prd" / model.ORDER_FILE).read_text(encoding="utf-8") == before


# --- формы сервера -------------------------------------------------------------------


@pytest.fixture
def served(tree: Path) -> Iterator[Any]:
    server = server_mod.BoardServer(tree, 0, token=TOKEN)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)


def _post(server: Any, path: str, body: Any, **kwargs: Any) -> tuple[int, dict[str, Any]]:
    status, _headers, data = server_tests._request(server, "POST", path, body, **kwargs)
    return status, json.loads(data)


def test_order_form_writes_order(served: Any, tree: Path) -> None:
    status, data = _post(served, "/api/prd-order", {"number": "PRD-004", "before": "PRD-001"})
    assert status == 200, data
    assert data["order"] == ["PRD-004", "PRD-001", "PRD-002", "PRD-003", "PRD-005"]
    assert _order(tree) == data["order"]
    status, data = _post(served, "/api/prd-order", {"number": "PRD-001", "after": "PRD-005"})
    assert status == 200 and _order(tree)[-1] == "PRD-001"
    status, data = _post(served, "/api/prd-order", {"number": "PRD-005", "top": True})
    assert status == 200 and _order(tree)[0] == "PRD-005"


def test_delete_form_requires_confirmation(served: Any, tree: Path) -> None:
    for body in ({"number": "PRD-002"}, {"number": "PRD-002", "confirm": "PRD-001"}):
        status, data = _post(served, "/api/prd-delete", body)
        assert status == 400 and "не подтверждено" in data["error"]
    assert next((tree / "prd").glob("PRD-002-*"), None) is not None
    status, data = _post(served, "/api/prd-delete", {"number": "PRD-002", "confirm": "prd-002"})
    assert status == 200, data
    assert data["order"] == ["PRD-001", "PRD-003", "PRD-004", "PRD-005"]
    assert next((tree / "prd").glob("PRD-002-*"), None) is None
    status, data = _post(served, "/api/prd-delete", {"number": "PRD-002", "confirm": "PRD-002"})
    assert status == 400 and "нет каталога" in data["error"]
