"""Снятие блока сессии ответом с доски (H-143).

Поручение владельца 6.12.2026 (замечания к доске харнесса, «Агенты», п. 1 и 4):
ответ с доски должен разблокировать сессию, которая ждёт владельца. Ящик H-123
доставляет сообщение только при следующем вызове инструмента — сессия, у
которой ход окончен или которая ждёт подтверждения, его не получает.

## Три вида блока

1. **Ждёт ответа** (ход окончен). Сессия объявляет ожидание командой
   `python tools/board.py wait [Q-NNN] [пояснение]` (поле `awaits` файла
   сессии) и заканчивает ход. Хук `Stop` (`board_hook.py` → `stop_wait`) видит
   объявление и не даёт ходу закончиться: ждёт сообщения главной нити в ящике
   до `STOP_WAIT_SECONDS` и возвращает его `decision: block` с текстом —
   сессия идёт дальше без ввода в терминале. Ответ на `Q-NNN` (`/api/answer`)
   и сообщение (`/api/message`, `/api/unblock`) ложатся в тот же ящик.
   Предел истёк — хук отпускает сессию в обычное ожидание терминала, флаг
   «ждёт ответа» остаётся с пометкой «с доски не снимается: причина».
   Ввод владельца в терминале (`UserPromptSubmit`) снимает и флаг, и
   объявление.
2. **Ждёт подтверждения** (`PermissionRequest`). `permission_wait` кладёт
   запрос на доску и ждёт решения «разрешить один раз / отклонить» до
   `PERMISSION_WAIT_SECONDS`. **Выключено** (`PERMISSION_WAIT_SECONDS = 0`):
   показывает ли Claude Code диалог терминала, пока хук `PermissionRequest`
   работает, пробой не установлено; если не показывает, каждый запрос
   разрешения ждал бы доску весь предел. На доске такой флаг — «с доски не
   снимается: проба … не проведена». Решение доски не перекрывает
   предохранитель: перед «разрешить» вход прогоняется через `guard.py`, его
   отказ превращает ответ в отказ. Правила `deny` настроек Claude Code
   проверяет раньше вопроса — до `PermissionRequest` такой вызов не доходит.
3. **Сессия `claude -p` закрыта.** Сообщение с доски продолжает её
   `--resume` тем же действием (`agent_mailbox.send(auto_resume=True)`,
   сервер — фоном, `agent_mailbox.launch_detached`); `SessionEnd` пишет в файл
   сессии поле `resume`. Продолжение не стартовало (CLI не найден или вышел
   сразу, F-233) — сообщение ждёт в ящике, ответ сервера — `resumed: false`
   с причиной.

## Формат состояния (читают раздел «Агенты», H-142, и `board_server.py`)

Флаг `waiting[<ключ>]` файла сессии (H-117: `kind`, `since`, `event`,
`detail`) дополняют поля:

* `unblock` — истина, если ответ с доски сейчас снимает блок;
* `unblock_note` — как снимается («ответ с доски продолжит ход…») либо
  «с доски не снимается: причина»;
* `wait_id` — номер текущего ожидания (только при `unblock`): сервер
  принимает ответ лишь на него;
* `question` — `Q-NNN`, если ожидание объявлено на вопрос реестра;
* `until` — время (с эпохи), до которого ждёт хук.

Поля файла сессии: `awaits` — объявление ожидания (`question`, `note`,
`since`); `resume` — у закрытой сессии (`unblock`, `unblock_note`).

Только stdlib: модуль импортируют хуки, запускаемые системным python.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import board  # noqa: E402

if TYPE_CHECKING:
    from types import ModuleType

MAILBOX_DIRNAME = "mailbox"
"""Как `agent_mailbox.MAILBOX_DIRNAME` (сверяет тест). Ящик импортируется
лениво: `board_hook` грузит этот модуль на каждом событии, а `agent_mailbox`
тянет `harness_config` (F-208)."""

ENTRYPOINT_CLI = "sdk-cli"
"""Как `agent_mailbox.ENTRYPOINT_CLI` (сверяет тест)."""


def _mailbox() -> ModuleType:
    import agent_mailbox

    return agent_mailbox


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", name)


STOP_HOOK_TIMEOUT_SECONDS = 600
"""`timeout` регистрации `board_hook.py` на `Stop` в `.claude/settings.json`
(сверяет тест). Claude Code берёт заданный `timeout` хука в секундах
(`A.timeout*1000` в бинарнике 2.1.337) и по нему прерывает хук."""

STOP_WAIT_SECONDS = STOP_HOOK_TIMEOUT_SECONDS - 60
"""Сколько хук `Stop` ждёт ответа: предел хука минус минута на запуск python,
доставку и запись флага — хук отпускает сессию сам, а не прерывается."""

PERMISSION_WAIT_SECONDS = 0
"""Ожидание решения доски на `PermissionRequest`. Ноль — выключено, пока проба на
бинарнике не ответит, виден ли диалог терминала во время работы хука (H-143)."""

POLL_SECONDS = 1.0
"""Шаг опроса ящика: ответ владельца доходит за секунду, диск не нагружен."""

DECISIONS_DIRNAME = "unblock"
"""Подкаталог доски с решениями «разрешить / отклонить» по ожиданиям."""

ALLOW = "allow"
DENY = "deny"

PERMISSION_PROBE_MISSING = (
    "проба PermissionRequest на бинарнике не проведена (виден ли диалог терминала, "
    "пока хук ждёт) — подтверждение только в терминале"
)
NOT_DECLARED = (
    "сессия не объявила ожидание (python tools/board.py wait) — ответ только в "
    "терминале; сообщение с доски дойдёт при следующем вызове инструмента"
)
GUARD = TOOLS / "hooks" / "guard.py"
QUESTION_RE = re.compile(r"^Q-\d{3,}$")

Clock = Callable[[], float]
Sleep = Callable[[float], None]
Alive = Callable[[], bool]


class UnblockError(Exception):
    """Ответ не на текущее ожидание: сервер отказывает, ящик не тронут."""


def not_removable(reason: str) -> str:
    return f"с доски не снимается: {reason}"


# --- поля флага -----------------------------------------------------------------------


def default_fields(kind: str) -> dict[str, object]:
    """Поля флага, поставленного без ждущего хука: блок с доски не снимается."""
    reason = PERMISSION_PROBE_MISSING if kind == board.WAITING_PERMISSION else NOT_DECLARED
    return {"unblock": False, "unblock_note": not_removable(reason)}


def node_fields(entry: dict[str, object]) -> dict[str, Any]:
    """Поля флага для узла раздела «Агенты» (H-142): снимается ли блок с доски."""
    unblock = entry.get("unblock") is True
    note = entry.get("unblock_note")
    question = entry.get("question")
    wait_id = entry.get("wait_id")
    return {
        "unblock": unblock,
        "unblock_note": note if isinstance(note, str) else not_removable("ожидание без описания"),
        "question": question if isinstance(question, str) else None,
        "wait_id": wait_id if unblock and isinstance(wait_id, str) else None,
    }


def _record(desk: board.Board, session_id: str) -> dict[str, object] | None:
    return desk.session_record(session_id)


# --- объявление ожидания --------------------------------------------------------------


def declare(desk: board.Board, session_id: str, question: str | None, note: str = "") -> str:
    """Объявить, что сессия ждёт ответа владельца с доски (`board.py wait`)."""
    if question is not None and QUESTION_RE.fullmatch(question) is None:
        raise ValueError(f"номер вопроса «{question}» не вида Q-NNN")
    desk.set_field(
        session_id,
        "awaits",
        {"question": question, "note": " ".join(note.split()), "since": time.time()},
    )
    about = f" на {question}" if question else ""
    return (
        f"ожидание ответа{about} объявлено: закончите ход — хук Stop подождёт ответа с "
        f"доски до {STOP_WAIT_SECONDS} с и продолжит сессию с ним"
    )


def declared(desk: board.Board, session_id: str) -> dict[str, object] | None:
    record = _record(desk, session_id)
    awaits = record.get("awaits") if record else None
    return awaits if isinstance(awaits, dict) else None


def drop_declaration(desk: board.Board, session_id: str) -> None:
    if declared(desk, session_id) is not None:
        desk.set_field(session_id, "awaits", None)


# --- хук Stop -------------------------------------------------------------------------


ANCESTOR_DEPTH = 3
"""Сколько предков хука сторожить. Цепочка на машине владельца (проба H-143,
7.12.2026, Claude Code `claude -p`): `claude.exe → bash → bash → python`
(лаунчер `.venv`) `→ python` (хук). Глубина 3 сторожит лаунчер и обе
оболочки, до `claude.exe` не доходит: прерванный по номеру `claude.exe` уносит
процессы хука сам меньше чем за секунду (та же проба), а сторож ловит гибель
промежуточной оболочки, которая иначе оставила бы хук ждать предела. Где
цепочка короче, глубина 3 захватывает и сам Claude Code."""


def _windows_ancestors(depth: int) -> list[int]:
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):
        _fields_ = [  # раскладка PROCESSENTRY32W
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    kernel = ctypes.windll.kernel32  # type: ignore[attr-defined,unused-ignore]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snapshot = kernel.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    parents: dict[int, int] = {}
    entry = Entry()
    entry.dwSize = ctypes.sizeof(Entry)
    try:
        ok = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            parents[int(entry.th32ProcessID)] = int(entry.th32ParentProcessID)
            ok = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)
    chain: list[int] = []
    pid = os.getpid()
    while len(chain) < depth and parents.get(pid, 0) > 4:
        pid = parents[pid]
        chain.append(pid)
    return chain


def _posix_parent(pid: int) -> int:
    with contextlib.suppress(OSError, ValueError, IndexError):
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        return int(stat.rsplit(")", 1)[1].split()[1])
    completed = subprocess.run(
        ["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True, check=False
    )
    return int(completed.stdout.strip() or 0)


def parent_alive_probe(depth: int = ANCESTOR_DEPTH) -> Alive:
    """Живы ли предки хука: прерванная сессия не оставляет ждущий хук.

    Windows — дескрипторы предков открываются сразу (`OpenProcess` с
    `SYNCHRONIZE`): дескриптор держит процесс опознанным, номер не переходит к
    чужому; вышедший — сигнален (`WaitForSingleObject` = 0). `os.kill` с
    сигналом 0 на Windows шлёт Ctrl+C — не годится. POSIX — `kill(pid, 0)`
    по цепочке номеров из `/proc` или `ps`."""
    return _windows_probe(depth) if sys.platform == "win32" else _posix_probe(depth)


def _windows_probe(depth: int) -> Alive:
    import ctypes

    kernel = ctypes.windll.kernel32  # type: ignore[attr-defined,unused-ignore]
    kernel.OpenProcess.restype = ctypes.c_void_p
    handles = [
        handle
        for handle in (
            kernel.OpenProcess(0x00100000, False, pid) for pid in _windows_ancestors(depth)
        )
        if handle
    ]

    def alive_windows() -> bool:
        return all(kernel.WaitForSingleObject(ctypes.c_void_p(h), 0) != 0 for h in handles)

    return alive_windows


def _posix_probe(depth: int) -> Alive:
    chain: list[int] = []
    pid = os.getpid()
    while len(chain) < depth:
        pid = _posix_parent(pid)
        if pid <= 1:
            break
        chain.append(pid)

    def alive_posix() -> bool:
        for number in chain:
            try:
                os.kill(number, 0)
            except ProcessLookupError:
                return False
            except PermissionError:
                continue
        return True

    return alive_posix


def _wait_id(clock: Clock) -> str:
    return f"w{int(clock() * 1000)}"


def _still_waiting(desk: board.Board, session_id: str, key: str, wait_id: str) -> bool:
    """Флаг ожидания на месте: ввод в терминале (`UserPromptSubmit`) его снимает."""
    record = _record(desk, session_id)
    if record is None or record.get("closed") is True:
        return False
    entry = board.waiting_of(record).get(key)
    return entry is not None and entry.get("wait_id") == wait_id


def stop_wait(
    desk: board.Board,
    mailbox: Path,
    payload: dict[str, object],
    *,
    seconds: float = STOP_WAIT_SECONDS,
    poll: float = POLL_SECONDS,
    clock: Clock = time.time,
    sleep: Sleep = time.sleep,
    alive: Alive | None = None,
    refresh: Callable[[], None] | None = None,
) -> dict[str, str] | None:
    """Хук `Stop`: при объявленном ожидании — ответ с доски как продолжение хода.

    Нет объявления — `None` (обычная остановка). Ответ пришёл — `decision:
    block` с текстом владельца; флаг и объявление снимаются. Предел истёк,
    сессия прервана или владелец ответил в терминале — `None`, флаг остаётся
    с причиной."""
    session_id = payload.get("session_id")
    if not isinstance(session_id, str) or not session_id:
        return None
    awaits = declared(desk, session_id)
    if awaits is None:
        return None
    question = awaits.get("question") if isinstance(awaits.get("question"), str) else None
    transcript = payload.get("transcript_path")
    transcript = transcript if isinstance(transcript, str) else None
    is_alive = alive or parent_alive_probe()
    key = board.SESSION_FLAG_KEY
    wait_id = _wait_id(clock)
    deadline = clock() + seconds
    about = f"на {question}" if question else "владельца"
    detail = str(awaits.get("note") or about)
    desk.set_waiting(session_id, None, board.WAITING_INPUT, event="Stop", detail=detail)
    desk.annotate_waiting(
        session_id,
        key,
        {
            "wait_id": wait_id,
            "question": question,
            "until": deadline,
            "unblock": True,
            "unblock_note": f"ответ с доски продолжит ход: хук Stop ждёт ответа {about}",
        },
    )
    if refresh is not None:
        refresh()
    started = clock()
    while True:
        text = _mailbox().deliver(mailbox, session_id, None, transcript_path=transcript)
        if text:
            desk.clear_waiting(session_id, everything=True)
            drop_declaration(desk, session_id)
            return {
                "decision": "block",
                "reason": f"{text}\n\nОтвет пришёл с доски, пока ход ждал (H-143): "
                f"продолжайте работу с ним.",
            }
        if clock() >= deadline:
            why = f"предел {int(seconds)} с истёк"
            break
        if not is_alive():
            why = "сессия прервана — процесс Claude Code или оболочка хука вышли"
            break
        if not _still_waiting(desk, session_id, key, wait_id):
            # Ввод в терминале снял флаг — записывать некуда.
            return None
        sleep(poll)
    if _still_waiting(desk, session_id, key, wait_id):
        waited = int(clock() - started)
        desk.annotate_waiting(
            session_id,
            key,
            {
                "unblock": False,
                "wait_id": None,
                "unblock_note": not_removable(
                    f"хук Stop ждал {waited} с и отпустил сессию ({why}) — ответ ляжет в "
                    f"ящик и дойдёт после ввода в терминале"
                ),
            },
        )
    return None


# --- хук PermissionRequest ------------------------------------------------------------


def decision_path(directory: Path, session_id: str, wait_id: str) -> Path:
    return directory / DECISIONS_DIRNAME / f"{_safe(session_id)}.{_safe(wait_id)}.json"


def guard_refusal(payload: dict[str, object]) -> str | None:
    """Причина отказа предохранителя `guard.py` на тот же вызов; нет отказа — `None`."""
    probe = {
        "hook_event_name": "PreToolUse",
        "session_id": payload.get("session_id"),
        "cwd": payload.get("cwd"),
        "tool_name": payload.get("tool_name"),
        "tool_input": payload.get("tool_input"),
    }
    completed = subprocess.run(
        [sys.executable, str(GUARD)],
        input=json.dumps(probe, ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if completed.returncode == 2:
        return completed.stderr.strip() or "отказ предохранителя"
    return None


def _permission_output(behavior: str, message: str = "") -> dict[str, object]:
    decision: dict[str, object] = {"behavior": behavior}
    if message:
        decision["message"] = message
    return {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": decision}}


def permission_wait(
    desk: board.Board,
    directory: Path,
    payload: dict[str, object],
    *,
    seconds: float = PERMISSION_WAIT_SECONDS,
    poll: float = POLL_SECONDS,
    clock: Clock = time.time,
    sleep: Sleep = time.sleep,
    alive: Alive | None = None,
    guard: Callable[[dict[str, object]], str | None] = guard_refusal,
    refresh: Callable[[], None] | None = None,
) -> dict[str, object] | None:
    """Хук `PermissionRequest`: решение доски одному запросу; нет решения — `None`.

    `None` — хук молчит, Claude Code показывает обычный диалог терминала.
    «Разрешить» — только этот вызов (без `updatedPermissions`) и только если
    `guard.py` его не запрещает."""
    session_id = payload.get("session_id")
    if seconds <= 0 or not isinstance(session_id, str) or not session_id:
        return None
    agent = payload.get("agent_id")
    key = agent if isinstance(agent, str) and agent else board.SESSION_FLAG_KEY
    is_alive = alive or parent_alive_probe()
    wait_id = _wait_id(clock)
    deadline = clock() + seconds
    desk.annotate_waiting(
        session_id,
        key,
        {
            "wait_id": wait_id,
            "until": deadline,
            "unblock": True,
            "unblock_note": "решение с доски — разрешить один раз или отклонить",
        },
    )
    if refresh is not None:
        refresh()
    path = decision_path(directory, session_id, wait_id)
    answer: str | None = None
    while True:
        with contextlib.suppress(OSError, ValueError):
            data = json.loads(path.read_text(encoding="utf-8"))
            answer = data.get("decision") if isinstance(data, dict) else None
        if answer in (ALLOW, DENY) or clock() >= deadline or not is_alive():
            break
        if not _still_waiting(desk, session_id, key, wait_id):
            break
        sleep(poll)
    if answer not in (ALLOW, DENY):
        desk.annotate_waiting(
            session_id,
            key,
            {
                "unblock": False,
                "wait_id": None,
                "unblock_note": not_removable(
                    f"доска ждала решения {int(seconds)} с — подтверждение в терминале"
                ),
            },
        )
        return None
    desk.clear_waiting(session_id, agent_id=key or None)
    if answer == DENY:
        return _permission_output(DENY, "отклонено владельцем с доски")
    refusal = guard(payload)
    if refusal is not None:
        return _permission_output(
            DENY, f"разрешение доски не перекрывает предохранитель: {refusal}"
        )
    return _permission_output(ALLOW)


# --- ответ с доски (сервер) -----------------------------------------------------------


def current_wait(
    desk: board.Board, session_id: str, agent_id: str | None, wait_id: str, now: float
) -> dict[str, object]:
    """Ожидание, на которое отвечает доска; нет такого — `UnblockError` с причиной."""
    record = _record(desk, session_id)
    if record is None:
        raise UnblockError(f"сессии {session_id} на доске нет")
    entry = board.waiting_of(record).get(agent_id or board.SESSION_FLAG_KEY)
    if entry is None:
        raise UnblockError("сессия ничего не ждёт — ответ не на что давать")
    if entry.get("wait_id") != wait_id:
        raise UnblockError(f"ожидания {wait_id} нет: сессия ждёт другого или уже получила ответ")
    if entry.get("unblock") is not True:
        note = entry.get("unblock_note")
        raise UnblockError(note if isinstance(note, str) else not_removable("ожидание закрыто"))
    until = entry.get("until")
    if isinstance(until, int | float) and now >= until:
        raise UnblockError("хук уже отпустил сессию — предел ожидания истёк")
    return entry


def answer(
    desk: board.Board,
    root: Path,
    directory: Path,
    session_id: str,
    agent_id: str | None,
    wait_id: str,
    *,
    text: str = "",
    decision: str = "",
    now: float | None = None,
    projects_dir: Path | None = None,
) -> list[str]:
    """Ответ на текущее ожидание: текст — в ящик, решение — в файл решения."""
    entry = current_wait(desk, session_id, agent_id, wait_id, time.time() if now is None else now)
    if entry.get("kind") == board.WAITING_PERMISSION:
        if decision not in (ALLOW, DENY):
            raise UnblockError("на запрос разрешения ответ — allow или deny")
        path = decision_path(directory, session_id, wait_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            raise UnblockError(f"на ожидание {wait_id} уже ответили") from None
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump({"decision": decision, "at": time.time()}, stream)
        return [f"решение «{decision}» передано ожиданию {wait_id}"]
    if not text.strip():
        raise UnblockError("на ожидание ответа нужен текст")
    question = entry.get("question")
    result = _mailbox().send(
        root,
        session_id,
        text,
        reply_to=question if isinstance(question, str) else None,
        projects_dir=projects_dir,
    )
    return [*result.lines, f"ожидание {wait_id} получит ответ в пределах секунды"]


# --- закрытая сессия ------------------------------------------------------------------


def entrypoint_of(transcript: str | None) -> str | None:
    """`entrypoint` стенограммы (`sdk-cli` у `claude -p`); нет файла — `None`."""
    if not transcript or not Path(transcript).is_file():
        return None
    import transcripts

    return transcripts.session_view(Path(transcript)).root.entrypoint


def note_closed(desk: board.Board, session_id: str, entrypoint: str | None) -> None:
    """`SessionEnd`: снимается ли блок закрытой сессии сообщением с доски."""
    if entrypoint == ENTRYPOINT_CLI:
        value: dict[str, object] = {
            "unblock": True,
            "unblock_note": "сессия claude -p закрыта: сообщение с доски продолжит её (--resume)",
        }
    else:
        value = {
            "unblock": False,
            "unblock_note": not_removable(
                f"сессия закрыта и запускалась не claude -p (entrypoint "
                f"{entrypoint or 'неизвестен'}) — продолжить её может только человек"
            ),
        }
    desk.set_field(session_id, "resume", value)
