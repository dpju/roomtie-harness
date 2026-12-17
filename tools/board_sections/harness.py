"""Раздел «Роадмап харнесса» доски 2.0 (H-120): H-карточки тремя разделами.

Заменяет временный раздел «Очередь харнесса» (H-114), который показывал очередь
списком названий: без источника, зависимостей и критерия, карточку открывали
файлом. Теперь раздел строится на модели карточек H-109
(`roadmap_model.load`) и уроках H-115 (`lessons.scan(root).states`) — карточки
заново здесь не разбираются (Н16).

Три раздела, как в нынешнем бэклоге (`docs/harness2/architecture.md`,
«Роадмап харнесса»):

* **«В очереди»** — группы «в очереди» и «в работе»; работающая карточка
  стоит первой и несёт пометку; затем **готовые к исполнению** — все «Зависит
  от» сданы (группа «готово» модели H-109) или зависимостей нет; затем
  **ждущие** — с несданной зависимостью и пометкой, чего ждут (H-144: готовую
  карточку не было видно среди ждущих). Внутри групп — по номеру. Зависимость,
  которой нет в модели (карточки нет в каталоге, задачи — в дорожной карте), и
  «Зависит от», не разобранное моделью, — карточка ждущая с причиной и строкой
  неполноты: готовой она не считается. Пометка вехи и волны — из статуса;
* **«Предложение»** — у карточки поле `accept_status`: каким станет статус
  после «Принять» (`roadmap_model.accepted_status`, решение владельца
  7.12.2026): реализация уже в основной ветке (пометка «сдано») — «готово»,
  иначе — «в очереди». Страница подписывает этим кнопку, сервер решает по
  тому же признаку (`decisions.answer_proposal`);
* **«Готово»** — группа «готово» и всё вне трёх групп («закрыта решением
  владельца», «урок — на оценке», «урок — снят»): такие карточки идут с
  подписью — статусом как есть (у урока подпись — его метка), а не
  пропадают. Порядок — последние сначала по дате автора коммита реализации в
  основной ветке; карточки без такого коммита — после них, по номеру с конца.

Карточка — номер, название, источник, «Зависит от», критерий приёмки текстом
раздела как есть (таблицу и абзацы разбирает на странице `Board.richText` —
тот же разбор, что у подсказки роадмапа продукта H-119), ссылка на отчёт
`.claude/outbox/H-NNN.md` и на файл карточки (пути — от каталога доски, где
лежит страница). У карточки-урока — счётчики оценок по записям хендоффа и
производный статус («к продвижению», «к снятию», …).

Неполнота (Н12): нераспознанные места модели в H-карточках, причина, по которой
даты git не прочитаны, ошибки формата уроков. Нет дорожной карты или настроек —
исключение модели: каркас покажет его полем `error` раздела (Н3).

Только stdlib: пакет разделов импортирует асинхронный хук `board_refresh.py`.
"""

from __future__ import annotations

import functools
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import board_page
import lessons
import roadmap_model

NAME = "harness"
TITLE = "Роадмап харнесса"
ORDER = 40

QUEUE, PROPOSAL, DONE = "queue", "proposal", "done"
SECTIONS: tuple[tuple[str, str], ...] = (
    (QUEUE, "В очереди"),
    (PROPOSAL, "Предложение"),
    (DONE, "Готово"),
)
"""Разделы в порядке показа: ключ (для `data-key` страницы) и заголовок."""

QUEUED, ACTIVE, PROPOSED, FINISHED = board_page.STATUS_ORDER
SECTION_OF_GROUP = {QUEUED: QUEUE, ACTIVE: QUEUE, PROPOSED: PROPOSAL, FINISHED: DONE}
"""Группа статуса модели → раздел; группа вне перечня (`прочее`) — «Готово»."""


def section_of(group: str) -> str:
    return SECTION_OF_GROUP.get(group, DONE)


def _lesson(state: lessons.LessonState | None) -> dict[str, Any] | None:
    """Счётчики и метка урока. `status` — статус карточки, если он закрыт
    («продвинут: файл», «снят: причина»): тогда он и есть метка, со следом."""
    if state is None:
        return None
    closed = state.lesson.kind in (lessons.PROMOTED, lessons.WITHDRAWN)
    return {
        "derived": state.derived,
        "status": state.lesson.status if closed else None,
        "helped": len(state.helped),
        "harmed": len(state.harmed),
        "no_effect": len(state.no_effect),
        "unclear": len(state.unclear),
    }


def _sort_key(section: str, card: dict[str, Any]) -> tuple[Any, ...]:
    number = int(card["id"][2:])
    if section == QUEUE:
        # Работающая, готовые, ждущие (H-144).
        return (not card["active"], not card["ready"], number)
    if section == DONE:
        # Последние сначала. Ключ — момент, а не строка даты: пояс автора у
        # коммитов разный, и «+03:00» против «+00:00» строкой сравнится неверно.
        moment = card["finished_at"]
        return (moment is None, -(moment or 0.0), -number)
    return (number,)


def _waits(
    item: roadmap_model.HarnessCard,
    statuses: dict[str, tuple[str | None, str | None]],
    gaps: list[str],
) -> list[str]:
    """Чего ждёт карточка очереди: несданные зависимости (номер, у неизвестной —
    с причиной). Пусто — готова к исполнению. Неизвестное пишется и в `gaps`:
    карточка с ним не готова, и раздел не делает вид, что видел всё (Н12).

    `statuses` — номер → (группа статуса, почему группы нет). Неразобранное
    «Зависит от» строкой неполноты уже назвала модель (`incomplete.unrecognized`)
    — здесь второй строки нет."""
    if item.depends_on is None:
        return ["«Зависит от» не разобрано"]
    waits: list[str] = []
    for number in item.depends_on:
        group, missing = statuses.get(number, (None, "нет в каталоге"))
        if group is None:
            waits.append(f"{number} ({missing})")
            gaps.append(
                f"{item.card}: зависимость {number} — {missing}; {item.id} считается ждущей"
            )
        elif group != FINISHED:
            waits.append(number)
    return waits


def _statuses(model: roadmap_model.Roadmap) -> dict[str, tuple[str | None, str | None]]:
    """Номер → (группа статуса, почему группы нет) по модели H-109: карточки
    харнесса и задачи дорожной карты. Задача без карточки статуса не имеет."""
    known: dict[str, tuple[str | None, str | None]] = {
        card.id: (card.group, None) for card in model.harness
    }
    for task in model.tasks:
        if task.status is None:
            known[task.id] = (None, "нет карточки")
        else:
            known[task.id] = (roadmap_model.status_group(task.status), None)
    return known


def _moment(date: str | None) -> float | None:
    if date is None:
        return None
    return datetime.fromisoformat(date).timestamp()


def collect(root: Path, config: Any) -> dict[str, Any]:
    model = roadmap_model.load(root)
    report = lessons.scan(root)
    states = {state.lesson.id: state for state in report.states}
    board_dir = root / config.board.dir
    outbox = root / board_page.OUTBOX

    def link(path: Path) -> str:
        return Path(os.path.relpath(path, board_dir)).as_posix()

    statuses = _statuses(model)
    wait_gaps: list[str] = []
    grouped: dict[str, list[dict[str, Any]]] = {key: [] for key, _ in SECTIONS}
    for item in model.harness:
        section = section_of(item.group)
        waits = _waits(item, statuses, wait_gaps) if section == QUEUE else []
        report_path = outbox / f"{item.id}.md"
        finished = item.finished.date if item.finished is not None else None
        lesson = _lesson(states.get(item.id)) if item.lesson else None
        # Статус урока — метка урока (производный статус или закрытый со следом),
        # а не вторая подпись «урок — на оценке» рядом с ней.
        other = item.group == roadmap_model.OTHER_GROUP and lesson is None
        grouped[section].append(
            {
                "id": item.id,
                "title": item.title,
                "status": item.status,
                "group": item.group,
                "active": item.group == ACTIVE,
                "ready": section == QUEUE and not waits,
                "waits": waits,
                "label": item.status if other else None,
                "milestone": item.milestone,
                "wave": item.wave,
                "source": item.source,
                "depends_on": list(item.depends_on) if item.depends_on is not None else None,
                "dod": item.dod,
                "file": link(root / item.card),
                "report": link(report_path) if report_path.is_file() else None,
                "finished": finished[:10] if finished else None,
                "finished_at": _moment(finished),
                "lesson": lesson,
                "accept_status": (
                    roadmap_model.accepted_status(item.finished) if section == PROPOSAL else None
                ),
            }
        )
    groups = []
    for key, title in SECTIONS:
        cards = sorted(grouped[key], key=functools.partial(_sort_key, key))
        for card in cards:
            del card["finished_at"]
        groups.append({"key": key, "title": title, "cards": cards})

    tasks_prefix = f"{config.docs.tasks.rstrip('/')}/H-"
    incomplete = [
        f"{gap.where}: {gap.message}"
        for gap in model.incomplete.unrecognized
        if gap.where.startswith(tasks_prefix)
    ]
    incomplete.extend(wait_gaps)
    if model.incomplete.git is not None:
        incomplete.append(
            f"даты git не прочитаны ({model.incomplete.git}) — «Готово» идёт по номеру"
        )
    if report.problems:
        incomplete.append(
            f"уроки: ошибок формата {len(report.problems)} — счётчики могут быть неполны "
            "(python tools/lessons.py check)"
        )
    lesson_states = [states[card.id] for card in model.harness if card.id in states]
    return {
        "data": {
            "count": len(grouped[QUEUE]) + len(grouped[PROPOSAL]),
            "lessons": {
                "total": len(lesson_states),
                "to_promote": sum(1 for s in lesson_states if s.derived == lessons.TO_PROMOTE),
                "to_withdraw": sum(1 for s in lesson_states if s.derived == lessons.TO_WITHDRAW),
            },
            "groups": groups,
        },
        "incomplete": incomplete,
    }
