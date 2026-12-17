"""Раздел «Агенты» доски 2.0 (H-117): кто работает, на какой модели и кто ждёт владельца.

Эпизод 3.12.2026: в дереве жили пять сессий, и какая из них ждёт ответа или
разрешения, владелец узнавал, переключая вкладки; доска показывала только
сессии и тронутые файлы. Решение владельца 3.12.2026 (Roomtie Harness 2.0,
п. 1) — иерархия запущенных агентов с временем, контекстом, задачей, последним
действием и признаком «нужен владелец».

**Дерево.** Живые сессии доски (`tools/board.py`) → главная нить стенограммы
(координатор) → субагенты и вложенные (`tools/transcripts.py`, H-105).
Стенограмма сессии — по пути, который хук доски запомнил из входа события
(`SessionInfo.transcript`); нет пути или файла — по каталогу проекта
(`transcripts.project_dir`). Сессии `claude -p` (точка входа `sdk-cli`) — тоже
верхний уровень, отдельной группой «Цикл волн»: цикл `tools/run_waves.py` не
пишет id запущенной сессии в журнал, и привязать сессию к попытке цикла нечем
(запись id — не одна строка правки цикла, вне scope H-117).

**Узел.** Роль, задача (у координатора — карточка сессии доски с названием и
поручение владельца, у субагента — описание и начало текста поручения из
стенограммы; H-140), начало и последняя активность (время работы страница
считает сама; по последней активности видно, жив ли агент), **модель —
обязательное поле** (решение владельца Р4): имя или «модель не читается:
причина», пустой строки не бывает; контекст — токены и
доля окна модели с уровнем по порогам 40 % / 50 % (`tools/context_budget.py`,
H-110), признак завершения, число недоставленных сообщений
ящика (`tools/agent_mailbox.py`, H-123). Завершённые субагенты отдаются
отдельным списком родителя: страница их сворачивает и пишет число.

**«Нужен владелец».** Флаги из файла сессии доски (ставит и снимает
`tools/hooks/board_hook.py`): «ждёт подтверждения», «ждёт ответа» — плюс открытые
вопросы реестра (H-108), чей «Задан» называет задачу сессии. Флаг с `agent_id`,
которого нет в дереве (стенограмма субагента ещё не записана), ложится на сессию
с пометкой.

**Два состояния (H-142).** Эпизод 6.12.2026: «ждёт решения Q-NNN» выглядел как
блок, хотя сессия работала дальше на умолчании, — по доске владелец не отличал
«стоит и ждёт меня» от «спросила и работает». Правило отнесения одно, здесь
(`flag_state`), страница его не пересчитывает:

* `blocked` — «заблокирован — ждёт тебя»: флаг хука или вопрос реестра, на
  который сессия объявила ожидание (`board.py wait Q-NNN`, H-143: поле `awaits`
  файла сессии или `question` флага ждущего хука). Флаг хука с `question`
  открытого вопроса и сам вопрос — один флаг, а не два;
* `asked` — «спросил, работает дальше»: открытый вопрос без ожидания. В
  счётчик вкладки не входит, рядом — действующее умолчание.

Узлы с блоком в поддереве — первыми, за ними — со спросом; счётчик вкладки —
число блоков (строк панели «Нужен владелец»); нет блоков — счётчика нет.

**Что ждут и как ответить (H-142).** У флага: `record` — запись реестра в
форме раздела «Решения» (`board_sections.decisions.answer_view`): суть,
варианты, умолчание, действия общего компонента ответа H-141; `awaits` — чего
ждут без записи: последняя реплика агента из стенограммы
(`transcripts.last_say`) у «ждёт ответа», инструмент и цель у «ждёт
подтверждения»; не прочиталось — `awaits_missing` с причиной. `answer` —
какой ответ доска может дать: `decide` (`/api/decide`), `text` и `permission`
(`/api/unblock`, только при `unblock` H-143), `none` — с доски не снимается:
`unblock_note` с причиной и `window` — где окно сессии. `reply_mail` — адрес
ящика спросившего (из «Задан»): по нему страница показывает «доставлено».

**Смена координатора (H-121, ADR-0056).** Связь пишет `tools/succession.py
launch` в файлы сессий доски: у преемника `succeeds` (id предшественника), у
предшественника `succeeded_by` (имя, id, PID преемника). Узел получает пометку
`succession` и роль «координатор, преемник <сессия>» или «координатор, сменён
(преемник <сессия>)» — роль страница уже показывает, отдельной вёрстки пометке
не нужно.

Последнего действия на карточке нет (H-140): владелец по нему не понимал,
что агент делает для него, — задачу говорит поручение.

Неполнота (Н12): стенограмма не найдена, расход или модель не читаются, реестр
или ящик не читаются — строкой раздела. Только stdlib.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import agent_mailbox
import board
import board_unblock
import context_budget
import decisions
import owner_order
import transcripts
from board_sections import decisions as decisions_section
from board_sections import sessions

NAME = "agents"
TITLE = "Агенты"
ORDER = 20

ENTRY_LOOP = "sdk-cli"
"""Точка входа сессий `claude -p` цикла волн (сверено H-105 по 293 стенограммам)."""

KIND_DECISION = "decision"
"""Вид флага по открытому вопросу реестра — вычисляется здесь, в файле сессии его нет."""

STATE_BLOCKED = "blocked"
STATE_ASKED = "asked"
STATE_LABELS = {
    STATE_BLOCKED: "заблокирован — ждёт тебя",
    STATE_ASKED: "спросил, работает дальше",
}
"""Состояние флага (H-142, контракт п. 1): пометка на странице — по нему."""

ANSWER_DECIDE = "decide"
ANSWER_TEXT = "text"
ANSWER_PERMISSION = "permission"
ANSWER_NONE = "none"
"""Какой ответ доска даёт флагу: запись реестра (`/api/decide`, H-141), текст или
«разрешить / отклонить» ждущему хуку (`/api/unblock`, H-143), никакого."""

AWAITS_TRANSCRIPT = "transcript"
AWAITS_PERMISSION = "permission"

WINDOWS = {
    "claude-vscode": "вкладка Claude Code в VS Code",
    "cli": "терминал, где запущен claude",
    ENTRY_LOOP: "процесс claude -p цикла волн — окна нет, ответ только через ящик",
}
WINDOW_UNKNOWN = "окно Claude Code (точка входа сессии не записана)"

DECLARED_NOT_WAITING = (
    "ожидание объявлено (board.py wait), хук Stop ещё не ждёт: ответ ляжет в реестр "
    "и в ящик спросившего, сессия получит его следующим вызовом инструмента или "
    "концом хода"
)

ROLE_COORDINATOR = "координатор"
ROLE_LOOP = "сессия цикла волн"
ROLE_UNKNOWN = "тип не записан"

MARK_SUCCESSOR = "преемник"
MARK_REPLACED = "сменён"
"""Пометки смены координатора (H-121, контракт п. 4)."""

MODEL_UNKNOWN_PREFIX = "модель не читается: "
"""Начало подписи модели, которая не прочиталась (контракт H-117, п. 1)."""


def _ms(moment: datetime | None) -> int | None:
    return round(moment.timestamp() * 1000) if moment is not None else None


def model_view(model: transcripts.Model | transcripts.Unknown) -> dict[str, Any]:
    """Модель узла для страницы: `text` всегда непуст (Р4)."""
    if isinstance(model, transcripts.Model) and model.name.strip():
        return {
            "known": True,
            "text": model.name,
            "inherited": model.inherited,
            "notes": list(model.notes),
        }
    reason = model.reason if isinstance(model, transcripts.Unknown) else "имя модели пустое"
    return {
        "known": False,
        "text": MODEL_UNKNOWN_PREFIX + (reason.strip() or "причина не названа"),
        "inherited": None,
        "notes": [],
    }


def context_view(
    usage: transcripts.Usage | transcripts.Unknown,
    model: transcripts.Model | transcripts.Unknown,
    config: Any,
) -> dict[str, Any]:
    """Контекст узла: уровень и подпись по порогам `context_budget` (H-110)."""
    budget = context_budget.state(usage, model, config)
    percent = context_budget.percent(budget.share) if budget.share is not None else None
    if budget.tokens is None:
        text = budget.reason or "расход не читается"
    elif budget.window is None or percent is None:
        text = (
            f"{context_budget.thousands(budget.tokens)} тыс. токенов; доля окна неизвестна — "
            f"{budget.reason}"
        )
    else:
        text = (
            f"{context_budget.thousands(budget.tokens)} тыс. из "
            f"{context_budget.thousands(budget.window)} тыс. — {percent} %"
        )
    return {
        "level": budget.level,
        "tokens": budget.tokens,
        "window": budget.window,
        "percent": percent,
        "text": text,
    }


PROMPT_MISSING = "начало поручения не прочиталось: первой записи субагента нет в начале стенограммы"


def prompt_view(agent: transcripts.AgentNode) -> dict[str, Any]:
    """Начало поручения субагента: текст из стенограммы или причина (Н12)."""
    text = owner_order.clean(agent.prompt) if agent.prompt else ""
    if not text:
        return {"order": None, "order_missing": PROMPT_MISSING}
    entry = owner_order.entry(
        text, since=0, source=owner_order.SOURCE_TRANSCRIPT, limit=owner_order.PROMPT_LIMIT_CHARS
    )
    return {"order": {"text": entry["text"], "chars": entry["chars"]}, "order_missing": None}


def card_label(card: dict[str, Any] | None) -> str | None:
    """«H-140 · название» для узла координатора; названия нет — номер."""
    if card is None:
        return None
    return f"{card['number']} · {card['title']}" if card["title"] else card["number"]


def _flag(kind: str, label: str, since: float | None, detail: str) -> dict[str, Any]:
    return {
        "kind": kind,
        "label": label,
        "since": round(since * 1000) if since is not None else None,
        "detail": detail,
    }


def hook_flag(entry: dict[str, object]) -> dict[str, Any]:
    """Флаг из файла сессии доски в форме страницы."""
    kind = str(entry.get("kind", ""))
    since = entry.get("since")
    detail = entry.get("detail")
    node = _flag(
        kind,
        board.WAITING_LABELS.get(kind, kind),
        float(since) if isinstance(since, int | float) else None,
        detail if isinstance(detail, str) else "",
    )
    # Снимается ли блок ответом с доски и почему нет (H-143).
    node.update(board_unblock.node_fields(entry))
    until = entry.get("until")
    node["until"] = round(until * 1000) if isinstance(until, int | float) else None
    node.update(state=STATE_BLOCKED, state_label=STATE_LABELS[STATE_BLOCKED])
    node.update(record=None, reply_mail=None, awaits=None, awaits_missing=None, window=None)
    node["answer"] = answer_kind(node)
    return node


def answer_kind(flag: dict[str, Any]) -> str:
    """Ответ, который доска даёт флагу; кнопок, которые ничего не сделают, нет."""
    if flag["record"] is not None:
        return ANSWER_DECIDE
    if not flag["unblock"]:
        return ANSWER_NONE
    return ANSWER_PERMISSION if flag["kind"] == board.WAITING_PERMISSION else ANSWER_TEXT


@dataclass
class Questions:
    """Открытые вопросы реестра: по задаче из «Задан», по номеру и вид для страницы."""

    by_task: dict[str, list[decisions.Record]] = field(default_factory=dict)
    by_number: dict[str, decisions.Record] = field(default_factory=dict)
    view: Callable[[decisions.Record], dict[str, Any]] | None = None

    def page(self, record: decisions.Record) -> dict[str, Any]:
        if self.view is None:
            return {"number": record.number, "title": record.title, "essence": record.essence}
        return self.view(record)


def reply_mail(record: decisions.Record, session_id: str) -> str | None:
    """Ключ ящика спросившего `<сессия>/<агент>` — как у `/api/mailbox`; нет адреса — `None`."""
    session, agent = decisions.asker_address(record)
    if session is None:
        return None
    if session_id.startswith(session):
        session = session_id
    return f"{session}/{agent or ''}"


def question_flag(
    record: decisions.Record,
    questions: Questions,
    *,
    session_id: str,
    entry: dict[str, Any] | None,
    declared: bool,
) -> dict[str, Any]:
    """Флаг открытого вопроса: блок, если на него объявлено ожидание, иначе спрос.

    `entry` — флаг ждущего хука с `question` этого вопроса (`hook_flag`): его
    поля снятия блока и время сохраняются, флаг один."""
    blocked = entry is not None or declared
    state = STATE_BLOCKED if blocked else STATE_ASKED
    view = questions.page(record)
    if entry is not None:
        flag = dict(entry)
        flag["kind"] = KIND_DECISION
    else:
        flag = _flag(KIND_DECISION, "", None, record.title)
        flag.update(
            unblock=False,
            unblock_note=DECLARED_NOT_WAITING if declared else None,
            question=record.number,
            wait_id=None,
            until=None,
            awaits=None,
            awaits_missing=None,
            window=None,
        )
    flag["label"] = f"{'ждёт решения' if blocked else 'спросил'} {record.number}"
    flag.update(state=state, state_label=STATE_LABELS[state], record=view)
    flag["reply_mail"] = reply_mail(record, session_id)
    flag["answer"] = answer_kind(flag)
    return flag


def flag_state(flags: Sequence[dict[str, Any]]) -> str | None:
    """Состояние узла по своим флагам: блок сильнее спроса."""
    states = {flag["state"] for flag in flags}
    if STATE_BLOCKED in states:
        return STATE_BLOCKED
    return STATE_ASKED if STATE_ASKED in states else None


def dress(
    flag: dict[str, Any],
    *,
    transcript: Path | None,
    sidechain: bool,
    window: str,
) -> dict[str, Any]:
    """Чего ждёт флаг хука без записи реестра и где окно, если с доски не снимается."""
    if flag["record"] is None:
        if flag["kind"] == board.WAITING_PERMISSION:
            if flag["detail"]:
                flag["awaits"] = {"source": AWAITS_PERMISSION, "text": flag["detail"]}
            else:
                flag["awaits_missing"] = "хук не передал инструмент и цель запроса"
        elif transcript is None:
            flag["awaits_missing"] = "стенограмма агента не найдена — вопрос не прочитать"
        else:
            say = transcripts.last_say(transcript, include_sidechain=sidechain)
            if isinstance(say, str):
                flag["awaits"] = {"source": AWAITS_TRANSCRIPT, "text": say}
            else:
                flag["awaits_missing"] = say.reason
    if flag["answer"] == ANSWER_NONE:
        flag["window"] = window
    return flag


def open_questions(
    root: Path, config: Any, today: date | None = None
) -> tuple[Questions, list[str]]:
    """Открытые вопросы реестра по задаче из поля «Задан» и по номеру; ошибка — строкой."""
    try:
        registry = decisions.Registry(root=root, config=config)
        records = registry.records()
    except Exception as exc:  # noqa: BLE001 — Н3: неполнота раздела, а не падение доски
        return Questions(), [f"реестр решений не читается — {type(exc).__name__}: {exc}"]
    board_dir = root / config.board.dir
    day = today or date.today()

    def view(record: decisions.Record) -> dict[str, Any]:
        return decisions_section.answer_view(
            record, today=day, stale_days=registry.stale_days, board_dir=board_dir
        )

    found = Questions(view=view)
    for record in records:
        if not record.is_open or record.kind != decisions.KIND_QUESTION:
            continue
        found.by_number[record.number] = record
        asked = record.fields.get(decisions.F_ASKED, "")
        for task in set(decisions.CARD_ID_RE.findall(asked)):
            found.by_task.setdefault(task, []).append(record)
    return found, []


def pending_mail(root: Path, session_id: str) -> tuple[dict[str | None, int], list[str]]:
    """Недоставленные сообщения ящика сессии по адресату (`None` — главная нить)."""
    try:
        directory = agent_mailbox.mailbox_dir(root)
        messages, bad = agent_mailbox.read_messages(directory, session_id)
        delivered = agent_mailbox.read_delivered(directory, session_id)
    except Exception as exc:  # noqa: BLE001 — Н3: неполнота раздела
        return {}, [f"сессия {session_id[:8]}: ящик не читается — {type(exc).__name__}: {exc}"]
    counts: dict[str | None, int] = {}
    for message in messages:
        if message.id not in delivered:
            counts[message.to_agent] = counts.get(message.to_agent, 0) + 1
    notes = [f"сессия {session_id[:8]}: битых строк ящика {bad}"] if bad else []
    return counts, notes


def _node(
    agent: transcripts.AgentNode,
    *,
    config: Any,
    role: str,
    task: str | None,
    order: dict[str, Any],
    flags: list[dict[str, Any]],
    mail: int,
    children: list[dict[str, Any]],
) -> dict[str, Any]:
    active = [child for child in children if not child["finished"]]
    done = [child for child in children if child["finished"]]
    key = agent.session_id if agent.agent_id is None else f"{agent.session_id}/{agent.agent_id}"
    return {
        "key": key,
        "id": agent.session_id[:8] if agent.agent_id is None else agent.agent_id[:8],
        "kind": agent.kind,
        "role": role,
        "task": task,
        "order": order["order"],
        "order_missing": order["order_missing"],
        "model": model_view(agent.model),
        "context": context_view(agent.usage, agent.model, config),
        "started": _ms(agent.started),
        "last_activity": _ms(agent.last_activity),
        "finished": bool(agent.finished),
        "mailbox": mail,
        "flags": flags,
        "state": flag_state(flags),
        "notes": list(agent.notes),
        "children": _flagged_first(active),
        "finished_children": _flagged_first(done),
    }


RANK = {STATE_BLOCKED: 0, STATE_ASKED: 1, None: 2}


def _subtree_rank(node: dict[str, Any]) -> int:
    """0 — блок в поддереве, 1 — только спрос, 2 — ничего."""
    children = (*node["children"], *node["finished_children"])
    return min([RANK[node["state"]], *(_subtree_rank(child) for child in children)])


def _flagged_first(nodes: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Узлы с блоком в поддереве — первыми, со спросом — за ними; порядок групп сохраняется."""
    return sorted(nodes, key=_subtree_rank)


def count_state(nodes: Sequence[dict[str, Any]], state: str) -> int:
    """Число флагов дерева в состоянии `state`."""
    return sum(
        sum(1 for flag in node["flags"] if flag["state"] == state)
        + count_state([*node["children"], *node["finished_children"]], state)
        for node in nodes
    )


def count_flagged(nodes: Sequence[dict[str, Any]]) -> int:
    """Число блоков дерева — столько строк в панели «Нужен владелец» и на вкладке."""
    return count_state(nodes, STATE_BLOCKED)


def _transcript_of(
    info: board.SessionInfo, projects: Path | transcripts.Unknown
) -> tuple[Path | None, str | None]:
    """Файл главной нити сессии или причина, по которой его нет."""
    tried: list[str] = []
    if info.transcript:
        path = Path(info.transcript)
        if path.is_file():
            return path, None
        tried.append(str(path))
    if isinstance(projects, transcripts.Unknown):
        if not tried:
            return None, projects.reason
    else:
        path = projects / f"{info.session_id}.jsonl"
        if path.is_file():
            return path, None
        tried.append(str(path))
    return None, "стенограмма не найдена: " + ", ".join(tried)


def session_node(
    info: board.SessionInfo,
    view: transcripts.SessionView | None,
    reason: str | None,
    *,
    config: Any,
    questions: Questions,
    mail: dict[str | None, int],
    card: dict[str, Any] | None = None,
    awaits: dict[str, object] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Узел сессии с поддеревом и строки неполноты сессии.

    `card` — `sessions.card_view`; `awaits` — объявление ожидания сессии
    (`board_unblock.declared`, H-143): вопрос из него — блок, а не спрос."""
    incomplete: list[str] = []
    waiting = dict(info.waiting)
    declared = awaits.get("question") if awaits else None
    if view is None:
        root_agent = transcripts.AgentNode(
            agent_id=None,
            kind=transcripts.KIND_SESSION,
            session_id=info.session_id,
            transcript=None,
            model=transcripts.Unknown(reason or "стенограмма не найдена"),
            usage=transcripts.Unknown(reason or "стенограмма не найдена"),
        )
        incomplete.append(f"сессия {info.short_id}: {reason or 'стенограмма не найдена'}")
        children: list[dict[str, Any]] = []
    else:
        root_agent = view.root
    where = WINDOWS.get(root_agent.entrypoint or "", WINDOW_UNKNOWN)
    label = card_label(card)
    window = f"сессия {info.short_id}" + (f" ({label})" if label else "") + f": {where}"
    taken: set[str] = set()

    def flags_of(entry: dict[str, object], agent: transcripts.AgentNode | None) -> dict[str, Any]:
        """Флаг хука; ждёт ответа на открытый вопрос — один флаг вопроса."""
        flag = hook_flag(entry)
        record = questions.by_number.get(flag["question"] or "")
        if record is not None:
            taken.add(record.number)
            return question_flag(
                record, questions, session_id=info.session_id, entry=flag, declared=True
            )
        source = agent.transcript if agent is not None else root_agent.transcript
        return dress(
            flag,
            transcript=source,
            sidechain=agent is not None and agent.agent_id is not None,
            window=window,
        )

    if view is not None:
        incomplete.extend(f"сессия {info.short_id}: {line}" for line in view.incomplete)

        def build(agent: transcripts.AgentNode) -> dict[str, Any]:
            entry = waiting.pop(agent.agent_id or "", None)
            return _node(
                agent,
                config=config,
                role=agent.agent_type or ROLE_UNKNOWN,
                task=agent.description,
                order=prompt_view(agent),
                flags=[flags_of(entry, agent)] if entry is not None else [],
                mail=mail.get(agent.agent_id, 0),
                children=[build(child) for child in agent.children],
            )

        children = [build(child) for child in root_agent.children]
    session_flags: list[dict[str, Any]] = []
    main_entry = waiting.pop(board.SESSION_FLAG_KEY, None)
    if main_entry is not None:
        session_flags.append(flags_of(main_entry, None))
    for agent_id, entry in sorted(waiting.items()):
        stray = hook_flag(entry)
        stray["detail"] = f"субагент {agent_id[:8]} не найден в стенограмме" + (
            f"; {stray['detail']}" if stray["detail"] else ""
        )
        # Стенограммы субагента нет — чего он ждёт, не прочитать.
        session_flags.append(dress(stray, transcript=None, sidechain=True, window=window))
    asked = {record.number: record for record in questions.by_task.get(info.task or "", [])}
    if isinstance(declared, str) and declared in questions.by_number:
        asked.setdefault(declared, questions.by_number[declared])
    question_flags = [
        question_flag(
            record,
            questions,
            session_id=info.session_id,
            entry=None,
            declared=record.number == declared,
        )
        for number, record in sorted(asked.items())
        if number not in taken
    ]
    # Блоки — первыми и на карточке: порядок флагов — порядок пометок.
    question_flags.sort(key=lambda flag: RANK[flag["state"]])
    loop = root_agent.entrypoint == ENTRY_LOOP
    node = _node(
        root_agent,
        config=config,
        role=ROLE_LOOP if loop else ROLE_COORDINATOR,
        task=card_label(card),
        order=sessions.order_view(info),
        flags=session_flags + question_flags,
        mail=mail.get(None, 0),
        children=children,
    )
    node["loop"] = loop
    node["heartbeat"] = round(info.heartbeat * 1000)
    return node, incomplete


def succession_of(desk: board.Board, session_id: str) -> dict[str, Any]:
    """Поля смены из файла сессии доски: `succeeds` и `succeeded_by`, если есть.

    `SessionInfo` их не несёт (`tools/board.py` вне файлов H-121) — файл
    читается здесь; битый или без полей — пусто, пометки нет."""
    record = desk._read_session(desk._session_path(session_id)) or {}
    found: dict[str, Any] = {}
    succeeds = record.get("succeeds")
    if isinstance(succeeds, str) and succeeds:
        found["succeeds"] = succeeds
    successor = record.get("succeeded_by")
    if isinstance(successor, dict):
        found["succeeded_by"] = successor
    return found


def mark_succession(node: dict[str, Any], links: dict[str, Any]) -> None:
    """Пометка «преемник <сессия>» / «сменён» на узле сессии (H-121, п. 4)."""
    node["succession"] = None
    successor = links.get("succeeded_by")
    if isinstance(successor, dict):
        other = str(successor.get("session_id") or successor.get("name") or "")[:8]
        label = f"{MARK_REPLACED} ({MARK_SUCCESSOR} {other})" if other else MARK_REPLACED
        if successor.get("loop") is not None:
            label = f"{MARK_REPLACED} (смена цикла, волна {successor['loop']})"
        node["succession"] = {"mark": MARK_REPLACED, "label": label, "other": other or None}
    elif links.get("succeeds"):
        other = str(links["succeeds"])[:8]
        label = f"{MARK_SUCCESSOR} {other}"
        node["succession"] = {"mark": MARK_SUCCESSOR, "label": label, "other": other}
    if node["succession"] is not None:
        node["role"] = f"{node['role']}, {node['succession']['label']}"


def build(
    root: Path,
    config: Any,
    *,
    home: Path | None = None,
    desk: board.Board | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Данные раздела: `home` — домашний каталог для поиска стенограмм (тесты)."""
    desk = desk or board.Board(base=root / config.board.dir, root=root)
    live = desk.others("")
    incomplete: list[str] = []
    projects = transcripts.project_dir(root, home=home)
    questions, notes = open_questions(root, config, today)
    incomplete.extend(notes)
    nodes: list[dict[str, Any]] = []
    for info in live:
        path, reason = _transcript_of(info, projects)
        view = transcripts.session_view(path) if path is not None else None
        mail, mail_notes = pending_mail(root, info.session_id)
        incomplete.extend(mail_notes)
        node, lines = session_node(
            info,
            view,
            reason,
            config=config,
            questions=questions,
            mail=mail,
            card=sessions.card_view(root, info.task),
            awaits=board_unblock.declared(desk, info.session_id),
        )
        mark_succession(node, succession_of(desk, info.session_id))
        incomplete.extend(lines)
        nodes.append(node)
    nodes.sort(key=lambda node: node["heartbeat"], reverse=True)
    nodes = _flagged_first(nodes)
    flagged = count_flagged(nodes)
    return {
        "data": {
            "count": flagged if flagged else None,
            "flagged": flagged,
            "asked": count_state(nodes, STATE_ASKED),
            "warn_percent": round(context_budget.WARN_SHARE * 100),
            "block_percent": round(context_budget.BLOCK_SHARE * 100),
            "sessions": [node for node in nodes if not node["loop"]],
            "loop": [node for node in nodes if node["loop"]],
        },
        "incomplete": incomplete,
    }


def collect(root: Path, config: Any) -> dict[str, Any]:
    return build(root, config)
