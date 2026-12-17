"""Осведомлённость параллельных сессий: связка событий Claude Code с доской.

Задача H-001. Один скрипт на восемь событий — различает их по `hook_event_name`
из payload:

* `SessionStart`      — регистрация; сводка о чужих живых сессиях в контекст
  (stdout SessionStart попадает модели);
* `UserPromptSubmit`  — heartbeat; задача из текста запроса; поручение
  владельца или реплика к нему (H-140, `owner_order.py`); сводка, если
  изменилась с прошлого показа;
* `PreToolUse`        — Write/Edit в файл, который трогала другая живая
  сессия, — предупреждение через `additionalContext`: не блокировка и не
  вопрос человеку, а строка контекста модели (решение владельца, H-001);
* `PostToolUse`       — тронутый файл записывается в свой файл сессии;
  флаг «нужен владелец» снимается (H-117);
* `PermissionRequest` — флаг «ждёт подтверждения» (H-117);
* `Notification`      — флаг по `notification_type` (H-117): `permission_prompt`,
  `elicitation_dialog`, `elicitation_url_dialog`, `agent_needs_input` — «ждёт
  подтверждения», `idle_prompt` — «ждёт ответа»; прочие типы
  (`auth_success`…) флага не ставят;
* `SessionEnd`        — сессия помечается закрытой; поле `resume` — снимает ли
  блок закрытой сессии сообщение с доски (H-143);
* `Stop`              — объявленное ожидание (`board.py wait`): ход ждёт
  ответа с доски и продолжается с ним (H-143, `tools/board_unblock.py`).

Ответ с доски на ожидание (H-143). Флаг несёт поля `unblock`/`unblock_note`:
снимает ли блок ответ с доски, а если нет — почему. `PermissionRequest`
ждёт решения доски, только если `board_unblock.PERMISSION_WAIT_SECONDS` больше
нуля (сейчас выключено до пробы).

Флаги «нужен владелец» (H-117). Эпизод 3.12.2026: в дереве жили пять сессий, и
какая из них ждёт ответа или разрешения, владелец узнавал, переключая вкладки.
Флаг лежит в файле сессии доски (`board.Board.set_waiting`): на субагенте, если
во входе есть `agent_id`, иначе на сессии. Снимает его следующий
`UserPromptSubmit` (все флаги сессии) или `PostToolUse` (правило —
`board.Board.clear_waiting`). Поставив флаг, хук запускает отдельный процесс
сборки снимка доски (`tools/board_page.py`) без ожидания: асинхронный
`board_refresh.py` на том же событии мог прочитать файл сессии раньше записи
флага или пропустить сборку по трёхсекундному замку, а пока владелец не ответил,
новых событий нет — флаг не появился бы до ответа.

Страницу доски этот хук больше не пересобирает (H-114): снимок данных доски
2.0 собирает асинхронный хук `board_refresh.py` — чтение стенограмм не должно
задерживать каждый вызов инструмента.

**Открывается при отказе.** Доска — удобство, а не ворота: её поломка не
должна останавливать работу, поэтому любая внутренняя ошибка — код выхода 0.

Только stdlib: хук запускается системным python.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.append(str(Path(__file__).resolve().parent))

import hook_io  # вход и вывод хука в UTF-8 (H-147)

import board
import board_unblock
import owner_order
import quiet_children

WRITE_TOOLS = ("Write", "Edit", "NotebookEdit")

NOTIFICATION_KINDS = {
    "permission_prompt": board.WAITING_PERMISSION,
    "elicitation_dialog": board.WAITING_PERMISSION,
    "elicitation_url_dialog": board.WAITING_PERMISSION,
    "agent_needs_input": board.WAITING_PERMISSION,
    "idle_prompt": board.WAITING_INPUT,
}
"""Тип уведомления → вид флага (контракт H-117, п. 2)."""

PAGE_SCRIPT = Path(__file__).resolve().parents[1] / "board_page.py"

Refresh = Callable[[], None]


def spawn_refresh() -> None:
    """Сборка снимка доски отдельным процессом, без ожидания его конца.

    Вывод отброшен: провал сборки `board_page.refresh` сам пишет в снимок
    (`failure`), страница покажет плашку.
    """
    # Скрытая консоль, а не `DETACHED_PROCESS`: сборка зовёт `git`, и без
    # консоли каждый открывал бы своё окно на каждом событии хука (F-266).
    flags = quiet_children.BACKGROUND_FLAGS
    subprocess.Popen(
        [sys.executable, str(PAGE_SCRIPT)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=flags,
    )


def _text(payload: dict[str, object], key: str) -> str:
    value = payload.get(key)
    return value if isinstance(value, str) else ""


def _agent_id(payload: dict[str, object]) -> str | None:
    value = payload.get("agent_id")
    return value if isinstance(value, str) and value else None


def _permission_detail(payload: dict[str, object]) -> str:
    """Пояснение запроса разрешения: инструмент и короткая цель из его входа."""
    tool = _text(payload, "tool_name")
    tool_input = payload.get("tool_input")
    target = ""
    if isinstance(tool_input, dict):
        for key in ("command", "file_path", "url", "description", "pattern", "path"):
            value = tool_input.get(key)
            if isinstance(value, str) and value:
                target = value
                break
    return f"{tool}: {target}" if tool and target else tool or target


def flag(desk: board.Board, payload: dict[str, object], session_id: str, event: str) -> bool:
    """Поставить флаг «нужен владелец» по событию; истина — флаг поставлен."""
    if event == "PermissionRequest":
        kind: str | None = board.WAITING_PERMISSION
        detail = _permission_detail(payload)
    else:
        kind = NOTIFICATION_KINDS.get(_text(payload, "notification_type"))
        detail = _text(payload, "message")
    if kind is None:
        return False
    desk.set_waiting(
        session_id,
        _agent_id(payload),
        kind,
        event=event,
        detail=detail,
        extra=board_unblock.default_fields(kind),
    )
    return True


def _target_file(payload: dict[str, object]) -> str | None:
    if payload.get("tool_name") not in WRITE_TOOLS:
        return None
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    target = tool_input.get("file_path") or tool_input.get("notebook_path")
    return target if isinstance(target, str) and target else None


def conflict_warning(desk: board.Board, session_id: str, target: str) -> str | None:
    conflicts = desk.conflicts(session_id, target)
    if not conflicts:
        return None
    now = time.time()
    parts: list[str] = []
    for info, ts in conflicts:
        task = f"задача {info.task}" if info.task else "задача не объявлена"
        parts.append(f"сессия [{info.short_id}] ({task}) {board.ago(now, ts)}")
    return (
        f"Доска сессий: файл {desk.relative(target)} недавно правила другая "
        f"живая сессия — {'; '.join(parts)}. Перечитать файл с диска перед "
        f"правкой; номера F/T/H занимать только через "
        f"`python tools/board.py reserve`."
    )


def recover_order(desk: board.Board, session_id: str, transcript: str) -> bool:
    """Поручение из стенограммы, если на доске его нет; истина — поручение есть.

    Нужна сессии, поднятой `--resume` без нового сообщения, и сессии, начатой
    до хука H-140: доска не видела её первого сообщения. Не прочиталось —
    причина в файле сессии, страница её покажет (Н12).
    """
    if desk.session(session_id).order is not None:
        return True
    if not transcript:
        return False
    try:
        found = owner_order.from_transcript(Path(transcript))
    except FileNotFoundError:
        desk.note_order(session_id, missing=f"стенограммы нет по пути {transcript}")
        return False
    except OSError as error:
        desk.note_order(session_id, missing=f"стенограмма не читается: {transcript} ({error})")
        return False
    if found.order is None:
        desk.note_order(session_id, missing="в стенограмме нет сообщения владельца")
        return False
    desk.note_order(session_id, order=found.order, reply=found.reply)
    return True


def remember_prompt(desk: board.Board, session_id: str, prompt: str, transcript: str) -> None:
    """Сообщение владельца: новое поручение или реплика к прежнему (H-140)."""
    has_order = recover_order(desk, session_id, transcript)
    text = owner_order.clean(prompt)
    kind = owner_order.classify(text, has_order=has_order)
    now = time.time()
    if kind == owner_order.ORDER:
        desk.note_order(
            session_id, order=owner_order.entry(text, since=now, source=owner_order.SOURCE_HOOK)
        )
    elif kind == owner_order.REPLY:
        reply = owner_order.entry(
            text, since=now, source=owner_order.SOURCE_HOOK, limit=owner_order.REPLY_LIMIT_CHARS
        )
        desk.note_order(session_id, reply=reply)


def _print_json(output: object) -> None:
    if output is not None:
        print(json.dumps(output, ensure_ascii=False))


def handle(
    payload: dict[str, object],
    desk: board.Board | None = None,
    refresh: Refresh | None = None,
) -> None:
    """Событие `payload` на доске `desk`; `refresh` — сборка снимка после флага.

    `refresh` не задан — снимок не собирается (тесты и вызовы без страницы);
    точка входа `main` передаёт `spawn_refresh`.
    """
    session_id = payload.get("session_id")
    if not isinstance(session_id, str) or not session_id:
        return
    event = payload.get("hook_event_name", "")
    if desk is None:
        desk = board.Board()
    transcript = _text(payload, "transcript_path")
    if transcript and event in ("SessionStart", "UserPromptSubmit"):
        desk.note_transcript(session_id, transcript)

    if event in ("PermissionRequest", "Notification"):
        if flag(desk, payload, session_id, str(event)) and refresh is not None:
            refresh()
        if event == "PermissionRequest":
            _print_json(board_unblock.permission_wait(desk, desk.base, payload, refresh=refresh))
    elif event == "Stop":
        mailbox = desk.base / board_unblock.MAILBOX_DIRNAME
        _print_json(board_unblock.stop_wait(desk, mailbox, payload, refresh=refresh))
    elif event == "SessionStart":
        desk.register(session_id)
        recover_order(desk, session_id, transcript)
        text = desk.digest_if_changed(session_id)
        if text:
            print(text)
    elif event == "UserPromptSubmit":
        prompt = payload.get("prompt")
        match = board.TASK_MENTION_RE.search(prompt) if isinstance(prompt, str) else None
        desk.clear_waiting(session_id, everything=True)
        if isinstance(prompt, str):
            remember_prompt(desk, session_id, prompt, transcript)
        board_unblock.drop_declaration(desk, session_id)
        if match:
            desk.note_task(session_id, match.group(0).upper())
        else:
            desk.heartbeat(session_id)
        text = desk.digest_if_changed(session_id)
        if text:
            print(text)
    elif event == "PreToolUse":
        target = _target_file(payload)
        warning = conflict_warning(desk, session_id, target) if target else None
        if warning:
            print(
                json.dumps(
                    {
                        "hookSpecificOutput": {
                            "hookEventName": "PreToolUse",
                            "additionalContext": warning,
                        }
                    },
                    ensure_ascii=False,
                )
            )
    elif event == "PostToolUse":
        desk.clear_waiting(session_id, agent_id=_agent_id(payload))
        target = _target_file(payload)
        if target:
            desk.touch(session_id, target)
    elif event == "SessionEnd":
        desk.close(session_id)
        record = desk.session_record(session_id) or {}
        known = record.get("transcript")
        board_unblock.note_closed(
            desk,
            session_id,
            board_unblock.entrypoint_of(transcript or (known if isinstance(known, str) else None)),
        )


def main() -> int:
    raw = hook_io.read_text()
    if not raw.strip():
        return 0
    payload = json.loads(raw)
    if isinstance(payload, dict):
        handle(payload, refresh=spawn_refresh)
    return 0


if __name__ == "__main__":
    # Отказ доски — разрешение, а не запрет: она удобство, не предохранитель.
    try:
        exit_code = main()
    except Exception:  # noqa: BLE001
        exit_code = 0
    raise SystemExit(exit_code)
