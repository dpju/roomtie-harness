"""Цикл волн без присутствия: на каждую волну — новая сессия `claude -p`, продвижение — по git.

Задача H-033. Владелец спросил 30 октября 2026, может ли координатор сам
запускать новую сессию после окончания волны. Может не координатор, а этот
цикл из консоли владельца: состояние проекта живёт в git (карточки, записи
хендоффа, таблица «Волны» бэклога — `tools/waves.py`, H-031), поэтому новой
сессии память предыдущей не нужна. Цикл ничего не решает за агента и ничего
не пишет в git: он спрашивает, какая волна первая несданная, запускает на неё
сессию, после выхода сессии спрашивает снова и по ответу судит, сдана ли волна.

Что делает `python tools/run_waves.py --backlog docs/ui/backlog.md`
(оболочка владельца — `tools/run_waves.ps1`, она ставит PATH на `.venv\\Scripts`,
`INTERIOR_DATA_DIR` и UTF-8):

1. Следующая волна — `waves.next_unfinished` по таблице бэклога. Состояние
   «сдана» считается по истории интеграционной ветки `m/<веха>-waves`
   (веха — из бэклога, «Веха M-UI», или `--milestone`), если она уже есть:
   сданное волной до слияния в `main` в нём не видно, а следующая волна
   стартует от неё (H-032). Ветки нет — по `HEAD` основного дерева. Сливает
   каждую сданную волну координатор в своей сессии (`/wave`, шаг 6; H-136,
   решение владельца Q-492), цикл сам не сливает ничего. Волн не осталось —
   код 0 и строка о ветке: слита в `main` — отправка в `origin` за владельцем;
   не слита (скрипт слияния остановился — чужие правки в дереве, `main` ушёл)
   — команда `merge-branch.ps1 -Branch m/<веха>-waves -NoPush` владельцу.
2. Перед запуском каждой сессии — файл-флаг `var/waves/STOP`: есть — остановка,
   код 0, причина в выводе. Флаг цикл не удаляет: владелец ставит и снимает
   его сам.
3. Сессия — новый процесс `claude -p --add-dir .. --permission-mode auto
   "/wave N <бэклог>"` из корня дерева, в унаследованном окружении плюс
   `PYTHONUTF8`/`PYTHONIOENCODING`. Режим `auto` — решение владельца
   3.12.2026 (H-127): всё, что запускает координатор, решает рутину без
   владельца; `--add-dir ..` — родитель дерева, где лежат worktree задач и вех
   (`../<дерево>-wt-*`), рабочим каталогом сессии без личного абсолютного пути
   в git. Других флагов режима, отключающих предохранители или хуки, цикл не
   передаёт (это проверяет тест по тексту скриптов). Вывод сессии целиком — в
   `var/waves/<дата>-wave-N-attempt-K.log` (каталог `var/` не в git); первая
   строка журнала — «попытка K, команда …», её цикл пишет до запуска процесса
   (H-043): попытки считаются по журналам цикла, а не по следу сессии. В
   консоль — одна строка на попытку.
4. После выхода сессии — снова `next_unfinished`. Та же волна — попытка
   неудачна, код выхода сессии при этом не критерий (сессия могла упасть
   после сдачи или выйти нулём, ничего не сделав). После `--max-attempts`
   неудач подряд по одной волне — код 1 и отчёт
   `.claude/outbox/<дата>-waves-stopped.md`: волна, несданные задачи с
   состоянием, хвост журнала последней сессии. Сессия длиннее
   `--session-timeout` (по умолчанию `SESSION_TIMEOUT_HOURS`) останавливается:
   дерево её процессов завершено, попытка неудачна, строка о пределе — в
   журнале попытки и в отчёте остановки (H-037). После каждой сессии журнал
   просматривается на записи предохранителя `permissionDecision: ask`
   (форма — `tools/hooks/guard.py`, F-083): найденные дописываются блоком в
   конец журнала (причина, команда, путь) и попадают в отчёт остановки —
   в сессии `claude -p` вопрос равен отказу, без следа причина провала
   невидима (H-039). Так же собираются отказы самого Claude Code — классификатора
   режима `auto` («denied by the Claude Code auto mode classifier. Reason: …»)
   и вопроса без человека: блок «Классификатор auto отказал» с причиной и
   командой (H-127).
5. `--from N` / `--to M` — окно волн. Первая несданная волна раньше `--from`
   — код 2 без запуска: цикл волну не пропускает (как скилл `/wave`). Волна
   за `--to` — выход 0 со строкой о ветке, как при «волн не осталось».

Отказы до первой сессии — код 2: команды сессии нет в PATH; цикл запущен из
сессии агента (переменная `CLAUDECODE` — два живых агента в одном дереве без
доски, заметка карточки); веха не определена; бэклог или таблица недоступны.
Переменной `INTERIOR_DATA_DIR` в окружении нет — предупреждение: без неё
шлюзы `plan-01` в сессиях молча пропускаются (F-063).

6. **Смена координатора** (H-121, ADR-0056, способ Г): в окружение сессии
   ставится `HARNESS_SUCCESSION_WAVE=<N>` (`succession.LOOP_ENV`). Сессия на
   защёлке бюджета контекста пишет передачу, командой `tools/succession.py
   launch` — маркер `<доска>/succession/<N>.json` и выходит. Код 0 + маркер +
   передача с обязательными разделами — **смена**, а не провал: попытка не
   засчитывается, следующая сессия той же волны получает путь передачи в
   промпте, маркер переносится в журнал попытки и удаляется. Маркер есть, а
   передача не проходит проверку (или код не 0) — провал с причиной. Смен
   подряд по волне больше `succession.MAX_CHAIN` — остановка с отчётом
   `waves-stopped.md`, как при провале.

`--session-command` подменяет `claude -p` (тесты: скрипт, который «сдаёт»
волну коммитами или ничего не делает). Только stdlib; таблица и состояние —
из `waves.py`, имя вехи и скрипт владельца — из `integrate_wave.py`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from collections import deque
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(ROOT))

import tasks as runner  # noqa: E402

import integrate_wave  # noqa: E402
import succession  # noqa: E402
import waves  # noqa: E402

GIT = "git"
DEFAULT_SESSION_COMMAND = "claude -p --add-dir .. --permission-mode auto"
"""Сессия цикла (H-127): режим `auto` и родитель дерева рабочим каталогом —
worktree задач `../<дерево>-wt-*` без вопроса разрешения. `..` считается от
`cwd` сессии, а это всегда корень дерева (`run_session`). `--add-dir` принимает
несколько каталогов, поэтому за ним идёт опция, а не промпт: иначе промпт ушёл
бы в список каталогов."""
DEFAULT_MAX_ATTEMPTS = 2
LOG_DIR = "var/waves"
STOP_FLAG = "STOP"
OUTBOX = ".claude/outbox"
PROMPT = "/wave {wave} {backlog}"
"""Промпт сессии: скилл `/wave` принимает номер волны и путь бэклога (H-033)."""
NESTED_SESSION_VAR = "CLAUDECODE"
"""Claude Code выставляет её своим подпроцессам: цикл внутри сессии агента — отказ."""
TAIL_LINES = 40
SESSION_TIMEOUT_HOURS = 6.0
"""Предел на одну сессию цикла (H-037; решение владельца 31 октября 2026):
три задачи волны по два часа с запасом. По истечении дерево процессов сессии
завершено (`runner.kill_tree` — субагенты и их `verify` — потомки сессии),
попытка считается неудачной, строка о пределе — в журнале попытки и в отчёте
`waves-stopped.md`. Без предела зависший `verify` внутри сессии (эпизод
31 октября 2026, девять часов) держал бы цикл вечно. `--session-timeout`
подменяет число (часы, дробные допустимы — тесты). Ожидание `verify` сессии в
очереди pytest машины (H-050) в предел не входит (H-067): переменная учёта
очереди от `runner.run_limited` доходит через `claude -p` до Bash субагентов."""
SESSION_TIMED_OUT = "сессия остановлена по пределу времени"

EXIT_OK = 0
EXIT_ATTEMPTS = 1
EXIT_REFUSED = 2

NO_WAVES_LEFT = waves.NO_WAVES_LEFT
WAVE_DELIVERED = "сдана"
MERGED_BY_COORDINATOR = (
    "слита в main координатором волны (H-136, Q-492); отправка в origin — владелец"
)
NO_BRANCH = "ветки нет — сливать нечего"
NOT_MERGED = (
    "не слита в main (скрипт слияния остановился или не запускался) — "
    "слияние, затем отправка в origin — владелец"
)
WAVE_NOT_DELIVERED = "не сдана"
STOPPED_BY_FLAG = "остановлено флагом"
ATTEMPTS_EXHAUSTED = "предел попыток исчерпан"
SUCCESSIONS_EXHAUSTED = "предел смен подряд исчерпан"
SUCCESSION = "смена координатора"
SUCCESSION_REJECTED = "маркер смены есть, смена не засчитана"
PROMPT_HANDOFF = " Передача предшественника: {handoff} — прочитай её первой."
NO_SESSION_COMMAND = "команда сессии не найдена"
NESTED_SESSION = "цикл запущен из сессии агента"
NO_MILESTONE = "веха не определена"
"""Тексты — константы: их читают тесты и ищут глазами в консоли."""


class LoopError(Exception):
    """Цикл не может начаться или продолжаться осмысленно: код 2."""


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [GIT, *args],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def branch_exists(root: Path, branch: str) -> bool:
    return _git(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}").returncode == 0


def milestone(root: Path, backlog: str, explicit: str | None) -> str:
    if explicit:
        return explicit
    path = root / backlog
    if not path.is_file():
        raise LoopError(f"бэклога нет: {backlog}")
    found = integrate_wave.milestone_of(path.read_text(encoding="utf-8"))
    if not found:
        raise LoopError(f"{NO_MILESTONE} по тексту {backlog} — укажите --milestone")
    return found


def state_ref(root: Path, branch: str) -> str | None:
    """История для признака «сдана»: интеграционная ветка, если есть, иначе HEAD."""
    return branch if branch_exists(root, branch) else None


def next_wave(root: Path, backlog: str, ref: str | None) -> waves.WaveState | None:
    try:
        return waves.next_unfinished(waves.inspect(root, backlog, ref))
    except waves.WavesError as exc:
        raise LoopError(str(exc)) from exc


def session_command(command: str) -> list[str]:
    parts = shlex.split(command, posix=True)
    if not parts:
        raise LoopError(f"{NO_SESSION_COMMAND}: пустая команда")
    executable = shutil.which(parts[0]) or (parts[0] if Path(parts[0]).is_file() else None)
    if executable is None:
        raise LoopError(f"{NO_SESSION_COMMAND}: {parts[0]} (PATH и .venv\\Scripts оболочки)")
    return [executable, *parts[1:]]


def wave_prompt(number: int, backlog: str, handoff: str | None = None) -> str:
    prompt = PROMPT.format(wave=number, backlog=backlog)
    return prompt + PROMPT_HANDOFF.format(handoff=handoff) if handoff else prompt


def take_marker(root: Path, number: int, code: int, log: Path) -> tuple[str | None, str | None]:
    """Маркер смены после сессии: (передача, `None`) — смена засчитана;
    (`None`, причина) — маркер есть, но смена не засчитана; (`None`, `None`) —
    маркера нет. Маркер переносится в журнал попытки и удаляется в любом случае:
    следующая сессия не должна увидеть чужой."""
    board = succession.board_dir(root)
    path = succession.marker_path(board, number)
    if not path.is_file():
        return None, None
    raw = path.read_text(encoding="utf-8", errors="replace")
    path.unlink()
    with log.open("a", encoding="utf-8", errors="replace") as handle:
        handle.write(f"\n## Маркер смены {path.name}\n\n{raw}\n")
    marker = succession.read_json_text(raw)
    handoff = marker.get("handoff") if marker else None
    if code != 0:
        return None, f"{SUCCESSION_REJECTED}: сессия вышла кодом {code}"
    if not isinstance(handoff, str) or not handoff:
        return None, f"{SUCCESSION_REJECTED}: в маркере нет пути передачи"
    problems = succession.check_handoff_file(root / handoff)
    if problems:
        return None, f"{SUCCESSION_REJECTED}: передача {handoff} — " + "; ".join(problems)
    return handoff, None


def timeout_line(hours: float) -> str:
    return f"{SESSION_TIMED_OUT} {hours:g} ч"


def attempt_line(attempt: int, command: list[str], prompt: str) -> str:
    """Первая строка журнала попытки. Пишется и сбрасывается на диск до запуска
    процесса сессии (H-043, F-091): попытку называет сам цикл, а не след сессии —
    сессия, убитая пределом раньше, чем успела что-либо напечатать, всё равно
    оставляет журнал со своей попыткой и строкой о пределе."""
    return f"попытка {attempt}, команда: {' '.join(command)} {prompt!r}"


def run_session(
    command: list[str],
    prompt: str,
    root: Path,
    log: Path,
    timeout_hours: float = SESSION_TIMEOUT_HOURS,
    attempt: int = 1,
    wave: int | None = None,
) -> tuple[int, str | None]:
    """Сессия пишет в журнал целиком; возвращаются её код выхода и строка
    «остановлена по пределу времени» (`None` — не останавливалась). Остановлена —
    дерево процессов завершено, и в журнале последняя строка называет предел,
    сколько сессия шла и сколько из этого её `verify` ждали очередь pytest
    машины (H-067: ожидание в предел не засчитывается, `runner.run_limited`).
    Первая строка журнала — `attempt_line`, до старта процесса."""
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    if wave is not None:
        env[succession.LOOP_ENV] = str(wave)
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w", encoding="utf-8", errors="replace") as handle:
        handle.write(attempt_line(attempt, command, prompt) + "\n\n")
        handle.flush()
        result = runner.run_limited(
            [*command, prompt],
            timeout_hours * 3600,
            cwd=root,
            env=env,
            stdout=handle,
            stderr=subprocess.STDOUT,
        )
        line = None
        if result.expired:
            line = (
                f"{timeout_line(timeout_hours)}; "
                f"{runner.queue_wait_note(result.ran, result.queued)}"
            )
            handle.write(f"\n{line}; дерево процессов завершено\n")
    return result.code, line


ASK_RE = re.compile(r"permissionDecision\"?\s*[:=]\s*\"?ask\b")
"""Запись предохранителя в журнале сессии (H-039, F-083): JSON хука
`tools/hooks/guard.py` — `"permissionDecision": "ask"` — либо та же пара в
транскрипте `permissionDecision: ask`."""
ASK_REASON_RE = re.compile(r"permissionDecisionReason\"?\s*[:=]\s*\"?(?P<reason>[^\"\n}]*)")
ASK_FIELD_RES = {
    "command": re.compile(r"\"command\"\s*:\s*\"(?P<value>(?:[^\"\\]|\\.)*)\""),
    "path": re.compile(r"\"file_path\"\s*:\s*\"(?P<value>(?:[^\"\\]|\\.)*)\""),
}
ASK_CONTEXT_LINES = 3
"""Сколько строк после записи просматривать в поисках причины и команды, если
они не на той же строке (транскрипт переносит поля)."""
ASK_HEADER = "Предохранитель ответил ask"
NO_ASK = "записей ask нет"


@dataclass(frozen=True)
class AskRecord:
    line: int
    reason: str
    command: str
    path: str
    kind: str = "ask"
    """`ask` — вопрос предохранителя проекта; `denial` — отказ Claude Code (H-127)."""

    def render(self) -> str:
        parts = [f"строка {self.line}: {self.reason or 'причина не названа'}"]
        if self.command:
            parts.append(f"команда: `{self.command}`")
        if self.path:
            parts.append(f"путь: `{self.path}`")
        return " — ".join(parts)


def _walk(value: Any, wanted: str) -> str | None:
    if isinstance(value, dict):
        for key, item in value.items():
            if key == wanted and isinstance(item, str):
                return item
            found = _walk(item, wanted)
            if found is not None:
                return found
    elif isinstance(value, list):
        for item in value:
            found = _walk(item, wanted)
            if found is not None:
                return found
    return None


def ask_records(text: str) -> list[AskRecord]:
    """Записи `permissionDecision: ask` из вывода сессии: причина, команда и
    путь — из JSON-объекта строки, если она им является, иначе по шаблонам в
    этой и следующих `ASK_CONTEXT_LINES` строках."""
    lines = text.splitlines()
    found: list[AskRecord] = []
    for index, line in enumerate(lines):
        if not ASK_RE.search(line):
            continue
        window = "\n".join(lines[index : index + 1 + ASK_CONTEXT_LINES])
        reason = command = path = ""
        stripped = line.strip()
        if stripped.startswith("{"):
            try:
                data = json.loads(stripped)
            except ValueError:
                data = None
            if isinstance(data, dict):
                reason = _walk(data, "permissionDecisionReason") or ""
                command = _walk(data, "command") or ""
                path = _walk(data, "file_path") or ""
        if not reason:
            match = ASK_REASON_RE.search(window)
            reason = match.group("reason").strip() if match else ""
        if not command:
            match = ASK_FIELD_RES["command"].search(window)
            command = match.group("value") if match else ""
        if not path:
            match = ASK_FIELD_RES["path"].search(window)
            path = match.group("value") if match else ""
        found.append(AskRecord(index + 1, reason, command, path))
    return found


DENIAL_REASON = r"\[?(?P<reason>[^\].\"\n]+)"
DENIAL_RES = (
    re.compile(r"denied by the Claude Code auto mode classifier\. Reason: " + DENIAL_REASON),
    re.compile(r"Permission for this action has been denied\. Reason: " + DENIAL_REASON),
    re.compile(
        r"Permission for this tool use was denied: (?P<reason>it requires interactive approval)"
    ),
)
"""Отказы самого Claude Code (H-127), литералы CLI 2.1.337: классификатор режима
`auto`, отказ без классификатора и вопрос, на который в `claude -p` некому ответить.
Первая форма снята с реального прогона (стенограмма 5.12.2026; тесты цикла
сняты H-207)."""
DENIAL_COMMAND_RE = re.compile(r"команда:\s*`(?P<value>[^`]+)`")
"""Строка команды, которой координатор сопровождает процитированный отказ (`/wave`)."""
DENIAL_HEADER = "Классификатор auto отказал"
DENIAL = "denial"


def _tool_command(record: Any, tool_use_id: str) -> str:
    """Команда (или путь) вызова `tool_use_id` в записи `stream-json`."""
    if isinstance(record, dict):
        if record.get("type") == "tool_use" and record.get("id") == tool_use_id:
            data = record.get("input") or {}
            return str(data.get("command") or data.get("file_path") or "")
        values: Any = record.values()
    elif isinstance(record, list):
        values = record
    else:
        return ""
    for item in values:
        found = _tool_command(item, tool_use_id)
        if found:
            return found
    return ""


def denial_records(text: str) -> list[AskRecord]:
    """Отказы Claude Code в выводе сессии: причина — из текста отказа; команда —
    из вызова инструмента, на который он ответил (строки `stream-json`), либо из
    строки «команда: `…`» рядом (отказ, процитированный координатором)."""
    lines = text.splitlines()
    parsed: list[Any] = []
    for line in lines:
        stripped = line.strip()
        try:
            parsed.append(json.loads(stripped) if stripped.startswith("{") else None)
        except ValueError:
            parsed.append(None)
    found: list[AskRecord] = []
    for index, line in enumerate(lines):
        match = next((m for m in (r.search(line) for r in DENIAL_RES) if m), None)
        if match is None:
            continue
        command = ""
        tool_use_id = _walk(parsed[index], "tool_use_id") if parsed[index] is not None else None
        if tool_use_id:
            for record in reversed(parsed[:index]):
                command = _tool_command(record, tool_use_id)
                if command:
                    break
        if not command:
            window = "\n".join(lines[index : index + 1 + ASK_CONTEXT_LINES])
            quoted = DENIAL_COMMAND_RE.search(window) or ASK_FIELD_RES["command"].search(window)
            command = quoted.group("value") if quoted else ""
        found.append(AskRecord(index + 1, match.group("reason").strip(), command, "", DENIAL))
    return found


def denial_block(records: list[AskRecord]) -> list[str]:
    """Блок отказов Claude Code для журнала попытки и отчёта остановки (H-127)."""
    if not records:
        return []
    lines = [f"## {DENIAL_HEADER} ({len(records)})", ""]
    lines.extend(f"* {record.render()}" for record in records)
    lines.append("")
    lines.append(
        "Отказ Claude Code, не предохранителя проекта: команда не выполнена. Обход "
        "запрещён; не хватает правила `allow` или каталога — находка по настройке "
        "(`.claude/settings.json`, docs/RUNBOOK.md, «Волны без присутствия»)."
    )
    return lines


def ask_block(records: list[AskRecord]) -> list[str]:
    """Блок для журнала попытки и отчёта остановки: в сессии `claude -p`
    каждый `ask` — отказ, без следа причина провала невидима (F-083)."""
    if not records:
        return []
    lines = [f"## {ASK_HEADER} ({len(records)})", ""]
    lines.extend(f"* {record.render()}" for record in records)
    lines.append("")
    lines.append(
        "В автономной сессии вопрос равен отказу: команда не выполнена. Правка зоны "
        "`product/` — решение владельца; иная команда — находка по предохранителю "
        "(docs/RUNBOOK.md, «Волны без присутствия»)."
    )
    return lines


def permission_blocks(records: list[AskRecord]) -> list[str]:
    """Блоки `ask` предохранителя и отказов Claude Code — каждый своим заголовком."""
    asks = ask_block([record for record in records if record.kind != DENIAL])
    denials = denial_block([record for record in records if record.kind == DENIAL])
    return [*asks, *([""] if asks and denials else []), *denials]


def permission_note(records: list[AskRecord]) -> str:
    """Хвост строки попытки в консоли: сколько вопросов и отказов (нет — пусто)."""
    asks = sum(record.kind != DENIAL for record in records)
    denials = len(records) - asks
    parts = [f"{ASK_HEADER.lower()}: {asks}"] if asks else []
    parts += [f"{DENIAL_HEADER.lower()}: {denials}"] if denials else []
    return "".join(f", {part}" for part in parts)


def trace_asks(log: Path) -> list[AskRecord]:
    """После сессии: найти в журнале записи `ask` и отказы Claude Code (H-127) и
    дописать блоки в его конец."""
    if not log.is_file():
        return []
    text = log.read_text(encoding="utf-8", errors="replace")
    records = ask_records(text) + denial_records(text)
    if records:
        with log.open("a", encoding="utf-8", errors="replace") as handle:
            handle.write("\n" + "\n".join(permission_blocks(records)) + "\n")
    return records


def tail(path: Path, lines: int = TAIL_LINES) -> str:
    if not path.is_file():
        return ""
    with path.open(encoding="utf-8", errors="replace") as handle:
        return "".join(deque(handle, maxlen=lines))


def merge_command(branch: str) -> str:
    script = integrate_wave.OWNER_SCRIPT.replace("/", "\\")
    return f"powershell -ExecutionPolicy Bypass -File {script} -Branch {branch} -NoPush"


def merged_into_main(root: Path, branch: str) -> bool:
    """Интеграционная ветка — предок `main`: координатор её слил (H-136)."""
    return _git(root, "merge-base", "--is-ancestor", branch, "main").returncode == 0


def merge_line(root: Path, branch: str) -> str:
    """Строка о слиянии в конце цикла: слита — отправка за владельцем; не слита
    (п. 4 карточки H-136: скрипт остановился) — команда слияния владельцу."""
    if not branch_exists(root, branch):
        return f"{branch}: {NO_BRANCH}"
    if merged_into_main(root, branch):
        return f"{branch}: {MERGED_BY_COORDINATOR}"
    return f"{branch}: {NOT_MERGED}: {merge_command(branch)}"


def _task_lines(item: waves.WaveState) -> list[str]:
    lines: list[str] = []
    for task, state in item.states:
        if state.state == waves.DONE:
            continue
        note = f" (ветка {', '.join(state.branches)})" if state.branches else ""
        lines.append(f"* {task} — {state.state}{note}")
    return lines


def _free_report_path(root: Path, today: str) -> Path:
    outbox = root / OUTBOX
    outbox.mkdir(parents=True, exist_ok=True)
    path = outbox / f"{today}-waves-stopped.md"
    counter = 2
    while path.exists():
        path = outbox / f"{today}-waves-stopped-{counter}.md"
        counter += 1
    return path


def write_stopped_report(
    root: Path,
    today: str,
    item: waves.WaveState,
    attempts: int,
    backlog: str,
    branch: str,
    log: Path | None,
    timed_out: str | None = None,
    asks: list[AskRecord] | None = None,
    reason: str = ATTEMPTS_EXHAUSTED,
) -> Path:
    number = item.wave.number
    lines = [
        f"# Цикл волн остановлен: волна {number}, {reason} ({attempts})",
        "",
        f"**Дата:** {today}",
        f"**Бэклог:** `{backlog}`",
        f"**Интеграционная ветка:** `{branch}`"
        + ("" if branch_exists(root, branch) else " (ещё не создана)"),
        *([f"**Последняя попытка:** {timed_out}."] if timed_out else []),
        "",
        f"## Не сданы после {attempts} "
        + ("смен подряд" if reason == SUCCESSIONS_EXHAUSTED else "попыток"),
        "",
        *_task_lines(item),
        "",
        "## Хвост вывода последней сессии",
        "",
    ]
    if log is not None:
        lines.extend(
            [f"Журнал: `{log.relative_to(root).as_posix()}`", "", "```", tail(log).rstrip(), "```"]
        )
    else:
        lines.append("сессия не запускалась")
    if asks:
        lines.extend(["", *permission_blocks(asks)])
    lines.extend(
        [
            "",
            "## Что дальше",
            "",
            "* Прочитать журнал и отчёты сессий в `.claude/outbox/`: что именно не сошлось.",
            f"* Доделать волну {number} руками или скиллом `/wave {number} {backlog}` в "
            "обычной сессии; затем снова `tools/run_waves.ps1` — цикл продолжит со "
            "следующей несданной волны.",
            "* Решения владельца, которых ждёт агент, — в записях `docs/handoff/` волны.",
            "",
        ]
    )
    path = _free_report_path(root, today)
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return path


def run(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    if NESTED_SESSION_VAR in os.environ:
        raise LoopError(
            f"{NESTED_SESSION} ({NESTED_SESSION_VAR} в окружении): запускайте из консоли "
            "владельца — два живых агента в одном дереве без доски"
        )
    command = session_command(args.session_command)
    name = milestone(root, args.backlog, args.milestone)
    branch = f"m/{name}-waves"
    today = date.today().isoformat()
    log_dir = root / args.log_dir
    stop_flag = log_dir / STOP_FLAG

    print(
        f"цикл волн: бэклог {args.backlog}, веха {name}, ветка {branch}, "
        f"предел попыток {args.max_attempts}, журнал {args.log_dir}/"
    )
    if "INTERIOR_DATA_DIR" not in os.environ:
        print(
            "предупреждение: INTERIOR_DATA_DIR не задана — шлюзы plan-01 в сессиях "
            "будут пропущены молча (F-063)"
        )

    attempts: dict[int, int] = {}
    successions: dict[int, int] = {}
    handoffs: dict[int, str] = {}
    last_log: Path | None = None
    last_timeout: str | None = None
    last_asks: list[AskRecord] = []
    while True:
        item = next_wave(root, args.backlog, state_ref(root, branch))
        if item is None:
            print(f"{NO_WAVES_LEFT}: все задачи с номерами сданы в {branch}")
            print(merge_line(root, branch))
            return EXIT_OK
        number = item.wave.number
        if args.from_wave is not None and number < args.from_wave:
            raise LoopError(
                f"волна {number} раньше --from {args.from_wave} и не сдана — "
                "цикл волну не пропускает"
            )
        if args.to_wave is not None and number > args.to_wave:
            print(f"волна {number} за пределом --to {args.to_wave}: окно пройдено")
            print(merge_line(root, branch))
            return EXIT_OK
        attempt = attempts.get(number, 0) + 1
        if attempt > args.max_attempts:
            report = write_stopped_report(
                root,
                today,
                item,
                args.max_attempts,
                args.backlog,
                branch,
                last_log,
                last_timeout,
                last_asks,
            )
            print(f"волна {number}: {ATTEMPTS_EXHAUSTED} ({args.max_attempts}), отчёт {report}")
            return EXIT_ATTEMPTS
        if stop_flag.exists():
            print(
                f"{STOPPED_BY_FLAG} {stop_flag}: волна {number} не запускалась; "
                "удалите файл, чтобы продолжить"
            )
            return EXIT_OK
        chain = successions.get(number, 0)
        suffix = f"-succession-{chain}" if chain else ""
        log = log_dir / f"{today}-wave-{number}-attempt-{attempt}{suffix}.log"
        code, last_timeout = run_session(
            command,
            wave_prompt(number, args.backlog, handoffs.get(number)),
            root,
            log,
            args.session_timeout,
            attempt,
            wave=number,
        )
        last_log = log
        last_asks = trace_asks(log)
        handoff, rejected = take_marker(root, number, code, log)
        after = next_wave(root, args.backlog, state_ref(root, branch))
        delivered = after is None or after.wave.number != number
        if handoff is not None and not delivered and last_timeout is None:
            # Смена, а не провал (ADR-0056, Г): попытка не засчитывается.
            successions[number] = chain + 1
            handoffs[number] = handoff
            print(
                f"волна {number}, попытка {attempt}: {SUCCESSION} {chain + 1} из "
                f"{succession.MAX_CHAIN}, передача {handoff}, журнал {log.name}"
            )
            if chain + 1 > succession.MAX_CHAIN:
                report = write_stopped_report(
                    root,
                    today,
                    after if after is not None else item,
                    chain + 1,
                    args.backlog,
                    branch,
                    last_log,
                    None,
                    last_asks,
                    reason=SUCCESSIONS_EXHAUSTED,
                )
                print(
                    f"волна {number}: {SUCCESSIONS_EXHAUSTED} ({succession.MAX_CHAIN}), "
                    f"отчёт {report}"
                )
                return EXIT_ATTEMPTS
            continue
        successions.pop(number, None)
        handoffs.pop(number, None)
        if rejected:
            print(f"волна {number}, попытка {attempt}: {rejected}")
            with log.open("a", encoding="utf-8", errors="replace") as handle:
                handle.write(f"\n{rejected}\n")
        attempts[number] = attempt
        # Сдана ли волна, решает git; остановленная по пределу сессия — попытка
        # неудачная по определению, даже если код выхода нулевой.
        verdict = (
            WAVE_NOT_DELIVERED
            if after is not None and after.wave.number == number
            else WAVE_DELIVERED
        )
        ending = last_timeout or f"сессия завершилась кодом {code}"
        asks_note = permission_note(last_asks)
        print(
            f"волна {number}, попытка {attempt} из {args.max_attempts}: {ending}, "
            f"журнал {log.name}{asks_note}; волна {number}: {verdict}"
        )


RETIRED = (
    "с 17.12.2026 не используется: работа идёт по PRD (`prd/`, `python tools/prd.py`; "
    "решение владельца, H-174, H-207)"
)
"""Отказ точки входа 2.0 (H-207 п. 3): модуль остаётся для чтения архивов до M-HarnessRepo."""


def main(argv: list[str]) -> int:
    del argv  # подпись 2.0 сохранена для вызывающих
    print(RETIRED, file=sys.stderr)
    return 1


def main_2_0(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        description="Цикл волн без присутствия: новая сессия на волну, продвижение по git."
    )
    parser.add_argument("--backlog", default=waves.DEFAULT_BACKLOG, help="путь к бэклогу от корня")
    parser.add_argument(
        "--max-attempts",
        type=int,
        default=DEFAULT_MAX_ATTEMPTS,
        help=f"сессий на одну волну до остановки (по умолчанию {DEFAULT_MAX_ATTEMPTS})",
    )
    parser.add_argument(
        "--from", dest="from_wave", type=int, default=None, help="первая волна окна"
    )
    parser.add_argument("--to", dest="to_wave", type=int, default=None, help="последняя волна окна")
    parser.add_argument("--milestone", default=None, help="имя вехи (по умолчанию — из бэклога)")
    parser.add_argument("--root", default=str(ROOT), help="корень дерева")
    parser.add_argument("--log-dir", default=LOG_DIR, help=f"каталог журналов от корня ({LOG_DIR})")
    parser.add_argument(
        "--session-command",
        default=DEFAULT_SESSION_COMMAND,
        help=f"команда сессии, к ней добавляется промпт (по умолчанию «{DEFAULT_SESSION_COMMAND}»)",
    )
    parser.add_argument(
        "--session-timeout",
        type=float,
        default=SESSION_TIMEOUT_HOURS,
        help=f"предел на сессию в часах (по умолчанию {SESSION_TIMEOUT_HOURS:g})",
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return EXIT_REFUSED if exc.code else EXIT_OK
    if args.max_attempts < 1:
        sys.stderr.write("run_waves: --max-attempts не меньше 1\n")
        return EXIT_REFUSED
    try:
        return run(args)
    except LoopError as exc:
        sys.stderr.write(f"run_waves: {exc}\n")
        return EXIT_REFUSED


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
