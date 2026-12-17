"""Смена координатора на пороге запрета контекста (H-121, ADR-0056).

Эпизод: смену координатора делал владелец руками по записке передачи, а
автосжатие посреди волны теряло её состав и брифы (H-116, F-209). Решение
владельца 3.12.2026 (Р3): на пороге запрета — сразу передача и новый
координатор; способ — его ответ 5.12.2026 на Q-001, «А+Г»:

* **А, интерактивная сессия** — преемник стартует в новом окне Windows Terminal
  с интерактивной `claude` и первым сообщением «прочитай передачу»; нет `wt` —
  отдельная консоль (`CREATE_NEW_CONSOLE`, аналог `Start-Process`);
* **Г, цикл `tools/run_waves.py`** — сессия пишет передачу и маркер смены
  `<доска>/succession/<волна>.json` и выходит, новую сессию той же волны
  запускает цикл (не больше `MAX_CHAIN` смен подряд).

Модуль — общий для трёх потребителей: хук бюджета
(`tools/hooks/context_budget_hook.py`: защёлка, отказ сменённому), цикл волн
(маркер, проверка передачи) и эта команда:

    python tools/succession.py launch --handoff <путь> --session <id> [--permission-mode M]
    python tools/succession.py latest     # последняя непринятая передача
    python tools/succession.py accept --handoff <путь> [--session <id>]

`launch` (ADR-0056, п. 3): 1) проверяет передачу — разделы `REQUIRED_SECTIONS`
непусты; 2) дописывает механический снимок (`tasks.py state`, сессии доски,
открытые `Q-NNN`, worktree) и строку о согласиях, укладываясь в потолок
записи (`check_handoff.MAX_RECORD_BYTES`); 3) в цикле (переменная `LOOP_ENV`
в окружении) — пишет маркер и велит сессии завершиться, больше ничего;
4) иначе проверяет CLI (`<claude> --version`, F-212), предел цепочки, запускает
преемника с заранее выбранным `--session-id` и ждёт его в `claude agents
--json` до `WAIT_SECONDS` (не появился — «запущен, не подтверждён», доска
сверяется, H-138); 5) пишет связь `succeeded_by`/`succeeds` в состояние
смены и в файлы сессий доски; 6) печатает строку для владельца.

Путь к CLI — `--claude` или переменная `CLI_ENV`; без них — `claude` из `PATH`,
а не запускается он (F-212) — CLI расширения VS Code. Ключа настроек под путь
нет: `.harness/config.toml` и его схема вне файлов H-121 (ADR-0056,
«Последствия», — следующей карточкой; допущение Q-491).

`--autocompact` преемнику не передаётся: ADR предлагал запускать с окном из
`[context.windows]`, но владелец 5.12.2026 сам задал `autoCompactWindow` у
`claude-opus-5-5` числом 250 000 — флаг перебил бы его настройку. Точку смены у
opus даёт событие `PreCompact` (п. 1 ADR), а не доля окна (допущение Q-490).

Только stdlib: модуль импортирует хук, запускаемый системным python.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any, Final

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

HANDOFF_DIR: Final = "var/succession"
"""Каталог передачи смены: не в git (ADR-0056, п. 4 — у смены координатора нет
своего коммита). Не `.claude/outbox/`, как в ADR: живая проба H-121 (F-221) —
Claude Code 2.1.336 отклоняет запись инструментом `Write` в `.claude/` как в
чувствительный каталог даже в режиме `acceptEdits`, и сессия цикла `claude -p`
передачу туда записать не может. `var/` уже вне git (журналы `run_waves.py`);
допущение Q-489."""

DEFAULT_BOARD: Final = ".claude/board"
"""Каталог доски, если настройки не читаются: умолчание `[board] dir`."""

SUCCESSION_DIR: Final = "succession"
SESSIONS_DIR: Final = "sessions"

LOOP_ENV: Final = "HARNESS_SUCCESSION_WAVE"
"""Номер волны сессии цикла: его ставит `run_waves.py` в окружение `claude -p`,
оттуда он доходит до хуков и до `Bash`. Есть — смена способом Г (маркер)."""

CLI_ENV: Final = "HARNESS_CLAUDE_CLI"
"""Путь к CLI `claude`, если в `PATH` его нет (F-212: пакет npm без исполняемого)."""

MAX_CHAIN: Final = 3
"""Смен подряд без сообщения владельца — и в окне, и в цикле на одну волну.

Основание — решение владельца 5.12.2026 (Q-001, ответ «А+Г»: «не больше 3 смен
подряд»). Защита от петли: преемник, который сразу упирается в тот же порог
(передача сама больше половины окна), иначе плодил бы окна без конца."""

WAIT_SECONDS: Final = 60
"""Сколько ждать преемника в `claude agents --json` (ADR-0056, п. 3, шаг 4).
Окно `wt` возвращается за 81 мс (П4б), а сессия регистрируется после загрузки
CLI и хуков — секунды; минута с запасом на холодный старт под `verify`."""

DEFAULT_PERMISSION_MODE: Final = "auto"
"""Режим разрешений преемника, если `--permission-mode` не задан (H-138).

Основание — решение владельца 6.12.2026: всё, что координатор запускает, —
в режиме `auto` (H-127). Эпизод de59fe42: преемник без флага поднялся в режиме
по умолчанию дольше `WAIT_SECONDS`, и смену объявили несостоявшейся. Режим
предшественника из защёлки не наследуется: он мог быть именно умолчанием."""

PARENT_DIR: Final = ".."
"""Родитель корня — рабочий каталог запущенной сессии (H-127): worktree задач и
вех лежат рядом с деревом (`../<дерево>-wt-*`). Путь относительный: окно `wt`
открывается с `-d <корень>`, консоль — с `cwd=<корень>`, и личного абсолютного
пути в git нет (переносимость, веха M-HarnessRepo)."""

POLL_SECONDS: Final = 2.0
SNAPSHOT_TIMEOUT: Final = 120
"""Предел на одну команду снимка: `tasks.py state` читает git всех веток."""

REQUIRED_SECTIONS: Final = (
    "Состав волны",
    "Брифы в работе",
    "Ожидает владельца",
    "Согласия",
    "С чего начать",
)
"""Обязательные разделы передачи (ADR-0056, п. 4)."""

SNAPSHOT_HEADER: Final = "Снимок состояния (механический)"
CONSENT_LINE: Final = (
    "Согласия владельца, данные предшественнику (слияние в main, траты, push, "
    "исключения из правил), преемнику не переходят — их спрашивают заново "
    "(CLAUDE.md, «Git»)."
)
SUCCESSOR_PREFIX: Final = "Ты — преемник координатора"
"""Начало первого сообщения преемника: по нему хук отличает его от сообщения
владельца — сообщение владельца сбрасывает счётчик цепочки, это — нет."""

ACCEPTED_MARK: Final = "**Принята:**"
READ_TOOLS: Final = ("Read", "Grep", "Glob", "LS", "NotebookRead", "TodoWrite")
"""Что разрешено сменённой сессии: чтение (ADR-0056, п. 6) и свой список дел."""

REASON_BUDGET: Final = "budget"
REASON_PRECOMPACT: Final = "precompact"
REASON_COMPACTED: Final = "compacted"
REASON_TEXT: Final = {
    REASON_BUDGET: "расход пересёк порог запрета (50 % окна модели)",
    REASON_PRECOMPACT: "пришло автосжатие (PreCompact, trigger auto) — отклонено",
    REASON_COMPACTED: "контекст уже сжат — состав волны мог потеряться, передача по снимку",
}

EXIT_OK: Final = 0
EXIT_FAILED: Final = 1
EXIT_REFUSED: Final = 2
EXIT_CHAIN: Final = 3
EXIT_UNCONFIRMED: Final = EXIT_OK
"""Преемник запущен, но в `claude agents --json` за `WAIT_SECONDS` не появился
(H-138): не ошибка — окно открыто, сессия может ещё подниматься."""


class SuccessionError(Exception):
    """Смена не может состояться: причина — строкой для координатора и владельца."""


# --- пути и состояние ------------------------------------------------------------------


def board_dir(root: Path) -> Path:
    """Каталог доски дерева по настройкам; настроек нет — умолчание `DEFAULT_BOARD`."""
    try:
        import harness_config

        config = harness_config.load(root)
        return config.resolve(config.board.dir)
    except Exception:  # noqa: BLE001 — сломанные настройки не отменяют смену
        return root / DEFAULT_BOARD


def handoff_name(today: date, session_id: str) -> str:
    """Путь передачи от корня: `var/succession/<дата>-succession-<8 знаков id>.md`."""
    return f"{HANDOFF_DIR}/{today.isoformat()}-succession-{session_id[:8]}.md"


def _safe(session_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", session_id)


def state_path(board: Path, session_id: str) -> Path:
    return board / SUCCESSION_DIR / SESSIONS_DIR / f"{_safe(session_id)}.json"


def read_json_text(raw: str) -> dict[str, Any] | None:
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return None
    return read_json_text(raw)


def _write_json(path: Path, record: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Атомарно: хук и команда пишут одно состояние из разных процессов.
    tmp = path.with_suffix(f".{time.time_ns() % 1_000_000}.tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8", newline="\n")
    tmp.replace(path)


def load_state(board: Path, session_id: str) -> dict[str, Any]:
    """Состояние смены сессии: защёлка, связь, цепочка; нет или битое — пустое."""
    data = _read_json(state_path(board, session_id))
    if data is None or data.get("session_id") != session_id:
        return {"session_id": session_id}
    return data


def save_state(board: Path, record: Mapping[str, Any]) -> None:
    _write_json(state_path(board, str(record["session_id"])), record)


def set_latch(
    board: Path,
    session_id: str,
    reason: str,
    *,
    permission_mode: str | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    """Поставить защёлку смены. Повторная защёлка причину не меняет — первая
    причина и время остаются, режим разрешений обновляется последним."""
    record = load_state(board, session_id)
    changed = False
    if not isinstance(record.get("latch"), dict):
        record["latch"] = {"reason": reason, "at": now if now is not None else time.time()}
        changed = True
    if permission_mode and record.get("permission_mode") != permission_mode:
        record["permission_mode"] = permission_mode
        changed = True
    if changed:
        save_state(board, record)
    return record


def reset_chain(board: Path, session_id: str) -> None:
    """Сообщение владельца обнуляет счётчик смен подряд (ADR-0056, п. 6)."""
    record = load_state(board, session_id)
    if record.get("chain"):
        record["chain"] = 0
        save_state(board, record)


def marker_path(board: Path, wave: int | str) -> Path:
    """Маркер смены сессии цикла: `<доска>/succession/<волна>.json` (ADR-0056, Г)."""
    return board / SUCCESSION_DIR / f"{wave}.json"


def read_marker(board: Path, wave: int | str) -> dict[str, Any] | None:
    return _read_json(marker_path(board, wave))


def loop_wave(env: Mapping[str, str] | None = None) -> str | None:
    value = (env if env is not None else os.environ).get(LOOP_ENV, "").strip()
    return value or None


# --- передача ---------------------------------------------------------------------------


def _sections(text: str) -> dict[str, str]:
    import check_handoff

    return check_handoff.sections(text)


def max_bytes() -> int:
    import check_handoff

    return int(check_handoff.MAX_RECORD_BYTES)


def check_handoff_text(text: str) -> list[str]:
    """Чего не хватает передаче: нет раздела или он пуст (ADR-0056, п. 4)."""
    found = _sections(text)
    problems = []
    for name in REQUIRED_SECTIONS:
        body = found.get(name)
        if body is None:
            problems.append(f"нет раздела «## {name}»")
        elif not body.strip():
            problems.append(f"раздел «## {name}» пуст")
    return problems


def check_handoff_file(path: Path) -> list[str]:
    if not path.is_file():
        return [f"файла передачи нет: {path}"]
    return check_handoff_text(path.read_text(encoding="utf-8", errors="replace"))


Runner = Callable[[Sequence[str], Path], tuple[int, str]]

SNAPSHOT_COMMANDS: Final = (
    ("состояние дерева", ("tasks.py", "state")),
    ("сессии доски", ("tools/board.py", "status")),
    ("открытые записи реестра", ("tools/decisions.py", "list")),
)
"""Команды снимка (ADR-0056, п. 3, шаг 2) — python-скрипты от корня; плюс
`git worktree list`."""


def _run(command: Sequence[str], root: Path) -> tuple[int, str]:
    try:
        result = subprocess.run(
            list(command),
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=SNAPSHOT_TIMEOUT,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return -1, f"{type(error).__name__}: {error}"
    return result.returncode, (result.stdout + result.stderr).strip()


def snapshot_parts(root: Path, run: Runner = _run) -> list[tuple[str, str, str]]:
    """Части снимка: (заголовок, команда, вывод или причина, почему его нет)."""
    commands: list[tuple[str, list[str]]] = [
        (title, [sys.executable, *args]) for title, args in SNAPSHOT_COMMANDS
    ]
    commands.append(("worktree и ветки", ["git", "worktree", "list"]))
    parts = []
    for title, command in commands:
        shown = " ".join(["python", *command[1:]] if command[0] == sys.executable else command)
        code, output = run(command, root)
        if code != 0:
            output = f"не снят: код {code}" + (f" — {output[-400:]}" if output else "")
        parts.append((title, shown, output or "(пусто)"))
    return parts


def render_snapshot(parts: Sequence[tuple[str, str, str]], *, full: bool) -> str:
    lines = [f"## {SNAPSHOT_HEADER}", "", CONSENT_LINE, ""]
    for title, command, output in parts:
        lines.append(f"### {title} — `{command}`")
        lines.append("")
        if full:
            lines.extend(["```", output, "```", ""])
        else:
            lines.extend(["не вошло в потолок записи — выполните команду сами", ""])
    return "\n".join(lines)


def compose(text: str, parts: Sequence[tuple[str, str, str]], ceiling: int) -> str:
    """Передача со снимком; не влезает в потолок — снимок сокращается до команд."""
    head = text.rstrip() + "\n\n"
    full = head + render_snapshot(parts, full=True) + "\n"
    if len(full.encode("utf-8")) <= ceiling:
        return full
    return head + render_snapshot(parts, full=False) + "\n"


def successor_message(handoff: str, predecessor: str) -> str:
    """Первое сообщение преемника: путь передачи и несогласия — явно.

    Без `;`: Windows Terminal режет по нему командную строку на вкладки."""
    return (
        f"{SUCCESSOR_PREFIX} {predecessor[:8]}. Прочитай передачу {handoff} и продолжи "
        f"волну с раздела «С чего начать», затем отметь её принятой: python "
        f"tools/succession.py accept --handoff {handoff}. Согласия, данные "
        f"предшественнику (слияние, траты, push), тебе не переходят — спроси владельца заново."
    )


def latest(root: Path) -> Path | None:
    """Последняя передача смены без отметки «принята»."""
    folder = root / HANDOFF_DIR
    if not folder.is_dir():
        return None
    for path in sorted(folder.glob("*-succession-*.md"), reverse=True):
        if ACCEPTED_MARK not in path.read_text(encoding="utf-8", errors="replace"):
            return path
    return None


def accept(path: Path, session_id: str | None, now: datetime | None = None) -> None:
    moment = (now or datetime.now()).isoformat(timespec="seconds")
    who = f" сессией {session_id[:8]}" if session_id else ""
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(f"\n{ACCEPTED_MARK} {moment}{who}\n")


# --- запуск преемника -------------------------------------------------------------------


def extension_clis(home: Path | None = None) -> list[str]:
    """CLI внутри расширения VS Code, новейшая версия первой (F-212: `claude` из
    `PATH` у владельца не запускается, а CLI расширения — да, ADR-0056)."""
    base = (home or Path.home()) / ".vscode" / "extensions"
    found = sorted(
        base.glob("anthropic.claude-code-*/resources/native-binary/claude*"),
        key=lambda path: [int(part) for part in re.findall(r"\d+", path.parts[-4])],
        reverse=True,
    )
    return [str(path) for path in found if path.stem == "claude"]


def _version_problem(candidate: str) -> str | None:
    resolved = shutil.which(candidate) or (candidate if Path(candidate).is_file() else None)
    if resolved is None:
        return f"{candidate}: не найден"
    try:
        result = subprocess.run(
            [resolved, "--version"], capture_output=True, text=True, timeout=60, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return f"{resolved} --version не запускается: {error}"
    if result.returncode != 0:
        tail = (result.stderr or result.stdout).strip()[-200:]
        return f"{resolved} --version — код {result.returncode}: {tail}"
    return None


def find_cli(
    explicit: str | None, env: Mapping[str, str] | None = None, home: Path | None = None
) -> str:
    """CLI `claude`: аргумент или `CLI_ENV` — только он; иначе `claude` из `PATH`,
    затем CLI расширения VS Code. Годен тот, чей `--version` выходит с кодом 0
    (F-212); не годен ни один — отказ со всеми причинами."""
    source = env if env is not None else os.environ
    chosen = explicit or source.get(CLI_ENV)
    candidates = [chosen] if chosen else ["claude", *extension_clis(home)]
    problems = []
    for candidate in candidates:
        problem = _version_problem(candidate)
        if problem is None:
            return shutil.which(candidate) or candidate
        problems.append(problem)
    raise SuccessionError(
        "CLI claude не запускается (F-212): " + "; ".join(problems) + f" — задайте --claude "
        f"или {CLI_ENV}"
    )


def launch_command(
    claude: str,
    root: Path,
    *,
    name: str,
    session_id: str,
    permission_mode: str | None,
    message: str,
    wt: str | None,
    extra: Sequence[str] = (),
) -> list[str]:
    """Команда запуска преемника: окно `wt` (способ А) или голая `claude` для
    отдельной консоли. Режим разрешений — заданный, иначе `auto` (H-138; в ADR-0056
    «как у предшественника» — до решения владельца 6.12.2026); флагов в обход
    предохранителей нет (ADR-0056, п. 6). `--add-dir ..` — родитель корня
    рабочим каталогом: worktree задач и вех лежат рядом с деревом (H-127); стоит
    сразу за CLI, потому что опция берёт несколько каталогов и проглотила бы
    сообщение. `extra` — опции до сообщения (бриф координатора, H-127)."""
    session = [claude, "--add-dir", PARENT_DIR, "-n", name, "--session-id", session_id]
    if permission_mode:
        session += ["--permission-mode", permission_mode]
    session += [*extra, message]
    if wt is None:
        return session
    return [wt, "-w", "new", "--title", name, "-d", str(root), *session]


def agents(claude: str) -> list[dict[str, Any]]:
    """Активные сессии из `claude agents --json`; не читается — пустой список."""
    try:
        result = subprocess.run(
            [claude, "agents", "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
        data = json.loads(result.stdout or "[]")
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return []
    if isinstance(data, dict):
        data = data.get("agents") or data.get("sessions") or []
    return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []


def wait_for(
    claude: str,
    session_id: str,
    seconds: float,
    poll: Callable[[str], list[dict[str, Any]]] = agents,
) -> dict[str, Any] | None:
    deadline = time.monotonic() + seconds
    while True:
        for item in poll(claude):
            if item.get("sessionId") == session_id or item.get("session_id") == session_id:
                return item
        if time.monotonic() >= deadline:
            return None
        time.sleep(POLL_SECONDS)


def _spawn(command: list[str], root: Path) -> int:
    flags = 0
    if os.name == "nt" and Path(command[0]).stem.lower() != "wt":
        flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    process = subprocess.Popen(command, cwd=root, creationflags=flags)
    return process.pid


def _board_link(root: Path, board: Path, session_id: str, key: str, value: Any) -> None:
    """Связь в файле сессии доски (H-117): `succeeded_by` или `succeeds`."""
    try:
        import board as board_module

        desk = board_module.Board(base=board, root=root)
        record = desk._load(session_id)
        record[key] = value
        desk._write_session(session_id, record)
    except Exception as error:  # noqa: BLE001 — доска вторична, связь есть в состоянии смены
        print(f"succession: связь в файле доски не записана — {error!r}", file=sys.stderr)


def link(
    root: Path,
    board: Path,
    predecessor: str,
    successor: Mapping[str, Any],
    *,
    chain: int,
) -> None:
    """Связь «сменён» / «преемник» — в состоянии смены и в файлах сессий доски."""
    record = load_state(board, predecessor)
    record["succeeded_by"] = dict(successor)
    save_state(board, record)
    new_id = str(successor["session_id"])
    child = load_state(board, new_id)
    child["succeeds"] = predecessor
    child["chain"] = chain
    save_state(board, child)
    _board_link(root, board, predecessor, "succeeded_by", dict(successor))
    _board_link(root, board, new_id, "succeeds", predecessor)


def board_session(board: Path, session_id: str) -> dict[str, Any] | None:
    """Запись сессии на доске (`<доска>/sessions/<id>.json`, её пишет хук доски
    преемника при старте); нет — `None`. Читается напрямую: модуль доски тянет
    git-сканы, а хуку бюджета нужен один файл."""
    data = _read_json(board / SESSIONS_DIR / f"{_safe(session_id)}.json")
    if data is None or data.get("session_id") != session_id:
        return None
    return data


def board_newcomers(board: Path, since: float, exclude: Sequence[str]) -> list[str]:
    """Незакрытые сессии доски, начатые после `since`, кроме `exclude`: преемник
    мог подняться под другим id (например, сессию открыл владелец руками)."""
    folder = board / SESSIONS_DIR
    if not folder.is_dir():
        return []
    found = []
    for path in sorted(folder.glob("*.json")):
        data = _read_json(path)
        if data is None:
            continue
        session = str(data.get("session_id", ""))
        started = data.get("started")
        if (
            session
            and session not in exclude
            and isinstance(started, int | float)
            and started >= since
            and not data.get("closed")
        ):
            found.append(session)
    return found


def board_view(board: Path, pending: Mapping[str, Any], exclude: Sequence[str] = ()) -> str:
    """Что видно на доске о запущенном преемнике — строкой."""
    new_id = str(pending.get("session_id", ""))
    if board_session(board, new_id) is not None:
        return f"на доске сессия {new_id[:8]} есть"
    since = pending.get("at")
    others = (
        board_newcomers(board, float(since), [new_id, *exclude])
        if isinstance(since, int | float)
        else []
    )
    if others:
        names = ", ".join(session[:8] for session in others)
        return f"на доске сессии {new_id[:8]} нет, после запуска появились: {names}"
    return f"на доске сессии {new_id[:8]} нет"


def pending_text(board: Path, pending: Mapping[str, Any], exclude: Sequence[str] = ()) -> str:
    """Запущенный, не подтверждённый преемник: окно, процесс, режим, доска."""
    mode = pending.get("permission_mode")
    mode_part = f", режим {mode}" if mode else ""
    return (
        f"окно «{pending.get('name')}», процесс запуска {pending.get('pid')}{mode_part}; "
        f"{board_view(board, pending, exclude)}"
    )


def unconfirmed_text(
    board: Path, pending: Mapping[str, Any], *, root: Path, relative: str, waited: float
) -> str:
    """Строка «запущен, не подтверждён» (H-138); совет про доверие папки — только
    если и доска преемника не видит."""
    line = (
        f"преемник запущен, не подтверждён: {pending_text(board, pending)}; в `claude agents "
        f"--json` за {waited:g} с не появился — сессия может ещё подниматься. Смену повторно "
        f"не запускать (второе окно) — проверить окно «{pending.get('name')}»."
    )
    if board_session(board, str(pending.get("session_id", ""))) is None:
        return line + (
            f" Доска его тоже не видит: папка {root} должна быть доверенной (ADR-0056, "
            f"строка 8); окна нет — владельцу открыть сессию и велеть прочитать {relative}."
        )
    return line + f" Передача {relative}."


def prepare_handoff(root: Path, handoff: Path, run: Runner = _run) -> str:
    """Проверить передачу и дописать снимок; вернуть путь от корня."""
    problems = check_handoff_file(handoff)
    if problems:
        raise SuccessionError("передача не готова: " + "; ".join(problems))
    text = handoff.read_text(encoding="utf-8")
    if SNAPSHOT_HEADER not in text:
        handoff.write_text(
            compose(text, snapshot_parts(root, run), max_bytes()), encoding="utf-8", newline="\n"
        )
    try:
        return handoff.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return handoff.as_posix()


def launch(
    root: Path,
    handoff: Path,
    session_id: str,
    *,
    permission_mode: str | None = None,
    claude: str | None = None,
    env: Mapping[str, str] | None = None,
    run: Runner = _run,
    spawn: Callable[[list[str], Path], int] = _spawn,
    poll: Callable[[str], list[dict[str, Any]]] = agents,
    wait_seconds: float = WAIT_SECONDS,
    force: bool = False,
) -> tuple[int, str]:
    """Смена: код выхода и строка для координатора и владельца."""
    board = board_dir(root)
    relative = prepare_handoff(root, handoff, run)
    state = load_state(board, session_id)
    wave = loop_wave(env)
    if wave is not None:
        marker = {
            "reason": (state.get("latch") or {}).get("reason", REASON_BUDGET),
            "handoff": relative,
            "session_id": session_id,
            "wave": wave,
            "at": time.time(),
        }
        _write_json(marker_path(board, wave), marker)
        state["succeeded_by"] = {"loop": wave, "handoff": relative}
        save_state(board, state)
        return EXIT_OK, (
            f"смена в цикле: передача {relative}, маркер "
            f"{marker_path(board, wave).relative_to(root).as_posix()}. Завершите сессию "
            f"сейчас — цикл run_waves.py запустит новую сессию волны {wave} с этой передачей."
        )
    chain = int(state.get("chain") or 0)
    if chain >= MAX_CHAIN:
        return EXIT_CHAIN, (
            f"предел смен подряд ({MAX_CHAIN}, решение владельца 5.12.2026, Q-001) достигнут: "
            f"передача {relative} записана, преемник не запущен. Владельцу: откройте сессию "
            f"сами и велите прочитать {relative}."
        )
    pending = state.get("pending")
    if isinstance(pending, Mapping) and not force:
        # Живая проба H-121: не дождавшись преемника, сессия повторила команду и
        # открыла второе окно. Повтор — только словом владельца (`--force`).
        return EXIT_FAILED, (
            f"преемник уже запускался: {pending_text(board, pending)}, в `claude agents "
            f"--json` не подтверждён. Второе окно не открываю: проверить окно (диалог "
            f"доверия папки) или — словом владельца — повторить с --force. Передача "
            f"{relative} готова."
        )
    cli = find_cli(claude, env)
    new_id = str(uuid.uuid4())
    name = f"coord-{new_id[:8]}"
    mode = permission_mode or DEFAULT_PERMISSION_MODE
    message = successor_message(relative, session_id)
    command = launch_command(
        cli,
        root,
        name=name,
        session_id=new_id,
        permission_mode=mode,
        message=message,
        wt=shutil.which("wt"),
    )
    started = time.time()
    pid = spawn(command, root)
    state["pending"] = {
        "name": name,
        "session_id": new_id,
        "pid": pid,
        "at": started,
        "permission_mode": mode,
    }
    save_state(board, state)
    seen = wait_for(cli, new_id, wait_seconds, poll)
    if seen is None:
        # H-138: сессия могла подниматься дольше ожидания (эпизод de59fe42) —
        # это не провал. Защёлка остаётся, а `pending` снимает требование
        # Stop-хука и закрывает повторный запуск.
        state["pending"] = {
            **state["pending"],
            "unconfirmed": True,
            "board": board_session(board, new_id) is not None,
        }
        save_state(board, state)
        return EXIT_UNCONFIRMED, unconfirmed_text(
            board, state["pending"], root=root, relative=relative, waited=wait_seconds
        )
    successor = {
        "name": name,
        "title": name,
        "session_id": new_id,
        "pid": seen.get("pid", pid),
        "permission_mode": mode,
        "handoff": relative,
        "at": time.time(),
    }
    state.pop("pending", None)
    save_state(board, state)
    link(root, board, session_id, successor, chain=chain + 1)
    return EXIT_OK, (
        f"преемник запущен: окно «{name}», сессия {new_id[:8]}, PID {successor['pid']}; "
        f"передача {relative}. Эта сессия сменена — дальше говорите с преемником. "
        f"Согласия, данные этой сессии, преемнику не переходят."
    )


# --- точка входа ------------------------------------------------------------------------


def main(argv: Sequence[str]) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Смена координатора (H-121, ADR-0056).")
    parser.add_argument("--root", default=str(ROOT), help="корень дерева")
    commands = parser.add_subparsers(dest="command", required=True)
    launch_cmd = commands.add_parser("launch", help="проверить передачу и запустить преемника")
    launch_cmd.add_argument("--handoff", required=True)
    launch_cmd.add_argument("--session", required=True, help="id сессии-предшественника")
    launch_cmd.add_argument(
        "--permission-mode",
        default=None,
        help=f"режим разрешений преемника (без флага — {DEFAULT_PERMISSION_MODE}, H-138)",
    )
    launch_cmd.add_argument("--claude", default=None, help=f"путь к CLI (иначе {CLI_ENV}, PATH)")
    launch_cmd.add_argument(
        "--force", action="store_true", help="повторить запуск, если преемник не появился"
    )
    commands.add_parser("latest", help="последняя непринятая передача")
    accept_cmd = commands.add_parser("accept", help="отметить передачу принятой")
    accept_cmd.add_argument("--handoff", required=True)
    accept_cmd.add_argument("--session", default=None)
    args = parser.parse_args(list(argv))
    root = Path(args.root).resolve()
    if args.command == "latest":
        found = latest(root)
        print(found.relative_to(root).as_posix() if found else "непринятых передач нет")
        return EXIT_OK
    handoff = Path(args.handoff)
    handoff = handoff if handoff.is_absolute() else root / handoff
    if args.command == "accept":
        if not handoff.is_file():
            print(f"файла передачи нет: {handoff}", file=sys.stderr)
            return EXIT_REFUSED
        accept(handoff, args.session)
        print(f"передача {args.handoff} принята")
        return EXIT_OK
    try:
        code, line = launch(
            root,
            handoff,
            args.session,
            permission_mode=args.permission_mode,
            claude=args.claude,
            force=args.force,
        )
    except SuccessionError as error:
        print(f"succession: {error}", file=sys.stderr)
        return EXIT_REFUSED
    print(line)
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
