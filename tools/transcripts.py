"""Чтение стенограмм Claude Code: расход контекста, иерархия агентов, модель, последнее действие.

Задача H-105 (веха M-Harness2). Эпизод: координатор 3.12.2026 вёл сессию до
228 тыс. токенов контекста, не видя расхода; автосжатие в стенограммах проекта
срабатывало при 207–365 тыс. Ни хук, ни доска расхода не знали: во входе хуков
полей расхода нет (кроме `SessionStart` при `resume`/`fork`), и единственный
источник — стенограмма сессии.

Модуль — **общий для двух потребителей**, и формат результата рассчитан на обоих:

* `tools/hooks/context_budget.py` (H-110) зовёт `for_hook(payload)` и получает
  `Usage | Unknown` одного хода: расход, его источник и собственную неполноту;
* раздел «Агенты» доски (H-117) зовёт `sessions(project_dir(root))` и получает
  дерево `SessionView` → `AgentNode`: модель, расход, время, последнее действие,
  признак завершения, точка входа.

**Только чтение и только stdlib.** Модуль ничего не пишет на диск и ничего не
кеширует: состояние вычисляется при каждом вызове (как `tools/tree_state.py`,
H-021). Путей и имён Roomtie здесь нет — корень дерева приходит аргументом
(ограничение вехи: ядро харнесса потом уезжает в плагин, `docs/harness2/architecture.md`).

Формат стенограмм — не стабильный интерфейс Claude Code (допущение 3 вехи),
поэтому чтение защитное:

* неизвестная запись пропускается молча — записей в стенограмме полтора десятка
  видов (`api-request`, `attachment`, `ai-title`, `file-history-snapshot`…), и
  появление нового вида не должно ломать чтение;
* битая строка JSON не бросает исключение и не превращается в ноль: она
  считается в `bad_lines` результата (Н3, Н12);
* нет записи с расходом, нет модели, нет стенограммы — `Unknown` с причиной, а
  не нулевой расход и не пустая строка модели.

Где что лежит (сверено на стенограммах проекта 3.12.2026, расширение VS Code
2.1.306…2.1.334; `~/.claude/projects/<имя проекта>/`):

| Что | Где |
| --- | --- |
| главная нить | `<id сессии>.jsonl`, записи с `isSidechain` ложным |
| субагенты | `<id сессии>/subagents/agent-<id>.jsonl` и `agent-<id>.meta.json` |
| расход хода | `message.usage` записи `assistant`: `input_tokens` плюс |
| | `cache_read_input_tokens` плюс `cache_creation_input_tokens` |
| расход после сжатия | `system` с `subtype == "compact_boundary"`: |
| | `compactMetadata.postTokens` |
| модель главной нити | `message.model`; `"<synthetic>"` — служебная, пропускается |
| модель субагента | `model` в `meta.json` (рядом `pickedEffortModel`, `modelNotNamed`) |
| иерархия | `spawnDepth`, `parentAgentId`, `toolUseId` в `meta.json` |
| время | `timestamp` записей (ISO 8601, UTC) |
| последнее действие | последний блок `tool_use` в `message.content` |
| точка входа | `entrypoint`: `claude-vscode` у расширения, `sdk-cli` у `claude -p` |

Точка входа сверена 3.12.2026 по 293 стенограммам всех проектов машины:
`claude-vscode` — 289, `sdk-cli` — 4 (неинтерактивные сессии `claude -p`,
которыми ходит цикл волн `tools/run_waves.py`). Третьего значения не
встречалось; ящику агента (H-123) этим различаются сессия расширения и сессия
цикла. Каталог проекта у таких сессий записан с **прописной** буквой диска
(`C--Users-…`), у расширения — со строчной: отсюда перебор написаний в
`name_candidates`.

Модель агента — **обязательное поле** (решение владельца 3.12.2026, Р4):
`AgentNode.model` либо `Model` с именем и источником, либо `Unknown` с причиной;
пустой строки в этом поле не бывает.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
"""Запас для сортировки по времени: узел без метки времени не роняет сортировку.

Порядок узлов — по началу работы, узлы без времени (стенограмма не нашлась или
не читается) — в конце: они не часть хода работы, а её неполнота.
"""

PROJECTS_PARTS = (".claude", "projects")
"""Каталог стенограмм Claude Code внутри домашнего каталога пользователя."""

NAME_SEPARATORS = (":", "\\", "/")
NAME_REPLACEMENT = "-"
"""Имя каталога проекта — путь корня, где каждый разделитель заменён дефисом:
`c:\\Users\\<владелец>\\projects\\InteriorDesign` → `c--Users-<владелец>-projects-InteriorDesign`
(сверено на девяти каталогах `~/.claude/projects` по полю `cwd` их записей)."""

TAIL_CHUNK_BYTES = 256 * 1024
"""Первый кусок, читаемый с хвоста стенограммы.

Замер 3.12.2026 по 264 стенограммам проекта (главные нити и субагенты, до
14 МБ файл): расстояние от конца файла до начала последней записи ассистента с
`message.usage` — медиана 20 КБ, 95-й процентиль 34 КБ, максимум 54 КБ. Кусок в
256 КиБ перекрывает наблюдённый максимум почти впятеро, и при этом его разбор
дешевле разбора файла целиком на три порядка."""

TAIL_LIMIT_BYTES = 4 * 1024 * 1024
"""Предел прочитанного с хвоста: дальше чтение прекращается и расход — `Unknown`.

Кусок удваивается вчетверо, пока расход не найден (`_scan_tail`); предел нужен,
чтобы стенограмма на десятки мегабайт без единой записи расхода не стоила
полного чтения при каждом вызове хука. 4 МиБ — 75-кратный запас к наблюдённому
максимуму 54 КБ: если расхода нет и в них, дело не в размере куска."""

HEAD_BYTES = 64 * 1024
"""Кусок с начала стенограммы: из него берётся время первой записи (начало
работы агента). Первая запись — приглашение пользователя или системная
подсказка; 64 КиБ хватает на несколько записей любого размера."""

TARGET_CHARS = 60
"""Длина короткой цели последнего действия (карточка H-105: «первые 60 символов
`command`»). Длиннее — обрезается, в конец добавляется многоточие."""

SYNTHETIC_MODEL = "<synthetic>"
"""Значение `message.model` служебных записей (ошибка API, отмена пользователем):
моделью сессии такая запись не считается."""

SOURCE_TURN = "assistant_turn"
SOURCE_COMPACT = "compact_boundary"
"""Откуда взят расход: последний ход ассистента или граница автосжатия."""

SOURCE_META = "meta"
SOURCE_TRANSCRIPT = "transcript"
"""Откуда взято имя модели: `agent-<id>.meta.json` или записи стенограммы."""

KIND_SESSION = "session"
KIND_SUBAGENT = "subagent"
"""Вид узла дерева: главная нить сессии (координатор) или субагент."""

ACTION_TARGET_KEYS = (
    "file_path",
    "command",
    "description",
    "prompt",
    "pattern",
    "path",
    "url",
    "message",
)
"""Поля входа инструмента, годные в короткую цель последнего действия, по
убыванию полезности. Первые три названы карточкой H-105 (`file_path`, `command`,
`description` поручения), остальные — вход поиска, чтения по адресу, запуска
субагента и его возврата (`SubagentHandback`): без них у закончившего субагента
и у `Grep`/`WebFetch` цель была бы пустой."""


@dataclass(frozen=True)
class Unknown:
    """Не прочитано — с причиной. Общий ответ для расхода, модели и стенограммы.

    Ложен в логическом контексте: `if not (usage := context_usage(path)):` —
    и причина рядом. Ноль вместо расхода и пустая строка вместо модели
    запрещены (Н3, Н12): потребитель обязан увидеть, что данных нет.
    """

    reason: str
    bad_lines: int = 0
    """Битые строки JSON, встреченные при чтении: неполнота самого чтения."""

    known: ClassVar[bool] = False

    def __bool__(self) -> bool:
        return False


@dataclass(frozen=True)
class Usage:
    """Расход контекста одного хода: сумма и слагаемые, источник и неполнота."""

    total: int
    """`input_tokens + cache_read_input_tokens + cache_creation_input_tokens`
    последнего хода — столько контекста занято. У источника `compact_boundary`
    это `compactMetadata.postTokens`, слагаемых нет."""

    input_tokens: int
    cache_read_tokens: int
    cache_creation_tokens: int
    output_tokens: int
    """Ответ модели: в занятый контекст следующего хода он войдёт входными
    токенами, но сам слагаемым `total` не является."""

    source: str
    """`SOURCE_TURN` или `SOURCE_COMPACT`."""

    timestamp: datetime | None
    bad_lines: int = 0
    scanned_bytes: int = 0
    whole_file: bool = True
    """Стенограмма прочитана целиком (иначе — только хвост `scanned_bytes`)."""

    notes: tuple[str, ...] = ()
    """Что в записи оказалось не так, как ожидалось: пропущенное слагаемое,
    расход после автосжатия и т. п."""

    known: ClassVar[bool] = True

    def __bool__(self) -> bool:
        return True


@dataclass(frozen=True)
class Model:
    """Имя модели агента с указанием, откуда оно взято (Р4: поле обязательное)."""

    name: str
    source: str
    """`SOURCE_META` или `SOURCE_TRANSCRIPT`."""

    inherited: bool | None = None
    """`modelNotNamed` из `meta.json`: модель при вызове не названа, унаследована
    от родителя. У главной нити — `None` (поля нет)."""

    notes: tuple[str, ...] = ()
    """Расхождение `meta.json` и стенограммы и прочее, что стоит показать."""

    known: ClassVar[bool] = True

    def __bool__(self) -> bool:
        return True


@dataclass(frozen=True)
class Action:
    """Последнее действие агента: имя инструмента и короткая цель."""

    tool: str
    target: str
    """Цель из входа инструмента (`ACTION_TARGET_KEYS`), обрезанная до
    `TARGET_CHARS`. Вход без подходящего поля — пустая строка: это не неполнота
    чтения, а инструмент без цели (`TodoWrite`, `SubagentHandback`)."""

    timestamp: datetime | None


@dataclass
class AgentNode:
    """Узел дерева агентов: координатор (главная нить) или субагент.

    Дерево строит `sessions()`. Поля `model` и `usage` — всегда заполнены:
    либо значение, либо `Unknown` с причиной.
    """

    agent_id: str | None
    """`None` у главной нити; `agent-<agent_id>.jsonl` — у субагента."""

    kind: str
    session_id: str
    transcript: Path | None
    """`None`, если файла стенограммы нет (причина — в `notes`)."""

    model: Model | Unknown
    usage: Usage | Unknown
    agent_type: str | None = None
    """`agentType` из `meta.json`: `general-purpose`, `critic`, `harness`…"""

    description: str | None = None
    """Описание поручения из `meta.json`. У главной нити — `None`: задачу
    сессии знает доска, а не стенограмма."""

    prompt: str | None = None
    """Текст первой записи `user` стенограммы — поручение субагента (H-140);
    сырой, со вставками: чистит `tools/owner_order.py`. Не прочитался в
    `HEAD_BYTES` начала файла — `None`."""

    started: datetime | None = None
    last_activity: datetime | None = None
    last_action: Action | None = None
    finished: bool | None = None
    """`finished` из `meta.json`; у главной нити — `None` (признака нет)."""

    entrypoint: str | None = None
    """`entrypoint` записей: `claude-vscode` у расширения. H-123 различает по
    нему сессии расширения и сессии `claude -p` цикла волн."""

    spawn_depth: int = 0
    parent_agent_id: str | None = None
    tool_use_id: str | None = None
    children: list[AgentNode] = field(default_factory=list)
    bad_lines: int = 0
    notes: tuple[str, ...] = ()
    """Неполнота узла: нет `meta.json`, родитель не найден, модель не читается."""


@dataclass
class SessionView:
    """Сессия целиком: главная нить и дерево её субагентов."""

    session_id: str
    transcript: Path
    root: AgentNode
    agents: list[AgentNode]
    """Плоский перечень субагентов в порядке начала работы — чтобы потребителю
    не обходить дерево ради счётчиков."""

    incomplete: tuple[str, ...]
    """Строки неполноты сессии целиком (Н12): что не прочиталось и почему."""

    bad_lines: int
    started: datetime | None
    last_activity: datetime | None
    """Самая поздняя активность сессии: по главной нити и по всем субагентам —
    пока работает субагент, главная нить молчит."""


# --- каталог стенограмм ---------------------------------------------------------------


def encoded_name(root: Path | str) -> str:
    """Имя каталога стенограмм для корня `root` (разделители → дефис)."""
    text = os.fspath(root)
    while len(text) > 1 and text[-1] in ("\\", "/"):
        text = text[:-1]
    for separator in NAME_SEPARATORS:
        text = text.replace(separator, NAME_REPLACEMENT)
    return text


def name_candidates(root: Path | str) -> list[str]:
    """Имена каталога, под которыми Claude Code мог записать этот корень.

    Буква диска приходит от того, кто запустил сессию: расширение VS Code
    передаёт `c:\\Users\\…`, CLI — `C:\\Users\\…`, и в `~/.claude/projects`
    лежат оба написания (`c--Users-<владелец>-projects-InteriorDesign` и
    `C--Users-<владелец>`). Регистр угадывать нельзя — проверяются все написания
    (память агента, случай «изоляция worktree агента не работает»).
    """
    name = encoded_name(root)
    variants = [name, name[:1].lower() + name[1:], name[:1].upper() + name[1:]]
    unique: list[str] = []
    for variant in variants:
        if variant and variant not in unique:
            unique.append(variant)
    return unique


def project_dir(root: Path | str, *, home: Path | None = None) -> Path | Unknown:
    """Каталог стенограмм проекта `~/.claude/projects/<имя>` или `Unknown` с причиной.

    Имя возвращается **как записано на диске**: на Windows проверка пути
    нечувствительна к регистру, и собранный кандидат `C--…` открыл бы каталог
    `c--…`, но потребитель (доска, отчёт) показал бы несуществующее написание.

    Исключения не бросаются: отсутствие каталога — обычное дело (дерево-worktree,
    проект, в котором ещё не работали), и потребитель показывает причину строкой.
    """
    base = (home or Path.home()).joinpath(*PROJECTS_PARTS)
    candidates = name_candidates(root)
    names: list[str] = []
    try:
        with os.scandir(base) as entries:
            names = [entry.name for entry in entries if entry.is_dir()]
    except OSError:
        return Unknown(f"каталог стенограмм {base} не читается")
    for candidate in candidates:
        if candidate in names:
            return base / candidate
    folded = {name.lower(): name for name in names}
    for candidate in candidates:
        actual = folded.get(candidate.lower())
        if actual is not None:
            return base / actual
    return Unknown(
        f"каталог стенограмм не найден в {base}: пробовали {', '.join(candidates)}",
    )


# --- чтение стенограммы ---------------------------------------------------------------


@dataclass
class _Scan:
    """Итог обхода куска стенограммы с хвоста."""

    usage: Usage | Unknown
    model: Model | Unknown
    last_action: Action | None = None
    last_activity: datetime | None = None
    entrypoint: str | None = None
    bad_lines: int = 0
    scanned_bytes: int = 0
    whole_file: bool = True


def _timestamp(record: Mapping[str, Any]) -> datetime | None:
    """Метка времени записи; `Z` вместо смещения — обычная форма Claude Code.

    Метка без часового пояса считается UTC: иначе сравнение её с меткой соседней
    записи (сортировка узлов, последняя активность) падало бы на разнице видов.
    """
    raw = record.get("timestamp")
    if not isinstance(raw, str) or not raw:
        return None
    try:
        moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def _short(text: str) -> str:
    """Одна строка не длиннее `TARGET_CHARS` знаков; обрезанное помечено."""
    one_line = " ".join(text.split())
    if len(one_line) <= TARGET_CHARS:
        return one_line
    return one_line[:TARGET_CHARS] + "…"


def _target(payload: Mapping[str, Any]) -> str:
    for key in ACTION_TARGET_KEYS:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return _short(value)
    return ""


def _action(message: Mapping[str, Any], moment: datetime | None) -> Action | None:
    """Последний блок `tool_use` записи ассистента — действие агента."""
    content = message.get("content")
    if not isinstance(content, list):
        return None
    for block in reversed(content):
        if not isinstance(block, dict) or block.get("type") != "tool_use":
            continue
        name = block.get("name")
        payload = block.get("input")
        return Action(
            tool=name if isinstance(name, str) else "",
            target=_target(payload) if isinstance(payload, dict) else "",
            timestamp=moment,
        )
    return None


USAGE_FIELDS = (
    ("input_tokens", "входные токены"),
    ("cache_read_input_tokens", "чтение кеша"),
    ("cache_creation_input_tokens", "запись кеша"),
    ("output_tokens", "ответ"),
)
"""Поля `message.usage`: первые три складываются в занятый контекст, четвёртое —
ответ модели, он показывается отдельно."""


def _usage_from_turn(usage: Mapping[str, Any]) -> tuple[int, int, int, int, tuple[str, ...]] | None:
    """Слагаемые расхода хода; `None`, если полей расхода в записи нет вовсе."""
    values: list[int] = []
    notes: list[str] = []
    present = False
    for key, title in USAGE_FIELDS:
        value = usage.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            values.append(value)
            present = True
        else:
            values.append(0)
            notes.append(f"в записи нет поля {key} ({title})")
    if not present:
        return None
    return values[0], values[1], values[2], values[3], tuple(notes)


def _tail_bytes(path: Path, window: int, size: int) -> tuple[bytes, bool]:
    """Последние `window` байт файла и признак «файл прочитан целиком»."""
    with path.open("rb") as handle:
        if size > window:
            handle.seek(size - window)
            return handle.read(), False
        return handle.read(), True


def _lines(data: bytes, *, whole_file: bool) -> list[bytes]:
    """Строки куска; первая строка неполного куска — обрезок, а не битая запись."""
    lines = data.split(b"\n")
    if not whole_file and lines:
        lines = lines[1:]
    return lines


def _loads(raw: bytes) -> dict[str, Any] | None:
    try:
        record = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return record if isinstance(record, dict) else None


def _scan_lines(lines: Sequence[bytes], *, include_sidechain: bool) -> _Scan:
    """Обход строк с конца: расход, модель, последнее действие, активность.

    Обход идёт от последней записи к первой и прекращается, как только найдено
    всё нужное: у работающего агента это несколько последних записей. Граница
    автосжатия — та, что встретилась **после** последнего хода ассистента,
    поэтому она запоминается, пока ход не найден.
    """
    bad_lines = 0
    turn: tuple[Mapping[str, Any], datetime | None] | None = None
    compact: Mapping[str, Any] | None = None
    model: Model | None = None
    action: Action | None = None
    last_activity: datetime | None = None
    entrypoint: str | None = None
    for raw in reversed(lines):
        if not raw.strip():
            continue
        record = _loads(raw)
        if record is None:
            bad_lines += 1
            continue
        if not include_sidechain and record.get("isSidechain") is True:
            continue
        moment = _timestamp(record)
        if last_activity is None and moment is not None:
            last_activity = moment
        if entrypoint is None and isinstance(record.get("entrypoint"), str):
            entrypoint = record["entrypoint"]
        kind = record.get("type")
        if turn is None and kind == "system" and record.get("subtype") == "compact_boundary":
            compact = record
        if kind != "assistant":
            continue
        message = record.get("message")
        if not isinstance(message, dict):
            continue
        if turn is None and isinstance(message.get("usage"), dict):
            turn = (message["usage"], moment)
        if model is None:
            name = message.get("model")
            if isinstance(name, str) and name and name != SYNTHETIC_MODEL:
                model = Model(name=name, source=SOURCE_TRANSCRIPT)
        if action is None:
            action = _action(message, moment)
        if turn is not None and model is not None and action is not None:
            break
    return _Scan(
        usage=_usage(turn, compact, bad_lines),
        model=model or Unknown("в прочитанном нет записи ассистента с именем модели", bad_lines),
        last_action=action,
        last_activity=last_activity,
        entrypoint=entrypoint,
        bad_lines=bad_lines,
    )


def _usage(
    turn: tuple[Mapping[str, Any], datetime | None] | None,
    compact: Mapping[str, Any] | None,
    bad_lines: int,
) -> Usage | Unknown:
    """Расход по найденному ходу и границе сжатия после него."""
    if compact is not None:
        metadata = compact.get("compactMetadata")
        post = metadata.get("postTokens") if isinstance(metadata, dict) else None
        if isinstance(post, int) and not isinstance(post, bool):
            return Usage(
                total=post,
                input_tokens=0,
                cache_read_tokens=0,
                cache_creation_tokens=0,
                output_tokens=0,
                source=SOURCE_COMPACT,
                timestamp=_timestamp(compact),
                bad_lines=bad_lines,
                notes=("расход после автосжатия: compactMetadata.postTokens",),
            )
        return Unknown(
            "после последнего хода ассистента граница сжатия без compactMetadata.postTokens",
            bad_lines,
        )
    if turn is None:
        return Unknown("в прочитанном нет записи ассистента с message.usage", bad_lines)
    usage, moment = turn
    parts = _usage_from_turn(usage)
    if parts is None:
        return Unknown("в message.usage последнего хода нет ни одного поля расхода", bad_lines)
    incoming, cache_read, cache_creation, outgoing, notes = parts
    return Usage(
        total=incoming + cache_read + cache_creation,
        input_tokens=incoming,
        cache_read_tokens=cache_read,
        cache_creation_tokens=cache_creation,
        output_tokens=outgoing,
        source=SOURCE_TURN,
        timestamp=moment,
        bad_lines=bad_lines,
        notes=notes,
    )


def _scan_tail(
    path: Path,
    *,
    include_sidechain: bool,
    tail_limit: int = TAIL_LIMIT_BYTES,
) -> _Scan:
    """Прочитать хвост стенограммы кусками, пока не найден расход или не достигнут предел."""
    size = path.stat().st_size
    window = min(TAIL_CHUNK_BYTES, tail_limit)
    while True:
        data, whole_file = _tail_bytes(path, window, size)
        scan = _scan_lines(_lines(data, whole_file=whole_file), include_sidechain=include_sidechain)
        scan.scanned_bytes = len(data)
        scan.whole_file = whole_file
        if whole_file or scan.usage.known or window >= tail_limit:
            return _finish(scan, path=path, tail_limit=tail_limit)
        window = min(window * 4, tail_limit)


def _finish(scan: _Scan, *, path: Path, tail_limit: int) -> _Scan:
    """Дописать в результат, что прочитан был только хвост (Н12: неполнота чтения)."""
    if scan.whole_file:
        return scan
    size = path.stat().st_size
    tail = f"прочитан хвост {scan.scanned_bytes} байт из {size} (предел {tail_limit})"
    if isinstance(scan.usage, Usage):
        scan.usage = replace(scan.usage, whole_file=False, scanned_bytes=scan.scanned_bytes)
    else:
        scan.usage = Unknown(f"{scan.usage.reason}; {tail}", scan.usage.bad_lines)
    if isinstance(scan.model, Unknown):
        scan.model = Unknown(f"{scan.model.reason}; {tail}", scan.model.bad_lines)
    return scan


SAY_CHARS = 2000
"""Предел последней реплики агента на карточке (H-142): вопрос владельцу —
абзац-другой; длиннее — обрезается с пометкой, целиком — в окне сессии."""

SAY_TAIL_BYTES = TAIL_CHUNK_BYTES
"""Кусок хвоста для последней реплики: у ждущего ответа агента она — последняя
запись ассистента; дальше куска не ищется (H-142)."""


def last_say(path: Path, *, include_sidechain: bool = False) -> str | Unknown:
    """Текст последней записи ассистента с текстом — то, о чём агент спросил (H-142).

    Флаг «ждёт ответа» ставит хук по `idle_prompt`, и его пояснение — служебное
    «Claude is waiting for your input»; чего ждут, говорит последняя реплика
    агента. Нет файла, нет реплики в хвосте — `Unknown` с причиной (Н12)."""
    try:
        size = path.stat().st_size
        data, whole_file = _tail_bytes(path, SAY_TAIL_BYTES, size)
    except OSError as exc:
        return Unknown(f"стенограмма не читается: {type(exc).__name__}: {exc}")
    for raw in reversed(_lines(data, whole_file=whole_file)):
        record = _loads(raw) if raw.strip() else None
        if record is None or record.get("type") != "assistant":
            continue
        if not include_sidechain and record.get("isSidechain") is True:
            continue
        message = record.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]
        if not isinstance(content, list):
            continue
        texts = [
            block["text"].strip()
            for block in content
            if isinstance(block, dict)
            and block.get("type") == "text"
            and isinstance(block.get("text"), str)
            and block["text"].strip()
        ]
        if texts:
            text = "\n\n".join(texts)
            return text if len(text) <= SAY_CHARS else text[: SAY_CHARS - 1] + "…"
    where = "в стенограмме" if whole_file else f"в последних {len(data)} байт стенограммы"
    return Unknown(f"реплики агента с текстом нет {where}")


def context_usage(
    transcript: Path | str,
    *,
    include_sidechain: bool = False,
    tail_limit: int = TAIL_LIMIT_BYTES,
) -> Usage | Unknown:
    """Расход контекста по стенограмме: последний ход ассистента или граница сжатия.

    `include_sidechain` — читать записи субагента (`isSidechain` истинно). У
    главной нити они пропускаются (в старых версиях CLI субагенты писались в тот
    же файл), у стенограммы субагента **все** записи боковые, поэтому для неё
    флаг обязателен; `for_hook` и `sessions` ставят его сами.

    Файла нет или он не читается — `Unknown` с причиной, не исключение: хук
    бюджета (H-110) обязан промолчать, а не упасть.
    """
    path = Path(transcript)
    try:
        return _scan_tail(path, include_sidechain=include_sidechain, tail_limit=tail_limit).usage
    except OSError as error:
        return Unknown(f"стенограмма не читается: {path} ({error})")


def session_model(
    transcript: Path | str,
    *,
    include_sidechain: bool = False,
    tail_limit: int = TAIL_LIMIT_BYTES,
) -> Model | Unknown:
    """Модель по стенограмме: последняя несинтетическая `message.model` (Р4).

    Тот же обход хвоста, что у `context_usage`, — для потребителя, которому
    нужна модель одной нити без дерева субагентов: хук бюджета контекста (H-110)
    на каждом событии, раздел «Агенты» доски (H-117). До H-117 бюджет звал
    приватный `_scan_tail` напрямую. Файл не читается — `Unknown` с причиной,
    не исключение.
    """
    path = Path(transcript)
    try:
        return _scan_tail(path, include_sidechain=include_sidechain, tail_limit=tail_limit).model
    except OSError as error:
        return Unknown(f"стенограмма не читается: {path} ({error})")


def for_hook(payload: Mapping[str, Any]) -> Usage | Unknown:
    """Расход по входу хука: главная нить сессии или субагент, если есть `agent_id`.

    Вход хука (документация, 3.12.2026) несёт `transcript_path`, `session_id`, а
    у событий инструментов субагента — ещё `agent_id`/`agent_type`;
    `agent_transcript_path` приходит у `SubagentStop`. Если пути стенограммы
    субагента во входе нет, он собирается из каталога стенограммы сессии:
    `<каталог>/<session_id>/subagents/agent-<agent_id>.jsonl`.
    """
    raw_path = payload.get("transcript_path")
    if not isinstance(raw_path, str) or not raw_path:
        return Unknown("во входе хука нет transcript_path")
    transcript = Path(raw_path)
    agent_id = payload.get("agent_id")
    if not isinstance(agent_id, str) or not agent_id:
        if not transcript.is_file():
            return Unknown(f"стенограмма сессии не найдена: {transcript}")
        return context_usage(transcript)
    raw_agent_path = payload.get("agent_transcript_path")
    if isinstance(raw_agent_path, str) and raw_agent_path:
        agent_transcript = Path(raw_agent_path)
    else:
        session_id = payload.get("session_id")
        session = session_id if isinstance(session_id, str) and session_id else transcript.stem
        agent_transcript = agent_transcript_path(transcript.parent, session, agent_id)
    if not agent_transcript.is_file():
        return Unknown(f"стенограмма субагента не найдена: {agent_transcript}")
    return context_usage(agent_transcript, include_sidechain=True)


def agent_transcript_path(directory: Path, session_id: str, agent_id: str) -> Path:
    """Путь стенограммы субагента в каталоге стенограмм проекта."""
    return directory / session_id / "subagents" / f"agent-{agent_id}.jsonl"


# --- дерево агентов -------------------------------------------------------------------


def _user_text(record: Mapping[str, Any]) -> str | None:
    """Текст записи `user` (строка или текстовые части); иначе `None`."""
    if record.get("type") != "user":
        return None
    message = record.get("message")
    content = message.get("content") if isinstance(message, Mapping) else None
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            part["text"]
            for part in content
            if isinstance(part, Mapping)
            and part.get("type") == "text"
            and isinstance(part.get("text"), str)
        ]
        return "\n".join(parts) if parts else None
    return None


def _head_facts(path: Path) -> tuple[datetime | None, str | None, str | None]:
    """Время первой записи, точка входа и поручение — из начала стенограммы.

    Битые строки здесь не считаются: их считает обход хвоста, и при малом файле
    куски перекрываются — один и тот же обрывок учёлся бы дважды.
    """
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            data = handle.read(HEAD_BYTES)
    except OSError:
        return None, None, None
    lines = data.split(b"\n")
    if size > HEAD_BYTES and lines:
        lines = lines[:-1]
    entrypoint: str | None = None
    started: datetime | None = None
    prompt: str | None = None
    seen_user = False
    for raw in lines:
        if not raw.strip():
            continue
        record = _loads(raw)
        if record is None:
            continue
        if entrypoint is None and isinstance(record.get("entrypoint"), str):
            entrypoint = record["entrypoint"]
        if started is None:
            started = _timestamp(record)
        if not seen_user and record.get("type") == "user":
            seen_user = True
            prompt = _user_text(record)
        if started is not None and entrypoint is not None and seen_user:
            break
    return started, entrypoint, prompt


def _node(
    *,
    path: Path | None,
    kind: str,
    session_id: str,
    agent_id: str | None,
    include_sidechain: bool,
    tail_limit: int,
    missing: str | None = None,
) -> AgentNode:
    """Узел по одной стенограмме; файла нет — узел с причиной в `notes`."""
    if path is None or missing is not None:
        reason = missing or "стенограмма не найдена"
        return AgentNode(
            agent_id=agent_id,
            kind=kind,
            session_id=session_id,
            transcript=None,
            model=Unknown(reason),
            usage=Unknown(reason),
            notes=(reason,),
        )
    try:
        scan = _scan_tail(path, include_sidechain=include_sidechain, tail_limit=tail_limit)
    except OSError as error:
        reason = f"стенограмма не читается: {path} ({error})"
        return AgentNode(
            agent_id=agent_id,
            kind=kind,
            session_id=session_id,
            transcript=path,
            model=Unknown(reason),
            usage=Unknown(reason),
            notes=(reason,),
        )
    started, head_entrypoint, prompt = _head_facts(path)
    return AgentNode(
        agent_id=agent_id,
        kind=kind,
        session_id=session_id,
        transcript=path,
        model=scan.model,
        usage=scan.usage,
        prompt=prompt,
        started=started,
        last_activity=scan.last_activity,
        last_action=scan.last_action,
        entrypoint=head_entrypoint or scan.entrypoint,
        bad_lines=scan.bad_lines,
    )


def _meta(path: Path) -> tuple[dict[str, Any], str | None]:
    """Содержимое `agent-<id>.meta.json`; битый или отсутствующий — причина строкой."""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as error:
        return {}, f"нет {path.name}: {error}"
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as error:
        return {}, f"{path.name} не разбирается: {error}"
    if not isinstance(data, dict):
        return {}, f"{path.name} — не объект JSON"
    return data, None


def _model_of_agent(meta: Mapping[str, Any], node: AgentNode) -> Model | Unknown:
    """Модель субагента: `meta.json` — источник, стенограмма — сверка и запас.

    Решение владельца Р4: модель — обязательное поле карточки агента. В 72 из
    217 `meta.json` проекта (3.12.2026) поля `model` нет вовсе, поэтому
    стенограмма — не роскошь: без неё треть карточек осталась бы без модели.
    """
    from_transcript = node.model if isinstance(node.model, Model) else None
    name = meta.get("model")
    inherited = meta.get("modelNotNamed")
    if isinstance(name, str) and name:
        notes: tuple[str, ...] = ()
        if from_transcript is not None and from_transcript.name != name:
            mismatch = f"модель в meta.json ({name}) и в стенограмме ({from_transcript.name})"
            notes = (f"{mismatch} различаются",)
        return Model(
            name=name,
            source=SOURCE_META,
            inherited=inherited if isinstance(inherited, bool) else None,
            notes=notes,
        )
    if from_transcript is not None:
        return Model(
            name=from_transcript.name,
            source=SOURCE_TRANSCRIPT,
            inherited=inherited if isinstance(inherited, bool) else None,
            notes=("в meta.json нет поля model: имя взято из записей стенограммы",),
        )
    if isinstance(node.model, Unknown):
        return Unknown(f"в meta.json нет поля model; {node.model.reason}", node.model.bad_lines)
    return Unknown("модель не названа ни в meta.json, ни в записях стенограммы")


def _mentions_tool_use(path: Path, tool_use_id: str) -> bool:
    """Есть ли в стенограмме вызов инструмента с этим идентификатором.

    Запасной путь привязки вложенного субагента к родителю (карточка H-105): у
    57 из 57 вложенных агентов проекта `parentAgentId` есть, но поле появилось
    не сразу, и `toolUseId` — то, что было раньше. Поиск побайтный: разбирать
    многомегабайтный файл ради одного идентификатора незачем.
    """
    needle = f'"{tool_use_id}"'.encode()
    overlap = len(needle)
    chunk = 1024 * 1024
    try:
        with path.open("rb") as handle:
            tail = b""
            while True:
                data = handle.read(chunk)
                if not data:
                    return False
                if needle in tail + data:
                    return True
                tail = data[-overlap:]
    except OSError:
        return False


def _subagent_nodes(
    directory: Path, session_id: str, *, tail_limit: int
) -> tuple[list[AgentNode], list[str]]:
    """Узлы субагентов сессии по каталогу `subagents/`."""
    nodes: list[AgentNode] = []
    incomplete: list[str] = []
    if not directory.is_dir():
        return nodes, incomplete
    metas = sorted(directory.glob("agent-*.meta.json"))
    transcripts = sorted(directory.glob("agent-*.jsonl"))
    known = {path.name[: -len(".meta.json")] for path in metas}
    for path in transcripts:
        stem = path.name[: -len(".jsonl")]
        if stem not in known:
            metas.append(directory / f"{stem}.meta.json")
    for meta_path in sorted(metas):
        stem = meta_path.name[: -len(".meta.json")]
        agent_id = stem[len("agent-") :]
        transcript = directory / f"{stem}.jsonl"
        meta, meta_problem = _meta(meta_path)
        node = _node(
            path=transcript if transcript.is_file() else None,
            kind=KIND_SUBAGENT,
            session_id=session_id,
            agent_id=agent_id,
            include_sidechain=True,
            tail_limit=tail_limit,
            missing=None if transcript.is_file() else f"нет стенограммы {transcript.name}",
        )
        notes = list(node.notes)
        if meta_problem is not None:
            notes.append(meta_problem)
            incomplete.append(f"{stem}: {meta_problem}")
        node.model = _model_of_agent(meta, node)
        if isinstance(node.model, Unknown):
            incomplete.append(f"{stem}: модель не читается — {node.model.reason}")
        agent_type = meta.get("agentType")
        node.agent_type = agent_type if isinstance(agent_type, str) else None
        description = meta.get("description")
        node.description = description if isinstance(description, str) else None
        depth = meta.get("spawnDepth")
        node.spawn_depth = depth if isinstance(depth, int) and not isinstance(depth, bool) else 1
        parent = meta.get("parentAgentId")
        node.parent_agent_id = parent if isinstance(parent, str) and parent else None
        tool_use = meta.get("toolUseId")
        node.tool_use_id = tool_use if isinstance(tool_use, str) and tool_use else None
        finished = meta.get("finished")
        node.finished = finished if isinstance(finished, bool) else None
        node.notes = tuple(notes)
        nodes.append(node)
    return nodes, incomplete


def _order(moment: datetime | None, name: str | None) -> tuple[bool, datetime, str]:
    """Ключ сортировки: сначала известное время по возрастанию, потом безвременные."""
    return moment is None, moment or _EPOCH, name or ""


def _attach(root: AgentNode, nodes: Sequence[AgentNode]) -> list[str]:
    """Расставить субагентов по родителям; что не нашлось — строкой неполноты."""
    by_id = {node.agent_id: node for node in nodes if node.agent_id}
    incomplete: list[str] = []
    for node in nodes:
        parent: AgentNode | None = None
        if node.parent_agent_id:
            parent = by_id.get(node.parent_agent_id)
            if parent is None:
                incomplete.append(
                    f"agent-{node.agent_id}: родитель {node.parent_agent_id} не найден"
                )
        elif node.spawn_depth > 1 and node.tool_use_id:
            # Запасная привязка карточки H-105: родитель — тот, в чьей стенограмме
            # есть вызов с этим `toolUseId`.
            for candidate in nodes:
                if candidate is node or candidate.spawn_depth != node.spawn_depth - 1:
                    continue
                if candidate.transcript and _mentions_tool_use(
                    candidate.transcript, node.tool_use_id
                ):
                    parent = candidate
                    break
            if parent is None:
                incomplete.append(
                    f"agent-{node.agent_id}: родитель не найден ни по parentAgentId, "
                    f"ни по toolUseId {node.tool_use_id} — показан под координатором"
                )
        (parent or root).children.append(node)
    for node in [root, *nodes]:
        node.children.sort(key=lambda child: _order(child.started, child.agent_id))
    return incomplete


def session_view(transcript: Path, *, tail_limit: int = TAIL_LIMIT_BYTES) -> SessionView:
    """Сессия по файлу главной нити: координатор и дерево субагентов."""
    session_id = transcript.stem
    root = _node(
        path=transcript,
        kind=KIND_SESSION,
        session_id=session_id,
        agent_id=None,
        include_sidechain=False,
        tail_limit=tail_limit,
    )
    nodes, incomplete = _subagent_nodes(
        transcript.parent / session_id / "subagents", session_id, tail_limit=tail_limit
    )
    incomplete.extend(_attach(root, nodes))
    if isinstance(root.usage, Unknown):
        incomplete.append(f"расход координатора не читается — {root.usage.reason}")
    if isinstance(root.model, Unknown):
        incomplete.append(f"модель координатора не читается — {root.model.reason}")
    bad_lines = root.bad_lines + sum(node.bad_lines for node in nodes)
    if bad_lines:
        incomplete.append(f"битых строк JSON: {bad_lines}")
    moments = [node.last_activity for node in [root, *nodes] if node.last_activity]
    nodes.sort(key=lambda node: _order(node.started, node.agent_id))
    return SessionView(
        session_id=session_id,
        transcript=transcript,
        root=root,
        agents=nodes,
        incomplete=tuple(incomplete),
        bad_lines=bad_lines,
        started=root.started,
        last_activity=max(moments) if moments else None,
    )


def _touched(transcript: Path) -> float:
    """Когда сессию трогали: главная нить или любой её субагент.

    Пока работает субагент, главная нить молчит — по одному файлу живая сессия
    выглядела бы замершей.
    """
    moments = [transcript.stat().st_mtime]
    subagents = transcript.parent / transcript.stem / "subagents"
    if subagents.is_dir():
        with os.scandir(subagents) as entries:
            moments.extend(entry.stat().st_mtime for entry in entries if entry.is_file())
    return max(moments)


def sessions(
    directory: Path | str,
    *,
    session_ids: Iterable[str] | None = None,
    active_within: timedelta | float | None = None,
    now: datetime | None = None,
    tail_limit: int = TAIL_LIMIT_BYTES,
) -> list[SessionView]:
    """Сессии каталога стенограмм, позже тронутые — раньше в списке.

    `session_ids` — читать только названные сессии (доска знает живые по
    `.claude/board/`); `active_within` — только те, чьи файлы трогали за
    последние столько времени (число — секунды). Оба сужения существуют ради
    скорости: полный каталог проекта — это сотни файлов на сотни мегабайт, а
    доске (H-117) нужны живые.

    Каталога нет — пустой список: причину называет `project_dir`, выдумывать
    вторую здесь нечего.
    """
    base = Path(directory)
    if not base.is_dir():
        return []
    wanted = set(session_ids) if session_ids is not None else None
    limit: float | None = None
    if active_within is not None:
        seconds = (
            active_within.total_seconds()
            if isinstance(active_within, timedelta)
            else float(active_within)
        )
        moment = now or datetime.now(UTC)
        limit = moment.timestamp() - seconds
    views: list[SessionView] = []
    for transcript in sorted(base.glob("*.jsonl")):
        if wanted is not None and transcript.stem not in wanted:
            continue
        try:
            if limit is not None and _touched(transcript) < limit:
                continue
        except OSError:
            continue
        views.append(session_view(transcript, tail_limit=tail_limit))
    views.sort(key=lambda view: view.last_activity or _EPOCH, reverse=True)
    return views
