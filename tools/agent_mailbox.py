"""Ящик агента: сообщения работающему агенту, доставка хуком в контекст (H-123).

Задача H-123 (веха M-Harness2, решение владельца 3.12.2026 — Р5;
`docs/harness2/architecture.md`, «Сообщения агентам»). Эпизод 3.12.2026:
владелец не смог передать ответы на вопросы плана работающему
субагенту-планировщику — правки внесли после его завершения отдельным проходом
и пересборкой коммита ветки.

Имя модуля — `agent_mailbox`, а не `mailbox` карточки: `mailbox` — модуль
стандартной библиотеки, и mypy (файлы `tools/` без пакетов) отказывается
проверять модуль, который его затеняет; `import mailbox` к тому же мог бы
молча взять библиотечный.

## Ящик

`<[board] dir>/mailbox/<session_id>.jsonl` — каталог доски из настроек
(`tools/harness_config.py`, H-104; у Roomtie `.claude/board/`). Строка —
сообщение `{id, at, from, to_session, to_agent, text, reply_to}`; файл только
дописывается, под замком `<session_id>.lock` (O_CREAT|O_EXCL). Отметки
доставки — отдельный файл `<session_id>.delivered.jsonl` (`{id, at,
agent_id}`): ящик не переписывается, читатель и писатель не спорят за один
файл. `to_agent = null` — главной нити сессии, иначе — субагенту с этим
`agent_id`.

## Доставка

Хук `tools/hooks/mailbox_deliver.py` на `PostToolUse` и `PostToolUseFailure`
зовёт `deliver()`: недоставленные сообщения себе уходят
`hookSpecificOutput.additionalContext`, ставятся отметки. Главной нити
достаются и сообщения субагентам, которые успели завершиться (`finished` в
`meta.json`), — с пометкой «адресат <agent_id> завершён». Чтобы хук на
каждом вызове не разбирал ящик, после проверки пишется отпечаток ящика
(`<session_id>.<получатель>.seen`: размер и `mtime_ns`); ящик только
дописывается, поэтому новое сообщение всегда меняет размер.

## Адресат закончил

`send` смотрит, жив ли адресат:

* субагент с `finished: true` в `meta.json` — сообщение уходит главной нити его
  сессии с пометкой «адресат <agent_id> завершён»: завершённый `Agent` не
  продолжается;
* сессия закрыта (запись доски `sessions/<id>.json`, `closed: true` — её
  ставит `SessionEnd`) и запускалась `claude -p` (`entrypoint` стенограммы —
  `sdk-cli`, сверено пробой H-123) — `--resume` продолжает её
  `claude --resume <id> -p "<сообщение>"`; без флага сообщение ждёт, и вывод
  это говорит. CLI — общая `succession.find_cli` (F-212, F-233: `claude.CMD`
  из `PATH` на машине владельца не запускается); пакетный файл не
  годится — cmd.exe режет `-p` на переводе строки и толкует `& | ^ %` текста.
  Доставленным сообщение помечается, только если процесс продолжения
  стартовал и не вышел с ошибкой за `RESUME_CHECK_SECONDS`; иначе оно ждёт в
  ящике, а результат (`SendResult.resumed`, `incomplete`) называет причину;
* живая сессия — «доставится при следующем вызове инструмента»: сессия,
  ждущая ввода, хуком доставки не достигается — кроме объявившей ожидание
  (`board.py wait`): её ход держит хук `Stop` и продолжает с сообщением
  (H-143, `tools/board_unblock.py`).

Сессию можно назвать префиксом id (так её показывает доска и пишет поле
«Задан» реестра): единственное совпадение среди стенограмм проекта и записей
доски даёт полный id.

## Команды

    python tools/agent_mailbox.py send --session ID [--agent AID] [--from КТО]
        [--resume] [--claude PATH] "текст"

Без `--claude` CLI ищет `succession.find_cli` (`HARNESS_CLAUDE_CLI`, `claude`
из `PATH`, CLI расширения VS Code — первый, чей `--version` выходит с кодом 0).
    python tools/agent_mailbox.py list [--session ID] [--pending]

Свой id агент знает из окружения: `CLAUDE_CODE_SESSION_ID` (Claude Code
задаёт его процессам сессии).

Только stdlib; путей проекта в коде нет — всё из настроек H-104.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

import harness_config  # noqa: E402
import quiet_children  # noqa: E402
import succession  # noqa: E402
import transcripts  # noqa: E402

MAILBOX_DIRNAME = "mailbox"
"""Подкаталог ящиков в каталоге доски."""

OWNER = "владелец"
"""Отправитель по умолчанию: сообщения через доску пишет владелец (Р5)."""

CONTEXT_LIMIT = 10_000
"""Предел `additionalContext` в символах (документация хуков Claude Code,
3.12.2026: длиннее — текст уходит в файл, а в контекст — превью). Режем сами,
с путём ящика: так агент знает, где полный текст."""

MAIN_RECIPIENT = "main"
"""Имя получателя «главная нить» в файле отпечатка."""

ENTRYPOINT_CLI = "sdk-cli"
"""`entrypoint` стенограммы у `claude -p` (проба H-123 на 2.1.334 и 2.1.335;
`tools/transcripts.py`). Только такую сессию `--resume` продолжает без человека."""

LOCK_TIMEOUT_SECONDS = 5.0
LOCK_STALE_SECONDS = 30.0
"""Замок старше этого брошен упавшим процессом: запись в ящик — миллисекунды,
и полминуты с запасом перекрывают самый медленный диск."""

RESUME_CHECK_SECONDS = 2.0
"""Сколько ждать, не выйдет ли процесс продолжения сразу (F-233). Проба
7.12.2026: несовместимый `claude.CMD` выходит с кодом 1 меньше чем за секунду;
рабочий CLI до первого вызова инструмента идёт секунды (ответ сессии — ~3,7 с),
поэтому отметка доставки после проверки хук продолжения не опережает."""

BATCH_SUFFIXES = (".cmd", ".bat")
"""CLI-обёртки, которые запускает cmd.exe: аргумент `-p` рвётся на переводе
строки, а `& | ^ %` текста владельца cmd.exe исполняет — такой CLI не берётся."""

LOG_TAIL = 300
"""Сколько последних символов журнала запуска войдёт в причину отказа."""

_UNSAFE = re.compile(r"[^A-Za-z0-9_-]")


class MailboxError(Exception):
    """Команда ящика не исполнима: нет адресата, замок не взят, продолжение невозможно."""


@dataclass(frozen=True)
class Message:
    id: str
    at: str
    sender: str
    to_session: str
    to_agent: str | None
    text: str
    reply_to: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "at": self.at,
            "from": self.sender,
            "to_session": self.to_session,
            "to_agent": self.to_agent,
            "text": self.text,
            "reply_to": self.reply_to,
        }

    @staticmethod
    def from_json(data: object) -> Message | None:
        if not isinstance(data, dict):
            return None
        fields = (data.get("id"), data.get("at"), data.get("to_session"), data.get("text"))
        if not all(isinstance(value, str) for value in fields):
            return None
        agent = data.get("to_agent")
        reply = data.get("reply_to")
        sender = data.get("from")
        return Message(
            id=str(data["id"]),
            at=str(data["at"]),
            sender=sender if isinstance(sender, str) else OWNER,
            to_session=str(data["to_session"]),
            to_agent=agent if isinstance(agent, str) and agent else None,
            text=str(data["text"]),
            reply_to=reply if isinstance(reply, str) and reply else None,
        )


@dataclass
class SendResult:
    message: Message
    path: Path
    lines: list[str] = field(default_factory=list)
    """Что стало с сообщением: где лежит, когда дойдёт, перенаправлено ли."""
    resumed: bool | None = None
    """Продолжение закрытой `claude -p`: `None` — не просили, `False` — не
    состоялось (сообщение ждёт в ящике, причина — в `incomplete`)."""
    incomplete: list[str] = field(default_factory=list)
    """Что из просимого не сделано и почему (Н12); пусто — сделано всё."""


class Process(Protocol):
    """Процесс продолжения: номер и ожидание выхода (`subprocess.Popen`)."""

    @property
    def pid(self) -> int: ...

    def wait(self, timeout: float | None = None) -> int: ...


Launcher = Callable[[list[str], Path, Path], Process]
"""Запуск продолжения: команда, рабочий каталог, журнал запуска."""

CliFinder = Callable[[str | None], str]
"""Поиск CLI по явному пути или без него; не нашёл — `succession.SuccessionError`."""


# --- пути -----------------------------------------------------------------------------


def safe_name(session: str) -> str:
    """Имя файла сессии: id сессии — uuid, но аргумент приходит из командной строки."""
    return _UNSAFE.sub("_", session)


def board_dir(root: Path) -> Path:
    config = harness_config.load(root)
    return config.resolve(config.board.dir)


def mailbox_dir(root: Path) -> Path:
    return board_dir(root) / MAILBOX_DIRNAME


def box_path(directory: Path, session: str) -> Path:
    return directory / f"{safe_name(session)}.jsonl"


def delivered_path(directory: Path, session: str) -> Path:
    return directory / f"{safe_name(session)}.delivered.jsonl"


def stamp_path(directory: Path, session: str, agent_id: str | None) -> Path:
    recipient = safe_name(agent_id) if agent_id else MAIN_RECIPIENT
    return directory / f"{safe_name(session)}.{recipient}.seen"


def _now(now: datetime | None) -> str:
    return (now or datetime.now().astimezone()).isoformat(timespec="seconds")


# --- замок и чтение -------------------------------------------------------------------


@contextlib.contextmanager
def locked(directory: Path, session: str, timeout: float = LOCK_TIMEOUT_SECONDS) -> Iterator[None]:
    """Замок ящика сессии: файл `<session>.lock`, созданный атомарно."""
    directory.mkdir(parents=True, exist_ok=True)
    lock = directory / f"{safe_name(session)}.lock"
    deadline = time.monotonic() + timeout
    while True:
        try:
            handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            with contextlib.suppress(OSError):
                if time.time() - lock.stat().st_mtime > LOCK_STALE_SECONDS:
                    lock.unlink()
                    continue
            if time.monotonic() > deadline:
                raise MailboxError(f"замок {lock} не освобождён за {timeout:.0f} с") from None
            time.sleep(0.01)
            continue
        os.close(handle)
        break
    try:
        yield
    finally:
        with contextlib.suppress(FileNotFoundError):
            lock.unlink()


def _jsonl(path: Path) -> tuple[list[object], int]:
    """Строки JSON файла и число битых: битая строка не роняет чтение, но считается."""
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return [], 0
    items: list[object] = []
    bad = 0
    for line in raw.splitlines():
        if not line.strip():
            continue
        try:
            items.append(json.loads(line))
        except json.JSONDecodeError:
            bad += 1
    return items, bad


def read_messages(directory: Path, session: str) -> tuple[list[Message], int]:
    items, bad = _jsonl(box_path(directory, session))
    messages: list[Message] = []
    for item in items:
        message = Message.from_json(item)
        if message is None:
            bad += 1
        else:
            messages.append(message)
    return messages, bad


def read_delivered(directory: Path, session: str) -> dict[str, dict[str, Any]]:
    items, _ = _jsonl(delivered_path(directory, session))
    marks: dict[str, dict[str, Any]] = {}
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            marks.setdefault(item["id"], item)
    return marks


def _append(path: Path, records: Sequence[dict[str, Any]]) -> None:
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def _mark(
    directory: Path, session: str, ids: Sequence[str], agent_id: str | None, at: str, **extra: str
) -> None:
    _append(
        delivered_path(directory, session),
        [{"id": number, "at": at, "agent_id": agent_id, **extra} for number in ids],
    )


def append_message(
    directory: Path,
    session: str,
    text: str,
    *,
    agent: str | None,
    sender: str,
    reply_to: str | None,
    now: datetime | None = None,
) -> Message:
    """Дописать сообщение под замком; номер — следующий по счёту строк ящика."""
    with locked(directory, session):
        messages, bad = read_messages(directory, session)
        message = Message(
            id=f"m{len(messages) + bad + 1}",
            at=_now(now),
            sender=sender,
            to_session=session,
            to_agent=agent,
            text=text,
            reply_to=reply_to,
        )
        _append(box_path(directory, session), [message.to_json()])
    return message


# --- доставка -------------------------------------------------------------------------


def _stamp_of(stat: os.stat_result) -> str:
    return f"{stat.st_size} {stat.st_mtime_ns}"


def stamp_matches(directory: Path, session: str, agent_id: str | None) -> bool:
    """Ящик не менялся с последней проверки этим получателем — разбирать нечего."""
    try:
        current = _stamp_of(box_path(directory, session).stat())
        seen = stamp_path(directory, session, agent_id).read_text(encoding="utf-8").strip()
    except OSError:
        return False
    return current == seen


def _agent_finished(subagents: Path | None, agent_id: str) -> bool:
    if subagents is None:
        return False
    try:
        data = json.loads((subagents / f"agent-{agent_id}.meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get("finished") is True


def finished_note(agent_id: str) -> str:
    return f"адресат {agent_id} завершён"


def header(message: Message) -> str:
    who = "владельца" if message.sender == OWNER else f"от {message.sender}"
    about = f", ответ на {message.reply_to}" if message.reply_to else ""
    return f"[сообщение {who} через доску, {message.at}{about}; {message.id}]"


def render_context(messages: Sequence[Message], box: Path, notes: dict[str, str]) -> str:
    """Текст для контекста агента; длиннее `CONTEXT_LIMIT` — обрезан с путём ящика."""
    parts = []
    for message in messages:
        note = notes.get(message.id)
        prefix = f"{note}; сообщение ему: " if note else ""
        parts.append(f"{header(message)}\n{prefix}{message.text}")
    text = "\n\n".join(parts)
    if len(text) <= CONTEXT_LIMIT:
        return text
    ids = ", ".join(message.id for message in messages)
    tail = f"\n… текст обрезан: полностью — {box} (сообщения {ids})"
    return text[: CONTEXT_LIMIT - len(tail)] + tail


def deliver(
    directory: Path,
    session: str,
    agent_id: str | None,
    *,
    transcript_path: str | None = None,
    now: datetime | None = None,
) -> str | None:
    """Недоставленное получателю — текстом для `additionalContext`; отметки ставятся.

    Главной нити (`agent_id is None`) достаются и сообщения субагентам, чей
    `meta.json` говорит `finished`: иначе они ждали бы адресата, которого нет.
    """
    if stamp_matches(directory, session, agent_id):
        return None
    subagents: Path | None = None
    if agent_id is None and transcript_path:
        transcript = Path(transcript_path)
        subagents = transcript.parent / session / "subagents"
    with locked(directory, session):
        try:
            stat = box_path(directory, session).stat()
        except FileNotFoundError:
            return None
        messages, _ = read_messages(directory, session)
        delivered = read_delivered(directory, session)
        waiting = [message for message in messages if message.id not in delivered]
        mine = [message for message in waiting if message.to_agent == agent_id]
        notes: dict[str, str] = {}
        others_waiting = False
        if agent_id is None:
            for message in waiting:
                if message.to_agent is None:
                    continue
                if _agent_finished(subagents, message.to_agent):
                    notes[message.id] = finished_note(message.to_agent)
                    mine.append(message)
                else:
                    others_waiting = True
        at = _now(now)
        if mine:
            _mark(directory, session, [message.id for message in mine], agent_id, at)
        # Главная нить, пока сообщение ждёт живого субагента, отпечаток не пишет:
        # субагент может завершиться, и сообщение тогда достанется ей.
        if not others_waiting:
            stamp_path(directory, session, agent_id).write_text(
                _stamp_of(stat), encoding="utf-8", newline="\n"
            )
    if not mine:
        return None
    return render_context(mine, box_path(directory, session), notes)


# --- адресат --------------------------------------------------------------------------


def _projects_dir(root: Path, projects_dir: Path | None) -> Path | None:
    if projects_dir is not None:
        return projects_dir
    found = transcripts.project_dir(root)
    return None if isinstance(found, transcripts.Unknown) else found


def _session_record(board: Path, session: str) -> dict[str, Any] | None:
    try:
        data = json.loads((board / "sessions" / f"{safe_name(session)}.json").read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def resolve_session(session: str, projects: Path | None, board: Path) -> tuple[str, list[str]]:
    """Полный id сессии по id или префиксу; строки — что не нашлось."""
    known: set[str] = set()
    if projects is not None and projects.is_dir():
        known |= {path.stem for path in projects.glob("*.jsonl")}
    sessions_dir = board / "sessions"
    if sessions_dir.is_dir():
        known |= {path.stem for path in sessions_dir.glob("*.json")}
    if session in known:
        return session, []
    matches = sorted(name for name in known if name.startswith(session))
    if len(matches) == 1:
        return matches[0], []
    if len(matches) > 1:
        raise MailboxError(f"префикс {session} неоднозначен: {', '.join(matches)}")
    return session, [
        f"сессия {session} не найдена ни среди стенограмм проекта, ни на доске — "
        f"сообщение ждёт в ящике под этим именем"
    ]


def _entrypoint(projects: Path | None, session: str) -> str | None:
    if projects is None:
        return None
    path = projects / f"{session}.jsonl"
    if not path.is_file():
        return None
    return transcripts.session_view(path).root.entrypoint


# --- продолжение закрытой сессии -----------------------------------------------------


def launch_detached(command: list[str], cwd: Path, log: Path) -> subprocess.Popen[bytes]:
    """Продолжение фоном (сервер доски): поток не ждёт хода сессии; вывод — в журнал."""
    # Скрытая консоль, а не `DETACHED_PROCESS`: без консоли каждый `git` и
    # `python` продолженной сессии открывал бы своё окно (F-266).
    flags = quiet_children.BACKGROUND_FLAGS
    log.parent.mkdir(parents=True, exist_ok=True)
    # Дескриптор, а не текстовый файл: журнал пишет дочерний процесс как есть.
    handle = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
    try:
        return subprocess.Popen(
            command,
            cwd=str(cwd),
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=subprocess.STDOUT,
            close_fds=True,
            creationflags=flags,
        )
    finally:
        os.close(handle)


def launch_foreground(command: list[str], cwd: Path, log: Path) -> subprocess.Popen[bytes]:
    """Продолжение в терминале (`send --resume`): ход сессии виден человеку."""
    del log
    return subprocess.Popen(command, cwd=str(cwd), stdin=subprocess.DEVNULL)


def _log_tail(log: Path) -> str:
    try:
        text = log.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    return f"; вывод: {' '.join(text[-LOG_TAIL:].split())}" if text else ""


def resume_log_path(directory: Path, session: str) -> Path:
    return directory / f"{safe_name(session)}.resume.log"


def _resume(
    root: Path,
    directory: Path,
    message: Message,
    *,
    claude: str | None,
    cli_finder: CliFinder,
    launcher: Launcher,
    check_seconds: float,
    follow: bool,
    now: datetime | None,
) -> tuple[str | None, str]:
    """Продолжить закрытую `claude -p` сообщением: (причина неудачи или `None`, строка).

    Отметка доставки — только после того, как процесс пережил проверку запуска
    (F-233): иначе сообщение осталось бы помеченным, а сессия — стоять."""
    session = message.to_session
    try:
        cli = cli_finder(claude)
    except succession.SuccessionError as error:
        return str(error), ""
    if Path(cli).suffix.lower() in BATCH_SUFFIXES:
        return (
            f"CLI {cli} — пакетный файл: cmd.exe режет аргумент -p на переводе строки и "
            f"исполняет & | ^ % из текста — задайте --claude или {succession.CLI_ENV} "
            f"исполняемым файлом",
            "",
        )
    box = box_path(directory, session)
    command = [cli, "--resume", session, "-p", render_context([message], box, {})]
    log = resume_log_path(directory, session)
    try:
        process = launcher(command, root, log)
    except OSError as error:
        return f"{cli} не запускается: {error}", ""
    try:
        code: int | None = process.wait(timeout=check_seconds)
    except subprocess.TimeoutExpired:
        code = None
    if code not in (None, 0):
        return f"{cli} вышел сразу с кодом {code}{_log_tail(log)}", ""
    with locked(directory, session):
        _mark(directory, session, [message.id], None, _now(now), via="resume")
    head = f"сессия {session} продолжена: {cli} --resume {session} -p …"
    if code == 0:
        return None, f"{head}, процесс {process.pid} уже завершился с кодом 0"
    if follow:
        return None, f"{head}, код {process.wait()}"
    return None, (
        f"{head}, процесс {process.pid} работает (жив через {check_seconds:g} с); вывод — {log}"
    )


def send(
    root: Path,
    session: str,
    text: str,
    *,
    agent: str | None = None,
    sender: str = OWNER,
    reply_to: str | None = None,
    resume: bool = False,
    auto_resume: bool = False,
    claude: str | None = None,
    projects_dir: Path | None = None,
    now: datetime | None = None,
    cli_finder: CliFinder | None = None,
    launcher: Launcher = launch_detached,
    check_seconds: float = RESUME_CHECK_SECONDS,
    follow: bool = False,
) -> SendResult:
    """Положить сообщение в ящик сессии и сказать, когда оно дойдёт.

    `auto_resume` — продолжить закрытую `claude -p` сразу, без флага `--resume`
    (доска, H-143): тем же действием, что и сообщение живой сессии. `claude` —
    явный путь CLI; без него — `succession.find_cli` (`cli_finder` подменяют
    тесты). `follow` — ждать конца хода продолжения (командная строка)."""
    if not text.strip():
        raise MailboxError("текст пуст")
    board = board_dir(root)
    directory = board / MAILBOX_DIRNAME
    projects = _projects_dir(root, projects_dir)
    session, lines = resolve_session(session.strip(), projects, board)
    record = _session_record(board, session)
    closed = bool(record and record.get("closed") is True)
    entrypoint = _entrypoint(projects, session)
    resume = resume or (auto_resume and closed and entrypoint == ENTRYPOINT_CLI)

    to_agent = agent.strip() if agent and agent.strip() else None
    body = text
    if to_agent is not None:
        subagents = projects / session / "subagents" if projects is not None else None
        if closed or _agent_finished(subagents, to_agent):
            body = f"{finished_note(to_agent)}; сообщение ему: {text}"
            lines.append(
                f"{finished_note(to_agent)} — сообщение перенаправлено главной нити сессии "
                f"{session}"
            )
            to_agent = None
        elif subagents is None or not (subagents / f"agent-{to_agent}.meta.json").is_file():
            lines.append(
                f"субагент {to_agent} в стенограммах сессии не найден — сообщение ждёт его "
                f"вызова инструмента"
            )
    if resume and not closed:
        raise MailboxError(f"сессия {session} не закрыта — продолжать нечего, хук доставит сам")
    if resume and entrypoint != ENTRYPOINT_CLI:
        raise MailboxError(
            f"сессия {session} запускалась не `claude -p` (entrypoint {entrypoint or 'неизвестен'})"
            f": продолжать её без человека нельзя — сообщение ждёт следующего вызова"
        )
    message = append_message(
        directory, session, body, agent=to_agent, sender=sender, reply_to=reply_to, now=now
    )
    box = box_path(directory, session)
    lines.insert(0, f"{message.id} положено в ящик {box}")
    result = SendResult(message=message, path=box, lines=lines)
    if resume:
        problem, line = _resume(
            root,
            directory,
            message,
            claude=claude,
            cli_finder=cli_finder or succession.find_cli,
            launcher=launcher,
            check_seconds=check_seconds,
            follow=follow,
            now=now,
        )
        result.resumed = problem is None
        if problem is None:
            lines.append(line)
        else:
            reason = f"сессия {session} не продолжена: {problem}"
            result.incomplete.append(reason)
            lines.append(f"{reason} — сообщение {message.id} ждёт в ящике непрочитанным")
    elif closed and entrypoint == ENTRYPOINT_CLI:
        lines.append(
            f"сессия {session} завершена (claude -p): сообщение ждёт; продолжить её с ним — "
            f"send --resume"
        )
    elif closed:
        lines.append(
            f"сессия {session} завершена: сообщение ждёт, доставится при следующем вызове "
            f"инструмента, когда её продолжат"
        )
    else:
        lines.append(
            "доставится при следующем вызове инструмента адресата; сессия, ждущая ввода, "
            "хуком не достигается, если не объявила ожидание (board.py wait)"
        )
    return result


# --- перечень -------------------------------------------------------------------------


def _short(text: str, limit: int = 80) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def listing(root: Path, session: str | None = None, pending_only: bool = False) -> list[str]:
    directory = mailbox_dir(root)
    if not directory.is_dir():
        return []
    sessions = (
        [session]
        if session
        else sorted(path.stem for path in directory.glob("*.jsonl") if "." not in path.stem)
    )
    lines: list[str] = []
    for name in sessions:
        messages, bad = read_messages(directory, name)
        delivered = read_delivered(directory, name)
        for message in messages:
            mark = delivered.get(message.id)
            if pending_only and mark is not None:
                continue
            state = f"доставлено {mark.get('at')}" if mark else "ждёт"
            address = name[:8] + (f"/{message.to_agent}" if message.to_agent else "")
            lines.append(
                f"{message.id} {message.at} → {address} [{state}] {message.sender}: "
                f"{_short(message.text)}"
            )
        if bad:
            lines.append(f"{name[:8]}: битых строк ящика {bad}")
    return lines


# --- командная строка -----------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=ROOT, help="корень дерева")
    commands = parser.add_subparsers(dest="command", required=True)
    send_cmd = commands.add_parser("send", help="сообщение работающему агенту")
    send_cmd.add_argument("--session", required=True, help="id сессии или его префикс")
    send_cmd.add_argument("--agent", help="agent_id субагента")
    send_cmd.add_argument("--from", dest="sender", default=OWNER, help="отправитель")
    send_cmd.add_argument("--resume", action="store_true", help="продолжить закрытую claude -p")
    send_cmd.add_argument(
        "--claude", help="исполняемый файл Claude Code; без него — succession.find_cli"
    )
    send_cmd.add_argument("text", nargs="+")
    list_cmd = commands.add_parser("list", help="сообщения ящиков")
    list_cmd.add_argument("--session")
    list_cmd.add_argument("--pending", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = _parser().parse_args(argv)
    root: Path = args.root.resolve()
    incomplete = False
    try:
        if args.command == "send":
            result = send(
                root,
                args.session,
                " ".join(args.text),
                agent=args.agent,
                sender=args.sender,
                resume=args.resume,
                claude=args.claude,
                launcher=launch_foreground,
                follow=True,
            )
            lines, incomplete = result.lines, bool(result.incomplete)
        else:
            lines = listing(root, args.session, args.pending) or ["сообщений нет"]
    except (MailboxError, harness_config.ConfigError) as error:
        print(f"ящик агента: {error}")
        return 1
    print("\n".join(lines))
    return 1 if incomplete else 0


if __name__ == "__main__":
    raise SystemExit(main())
