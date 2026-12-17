"""Раздел «Harness runtime» доски 3.0 (H-172): PRD в работе, их агенты и что ждёт владельца.

Проект — `docs/harness3/architecture.md`, «Доска 3.0». Эпизод: разделы
«Сессии» и «Агенты» 2.0 показывали сессии, а не задачи — владелец не видел,
какие PRD сейчас в работе и что от него ждут.

**Блок PRD** появляется, пока у PRD есть живая сессия — аренда диспетчера
(`tools/harness_dispatcher.py`, H-169) с живым процессом — и исчезает без неё.
Кроме того блок держит то, что ждёт владельца без живой сессии (`why`):
вопросы владельцу на этапе IDEA «вопросы» (тимлид записал их и завершился,
отвечает владелец — иначе вопрос с доски не увидеть), блокер тимлида и
остановленная аренда диспетчера (третий сбой). Вопросы владельцу на других
этапах блок не держат: в черновиках 17 перенесённых PRD — десятки
неотвеченных Q-NNN реестра 2.0, ответ на них идёт через продакта.

Блок — номер, название, статус (из дерева с поправкой на ветку
`p/PRD-NNN`, `harness_dispatcher.read_snapshot`), ссылка на `prd.md` (в
worktree ветки PRD, если он есть: там живой файл), агенты, действия владельца.

**Агент** — сессия аренды: роль и вид работы, номер процесса, начало аренды;
стенограмма — сессия `claude -p` (`sdk-cli`), чьё поручение — текст задания
аренды и которая началась не раньше аренды (у перезапуска то же задание:
берётся последняя). Ищется в папке стенограмм рабочего каталога аренды
(`Lease.cwd`, H-187, F-271): тимлид реализации работает в worktree ветки PRD,
и Claude Code пишет его стенограмму и стенограммы его субагентов в папку
этого каталога, не основного дерева. Из стенограммы (`tools/transcripts.py`) — модель,
контекст (`tools/context_budget.py`), последняя активность, последнее
сообщение (`transcripts.last_say`); субагенты сессии (программисты тимлида) —
агентами того же блока. Стенограмма не нашлась — модель и контекст с
причиной, строка неполноты (Н12).

**Действия владельца** — `tools/prd_answer.py`: вопросы с вариантами и блокеры;
плюс записи `owner-actions.jsonl` диспетчера. Последние — ещё и общим
списком раздела с пометкой «ждёт» (аренда остановлена) или «снято»; у ждущей
— команда снятия остановки дословно (`restart`, H-195), запись о снятой
остановке (`kind: restart`) ждущей не бывает.

**Журнал** — журнал доски, как в разделе «Сессии» 2.0 (`board.journal_tail`).

**Диспетчер** — возраст метки живости на момент снимка (`heartbeat_age`) и
момент снимка (`snapshot_at`): страница показывает возраст метки как он был
при сборке, а снимок старше периода `[board] refresh_seconds` — отдельно, своим
возрастом (F-271: от «сейчас» застывший снимок читался «метка 15 мин назад»
при живом диспетчере). Снимок без хуков держит `board_server.SnapshotKeeper`.

Только stdlib.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import board
import context_budget
import harness_config
import harness_dispatcher as dispatcher
import main_lock
import prd
import prd_answer
import prd_model as model
import transcripts

NAME = "runtime"
TITLE = "Harness runtime"
ORDER = 15
"""Сразу за «Сессиями» 2.0 (10); их и «Агентов» уберёт H-173 — раздел станет первым."""

ENTRY_CLI = "sdk-cli"
"""Точка входа сессий `claude -p` (сверено H-105): так их запускает диспетчер."""

START_SLACK_SECONDS = 120
"""Насколько стенограмма может начаться раньше записи аренды: аренда пишется
после запуска процесса, часы стенограммы — UTC с точностью до мс."""

JOURNAL_ROWS = 20
DISPATCHER_ROWS = 10

WHY_LEASE = "lease"
WHY_QUESTIONS = "questions"
WHY_BLOCKER = "blocker"
WHY_DISPATCHER = "dispatcher"

QUESTIONS_STAGE = model.STAGES[2]
"""Этап IDEA «вопросы» — на нём ждут ответов (`/product-coordinate`, шаг 2)."""

IN_BRANCH = (model.IN_PROGRESS, model.QA)
"""Статусы, в которых PRD живёт в ветке `p/PRD-NNN` (F-253)."""

MODEL_UNKNOWN = "модель не читается: "

Alive = Callable[[int], bool]


def _ms(moment: datetime | float | None) -> int | None:
    if moment is None:
        return None
    if isinstance(moment, datetime):
        return round(moment.timestamp() * 1000)
    return round(moment * 1000)


def model_view(found: transcripts.Model | transcripts.Unknown) -> dict[str, Any]:
    if isinstance(found, transcripts.Model) and found.name.strip():
        return {"known": True, "text": found.name}
    reason = found.reason if isinstance(found, transcripts.Unknown) else "имя модели пустое"
    return {"known": False, "text": MODEL_UNKNOWN + (reason.strip() or "причина не названа")}


def context_view(
    usage: transcripts.Usage | transcripts.Unknown,
    found: transcripts.Model | transcripts.Unknown,
    config: Any,
) -> dict[str, Any]:
    budget = context_budget.state(usage, found, config)
    share = context_budget.percent(budget.share) if budget.share is not None else None
    if budget.tokens is None:
        text = budget.reason or "расход не читается"
    elif budget.window is None or share is None:
        text = f"{context_budget.thousands(budget.tokens)} тыс. токенов; окно неизвестно"
    else:
        # Процент показывает чип рядом — в тексте он был бы вторым разом.
        text = (
            f"{context_budget.thousands(budget.tokens)} тыс. из "
            f"{context_budget.thousands(budget.window)} тыс. токенов"
        )
    return {"level": budget.level, "percent": share, "text": text}


def _say(path: Path | None, *, sidechain: bool) -> tuple[str | None, str | None]:
    if path is None:
        return None, "стенограммы нет — последнее сообщение не прочитать"
    said = transcripts.last_say(path, include_sidechain=sidechain)
    if isinstance(said, str):
        return said, None
    return None, said.reason


def agent_view(
    node: transcripts.AgentNode,
    config: Any,
    *,
    role: str,
    kind: str | None,
    started: float | None,
    pid: int | None,
) -> dict[str, Any]:
    sidechain = node.agent_id is not None
    said, missing = _say(node.transcript, sidechain=sidechain)
    begin = _ms(started) if started is not None else _ms(node.started)
    return {
        "key": node.session_id if not sidechain else f"{node.session_id}/{node.agent_id}",
        "id": (node.agent_id or node.session_id)[:8],
        "role": role,
        "kind": kind,
        "task": node.description,
        "pid": pid,
        "model": model_view(node.model),
        "context": context_view(node.usage, node.model, config),
        "started": begin,
        "last_activity": _ms(node.last_activity),
        "say": said,
        "say_missing": missing,
    }


def _subagents(node: transcripts.AgentNode, config: Any) -> list[dict[str, Any]]:
    """Незавершённые субагенты сессии — плоско: программисты тимлида, их вложенные."""
    found: list[dict[str, Any]] = []
    for child in node.children:
        if child.finished:
            continue
        found.append(
            agent_view(
                child,
                config,
                role=child.agent_type or "субагент",
                kind=None,
                started=None,
                pid=None,
            )
        )
        found.extend(_subagents(child, config))
    return found


def find_session(
    lease: dispatcher.Lease, views: list[transcripts.SessionView]
) -> transcripts.SessionView | None:
    """Сессия аренды: `claude -p` с заданием аренды, начатая не раньше аренды; последняя."""
    since = lease.started - START_SLACK_SECONDS
    found = [
        view
        for view in views
        if view.root.entrypoint == ENTRY_CLI
        and (view.root.prompt or "").strip() == lease.prompt.strip()
        and view.root.started is not None
        and view.root.started.timestamp() >= since
    ]
    found.sort(key=lambda view: view.root.started or datetime.min.replace(tzinfo=UTC))
    return found[-1] if found else None


def lease_agents(
    lease: dispatcher.Lease,
    views: list[transcripts.SessionView] | None,
    reason: str | None,
    config: Any,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Агенты аренды: сессия и её субагенты; строки неполноты."""
    view = find_session(lease, views) if views is not None else None
    if view is None:
        why = reason or (
            f"стенограмма сессии {lease.key} (процесс {lease.pid}) не найдена: нет `claude -p` "
            "с заданием аренды после её начала"
        )
        unknown = transcripts.Unknown(why)
        node = transcripts.AgentNode(
            agent_id=None,
            kind=transcripts.KIND_SESSION,
            session_id=lease.key,
            transcript=None,
            model=unknown,
            usage=unknown,
        )
        agent = agent_view(
            node, config, role=lease.role, kind=lease.kind, started=lease.started, pid=lease.pid
        )
        agent["id"] = None
        return [agent], [why]
    agent = agent_view(
        view.root, config, role=lease.role, kind=lease.kind, started=lease.started, pid=lease.pid
    )
    lines = [f"{lease.key}: {line}" for line in view.incomplete]
    return [agent, *_subagents(view.root, config)], lines


def read_owner_actions(path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """Записи `owner-actions.jsonl` диспетчера; битая строка — неполнота."""
    if not path.is_file():
        return [], []
    records: list[dict[str, Any]] = []
    bad = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            data = json.loads(line)
        except ValueError:
            bad += 1
            continue
        if isinstance(data, dict) and isinstance(data.get("prds"), list):
            records.append(data)
        else:
            bad += 1
    notes = [f"действия диспетчера: битых строк {bad} в {path.name}"] if bad else []
    return records, notes


def _link(path: Path, board_dir: Path) -> str:
    try:
        return Path(os.path.relpath(path, board_dir)).as_posix()
    except ValueError:  # другой диск Windows — путь не относительный
        return path.resolve().as_uri()


def _worktrees(root: Path) -> dict[str, Path]:
    """Worktree веток: ветка → каталог (`git worktree list`); без git — пусто."""
    done = dispatcher._git(root, "worktree", "list", "--porcelain")
    found: dict[str, Path] = {}
    current: Path | None = None
    for line in done.stdout.splitlines() if done.returncode == 0 else []:
        if line.startswith("worktree "):
            current = Path(line[len("worktree ") :])
        elif line.startswith("branch refs/heads/") and current is not None:
            found[line[len("branch refs/heads/") :]] = current
    return found


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def build(
    root: Path,
    config: Any,
    *,
    alive: Alive = main_lock.pid_alive,
    home: Path | None = None,
    worktrees: Callable[[Path], dict[str, Path]] = _worktrees,
    now: float | None = None,
) -> dict[str, Any]:
    """Данные раздела; `alive`, `home`, `worktrees`, `now` подменяют тесты."""
    incomplete: list[str] = []
    moment = time.time() if now is None else now
    try:
        paths = dispatcher.Paths.of(root, config.harness3_settings())
        base, _ = prd.prd_dir(root)
    except (harness_config.ConfigError, prd.PrdError) as error:
        # Проект без харнесса 3.0: раздел пуст и говорит почему (Н12), доска цела.
        return {"data": None, "incomplete": [f"харнесс 3.0 не настроен — {error}"]}
    board_dir = root / config.board.dir
    folders = (
        {
            match.group(1): entry
            for entry in sorted(base.iterdir())
            if (match := model.DIR_RE.match(entry.name)) and entry.is_dir()
        }
        if base.is_dir()
        else {}
    )
    snapshot = dispatcher.read_snapshot(root)

    leases = dispatcher.read_leases(paths.leases)
    live = [
        lease for lease in leases.values() if lease.pid and not lease.stopped and alive(lease.pid)
    ]
    stopped = {key for key, lease in leases.items() if lease.stopped}

    # Стенограммы — по рабочему каталогу аренды: у каждого worktree своя папка.
    by_dir: dict[str, list[dispatcher.Lease]] = {}
    for lease in live:
        by_dir.setdefault(lease.cwd or str(root), []).append(lease)
    found_views: dict[str, tuple[list[transcripts.SessionView] | None, str | None]] = {}
    for where, group in by_dir.items():
        projects = transcripts.project_dir(where, home=home)
        if isinstance(projects, transcripts.Unknown):
            found_views[where] = (None, f"каталог стенограмм не найден — {projects.reason}")
            continue
        since = min(lease.started for lease in group) - START_SLACK_SECONDS
        scanned = transcripts.sessions(projects, active_within=max(0.0, moment - since))
        found_views[where] = (scanned, None)

    actions, notes = read_owner_actions(paths.home / dispatcher.OWNER_ACTIONS_NAME)
    incomplete.extend(notes)
    branch_trees = (
        worktrees(root) if any(view.status in IN_BRANCH for view in snapshot.prds.values()) else {}
    )

    blocks: dict[str, dict[str, Any]] = {}

    def block(number: str) -> dict[str, Any]:
        if number not in blocks:
            view = snapshot.prds.get(number)
            folder = folders.get(number)
            live_tree = branch_trees.get(f"{model.BRANCH_PREFIX}{number}")
            target = None
            if live_tree is not None and folder is not None:
                target = live_tree / folder.relative_to(root) / model.PRD_FILE
            elif folder is not None:
                target = folder / model.PRD_FILE
            blocks[number] = {
                "number": number,
                "title": view.title if view else "",
                "status": view.state if view else "PRD не найден в дереве и ветках",
                "link": _link(target, board_dir) if target is not None else None,
                "why": [],
                "agents": [],
                "questions": [],
                "blockers": [],
                "dispatcher": [],
            }
        return blocks[number]

    def mark(entry: dict[str, Any], why: str) -> None:
        if why not in entry["why"]:
            entry["why"].append(why)

    for lease in sorted(live, key=lambda item: item.started):
        views, reason = found_views[lease.cwd or str(root)]
        agents, lines = lease_agents(lease, views, reason, config)
        incomplete.extend(lines)
        for number in lease.prds:
            entry = block(number)
            mark(entry, WHY_LEASE)
            entry["agents"].extend(agents)

    for number, view in snapshot.prds.items():
        folder = folders.get(number)
        if folder is None:
            continue
        if view.status == model.IDEA and view.stage == QUESTIONS_STAGE:
            doc = model.parse_prd(_read(folder / model.PRD_FILE))
            questions = prd_answer.owner_questions(doc)
            if questions:
                entry = block(number)
                mark(entry, WHY_QUESTIONS)
                entry["questions"] = [
                    {
                        "text": q.text,
                        "shown": prd_answer.shown_question(q.text),
                        "to": q.to,
                        "variants": list(q.variants),
                    }
                    for q in questions
                ]
        journal_dir = folder
        live_tree = branch_trees.get(f"{model.BRANCH_PREFIX}{number}")
        if view.status in IN_BRANCH and live_tree is not None:
            journal_dir = live_tree / folder.relative_to(root)
        found = prd_answer.blockers(_read(journal_dir / model.JOURNAL_FILE))
        if found:
            entry = block(number)
            mark(entry, WHY_BLOCKER)
            entry["blockers"] = [
                {"date": item.date, "role": item.role, "text": item.text} for item in found
            ]

    history: list[dict[str, Any]] = []
    for record in actions:
        key = str(record.get("key", ""))
        waiting = key in stopped and record.get("kind") != dispatcher.ACTION_RESTART
        prds = [str(n) for n in record["prds"]]
        row: dict[str, Any] = {
            "at": str(record.get("at", "")),
            "prds": prds,
            "role": str(record.get("role", "")),
            "text": str(record.get("text", "")),
            "waiting": waiting,
            "restart": dispatcher.RESTART_COMMAND.format(key=key) if waiting else None,
        }
        history.append(row)
        if waiting:
            for number in prds:
                entry = block(number)
                mark(entry, WHY_DISPATCHER)
                entry["dispatcher"].append(row)

    order = {number: index for index, number in enumerate(snapshot.order)}
    ordered = sorted(
        blocks.values(), key=lambda item: (order.get(item["number"], 10**6), item["number"])
    )
    pending = sum(
        len(item["questions"]) + len(item["blockers"]) + len(item["dispatcher"]) for item in ordered
    )

    desk = board.Board(base=board_dir, root=root)
    journal = desk.journal_tail(JOURNAL_ROWS)
    if len(journal) >= JOURNAL_ROWS:
        incomplete.append(f"журнал: показаны {JOURNAL_ROWS} последних записей")
    if len(history) > DISPATCHER_ROWS:
        incomplete.append(
            f"действия диспетчера: показаны {DISPATCHER_ROWS} последних из {len(history)}"
        )
    beat = dispatcher.liveness(root, now=moment)
    return {
        "data": {
            "count": pending or None,
            "pending": pending,
            "blocks": ordered,
            "dispatcher": {
                "heartbeat": _ms(beat.beat),
                "heartbeat_age": None if beat.age is None else round(beat.age),
                "alive": beat.alive,
                "snapshot_at": _ms(moment),
                "refresh_seconds": config.board.refresh_seconds,
                "paused": paths.pause.is_file(),
                "actions": list(reversed(history[-DISPATCHER_ROWS:])),
            },
            "journal": [
                {"id": entry.get("short_id", "?"), "text": entry.get("text", "")}
                for entry in reversed(journal)
            ],
        },
        "incomplete": incomplete,
    }


def collect(root: Path, config: Any) -> dict[str, Any]:
    return build(root, config)
