"""Очередь слияний харнесса 3.0: порядок прихода, пачки, деление пополам, пауза на деплой (H-168).

Проект — `docs/harness3/architecture.md`, раздел «Очередь слияний, `verify` и
деплой». Тестировщик один, полный `verify` один: PRD из QA берутся в порядке
прихода; ждут несколько — пачкой (как очереди слияний GitHub и bors). Эпизод —
находка F-241: гонка двух скриптов слияния стёрла слияние; при N PRD в QA без
пачек они ждут N полных прогонов по ~11 мин (замер H-166).

    python tools/merge_queue.py status
        замок `main` и ждущие PRD в порядке прихода.
    python tools/merge_queue.py next [--day ГГГГ-ММ-ДД]
        что проверять: ждать замка (код 3), очередь пуста, или пачка
        `q/<дата>-<номера>` из всех ждущих (один PRD — пачка из одного).
    python tools/merge_queue.py run [--day …] [--worktree ПУТЬ]
        шаг очереди целиком: пачка, полный `verify` в worktree очереди,
        повтор нестабильного, деление пополам до виновника; печатает, что
        слить (ветка, вершина, команда скрипта слияния), кого вернуть в
        IN PROGRESS с причиной и кто остаётся в QA. Долгий (полный прогон на
        группу) — запускать в фоне.
    python tools/merge_queue.py ready --tip T [--done …] [--notes …] PRD-NNN …
        для `merge-branch.ps1 -Prd` (F-253, п. 3): в незавершённом слиянии
        (`git merge --no-commit`) — запись журнала тестировщика и переход
        QA → READY каждого PRD, оба файла в индекс; коммит слияния их несёт.

## Интерфейс для диспетчера (H-169)

* Состояние — **из статусов PRD в ветках** `p/PRD-NNN`, не слитых в основную
  ветку: статус PRD в работе живёт в его ветке (F-253). Файла состояния,
  расходящегося с PRD, нет. `waiting(root)` — ждущие в QA по порядку прихода:
  дата статуса `QA (ГГГГ-ММ-ДД)`, затем время коммита ветки, последним
  тронувшего `prd.md` (переход в QA — последняя правка `prd.md` ветки), затем
  номер.
* **Следующий шаг** — `plan(root, day=…)` → `Plan`: `action` — `WAIT` (замок
  `main` H-165 занят живым держателем, `holder` — кто), `EMPTY` или `CHECK`
  (`entries` — все ждущие, `branch` — имя пачки). Очередь не ждёт сама в
  цикле: диспетчер спрашивает `plan` снова на следующем опросе; ожидание в
  одном процессе — `wait_for_lock`.
* **Пачка** — `batch_branch(day, entries)` даёт имя `q/<дата>-<номера>`;
  `VerifyRunner.build` ставит ветку от основной и вливает в неё ветки PRD по
  порядку (`--no-ff`); ветка PRD с конфликтом в пачку не входит.
* **Проверка и деление** — `bisect(entries, run, flaky)`: `run(group)` —
  прогон группы (`Run`; настоящий — `VerifyRunner`, в тестах — подмена).
  Зелёная — `Outcome.merge` (одна вершина на всю группу). Красная, и все
  упавшие тесты — из известных нестабильных (`known_flaky`, находки
  `FLAKY_FINDINGS`), — один повтор до деления, он называется в
  `Outcome.retries` (журнал PRD его покажет, нестабильный тест не скрыт).
  Иначе деление пополам (левая половина — пришедшие раньше) до одиночек:
  красная одиночка — виновник (`Outcome.culprits`, причина — итог прогона и
  упавшие тесты). Сливается первая по приходу зелёная группа: её вершина
  проверена на текущей основной; прочие невиновные остаются в QA
  (`Outcome.requeue`) и идут следующей пачкой поверх новой основной. Обе
  половины зелёные при красной группе — несовместимость между ними: левая
  сливается, правая проверяется заново уже поверх неё.

Единичный PRD тоже идёт пачкой из одного: ветка `q/…` от основной с вливом
`p/PRD-NNN` — то же дерево, что влив основной в ветку PRD, но без правки
ветки PRD (предохранитель отказывает тестировщику во вливе в `p/`, F-253 (1)).

Только stdlib (Р11 ADR-0059): код 3.0 — для будущего плагина; имена проекта —
из `.harness/config.toml` (`[prd] dir`, `[git] main`, `[docs] findings`).
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Final

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import harness_config  # noqa: E402 — после пути `tools/`, как у прочих модулей
import main_lock  # noqa: E402
import prd  # noqa: E402
import prd_model as model  # noqa: E402

ROOT = TOOLS.parent

WAIT: Final = "ждать"
EMPTY: Final = "пусто"
CHECK: Final = "проверить"

BATCH_PREFIX: Final = "q/"
EXIT_WAIT: Final = 3
EXIT_ERROR: Final = 2

FLAKY_FINDINGS: Final[tuple[str, ...]] = ("F-167", "F-176", "F-255")
"""Находки об известных нестабильных тестах (тесты с пределом времени под
нагрузкой, файлы талонов Blender). Модули тестов, названные в их записях
журнала находок, — `known_flaky`. Новая находка того же класса — номер сюда."""

NODE_RE: Final = re.compile(r"tests/[\w./-]+?\.py(?:::[\w\[\].-]+)?")
FAILED_RE: Final = re.compile(r"^(?:FAILED|ERROR)\s+(?P<node>tests/\S+?\.py::\S+)")
INTERNAL_RE: Final = re.compile(r"INTERNALERROR.*?'(?P<node>tests/[^'@]+?\.py::[^'@]+)")
FINAL_RE: Final = re.compile(r"^(?:OK\b|ПРОВАЛ:)")
FINDING_HEAD_RE: Final = re.compile(r"^## (F-\d{3})\.")


class QueueError(Exception):
    """Шаг очереди не исполним: причина для человека."""


# --- состояние: ждущие PRD ------------------------------------------------------------


@dataclass(frozen=True)
class Entry:
    """PRD в QA, ждущий очереди."""

    number: str
    branch: str
    tip: str
    qa_date: str
    qa_time: int
    """Время коммита ветки (секунды эпохи), последним тронувшего `prd.md`."""


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    done = subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if check and done.returncode != 0:
        raise QueueError(f"git {' '.join(args)}: {(done.stderr or done.stdout).strip()}")
    return done


def _out(cwd: Path, *args: str) -> str:
    return _git(cwd, *args).stdout.strip()


def _ancestor(root: Path, older: str, newer: str) -> bool:
    return _git(root, "merge-base", "--is-ancestor", older, newer, check=False).returncode == 0


def _main(root: Path) -> str:
    return harness_config.load(root).git.main


def waiting(root: Path) -> list[Entry]:
    """PRD в QA из несли́тых веток `p/PRD-NNN`, в порядке прихода.

    Статус — `prd.effective_docs` (H-180): QA ветки при REJECTED дерева — не в
    очереди; своего чтения `prd.md` из веток у очереди нет."""
    branches = prd.branch_docs(root)
    docs = prd.effective_docs(root, branches=branches)
    found = []
    for number, head in branches.items():
        if docs[number].status != model.QA:
            continue
        stamp = _out(root, "log", "-1", "--first-parent", "--format=%ct", head.tip, "--", head.path)
        found.append(
            Entry(number, head.branch, head.tip, docs[number].status_date, int(stamp or 0))
        )
    return sorted(found, key=lambda e: (e.qa_date, e.qa_time, e.number))


# --- замок и план ---------------------------------------------------------------------


def lock_holder(
    root: Path, *, alive: main_lock.Alive = main_lock.pid_alive
) -> main_lock.Holder | None:
    """Живой держатель замка `main` (H-165); свободен или держатель умер — `None`."""
    holder = main_lock.read(main_lock.lock_path(root))
    return holder if holder is not None and alive(holder.pid) else None


def wait_for_lock(
    root: Path,
    *,
    poll_seconds: float,
    deadline_seconds: float,
    alive: main_lock.Alive = main_lock.pid_alive,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> main_lock.Holder | None:
    """Ждать, пока замок `main` свободен; `None` — свободен, иначе держатель на
    сроке. Замок не берётся: его берёт скрипт слияния."""
    end = clock() + deadline_seconds
    while True:
        holder = lock_holder(root, alive=alive)
        if holder is None or clock() >= end:
            return holder
        sleep(poll_seconds)


def batch_branch(day: str, entries: Sequence[Entry]) -> str:
    """`q/<дата>-<номера>`: номера без `PRD-`, в порядке прихода."""
    numbers = "-".join(e.number.removeprefix("PRD-") for e in entries)
    return f"{BATCH_PREFIX}{day}-{numbers}"


@dataclass(frozen=True)
class Plan:
    action: str
    entries: tuple[Entry, ...] = ()
    branch: str = ""
    holder: main_lock.Holder | None = None

    def describe(self) -> str:
        if self.action == WAIT and self.holder is not None:
            return f"{WAIT}: замок main держит {self.holder.describe()}"
        if self.action == EMPTY:
            return f"{EMPTY}: PRD в QA нет"
        numbers = ", ".join(e.number for e in self.entries)
        kind = "один PRD" if len(self.entries) == 1 else f"пачка из {len(self.entries)}"
        return f"{CHECK}: {kind} — {numbers}; ветка {self.branch}"


def plan(root: Path, *, day: str, alive: main_lock.Alive = main_lock.pid_alive) -> Plan:
    """Следующий шаг очереди: замок занят — ждать; иначе все ждущие пачкой."""
    holder = lock_holder(root, alive=alive)
    if holder is not None:
        return Plan(WAIT, holder=holder)
    entries = tuple(waiting(root))
    if not entries:
        return Plan(EMPTY)
    return Plan(CHECK, entries, batch_branch(day, entries))


# --- известные нестабильные -----------------------------------------------------------


def _findings_files(root: Path) -> list[Path]:
    """Шапка и части архива рядом с ней, затем файлы записей `findings/F-NNN.md`
    в каталоге шапки (запись на файл, H-190)."""
    current = root / harness_config.load(root).docs.findings
    parts = sorted(current.parent.glob(f"{current.stem}-*{current.suffix}"))
    records = sorted((current.parent / "findings").glob("F-*.md"))
    return [*parts, current, *records]


def known_flaky(root: Path, numbers: Iterable[str] = FLAKY_FINDINGS) -> frozenset[str]:
    """Модули тестов, названные в записях находок `numbers` журнала (все части)."""
    wanted = set(numbers)
    modules: set[str] = set()
    for path in _findings_files(root):
        if not path.is_file():
            continue
        inside = False
        for line in path.read_text(encoding="utf-8").splitlines():
            head = FINDING_HEAD_RE.match(line)
            if head or line.startswith("## "):
                inside = head is not None and head.group(1) in wanted
                continue
            if inside:
                modules.update(node.split("::", 1)[0] for node in NODE_RE.findall(line))
    return frozenset(modules)


def only_flaky(failed: Sequence[str], flaky: frozenset[str]) -> bool:
    """Упали только известные нестабильные: список не пуст, модуль каждого — в `flaky`."""
    return bool(failed) and all(node.split("::", 1)[0] in flaky for node in failed)


# --- прогон и деление -----------------------------------------------------------------


@dataclass(frozen=True)
class RunResult:
    """Итог прогона группы."""

    green: bool
    final: str
    """Итоговая строка `verify` дословно."""
    tip: str = ""
    """Проверенная вершина ветки пачки."""
    branch: str = ""
    failed: tuple[str, ...] = ()
    """Узлы упавших тестов."""
    conflicts: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    """PRD, чья ветка не влилась в пачку, → файлы конфликта."""


Run = Callable[[Sequence[Entry]], RunResult]


@dataclass(frozen=True)
class Culprit:
    entry: Entry
    reason: str


@dataclass
class Outcome:
    """Итог шага очереди."""

    merge: tuple[Entry, ...] = ()
    """Группа, проверенная зелёной на текущей основной: сливается одной вершиной."""
    result: RunResult | None = None
    """Прогон этой группы: ветка, вершина, итоговая строка."""
    culprits: list[Culprit] = field(default_factory=list)
    requeue: list[Entry] = field(default_factory=list)
    """Невиновные, проверенные не вместе с `merge`: остаются в QA до следующей пачки."""
    retries: list[str] = field(default_factory=list)
    runs: int = 0
    splits: int = 0


def halves(group: Sequence[Entry]) -> tuple[tuple[Entry, ...], tuple[Entry, ...]]:
    """Пополам; лишний — в левую, к пришедшим раньше."""
    middle = (len(group) + 1) // 2
    return tuple(group[:middle]), tuple(group[middle:])


def _reason(result: RunResult) -> str:
    failed = f"; упали: {', '.join(result.failed)}" if result.failed else ""
    where = f"; вершина {result.tip[:7]}" if result.tip else ""
    return f"{result.final}{failed}{where}"


def bisect(entries: Sequence[Entry], run: Run, flaky: frozenset[str]) -> Outcome:
    """Проверить группу; красную — делить пополам до виновника (см. docstring модуля)."""
    outcome = Outcome()

    def attempt(group: tuple[Entry, ...]) -> RunResult:
        result = run(group)
        outcome.runs += 1
        if not result.green and not result.conflicts and only_flaky(result.failed, flaky):
            numbers = ", ".join(e.number for e in group)
            first = result
            result = run(group)
            outcome.runs += 1
            verdict = "зелёный" if result.green else "красный"
            outcome.retries.append(
                f"повтор {numbers}: упали только известные нестабильные "
                f"({', '.join(first.failed)}), повтор {verdict}"
            )
        return result

    def check(group: tuple[Entry, ...]) -> tuple[tuple[Entry, ...], RunResult] | None:
        """Зелёная подгруппа, первая по приходу, или `None`; виновники и
        невиновные вне зелёной — в `outcome`."""
        if not group:
            return None
        result = attempt(group)
        if result.conflicts:
            clean = []
            for entry in group:
                files = result.conflicts.get(entry.number)
                if files is None:
                    clean.append(entry)
                else:
                    outcome.culprits.append(
                        Culprit(entry, f"конфликт с основной и пачкой: {', '.join(files)}")
                    )
            return check(tuple(clean))
        if result.green:
            return group, result
        if len(group) == 1:
            outcome.culprits.append(Culprit(group[0], _reason(result)))
            return None
        outcome.splits += 1
        left, right = halves(group)
        first = check(left)
        second = check(right)
        if first is not None and second is not None:
            outcome.requeue.extend(second[0])
        return first or second

    green = check(tuple(entries))
    if green is not None:
        outcome.merge, outcome.result = green
    culprits = {c.entry.number for c in outcome.culprits}
    merged = {e.number for e in outcome.merge}
    kept = {e.number for e in outcome.requeue}
    outcome.requeue.extend(e for e in entries if e.number not in culprits | merged | kept)
    arrival = {e.number: i for i, e in enumerate(entries)}
    outcome.requeue.sort(key=lambda e: arrival[e.number])
    return outcome


# --- настоящий прогон: ветка пачки и полный verify -------------------------------------


def parse_failed(output: str) -> tuple[str, ...]:
    """Узлы упавших тестов из вывода `verify`: строки `FAILED`/`ERROR` pytest и
    тест, на котором оборван прогон (`INTERNALERROR … '<узел>@группа'`)."""
    found: list[str] = []
    for line in output.splitlines():
        match = FAILED_RE.match(line.strip()) or INTERNAL_RE.search(line)
        if match and match.group("node") not in found:
            found.append(match.group("node"))
    return tuple(found)


def parse_final(output: str) -> str:
    """Последняя итоговая строка `verify` (`OK…` или `ПРОВАЛ: …`)."""
    lines = [line.strip() for line in output.splitlines() if FINAL_RE.match(line.strip())]
    return lines[-1] if lines else "итоговой строки verify нет"


VENV_TOOLS: Final[tuple[str, ...]] = ("ruff", "mypy", "pytest")
"""Инструменты, которые шаги `tasks.py` зовут голым именем из PATH
(`TOOLS_FROM_PATH`); без них в `.venv` очереди полный `verify` падает
`FileNotFoundError` без итоговой строки (F-275)."""


def _scripts(worktree: Path) -> Path:
    return worktree / ".venv" / ("Scripts" if sys.platform == "win32" else "bin")


def _python(worktree: Path) -> Path:
    return _scripts(worktree) / ("python.exe" if sys.platform == "win32" else "python")


def venv_env(worktree: Path, base: Mapping[str, str] | None = None) -> dict[str, str]:
    """Окружение прогона в worktree очереди: его `.venv` первым в PATH и в
    `VIRTUAL_ENV`. Диспетчер (`pythonw` из Планировщика, H-171) живёт с PATH
    пользователя без `.venv`, а `tasks.py` берёт `ruff`/`mypy`/`pytest` из
    PATH (F-275); как `tasks.py` разрешает инструменты вообще — F-087."""
    env = dict(os.environ if base is None else base)
    rest = env.get("PATH", "")
    env["PATH"] = os.pathsep.join(filter(None, (str(_scripts(worktree)), rest)))
    env["VIRTUAL_ENV"] = str(worktree / ".venv")
    return env


def missing_tools(worktree: Path) -> list[str]:
    """Инструменты `VENV_TOOLS`, которых нет в `.venv` worktree очереди."""
    suffix = ".exe" if sys.platform == "win32" else ""
    scripts = _scripts(worktree)
    return [name for name in VENV_TOOLS if not (scripts / f"{name}{suffix}").is_file()]


@dataclass
class VerifyRunner:
    """`Run` очереди: ветка пачки в своём worktree и полный `verify` в нём.

    Worktree очереди один (`<дерево>-queue` рядом с основным): пачки идут по
    одной, а окружение `uv sync` переиспользуется между прогонами."""

    root: Path
    day: str
    worktree: Path
    sync: Sequence[str] = ("uv", "sync", "--all-extras")
    log: Callable[[str], None] = print

    def build(self, group: Sequence[Entry]) -> tuple[str, str, dict[str, tuple[str, ...]]]:
        """Ветка пачки от основной с вливом веток группы; (ветка, вершина, конфликты)."""
        branch = batch_branch(self.day, group)
        main = _main(self.root)
        if not (self.worktree / ".git").exists():
            _git(self.root, "worktree", "add", "--detach", str(self.worktree), main)
        _git(self.worktree, "switch", "--discard-changes", "-C", branch, main)
        conflicts: dict[str, tuple[str, ...]] = {}
        for entry in group:
            merged = _git(
                self.worktree,
                "merge",
                "--no-ff",
                "-m",
                f"queue: {entry.branch} в {branch}",
                entry.branch,
                check=False,
            )
            if merged.returncode != 0:
                files = _out(self.worktree, "diff", "--name-only", "--diff-filter=U")
                _git(self.worktree, "merge", "--abort", check=False)
                conflicts[entry.number] = tuple(files.splitlines()) or ("(файлы не названы)",)
        return branch, _out(self.worktree, "rev-parse", "HEAD"), conflicts

    def __call__(self, group: Sequence[Entry]) -> RunResult:
        branch, tip, conflicts = self.build(group)
        if conflicts:
            return RunResult(False, "конфликт влива", tip, branch, conflicts=conflicts)
        self.log(f"verify уровня стороны: {branch} {tip[:7]}")
        env = venv_env(self.worktree)
        synced = subprocess.run(list(self.sync), cwd=self.worktree, env=env, check=False)
        if synced.returncode != 0:
            raise QueueError(f"{' '.join(self.sync)} в {self.worktree}: код {synced.returncode}")
        missing = missing_tools(self.worktree)
        if missing:
            raise QueueError(
                f"после {' '.join(self.sync)} в {_scripts(self.worktree)} нет: "
                f"{', '.join(missing)} — полный verify не запускался (F-275)"
            )
        done = subprocess.run(
            [str(_python(self.worktree)), "tasks.py", "verify"],
            cwd=self.worktree,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        output = done.stdout + done.stderr
        (self.worktree.parent / f"{self.worktree.name}-{tip[:7]}.log").write_text(
            output, encoding="utf-8", newline="\n"
        )
        final = parse_final(output)
        self.log(f"  {final}")
        return RunResult(done.returncode == 0, final, tip, branch, parse_failed(output))


def merge_command(result: RunResult, entries: Sequence[Entry]) -> str:
    numbers = ",".join(e.number for e in entries)
    return (
        "powershell -ExecutionPolicy Bypass -File .claude/outbox/merge-branch.ps1"
        f" -Branch {result.branch} -VerifiedTip {result.tip} -NoPush -Prd {numbers}"
        ' -PrdDone "verify: <итог дословно>; DoD: <строк> из <строк>"'
    )


def render(outcome: Outcome) -> list[str]:
    lines = [f"прогонов: {outcome.runs}, делений: {outcome.splits}"]
    lines += outcome.retries
    if outcome.merge and outcome.result is not None:
        numbers = ", ".join(e.number for e in outcome.merge)
        lines.append(
            f"слить: {numbers} — ветка {outcome.result.branch}, вершина {outcome.result.tip}, "
            f"итог: {outcome.result.final}"
        )
        lines.append(f"  {merge_command(outcome.result, outcome.merge)}")
    lines += [f"в {model.IN_PROGRESS}: {c.entry.number} — {c.reason}" for c in outcome.culprits]
    if outcome.requeue:
        lines.append(f"остаются в {model.QA}: " + ", ".join(e.number for e in outcome.requeue))
    return lines


# --- READY в коммите слияния (F-253, п. 3) -------------------------------------------


def record_ready(
    root: Path,
    numbers: Sequence[str],
    *,
    tip: str,
    done: str,
    notes: str = "",
    today: date | None = None,
) -> list[str]:
    """Журнал тестировщика и QA → READY каждого PRD в незавершённом слиянии `tip`.

    Слияние идёт (`MERGE_HEAD` — `tip`), коммита ещё нет: «слита в основную»
    для перехода значит «входит в сливаемую вершину». Вершина ветки PRD для
    проверки перехода — `tip` (у пачки проверена её вершина, ветка PRD — в
    ней). Файлы PRD — в индекс; отказ любого — `QueueError`, слияние
    отменяет вызывающий."""
    merging = _git(root, "rev-parse", "--verify", "--quiet", "MERGE_HEAD", check=False)
    head = merging.stdout.strip()
    full = _out(root, "rev-parse", tip)
    if merging.returncode != 0 or head != full:
        raise QueueError(
            f"слияния вершины {tip[:7]} в {root} не идёт (MERGE_HEAD {head[:7] or 'нет'})"
        )
    if not model.verify_counted(done):
        raise QueueError("в --done " + model.VERIFY_NOT_COUNTED.format(full=model.VERIFY_FULL_OK))
    main = _main(root)
    view = prd.GitView(
        tip=lambda _branch: full,
        merged=lambda sha: _ancestor(root, sha, full) or _ancestor(root, sha, main),
        verified=lambda sha: prd.verified_level(root, sha),
    )
    text = done if full[:7] in done else f"{done}; вершина {full}"
    shown: list[str] = []
    for number in numbers:
        branch_tip = _git(
            root, "rev-parse", "--verify", "--quiet", f"{model.BRANCH_PREFIX}{number}", check=False
        )
        if branch_tip.returncode == 0 and not _ancestor(root, branch_tip.stdout.strip(), full):
            raise QueueError(
                f"{number}: вершина ветки {model.BRANCH_PREFIX}{number} не входит в {full[:7]}"
            )
        values = {model.JOURNAL_DONE: text}
        if notes:
            values[model.JOURNAL_FIELDS[1]] = notes
        try:
            path = prd.journal(root, number, model.ROLE_TESTER, values, today=today)
            shown.append(
                prd.move(root, number, model.READY, role=model.ROLE_TESTER, today=today, git=view)
            )
        except prd.PrdError as error:
            raise QueueError(str(error)) from error
        folder = path.parent.relative_to(root).as_posix()
        _git(root, "add", "--", f"{folder}/{model.PRD_FILE}", f"{folder}/{model.JOURNAL_FILE}")
    return shown


# --- командная строка -----------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--root", type=Path, default=ROOT, help="дерево git")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="замок main и ждущие PRD")
    step = commands.add_parser("next", help="что проверять")
    step.add_argument("--day", default="")
    go = commands.add_parser("run", help="шаг очереди целиком (долгий)")
    go.add_argument("--day", default="")
    go.add_argument("--worktree", type=Path, default=None)
    ready = commands.add_parser("ready", help="READY в незавершённом слиянии")
    ready.add_argument("--tip", required=True)
    ready.add_argument("--done", default=os.environ.get("HARNESS_PRD_DONE", ""))
    ready.add_argument("--notes", default=os.environ.get("HARNESS_PRD_NOTES", ""))
    ready.add_argument("numbers", nargs="+")
    return parser


def _run(args: argparse.Namespace) -> int:
    root: Path = args.root
    day = getattr(args, "day", "") or date.today().isoformat()
    if args.command == "status":
        holder = lock_holder(root)
        print(f"замок main: {holder.describe() if holder else 'свободен'}")
        for entry in waiting(root):
            print(f"{entry.number} — {entry.branch} {entry.tip[:7]} — QA с {entry.qa_date}")
        return 0
    if args.command == "ready":
        numbers = [n for raw in args.numbers for n in re.split(r"[,\s]+", raw) if n]
        for line in record_ready(root, numbers, tip=args.tip, done=args.done, notes=args.notes):
            print(line)
        return 0
    step = plan(root, day=day)
    print(step.describe())
    if step.action == WAIT:
        return EXIT_WAIT
    if args.command == "next" or step.action == EMPTY:
        return 0
    worktree = args.worktree or root.parent / f"{root.name}-queue"
    runner = VerifyRunner(root, day, worktree)
    for line in render(bisect(step.entries, runner, known_flaky(root))):
        print(line)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = _parser().parse_args(argv)
    try:
        return _run(args)
    except (QueueError, prd.PrdError, harness_config.ConfigError) as error:
        print(f"СТОП: {error}")
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
