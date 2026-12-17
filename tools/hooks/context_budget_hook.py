"""Бюджет контекста координатора: предупреждение на 40 %, запрет новых поручений на 50 %.

Задача H-110 (веха M-Harness2, решение владельца 3.12.2026 — Р3). Эпизод:
координаторы волн доходили до автосжатия посреди волны и теряли состав волны и
брифы. Хук показывает расход главной нити заранее и не даёт раздавать новые
поручения, когда окно наполовину занято: на этом пороге — сразу передача и новая
сессия-координатор.

Один скрипт на три события, различает их по `hook_event_name`:

* `UserPromptSubmit`, `PostToolUse` — при первом пересечении 40 % окна и затем
  через каждый шаг (`context_budget.STEP_SHARE`) строка контекста: расход, окно,
  доля, порог запрета, что делать. Что уже показано — файл сессии в каталоге
  доски (`<[board] dir>/context/<сессия>.json`): иначе строка шла бы на каждом
  событии и стала бы шумом;
* `PreToolUse` — на 50 % и выше отказ (`permissionDecision: deny`) новым
  поручениям: `Agent`/`Task`, `Skill` со скиллом `wave` или `harness-drain`,
  запуск `tools/run_waves.py` и `tools/integrate_wave.py` из `Bash`/`PowerShell`.
  Запись передачи, чтение, `git` и всё прочее не трогается — передать работу
  должно оставаться возможным.

**Смена координатора (H-121, ADR-0056).** Ещё два события — `PreCompact` и
`Stop` — и защёлка смены в состоянии `tools/succession.py`
(`<доска>/succession/sessions/<сессия>.json`). Защёлку ставит первое из:
пересечение 50 % окна, `PreCompact` с `trigger: auto` (сжатие отклоняется:
у `claude-opus-5-5` владелец задал `autoCompactWindow` 250 000, и до 50 % окна
1 млн его сессия не доходит — F-209), граница сжатия в стенограмме, если
`PreCompact` не дошёл (ручное `/compact` защёлку не ставит). На защёлке:

* новые поручения отклоняются, как на пороге запрета, — причина называет путь
  передачи и команду `python tools/succession.py launch`; всё прочее разрешено:
  начатое слияние или коммит должны дойти до конца;
* `UserPromptSubmit` и `PostToolUse` — строка контекста с путём передачи
  `var/succession/<дата>-succession-<8 знаков>.md`, её разделами и командой
  смены (в цикле волн — «затем завершите сессию»);
* `Stop` — `decision: block` с той же строкой, один раз за событие: повтор с
  `stop_hook_active` пропускается, чтобы не зациклить;
* преемник запущен, но не подтверждён (`pending` в состоянии смены, H-138:
  в `claude agents --json` за `WAIT_SECONDS` не появился) — `Stop` больше не
  требует запуска смены, строка контекста называет преемника по процессу
  запуска и доске; новые поручения по-прежнему отклоняются;
* сменённой сессии (`succeeded_by` в состоянии смены) — отказ любому
  инструменту, кроме чтения, со ссылкой на преемника; её `UserPromptSubmit` —
  строка «говорите с преемником».

Сообщение владельца (`UserPromptSubmit`, не первое сообщение преемника)
обнуляет счётчик смен подряд.

**Смена выключена (H-149, решение владельца 8.12.2026).** Выключатель
`SUCCESSION`: при `False` защёлки нет, автосжатие (`PreCompact`) проходит,
`Stop` ничего не требует, новые поручения не отклоняются ни на защёлке, ни на
50 % окна — запрет 50 % существует только как вход в смену, без смены он
оставил бы координатора без поручений и без выхода. Остаются строки расхода на
40 % и через каждый шаг, без требования передачи. Уже сменённой сессии
(`succeeded_by`) отказ по-прежнему действует: её преемник работает, второй
координатор не нужен. Повод: преемники не становились автономными (спрашивали
владельца о доверии каталогу и прочем), теряли субагентов предшественника,
смена срабатывала нестабильно (эпизоды 7–8.12.2026: 467fe230, ca392f58,
926779cf). Включить обратно — `SUCCESSION = True` словом владельца.

Только главная нить: во входе есть `agent_id` — хук молчит (субагенту — бюджет
вызовов в брифе, H-111).

Расход или окно неизвестны (стенограмма не читается, модели нет в таблице окон,
настроек нет) — не запрет, а однократная строка контекста с причиной: окно не
угадывается (Н3).

**Открывается при отказе**, как все хуки проекта: любая внутренняя ошибка — код
выхода 0 без вывода, то есть разрешение. Бюджет — предупреждение и запрет новых
поручений, а не предохранитель от порчи: его поломка не должна останавливать
работу текущих сессий.

Имя файла — не `context_budget.py`, как в карточке: рядом в `tools/` лежит общий
модуль с тем же именем, и mypy (файлы `tools/` без пакетов) отказывается
проверять два модуля `context_budget`.

Только stdlib: хук запускается системным python.
"""

from __future__ import annotations

import json
import re
import sys
import time
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any, Final

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))
HOOKS_DIR = str(Path(__file__).resolve().parent)
if HOOKS_DIR not in sys.path:
    sys.path.append(HOOKS_DIR)

import hook_io  # noqa: E402 — вход и вывод хука в UTF-8 (H-147)

try:
    import context_budget
    import harness_config
    import succession
    import transcripts
    from transcripts import Unknown
except Exception as import_error:
    # Сломанный или отсутствующий модуль — тоже внутренняя ошибка хука: запуском
    # она разрешает (код 0), импортом в тесте — видна как есть.
    if __name__ == "__main__":
        hook_io.utf8_output()
        print(
            f"context_budget_hook: модули не импортируются — {import_error!r}",
            file=sys.stderr,
        )
        raise SystemExit(0) from None
    raise

PRE_TOOL: Final = "PreToolUse"
POST_TOOL: Final = "PostToolUse"
PROMPT: Final = "UserPromptSubmit"
PRE_COMPACT: Final = "PreCompact"
STOP: Final = "Stop"
EVENTS: Final = (PROMPT, POST_TOOL, PRE_TOOL, PRE_COMPACT, STOP)
TRIGGER_AUTO: Final = "auto"
"""`trigger` входа `PreCompact`: `auto` — автосжатие, `manual` — `/compact` владельца."""

DISPATCH_TOOLS: Final = ("Agent", "Task")
"""Инструменты поручения субагенту: `Task` — прежнее имя `Agent`."""

DISPATCH_SKILLS: Final = ("wave", "harness-drain")
"""Скиллы, раздающие поручения пачкой: координатор волны и разбор очереди харнесса."""

SHELL_TOOLS: Final = ("Bash", "PowerShell")

DISPATCH_SCRIPTS: Final = ("run_waves.py", "integrate_wave.py")
"""Скрипты, запускающие новые сессии или исполнителей: цикл волн и интеграция волны."""

INTERPRETERS: Final = ("python", "python3", "py", "pythonw", "uv")
"""Первое слово команды, которым запускается скрипт. Чтение (`cat`, `grep`,
`Get-Content`) скрипта цикла волн запуском не считается — его не запрещаем."""

SUCCESSION = False
"""Смена координатора (ADR-0056) включена. `False` — решение владельца 8.12.2026
(H-149): смена работала нестабильно, преемники не были автономными и теряли
субагентов. Не `Final`: тесты механизма смены включают его подменой."""

_SEGMENT_SPLIT = re.compile(r"&&|\|\||[;|\n]")
_ENV_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")

CONTEXT_DIR: Final = "context"
"""Подкаталог доски с файлами «что уже показано» по сессиям."""

PURGE_SECONDS: Final = 7 * 24 * 60 * 60
"""Файл сессии старше недели удаляется при записи соседнего: сессия давно
закрыта, а повторное предупреждение после удаления безвредно."""


# --- что считается новым поручением ---------------------------------------------------


def _skill_name(tool_input: Mapping[str, Any]) -> str:
    """Имя скилла из входа `Skill`: `/wave`, `plugin:wave` → `wave`."""
    for key in ("skill", "name", "command"):
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            word = value.strip().split()[0]
            return word.lstrip("/").rsplit(":", 1)[-1]
    return ""


def _launches_dispatch_script(command: str) -> bool:
    """Команда оболочки запускает цикл волн или интеграцию волны.

    Команда режется на звенья (`&&`, `||`, `;`, `|`, перевод строки); звено —
    запуск, если его первое слово (после присваиваний `VAR=...` и оператора
    вызова PowerShell `&`) — интерпретатор, а среди слов есть имя скрипта."""
    for segment in _SEGMENT_SPLIT.split(command):
        words = [word.strip("\"'`()") for word in segment.split()]
        words = [word for word in words if word and word != "&"]
        while words and _ENV_ASSIGNMENT.match(words[0]):
            words.pop(0)
        if not words:
            continue
        head = words[0].replace("\\", "/").rsplit("/", 1)[-1].lower()
        head = head.removesuffix(".exe")
        names = {word.replace("\\", "/").rsplit("/", 1)[-1] for word in words}
        if head in DISPATCH_SCRIPTS:
            return True
        if head in INTERPRETERS and names & set(DISPATCH_SCRIPTS):
            return True
    return False


def dispatch_of(tool_name: str, tool_input: Mapping[str, Any]) -> str | None:
    """Чем вызов раздаёт новое поручение — или `None`, если ничем."""
    if tool_name in DISPATCH_TOOLS:
        return tool_name
    if tool_name == "Skill":
        skill = _skill_name(tool_input)
        return f"скилл /{skill}" if skill in DISPATCH_SKILLS else None
    if tool_name in SHELL_TOOLS:
        command = tool_input.get("command")
        if isinstance(command, str) and _launches_dispatch_script(command):
            script = next(name for name in DISPATCH_SCRIPTS if name in command)
            return f"запуск {script}"
    return None


# --- сообщения ------------------------------------------------------------------------


def handoff_path(today: date, session_id: str) -> str:
    """Куда писать передачу смены (ADR-0056, п. 4): не `docs/handoff/` — у смены
    координатора нет своего коммита, с которым сверялась бы запись."""
    return succession.handoff_name(today, session_id or "session")


def launch_command(handoff: str, session_id: str, permission_mode: str | None) -> str:
    mode = f" --permission-mode {permission_mode}" if permission_mode else ""
    return f"python tools/succession.py launch --handoff {handoff} --session {session_id}{mode}"


def succession_text(
    reason: str, handoff: str, command: str, wave: str | None, budget: context_budget.Budget
) -> str:
    """Строка защёлки: путь передачи, её разделы, команда смены (ADR-0056, п. 2)."""
    amount = f" ({_amount(budget)})" if budget.share is not None else ""
    sections = ", ".join(f"«{name}»" for name in succession.REQUIRED_SECTIONS)
    tail = (
        f" Затем завершите сессию: цикл run_waves.py запустит новую сессию волны {wave} "
        f"с этой передачей."
        if wave is not None
        else " Команда откроет преемника в новом окне с этой передачей."
    )
    return (
        f"Смена координатора (ADR-0056): {succession.REASON_TEXT.get(reason, reason)}{amount}. "
        f"Новые поручения (Agent, /wave, /harness-drain, run_waves.py, integrate_wave.py) "
        f"отклоняются; начатое слияние, коммит или интеграцию доведите до конца. Сразу "
        f"запишите передачу в {handoff} — разделы {sections} — и запустите смену: "
        f"{command}.{tail}"
    )


def pending_text(board: Path, pending: Mapping[str, Any], session_id: str) -> str:
    """Преемник запущен, не подтверждён (H-138): повторной смены не требовать."""
    return (
        f"Смена координатора (ADR-0056): преемник запущен, не подтверждён — "
        f"{succession.pending_text(board, pending, [session_id])}. Повторно смену не "
        f"запускайте: второе окно — второй координатор, `succession.py launch` откажет. "
        f"Новые поручения отклоняются; дальше работает преемник в своём окне, повтор "
        f"запуска (--force) — только словом владельца."
    )


def replaced_text(successor: Mapping[str, Any]) -> str:
    """Отказ сменённой сессии: дальше работает преемник (ADR-0056, п. 6)."""
    if successor.get("loop") is not None:
        return (
            f"Сессия сменена: маркер смены волны {successor['loop']} записан. Завершите "
            f"ответ — цикл run_waves.py запустит новую сессию с передачей "
            f"{successor.get('handoff', '')}."
        )
    session = str(successor.get("session_id", ""))[:8]
    return (
        f"Эта сессия сменена преемником {successor.get('name', session)} (окно "
        f"«{successor.get('title', successor.get('name', ''))}», сессия {session}) — "
        f"говорите с ним. Здесь разрешено только чтение."
    )


def _amount(budget: context_budget.Budget) -> str:
    assert budget.tokens is not None and budget.window is not None and budget.share is not None
    return (
        f"занято {context_budget.thousands(budget.tokens)} тыс. токенов из "
        f"{context_budget.thousands(budget.window)} тыс. окна модели {budget.model} — "
        f"{context_budget.percent(budget.share)} %"
    )


def _block_threshold(budget: context_budget.Budget) -> str:
    assert budget.window is not None
    limit = context_budget.thousands(round(budget.window * context_budget.BLOCK_SHARE))
    return (
        f"порог запрета новых поручений — {round(context_budget.BLOCK_SHARE * 100)} % "
        f"({limit} тыс.; решение владельца 3.12.2026, Р3)"
    )


def warning_text(budget: context_budget.Budget, handoff: str) -> str:
    """Строка контекста на пересечении 40 % и на каждом следующем шаге."""
    if not SUCCESSION:
        return (
            f"Бюджет контекста: {_amount(budget)}. Смена координатора и запрет новых "
            f"поручений выключены (решение владельца 8.12.2026, H-149): автосжатие "
            f"разрешено. Держите состав волны, брифы и номера запущенных субагентов в "
            f"файле, а не только в контексте — после сжатия их не восстановить."
        )
    if budget.blocks:
        return (
            f"Бюджет контекста: {_amount(budget)}; {_block_threshold(budget)} пройден. "
            f"Новые поручения (Agent, /wave, /harness-drain, run_waves.py, "
            f"integrate_wave.py) отклоняются. Сразу запишите передачу в {handoff} и "
            f"запустите смену: python tools/succession.py launch."
        )
    return (
        f"Бюджет контекста: {_amount(budget)}; {_block_threshold(budget)}. Закончите "
        f"текущий шаг и готовьте передачу в {handoff}; новых поручений не начинайте — "
        f"на пороге запрета их раздаст преемник (python tools/succession.py launch)."
    )


def deny_text(budget: context_budget.Budget, dispatch: str, handoff: str, command: str) -> str:
    """Причина отказа новому поручению на защёлке смены — с путём смены."""
    amount = (
        f"Бюджет контекста координатора исчерпан: {_amount(budget)}; {_block_threshold(budget)}. "
        if budget.blocks
        else "Смена координатора начата (автосжатие отклонено или уже прошло). "
    )
    return (
        f"{amount}Новое поручение ({dispatch}) не запускается. Сразу запишите передачу "
        f"в {handoff} и запустите смену: {command}. Запись передачи, чтение и git не "
        f"запрещены."
    )


def unknown_text(budget: context_budget.Budget) -> str:
    """Однократная строка: доля неизвестна, запрета по бюджету нет."""
    if budget.tokens is None:
        return (
            f"Бюджет контекста: {budget.reason}. Доля окна неизвестна, запрета новых "
            f"поручений по бюджету нет; строка показывается один раз."
        )
    return (
        f"Бюджет контекста: {budget.reason}; занято "
        f"{context_budget.thousands(budget.tokens)} тыс. токенов. Доля окна неизвестна, "
        f"запрета новых поручений по бюджету нет; строка показывается один раз."
    )


# --- что уже показано -----------------------------------------------------------------


class Memory:
    """Файл сессии в каталоге доски: последний показанный шаг и показанные неизвестности.

    Каталога нет — создаётся; файл битый — считается пустым: худшее последствие —
    повтор строки, а не потеря запрета."""

    def __init__(self, directory: Path, session_id: str) -> None:
        self.directory = directory
        safe = re.sub(r"[^A-Za-z0-9_-]", "_", session_id)
        self.path = directory / f"{safe}.json"
        self.record: dict[str, Any] = {"session_id": session_id, "step": None, "noted": []}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        if isinstance(data, dict) and data.get("session_id") == session_id:
            step = data.get("step")
            noted = data.get("noted")
            self.record["step"] = step if isinstance(step, int) else None
            if isinstance(noted, list):
                self.record["noted"] = [item for item in noted if isinstance(item, str)]
        self.changed = False

    def first_note(self, key: str) -> bool:
        """Неизвестность этого вида показывается впервые — запомнить и показать."""
        noted: list[str] = self.record["noted"]
        if key in noted:
            return False
        noted.append(key)
        self.changed = True
        return True

    def crossed(self, step: int | None) -> bool:
        """Доля перешла на шаг выше показанного — показать; ниже — запомнить спад.

        После автосжатия или `/clear` доля падает: шаг запоминается ниже, и новое
        пересечение снова предупреждается."""
        shown = self.record["step"]
        if step is None:
            if shown is not None:
                self.record["step"] = None
                self.changed = True
            return False
        if shown is None or step > shown:
            self.record["step"] = step
            self.changed = True
            return True
        if step < shown:
            self.record["step"] = step
            self.changed = True
        return False

    def save(self) -> None:
        if not self.changed:
            return
        self.directory.mkdir(parents=True, exist_ok=True)
        self.record["updated"] = time.time()
        # Атомарно: параллельные вызовы инструментов зовут хук одновременно.
        tmp = self.path.with_suffix(f".{time.time_ns() % 1_000_000}.tmp")
        tmp.write_text(json.dumps(self.record, ensure_ascii=False), encoding="utf-8", newline="\n")
        tmp.replace(self.path)
        self._purge()

    def _purge(self) -> None:
        limit = time.time() - PURGE_SECONDS
        for entry in self.directory.glob("*.json"):
            try:
                if entry.stat().st_mtime < limit:
                    entry.unlink()
            except OSError:
                continue


def memory_for(config: harness_config.HarnessConfig, session_id: str) -> Memory:
    return Memory(config.resolve(config.board.dir) / CONTEXT_DIR, session_id)


# --- событие --------------------------------------------------------------------------


def _context(event: str, text: str) -> dict[str, Any]:
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}


def handle(
    payload: Mapping[str, Any],
    config: harness_config.HarnessConfig | Unknown,
    *,
    today: date | None = None,
) -> dict[str, Any] | None:
    """Ответ хука на событие — словарь для stdout или `None` (молчать, разрешить)."""
    event = payload.get("hook_event_name")
    if event not in EVENTS:
        return None
    agent_id = payload.get("agent_id")
    if isinstance(agent_id, str) and agent_id:
        return None
    session_id = payload.get("session_id")
    raw_transcript = payload.get("transcript_path")
    transcript = raw_transcript if isinstance(raw_transcript, str) and raw_transcript else None
    if not isinstance(session_id, str) or not session_id:
        session_id = Path(transcript).stem if transcript else ""
    usage = transcripts.for_hook(payload)
    budget = context_budget.for_main_thread(transcript, usage, config)
    day = today or date.today()

    if isinstance(config, Unknown):
        # Без настроек нет и каталога доски: однократность не запомнить. Строка —
        # только на запросе пользователя, чтобы не повторяться на каждом инструменте.
        return _context(event, unknown_text(budget)) if event == PROMPT else None
    if session_id:
        compacted = getattr(usage, "source", None) == transcripts.SOURCE_COMPACT
        answer = _succession(event, payload, budget, config, session_id, day, compacted)
        if answer is not _PASS:
            return answer if isinstance(answer, dict) else None
    if event in (PRE_COMPACT, STOP):
        return None
    memory = memory_for(config, session_id) if session_id else None
    try:
        return _answer(event, payload, budget, memory, day)
    finally:
        if memory is not None:
            memory.save()


_PASS: Final = object()
"""Смене нечего сказать — дальше обычный бюджет H-110."""


def _deny(reason: str) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": PRE_TOOL,
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def _dispatch(payload: Mapping[str, Any]) -> str | None:
    tool_name = payload.get("tool_name")
    tool_input = payload.get("tool_input")
    return dispatch_of(
        tool_name if isinstance(tool_name, str) else "",
        tool_input if isinstance(tool_input, Mapping) else {},
    )


def _succession(
    event: str,
    payload: Mapping[str, Any],
    budget: context_budget.Budget,
    config: harness_config.HarnessConfig,
    session_id: str,
    day: date,
    compacted: bool,
) -> object:
    """Защёлка смены и отказ сменённой сессии; `_PASS` — смене сказать нечего."""
    board = config.resolve(config.board.dir)
    state = succession.load_state(board, session_id)
    successor = state.get("succeeded_by")
    if isinstance(successor, Mapping):
        if event == PRE_TOOL and payload.get("tool_name") not in succession.READ_TOOLS:
            return _deny(replaced_text(successor))
        if event == PROMPT:
            return _context(event, replaced_text(successor))
        return None
    if not SUCCESSION:
        # H-149: ни защёлки, ни ожидания преемника — сжатие и остановка проходят.
        return None if event in (PRE_COMPACT, STOP) else _PASS
    if event == PROMPT:
        prompt = payload.get("prompt")
        if not (isinstance(prompt, str) and prompt.startswith(succession.SUCCESSOR_PREFIX)):
            succession.reset_chain(board, session_id)
    trigger = payload.get("trigger")
    if event == PRE_COMPACT and trigger != TRIGGER_AUTO:
        # Ручное `/compact` — воля владельца: смены нет, и граница сжатия после
        # него защёлку не ставит.
        state["compact_trigger"] = trigger if isinstance(trigger, str) else "manual"
        succession.save_state(board, state)
        return None
    pending = state.get("pending")
    if isinstance(pending, Mapping):
        # H-138, эпизод de59fe42: преемник поднимался дольше ожидания, а Stop
        # требовал запуска смены — риск второго координатора.
        text = pending_text(board, pending, session_id)
        if event == PRE_TOOL:
            return _deny(text) if _dispatch(payload) else None
        if event == PRE_COMPACT:
            return {"decision": "block", "reason": text}
        if event == STOP:
            return None
        return _context(event, text)
    latch = state.get("latch")
    reason: str | None = latch.get("reason") if isinstance(latch, Mapping) else None
    if reason is None:
        if event == PRE_COMPACT:
            reason = succession.REASON_PRECOMPACT
        elif budget.blocks:
            reason = succession.REASON_BUDGET
        elif (
            compacted and event in (PROMPT, POST_TOOL) and state.get("compact_trigger") != "manual"
        ):
            reason = succession.REASON_COMPACTED
        if reason is None:
            return _PASS
        mode = payload.get("permission_mode")
        succession.set_latch(
            board, session_id, reason, permission_mode=mode if isinstance(mode, str) else None
        )
        state = succession.load_state(board, session_id)
    handoff = handoff_path(day, session_id)
    # H-138: режим предшественника в команду не идёт — без флага преемник
    # стартует в `auto` (решение владельца 6.12.2026); в состоянии он остаётся.
    command = launch_command(handoff, session_id, None)
    text = succession_text(reason, handoff, command, succession.loop_wave(), budget)
    if event == PRE_TOOL:
        dispatch = _dispatch(payload)
        return _deny(deny_text(budget, dispatch, handoff, command)) if dispatch else None
    if event == PRE_COMPACT:
        return {"decision": "block", "reason": text}
    if event == STOP:
        return None if payload.get("stop_hook_active") else {"decision": "block", "reason": text}
    return _context(event, text)


def _answer(
    event: str,
    payload: Mapping[str, Any],
    budget: context_budget.Budget,
    memory: Memory | None,
    day: date,
) -> dict[str, Any] | None:
    session_id = payload.get("session_id")
    handoff = handoff_path(day, session_id if isinstance(session_id, str) else "")
    if event == PRE_TOOL and budget.blocks and SUCCESSION:
        # Сюда запрет доходит только без id сессии: с ним защёлка ответила раньше.
        dispatch = _dispatch(payload)
        if dispatch is not None:
            command = launch_command(handoff, "<id сессии>", None)
            return _deny(deny_text(budget, dispatch, handoff, command))
    if budget.level == context_budget.UNKNOWN:
        key = budget.unknown_key or context_budget.KEY_USAGE
        if memory is None or memory.first_note(key):
            return _context(event, unknown_text(budget))
        return None
    if event == PRE_TOOL or memory is None:
        return None
    if memory.crossed(context_budget.step_of(budget.share)):
        return _context(event, warning_text(budget, handoff))
    return None


def load_config(root: Path) -> harness_config.HarnessConfig | Unknown:
    try:
        return harness_config.load(root)
    except harness_config.ConfigError as error:
        return Unknown(str(error))


def main() -> int:
    raw = hook_io.read_text()
    if not raw.strip():
        return 0
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        return 0
    answer = handle(payload, load_config(ROOT))
    if answer is not None:
        print(json.dumps(answer, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    # Отказ бюджета — разрешение, а не запрет: хук открывается при отказе.
    try:
        exit_code = main()
    except Exception as exc:  # noqa: BLE001
        print(f"context_budget_hook: {type(exc).__name__}: {exc}", file=sys.stderr)
        exit_code = 0
    raise SystemExit(exit_code)
