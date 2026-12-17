"""Раздел «Решения и вопросы» доски 2.0 (H-118): реестр `Q-NNN` для глаза.

Решение владельца 3.12.2026 (Roomtie Harness 2.0, п. 1): каждое решение — суть
вопроса, ответ владельца, в какой карточке реализовано; неотвеченные
подсвечены, по ним фильтр, поиск по тексту. Эпизоды — те же, что у H-108:
решения шлюза G-2 ждали 14 дней, допущения исполнителей переиначивались
владельцем и становились задачами переделки (T-066/T-067 → T-079). В реестре
после переноса H-113 — сотни открытых записей: раздел обязан оставаться
читаемым, поэтому открытые наверху в три группы: блокирующие карточку, новые
(свежие сначала), остальные — старшие первыми (`_order`).

Данные — только через `tools/decisions.py` (H-108): разбор записи, проверка
формата `check`, коммиты реализации `delivered`. Здесь — сводка на запись:

* `state` — `open` / `answered` / `withdrawn` / `defaulted` / `unknown` (статус
  не из известных — запись с ошибкой формата, но строкой, а не пропуском);
* `stale` — открыта дольше `[registry] stale_days`; `fresh` («новое») — открыта
  и ещё не застоялась: возраст от 0 до `stale_days` (`is_fresh`);
  `to_confirm` — открытое допущение;
* `cards` реализации — номера из поля «Реализация» и карточки, чьё поле
  «Источник» называет запись (связь в обе стороны, как у `decisions.py show`),
  у каждой состояние `IMPLEMENTATION_STATES`;
* `awaiting` — «ответ есть, реализации нет»: ответ владельца записан, реализация
  не «не требуется», и ни одна карточка реализации не сдана;
* `problems` — ошибки формата записи по `decisions.check` (Н12: запись видна и
  с ошибкой);
* `options` — варианты раздела `## Варианты` (`decisions.record_options`,
  H-141): ключ, формулировка, цена; раздел с ошибкой — пусто, ошибка в
  `problems`. `actions` — что страница может предложить открытой записи
  (`decisions.ACTIONS` по виду; «умолчание» — только если оно не «нет — ждём»).
  Открытые вопросы без вариантов отвечаются умолчанием и полем; их число —
  строкой неполноты раздела.

Возраст и метки считаются при сборке снимка: снимок пересобирается каждые
`[board] refresh_seconds`, сутки не успеют устареть.

Только stdlib: модуль импортирует асинхронный хук доски.
"""

from __future__ import annotations

import os
import re
from datetime import date
from pathlib import Path
from typing import Any

import board_page
import check_harness_sources
import decisions

NAME = "decisions"
TITLE = "Решения и вопросы"
ORDER = 20

DELIVERED = "delivered"
ACTIVE = "active"
NOT_STARTED = "not_started"
MISSING = "missing"
IMPLEMENTATION_STATES: dict[str, str] = {
    DELIVERED: "сдана",
    ACTIVE: "в работе",
    NOT_STARTED: "не начата",
    MISSING: "карточки нет",
}
"""Состояние карточки реализации и его подпись на странице."""

DONE_PREFIXES = ("готово", "сделан")
"""Начало строки «Статус» сданной карточки: у H — «готово», у T — «сделано
29 ноября 2026», «сделана 3 декабря 2026.»."""

ACTIVE_PREFIX = "в работе"
STATE_BY_WORD: dict[str, str] = {
    decisions.STATUS_OPEN: "open",
    decisions.STATUS_ANSWERED: "answered",
    decisions.STATUS_WITHDRAWN: "withdrawn",
    decisions.STATUS_DEFAULTED: "defaulted",
}
Q_RE = re.compile(r"\bQ-\d{3}\b")
ANSWER_DATE_RE = re.compile(r"\((\d{4}-\d{2}-\d{2})\)\s*$")


def is_fresh(age: int | None, stale_days: int) -> bool:
    """«Новая» открытая запись — та, что ещё не застоялась: `0 <= age <= stale_days`.

    Граница — тот же `stale_days`, а не отдельный порог «сутки»: открытые
    делятся на «новое» и «старше N дн.» без остатка. С порогом в сутки (было до
    вердикта critic 4.12.2026) на реестре после H-113 новыми были 24 из 108
    незастоявшихся, а 84 записи возрастом 2–7 дн. стояли после 319
    застоявшихся — в самом низу, где их не найти. Та же граница у итога
    `tasks.py state` (H-131: «свежих — моложе `stale_days`»). Сегодняшние не
    теряются: внутри группы новые идут от свежей к старшей (`_order`)."""
    return age is not None and 0 <= age <= stale_days


def _card_status(path: Path) -> str:
    match = board_page.STATUS_RE.search(path.read_text(encoding="utf-8"))
    return match.group(1).strip() if match else ""


def card_state(status: str, committed: bool) -> str:
    """Состояние карточки реализации: коммит реализации или статус «готово/сделано»
    — сдана; статус «в работе» — в работе; иначе — не начата."""
    lowered = status.casefold()
    if committed or lowered.startswith(DONE_PREFIXES):
        return DELIVERED
    if lowered.startswith(ACTIVE_PREFIX):
        return ACTIVE
    return NOT_STARTED


def _status_word(status: str) -> str | None:
    for word, pattern in decisions.STATUS_RES:
        if pattern.match(status):
            return word
    return None


def _cards_naming(paths: dict[str, Path]) -> dict[str, list[str]]:
    """Номер записи → карточки, чьё поле «Источник» его называет. Один проход
    по карточкам вместо `decisions.back_references` на каждую из сотен записей."""
    found: dict[str, list[str]] = {}
    for card, path in paths.items():
        try:
            source = check_harness_sources.source_text(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
        if source is None:
            continue
        for number in dict.fromkeys(Q_RE.findall(source)):
            found.setdefault(number, []).append(card)
    return found


CLIP = 120
"""Предел подписи статуса карточки и заголовка коммита: у T-карточек это абзацы,
а снимок перечитывается каждые 15 с."""


def _clip(text: str) -> str:
    return text if len(text) <= CLIP else text[: CLIP - 1].rstrip() + "…"


def _link(target: Path, board_dir: Path) -> str:
    return Path(os.path.relpath(target, board_dir)).as_posix()


def _cards_of(text: str) -> list[str]:
    return list(dict.fromkeys(decisions.CARD_ID_RE.findall(text)))


def build(root: Path, config: Any, today: date) -> dict[str, Any]:
    """Данные раздела на день `today`: `{"data": …, "incomplete": […]}`."""
    registry = decisions.Registry(root=root, config=config)
    board_dir = root / config.board.dir
    stale_days = registry.stale_days
    incomplete: list[str] = []
    if not registry.directory.is_dir():
        incomplete.append(f"каталога реестра {registry.relative_dir}/ нет")
    paths = registry.card_paths()
    naming = _cards_naming(paths)
    try:
        commits = decisions.delivered(registry)
        if commits is None:
            incomplete.append(
                "git не ответил: сдана ли реализация, видно только по статусу карточки"
            )
    except Exception as exc:  # noqa: BLE001 — Н3: признак коммита не читается — строка неполноты
        commits = None
        incomplete.append(
            f"признак коммита реализации не прочитан ({type(exc).__name__}: {exc}): "
            "сдана ли реализация, видно только по статусу карточки"
        )
    try:
        problems_by_file: dict[str, list[str]] = {}
        for problem in decisions.check(root):
            problems_by_file.setdefault(problem.where, []).append(problem.message)
    except Exception as exc:  # noqa: BLE001 — Н3: провал проверки виден строкой неполноты
        problems_by_file = {}
        incomplete.append(f"проверка формата реестра не выполнена: {type(exc).__name__}: {exc}")
    statuses: dict[str, str] = {}

    def implementation_card(card: str, via: str) -> dict[str, Any]:
        path = paths.get(card)
        if path is None:
            return {
                "id": card,
                "state": MISSING,
                "status": "",
                "commit": None,
                "link": None,
                "via": via,
            }
        if card not in statuses:
            try:
                statuses[card] = _card_status(path)
            except (OSError, UnicodeDecodeError):
                statuses[card] = ""
        committed = commits is not None and card in commits
        return {
            "id": card,
            "state": card_state(statuses[card], committed),
            "status": _clip(statuses[card]),
            "commit": _clip(commits[card]) if committed and commits else None,
            "link": _link(path, board_dir),
            "via": via,
        }

    records: list[dict[str, Any]] = []
    broken: list[dict[str, Any]] = []
    for path in registry.files():
        relative = f"{registry.relative_dir}/{path.name}"  # как `Problem.where` у check
        if path.name == decisions.README:
            continue
        if decisions.FILE_RE.match(path.name) is None:
            broken.append(
                {
                    "file": path.name,
                    "link": _link(path, board_dir),
                    "problems": problems_by_file.get(relative)
                    or ["в каталоге реестра только записи Q-NNN-slug.md"],
                }
            )
            continue
        try:
            record = decisions.parse(path)
        except (OSError, UnicodeDecodeError) as exc:
            broken.append(
                {
                    "file": path.name,
                    "link": _link(path, board_dir),
                    "problems": [f"запись не читается: {type(exc).__name__}: {exc}"],
                }
            )
            continue
        records.append(
            _summary(
                record,
                today=today,
                stale_days=stale_days,
                link=_link(path, board_dir),
                problems=problems_by_file.get(relative, []),
                implementation_card=implementation_card,
                backs=naming.get(record.number, []),
            )
        )
    records.sort(key=_order)
    if broken:
        incomplete.append(
            f"файлов реестра с ошибкой, которые не разобраны в запись: {len(broken)} — "
            "строками в начале списка"
        )
    flawed = sum(1 for item in records if item["problems"])
    if flawed:
        incomplete.append(
            f"записей с ошибкой формата: {flawed} — показаны с меткой «ошибка формата»; "
            "подробности — python tools/decisions.py check"
        )
    open_count = sum(1 for item in records if item["state"] == "open")
    plain = sum(
        1
        for item in records
        if item["state"] == "open"
        and item["kind"] == decisions.KIND_QUESTION
        and not item["options"]
    )
    if plain:
        incomplete.append(
            f"открытых вопросов без раздела «## {decisions.OPTIONS}»: {plain} — ответ на них "
            "только полем или умолчанием, кнопок вариантов нет"
        )
    return {
        "data": {
            "count": open_count,
            "stale_days": stale_days,
            "today": today.isoformat(),
            "states": IMPLEMENTATION_STATES,
            "kinds": list(decisions.KINDS),
            "records": records,
            "broken": broken,
        },
        "incomplete": incomplete,
    }


def _summary(
    record: decisions.Record,
    *,
    today: date,
    stale_days: int,
    link: str,
    problems: list[str],
    implementation_card: Any,
    backs: list[str],
) -> dict[str, Any]:
    fields = record.fields
    status = record.status
    word = _status_word(status)
    state = STATE_BY_WORD.get(word or "", "unknown")
    is_open = state == "open"
    age = decisions.age_days(record, today)
    asked = record.asked_on()
    answer_raw = fields.get(decisions.F_ANSWER, "")
    answer = None if answer_raw in ("", decisions.NONE_YET) else answer_raw
    answer_date = ANSWER_DATE_RE.search(answer) if answer else None
    implementation = fields.get(decisions.F_IMPLEMENTATION, "")
    not_needed = implementation.startswith(decisions.NOT_NEEDED)
    named = [] if not_needed else _cards_of(implementation)
    cards = [implementation_card(card, "field") for card in named]
    cards += [implementation_card(card, "source") for card in backs if card not in named]
    blocks_raw = fields.get(decisions.F_BLOCKS, "")
    kind = record.kind
    options, _option_errors = decisions.record_options(record)
    default = fields.get(decisions.F_DEFAULT, "")
    has_default = decisions.has_default(default)
    actions = [
        action
        for action in decisions.ACTIONS.get(kind, ())
        if is_open
        and (action != decisions.ACTION_DEFAULT or has_default)
        and (action != decisions.ACTION_OPTION or options)
    ]
    return {
        "number": record.number,
        "title": record.title,
        # Заголовок записи — её первая фраза, снятая при `add` целиком по смыслу;
        # первая фраза сути режется и на «В5.» — она запасной вариант.
        "phrase": record.title or record.first_phrase(),
        "kind": kind,
        "status": status,
        "state": state,
        "asked": asked.isoformat() if asked else None,
        "asked_text": fields.get(decisions.F_ASKED, ""),
        "age_days": age,
        "stale": is_open and age is not None and age > stale_days,
        "fresh": is_open and is_fresh(age, stale_days),
        "to_confirm": is_open and kind == decisions.KIND_ASSUMPTION,
        "blocks": [] if blocks_raw == decisions.NONE_BLOCKS else _cards_of(blocks_raw),
        "default": fields.get(decisions.F_DEFAULT, ""),
        "source": fields.get(decisions.F_SOURCE, ""),
        "answer": answer,
        "answered_on": answer_date.group(1) if answer_date else None,
        "implementation": implementation,
        "not_needed": implementation.partition("—")[2].strip() if not_needed else None,
        "cards": cards,
        "awaiting": answer is not None
        and not not_needed
        and not any(card["state"] == DELIVERED for card in cards),
        "essence": record.essence,
        "options": [
            {"key": option.key, "text": option.text, "cost": option.cost} for option in options
        ],
        "actions": actions,
        "link": link,
        "problems": problems,
    }


def answer_view(
    record: decisions.Record, *, today: date, stale_days: int, board_dir: Path
) -> dict[str, Any]:
    """Запись в форме этого раздела для чужой страницы (H-142, «Агенты»).

    Та же сводка, что у записи раздела, — компонент ответа `Board.decisionAnswer`
    (H-141) получает на карточке агента ровно те же варианты, умолчание и
    действия. Карточки реализации у открытого вопроса не нужны — не ищутся."""

    def no_card(card: str, via: str) -> dict[str, Any]:
        return {
            "id": card,
            "state": MISSING,
            "status": "",
            "commit": None,
            "link": None,
            "via": via,
        }

    return _summary(
        record,
        today=today,
        stale_days=stale_days,
        link=_link(record.path, board_dir),
        problems=[],
        implementation_card=no_card,
        backs=[],
    )


OPEN_BLOCKING = 0
OPEN_FRESH = 1
OPEN_REST = 2
"""Группы открытых по порядку на странице: блокирующие карточку, новые,
остальные (застоявшиеся и с неизвестным возрастом)."""


def open_group(item: dict[str, Any]) -> int:
    """Группа открытой записи: блокирующие — первыми при любом возрасте."""
    if item["blocks"]:
        return OPEN_BLOCKING
    return OPEN_FRESH if item["fresh"] else OPEN_REST


def _order(item: dict[str, Any]) -> tuple[Any, ...]:
    """Открытые наверху: блокирующие (старшие первыми), новые (свежие первыми),
    остальные (старшие первыми, возраст неизвестен — в конце). Без группы новых
    на реестре после H-113 сотня незастоявшихся записей уходила под 319
    застоявшихся (вердикт critic 4.12.2026). Закрытые — свежий ответ первым."""
    if item["state"] == "open":
        group = open_group(item)
        age = item["age_days"]
        if group == OPEN_FRESH:
            return (0, group, 0, age, item["number"])
        return (0, group, 1 if age is None else 0, -(age or 0), item["number"])
    answered = item["answered_on"] or item["asked"] or ""
    return (1, 0 if answered else 1, _negated(answered), _negated(item["number"]))


def _negated(text: str) -> tuple[int, ...]:
    """Ключ сортировки строки по убыванию."""
    return tuple(-ord(char) for char in text)


def collect(root: Path, config: Any) -> dict[str, Any]:
    return build(root, config, date.today())
