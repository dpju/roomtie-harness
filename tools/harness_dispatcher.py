"""Диспетчер харнесса 3.0: запуск ролей по статусам PRD, аренды, перезапуск, пауза (H-169).

Проект — `docs/harness3/architecture.md`, раздел «Диспетчер». Эпизод: в 2.0
владелец сам открывал координатора каждой волны; автосмена координатора
интерактивными окнами не стала автономной — окна спрашивали о доверии
каталогу и теряли субагентов (ADR-0056, выключена H-149). Здесь роли — `claude
-p`, а процесс ведёт скрипт по статусам PRD в файлах.

    python tools/harness_dispatcher.py run [--once]
        цикл: опрос раз в `[harness3] poll_seconds` или по толчку
        (`poke_file`, его трогает `prd.py move`). Один экземпляр — блокировка
        ОС на файле; второй выходит сразу с кодом 3.
    python tools/harness_dispatcher.py status
        аренды: работа, роль, процесс, жив ли, сбои; пауза.
    python tools/harness_dispatcher.py pause | resume
        флаг паузы (`pause_file`): новых сессий нет, начатые доходят.
    python tools/harness_dispatcher.py restart <ключ аренды>
        снять остановку аренды после `MAX_FAILURES` сбоев (H-195): `stopped`
        снят, сбои обнулены, строка в журнал диспетчера и `owner-actions.jsonl`,
        толчок диспетчеру. Живой процесс или неизвестный ключ — отказ, код 1.
    python tools/harness_dispatcher.py install [--dry-run] [--python PATH] | uninstall
        задание Планировщика Windows «при входе пользователя» (H-171): сервер
        доски с диспетчером в процессе (`board_server.py --dispatcher`) из
        основного дерева — из worktree команда ставит задание его основного
        дерева; без предела времени, перезапуск при сбое через минуту.

## Автозапуск (H-171)

Диспетчер живёт потоком в процессе сервера доски (`start_thread`): доска,
ввод владельца и запуск ролей — один процесс. Поднимают его задание
Планировщика (`install`) и страховка — хук `SessionStart`
(`tools/hooks/dispatcher_watch.py`): метка живости старше `STALE_SECONDS` —
сервер с диспетчером фоном; живой — ничего. Живость и пауза — `liveness`
(раздел доски «Диспетчер»). `[harness3] prevent_sleep = true` — запрет сна
Windows, пока есть аренда с процессом (`SleepGuard`).

## События и действия (таблица проекта)

| Событие | Действие |
| --- | --- |
| IDEA, этап «проверка» | тимлид (дизайн) |
| R4D, «Запуск: сразу», есть место | R4D → IN PROGRESS в ветке PRD, тимлид; по `ORDER` |
| IN PROGRESS без аренды (возврат из QA) | тимлид (реализация) |
| QA | `merge_queue.plan`: `CHECK` — тестировщик на пачку; `WAIT`/`EMPTY` — ничего |
| READY с «Автодеплой: да» | SCM-инженер; тестировщика при живом SCM не запускаем и наоборот |
| сессия умерла, статус не сдвинулся | перезапуск; третий сбой — действие владельцу |
| PRD перешёл в READY, PROD, REJECTED | сообщение продакту в ящик |

**Статус PRD** — из `prd.md` дерева и из несли́той ветки `p/PRD-NNN` (статус
PRD в работе живёт в ветке, F-253): берётся дальний по ходу статус
(`prd.PROGRESS`); REJECTED дерева — всегда он. Читается одной функцией
`prd.effective_docs` (H-180) — ею же считает места тимлидов условие
`prd.py move` (F-259); диспетчер считает их по тому же статусу и арендам.

**Аренда** — файл `<leases_dir>/<работа>.json`: PRD, роль, номер процесса,
статусы PRD на запуске, число сбоев. Работа — пара «PRD + роль» у тимлида,
`merge-queue.tester` у тестировщика (очередь одна) и `deploy.scm` у
SCM-инженера. После своего перезапуска диспетчер читает аренды и не запускает
вторую сессию, пока процесс аренды жив. Процесс умер, статус сдвинулся —
работа сделана, аренда снимается. Не сдвинулся — сбой: перезапуск той же
командой; на `MAX_FAILURES`-м сбое — строка в `owner-actions.jsonl` (её
покажет доска, H-172) и сообщение продакту; аренда остаётся остановленной,
пока статус PRD не сдвинется или владелец не снимет остановку командой
`restart` (H-195) — файлы аренд руками не удаляются.

**Причина выхода** (H-194, F-274). Сессия умерла без сдвига статуса —
диспетчер читает хвост её журнала запуска после последней отметки запуска
(`launch_detached` пишет `--- <время> <команда>`) и относит выход к одному из:

* **среда** — `ENV_PATTERNS`: «API Error» с HTTP 403/429/5xx, обрыв
  соединения (ENOTFOUND, ECONNRESET, …), «overloaded», исчерпанный лимит.
  Не сбой роли: `failures` не растёт, аренда получает `env_down_since`, а
  расписание повтора — общее на среду (файл `ENV_NAME` в каталоге
  диспетчера, `EnvState`): паузы `[harness3] env_retry_minutes` (1, 5, 15,
  30 мин, дальше последняя) считаются по числу отказов подряд всех аренд, не
  каждой. Пока среда недоступна, в срок идёт одна проба (аренда, ждущая
  дольше всех), другие роли не запускаются; владельцу — одна строка «среда
  недоступна с …: <строка отказа>» и одна «среда вернулась».
  Среда вернулась, когда любая сессия сдвинула статус или вышла не по среде,
  либо проба живёт дольше первой паузы: отказ API до работы роли кончается
  за секунды (F-274);
* **ожидание** — `WAIT_MARKERS`: роль вышла с записанной причиной законного
  ожидания. Формат — строка итога сессии (она и попадает в журнал запуска)
  вида `<PRD>: QA, стоп — ждёт замка main` (замок держит слияние или деплой;
  строка очереди — `ждать: замок main держит …`) либо `<PRD>: QA, стоп — main
  сдвинулся …` (нужен новый заход от свежего `main`). Не сбой: аренда
  снимается без счёта, а новую сессию даёт таблица событий — после снятия
  замка (`merge_queue.plan` не `WAIT`) или сразу, свежим заданием;
* иное — сбой роли, как прежде.

**Сообщение продакту** — ящик `PRODUCT_BOX` (`tools/agent_mailbox.py`):
сессию продакта диспетчер по доске не различает, поэтому адрес постоянный.
Первый запуск без файла отметок только запоминает статусы — старые READY и
PROD не рассылаются.

Только stdlib (Р11 ADR-0059); пути — из `[harness3]` `.harness/config.toml`.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
import xml.sax.saxutils
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Final

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import agent_mailbox  # noqa: E402 — после пути `tools/`, как у прочих модулей
import harness_config  # noqa: E402
import main_lock  # noqa: E402
import merge_queue  # noqa: E402
import prd  # noqa: E402
import prd_branches  # noqa: E402
import prd_model as model  # noqa: E402
import quiet_children  # noqa: E402
import succession  # noqa: E402

ROOT = TOOLS.parent

EXIT_BUSY: Final = 3
"""Второй экземпляр: блокировка занята — выход сразу."""

MAX_FAILURES: Final = 3
"""Сбой — сессия умерла, статус не сдвинулся. Первый и второй — перезапуск,
третий — действие владельцу (карточка H-169, п. 5)."""

PRODUCT_BOX: Final = "product"
"""Ящик продакта: постоянный адрес вместо id сессии (см. docstring модуля)."""

SENDER: Final = "диспетчер"

LOCK_NAME: Final = "dispatcher.lock"
NOTIFIED_NAME: Final = "notified.json"
OWNER_ACTIONS_NAME: Final = "owner-actions.jsonl"
LOGS_NAME: Final = "logs"
ENV_NAME: Final = "env-down.json"
"""Файлы рядом с меткой живости (`heartbeat_file`): каталог диспетчера."""

LAUNCH_MARK: Final = "--- "
"""Начало отметки запуска в журнале работы: `--- <время> <команда>`."""

ENV_PATTERNS: Final[tuple[re.Pattern[str], ...]] = (
    # «API Error: … (HTTP 403)», «API Error: 429 {…}», «API Error: 529 … overloaded».
    re.compile(r"API Error\b.*\b(403|429|5\d\d)\b"),
    # Обрыв соединения: коды Node и текст Claude Code «Can't reach the API server».
    re.compile(
        r"\b(ENOTFOUND|ECONNRESET|ECONNREFUSED|ETIMEDOUT|EAI_AGAIN|EPIPE|ECONNABORTED)\b"
        r"|Can't reach the API server|fetch failed|socket hang up|Connection error",
        re.IGNORECASE,
    ),
    re.compile(r"overloaded", re.IGNORECASE),
    re.compile(
        r"usage limit|rate limit|limit reached|quota exceeded|hit your limit|out of credits",
        re.IGNORECASE,
    ),
)
"""Признаки выхода по среде в журнале запуска (H-194, п. 1); образцы — в тесте."""

WAIT_MARKERS: Final[tuple[str, ...]] = (
    "ждёт замка main",
    "замок main держит",
    "main сдвинулся",
)
"""Признаки законного ожидания в строке итога роли (H-194, п. 4; формат — docstring)."""

EXIT_ENV: Final = "среда"
EXIT_WAIT: Final = "ожидание"

LOG_TAIL_BYTES: Final = 65536
"""Сколько читать с конца журнала запуска: последний запуск — одна-две строки."""

ACTION_RESTART: Final = "restart"
"""`kind` записи `owner-actions.jsonl` о снятой остановке: доска не считает её ждущей."""

ACTION_BUILD_REFUSED: Final = "build-refused"
"""`kind` записи `owner-actions.jsonl` об отказе запуска тимлида (H-185, п. 2)."""

REFUSED_NAME: Final = "build-refused.json"
"""Отказы `start_build` по ключу работы: отпечаток вершины и файлов PRD, причина.
Тот же отпечаток на следующем опросе — тихий пропуск, не повтор."""

RESTART_COMMAND: Final = "python tools/harness_dispatcher.py restart {key}"
"""Команда снятия остановки — дословно в строке владельцу и на доске (H-195, п. 2)."""

DESIGN: Final = "дизайн"
BUILD: Final = "реализация"
TEST: Final = "очередь слияний"
DEPLOY: Final = "выкатка"

QUEUE_KEY: Final = "merge-queue.tester"
DEPLOY_KEY: Final = "deploy.scm"

NOTIFY_STATUSES: Final[frozenset[str]] = frozenset({model.READY, model.PROD, model.REJECTED})
REVIEW_STAGE: Final = model.STAGES[1]
LAUNCH_NOW: Final = model.LAUNCH_VALUES[0]
AUTODEPLOY_YES: Final = model.AUTODEPLOY_VALUES[0]


class DispatcherError(Exception):
    """Шаг диспетчера не исполним: причина для человека."""


# --- состояние PRD --------------------------------------------------------------------


@dataclass(frozen=True)
class PrdView:
    """Что диспетчер знает о PRD."""

    number: str
    title: str
    status: str
    stage: str = ""
    launch: str = ""
    autodeploy: str = ""

    @property
    def state(self) -> str:
        return f"{self.status} ({self.stage})" if self.status == model.IDEA else self.status


@dataclass(frozen=True)
class Snapshot:
    prds: Mapping[str, PrdView]
    order: tuple[str, ...]
    """Номера в порядке `ORDER`, затем прочие по номеру."""


def _view(number: str, doc: model.Document) -> PrdView:
    return PrdView(
        number=number,
        title=doc.lines.get(model.F_TITLE, ""),
        status=doc.status,
        stage=doc.lines.get(model.F_STAGE, "") if doc.status == model.IDEA else "",
        launch=doc.value(model.F_LAUNCH),
        autodeploy=doc.value(model.F_AUTODEPLOY),
    )


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def read_snapshot(root: Path) -> Snapshot:
    """Статусы PRD дерева `root` с поправкой на ветки `p/PRD-NNN` — через
    `prd.effective_docs`, своего чтения веток у диспетчера нет (H-180)."""
    docs = prd.effective_docs(root)
    numbers = prd.ordered(prd.order_numbers(root), docs)
    return Snapshot({n: _view(n, docs[n]) for n in numbers}, tuple(numbers))


# --- аренды ---------------------------------------------------------------------------


@dataclass
class Lease:
    """Аренда работы: кто её делает и что было на запуске."""

    key: str
    role: str
    kind: str
    prds: list[str]
    prompt: str
    pid: int
    started: float
    states: dict[str, str]
    """Статус каждого PRD работы на запуске (`PrdView.state`)."""
    failures: int = 0
    stopped: bool = False
    """Сбоев `MAX_FAILURES`: перезапуска нет, ждёт владельца."""
    env_down_since: float = 0.0
    """Первый выход по среде этой аренды (H-194); `0` — среда не мешала.
    Срок повтора — общий на среду (`EnvState`), не поле аренды."""
    cwd: str = ""
    """Рабочий каталог сессии роли (H-187, F-271): у тимлида реализации —
    worktree ветки PRD, и его стенограмма лежит в папке стенограмм этого
    каталога, не основного дерева. Пусто (аренда до H-187) — основное дерево."""

    @property
    def env_down(self) -> bool:
        return self.env_down_since > 0

    @property
    def subject(self) -> str:
        return self.prds[0] if len(self.prds) == 1 else ", ".join(self.prds)


def _lease_path(directory: Path, key: str) -> Path:
    return directory / f"{key}.json"


def any_live_lease(directory: Path) -> bool:
    """Есть аренда с процессом, не остановленная: PRD в работе (H-171, сон;
    H-187, снимок доски)."""
    return any(lease.pid and not lease.stopped for lease in read_leases(directory).values())


def read_leases(directory: Path) -> dict[str, Lease]:
    leases: dict[str, Lease] = {}
    if not directory.is_dir():
        return leases
    for path in sorted(directory.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        lease = Lease(**data)
        leases[lease.key] = lease
    return leases


def write_lease(directory: Path, lease: Lease) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    path = _lease_path(directory, lease.key)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(asdict(lease), ensure_ascii=False), encoding="utf-8", newline="\n"
    )
    temporary.replace(path)


def drop_lease(directory: Path, key: str) -> None:
    _lease_path(directory, key).unlink(missing_ok=True)


# --- причина выхода (H-194) -----------------------------------------------------------


def last_run_output(log: Path) -> str:
    """Вывод последнего запуска из журнала работы: хвост после отметки `LAUNCH_MARK`."""
    try:
        with log.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - LOG_TAIL_BYTES))
            text = handle.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    _, mark, tail = text.rpartition(f"\n{LAUNCH_MARK}")
    if not mark:
        return text
    return tail.split("\n", 1)[1] if "\n" in tail else ""


def exit_cause(output: str) -> tuple[str, str] | None:
    """(`EXIT_ENV` | `EXIT_WAIT`, строка-признак) по выводу сессии; `None` — сбой роли.

    Решает последняя строка с признаком: сессия, напечатавшая итог ожидания,
    дошла до конца; «API Error» последней строкой — она умерла на запросе."""
    for line in reversed(output.splitlines()):
        text = line.strip()
        if not text:
            continue
        if any(marker in text for marker in WAIT_MARKERS):
            return EXIT_WAIT, text
        if any(pattern.search(text) for pattern in ENV_PATTERNS):
            return EXIT_ENV, text
    return None


def _at(stamp: float) -> str:
    return datetime.fromtimestamp(stamp).isoformat(sep=" ", timespec="minutes")


@dataclass
class EnvState:
    """«Среда недоступна» — одно на диспетчер (файл `ENV_NAME`): с какого
    времени, какой строкой, сколько отказов подряд и когда следующая проба."""

    since: float
    line: str
    attempts: int
    retry_at: float


def read_env_state(home: Path) -> EnvState | None:
    try:
        data = json.loads((home / ENV_NAME).read_text(encoding="utf-8"))
        return EnvState(**data)
    except (OSError, ValueError, TypeError):
        return None


def write_env_state(home: Path, state: EnvState) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / ENV_NAME).write_text(
        json.dumps(asdict(state), ensure_ascii=False), encoding="utf-8", newline="\n"
    )


# --- запуск сессии --------------------------------------------------------------------

Launcher = Callable[[list[str], Mapping[str, str], Path, Path], int]
"""(команда, добавка к окружению, каталог, журнал) → номер процесса."""


ROLE_ENV_DROPPED: tuple[str, ...] = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
"""Переменные, которые роли не наследуют от диспетчера. Сессии ролей входят
через вход claude.ai (`~/.claude/.credentials.json`); ключ под именем
`ANTHROPIC_API_KEY` в окружении машины — ключ шлюза Caila для продукта (его
читают `.env` и адаптеры), и `claude -p` принимал его за свой: эпизод
17.12.2026 — диспетчер от Планировщика поднимал тестировщика трижды подряд с
«Invalid API key», пока та же команда из сессии работала."""


def role_environment(extra: Mapping[str, str]) -> dict[str, str]:
    """Окружение сессии роли: окружение диспетчера без `ROLE_ENV_DROPPED` плюс
    переменные роли (`HARNESS_ROLE`, `HARNESS_PRD`)."""
    return {
        **{key: value for key, value in os.environ.items() if key not in ROLE_ENV_DROPPED},
        **extra,
    }


def launch_detached(command: list[str], env: Mapping[str, str], cwd: Path, log: Path) -> int:
    """Сессия роли фоном: диспетчер её не ждёт; вывод — в журнал работы."""
    # Скрытая консоль, а не `DETACHED_PROCESS`: без консоли каждый `git` и
    # `python` сессии роли открывал бы своё окно (F-266).
    flags = quiet_children.BACKGROUND_FLAGS
    log.parent.mkdir(parents=True, exist_ok=True)
    # Дописывать, а не затирать: перезапуск после сбоя затёр бы вывод упавшей
    # сессии — единственный след причины сбоя (F-261).
    handle = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND)
    os.write(
        handle, f"\n--- {datetime.now().isoformat(timespec='seconds')} {command[0]}\n".encode()
    )
    try:
        process = subprocess.Popen(
            command,
            cwd=str(cwd),
            env=role_environment(env),
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=subprocess.STDOUT,
            close_fds=True,
            creationflags=flags,
        )
    finally:
        os.close(handle)
    return process.pid


def session_command(
    cli: str, root: Path, *, role: str, model_name: str, permission_mode: str, prompt: str
) -> list[str]:
    """`claude -p` роли. `--add-dir` принимает несколько каталогов — он первым,
    чтобы текст задания не ушёл в список каталогов."""
    return [
        cli,
        "--add-dir",
        str(root.parent),
        "--agent",
        role,
        "--permission-mode",
        permission_mode,
        "--model",
        model_name,
        "-p",
        prompt,
    ]


# --- один экземпляр -------------------------------------------------------------------


class InstanceLock:
    """Блокировка ОС на файле: держится, пока жив процесс; умер — снимает ОС."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._fd: int | None = None

    def acquire(self) -> bool:
        # Дескриптор ОС, а не файловый объект: файл замка не пишется, блокируется
        # первый байт (за концом пустого файла Windows блокировать разрешает).
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT)
        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return False
        self._fd = fd
        return True

    def release(self) -> None:
        fd, self._fd = self._fd, None
        if fd is None:
            return
        with contextlib.suppress(OSError):
            os.lseek(fd, 0, os.SEEK_SET)
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        os.close(fd)


# --- диспетчер ------------------------------------------------------------------------


@dataclass(frozen=True)
class Paths:
    leases: Path
    pause: Path
    heartbeat: Path
    poke: Path

    @property
    def home(self) -> Path:
        return self.heartbeat.parent

    @staticmethod
    def of(root: Path, settings: harness_config.Harness3Config) -> Paths:
        def at(relative: str) -> Path:
            return root.joinpath(*relative.split("/"))

        return Paths(
            at(settings.leases_dir),
            at(settings.pause_file),
            at(settings.heartbeat_file),
            at(settings.poke_file),
        )


@dataclass(frozen=True)
class Committed:
    """Состояние PRD в коммите, которое берёт тимлид: ветка (несли́тая
    `p/PRD-NNN`, иначе основная), её вершина и `prd.md` с вершины (`None` —
    PRD в коммите нет)."""

    branch: str
    tip: str
    doc: model.Document | None


def committed_prd(root: Path, number: str) -> Committed:
    """`prd.md` PRD с вершины его несли́той ветки, иначе с вершины основной
    (H-198: PRD живёт в ветке с заведения; H-185: R4D читается с вершины)."""
    head = prd.branch_docs(root).get(number)
    if head is not None:
        return Committed(head.branch, head.tip, head.doc)
    main = harness_config.load(root).git.main
    _, prd_rel = prd.prd_dir(root)
    tip = _git(root, "rev-parse", "--verify", "--quiet", f"{main}^{{commit}}").stdout.strip()
    listed = _git(root, "ls-tree", "--name-only", main, f"{prd_rel}/").stdout
    folders = [
        line
        for line in listed.splitlines()
        if (m := model.DIR_RE.match(line.rsplit("/", 1)[-1])) and m.group(1) == number
    ]
    if not folders:
        return Committed(main, tip, None)
    shown = _git(root, "show", f"{main}:{folders[0]}/{model.PRD_FILE}")
    doc = model.parse_prd(shown.stdout) if shown.returncode == 0 else None
    return Committed(main, tip, doc)


def build_signature(root: Path, number: str) -> str:
    """Отпечаток того, от чего зависит исход `start_build`: вершина ветки PRD (или
    основной) и рабочие файлы PRD в её worktree либо в дереве (H-185, п. 2):
    повтор отказа — только после их смены."""
    state = committed_prd(root, number)
    branch = prd_branches.prd_branch(number)
    folder: Path | None = None
    wt = prd_branches.worktree_of(root, branch)
    for tree in (wt, root):
        if tree is None:
            continue
        base, _ = prd.prd_dir(tree)
        found = next(base.glob(f"{number}-*"), None)
        if found is not None:
            folder = found
            break
    digest = hashlib.sha1(f"{state.branch}@{state.tip}".encode())
    for name in prd.PRD_FILES:
        path = folder / name if folder is not None else None
        if path is not None and path.is_file():
            digest.update(name.encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def start_build(root: Path, number: str) -> Path:
    """R4D → IN PROGRESS при запуске тимлида — в ветке `p/PRD-NNN`, а не в дереве.

    Статус PRD в работе живёт в его ветке (F-253, H-198): ветка заведена вместе
    с PRD, от основной она здесь не создаётся заново. R4D читается с вершины
    ветки (H-185, F-267): в вершине не R4D — отказ до того, как worktree
    тронут; незакоммиченное в worktree — тоже отказ. Дальше — запись журнала
    роли, `prd.py move` (проверяет «Запуск: сразу» и форму PRD) и коммит
    каталога PRD в ветке; отказ `move` возвращает журнал к вершине — worktree
    остаётся чистым, повтор не копит записи (H-185, п. 3). Вернуть worktree."""
    state = committed_prd(root, number)
    status = state.doc.status if state.doc is not None else "нет PRD"
    if state.doc is None or state.doc.status != model.R4D:
        raise prd.PrdError(
            f"{number}: в вершине {state.branch} ({state.tip[:7]}) — {status}, не {model.R4D}; "
            f"переход в {model.R4D} не закоммичен в ветку {prd_branches.prd_branch(number)} "
            "(python tools/prd.py move коммитит его сам) — тимлид не запущен"
        )
    main = harness_config.load(root).git.main
    try:
        wt = prd_branches.ensure_worktree(root, number, main, None)
    except prd_branches.PrdBranchError as error:
        raise prd.PrdError(str(error)) from error
    base, _ = prd.prd_dir(wt)
    folder = next(base.glob(f"{number}-*"))
    dirty = _git(wt, "status", "--porcelain", "--", str(folder)).stdout.strip()
    if dirty:
        raise prd.PrdError(
            f"{number}: в {wt} незакоммиченные правки PRD — закоммитить или убрать:\n{dirty}"
        )
    journal_file = folder / model.JOURNAL_FILE
    prd.journal(
        wt,
        number,
        model.ROLE_TEAMLEAD,
        {model.JOURNAL_DONE: "диспетчер запускает тимлида (реализация), H-169"},
    )
    try:
        prd.move(wt, number, model.IN_PROGRESS, role=model.ROLE_TEAMLEAD)
    except prd.PrdError:
        _git(wt, "checkout", "--", str(journal_file))
        raise
    message = f"{number}: {model.R4D} → {model.IN_PROGRESS} — диспетчер (H-169)"
    prd.commit_prd(prd.Place(wt, prd_branches.prd_branch(number), True), number, message)
    return wt


def build_worktree(root: Path, number: str) -> Path:
    """Worktree ветки PRD для сессии тимлида; нет — создать от вершины `main`."""
    main = harness_config.load(root).git.main
    try:
        return prd_branches.ensure_worktree(root, number, main, None)
    except prd_branches.PrdBranchError as error:
        raise prd.PrdError(str(error)) from error


def build_note(root: Path, workdir: Path, number: str) -> str:
    """Добавка к заданию тимлида (дизайн и реализация): где работать, где брать
    номера.

    Сессия идёт в worktree ветки PRD (F-261, H-198): из основного дерева тимлид
    закоммитил карточку и журнал в `main`, а `design.md` оставался незакоммиченным
    черновиком общего дерева (F-276). Номера — с доски основного дерева: у
    worktree доска своя, номер из неё задвоится."""
    board = root / "tools" / "board.py"
    return (
        f" Рабочий каталог — worktree ветки {prd_branches.prd_branch(number)}: {workdir};"
        f" карточки, журнал PRD и коммиты — только там, не в основном дереве {root}."
        f" Номера T/H — python {board} reserve T|H (доска основного дерева)."
    )


def mailbox_notifier(root: Path) -> Callable[[str], None]:
    def notify(text: str) -> None:
        directory = agent_mailbox.mailbox_dir(root)
        directory.mkdir(parents=True, exist_ok=True)
        agent_mailbox.append_message(
            directory, PRODUCT_BOX, text, agent=None, sender=SENDER, reply_to=None
        )

    return notify


@dataclass
class Deps:
    """Всё, что диспетчер спрашивает у мира; тесты подменяют."""

    snapshot: Callable[[], Snapshot]
    plan: Callable[[str], merge_queue.Plan]
    """День `ГГГГ-ММ-ДД` → следующий шаг очереди слияний."""
    launch: Launcher
    alive: Callable[[int], bool]
    start_build: Callable[[str], object]
    notify: Callable[[str], None]
    cli: Callable[[], str]
    now: Callable[[], float] = time.time
    workdir: Callable[[str], Path] | None = None
    """PRD → worktree ветки `p/PRD-NNN`: рабочий каталог тимлида — реализации
    (F-261) и дизайна (H-198: `design.md` правится и коммитится в ветке).
    `None` — корень дерева (тесты без git)."""
    build_signature: Callable[[str], str] = lambda _number: ""
    """PRD → отпечаток вершины ветки и рабочих файлов (H-185, п. 2): отказ
    `start_build` повторяется только после его смены."""

    @staticmethod
    def real(root: Path) -> Deps:
        return Deps(
            snapshot=lambda: read_snapshot(root),
            plan=lambda day: merge_queue.plan(root, day=day),
            launch=launch_detached,
            alive=main_lock.pid_alive,
            start_build=lambda number: start_build(root, number),
            notify=mailbox_notifier(root),
            cli=lambda: succession.find_cli(None),
            workdir=lambda number: build_worktree(root, number),
            build_signature=lambda number: build_signature(root, number),
        )


@dataclass(frozen=True)
class Work:
    key: str
    role: str
    kind: str
    prds: tuple[str, ...]
    prompt: str


@dataclass
class Dispatcher:
    root: Path
    settings: harness_config.Harness3Config
    deps: Deps
    log: list[str] = field(default_factory=list)

    @property
    def paths(self) -> Paths:
        return Paths.of(self.root, self.settings)

    def paused(self) -> bool:
        return self.paths.pause.exists()

    def _say(self, line: str) -> None:
        self.log.append(line)

    # --- шаг ---

    def step(self) -> list[str]:
        """Один опрос: метка живости, отметки статусов, аренды, новые сессии."""
        self.log = []
        self._heartbeat()
        snap = self.deps.snapshot()
        self._notify_changes(snap)
        leases = self._reconcile(snap)
        if self.paused():
            waiting = [
                lease.key for lease in leases.values() if lease.pid == 0 and not lease.stopped
            ]
            self._say(
                "пауза: новых сессий нет"
                + (f"; ждут перезапуска: {', '.join(waiting)}" if waiting else "")
            )
            return self.log
        if self._env_wait(leases):
            return self.log
        for lease in leases.values():
            if lease.pid == 0 and not lease.stopped:
                self._spawn(lease, restart=True)
        for work in self._wanted(snap, leases):
            self._start(work, snap)
        return self.log

    def busy(self) -> bool:
        """PRD в работе: есть аренда с процессом, не остановленная (H-171, сон)."""
        return any_live_lease(self.paths.leases)

    def _heartbeat(self) -> None:
        beat = self.paths.heartbeat
        beat.parent.mkdir(parents=True, exist_ok=True)
        beat.write_text(f"{self.deps.now():.0f} {os.getpid()}\n", encoding="utf-8", newline="\n")

    def _notify_changes(self, snap: Snapshot) -> None:
        path = self.paths.home / NOTIFIED_NAME
        current = {n: view.status for n, view in snap.prds.items()}
        if not path.is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(current, ensure_ascii=False), encoding="utf-8", newline="\n")
            return
        seen: dict[str, str] = json.loads(path.read_text(encoding="utf-8"))
        lines = [
            f"{n} — {view.title} — {view.status}"
            for n, view in snap.prds.items()
            if view.status in NOTIFY_STATUSES and seen.get(n) != view.status
        ]
        if lines:
            self.deps.notify("\n".join(lines))
            self._say("продакту: " + "; ".join(lines))
        if current != seen:
            path.write_text(json.dumps(current, ensure_ascii=False), encoding="utf-8", newline="\n")

    def _moved(self, lease: Lease, snap: Snapshot) -> bool:
        for number, state in lease.states.items():
            view = snap.prds.get(number)
            if view is None or view.state != state:
                return True
        return False

    def _reconcile(self, snap: Snapshot) -> dict[str, Lease]:
        """Аренды против живых процессов, статусов PRD и причины выхода (H-194)."""
        directory = self.paths.leases
        leases = read_leases(directory)
        for key, lease in list(leases.items()):
            if lease.pid and self.deps.alive(lease.pid):
                continue
            if self._moved(lease, snap):
                drop_lease(directory, key)
                del leases[key]
                self._say(f"{key}: работа сдана — аренда снята")
                self._env_up()
                continue
            if lease.pid == 0:
                continue
            lease.pid = 0
            cause = exit_cause(last_run_output(self._log_path(key)))
            if cause is not None and cause[0] == EXIT_ENV:
                self._env_exit(lease, cause[1])
                write_lease(directory, lease)
                continue
            self._env_up()
            if cause is not None:
                drop_lease(directory, key)
                del leases[key]
                self._say(f"{key}: роль ждёт — {cause[1]}; не сбой, аренда снята до события")
                continue
            lease.env_down_since = 0.0
            lease.failures += 1
            if lease.failures >= MAX_FAILURES:
                lease.stopped = True
                self._owner_action(lease)
            else:
                self._say(f"{key}: сессия умерла, статус не сдвинулся — сбой {lease.failures}")
            write_lease(directory, lease)
        if self._env_state() is None:
            for lease in leases.values():
                if lease.env_down:
                    lease.env_down_since = 0.0
                    write_lease(directory, lease)
        return leases

    # --- среда (H-194) ---

    def _env_state(self) -> EnvState | None:
        return read_env_state(self.paths.home)

    def _env_exit(self, lease: Lease, line: str) -> None:
        now = self.deps.now()
        pauses = self.settings.env_retry_minutes
        if not lease.env_down:
            lease.env_down_since = now
        state = self._env_state()
        if state is None:
            state = EnvState(since=now, line=line, attempts=0, retry_at=now)
            text = f"среда недоступна с {_at(now)}: {line}"
            self.deps.notify(text)
            self._say(text)
        # Отказ считается раундом, не сессией: несколько ролей, вышедших до срока
        # пробы, — один отказ; вышла проба (срок прошёл) — следующая пауза.
        if now >= state.retry_at:
            state.attempts += 1
            state.retry_at = now + pauses[min(state.attempts, len(pauses)) - 1] * 60
        write_env_state(self.paths.home, state)
        self._say(
            f"{lease.key}: выход по среде — {line[:120]}; не сбой, "
            f"проба {state.attempts + 1} в {_at(state.retry_at)}"
        )

    def _env_up(self) -> None:
        if self._env_state() is None:
            return
        (self.paths.home / ENV_NAME).unlink(missing_ok=True)
        self.deps.notify("среда вернулась")
        self._say("среда вернулась")

    def _env_wait(self, leases: Mapping[str, Lease]) -> bool:
        """Пока среда недоступна — одна проба вместо N отказов; `True` — шаг окончен."""
        state = self._env_state()
        if state is None:
            return False
        probes = [lease for lease in leases.values() if lease.env_down and not lease.stopped]
        if not probes:
            self._say("среда: ждущих аренд нет — ожидание снято")
            (self.paths.home / ENV_NAME).unlink(missing_ok=True)
            return False
        now = self.deps.now()
        since = _at(state.since)
        running = [lease for lease in probes if lease.pid]
        if running:
            first = self.settings.env_retry_minutes[0] * 60
            if now - running[0].started >= first:
                self._env_up()
                return False
            self._say(
                f"среда недоступна с {since}: проба — {running[0].key}, процесс {running[0].pid}"
            )
            return True
        if state.retry_at <= now:
            probe = min(probes, key=lambda lease: lease.env_down_since)
            self._say(f"среда недоступна с {since}: проба — {probe.key}")
            self._spawn(probe, restart=True)
            return True
        self._say(f"среда недоступна с {since}: следующая попытка в {_at(state.retry_at)}")
        return True

    def _owner_action(self, lease: Lease) -> None:
        text = (
            f"{lease.subject}: роль {lease.role} ({lease.kind}) завершилась {lease.failures} раза "
            f"подряд, статус не сдвинулся — перезапусков больше нет; журнал запуска — "
            f"{self._log_path(lease.key)}; снять остановку — "
            f"{RESTART_COMMAND.format(key=lease.key)}"
        )
        append_owner_action(self.paths.home / OWNER_ACTIONS_NAME, lease, text, now=self.deps.now())
        self.deps.notify(f"действие владельцу: {text}")
        self._say(f"действие владельцу: {text}")

    def _wanted(self, snap: Snapshot, leases: Mapping[str, Lease]) -> list[Work]:
        """Работы, которым нужна новая сессия, по таблице событий."""
        works: list[Work] = []
        teamlead = model.ROLE_TEAMLEAD
        for number in snap.order:
            view = snap.prds[number]
            key = f"{number}.{teamlead}"
            if key in leases:
                continue
            if view.status == model.IDEA and view.stage == REVIEW_STAGE:
                works.append(Work(key, teamlead, DESIGN, (number,), _prompt(DESIGN, number)))
            elif view.status == model.IN_PROGRESS:
                works.append(Work(key, teamlead, BUILD, (number,), _prompt(BUILD, number)))
        works += self._r4d(snap, leases)
        tester = QUEUE_KEY in leases
        scm = DEPLOY_KEY in leases
        triggers = [
            n
            for n in snap.order
            if snap.prds[n].status == model.READY and snap.prds[n].autodeploy == AUTODEPLOY_YES
        ]
        if triggers and not tester and not scm:
            works.append(
                Work(
                    DEPLOY_KEY,
                    model.ROLE_SCM,
                    DEPLOY,
                    tuple(triggers),
                    _prompt(DEPLOY, triggers[0]),
                )
            )
            scm = True
        if not tester and not scm and any(v.status == model.QA for v in snap.prds.values()):
            day = datetime.fromtimestamp(self.deps.now()).date().isoformat()
            step = self.deps.plan(day)
            if step.action == merge_queue.CHECK:
                numbers = tuple(entry.number for entry in step.entries)
                works.append(
                    Work(
                        QUEUE_KEY, model.ROLE_TESTER, TEST, numbers, _prompt(TEST, step.describe())
                    )
                )
            else:
                self._say(f"очередь слияний: {step.describe()}")
        return works

    def _r4d(self, snap: Snapshot, leases: Mapping[str, Lease]) -> list[Work]:
        """R4D с «Запуск: сразу» — пока есть места тимлидов; первые по `ORDER`."""
        teamlead = model.ROLE_TEAMLEAD
        busy = {n for n, view in snap.prds.items() if view.status == model.IN_PROGRESS}
        busy |= {
            lease.prds[0]
            for lease in leases.values()
            if lease.role == teamlead and lease.kind == BUILD
        }
        free = self.settings.max_teamleads - len(busy)
        works: list[Work] = []
        for number in snap.order:
            view = snap.prds[number]
            if view.status != model.R4D or view.launch != LAUNCH_NOW or number in busy:
                continue
            if free <= 0:
                limit = self.settings.max_teamleads
                self._say(f"{number}: R4D ждёт места тимлида (занято {len(busy)} из {limit})")
                continue
            works.append(
                Work(f"{number}.{teamlead}", teamlead, BUILD, (number,), _prompt(BUILD, number))
            )
            free -= 1
        return works

    def _refusals(self) -> dict[str, dict[str, str]]:
        path = self.paths.home / REFUSED_NAME
        if not path.is_file():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}

    def _write_refusals(self, refused: Mapping[str, Mapping[str, str]]) -> None:
        path = self.paths.home / REFUSED_NAME
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(refused, ensure_ascii=False), encoding="utf-8", newline="\n")

    def _refuse_build(self, work: Work, signature: str, reason: str) -> None:
        """Отказ `start_build` (H-185, п. 2): одна запись продакту и владельцу,
        повтор — только после смены вершины ветки или рабочих файлов PRD."""
        number = work.prds[0]
        refused = self._refusals()
        refused[work.key] = {"signature": signature, "reason": reason}
        self._write_refusals(refused)
        text = (
            f"{number}: R4D → {model.IN_PROGRESS} не вышел — {reason}; повтор — после смены "
            f"вершины ветки или файлов PRD"
        )
        lease = Lease(work.key, work.role, work.kind, list(work.prds), work.prompt, 0, 0.0, {})
        append_owner_action(
            self.paths.home / OWNER_ACTIONS_NAME,
            lease,
            text,
            now=self.deps.now(),
            kind=ACTION_BUILD_REFUSED,
        )
        self.deps.notify(f"тимлид не запущен: {text}")
        self._say(text)

    def _start(self, work: Work, snap: Snapshot) -> None:
        states = {n: snap.prds[n].state for n in work.prds}
        if work.kind == BUILD and snap.prds[work.prds[0]].status == model.R4D:
            signature = self.deps.build_signature(work.prds[0])
            refused = self._refusals()
            if refused.get(work.key, {}).get("signature") == signature:
                return
            try:
                self.deps.start_build(work.prds[0])
            except prd.PrdError as error:
                self._refuse_build(work, signature, str(error))
                return
            if work.key in refused:
                del refused[work.key]
                self._write_refusals(refused)
            states[work.prds[0]] = model.IN_PROGRESS
        lease = Lease(
            key=work.key,
            role=work.role,
            kind=work.kind,
            prds=list(work.prds),
            prompt=work.prompt,
            pid=0,
            started=self.deps.now(),
            states=states,
        )
        self._spawn(lease, restart=False)

    def _log_path(self, key: str) -> Path:
        return self.paths.home / LOGS_NAME / f"{key}.log"

    def _spawn(self, lease: Lease, *, restart: bool) -> None:
        config = self.settings.roles[lease.role]
        command = session_command(
            self.deps.cli(),
            self.root,
            role=lease.role,
            model_name=config.model,
            permission_mode=config.permission_mode,
            prompt=lease.prompt,
        )
        env = {model.ROLE_ENV: lease.role, PRD_ENV: ",".join(lease.prds)}
        cwd = self.root
        if lease.kind in (BUILD, DESIGN) and self.deps.workdir is not None:
            try:
                cwd = self.deps.workdir(lease.prds[0])
            except prd.PrdError as error:
                self._say(f"{lease.key}: worktree ветки PRD не готов — {error}")
                return
            command[-1] += build_note(self.root, cwd, lease.prds[0])
        lease.pid = self.deps.launch(command, env, cwd, self._log_path(lease.key))
        lease.started = self.deps.now()
        lease.cwd = str(cwd)
        write_lease(self.paths.leases, lease)
        verb = "перезапуск" if restart else "запуск"
        self._say(f"{lease.key}: {verb} {lease.role} ({lease.kind}), процесс {lease.pid}")


PRD_ENV: Final = "HARNESS_PRD"
"""Номер PRD сессии роли; у пачки очереди — номера через запятую."""


def append_owner_action(path: Path, lease: Lease, text: str, *, now: float, kind: str = "") -> None:
    """Запись `owner-actions.jsonl` (её читает раздел доски «Harness runtime»)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    record: dict[str, object] = {
        "at": datetime.fromtimestamp(now).isoformat(timespec="seconds"),
        "prds": lease.prds,
        "role": lease.role,
        "key": lease.key,
        "text": text,
    }
    if kind:
        record["kind"] = kind
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def restart_lease(
    root: Path,
    key: str,
    *,
    alive: Callable[[int], bool] = main_lock.pid_alive,
    who: str = "",
    now: Callable[[], float] = time.time,
) -> list[str]:
    """Снять остановку аренды `key` (H-195): `stopped` снят, сбои обнулены,
    записи в журнал диспетчера и `owner-actions.jsonl`, толчок диспетчеру.
    Живой процесс, не остановленная или неизвестная аренда — `DispatcherError`."""
    settings = harness_config.load(root).harness3_settings()
    paths = Paths.of(root, settings)
    leases = read_leases(paths.leases)
    lease = leases.get(key)
    if lease is None:
        known = ", ".join(leases) or "аренд нет"
        raise DispatcherError(f"аренды {key} нет; есть: {known}")
    if lease.pid and alive(lease.pid):
        raise DispatcherError(f"{key}: процесс {lease.pid} жив — остановки нет, снимать нечего")
    if not lease.stopped:
        raise DispatcherError(
            f"{key}: аренда не остановлена (сбоев {lease.failures}) — перезапуск сделает "
            "диспетчер сам"
        )
    stamp = now()
    lease.stopped = False
    lease.failures = 0
    lease.pid = 0
    lease.env_down_since = 0.0
    write_lease(paths.leases, lease)
    by = who or os.environ.get("USERNAME") or os.environ.get("USER") or "владелец"
    text = f"остановка снята: {by}, {datetime.fromtimestamp(stamp).isoformat(timespec='seconds')}"
    append_owner_action(
        paths.home / OWNER_ACTIONS_NAME, lease, text, now=stamp, kind=ACTION_RESTART
    )
    with (paths.home / SERVER_LOG_NAME).open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(f"{key}: {text}\n")
    paths.poke.parent.mkdir(parents=True, exist_ok=True)
    paths.poke.touch()
    return [f"{key}: {text}; диспетчер перезапустит роль {lease.role} ({lease.kind})"]


def _prompt(kind: str, subject: str) -> str:
    if kind == DESIGN:
        return f"{subject}: дизайн — PRD в IDEA на этапе проверки; скилл /teamlead-design"
    if kind == BUILD:
        return f"{subject}: реализация — скилл /teamlead-decompose, приём — /teamlead-review"
    if kind == TEST:
        return f"Очередь слияний: {subject}; скилл /prd-test"
    return f"Выкатка: READY с автодеплоем {subject}"


# --- цикл -----------------------------------------------------------------------------


def _mtime(path: Path) -> int:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


def wait_poke(
    poke: Path,
    since: int,
    seconds: float,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    tick: float = 0.5,
) -> int:
    """Ждать `seconds` или толчка (`mtime` файла сменился); вернуть новый `mtime`."""
    end = clock() + seconds
    while clock() < end:
        stamp = _mtime(poke)
        if stamp != since:
            return stamp
        sleep(tick)
    return _mtime(poke)


def run(
    root: Path,
    *,
    once: bool = False,
    deps: Deps | None = None,
    out: Callable[[str], None] = print,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Цикл диспетчера под блокировкой одного экземпляра."""
    settings = harness_config.load(root).harness3_settings()
    paths = Paths.of(root, settings)
    lock = InstanceLock(paths.home / LOCK_NAME)
    if not lock.acquire():
        out(f"диспетчер уже запущен (блокировка {paths.home / LOCK_NAME}) — выход")
        return EXIT_BUSY
    try:
        dispatcher = Dispatcher(root, settings, deps or Deps.real(root))
        return loop(dispatcher, once=once, out=out, sleep=sleep)
    finally:
        lock.release()


def loop(
    dispatcher: Dispatcher,
    *,
    once: bool = False,
    out: Callable[[str], None] = print,
    sleep: Callable[[float], None] = time.sleep,
    guard: SleepGuard | None = None,
) -> int:
    """Опросы до конца процесса (`once` — один). Блокировку держит вызывающий.

    Запрет сна (`prevent_sleep`, H-171) ставится и снимается из этого же потока:
    `SetThreadExecutionState` действует на вызвавший поток."""
    paths = dispatcher.paths
    keeper = guard or SleepGuard(enabled=dispatcher.settings.prevent_sleep)
    stamp = _mtime(paths.poke)
    try:
        while True:
            for line in dispatcher.step():
                out(line)
            keeper.hold(dispatcher.busy())
            if once:
                return 0
            stamp = wait_poke(paths.poke, stamp, dispatcher.settings.poll_seconds, sleep=sleep)
    finally:
        keeper.hold(False)


# --- автозапуск (H-171) ---------------------------------------------------------------

STALE_SECONDS: Final = 30
"""Метка живости старше — диспетчер считается мёртвым (проект, «Запуск», п. 2):
при `poll_seconds = 5` это шесть пропущенных опросов."""

RESTART_SECONDS: Final = 60
"""Перезапуск упавшего цикла в процессе сервера и задания Планировщика — через
минуту (проект, «Запуск», п. 1)."""

SERVER_LOG_NAME: Final = "server.log"
"""Вывод сервера доски с диспетчером, запущенного без консоли (задание, хук)."""

TASK_PREFIX: Final = "Harness dispatcher"
"""Имя задания Планировщика — с именем каталога дерева: клон со своим
заданием не снимет задание основного дерева."""

ES_CONTINUOUS: Final = 0x80000000
ES_SYSTEM_REQUIRED: Final = 0x00000001


def _set_execution_state(flags: int) -> None:
    if sys.platform == "win32":  # mypy на прочих ОС ветку не проверяет — `windll` там нет
        import ctypes

        ctypes.windll.kernel32.SetThreadExecutionState(flags)


@dataclass
class SleepGuard:
    """Запрет сна Windows на время PRD в работе (`[harness3] prevent_sleep`).

    Выключен — ни одного вызова ОС. Состояние меняется только на переходе:
    запрет держится флагом `ES_CONTINUOUS` до снятия тем же потоком."""

    enabled: bool
    setter: Callable[[int], None] = _set_execution_state
    held: bool = False

    def hold(self, busy: bool) -> None:
        if not self.enabled or busy == self.held:
            return
        self.setter(ES_CONTINUOUS | ES_SYSTEM_REQUIRED if busy else ES_CONTINUOUS)
        self.held = busy


ALIVE: Final = "жив"
STALE: Final = "молчит"
ABSENT: Final = "нет метки"


@dataclass(frozen=True)
class Liveness:
    """Живость диспетчера по метке `heartbeat_file` и пауза — для доски и хука."""

    state: str
    age: float | None
    pid: int | None
    paused: bool
    beat: float | None

    @property
    def alive(self) -> bool:
        return self.state == ALIVE


def liveness(root: Path, *, now: float | None = None) -> Liveness:
    """Метка — `<секунды эпохи> <номер процесса>`, её пишет каждый опрос.
    Нечитаемая метка — как её нет: хук поднимет диспетчер, тот перепишет."""
    paths = Paths.of(root, harness_config.load(root).harness3_settings())
    paused = paths.pause.exists()
    try:
        stamp, pid = paths.heartbeat.read_text(encoding="utf-8").split()[:2]
        beat, number = float(stamp), int(pid)
    except (OSError, ValueError):
        return Liveness(ABSENT, None, None, paused, None)
    age = max(0.0, (time.time() if now is None else now) - beat)
    return Liveness(ALIVE if age <= STALE_SECONDS else STALE, age, number, paused, beat)


def main_tree(root: Path) -> Path | None:
    """Корень основного дерева репозитория `root`; `None` — не git.

    Диспетчер один на репозиторий и живёт в основном дереве: worktree задач
    убираются, а задание или процесс из worktree пережили бы свой каталог."""
    done = _git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if done.returncode != 0:
        return None
    return Path(done.stdout.strip()).parent


def is_main_tree(root: Path) -> bool:
    found = main_tree(root)
    return found is not None and found.resolve() == root.resolve()


def server_command(root: Path, python: str) -> list[str]:
    """Сервер доски с диспетчером в процессе — команда задания и хука."""
    return [python, str(root / "tools" / "board_server.py"), "--dispatcher"]


def windowless_python(python: str) -> str:
    """`pythonw.exe` рядом с интерпретатором, если есть: задание при входе не
    открывает окна консоли."""
    path = Path(python)
    quiet = path.with_name("pythonw.exe")
    return str(quiet) if path.name.lower() == "python.exe" and quiet.is_file() else python


def task_name(root: Path) -> str:
    return f"{TASK_PREFIX} {root.name}"


def _xml(text: str) -> str:
    return xml.sax.saxutils.escape(text, {'"': "&quot;"})


def task_xml(root: Path, python: str, user: str) -> str:
    """Задание Планировщика: при входе `user`, без предела времени работы,
    перезапуск при сбое через минуту, второй экземпляр не запускается."""
    command = server_command(root, python)
    arguments = subprocess.list2cmdline(command[1:])
    restart = f"PT{RESTART_SECONDS // 60}M"
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Сервер доски с диспетчером харнесса 3.0 (H-171): {_xml(str(root))}</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{_xml(user)}</UserId>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{_xml(user)}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <RestartOnFailure>
      <Interval>{restart}</Interval>
      <Count>999</Count>
    </RestartOnFailure>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{_xml(command[0])}</Command>
      <Arguments>{_xml(arguments)}</Arguments>
      <WorkingDirectory>{_xml(str(root))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def install_command(name: str, xml_path: Path) -> list[str]:
    return ["schtasks", "/Create", "/TN", name, "/XML", str(xml_path), "/F"]


def uninstall_command(name: str) -> list[str]:
    return ["schtasks", "/Delete", "/TN", name, "/F"]


def current_user() -> str:
    user = os.environ.get("USERNAME", "")
    domain = os.environ.get("USERDOMAIN", "")
    if not user:
        raise DispatcherError("USERNAME не задан — задание не на кого ставить")
    return f"{domain}\\{user}" if domain else user


Runner = Callable[[list[str]], "subprocess.CompletedProcess[str]"]


CONSOLE_ENCODING: Final = "oem" if sys.platform == "win32" else "utf-8"
"""`schtasks` пишет в кодовой странице консоли OEM (cp866), а не в UTF-8."""


def _run(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command, capture_output=True, text=True, encoding=CONSOLE_ENCODING, errors="replace"
    )


def install(
    root: Path, *, python: str | None = None, runner: Runner = _run, dry_run: bool = False
) -> list[str]:
    """Поставить задание для основного дерева `root` (из worktree — дерево, чьё он).
    Вернуть строки для человека; отказ `schtasks` — `DispatcherError`."""
    tree = main_tree(root) or root
    interpreter = windowless_python(python or sys.executable)
    name = task_name(tree)
    xml = task_xml(tree, interpreter, current_user())
    home = Paths.of(tree, harness_config.load(tree).harness3_settings()).home
    xml_path = home / "task.xml"
    command = install_command(name, xml_path)
    lines = [
        f"задание: {name}",
        f"команда: {subprocess.list2cmdline(server_command(tree, interpreter))}",
        f"каталог: {tree}",
    ]
    if dry_run:
        return [*lines, f"не ставлю (--dry-run): {subprocess.list2cmdline(command)}"]
    home.mkdir(parents=True, exist_ok=True)
    xml_path.write_text(xml, encoding="utf-16", newline="\n")
    done = runner(command)
    if done.returncode != 0:
        raise DispatcherError(f"schtasks /Create: {(done.stderr or done.stdout).strip()}")
    return [*lines, "задание поставлено; снять — python tools/harness_dispatcher.py uninstall"]


def uninstall(root: Path, *, runner: Runner = _run) -> list[str]:
    name = task_name(main_tree(root) or root)
    done = runner(uninstall_command(name))
    if done.returncode != 0:
        raise DispatcherError(f"schtasks /Delete: {(done.stderr or done.stdout).strip()}")
    return [f"задание снято: {name}"]


def start_thread(
    root: Path,
    *,
    out: Callable[[str], None] = print,
    sleep: Callable[[float], None] = time.sleep,
    deps: Deps | None = None,
    stop: threading.Event | None = None,
) -> threading.Thread | None:
    """Диспетчер потоком в процессе сервера доски (проект, «Диспетчер»).

    Блокировка одного экземпляра берётся здесь, до потока: занята — `None`, и
    сервер работает без диспетчера. Упавший цикл — след в вывод и новый цикл
    через `RESTART_SECONDS`: падение потока иначе молча оставило бы доску без
    диспетчера (Н3), а метка живости перестала бы обновляться. `stop` —
    не начинать новый цикл после падения (тесты; процесс сервера не ставит)."""
    settings = harness_config.load(root).harness3_settings()
    paths = Paths.of(root, settings)
    lock = InstanceLock(paths.home / LOCK_NAME)
    if not lock.acquire():
        return None

    def body() -> None:
        try:
            while stop is None or not stop.is_set():
                try:
                    loop(Dispatcher(root, settings, deps or Deps.real(root)), out=out, sleep=sleep)
                except Exception:  # noqa: BLE001 — Н3: след в вывод, цикл заново
                    trace = traceback.format_exc()
                    out(f"диспетчер упал, перезапуск через {RESTART_SECONDS} с:\n{trace}")
                    sleep(RESTART_SECONDS)
        finally:
            lock.release()

    thread = threading.Thread(target=body, name="harness-dispatcher", daemon=True)
    thread.start()
    return thread


def server_log(root: Path) -> Path:
    paths = Paths.of(root, harness_config.load(root).harness3_settings())
    return paths.home / SERVER_LOG_NAME


def status_lines(root: Path, *, alive: Callable[[int], bool] = main_lock.pid_alive) -> list[str]:
    settings = harness_config.load(root).harness3_settings()
    paths = Paths.of(root, settings)
    beat = liveness(root)
    age = "" if beat.age is None else f", метка {beat.age:.0f} с назад, процесс {beat.pid}"
    lines = [f"диспетчер: {beat.state}{age}", "пауза: да" if paths.pause.exists() else "пауза: нет"]
    env = read_env_state(paths.home)
    for lease in read_leases(paths.leases).values():
        if lease.stopped:
            state = f"остановлена; снять — {RESTART_COMMAND.format(key=lease.key)}"
        elif lease.pid and alive(lease.pid):
            state = "жив"
        elif lease.env_down:
            retry = _at(env.retry_at) if env is not None else "неизвестно"
            state = f"ждёт среду с {_at(lease.env_down_since)}, следующая попытка в {retry}"
        else:
            state = "нет процесса"
        lines.append(
            f"{lease.key}: {lease.role} ({lease.kind}), процесс {lease.pid or '—'} — {state}, "
            f"сбоев {lease.failures}"
        )
    return lines


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0] if __doc__ else None)
    parser.add_argument("--root", type=Path, default=ROOT, help="корень дерева (для тестов)")
    commands = parser.add_subparsers(dest="command", required=True)
    run_parser = commands.add_parser("run", help="цикл диспетчера")
    run_parser.add_argument("--once", action="store_true", help="один опрос и выход")
    commands.add_parser("status", help="аренды и пауза")
    commands.add_parser("pause", help="поставить паузу")
    commands.add_parser("resume", help="снять паузу")
    restart_parser = commands.add_parser("restart", help="снять остановку аренды (H-195)")
    restart_parser.add_argument("key", help="ключ аренды из status, например PRD-015.teamlead")
    install_parser = commands.add_parser("install", help="задание Планировщика при входе (H-171)")
    install_parser.add_argument("--dry-run", action="store_true", help="показать, не ставить")
    install_parser.add_argument("--python", help="интерпретатор задания; по умолчанию этот")
    commands.add_parser("uninstall", help="снять задание Планировщика")
    return parser


def _command(args: argparse.Namespace) -> int:
    root: Path = args.root
    if args.command == "run":
        return run(root, once=args.once)
    if args.command == "status":
        print("\n".join(status_lines(root)))
        return 0
    if args.command == "install":
        print("\n".join(install(root, python=args.python, dry_run=args.dry_run)))
        return 0
    if args.command == "uninstall":
        print("\n".join(uninstall(root)))
        return 0
    if args.command == "restart":
        try:
            print("\n".join(restart_lease(root, args.key)))
        except DispatcherError as error:
            print(f"отказ: {error}", file=sys.stderr)
            return 1
        return 0
    paths = Paths.of(root, harness_config.load(root).harness3_settings())
    if args.command == "pause":
        paths.pause.parent.mkdir(parents=True, exist_ok=True)
        paths.pause.touch()
        print(f"пауза: {paths.pause}")
    else:
        paths.pause.unlink(missing_ok=True)
        print("пауза снята")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return _command(args)
    except (harness_config.ConfigError, prd.PrdError, DispatcherError) as error:
        print(f"ошибка: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
