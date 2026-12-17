"""Раздел «Беклоги PRD» доски 3.0 (H-173): беклог продукта и беклог харнесса.

Проект Roomtie Harness 3.0 (`docs/harness3/architecture.md`, «Доска 3.0»,
решение Р8). Эпизод: порядок работ жил в дорожной карте и таблицах волн вех,
владелец менял приоритет словами в сессии, а не на доске. Теперь порядок —
файл `prd/ORDER` (H-154), и раздел показывает его как есть:

* **два беклога** — PRD типа «харнесс» и все прочие (продукт и исправление:
  исправление чинит продукт). Строка — номер, название, статус (у IDEA — с
  этапом), дата статуса; порядок — `ORDER`, каталоги вне `ORDER` — следом, по
  номеру (`prd.rows`: тот же порядок, что печатает `prd.py list`, Н16);
* **раскрытие строки** — карточки `T-`/`H-`, чья строка `**PRD:**` называет этот
  номер (H-161): номер, название, статус, ссылка на файл;
* **ссылки** — `file` (путь `prd.md` от каталога доски: режим `file://`) и
  `serve` (адрес сервера ввода `/prd/PRD-NNN`: режим сервера);
* **фильтр статуса** — перечень `statuses` (статусы модели по порядку
  `prd_model.STATUSES`, у каждого — число строк); поиск — поиск ядра доски по
  тексту строки.

Перетаскивание пишет `ORDER`, удаление — каталог и строку `ORDER`: оба — через
сервер ввода (`tools/board_server.py`, `/api/prd-order`, `/api/prd-delete`),
функциями `prd.order` и `prd.delete`; раздел только читает.

Неполнота (Н12): каталога PRD нет, ошибки строк `ORDER`, номер `ORDER` без
каталога, каталог вне `ORDER`, нет `prd.md`, строка `**PRD:**` карточки с
номером без каталога.

Только stdlib: пакет разделов импортирует асинхронный хук `board_refresh.py`.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import prd
import prd_model as model

NAME = "backlog"
TITLE = "Беклоги PRD"
ORDER = 15

PRODUCT, HARNESS = "product", "harness"
BACKLOGS: tuple[tuple[str, str], ...] = (
    (PRODUCT, "Беклог продукта"),
    (HARNESS, "Беклог харнесса"),
)
"""Беклоги в порядке показа: ключ (`data-backlog` страницы) и заголовок."""

SERVE_PREFIX = "/prd/"
"""Адрес `prd.md` у сервера ввода: `/prd/PRD-NNN` (`board_server.py`)."""

CARD_NAME_RE = re.compile(r"^([TH]-\d{3})\b.*\.md$")
CARD_TITLE_RE = re.compile(r"^#\s+([TH]-\d{3})\.\s*(.+?)\s*$")
PRD_NUMBER_RE = re.compile(r"\bPRD-\d{3}\b")
F_PRD = "PRD"
F_CARD_STATUS = "Статус"


def backlog_of(kind: str) -> str:
    """Беклог типа PRD: «харнесс» — харнесса, прочее — продукта."""
    return HARNESS if kind == model.TYPE_HARNESS else PRODUCT


def scan_cards(tasks: Path) -> dict[str, list[dict[str, str]]]:
    """Карточки каталога задач по номеру PRD их строки `**PRD:**`.

    Поля — до первого раздела `## ` (форма полей карточки и `prd.md` одна —
    `prd_model.FIELD_RE`). Внутри PRD — по номеру карточки."""
    linked: dict[str, list[dict[str, str]]] = {}
    if not tasks.is_dir():
        return linked
    for path in sorted(tasks.glob("*.md")):
        match = CARD_NAME_RE.match(path.name)
        if match is None:
            continue
        title, fields = "", {}
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("## "):
                break
            head = CARD_TITLE_RE.match(line)
            if head and not title:
                title = head.group(2)
                continue
            field = model.FIELD_RE.match(line)
            if field and field.group("name") not in fields:
                fields[field.group("name")] = field.group("value")
        for number in dict.fromkeys(PRD_NUMBER_RE.findall(fields.get(F_PRD, ""))):
            linked.setdefault(number, []).append(
                {
                    "id": match.group(1),
                    "title": title,
                    "status": fields.get(F_CARD_STATUS, ""),
                    "path": path.as_posix(),
                }
            )
    return linked


def collect(root: Path, config: Any) -> dict[str, Any]:
    board_dir = root / config.board.dir
    base, shown = prd.prd_dir(root)

    def link(path: Path) -> str:
        return Path(os.path.relpath(path, board_dir)).as_posix()

    incomplete: list[str] = []
    if not base.is_dir():
        return {
            "data": {
                "count": 0,
                "statuses": [],
                "backlogs": [{"key": key, "title": title, "rows": []} for key, title in BACKLOGS],
            },
            "incomplete": [f"нет каталога PRD {shown}"],
        }
    order_path = base / model.ORDER_FILE
    if order_path.is_file():
        order, errors = model.read_order(order_path.read_text(encoding="utf-8"))
        incomplete += [f"{shown}/{model.ORDER_FILE}:{line}: {text}" for line, text in errors]
    else:
        order = []
        incomplete.append(f"нет {shown}/{model.ORDER_FILE} — порядок по номеру")
    rows = prd.rows(root)
    known = {row.number for row in rows}
    incomplete += [
        f"{number} стоит в {model.ORDER_FILE}, каталога нет"
        for number in dict.fromkeys(order)
        if number not in known
    ]
    cards = scan_cards(root / config.docs.tasks)
    incomplete += [
        f"{card['id']}: строка «PRD: {number}» — каталога {number} нет"
        for number, items in sorted(cards.items())
        if number not in known
        for card in items
    ]
    grouped: dict[str, list[dict[str, Any]]] = {key: [] for key, _ in BACKLOGS}
    counts: dict[str, int] = {}
    for row in rows:
        if not row.in_order:
            incomplete.append(f"{row.number} нет в {model.ORDER_FILE} — показан в конце беклога")
        if row.doc is None:
            incomplete.append(f"{row.number}: нет {model.PRD_FILE}")
        if row.status:
            counts[row.status] = counts.get(row.status, 0) + 1
        prd_file = row.path / model.PRD_FILE
        grouped[backlog_of(row.kind)].append(
            {
                "number": row.number,
                "title": row.title,
                "status": row.status,
                "shown_status": row.shown_status,
                "date": row.date,
                "kind": row.kind,
                "dir": f"{shown}/{row.path.name}",
                "file": link(prd_file),
                "serve": f"{SERVE_PREFIX}{row.number}",
                "in_order": row.in_order,
                "cards": [
                    {
                        "id": card["id"],
                        "title": card["title"],
                        "status": card["status"],
                        "file": link(Path(card["path"])),
                    }
                    for card in cards.get(row.number, [])
                ],
            }
        )
    statuses = [
        {"status": status, "count": counts[status]} for status in model.STATUSES if status in counts
    ]
    statuses += [
        {"status": status, "count": count}
        for status, count in sorted(counts.items())
        if status not in model.STATUSES
    ]
    return {
        "data": {
            "count": len(rows),
            "statuses": statuses,
            "backlogs": [
                {"key": key, "title": title, "rows": grouped[key]} for key, title in BACKLOGS
            ],
        },
        "incomplete": incomplete,
    }
