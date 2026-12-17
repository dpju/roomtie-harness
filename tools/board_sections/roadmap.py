"""Раздел «Роадмап продукта» доски 2.0: диаграмма Ганта со связями (H-119).

Эпизод — F-021: карточка зависела от задачи, стоящей позже неё в карте, а связи
задач были видны только чтением сотен строк `product/roadmap.md` и карточек.
Раздел рисует их одной диаграммой: строка — задача `T-XXX`, группа — веха в
порядке карты, стрелка — «Зависит от», подсказка — описание целиком и DoD.

Данные — модель `tools/roadmap_model.py` (H-109), не свой разбор. Раздел только
раскладывает её по оси и обрезает лишнее для снимка: темы коммитов (до 190 КБ на
дереве Roomtie) в снимок не идут — дата и короткий sha.

**Ось — по порядку волн; даты сданного — из git** (решение владельца 3.12.2026,
Р1). Шкала `[0, 1]` делится линией «сегодня» (`split`):

* слева — время: сданная задача — отрезок от коммита, добавившего карточку, до
  коммита реализации на основной ветке (даты автора); задача «в работе» — от
  коммита карточки до «сегодня»;
* справа — порядок: несданные задачи в порядке вех и мест в строке
  `**Задачи:**`, каждая — ячейка равной условной длины с подписью «срок не
  задан»; соседние задачи одной волны одного бэклога делят ячейку (идут
  параллельно). Дат, которых нет в источниках, на диаграмме нет (Н1).

Состояние полосы — `state_of`: сдана / в работе / не начата / ждёт владельца, и
пятое — «снята» (карточка закрыта или отложена решением владельца): закрытую
задачу нельзя честно показать ни сданной, ни ждущей, ни плановой.

Раскладка (доли шкалы, подписи, связи) считается здесь, а не в браузере: её
проверяет `tests/harness/test_board_roadmap.py` на синтетической карте без
браузера. Страница только переводит доли в проценты ширины.

Только stdlib (пакет разделов импортирует асинхронный хук `board_refresh.py`).
"""

from __future__ import annotations

import re
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import roadmap_model  # noqa: E402

NAME = "roadmap"
TITLE = "Роадмап продукта"
ORDER = 30

DONE, ACTIVE, QUEUED, OWNER, CLOSED = "done", "active", "queued", "owner", "closed"
STATES: tuple[tuple[str, str], ...] = (
    (DONE, "сдана"),
    (ACTIVE, "в работе"),
    (QUEUED, "не начата"),
    (OWNER, "ждёт владельца"),
    (CLOSED, "снята"),
)
"""Состояния полосы в порядке легенды: ключ (класс цвета) и подпись."""

STATE_LABEL = dict(STATES)

NO_DEADLINE = "срок не задан"
NO_CARD_DOD = "DoD: карточки нет"
NO_SECTION_DOD = "DoD: в карточке нет раздела «Критерий приёмки»"
OUTSIDE_MILESTONES = "вне вех"
"""Группа задач, которых нет ни в одной строке `**Задачи:**` вехи."""

FUTURE_SLOT_SHARE = 0.03
"""Доля шкалы на одну ячейку несданных; итог зажат в `FUTURE_MIN`…`FUTURE_MAX`,
чтобы ни прошлое, ни порядок будущего не сжались в нечитаемую полосу."""
FUTURE_MIN = 0.18
FUTURE_MAX = 0.45
FUTURE_GAP = 0.012
"""Зазор между линией «сегодня» и первой ячейкой несданных."""

MONTHS = ("янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек")

PHRASE_RE = re.compile(r"^(.+?)(?:[.;:](?=\s|$)|\s—\s)")
"""Первая фраза описания: до точки, точки с запятой, двоеточия или тире."""

SHORT_SHA = 7

TICK_CLEARANCE = 0.06
"""Метка месяца ближе этой доли шкалы к линии «сегодня» не ставится: её
закрыла бы подпись «сегодня» (дата месяца там и так есть)."""


def state_of(status: str | None, finished: bool) -> str:
    """Состояние полосы по статусу карточки и наличию коммита реализации.

    «В работе» — по статусу, даже если коммит реализации уже есть (часть
    работы сдана, карточка открыта). Иначе коммит реализации на основной ветке
    сдаёт задачу. Без него: закрыта или отложена — «снята»; ждёт владельца или
    предложение — «ждёт владельца»; прочее (в очереди, ждёт другой задачи, нет
    карточки) — «не начата».
    """
    text = (status or "").strip().lower()
    if text.startswith("в работе"):
        return ACTIVE
    if finished:
        return DONE
    if text.startswith(("закрыт", "снят", "отложен")):
        return CLOSED
    if text.startswith("предложение") or (text.startswith("ждёт") and "владельц" in text):
        return OWNER
    if text.startswith(("готово", "сделан")):
        # Карточка говорит «сделано», а коммита реализации на основной ветке нет:
        # дат нет — полоса у «сегодня» без отрезка, причина — в неполноте.
        return DONE
    return QUEUED


def first_phrase(text: str) -> str:
    """Первая фраза описания задачи — подпись полосы."""
    # Обратные кавычки разметки кода в подписи полосы — шум: подпись — текст.
    stripped = " ".join(text.replace("`", "").split())
    match = PHRASE_RE.match(stripped)
    return match.group(1).strip() if match else stripped


def _day(mark: Any) -> date | None:
    """Дата автора коммита-вехи (часовой пояс автора, как в git)."""
    if mark is None:
        return None
    return datetime.fromisoformat(mark.date).date()


def _short(day: date) -> str:
    return f"{day.day} {MONTHS[day.month - 1]}"


def _span_caption(start: date, end: date) -> str:
    return _short(end) if start == end else f"{_short(start)} — {_short(end)}"


def _slots(order: list[Any]) -> dict[str, int]:
    """Ячейки несданных: по порядку карты, соседи одной волны — в одной ячейке."""
    slots: dict[str, int] = {}
    current = -1
    previous: frozenset[tuple[str, int]] | None = None
    for task in order:
        waves = frozenset((ref.backlog, ref.number) for ref in task.waves)
        if not (waves and previous and waves & previous):
            current += 1
        slots[task.id] = current
        previous = waves or None
    return slots


def layout(roadmap: Any, today: date) -> dict[str, Any]:
    """Данные раздела из модели `roadmap_model.Roadmap` на день `today`."""
    milestone_index = {item.name: index for index, item in enumerate(roadmap.milestones)}
    titles = {item.name: item.title for item in roadmap.milestones}
    known = {task.id for task in roadmap.tasks}

    states = {task.id: state_of(task.status, task.finished is not None) for task in roadmap.tasks}
    started = {task.id: _day(task.started) for task in roadmap.tasks}
    finished = {task.id: _day(task.finished) for task in roadmap.tasks}

    dated = [
        day
        for task in roadmap.tasks
        if states[task.id] in (DONE, ACTIVE)
        for day in (started[task.id], finished[task.id])
        if day is not None and day <= today
    ]
    origin = min(dated) if dated else today
    span_days = max((today - origin).days + 1, 1)

    # В порядке вех карты; задачи вне вех — после, как у модели.
    def map_order(task: Any) -> tuple[int, int, int]:
        group = milestone_index.get(task.milestone, len(milestone_index))
        return (group, task.position or 0, roadmap.tasks.index(task))

    future = sorted(
        (task for task in roadmap.tasks if states[task.id] in (QUEUED, OWNER)), key=map_order
    )
    slots = _slots(future)
    slot_count = (max(slots.values()) + 1) if slots else 0
    future_share = (
        min(max(slot_count * FUTURE_SLOT_SHARE, FUTURE_MIN), FUTURE_MAX) if slot_count else 0.0
    )
    split = 1.0 - future_share if slot_count else 0.97
    slot_width = (future_share - FUTURE_GAP) / slot_count if slot_count else 0.0

    def at(day: date) -> float:
        return split * min(max((day - origin).days, 0), span_days) / span_days

    def day_width() -> float:
        return split / span_days

    rows: list[dict[str, Any]] = []
    undated: list[str] = []
    done_without_git: list[str] = []
    for task in sorted(roadmap.tasks, key=map_order):
        state = states[task.id]
        begin, end = started[task.id], finished[task.id]
        x: float
        width: float
        caption: str
        has_dates = False
        if state == DONE and end is not None:
            first = min(day for day in (begin, end) if day is not None)
            last = max(day for day in (begin, end) if day is not None)
            x, width = at(first), at(last) - at(first) + day_width()
            caption = _span_caption(first, last)
            has_dates = True
        elif state == ACTIVE and begin is not None:
            x = at(begin)
            width = split - x
            caption = f"в работе с {_short(begin)}"
            has_dates = True
        elif state in (QUEUED, OWNER):
            x = split + FUTURE_GAP + slots[task.id] * slot_width
            width = slot_width
            caption = NO_DEADLINE
        else:
            # Сдана без коммита реализации, «в работе» без коммита карточки,
            # снята — дат нет, отрезка нет: точка у линии «сегодня».
            x, width = split, 0.0
            caption = {
                DONE: "сдана, коммита реализации в git нет",
                ACTIVE: "в работе, дата начала в git не найдена",
                CLOSED: STATE_LABEL[CLOSED],
            }[state]
            if state == DONE:
                done_without_git.append(task.id)
        if not has_dates:
            undated.append(task.id)
        dod = task.dod if task.dod else (NO_SECTION_DOD if task.card else NO_CARD_DOD)
        depends = list(task.depends_on or ())
        rows.append(
            {
                "id": task.id,
                "milestone": task.milestone or OUTSIDE_MILESTONES,
                "state": state,
                "phrase": first_phrase(task.description or task.title or task.id),
                "title": task.title,
                "description": task.description,
                "artifact": task.artifact,
                "status": task.status,
                "card": task.card,
                "dod": dod,
                "has_dod": bool(task.dod),
                "depends": [item for item in depends if item in known],
                "depends_outside": [item for item in depends if item not in known],
                "depends_known": task.depends_on is not None,
                "waves": [f"{ref.backlog}, волна {ref.number}" for ref in task.waves],
                "started": begin.isoformat() if begin else None,
                "finished": end.isoformat() if end else None,
                "commit": task.finished.commit[:SHORT_SHA] if task.finished else None,
                "slot": slots.get(task.id),
                "x": round(x, 5),
                "w": round(max(width, 0.0), 5),
                "caption": caption,
                "dated": has_dates,
            }
        )

    blocks: dict[str, list[str]] = {}
    links: list[list[str]] = []
    for row in rows:
        for source in row["depends"]:
            links.append([source, row["id"]])
            blocks.setdefault(source, []).append(row["id"])
    for row in rows:
        row["blocks"] = blocks.get(row["id"], [])

    groups = []
    for name in [item.name for item in roadmap.milestones] + [OUTSIDE_MILESTONES]:
        inside = [row for row in rows if row["milestone"] == name]
        if not inside:
            continue
        groups.append(
            {
                "name": name,
                "title": titles.get(name, "задачи вне строк «Задачи:» вех"),
                "total": len(inside),
                "done": sum(1 for row in inside if row["state"] == DONE),
            }
        )

    ticks = []
    month = date(origin.year, origin.month, 1)
    while month <= today:
        if month >= origin and split - at(month) >= TICK_CLEARANCE:
            ticks.append({"x": round(at(month), 5), "label": MONTHS[month.month - 1]})
        month = date(month.year + month.month // 12, month.month % 12 + 1, 1)

    counts = {key: sum(1 for row in rows if row["state"] == key) for key, _ in STATES}
    without_card = [row["id"] for row in rows if row["card"] is None]
    return {
        "count": len(rows),
        "today": today.isoformat(),
        "today_label": _short(today),
        "origin": origin.isoformat(),
        "split": round(split, 5),
        "tick_clearance": TICK_CLEARANCE,
        "months": list(MONTHS),
        "slots": slot_count,
        "ticks": ticks,
        "states": [{"key": key, "label": label, "count": counts[key]} for key, label in STATES],
        "groups": groups,
        "rows": rows,
        "links": links,
        "summary": {
            "without_card": len(without_card),
            "undated": len(undated),
            "done_without_git": len(done_without_git),
        },
        "_without_card": without_card,
        "_done_without_git": done_without_git,
        "_undated": undated,
    }


def incompleteness(roadmap: Any, data: dict[str, Any]) -> list[str]:
    """Чего раздел не видит (Н12) — строками над диаграммой."""
    lines: list[str] = []
    without_card = data.pop("_without_card")
    done_without_git = data.pop("_done_without_git")
    undated = data.pop("_undated")
    if without_card:
        lines.append(
            f"задач без карточки: {len(without_card)} — DoD и «Зависит от» не видны "
            f"({', '.join(without_card)})"
        )
    if undated:
        states = {row["id"]: row["state"] for row in data["rows"]}
        future = sum(1 for task in undated if states[task] in (QUEUED, OWNER))
        rest = len(undated) - future
        lines.append(
            f"задач без дат: {len(undated)} — из них {future} справа от «сегодня» по "
            "порядку вех и волн (срок не задан)"
            + (f", {rest} точкой у линии «сегодня» (сняты или без коммита)" if rest else "")
        )
    if done_without_git:
        lines.append(
            "сданы по карточке, но коммита реализации на основной ветке нет: "
            + ", ".join(done_without_git)
        )
    gaps = roadmap.incomplete
    if gaps.git:
        lines.append(f"даты git не прочитаны: {gaps.git}")
    if gaps.unrecognized:
        lines.append(
            f"нераспознанных мест модели роадмапа: {len(gaps.unrecognized)} "
            "(python tools/roadmap_model.py)"
        )
    if gaps.tasks_without_row:
        lines.append(f"задачи без строки таблицы этапа: {', '.join(gaps.tasks_without_row)}")
    return lines


def _empty(main: str) -> Any:
    nothing = roadmap_model.Incompleteness((), (), (), (), None)
    return roadmap_model.Roadmap(main, (), (), (), (), nothing)


def collect(root: Path, config: Any) -> dict[str, Any]:
    # Дерева без дорожной карты (харнесс в чужом проекте, временное дерево
    # теста) раздел не роняет: пустая диаграмма и причина — в неполноте (Н12).
    # Карта есть, но не читается — исключение модели, ошибка раздела (Н3).
    if not (root / config.docs.roadmap).exists():
        return {
            "data": layout(_empty(config.git.main), date.today()),
            "incomplete": [f"дорожной карты нет: {config.docs.roadmap} (`[docs] roadmap`)"],
        }
    roadmap = roadmap_model.load(root)
    data = layout(roadmap, date.today())
    # Связи в неполноте — числом: стрелка к задаче вне карты не рисуется.
    incomplete = incompleteness(roadmap, data)
    outside = sorted({item for row in data["rows"] for item in row["depends_outside"]})
    if outside:
        incomplete.append(
            f"зависимости на задачи вне карты (стрелок нет, только в подсказке): "
            f"{', '.join(outside)}"
        )
    return {"data": data, "incomplete": incomplete}
