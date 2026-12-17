"""Доска сессий: осведомлённость параллельных агентов друг о друге.

Задача H-001. В одном рабочем дереве одновременно работают несколько сессий,
и до этой доски они не знали друг о друге: 4 сентября 2026 две сессии заняли
один номер находки, а правки одних файлов шли вслепую. Дисциплина агента
(«перечитай журнал») ненадёжна — осведомлённость держат хуки
(`tools/hooks/board_hook.py`), а доска лишь хранит состояние.

Состояние — файлы в `.claude/board/` (в .gitignore, эфемерное):

* `sessions/<id>.json` — по файлу на сессию, конкуренции за запись нет; кроме
  пульса, задачи и тронутых файлов — путь стенограммы (`transcript`) и флаги
  «нужен владелец» (`waiting`, H-117): их ставит и снимает `board_hook.py`,
  читает раздел «Агенты» доски;
* `journal.jsonl`     — общий журнал коротких событий, только append;
* `reservations/`     — атомарно занятые номера F/T/H/Q/PRD (O_CREAT|O_EXCL); маркер
  живёт, пока номер не виден в `main` (H-066).

CLI (используется и агентом, и человеком):

    python tools/board.py reserve F|T|H|Q|PRD # следующий свободный номер, атомарно;
                                          # Q — запись реестра решений (H-108),
                                          # PRD — PRD харнесса 3.0 (H-154)
    python tools/board.py say "текст"     # запись в журнал для других сессий
    python tools/board.py status          # сводка по живым сессиям
    python tools/board.py queue           # H-карточки со статусом «в очереди»;
                                          # на пределе несли́тых веток h/ — код 1 (H-071)
    python tools/board.py wait [Q-NNN] [пояснение]  # сессия ждёт ответа с доски:
                                          # хук Stop продолжит её с ответом (H-143)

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
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BASE = ROOT / ".claude" / "board"

STALE_SECONDS = 2 * 60 * 60
"""Сессия без heartbeat дольше этого мертва: не в сводке, не источник конфликтов.

Два часа — длина долгой задачи с редкими запросами; упавшая сессия перестаёт
пугать соседей максимум через этот срок."""

PURGE_SECONDS = 24 * 60 * 60
TOUCH_LIMIT = 50
JOURNAL_TAIL = 5
DIGEST_FILES = 6

WAITING_PERMISSION = "permission"
WAITING_INPUT = "input"
"""Вид флага «нужен владелец» (H-117): ждёт подтверждения (запрос разрешения,
диалог MCP, `agent_needs_input`) или ждёт ответа (сессия простаивает у ввода)."""

WAITING_LABELS = {WAITING_PERMISSION: "ждёт подтверждения", WAITING_INPUT: "ждёт ответа"}
"""Подпись флага на доске — одна на хук и раздел, чтобы слова не разошлись (Н16)."""

SESSION_FLAG_KEY = ""
"""Ключ флага главной нити в `waiting`; флаг субагента — под его `agent_id`."""

WAITING_DETAIL_CHARS = 120
"""Длина пояснения флага (текст уведомления, инструмент запроса): строка карточки
агента, а не абзац."""

TASK_MENTION_RE = re.compile(r"\b[TH]-\d{3}\b")
ROADMAP_TASK_RE = re.compile(r"^[ \t]*\|[ \t]*T-(\d{3})[ \t]*\|", re.MULTILINE)
CARD_NUMBER_RE = re.compile(r"^([THQ])-(\d{3})-")
PRD_DIR_RE = re.compile(r"^PRD-(\d{3})-")
"""Каталог PRD `PRD-NNN-<slug>/` (H-154): номер — в имени каталога, не файла."""
"""Номер в имени файла: карточки `T`/`H` в `tasks/`, записи реестра `Q` (H-108)."""
QUEUED_STATUS_RE = re.compile(r"^\*\*Статус:\*\*\s*в очереди\s*$")


@dataclass(frozen=True)
class SessionInfo:
    """Снимок одной сессии с доски."""

    session_id: str
    heartbeat: float
    task: str | None
    touched: dict[str, float]
    closed: bool
    transcript: str | None = None
    """Путь стенограммы из входа хука: раздел «Агенты» находит главную нить по
    нему, а не по угаданному каталогу проекта (H-117)."""

    waiting: dict[str, dict[str, object]] = field(default_factory=dict)
    """Флаги «нужен владелец»: ключ `SESSION_FLAG_KEY` — главная нить, иначе
    `agent_id` субагента; значение — `kind`, `since`, `event`, `detail`."""

    order: dict[str, object] | None = None
    """Поручение владельца (H-140, `tools/owner_order.py`): `text`, `chars`,
    `since`, `source`. Пишет хук доски на `UserPromptSubmit` и `SessionStart`."""

    reply: dict[str, object] | None = None
    """Последний короткий ответ владельца после поручения — той же формы."""

    order_missing: str | None = None
    """Почему поручения нет, если хук пытался его прочитать и не смог (Н12)."""

    @property
    def short_id(self) -> str:
        return self.session_id[:8]

    def is_live(self, now: float) -> bool:
        return not self.closed and now - self.heartbeat < STALE_SECONDS


def _waiting_of(record: dict[str, object]) -> dict[str, dict[str, object]]:
    """Флаги «нужен владелец» записи сессии; битая запись флага пропускается."""
    raw = record.get("waiting")
    if not isinstance(raw, dict):
        return {}
    result: dict[str, dict[str, object]] = {}
    for key, value in raw.items():
        if (
            isinstance(key, str)
            and isinstance(value, dict)
            and value.get("kind") in WAITING_LABELS
            and isinstance(value.get("since"), int | float)
        ):
            result[key] = dict(value)
    return result


def _entry_of(record: dict[str, object], key: str) -> dict[str, object] | None:
    """Запись поручения или реплики; без текста — `None`."""
    value = record.get(key)
    if isinstance(value, dict) and isinstance(value.get("text"), str) and value["text"]:
        return dict(value)
    return None


def _text_of(record: dict[str, object], key: str) -> str | None:
    value = record.get(key)
    return value if isinstance(value, str) and value else None


waiting_of = _waiting_of
"""Публичное имя для `board_unblock.py` (H-143)."""


def ago(now: float, ts: float) -> str:
    minutes = max(0, int((now - ts) // 60))
    if minutes < 1:
        return "только что"
    if minutes < 60:
        return f"{minutes} мин назад"
    return f"{minutes // 60} ч {minutes % 60} мин назад"


# --- занятость номеров в дереве и в git (H-066) ---------------------------------

FINDINGS_PATH = "docs/FINDINGS.md"
FINDINGS_RECORDS = "docs/findings"
ROADMAP_PATH = "product/roadmap.md"
TASKS_PATH = "tasks"
MAIN_REF = "refs/heads/main"

_GIT_PATHS: dict[str, tuple[str, ...]] = {
    "F": (FINDINGS_PATH, FINDINGS_RECORDS),
    "T": (TASKS_PATH, ROADMAP_PATH),
    "H": (TASKS_PATH,),
}
"""Где на ветке записан номер каждого вида: каталог карточек или текст.

Номер `F` — во всех файлах журнала находок: каталог записей `docs/findings/`
(номер — в имени файла `F-NNN.md`, H-190), шапка и части архива
`docs/FINDINGS-<n>.md` (H-153), чей перечень `_journal_paths` берёт из каталога
`docs/` ветки; здесь — шапка и каталог записей.

Видов `Q` и `PRD` здесь нет: каталог реестра решений и каталог PRD — настройки
проекта (`[registry] dir`, `[prd] dir` в `.harness/config.toml`, H-104), их
называет `Board._kind_paths`. Новый код вех M-Harness2/3 путей проекта не вшивает."""

KINDS = ("F", "T", "H", "Q", "PRD")
"""Виды номеров `reserve`: находка, продуктовая задача, карточка харнесса,
запись реестра решений и вопросов владельцу (H-108), PRD харнесса 3.0 (H-154)."""

CONFIG_KINDS = ("Q", "PRD")
"""Виды, чей каталог называют настройки проекта, а не `_GIT_PATHS`."""

GIT_TIMEOUT_SECONDS = 30
"""Предел одной команды git: зависший git не должен вешать выдачу номера."""

_GIT_LOCATION_VARS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_NAMESPACE",
    "GIT_PREFIX",
)
"""Переменные, уводящие git в другой репозиторий: под хуком git они выставлены,
а доска спрашивает о репозитории своего корня."""


class _GitUnavailableError(Exception):
    """git не ответил о репозитории корня доски — причина в тексте."""


def _git_bytes(root: Path, *args: str, stdin: bytes | None = None) -> bytes:
    env = {key: value for key, value in os.environ.items() if key not in _GIT_LOCATION_VARS}
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=root,
            input=stdin,
            capture_output=True,
            env=env,
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise _GitUnavailableError(f"git {args[0]}: {error}") from error
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip().splitlines()
        reason = detail[0] if detail else f"код {result.returncode}"
        raise _GitUnavailableError(f"git {args[0]}: {reason}")
    return result.stdout


def _git(root: Path, *args: str, stdin: str | None = None) -> str:
    raw = _git_bytes(root, *args, stdin=stdin.encode("utf-8") if stdin is not None else None)
    return raw.decode("utf-8", errors="replace")


def _git_objects(root: Path, oids: set[str]) -> dict[str, bytes]:
    """Содержимое объектов одним `git cat-file --batch`."""
    if not oids:
        return {}
    ordered = sorted(oids)
    raw = _git_bytes(root, "cat-file", "--batch", stdin=("\n".join(ordered) + "\n").encode("ascii"))
    contents: dict[str, bytes] = {}
    pos = 0
    for _ in ordered:
        end = raw.index(b"\n", pos)
        header = raw[pos:end].decode("ascii", errors="replace").split()
        if len(header) != 3 or not header[2].isdigit():
            raise _GitUnavailableError(f"git cat-file: неожиданный ответ {header!r}")
        size = int(header[2])
        contents[header[0]] = raw[end + 1 : end + 1 + size]
        pos = end + 1 + size + 1
    return contents


def _tree_names(data: bytes, hash_size: int) -> list[str]:
    """Имена записей двоичного объекта-дерева: `<режим> <имя>\\0<хеш>` подряд."""
    names: list[str] = []
    pos = 0
    while pos < len(data):
        space = data.index(b" ", pos)
        nul = data.index(b"\0", space)
        names.append(data[space + 1 : nul].decode("utf-8", errors="replace"))
        pos = nul + 1 + hash_size
    return names


def _numbers_in_names(kind: str, names: list[str]) -> set[int]:
    numbers: set[int] = set()
    if kind == "PRD":
        # Каталоги `PRD-NNN-<slug>/`, а не файлы `.md` (H-154).
        return {int(m.group(1)) for m in map(PRD_DIR_RE.match, names) if m is not None}
    if kind == "F":
        # Каталог записей журнала `docs/findings/F-NNN.md` (H-190): номер — имя файла.
        return {n for n in map(_findings().record_number, names) if n is not None}
    for name in names:
        match = CARD_NUMBER_RE.match(name)
        if match and match.group(1) == kind and name.endswith(".md"):
            numbers.add(int(match.group(2)))
    return numbers


def _numbers_in_text(path: str, text: str) -> set[int]:
    if _findings().is_journal_path(path):
        found: set[int] = _findings().numbers_in_text(text)
        return found
    return {int(match.group(1)) for match in ROADMAP_TASK_RE.finditer(text)}


def _scan_dir(root: Path, kind: str, paths: tuple[str, ...]) -> set[int]:
    """Номера вида `kind` в рабочем каталоге `root` — с незакоммиченным.

    Каталог (`tasks/`, каталог реестра) — номера в именах файлов, файл — в тексте."""
    if kind == "F":
        # Все части журнала, а не один путь (H-153): наибольший номер может
        # лежать в закрытой части, и тогда он выдался бы повторно.
        journal: set[int] = _findings().numbers(root)
        return journal
    numbers: set[int] = set()
    for path in paths:
        target = root / path
        if target.is_dir():
            pattern = f"{kind}-*" if kind == "PRD" else f"{kind}-*.md"
            numbers |= _numbers_in_names(kind, [card.name for card in target.glob(pattern)])
        elif target.is_file():
            numbers |= _numbers_in_text(path, target.read_text(encoding="utf-8", errors="replace"))
    return numbers


def _findings() -> ModuleType:
    """Модуль журнала находок из частей `tools/findings.py` (H-153).

    Грузится по требованию — для номеров `F`: хуки доски, которые копируют
    `board.py` без соседей (`guard.py` в чужом дереве), журнала не читают."""
    tools = str(Path(__file__).resolve().parent)
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import findings  # по требованию, см. docstring

    return findings


def _harness_config() -> ModuleType:
    """Модуль настроек проекта `tools/harness_config.py` (H-104).

    Загружается по требованию — для видов `Q`, `PRD` и их ошибки: хуки доски,
    которые запускает системный python, этих номеров не выдают и настроек не читают."""
    tools = str(Path(__file__).resolve().parent)
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import harness_config  # по требованию, см. docstring

    return harness_config


def _same_dir(left: Path, right: Path) -> bool:
    try:
        return left.samefile(right)
    except OSError:
        return False


HARNESS_WIP_LIMIT = 2
"""Сколько несли́тых в `main` веток харнесса `h/…` допустимо до нового разбора.

Решение владельца 29 ноября 2026 (H-071; docs/research/2026-11-29-vision-gap.md,
§7): в тот день в дереве стояли шесть несли́тых веток харнесса, каждая — свой
скрипт слияния. На пределе `queue` закрывает очередь, `/harness-drain` не
начинает следующую карточку. Число — решение владельца, агент его не меняет."""

HARNESS_REF_PREFIX = "refs/heads/h/"
"""Ветки харнесса. Ветки `t/`, `d/`, `m/` предел не считает (H-071, п. 5)."""

QUEUE_CLOSED_EXIT = 1
"""Код выхода `queue` при закрытой очереди; 2 занят неверным вызовом."""


@dataclass(frozen=True)
class HarnessTip:
    """Вершина несли́тых веток харнесса: одна или несколько веток на одном коммите."""

    sha: str
    branches: tuple[str, ...]

    def describe(self) -> str:
        if len(self.branches) == 1:
            return self.branches[0]
        names = ", ".join(self.branches[:-1]) + f" и {self.branches[-1]}"
        return f"{names} — общая вершина {self.sha[:7]}"


@dataclass(frozen=True)
class BranchInMain:
    """Коммиты ветки от merge-base с `main`, кроме коммитов слияния (H-137).

    `copied` — найдены в `main` копией, `missing` — не найдены никак; коммиты,
    ставшие предками `main`, сюда не попадают вовсе.
    """

    copied: tuple[str, ...]
    missing: tuple[str, ...]

    @property
    def merged(self) -> bool:
        """Вся работа ветки в `main` — родством или копиями."""
        return not self.missing


def branch_in_main(root: Path, rev: str, main: str = MAIN_REF) -> BranchInMain:
    """Есть ли в `main` каждый коммит ветки `rev`: родством или копией (H-137).

    Копия — коммит `main` после merge-base с тем же patch-id (`git cherry`)
    или с той же парой «дата автора + первая строка сообщения». Cherry-pick
    сохраняет обе, в том числе перенос с разрешённым контекстом, у которого
    patch-id расходится (F-227: ветки h/121 и h/124 закрыли очередь, хотя
    вошли в `main` волной 5 M-Harness2). Номер задачи в заголовке без даты
    автора доказательством не служит: два `feat(T-148)` — обычное дело.

    Коммиты слияния ветки в сравнении не участвуют: копии у них нет, работа
    ветки — в коммитах, которые они сводят. Один признак на доску (предел
    очереди харнесса, H-071) и на уборку worktree (H-065). Git не ответил —
    `_GitUnavailableError`, не молчаливое «слита».
    """
    equal_patch = {
        line[2:].strip()
        for line in _git(root, "cherry", main, rev).splitlines()
        if line.startswith("- ")
    }
    # Обе стороны симметричной разности одним вызовом: `<` — `main` после
    # merge-base, `>` — ветка. Дата `raw` — секунды и пояс, как их хранит коммит.
    listing = _git(
        root,
        "log",
        "--left-right",
        "--no-merges",
        "--date=raw",
        "--format=%m%x00%H%x00%ad%x00%s",
        f"{main}...{rev}",
    )
    in_main: set[tuple[str, str]] = set()
    branch: list[tuple[str, tuple[str, str]]] = []
    for line in listing.splitlines():
        fields = line.split("\0")
        if len(fields) != 4:
            continue
        side, sha, date, subject = fields
        if side == "<":
            in_main.add((date, subject))
        elif side == ">":
            branch.append((sha, (date, subject)))
    copied: list[str] = []
    missing: list[str] = []
    for sha, key in reversed(branch):
        (copied if sha in equal_patch or key in in_main else missing).append(sha)
    return BranchInMain(copied=tuple(copied), missing=tuple(missing))


class Board:
    """Доска в каталоге `base`; `root` — корень репозитория для сканов номеров."""

    def __init__(self, base: Path = DEFAULT_BASE, root: Path = ROOT) -> None:
        self.base = base
        self.root = root
        self.sessions_dir = base / "sessions"
        self.reservations_dir = base / "reservations"
        self.journal_path = base / "journal.jsonl"

    # --- файлы сессий -------------------------------------------------------

    def _session_path(self, session_id: str) -> Path:
        safe = re.sub(r"[^A-Za-z0-9_-]", "_", session_id)
        return self.sessions_dir / f"{safe}.json"

    def _read_session(self, path: Path) -> dict[str, object] | None:
        try:
            data: object = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _write_session(self, session_id: str, record: dict[str, object]) -> None:
        self.sessions_dir.mkdir(parents=True, exist_ok=True)
        path = self._session_path(session_id)
        # Атомарно: файл читают чужие процессы, полузаписанный JSON недопустим.
        tmp = path.with_suffix(f".{int(time.time() * 1000) % 100000}.tmp")
        tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)

    def _load(self, session_id: str) -> dict[str, object]:
        record = self._read_session(self._session_path(session_id))
        if record is None or record.get("session_id") != session_id:
            record = {
                "session_id": session_id,
                "started": time.time(),
                "heartbeat": time.time(),
                "task": None,
                "touched": {},
                "closed": False,
                "seen_digest": "",
            }
        return record

    def _info(self, record: dict[str, object]) -> SessionInfo:
        raw_touched = record.get("touched")
        touched: dict[str, float] = {}
        if isinstance(raw_touched, dict):
            for key, value in raw_touched.items():
                if isinstance(key, str) and isinstance(value, int | float):
                    touched[key] = float(value)
        heartbeat = record.get("heartbeat")
        task = record.get("task")
        transcript = record.get("transcript")
        return SessionInfo(
            session_id=str(record.get("session_id", "")),
            heartbeat=float(heartbeat) if isinstance(heartbeat, int | float) else 0.0,
            task=task if isinstance(task, str) and task else None,
            touched=touched,
            closed=bool(record.get("closed", False)),
            transcript=transcript if isinstance(transcript, str) and transcript else None,
            waiting=_waiting_of(record),
            order=_entry_of(record, "order"),
            reply=_entry_of(record, "reply"),
            order_missing=_text_of(record, "order_missing"),
        )

    def session(self, session_id: str) -> SessionInfo:
        """Снимок одной сессии; файла нет — пустая запись (как у `_load`)."""
        return self._info(self._load(session_id))

    def note_order(
        self,
        session_id: str,
        *,
        order: dict[str, object] | None = None,
        reply: dict[str, object] | None = None,
        missing: str | None = None,
    ) -> None:
        """Записать поручение владельца, реплику или причину их отсутствия (H-140).

        Новое поручение сбрасывает прежнюю реплику и причину: реплика
        относится к поручению, после которого прозвучала.
        """
        record = self._load(session_id)
        if order is not None:
            record["order"] = order
            record.pop("reply", None)
            record.pop("order_missing", None)
        if reply is not None:
            record["reply"] = reply
        if missing is not None and order is None:
            record["order_missing"] = missing
        record["heartbeat"] = time.time()
        self._write_session(session_id, record)

    # --- жизненный цикл -----------------------------------------------------

    def register(self, session_id: str) -> None:
        record = self._load(session_id)
        record["heartbeat"] = time.time()
        record["closed"] = False
        self._write_session(session_id, record)
        self._purge()

    def heartbeat(self, session_id: str) -> None:
        record = self._load(session_id)
        record["heartbeat"] = time.time()
        self._write_session(session_id, record)

    def note_task(self, session_id: str, task: str) -> None:
        record = self._load(session_id)
        if record.get("task") != task:
            record["task"] = task
            self.say(session_id, f"работает над {task}")
        record["heartbeat"] = time.time()
        self._write_session(session_id, record)

    def touch(self, session_id: str, file_path: str) -> None:
        record = self._load(session_id)
        raw_touched = record.get("touched")
        touched = dict(raw_touched) if isinstance(raw_touched, dict) else {}
        touched[self.relative(file_path)] = time.time()
        if len(touched) > TOUCH_LIMIT:
            oldest = sorted(touched, key=lambda key: float(touched[key]))
            for key in oldest[: len(touched) - TOUCH_LIMIT]:
                del touched[key]
        record["touched"] = touched
        record["heartbeat"] = time.time()
        self._write_session(session_id, record)

    def note_transcript(self, session_id: str, transcript: str) -> None:
        """Запомнить путь стенограммы сессии; запись — только при смене пути."""
        record = self._load(session_id)
        if record.get("transcript") == transcript:
            return
        record["transcript"] = transcript
        self._write_session(session_id, record)

    # --- флаги «нужен владелец» (H-117) --------------------------------------

    def set_waiting(
        self,
        session_id: str,
        agent_id: str | None,
        kind: str,
        *,
        event: str,
        detail: str = "",
        extra: dict[str, object] | None = None,
    ) -> None:
        """Поставить флаг на главной нити (`agent_id` пуст) или на субагенте.

        Флаг того же вида не сбрасывает `since`: `PermissionRequest` и
        `Notification` с `permission_prompt` приходят на один и тот же запрос,
        и второй не должен омолаживать ожидание. Пустое пояснение не затирает
        прежнее. Другой вид — новый флаг: простой после отказа в разрешении
        сменяет «ждёт подтверждения» на «ждёт ответа». `extra` — поля по
        умолчанию (H-143, `board_unblock.default_fields`): поле, уже записанное
        ждущим хуком, не затирается.
        """
        if kind not in WAITING_LABELS:
            raise ValueError(f"неизвестный вид флага: {kind!r}")
        record = self._load(session_id)
        waiting = dict(_waiting_of(record))
        key = agent_id or SESSION_FLAG_KEY
        flat = " ".join(detail.split())
        if len(flat) > WAITING_DETAIL_CHARS:
            flat = flat[: WAITING_DETAIL_CHARS - 1] + "…"
        previous = waiting.get(key)
        now = time.time()
        if previous is not None and previous.get("kind") == kind:
            entry = dict(previous)
            entry["event"] = event
            if flat:
                entry["detail"] = flat
        else:
            entry = {"kind": kind, "since": now, "event": event, "detail": flat}
        for name, value in (extra or {}).items():
            entry.setdefault(name, value)
        waiting[key] = entry
        record["waiting"] = waiting
        record["heartbeat"] = now
        self._write_session(session_id, record)

    def clear_waiting(
        self,
        session_id: str,
        *,
        agent_id: str | None = None,
        everything: bool = False,
    ) -> bool:
        """Снять флаги сессии; запись файла — только если что-то снято.

        * `everything` — все флаги сессии (`UserPromptSubmit`: владелец ответил);
        * без `agent_id` — флаг главной нити любого вида (`PostToolUse` главной
          нити: она работает, значит, не ждёт);
        * с `agent_id` — флаг этого субагента и флаг главной нити вида «ждёт
          подтверждения»: вход `PermissionRequest` субагента мог прийти без
          `agent_id` (допущение 1 вехи M-Harness2), и тогда флаг стоял на
          сессии. «Ждёт ответа» главной нити `PostToolUse` фонового субагента не
          снимает: владелец ещё не ответил.
        """
        record = self._read_session(self._session_path(session_id))
        if record is None or record.get("session_id") != session_id:
            return False
        waiting = dict(_waiting_of(record))
        if not waiting:
            return False
        if everything:
            drop = set(waiting)
        elif agent_id is None:
            drop = {SESSION_FLAG_KEY} & set(waiting)
        else:
            drop = {agent_id} & set(waiting)
            main = waiting.get(SESSION_FLAG_KEY)
            if main is not None and main.get("kind") == WAITING_PERMISSION:
                drop.add(SESSION_FLAG_KEY)
        if not drop:
            return False
        for key in drop:
            del waiting[key]
        record["waiting"] = waiting
        self._write_session(session_id, record)
        return True

    # --- ожидание ответа с доски (H-143) -------------------------------------

    def session_record(self, session_id: str) -> dict[str, object] | None:
        """Запись сессии с диска; чужая или битая — `None`."""
        record = self._read_session(self._session_path(session_id))
        if record is None or record.get("session_id") != session_id:
            return None
        return record

    def set_field(self, session_id: str, name: str, value: object) -> None:
        """Записать поле файла сессии; `None` — убрать поле."""
        record = self._load(session_id)
        if value is None:
            record.pop(name, None)
        else:
            record[name] = value
        self._write_session(session_id, record)

    def annotate_waiting(self, session_id: str, key: str, fields: dict[str, object]) -> bool:
        """Дописать поля флага `key` поверх прежних; флага нет — ложь, без записи."""
        record = self.session_record(session_id)
        if record is None:
            return False
        waiting = dict(_waiting_of(record))
        if key not in waiting:
            return False
        waiting[key] = {**waiting[key], **fields}
        record["waiting"] = waiting
        self._write_session(session_id, record)
        return True

    def close(self, session_id: str) -> None:
        record = self._load(session_id)
        record["closed"] = True
        self._write_session(session_id, record)

    def _purge(self) -> None:
        now = time.time()
        for path in self.sessions_dir.glob("*.json"):
            record = self._read_session(path)
            info = self._info(record) if record is not None else None
            if info is None or info.closed or now - info.heartbeat > PURGE_SECONDS:
                with contextlib.suppress(OSError):
                    path.unlink()

    def relative(self, file_path: str) -> str:
        try:
            return Path(file_path).resolve().relative_to(self.root.resolve()).as_posix()
        except (OSError, ValueError):
            return file_path.replace("\\", "/")

    # --- чтение доски -------------------------------------------------------

    def others(self, session_id: str) -> list[SessionInfo]:
        now = time.time()
        result: list[SessionInfo] = []
        if not self.sessions_dir.exists():
            return result
        for path in sorted(self.sessions_dir.glob("*.json")):
            record = self._read_session(path)
            if record is None:
                continue
            info = self._info(record)
            if info.session_id != session_id and info.is_live(now):
                result.append(info)
        return result

    def conflicts(self, session_id: str, file_path: str) -> list[tuple[SessionInfo, float]]:
        """Живые чужие сессии, трогавшие файл, с моментом последней правки."""
        target = self.relative(file_path).casefold()
        found: list[tuple[SessionInfo, float]] = []
        for info in self.others(session_id):
            for touched_path, ts in info.touched.items():
                if touched_path.casefold() == target:
                    found.append((info, ts))
        return found

    def digest(self, session_id: str) -> str | None:
        """Сводка о чужих живых сессиях; None, когда сообщать нечего."""
        others = self.others(session_id)
        if not others:
            return None
        now = time.time()
        lines = [f"Доска сессий: кроме этой, в дереве активны ещё {len(others)}."]
        for info in others:
            fresh = sorted(info.touched.items(), key=lambda item: item[1], reverse=True)
            files = ", ".join(path for path, _ in fresh[:DIGEST_FILES]) or "пока ничего"
            task = info.task or "задача не объявлена"
            lines.append(
                f"- [{info.short_id}] {task}, активность {ago(now, info.heartbeat)}; файлы: {files}"
            )
        journal = self.journal_tail(JOURNAL_TAIL, exclude_session=session_id)
        for entry in journal:
            lines.append(f"- журнал [{entry.get('short_id', '?')}]: {entry.get('text', '')}")
        lines.append(
            "Перед правкой перечисленных файлов перечитать их с диска; номера F/T/H "
            "занимать только через `python tools/board.py reserve`."
        )
        return "\n".join(lines)

    def digest_if_changed(self, session_id: str) -> str | None:
        """Сводка, только если она изменилась с прошлого показа этой сессии."""
        text = self.digest(session_id)
        record = self._load(session_id)
        seen = record.get("seen_digest", "")
        current = text or ""
        if current == seen:
            return None
        record["seen_digest"] = current
        self._write_session(session_id, record)
        return text

    # --- журнал -------------------------------------------------------------

    def say(self, session_id: str, text: str) -> None:
        self.base.mkdir(parents=True, exist_ok=True)
        entry = {"ts": time.time(), "session": session_id, "text": text}
        with self.journal_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def journal_tail(self, count: int, exclude_session: str | None = None) -> list[dict[str, str]]:
        if not self.journal_path.exists():
            return []
        entries: list[dict[str, str]] = []
        try:
            lines = self.journal_path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        for line in lines:
            try:
                data: object = json.loads(line)
            except ValueError:
                continue
            if not isinstance(data, dict):
                continue
            session = str(data.get("session", ""))
            if exclude_session is not None and session == exclude_session:
                continue
            entries.append({"short_id": session[:8], "text": str(data.get("text", ""))})
        return entries[-count:]

    # --- резервирование номеров ---------------------------------------------

    def reserve(self, kind: str, session_id: str = "cli") -> str:
        """Атомарно занять следующий свободный номер F-NNN / T-XXX / H-XXX / Q-NNN / PRD-NNN.

        Скан репозитория (дерево, все worktree, все локальные ветки — H-066) даёт
        занятые номера, маркеры в reservations/ — занятые, но ещё не дошедшие до
        `main`. Создание маркера через `open(..., "x")` атомарно, поэтому два
        одновременных вызова получают разные номера.

        `Q` (H-108) занят, если на ветке, в дереве или в worktree есть файл
        `Q-NNN-*.md` в каталоге реестра из настроек проекта; нет настроек —
        `harness_config.ConfigError`, а не скан наугад. `PRD` (H-154) — так же,
        по каталогам `PRD-NNN-<slug>/` в каталоге `[prd] dir`; ключ не задан —
        `ConfigError`.
        """
        if kind not in KINDS:
            raise ValueError(f"неизвестный вид номера {kind!r}: ожидается F, T, H, Q или PRD")
        self.reservations_dir.mkdir(parents=True, exist_ok=True)
        taken, in_main = self._occupancy(kind)
        self._drop_stale_reservations(kind, in_main)
        candidate = max(taken, default=0) + 1
        while True:
            number = f"{kind}-{candidate:03d}"
            marker = self.reservations_dir / number
            try:
                with marker.open("x", encoding="utf-8") as handle:
                    handle.write(f"{session_id} {time.time()}\n")
            except FileExistsError:
                candidate += 1
                continue
            self.say(session_id, f"занят номер {number}")
            return number

    def _occupancy(self, kind: str) -> tuple[set[int], set[int]]:
        """Занятые номера вида `kind` и те из них, что уже видны в `main`.

        Занятость (H-066, находка F-170) — объединение: текущее дерево, рабочие
        каталоги всех worktree (незакоммиченное тоже), все локальные ветки
        `refs/heads/*`. Одно дерево не годится: номер, закоммиченный на ветку,
        исчезает из дерева при переключении на `main`.

        Второе множество решает судьбу маркеров: маркер снимается, только когда
        номер в `main` — оттуда он уже никуда не денется. Без ветки `main` маркеры
        не снимаются вовсе (лишний маркер лишь пропускает номер).

        Без git (не репозиторий, нет исполняемого файла, отказ команды) — прежнее
        поведение по одному дереву и строка предупреждения в stderr: откат к
        слабой проверке не должен быть молчаливым.
        """
        paths = self._kind_paths(kind)
        tree = _scan_dir(self.root, kind, paths)
        try:
            branches, in_main, worktrees = self._git_occupancy(kind)
        except _GitUnavailableError as error:
            print(
                f"доска: git недоступен ({error}) — номера {kind} сверены только с "
                f"деревом {self.root}, ветки и worktree не проверены",
                file=sys.stderr,
            )
            return tree, tree
        taken = tree | branches
        for path in worktrees:
            taken |= _scan_dir(path, kind, paths)
        return taken, in_main

    def _kind_paths(self, kind: str) -> tuple[str, ...]:
        """Где записан номер вида `kind`: пути от корня дерева.

        `Q` и `PRD` — каталоги из настроек проекта (H-104, H-154): модуль
        настроек грузится только здесь, хуки с прочими видами его не трогают."""
        if kind not in CONFIG_KINDS:
            return _GIT_PATHS[kind]
        config = _harness_config().load(self.root)
        if kind == "Q":
            return (config.registry.dir,)
        if not config.prd.dir:
            raise _harness_config().ConfigError(
                f"{_harness_config().CONFIG_RELATIVE}: не задан [prd] dir — номер PRD "
                f"сверять не с чем"
            )
        return (config.prd.dir,)

    def _git_occupancy(self, kind: str) -> tuple[set[int], set[int], list[Path]]:
        """Номера на всех локальных ветках, номера в `main`, каталоги других worktree.

        Четыре вызова git при любом числе веток: список worktree, `for-each-ref`,
        `cat-file --batch-check` (идентификаторы путей на каждой ветке) и
        `cat-file --batch` (содержимое уникальных объектов). Ветки по большей
        части делят одни и те же объекты, поэтому журнал находок читается не по
        разу на ветку, а по разу на версию. Для `F` — ещё два: перечень частей
        журнала в `docs/` каждой ветки (`_journal_paths`, H-153).
        """
        worktrees = self._other_worktrees()
        heads: list[tuple[str, str]] = []
        refs = _git(self.root, "for-each-ref", "--format=%(objectname) %(refname)", "refs/heads")
        for line in refs.splitlines():
            oid, _, ref = line.partition(" ")
            if oid and ref:
                heads.append((oid, ref))
        paths = self._kind_paths(kind)
        per_head = self._journal_paths(heads) if kind == "F" else {}
        requests = [f"{oid}:{path}" for oid, _ in heads for path in per_head.get(oid, paths)]
        located: dict[str, tuple[str, str]] = {}
        if requests:
            answer = _git(self.root, "cat-file", "--batch-check", stdin="\n".join(requests) + "\n")
            for request, line in zip(requests, answer.splitlines(), strict=True):
                fields = line.split()
                if len(fields) == 3 and fields[1] in ("tree", "blob"):
                    located[request] = (fields[0], fields[1])
        contents = _git_objects(self.root, {oid for oid, _ in located.values()})
        branches: set[int] = set()
        in_main: set[int] = set()
        for oid, ref in heads:
            numbers: set[int] = set()
            for path in per_head.get(oid, paths):
                found = located.get(f"{oid}:{path}")
                if found is None:
                    continue
                object_id, object_type = found
                data = contents[object_id]
                if object_type == "tree":
                    numbers |= _numbers_in_names(kind, _tree_names(data, len(object_id) // 2))
                else:
                    numbers |= _numbers_in_text(path, data.decode("utf-8", errors="replace"))
            branches |= numbers
            if ref == MAIN_REF:
                in_main = numbers
        return branches, in_main, worktrees

    def _journal_paths(self, heads: list[tuple[str, str]]) -> dict[str, tuple[str, ...]]:
        """Части журнала находок на каждой вершине: имена из каталога `docs/` ветки.

        Ветка до разделения журнала (H-153) знает только `docs/FINDINGS.md`;
        ветка, закрывшая новую часть, — и её: перечень берётся с самой ветки.
        Каталог записей `docs/findings/` (H-190) добавляется всегда: нет его на
        ветке — `cat-file` его не найдёт, и номера оттуда не придут."""
        oids = sorted({oid for oid, _ in heads})
        if not oids:
            return {}
        findings = _findings()
        requests = [f"{oid}:{findings.DOCS_DIR}" for oid in oids]
        answer = _git(self.root, "cat-file", "--batch-check", stdin="\n".join(requests) + "\n")
        trees: dict[str, str] = {}
        for oid, line in zip(oids, answer.splitlines(), strict=True):
            fields = line.split()
            if len(fields) == 3 and fields[1] == "tree":
                trees[oid] = fields[0]
        contents = _git_objects(self.root, set(trees.values()))
        result: dict[str, tuple[str, ...]] = {}
        for oid, tree in trees.items():
            names = _tree_names(contents[tree], len(tree) // 2)
            journal = findings.sort_names([n for n in names if findings.is_journal_name(n)])
            # Каталог записей — деревом: номера из имён `F-NNN.md` (H-190).
            result[oid] = (
                *(f"{findings.DOCS_DIR}/{name}" for name in journal),
                findings.RECORDS_DIR,
            )
        return result

    def _other_worktrees(self) -> list[Path]:
        """Каталоги worktree репозитория, кроме `self.root`; root обязан быть одним из них.

        Корень, не совпавший ни с одним worktree (например, подкаталог чужого
        репозитория), — отказ git: ветки того репозитория к доске не относятся.
        """
        listing = _git(self.root, "worktree", "list", "--porcelain", "-z")
        found: list[Path] = []
        is_root = False
        for line in listing.split("\0"):
            if not line.startswith("worktree "):
                continue
            path = Path(line[len("worktree ") :])
            if _same_dir(path, self.root):
                is_root = True
            elif path.is_dir():
                found.append(path)
        if not is_root:
            raise _GitUnavailableError(f"{self.root} не корень рабочего дерева репозитория")
        return found

    def _drop_stale_reservations(self, kind: str, in_main: set[int]) -> None:
        """Маркер, чей номер уже в `main`, своё отработал.

        Номер, видный лишь в дереве или на ветке, маркер ещё держит: дерево
        переключат, ветку могут бросить или переименовать (F-170).
        """
        for marker in self.reservations_dir.glob(f"{kind}-*"):
            suffix = marker.name.split("-", 1)[-1]
            if suffix.isdigit() and int(suffix) in in_main:
                with contextlib.suppress(OSError):
                    marker.unlink()

    # --- очередь харнесса (H-002) и её предел (H-071) -------------------------

    def unmerged_harness_tips(self) -> list[HarnessTip]:
        """Несли́тые в `main` ветки харнесса `h/…`, сгруппированные по вершине.

        Отбор — как у `git branch --no-merged main`: все локальные ветки, в том
        числе взятые в worktree, — минус ветки, вся работа которых вошла в
        `main` копиями (`branch_in_main`, H-137: перенос волной cherry-pick'ом
        родства не даёт). Ветки на одном коммите — одна группа (H-071,
        п. 4): у них одна вершина, владелец сливает их одним скриптом. Порядок —
        по имени первой ветки группы.

        Git не ответил (не репозиторий, нет ветки `main`, корень доски не корень
        рабочего дерева) — `_GitUnavailableError`: счёт неизвестен, и решать,
        открыта ли очередь, вызывающему, а не молчаливому нулю.
        """
        toplevel = _git(self.root, "rev-parse", "--show-toplevel").strip()
        if not _same_dir(Path(toplevel), self.root):
            raise _GitUnavailableError(f"{self.root} не корень рабочего дерева репозитория")
        listing = _git(
            self.root,
            "for-each-ref",
            f"--no-merged={MAIN_REF}",
            "--format=%(objectname) %(refname)",
            "refs/heads",
        )
        by_tip: dict[str, list[str]] = {}
        merged_tips: dict[str, bool] = {}
        for line in listing.splitlines():
            oid, _, ref = line.partition(" ")
            if not oid or not ref.startswith(HARNESS_REF_PREFIX):
                continue
            if oid not in merged_tips:
                merged_tips[oid] = branch_in_main(self.root, oid).merged
            if merged_tips[oid]:
                continue
            by_tip.setdefault(oid, []).append(ref[len("refs/heads/") :])
        tips = [HarnessTip(sha=oid, branches=tuple(sorted(names))) for oid, names in by_tip.items()]
        return sorted(tips, key=lambda tip: tip.branches)

    def queued_cards(self) -> list[Path]:
        """H-карточки со статусом «в очереди» — работа для агента харнесса."""
        queued: list[Path] = []
        for path in sorted((self.root / "tasks").glob("H-*.md")):
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            if any(QUEUED_STATUS_RE.match(line.strip()) for line in text.splitlines()):
                queued.append(path)
        return queued


# --- CLI ---------------------------------------------------------------------

USAGE = """Доска сессий. Команды:

  reserve F|T|H|Q|PRD атомарно выдать следующий свободный номер (Q — реестр
                  решений, H-108; PRD — PRD харнесса 3.0, H-154)
  say "текст"     запись в журнал для параллельных сессий
  status          сводка по живым сессиям и хвост журнала
  queue           H-карточки в очереди агента харнесса; код 1 — очередь
                  закрыта пределом несли́тых веток h/ (H-071)
  wait [Q-NNN] [пояснение]  сессия ждёт ответа владельца с доски: хук Stop
                  продолжит её с ответом, не дожидаясь ввода (H-143)
"""


def queue(board: Board) -> int:
    """Очередь харнесса и строка предела (H-071); код 0 — разбор можно начинать.

    Очередь печатается и при закрытии: владелец видит, что ждёт слияния веток.
    Счёт веток неизвестен (git не ответил) — очередь закрыта с причиной: молча
    открыть её значило бы снять предел.
    """
    cards = board.queued_cards()
    if not cards:
        print("очередь харнесса пуста")
    for path in cards:
        print(path.relative_to(board.root).as_posix())
    try:
        tips = board.unmerged_harness_tips()
    except _GitUnavailableError as error:
        print(
            f"очередь закрыта: предел несли́тых веток харнесса не проверен ({error}) — "
            "счёт веток h/ без git неизвестен"
        )
        return QUEUE_CLOSED_EXIT
    listing = "; ".join(tip.describe() for tip in tips)
    if len(tips) >= HARNESS_WIP_LIMIT:
        print(f"очередь закрыта: несли́тых веток харнесса {len(tips)} ({listing}) — сначала слияние")
        return QUEUE_CLOSED_EXIT
    if tips:
        print(f"несли́тых веток харнесса {len(tips)} из {HARNESS_WIP_LIMIT} ({listing})")
    return 0


def wait_command(board: Board, args: list[str]) -> int:
    """`wait [Q-NNN] [пояснение]` — объявить ожидание ответа с доски (H-143).

    Сессию называет `CLAUDE_CODE_SESSION_ID` (Claude Code задаёт его процессам
    сессии): без него объявлять некому."""
    import board_unblock

    session_id = os.environ.get("CLAUDE_CODE_SESSION_ID", "").strip()
    if not session_id:
        print("ожидание не объявлено: нет CLAUDE_CODE_SESSION_ID — команда для сессии Claude Code")
        return 2
    question = args[0].upper() if args and args[0].upper().startswith("Q-") else None
    note = " ".join(args[1:] if question else args)
    try:
        print(board_unblock.declare(board, session_id, question, note))
    except ValueError as error:
        print(error)
        return 2
    return 0


def main(argv: list[str], board: Board | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    board = board if board is not None else Board()
    command = argv[0] if argv else "status"
    if command == "reserve" and len(argv) >= 2:
        try:
            print(board.reserve(argv[1].upper()))
        except ValueError as error:
            print(error)
            return 2
        except _harness_config().ConfigError as error:
            print(f"номер {argv[1].upper()} не выдан: {error}")
            return 1
        return 0
    if command == "say" and len(argv) >= 2:
        board.say("cli", " ".join(argv[1:]))
        return 0
    if command == "status":
        text = board.digest("__status__")
        print(text if text else "живых сессий на доске нет")
        return 0
    if command == "queue":
        return queue(board)
    if command == "wait":
        return wait_command(board, argv[1:])
    print(USAGE)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
