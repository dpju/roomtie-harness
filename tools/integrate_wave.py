"""Интеграция волны: ветки задач переносятся на одну ветку поверх `main` cherry-pick'ом.

Задача H-032. На остатке M2 (19–20 октября 2026) интеграцию собирали руками:
предохранитель `tools/hooks/guard.py` блокирует `git merge` в любой форме
(слияние в `main` — шаг владельца, F-032), поэтому координатор переносил
коммиты задач по одному, а конфликт T-073/T-081 стоил четырёх служебных
коммитов и новой записи хендоффа (`.claude/outbox/M2-waves-2026-10-20.md`).
Здесь тот же порядок воспроизводится скриптом. Слияние в `main` и отправка
скриптом **не делаются никогда**: при зелёном `verify --full` отчёт и вывод
называют команду `.claude/outbox/merge-branch.ps1 -Branch m/<веха>-waves
-VerifiedTip <вершина> -NoPush`, её запускает координатор волны сам (H-136,
решение владельца Q-492); отправка в `origin` — владелец. При красном
`verify` команды нет: слияния нет.

Что делает `python tools/integrate_wave.py --wave N`:

1. По таблице «Волны» бэклога (`tools/waves.py`, H-031) берёт задачи волны N и
   их ветки `t/NNN-*` / `h/NNN-*` (`waves.task_branches`). Задача без ветки —
   остановка до любых действий с git (код 2): волна не сдана. Задача, чей
   коммит реализации уже есть в истории базы, пропускается с пометкой.
2. Создаёт или продолжает интеграционную ветку `m/<веха>-waves` в отдельном
   worktree рядом с деревом (`..\\<дерево>-wt-<веха>`, путь печатается). База —
   `--base`; по умолчанию — сама интеграционная ветка, если она уже есть
   (следующая волна продолжает предыдущую, не дожидаясь слияния), иначе `main`.
   Веха — из бэклога («Веха M-UI») или `--milestone`. Ветка, которую владелец
   уже слил (она — предок `main`), продвигается на `main` до переноса
   (`checkout -B` в worktree, не слияние) — строка об этом печатается (H-036,
   F-086): так следующая волна стартует от `main`, когда координатор слил
   предыдущую. Ветка, расходящаяся с `main` (свои коммиты ещё не слиты —
   скрипт слияния остановился, — в `main` новое), продолжается от себя, о
   расхождении печатается строка.
3. Переносит коммиты веток `cherry-pick` в порядке дат записей хендоффа
   задач (`docs/handoff/<дата>-T-NNN.md` в дереве ветки; записи нет — дата
   коммита реализации). Перечень переноса — только коммиты ветки задачи, не
   достижимые ни из интеграционной ветки, ни из `main` (`--base`), без
   коммитов слияния: чужой коммит и слияние в ветке задачи не переносятся
   никогда (F-086). Коммит, чей патч уже есть в ветке (цепочка карточек,
   ветка от интеграционной), не переносится второй раз. Ветка задачи без
   единого своего коммита — отказ (код 2) до первого `cherry-pick`, если
   коммита реализации нет и в базе; есть — «уже в базе».
4. Конфликт — остановка (код 1): печатаются файл, задача переносимого коммита
   и другие задачи волны, трогавшие этот файл. Решает координатор по правилу
   «один владелец на общий файл» из таблицы волн; правка — коммит
   `chore(интеграция волны N): …`, не `fix(T-NNN)` (H-026); перезапуск —
   `--continue` (скрипт сам завершает `cherry-pick --continue`).
5. После переноса — `python tasks.py verify --full` в интеграционном worktree:
   полный уровень обязателен, сколько бы путей ни затронула волна (H-054)
   (`uv sync --all-extras`, затем `verify` его же окружением; `INTERIOR_DATA_DIR`
   передаётся из окружения). Инструменты шагов — из `.venv` worktree: его
   каталог `Scripts` (`bin`) первым в PATH, иначе `pytest`, `ruff`, `mypy`
   берутся из PATH консоли (F-100, H-046); `.venv` после `uv sync` нет — шаг
   красный, `verify` чужим окружением не идёт. Красный — ветка остаётся, отчёт
   называет шаг; `--bisect` — линейный поиск первого красного коммита волны,
   задача названа.
   Вывод каждого шага пишется целиком в журнал
   `.claude/outbox/<дата>-wave-N-verify.log` основного дерева (H-079); повтор
   (`--continue`, новый запуск) — новый файл `-verify-2.log`, прогоны
   `--bisect` — `-verify-bisect-<sha>.log`; прежний не затирается.
6. Отчёт `.claude/outbox/<дата>-wave-N.md`: таблица задач (коммит, суть по
   заголовку, строка `verify` агента из записи хендоффа), порядок слияния,
   служебные коммиты, строки «Открытые решения владельца» из записей волны,
   команда слияния для координатора (только при зелёном `verify`, с
   `-VerifiedTip` вершины и `-NoPush`), путь к журналу `verify`. При красном
   `verify` — раздел «Упавшие тесты» до хвоста вывода: строки `FAILED …` /
   `ERROR …` краткой сводки pytest из всего журнала, без усечения (H-079); нет
   ни одной — одна строка «имён нет» с распознанной причиной и путём к журналу.
   `--bisect` кладёт такой же раздел для первого красного коммита.

Ветки задач волны от общей неслитой основы (вершина очереди харнесса, F-115,
H-047): общий коммит переносится один раз — с первой по порядку переноса
веткой, которая его несёт. `plan_transfers` сводит перечни по sha, у
следующих веток он печатается как «общих с <ветка>: N», а `transfer_all` не
переносит sha, уже перенесённый (страховка для перечня до сведения).

Состояние между запусками (какой коммит откуда перенесён, с чего началась
волна) лежит в `.git/integrate-wave/<веха>-wave-N.tsv` общего каталога git:
не в дереве, не в коммитах, переживает пересоздание worktree. Запись о копии,
которой в ветке больше нет (координатор переставил ветку руками),
отбрасывается с печатью и перенесённой не считается.

`--verify-command` подменяет шаг `verify` (тесты и сухой прогон) и идёт с тем же
окружением, что настоящие шаги. Только stdlib;
таблица волн, ветки и признак коммита реализации — из `waves.py`/`check_handoff.py`.
"""

from __future__ import annotations

import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(ROOT))

import tasks as runner  # noqa: E402

import check_handoff  # noqa: E402
import waves  # noqa: E402

GIT = "git"
DEFAULT_BASE = "main"
OUTBOX = ".claude/outbox"
OWNER_SCRIPT = ".claude/outbox/merge-branch.ps1"
STATE_DIR = "integrate-wave"
MILESTONE_RE = re.compile(r"\bвеха\W{0,4}(M-[A-Za-z0-9]+)", re.IGNORECASE)
"""Имя вехи в бэклоге: «Веха M-UI и её шлюз», «новая веха **M-UI**»."""
FAILED_STEPS_RE = re.compile(r"^ПРОВАЛ:\s*(.+)$", re.MULTILINE)
"""Итоговая строка `tasks.py verify` с перечнем упавших шагов."""
FAILED_TEST_RE = re.compile(r"^(?:FAILED|ERROR) \S.*$", re.MULTILINE)
"""Строка краткой сводки pytest (`-ra` в `addopts`): `FAILED путь::тест - …`,
`ERROR путь - …` (сбор). Формат сверяет тест с настоящим pytest (H-079)."""
NO_NAMES_CAUSES = ("+++ Timeout +++", "error during collection")
"""Признаки в выводе, объясняющие красный pytest без строк сводки (H-079):
предел pytest-timeout, падение сбора. Строка `ПРОВАЛ: …` раннера — отдельно."""
VERIFY_STEP_TIMEOUT_SECONDS = 45 * 60
"""Предел на каждый шаг `verify` в интеграции — `uv sync`, `tasks.py verify`
(H-037; решение владельца 31 октября 2026). Полный `verify` — 4–5 минут, его
собственный предел на pytest — 30 минут; 45 минут покрывают и его, и `uv sync`
с холодным кешем. По истечении дерево процессов шага завершено (`runner.kill_tree`),
`verify` красный, отчёт называет шаг и предел, ветка остаётся. `--verify-timeout`
подменяет число (тесты). Ожидание `verify` в очереди pytest машины (H-050) в
предел не входит (H-067, `runner.run_limited`): строка истёкшего предела
называет, сколько шаг шёл и сколько из этого ждал очередь."""
VERIFY_TIMEOUT_TEXT = "предел времени {limit} истёк на шаге «{step}»"
NO_WORKTREE_VENV = "нет окружения интеграционного worktree: {path}"
"""Интерпретатора `.venv` в worktree нет после шага `uv sync` (H-046): шаг
красный этой строкой, а не прогоном `verify` чужим окружением (F-100)."""
NO_UV = "uv не найден в PATH — окружение не создавалось"
STEP_TOOLS = "инструменты шагов — из {scripts} (первым в PATH, F-100)"

ALREADY_IN_BASE = "уже в базе"
SERVICE_COMMITS = "Служебные коммиты"
MERGE_ORDER = "Порядок слияния"
VERIFY_LEVEL_FLAG = "--full"
"""Флаг шага `tasks.py verify` интеграции (H-054): полный уровень, независимо от
того, какой уровень `verify` без флагов выбрал бы по стороне изменённых путей
(H-206). Тот же, что `tasks.FULL_FLAG` (сверяет тест)."""

VERIFY_GREEN = "verify зелёный"
VERIFY_RED = "verify красный"
MERGE_BY_COORDINATOR = (
    "Слияние в `main` — координатор волны, этой командой после зелёного `verify --full` "
    "(H-136, решение владельца Q-492); отправка в `origin` — владелец"
)
NO_MERGE_RED = "слияния нет: verify красный"
"""Красный `verify` — команды слияния нет ни в отчёте, ни в выводе (H-136)."""

CULPRIT = "первый красный коммит"
CONTINUE_HINT = "разрешите конфликт в worktree, `git add` файлы и перезапустите с `--continue`"
ADVANCED = "продвинута на"
DIVERGED = "расходится с"
STATE_DROPPED = "запись состояния отброшена"
NO_TASK_COMMITS = "нет ни одного своего коммита"
ALREADY_TRANSFERRED = "уже перенесён"
SHARED_WITH = "общих с"
FAILED_TESTS = "Упавшие тесты"
NO_TEST_NAMES = "имён упавших тестов в выводе нет"
VERIFY_LOG = "журнал verify"
"""Тексты — константы: их читают тесты и ищут глазами в отчёте."""


def merge_command(branch: str, tip: str) -> str:
    """Команда слияния интеграционной ветки проверенной вершиной, без отправки."""
    script = OWNER_SCRIPT.replace("/", "\\")
    return (
        f"powershell -ExecutionPolicy Bypass -File {script} -Branch {branch} "
        f"-VerifiedTip {tip} -NoPush"
    )


class IntegrateError(Exception):
    """Источник или состояние не позволяют продолжать: код 2."""


@dataclass(frozen=True)
class Transfer:
    """Ветка волны и её задачи — единица переноса."""

    branch: str
    tasks: tuple[str, ...]
    day: str
    """Дата записи хендоффа (самая ранняя из задач ветки) или дата коммита."""
    day_source: str
    commits: tuple[tuple[str, str], ...]
    """`(sha, заголовок)` коммитов ветки сверх интеграционной ветки, снизу вверх."""
    shared: tuple[tuple[str, str], ...] = ()
    """`(sha, ветка)` коммитов этой ветки, уже взятых в перечень ветки раньше по
    порядку переноса (общая неслитая основа, F-115): здесь не переносятся."""


@dataclass
class State:
    """Что уже сделано для волны: начало и пары «оригинал → копия»."""

    path: Path
    start: str | None = None
    picked: list[tuple[str, str, str]] = field(default_factory=list)
    """`(оригинал, копия, ветка)`; копия пуста, пока cherry-pick не завершён."""

    @classmethod
    def load(cls, path: Path) -> State:
        state = cls(path)
        if not path.is_file():
            return state
        for line in path.read_text(encoding="utf-8").splitlines():
            kind, _, rest = line.partition("\t")
            if kind == "start":
                state.start = rest.strip()
            elif kind == "picked":
                original, _, tail = rest.partition("\t")
                copy, _, branch = tail.partition("\t")
                state.picked.append((original, copy, branch))
        return state

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lines = [f"start\t{self.start or ''}"]
        lines.extend(f"picked\t{o}\t{c}\t{b}" for o, c, b in self.picked)
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def originals(self) -> set[str]:
        return {original for original, _, _ in self.picked}

    def complete(self, original: str, copy: str) -> None:
        self.picked = [(o, copy if o == original and not c else c, b) for o, c, b in self.picked]

    def reconcile(self, history: list[tuple[str, str]], subjects_of: dict[str, str]) -> None:
        """Незавершённые записи после ручных действий координатора: cherry-pick
        он завершил сам — копия находится по заголовку среди коммитов ветки;
        отменил (`--abort`) — запись снимается, коммит будет перенесён снова."""
        taken = {copy for _, copy, _ in self.picked if copy}
        kept: list[tuple[str, str, str]] = []
        for original, copy, branch in self.picked:
            if copy:
                kept.append((original, copy, branch))
                continue
            wanted = subjects_of.get(original)
            found = next(
                (sha for sha, subject in history if subject == wanted and sha not in taken), None
            )
            if found is None:
                continue
            taken.add(found)
            kept.append((original, found, branch))
        self.picked = kept

    def drop_vanished(self, wt: Path) -> list[tuple[str, str, str]]:
        """Записи о копиях, которых в истории ветки больше нет (координатор
        переставил ветку руками, F-086): снимаются и возвращаются для печати —
        их оригиналы будут перенесены заново, а не сочтены перенесёнными."""
        dropped = [entry for entry in self.picked if entry[1] and not _is_ancestor(wt, entry[1])]
        if dropped:
            self.picked = [entry for entry in self.picked if entry not in dropped]
        return dropped


# --- git ------------------------------------------------------------------------------


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            [GIT, *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            env={**os.environ, "GIT_EDITOR": "true"},
        )
    except OSError as exc:
        raise IntegrateError(f"git недоступен: {exc}") from exc
    if check and result.returncode != 0:
        raise IntegrateError(f"git {' '.join(args)}: {result.stderr.strip() or 'отказ'}")
    return result


def _out(cwd: Path, *args: str) -> str:
    return _git(cwd, *args).stdout.strip()


def _ref_exists(root: Path, ref: str) -> bool:
    return _git(root, "rev-parse", "--verify", "--quiet", ref, check=False).returncode == 0


def _is_ancestor(cwd: Path, ref: str, of: str = "HEAD") -> bool:
    """`ref` достижим из `of` (в том числе равен ему); несуществующий `ref` — нет."""
    return _git(cwd, "merge-base", "--is-ancestor", ref, of, check=False).returncode == 0


def _count(cwd: Path, rev_range: str) -> int:
    return int(_out(cwd, "rev-list", "--count", rev_range) or 0)


def _subjects(cwd: Path, rev_range: str) -> list[tuple[str, str]]:
    out = _out(cwd, "log", "--reverse", "--format=%H%x09%s", rev_range)
    return [tuple(line.split("\t", 1)) for line in out.splitlines() if line]  # type: ignore[misc]


def _implemented(cwd: Path, ref: str) -> set[str]:
    done: set[str] = set()
    for line in _out(cwd, "log", "--format=%s", ref).splitlines():
        match = waves.COMMIT_TASK_RE.match(line)
        if match:
            done.add(f"{match.group(1)}-{match.group(2)}")
    return done


# --- состав волны ----------------------------------------------------------------------


def milestone_of(text: str) -> str | None:
    match = MILESTONE_RE.search(text)
    return None if match is None else match.group(1)


def wave_tasks(root: Path, backlog: str, number: int) -> tuple[str, ...]:
    path = root / backlog
    if not path.is_file():
        raise IntegrateError(f"бэклога нет: {backlog}")
    parsed = waves.parse_waves(path.read_text(encoding="utf-8"))
    if not parsed:
        raise IntegrateError(f"{waves.NO_TABLE} в {backlog}")
    for wave in parsed:
        if wave.number == number:
            if not wave.tasks:
                raise IntegrateError(
                    f"волна {number} без задач с номером — за владельцем: {wave.summary}"
                )
            return wave.tasks
    raise IntegrateError(f"волны {number} нет в таблице {backlog}")


def _local_branch(branches: tuple[str, ...], task: str) -> str:
    local = [b for b in branches if b.startswith(("t/", "h/"))]
    if len(local) > 1:
        raise IntegrateError(f"{task}: несколько веток — {', '.join(local)}; оставьте одну")
    if local:
        return local[0]
    return branches[0]


def pick_branches(
    root: Path, tasks: tuple[str, ...], done: set[str]
) -> tuple[dict[str, tuple[str, ...]], list[str]]:
    """Ветка → задачи волны, которые она несёт; и задачи, уже сданные в базе."""
    known = waves.task_branches(root)
    by_branch: dict[str, list[str]] = {}
    skipped: list[str] = []
    missing: list[str] = []
    for task in tasks:
        if task in done:
            skipped.append(task)
            continue
        if task not in known:
            missing.append(task)
            continue
        by_branch.setdefault(_local_branch(known[task], task), []).append(task)
    if missing:
        raise IntegrateError("у задач волны нет ветки — волна не сдана: " + ", ".join(missing))
    return {branch: tuple(tasks) for branch, tasks in by_branch.items()}, skipped


def _record_day(root: Path, branch: str, task: str) -> str | None:
    """Дата последней записи хендоффа задачи в дереве ветки."""
    names = _out(root, "ls-tree", "-r", "--name-only", branch, "--", check_handoff.RECORDS)
    days = []
    for name in names.splitlines():
        match = check_handoff.RECORD_NAME_RE.match(Path(name).name)
        if match and match.group(2) == task:
            days.append(match.group(1))
    return max(days) if days else None


def _commit_day(root: Path, branch: str, task: str) -> str | None:
    for sha, subject in _subjects(
        root, f"{DEFAULT_BASE}..{branch}" if _ref_exists(root, DEFAULT_BASE) else branch
    ):
        match = waves.COMMIT_TASK_RE.match(subject)
        if match and f"{match.group(1)}-{match.group(2)}" == task:
            return _out(root, "log", "-1", "--format=%cs", sha)
    return None


def plan_transfers(
    root: Path,
    head: str,
    by_branch: dict[str, tuple[str, ...]],
    order: tuple[str, ...],
    state: State,
    upstream: str = DEFAULT_BASE,
) -> list[Transfer]:
    """Единицы переноса в порядке дат записей хендоффа; коммиты — без тех, чей
    патч уже в `head`, без достижимых из `upstream` (`main`), без слияний и без
    уже перенесённых по состоянию (F-086: ветка задачи от нового `main`
    содержит чужие коммиты владельца и его слияния — их не переносят)."""
    transfers: list[Transfer] = []
    for branch, tasks in by_branch.items():
        days: list[tuple[str, str]] = []
        for task in tasks:
            day = _record_day(root, branch, task)
            if day is not None:
                days.append((day, "запись хендоффа"))
                continue
            commit_day = _commit_day(root, branch, task)
            if commit_day is not None:
                days.append((commit_day, "дата коммита — записи хендоффа нет"))
        day, source = min(days) if days else ("9999-99-99", "ни записи, ни коммита реализации")
        fresh = _out(
            root,
            "rev-list",
            "--reverse",
            "--right-only",
            "--cherry-pick",
            "--no-merges",
            f"{head}...{branch}",
            "--not",
            upstream,
        )
        picked = state.originals()
        commits = [
            (sha, _out(root, "log", "-1", "--format=%s", sha))
            for sha in fresh.splitlines()
            if sha and sha not in picked
        ]
        transfers.append(Transfer(branch, tasks, day, source, tuple(commits)))
    position = {task: index for index, task in enumerate(order)}
    transfers.sort(key=lambda t: (t.day, min(position.get(task, 99) for task in t.tasks)))
    return _dedupe(transfers)


def _dedupe(transfers: list[Transfer]) -> list[Transfer]:
    """Свести перечни по sha в порядке переноса (F-115, H-047): ветки задач от
    общей неслитой основы несут одни и те же её коммиты, а `--cherry-pick`
    сверяет с вершиной до первого переноса — без сведения основа шла бы с
    каждой веткой, и повторный патч поверх соседних правок конфликтует."""
    owner: dict[str, str] = {}
    result: list[Transfer] = []
    for transfer in transfers:
        own: list[tuple[str, str]] = []
        shared: list[tuple[str, str]] = []
        for sha, subject in transfer.commits:
            if sha in owner:
                shared.append((sha, owner[sha]))
            else:
                owner[sha] = transfer.branch
                own.append((sha, subject))
        result.append(replace(transfer, commits=tuple(own), shared=tuple(shared)))
    return result


# --- worktree ----------------------------------------------------------------------------


def _worktrees(root: Path) -> dict[str, Path]:
    """Ветка → путь worktree по `git worktree list --porcelain`."""
    found: dict[str, Path] = {}
    path: Path | None = None
    for line in _out(root, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            path = Path(line[len("worktree ") :]).resolve()
        elif line.startswith("branch ") and path is not None:
            found[line[len("branch refs/heads/") :]] = path
    return found


def ensure_worktree(root: Path, branch: str, base: str, wanted: Path) -> tuple[Path, bool]:
    """Worktree интеграционной ветки: существующий или новый. Возвращает путь и
    признак «ветка только что создана от базы»."""
    existing = _worktrees(root)
    if branch in existing:
        return existing[branch], False
    if wanted.exists():
        raise IntegrateError(f"каталог {wanted} занят, а ветка {branch} в нём не выписана")
    if _ref_exists(root, f"refs/heads/{branch}"):
        _git(root, "worktree", "add", str(wanted), branch)
        return wanted, False
    _git(root, "worktree", "add", "-b", branch, str(wanted), base)
    return wanted, True


def _pending_pick(wt: Path) -> str | None:
    result = _git(wt, "rev-parse", "--verify", "--quiet", "CHERRY_PICK_HEAD", check=False)
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def _unmerged(wt: Path) -> list[str]:
    return [
        line for line in _out(wt, "diff", "--name-only", "--diff-filter=U").splitlines() if line
    ]


# --- перенос --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Conflict:
    sha: str
    subject: str
    branch: str
    tasks: tuple[str, ...]
    files: tuple[str, ...]
    others: dict[str, tuple[str, ...]]
    """Файл → другие задачи волны, менявшие его."""


def _touchers(
    root: Path, base: str, transfers: list[Transfer], files: list[str]
) -> dict[str, tuple[str, ...]]:
    result: dict[str, tuple[str, ...]] = {}
    for name in files:
        tasks: list[str] = []
        for transfer in transfers:
            changed = _out(root, "diff", "--name-only", f"{base}...{transfer.branch}", "--", name)
            if changed:
                tasks.extend(transfer.tasks)
        result[name] = tuple(dict.fromkeys(tasks))
    return result


def transfer_all(
    root: Path, wt: Path, base: str, transfers: list[Transfer], state: State
) -> Conflict | None:
    for transfer in transfers:
        for sha, subject in transfer.commits:
            # Перечень мог быть построен до сведения (F-115, H-047): sha,
            # уже перенесённый этим запуском или прежним, второй раз не идёт.
            earlier = next((b for o, c, b in state.picked if o == sha and c), None)
            if earlier is not None:
                print(f"  {sha[:7]} {subject}: {ALREADY_TRANSFERRED} из {earlier}, пропущен")
                continue
            state.picked.append((sha, "", transfer.branch))
            state.save()
            result = _git(wt, "cherry-pick", sha, check=False)
            if result.returncode == 0:
                state.complete(sha, _out(wt, "rev-parse", "HEAD"))
                state.save()
                continue
            if "now empty" in result.stderr or "nothing to commit" in result.stderr:
                _git(wt, "cherry-pick", "--skip", check=False)
                state.picked = [entry for entry in state.picked if entry[0] != sha]
                state.save()
                print(f"  {sha[:7]} {subject}: уже в ветке, пропущен")
                continue
            files = _unmerged(wt)
            if not files:
                raise IntegrateError(f"cherry-pick {sha[:7]}: {result.stderr.strip()}")
            return Conflict(
                sha,
                subject,
                transfer.branch,
                transfer.tasks,
                tuple(files),
                _touchers(root, base, transfers, files),
            )
    return None


def finish_pending(wt: Path, state: State) -> list[str]:
    """Завершить начатый cherry-pick после разрешения координатором; вернуть
    неразрешённые файлы (пусто — завершён)."""
    pending = _pending_pick(wt)
    if pending is None:
        return []
    files = _unmerged(wt)
    if files:
        return files
    _git(wt, "cherry-pick", "--continue")
    state.complete(pending, _out(wt, "rev-parse", "HEAD"))
    state.save()
    return []


# --- verify ----------------------------------------------------------------------------------


def _split_command(command: str) -> list[str]:
    """Команда из строки: на Windows пути с обратной косой чертой — не экранирование."""
    if os.name == "nt":
        return [token.strip('"') for token in shlex.split(command, posix=False)]
    return shlex.split(command)


def _venv_scripts(wt: Path) -> Path:
    """Каталог инструментов `.venv` worktree — как его создаёт `uv sync`."""
    return wt / ".venv" / ("Scripts" if os.name == "nt" else "bin")


def _venv_python(wt: Path) -> Path:
    return _venv_scripts(wt) / ("python.exe" if os.name == "nt" else "python")


def verify_env(wt: Path) -> dict[str, str]:
    """Окружение шагов `verify` интеграции: каталог инструментов `.venv` worktree
    первым в PATH, прочее — как у консоли.

    `tasks.py` зовёт `pytest`, `ruff`, `mypy` голым именем из PATH
    (`tasks.TOOLS_FROM_PATH`); интерпретатор worktree для самого `tasks.py`
    этого не меняет. В волне 3 M-UI pytest шёл из `.venv` основного дерева, где
    новой зависимости волны (`python-multipart`) нет, и `verify` был ложно
    красным (F-100, класс F-087). Каталог ставится и тогда, когда `.venv` ещё
    нет: его создаст `uv sync`, а шаг `verify` без него не идёт."""
    env = {**os.environ, "PYTHONUTF8": "1"}
    scripts = str(_venv_scripts(wt))
    path = env.get("PATH")
    env["PATH"] = scripts + os.pathsep + path if path else scripts
    return env


def verify_log_path(root: Path, today: date, wave: int, label: str = "") -> Path:
    """Свободное имя журнала `verify` в outbox основного дерева (H-079):
    `<дата>-wave-N-verify[-<label>].log`, занятое — с суффиксом попытки `-2`,
    `-3`…: повтор после `--continue` и прогоны `--bisect` прежний не затирают."""
    outbox = root / OUTBOX
    outbox.mkdir(parents=True, exist_ok=True)
    stem = f"{today.isoformat()}-wave-{wave}-verify" + (f"-{label}" if label else "")
    path = outbox / f"{stem}.log"
    attempt = 1
    while path.exists():
        attempt += 1
        path = outbox / f"{stem}-{attempt}.log"
    return path


def _append(log: Path, text: str) -> None:
    with log.open("a", encoding="utf-8", newline="") as sink:
        sink.write(text)


def run_verify(
    wt: Path,
    command: str | None,
    timeout: float = VERIFY_STEP_TIMEOUT_SECONDS,
    log: Path | None = None,
) -> tuple[bool, str]:
    """`verify` в worktree; возвращает зелёный/красный и весь вывод шагов. Каждый
    шаг — с пределом времени: по истечении дерево процессов завершено, а
    вывод заканчивается строкой `ПРОВАЛ: …` с шагом и пределом — её читает
    `failed_steps`, как у обычного красного `verify`.

    Вывод всех шагов (строка `$ <шаг>` перед каждым) пишется целиком в `log`
    (H-079): прежде он жил во временном файле и терялся, а отчёт видел только
    хвост — сводка pytest в него не попадала. Без `log` — временный файл.

    Все шаги, и `--verify-command` тоже, идут с окружением `verify_env`. Без
    интерпретатора `.venv` после `uv sync` (или без `uv` и `.venv`) `tasks.py
    verify` не запускается: прежде он шёл интерпретатором консоли — чужими
    инструментами; теперь шаг красный строкой `NO_WORKTREE_VENV`."""
    if log is None:
        with tempfile.TemporaryDirectory(prefix="integrate-wave-") as scratch:
            return run_verify(wt, command, timeout, Path(scratch) / "verify.log")
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("", encoding="utf-8")
    ok = _run_steps(wt, command, timeout, log)
    return ok, log.read_text(encoding="utf-8", errors="replace")


def _run_steps(wt: Path, command: str | None, timeout: float, log: Path) -> bool:
    env = verify_env(wt)
    print("  " + STEP_TOOLS.format(scripts=_venv_scripts(wt)), flush=True)
    python = _venv_python(wt)
    runner_step: list[str] | None = None
    uv: str | None = None
    if command:
        steps = [_split_command(command)]
    else:
        steps = []
        uv = shutil.which("uv", path=env["PATH"])
        if uv:
            steps.append([uv, "sync", "--all-extras"])
        # Полный уровень обязателен (H-054): интеграция волны проверяет дерево,
        # которое уйдёт в main, а не изменения одной задачи.
        runner_step = [str(python), "tasks.py", "verify", VERIFY_LEVEL_FLAG]
        steps.append(runner_step)
    for step in steps:
        if step is runner_step and not python.is_file():
            note = NO_WORKTREE_VENV.format(path=python) + ("" if uv else f" ({NO_UV})")
            print(f"  {note}", flush=True)
            _append(log, f"\n{note}\nПРОВАЛ: {note}\n")
            return False
        print("  $ " + " ".join(step), flush=True)
        _append(log, "$ " + " ".join(step) + "\n")
        with log.open("ab") as sink:
            # Дескриптор наследует процесс шага: позиция — в конце, иначе на
            # Windows он писал бы поверх строки шага (дозапись там — забота CRT
            # родителя, не дескриптора).
            sink.seek(0, os.SEEK_END)
            result = runner.run_limited(
                step, timeout, cwd=wt, env=env, stdout=sink, stderr=subprocess.STDOUT
            )
        if result.expired:
            name = "verify" if step is runner_step else step[-1]
            note = VERIFY_TIMEOUT_TEXT.format(limit=runner.limit_text(timeout), step=name)
            note += "; " + runner.queue_wait_note(result.ran, result.queued)
            _append(log, f"\n{note}; дерево процессов завершено\nПРОВАЛ: {note}\n")
            return False
        if result.code != 0:
            return False
    return True


def failed_steps(output: str) -> str:
    match = FAILED_STEPS_RE.search(output)
    if match:
        return match.group(1).strip()
    tail = [line for line in output.strip().splitlines() if line.strip()]
    return tail[-1] if tail else "вывода нет"


def failed_tests(output: str) -> list[str]:
    """Строки краткой сводки pytest `FAILED …` / `ERROR …` из всего вывода, по
    порядку, без повторов и без усечения (H-079)."""
    return list(dict.fromkeys(line.rstrip() for line in FAILED_TEST_RE.findall(output)))


def no_names_line(output: str, log: Path | None) -> str:
    """Строка раздела «Упавшие тесты», когда имён в выводе нет (H-079, Н3: не
    пустой раздел и не молчание): распознанная причина и путь к журналу."""
    causes: list[str] = []
    match = FAILED_STEPS_RE.search(output)
    if match:
        causes.append(f"«ПРОВАЛ: {match.group(1).strip()}»")
    for marker in NO_NAMES_CAUSES:
        found = next((line.strip() for line in output.splitlines() if marker in line), None)
        if found is not None:
            causes.append(f"«{found}»")
    cause = "; ".join(causes) if causes else "в выводе не распознана"
    where = f"`{log}`" if log is not None else "не сохранён"
    return f"{NO_TEST_NAMES}; причина: {cause}; полный вывод — {where}"


def failed_tests_lines(output: str, log: Path | None, title: str = FAILED_TESTS) -> list[str]:
    """Раздел «Упавшие тесты» отчёта: заголовок с числом строк, путь к журналу
    и сами строки сводки — в блоке кода, как напечатал pytest."""
    names = failed_tests(output)
    head = f"## {title} ({len(names)})"
    if not names:
        return [head, "", no_names_line(output, log)]
    where = f"`{log}`" if log is not None else "не сохранён"
    return [head, "", f"Полный вывод — {where}.", "", "```", *names, "```"]


def print_failed_tests(output: str, log: Path | None, indent: str = "  ") -> None:
    names = failed_tests(output)
    if not names:
        print(f"{indent}{no_names_line(output, log)}", flush=True)
        return
    print(f"{indent}{FAILED_TESTS.lower()} ({len(names)}):", flush=True)
    for name in names:
        print(f"{indent}  {name}", flush=True)


@dataclass(frozen=True)
class Culprit:
    """Первый красный коммит `--bisect`: его вывод и журнал (H-079)."""

    sha: str
    output: str
    log: Path | None


def bisect(
    wt: Path,
    branch: str,
    copies: list[tuple[str, str]],
    command: str | None,
    timeout: float = VERIFY_STEP_TIMEOUT_SECONDS,
    log_for: Callable[[str], Path] | None = None,
) -> Culprit | None:
    """Первый красный коммит среди перенесённых (линейно, снизу вверх). Прогон
    каждого коммита — в свой журнал `log_for(sha)` (H-079); красный
    возвращается с выводом — отчёт называет его упавшие тесты."""
    culprit: Culprit | None = None
    try:
        for sha, _ in copies:
            _git(wt, "checkout", "-q", "--detach", sha)
            log = log_for(sha) if log_for is not None else None
            ok, output = run_verify(wt, command, timeout, log)
            if not ok:
                culprit = Culprit(sha, output, log)
                break
    finally:
        _git(wt, "checkout", "-q", branch)
    return culprit


# --- отчёт -----------------------------------------------------------------------------------


def _record_text(root: Path, branch: str, task: str) -> str | None:
    names = _out(root, "ls-tree", "-r", "--name-only", branch, "--", check_handoff.RECORDS)
    own = sorted(
        name
        for name in names.splitlines()
        if (m := check_handoff.RECORD_NAME_RE.match(Path(name).name)) and m.group(2) == task
    )
    if not own:
        return None
    return _out(root, "show", f"{branch}:{own[-1]}")


def agent_verify_line(record: str | None) -> str:
    if record is None:
        return "записи хендоффа нет"
    body = check_handoff.sections(record).get(check_handoff.DONE, "")
    for line in body.splitlines():
        if "verify" in line:
            return re.sub(r"^\s*[*-]\s*`?verify`?\s*[:—-]\s*", "", line).strip() or line.strip()
    return "строки verify в записи нет"


def owner_decisions(record: str | None) -> list[str]:
    if record is None:
        return []
    body = check_handoff.sections(record).get(check_handoff.SECTIONS[1], "")
    items: list[str] = []
    for line in body.splitlines():
        if check_handoff.BULLET_RE.match(line):
            items.append(check_handoff.BULLET_RE.sub("", line).strip())
        elif items and line.strip():
            items[-1] += " " + line.strip()
    return [item for item in items if item.lower().rstrip(".") != "нет"]


@dataclass(frozen=True)
class Row:
    task: str
    branch: str
    commits: tuple[tuple[str, str, str], ...]
    """`(копия, оригинал, заголовок)`."""
    verify: str
    day: str


def _rows(
    root: Path,
    wt: Path,
    state: State,
    by_branch: dict[str, tuple[str, ...]],
    transfers: list[Transfer],
) -> list[Row]:
    copies_by_branch: dict[str, list[tuple[str, str, str]]] = {}
    copy_of: dict[str, tuple[str, str, str]] = {}
    for original, copy, branch in state.picked:
        if copy:
            subject = _out(wt, "log", "-1", "--format=%s", copy)
            copies_by_branch.setdefault(branch, []).append((copy[:7], original[:7], subject))
            copy_of[original] = (copy[:7], original[:7], subject)
    # Ветка, все коммиты которой перенесены с более ранней веткой (F-115):
    # строка задачи называет эти копии, а не «перенос не завершён».
    for transfer in transfers:
        if transfer.branch not in copies_by_branch and transfer.shared:
            copies_by_branch[transfer.branch] = [
                copy_of[sha] for sha, _ in transfer.shared if sha in copy_of
            ]
    rows: list[Row] = []
    days = {t.branch: f"{t.day} ({t.day_source})" for t in transfers}
    for transfer in transfers:
        for task in transfer.tasks:
            record = _record_text(root, transfer.branch, task)
            rows.append(
                Row(
                    task,
                    transfer.branch,
                    tuple(copies_by_branch.get(transfer.branch, ())),
                    agent_verify_line(record),
                    days.get(transfer.branch, "—"),
                )
            )
    for branch, tasks in by_branch.items():
        if all(row.branch != branch for row in rows):
            for task in tasks:
                rows.append(
                    Row(
                        task,
                        branch,
                        tuple(copies_by_branch.get(branch, ())),
                        agent_verify_line(_record_text(root, branch, task)),
                        "—",
                    )
                )
    return rows


def write_report(
    root: Path,
    wt: Path,
    wave: int,
    milestone: str,
    branch: str,
    base: str,
    state: State,
    by_branch: dict[str, tuple[str, ...]],
    transfers: list[Transfer],
    skipped: list[str],
    verify_ok: bool,
    verify_output: str,
    culprit: Culprit | None,
    today: date,
    verify_log: Path | None = None,
) -> Path:
    rows = _rows(root, wt, state, by_branch, transfers)
    head = _out(wt, "rev-parse", "--short", "HEAD")
    copies = {copy for _, copy, _ in state.picked if copy}
    start = state.start or base
    all_commits = _subjects(wt, f"{start}..HEAD")
    service = [(sha[:7], subject) for sha, subject in all_commits if sha not in copies]
    lines = [
        f"# Интеграция волны {wave} вехи {milestone} — {today.isoformat()}",
        "",
        f"**Ветка:** `{branch}` (база `{base}`), worktree `{wt}`, HEAD `{head}`.",
        f"**Состояние:** {VERIFY_GREEN if verify_ok else VERIFY_RED}"
        + ("" if verify_ok else f" — шаг: {failed_steps(verify_output)}")
        + ".",
    ]
    if verify_log is not None:
        lines.append(f"**Журнал verify:** `{verify_log}`.")
    if culprit is not None:
        culprit_tasks = [
            row.task for row in rows if any(copy == culprit.sha[:7] for copy, _, _ in row.commits)
        ]
        lines.append(
            f"**{CULPRIT}:** `{culprit.sha[:7]}` — "
            + (", ".join(culprit_tasks) or "задача не определена")
            + (f"; журнал `{culprit.log}`" if culprit.log is not None else "")
            + "."
        )
    lines.extend(
        [
            "",
            "## Задачи волны",
            "",
            "| Задача | Ветка | Коммит в ветке (оригинал) | Суть | verify агента | Дата записи |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
    )
    for row in rows:
        commits = "<br>".join(f"`{copy}` (`{orig}`)" for copy, orig, _ in row.commits) or "—"
        subjects = "<br>".join(subject for _, _, subject in row.commits) or "перенос не завершён"
        lines.append(
            f"| {row.task} | `{row.branch}` | {commits} | {subjects} | {row.verify} | {row.day} |"
        )
    for task in skipped:
        lines.append(f"| {task} | — | — | {ALREADY_IN_BASE} | — | — |")
    lines.extend(["", f"## {MERGE_ORDER}", ""])
    lines.append(
        f"Сливается одна ветка `{branch}` целиком — коммиты уже стоят в порядке дат "
        "записей хендоффа; ветки задач после слияния избыточны (их коммиты перенесены копиями)."
    )
    lines.append("")
    if verify_ok:
        lines.append(f"{MERGE_BY_COORDINATOR}:")
        lines.append("")
        lines.append("```")
        lines.append(merge_command(branch, head))
        lines.append("```")
        lines.append("")
        lines.append(
            "Скрипт остановился (чужие правки в основном дереве, `main` ушёл вперёд) — "
            "волна всё равно сдана: причина остановки и эта команда — в отчёт волны "
            "владельцу, повтора слияния в цикле нет. Следующая волна стартует от "
            f"`main`, если ветка слита, иначе от `{branch}`: "
            f"`python tools/integrate_wave.py --wave {wave + 1}` продолжит ту же ветку "
            "(база по умолчанию — она сама)."
        )
    else:
        lines.append(f"{NO_MERGE_RED} — ветка остаётся, команды слияния нет (H-136).")
    lines.extend(["", f"## {SERVICE_COMMITS}", ""])
    if service:
        lines.extend(f"* `{sha}` {subject}" for sha, subject in service)
    else:
        lines.append("нет")
    lines.extend(["", "## Ждёт решения владельца", ""])
    decisions: list[str] = []
    for transfer in transfers:
        for task in transfer.tasks:
            for item in owner_decisions(_record_text(root, transfer.branch, task)):
                # Записи часто начинают пункт с номера своей задачи — не удваивать.
                text = item[len(task) + 1 :].strip() if item.startswith(f"{task}:") else item
                decisions.append(f"* {task}: {text}")
    lines.extend(dict.fromkeys(decisions) or ["нет"])
    if not verify_ok:
        # Упавшие тесты — до хвоста (H-079): сводка pytest печатается рано, за
        # ней десяток шагов, и в хвост из 40 строк она не попадает.
        lines.extend(["", *failed_tests_lines(verify_output, verify_log)])
        lines.extend(["", "## Хвост вывода verify", "", "```"])
        lines.extend(verify_output.strip().splitlines()[-40:])
        lines.append("```")
    if culprit is not None:
        title = f"{FAILED_TESTS} — {CULPRIT} `{culprit.sha[:7]}`"
        lines.extend(["", *failed_tests_lines(culprit.output, culprit.log, title)])
    lines.append("")
    outbox = root / OUTBOX
    outbox.mkdir(parents=True, exist_ok=True)
    path = outbox / f"{today.isoformat()}-wave-{wave}.md"
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return path


# --- команда ------------------------------------------------------------------------------------


def _print_conflict(conflict: Conflict, wave: int) -> None:
    print("")
    print(
        f"КОНФЛИКТ при переносе {conflict.sha[:7]} «{conflict.subject}» "
        f"из {conflict.branch} ({', '.join(conflict.tasks)}):"
    )
    for name in conflict.files:
        others = [t for t in conflict.others.get(name, ()) if t not in conflict.tasks]
        who = f" — файл меняли также {', '.join(others)}" if others else ""
        print(f"  {name}{who}")
    print(
        "Правило: один владелец на общий файл (таблица волн); правка — коммит "
        f"`chore(интеграция волны {wave}): …`, не `fix(T-NNN)`."
    )
    print(f"Дальше: {CONTINUE_HINT}.")


def run(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    tasks = wave_tasks(root, args.backlog, args.wave)
    milestone = args.milestone or milestone_of((root / args.backlog).read_text(encoding="utf-8"))
    if not milestone:
        raise IntegrateError("имя вехи в бэклоге не найдено — укажите --milestone")
    branch = f"m/{milestone}-waves"
    branch_exists = _ref_exists(root, f"refs/heads/{branch}")
    if args.base and branch_exists and not args.continue_:
        print(f"ветка {branch} уже есть — --base {args.base} не применяется, ветка продолжается")
    # `upstream` — откуда и куда сливается ветка: чужие коммиты в ветках задач
    # достижимы из него, и ветка, ставшая его предком, продвигается на него.
    upstream = args.base or DEFAULT_BASE
    if not _ref_exists(root, upstream):
        raise IntegrateError(f"базы {upstream} нет")
    base = args.base or (branch if branch_exists else DEFAULT_BASE)
    # Владелец слил интеграционную ветку и двинул `main` дальше (F-086): ветка —
    # предок `upstream`, начало волны — его вершина, иначе перечень переноса
    # и «уже в базе» считались бы от устаревшей точки.
    advance = (
        branch_exists
        and _is_ancestor(root, branch, upstream)
        and _out(root, "rev-parse", branch) != _out(root, "rev-parse", upstream)
    )
    # Состояние волны лежит в общем каталоге git — читается до создания worktree.
    common = Path(_out(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    state = State.load(common / STATE_DIR / f"{milestone}-wave-{args.wave}.tsv")
    # «Уже в базе» — по истории до начала волны, не по текущему HEAD ветки:
    # после конфликта в ней уже лежит часть коммитов этой же волны.
    if advance:
        start = _out(root, "rev-parse", upstream)
    else:
        start = state.start or _out(root, "rev-parse", branch if branch_exists else base)
    done = _implemented(root, start)
    # Проверка «у каждой задачи есть ветка» — до любых действий с git; задачи,
    # сданные уже в истории базы, ветки не требуют.
    by_branch, skipped = pick_branches(root, tasks, done)
    for task in skipped:
        print(f"{task}: {ALREADY_IN_BASE}")

    wanted = Path(args.worktree) if args.worktree else root.parent / f"{root.name}-wt-{milestone}"
    wt, created = ensure_worktree(root, branch, base, wanted)
    print(
        f"интеграционный worktree: {wt} (ветка {branch}, "
        + ("создана от " + base if created else "продолжается")
        + ")"
    )
    pending = _pending_pick(wt)
    if advance and pending is None:
        _git(wt, "checkout", "-q", "-B", branch, upstream)
        print(
            f"ветка {branch} — предок {upstream} (слита): {ADVANCED} {upstream} "
            f"{start[:7]}, начало волны — он же"
        )
        state.start = start
        state.save()
    elif branch_exists and not created and not _is_ancestor(root, upstream, branch):
        print(
            f"ветка {branch} {DIVERGED} {upstream}: своих коммитов "
            f"{_count(root, f'{upstream}..{branch}')}, новых в {upstream} — "
            f"{_count(root, f'{branch}..{upstream}')}; ветка продолжается от себя, "
            "слияние — скриптом после зелёного verify --full (H-136)"
        )
    if state.start is None:
        state.start = start
        state.save()

    if pending is not None:
        if not args.continue_:
            print(f"в {wt} не завершён cherry-pick: {CONTINUE_HINT}")
            return 1
        unresolved = finish_pending(wt, state)
        if unresolved:
            print("конфликт не разрешён, файлы:")
            for name in unresolved:
                print(f"  {name}")
            print(f"Дальше: {CONTINUE_HINT}.")
            return 1

    head = _out(wt, "rev-parse", "HEAD")
    for original, copy, from_branch in state.drop_vanished(wt):
        print(f"  {STATE_DROPPED}: {original[:7]} → {copy[:7]} ({from_branch}) — копии в ветке нет")
    if any(not copy for _, copy, _ in state.picked):
        originals = [original for original, copy, _ in state.picked if not copy]
        state.reconcile(
            _subjects(wt, f"{state.start}..HEAD"),
            {sha: _out(root, "log", "-1", "--format=%s", sha) for sha in originals},
        )
    state.save()
    transfers = plan_transfers(root, head, by_branch, tasks, state, upstream)
    # Ветка без единого своего коммита: чужое и слияния отфильтрованы, по
    # состоянию ничего не переносилось. Реализация уже в базе — «уже в базе»;
    # нет нигде — остановка до первого cherry-pick.
    in_base = _implemented(wt, "HEAD") | _implemented(root, upstream)
    picked_branches = {from_branch for _, _, from_branch in state.picked}
    for transfer in list(transfers):
        # Все коммиты ветки уже в перечне более ранней ветки (F-115) — её
        # реализация переносится с той, это не «нет своих коммитов».
        if transfer.commits or transfer.shared or transfer.branch in picked_branches:
            continue
        if not all(task in in_base for task in transfer.tasks):
            raise IntegrateError(
                f"{transfer.branch} ({', '.join(transfer.tasks)}): {NO_TASK_COMMITS} сверх "
                f"{upstream} и {branch} — в ветке задачи только чужие коммиты или слияния, "
                "а коммита реализации нет и в базе; волна не сдана"
            )
        transfers.remove(transfer)
        for task in transfer.tasks:
            skipped.append(task)
            print(f"{task}: {ALREADY_IN_BASE}")
    print("порядок переноса:")
    for transfer in transfers:
        shared = ""
        if transfer.shared:
            by_owner = dict.fromkeys(owner for _, owner in transfer.shared)
            shared = "  " + ", ".join(
                f"{SHARED_WITH} {owner}: {sum(1 for _, o in transfer.shared if o == owner)}"
                for owner in by_owner
            )
        print(
            f"  {transfer.day}  {transfer.branch}  {', '.join(transfer.tasks)}  "
            f"коммитов: {len(transfer.commits)}{shared}  ({transfer.day_source})"
        )
    conflict = transfer_all(root, wt, base, transfers, state)
    if conflict is not None:
        _print_conflict(conflict, args.wave)
        return 1

    print("verify в интеграционном worktree:")
    today = date.today()
    verify_log = verify_log_path(root, today, args.wave)
    print(f"  {VERIFY_LOG}: {verify_log}", flush=True)
    verify_ok, verify_output = run_verify(wt, args.verify_command, args.verify_timeout, verify_log)
    print(f"  {VERIFY_GREEN if verify_ok else VERIFY_RED + ' — ' + failed_steps(verify_output)}")
    if not verify_ok:
        print_failed_tests(verify_output, verify_log, "    ")
    culprit = None
    if not verify_ok and args.bisect:
        copies = [(copy, original) for original, copy, _ in state.picked if copy]
        culprit = bisect(
            wt,
            branch,
            copies,
            args.verify_command,
            args.verify_timeout,
            lambda sha: verify_log_path(root, today, args.wave, f"bisect-{sha[:7]}"),
        )
        if culprit is not None:
            print(f"  {CULPRIT}: {culprit.sha[:7]} (журнал {culprit.log})")
            print_failed_tests(culprit.output, culprit.log, "    ")
    report = write_report(
        root,
        wt,
        args.wave,
        milestone,
        branch,
        base,
        state,
        by_branch,
        transfers,
        skipped,
        verify_ok,
        verify_output,
        culprit,
        today,
        verify_log,
    )
    print(f"отчёт: {report}")
    if verify_ok:
        tip = _out(wt, "rev-parse", "--short", "HEAD")
        print(f"слияние в main — координатор (H-136): {merge_command(branch, tip)}")
    else:
        print(NO_MERGE_RED)
    return 0 if verify_ok else 1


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
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        description="Интеграция волны: cherry-pick веток задач, verify, отчёт."
    )
    parser.add_argument("--wave", type=int, required=True, help="номер волны в таблице бэклога")
    parser.add_argument(
        "--base",
        default=None,
        help="база интеграционной ветки (по умолчанию — она сама, иначе main)",
    )
    parser.add_argument("--backlog", default=waves.DEFAULT_BACKLOG, help="путь к бэклогу от корня")
    parser.add_argument("--milestone", default=None, help="имя вехи (по умолчанию — из бэклога)")
    parser.add_argument("--root", default=str(ROOT), help="корень дерева")
    parser.add_argument("--worktree", default=None, help="каталог интеграционного worktree")
    parser.add_argument(
        "--continue",
        dest="continue_",
        action="store_true",
        help="продолжить после разрешения конфликта",
    )
    parser.add_argument(
        "--bisect", action="store_true", help="при красном verify найти первый красный коммит волны"
    )
    parser.add_argument(
        "--verify-command",
        default=None,
        help="команда вместо uv sync + tasks.py verify (тесты); PATH — как у шагов, "
        ".venv worktree первым",
    )
    parser.add_argument(
        "--verify-timeout",
        type=float,
        default=VERIFY_STEP_TIMEOUT_SECONDS,
        help=f"предел на шаг verify в секундах (по умолчанию {VERIFY_STEP_TIMEOUT_SECONDS})",
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        return run(args)
    except IntegrateError as exc:
        sys.stderr.write(f"integrate_wave: {exc}\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
