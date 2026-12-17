"""Ветка PRD: шаги декомпозиции, сборка карточек в `p/PRD-NNN`, пересечения и
блокировка файлов контракта (H-163, роль тимлида).

Проект — `docs/harness3/architecture.md`, разделы «Декомпозиция внутри PRD» и
«Несколько PRD одновременно»; инструкция тимлида — `.claude/agents/teamlead.md`.

Карточки PRD тимлид пишет в `design.md` разделом «Карточки» — своим файлом:
`prd.md` правят продакт и владелец (Р3, предохранитель H-159), поэтому поля
«Карточки» в `prd_model.FIELDS` нет. Таблица:

    ## Карточки

    | Карточка | Зависит от | Файлы |
    | --- | --- | --- |
    | H-901 | — | tools/x.py, tests/harness/test_x.py |
    | H-902 | H-901 | docs/y.md |

Каталог в «Файлах» покрывает всё под ним (`docs/adr` — и `docs/adr/0060-….md`).

Команды:

    python tools/prd_branches.py plan PRD-NNN
        шаги: в шаге — карточки без взаимных зависимостей и без общих файлов
        (идут параллельно субагентами), зависимые и делящие файл — следующим
        шагом. Ошибка таблицы (повтор, неизвестная зависимость, цикл) — код 2.
    python tools/prd_branches.py overlaps PRD-NNN
        общие файлы с PRD в работе (IN PROGRESS, QA): обычный код —
        «параллельно, запись в журналы обоих», контракт — «блокировка».
    python tools/prd_branches.py lock PRD-NNN
        взять блокировку файлов контракта дизайна (`[harness3] contract_files`):
        держит их другой PRD в работе — код 3 и строки «ждать: файл — PRD-MMM
        (статус)», ничего не взято. Блокировка PRD, ушедшего из работы (READY —
        слит в основную ветку, REJECTED и далее), снимается сама.
    python tools/prd_branches.py unlock PRD-NNN
        снять свою блокировку.
    python tools/prd_branches.py merge PRD-NNN <карточка>... [--base main] [--worktree PATH]
        влить ветки карточек (`t/NNN-*`, `h/NNN-*`) в `p/PRD-NNN` слиянием
        `--no-ff` (merge, не rebase и не cherry-pick: история карточек цела,
        повторный влив — «уже влита»). Ветки PRD нет — создаётся от `--base`
        в worktree `../<дерево>-wt-PRD-NNN`. Конфликт — `merge --abort`, код 1,
        строка с файлом и карточкой; влитое до отказа остаётся.
    python tools/prd_branches.py sync PRD-NNN [--base main]
        влить основную ветку в `p/PRD-NNN` в её worktree (`--no-ff`, не rebase):
        возврат тестировщика «main ушёл вперёд, конфликт» исполняется этой
        командой, а не ручным `git merge`, тимлиду запрещённым (H-190, F-272).
        `--base` уже предок ветки PRD — «уже влита», код 0. Конфликт —
        `merge --abort`, код 1 и строка с файлами; ветка PRD не сдвигается.
        Незакоммиченные правки в worktree или нет ветки PRD — отказ, код 2.
    python tools/prd_branches.py status PRD-NNN
        карточки дизайна: ветка и влита ли в `p/PRD-NNN`; не влита хоть одна —
        код 1 (условие IN PROGRESS → QA: «все карточки сданы и влиты»).

Блокировки — файлы `<общий каталог git>/prd-locks/PRD-NNN` (перечень файлов
контракта PRD): общие для всех worktree, вне дерева и коммитов, как состояние
`tools/integrate_wave.py`. Взятие — под замком `prd-locks/.mutex` (создание с
`O_EXCL`), чтобы два тимлида не взяли одно и то же одновременно.

Влив в основную ветку скрипт не делает никогда: это тестировщик скриптом
слияния. `git merge` идёт подпроцессом в ветку PRD, не в `main`.

Только stdlib.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import harness_config  # noqa: E402 — после пути `tools/`
import prd_model as model  # noqa: E402

ROOT = TOOLS.parent
GIT = "git"
DEFAULT_BASE = "main"

CARDS_SECTION = "Карточки"
CARD_COLUMNS = ("Карточка", "Зависит от", "Файлы")
CARD_RE = re.compile(r"^([TH])-(\d{3,})$")
NO_DEPS = frozenset({"", "—", "-", "нет"})

HOLDING = (model.IN_PROGRESS, model.QA)
"""Статусы, в которых PRD держит файлы: в работе и до слияния в основную ветку
(QA → READY — слияние). R4D ещё не начат, READY уже слит."""

LOCK_DIR = "prd-locks"
MUTEX = ".mutex"
MUTEX_WAIT_SECONDS = 10.0

EXIT_CONFLICT = 1
EXIT_ERROR = 2
EXIT_WAIT = 3

PARALLEL = "параллельно, запись в журналы обоих"
CONTRACT = "контракт: блокировка, второй ждёт слияния первого"
WAIT = "ждать"
ALREADY_MERGED = "уже влита"
MERGED = "влита"
NOT_MERGED = "не влита"
NO_BRANCH = "нет ветки"


class PrdBranchError(Exception):
    """Команда не исполнима: таблица карточек, ветка, worktree."""


@dataclass(frozen=True)
class Card:
    number: str
    deps: tuple[str, ...]
    files: tuple[str, ...]


# --- таблица карточек и шаги --------------------------------------------------------


def _split(cell: str) -> tuple[str, ...]:
    parts = (part.strip().strip("`").strip() for part in cell.split(","))
    return tuple(part for part in parts if part and part not in NO_DEPS)


def parse_cards(design: str) -> list[Card]:
    """Раздел «Карточки» `design.md` → карточки в порядке таблицы."""
    body = model.parse_prd(design).sections.get(CARDS_SECTION, "")
    cards: list[Card] = []
    seen: set[str] = set()
    for row in model.table_rows(body):
        if not any(row):
            continue
        cells = [*row, "", ""]
        number = cells[0].strip("`").strip()
        if CARD_RE.match(number) is None:
            raise PrdBranchError(f"«{CARDS_SECTION}»: «{number}» — не номер карточки T-NNN/H-NNN")
        if number in seen:
            raise PrdBranchError(f"«{CARDS_SECTION}»: карточка {number} повторена")
        seen.add(number)
        cards.append(Card(number, _split(cells[1]), _split(cells[2])))
    for card in cards:
        unknown = [dep for dep in card.deps if dep not in seen]
        if unknown:
            raise PrdBranchError(
                f"«{CARDS_SECTION}»: {card.number} зависит от {', '.join(unknown)} — нет в таблице"
            )
    return cards


def covers(a: str, b: str) -> bool:
    """Один путь — тот же файл или каталог над другим."""
    a, b = a.strip("/"), b.strip("/")
    return a == b or b.startswith(a + "/") or a.startswith(b + "/")


def shared(left: Iterable[str], right: Iterable[str]) -> list[str]:
    """Пути `left`, которые задевает `right`."""
    others = list(right)
    return [path for path in left if any(covers(path, other) for other in others)]


def plan_steps(cards: Sequence[Card]) -> list[list[str]]:
    """Шаги декомпозиции: зависимые — после своих зависимостей, делящие файл —
    в разных шагах (первый по таблице — раньше). Цикл — ошибка с карточками."""
    done: set[str] = set()
    left = list(cards)
    steps: list[list[str]] = []
    while left:
        step: list[Card] = []
        for card in left:
            if not all(dep in done for dep in card.deps):
                continue
            if any(shared(card.files, other.files) for other in step):
                continue
            step.append(card)
        if not step:
            names = ", ".join(card.number for card in left)
            raise PrdBranchError(f"«{CARDS_SECTION}»: зависимости по кругу — {names}")
        steps.append([card.number for card in step])
        done.update(card.number for card in step)
        left = [card for card in left if card.number not in done]
    return steps


# --- каталог PRD ---------------------------------------------------------------------


@dataclass(frozen=True)
class Prd:
    number: str
    status: str
    cards: tuple[Card, ...]


def catalog(base: Path) -> dict[str, Prd]:
    """PRD каталога `base` по номеру: статус и карточки дизайна.

    Дизайн с ошибкой таблицы у чужого PRD не роняет команду: его файлы
    считаются пустыми, а ошибку называет `plan` того PRD."""
    found: dict[str, Prd] = {}
    if not base.is_dir():
        return found
    for entry in sorted(base.iterdir(), key=lambda path: path.name):
        match = model.DIR_RE.match(entry.name)
        if match is None or not entry.is_dir() or match.group(1) in found:
            continue
        prd_md = entry / model.PRD_FILE
        status = model.parse_prd(_read(prd_md)).status
        try:
            cards = tuple(parse_cards(_read(entry / model.DESIGN_FILE)))
        except PrdBranchError:
            cards = ()
        found[match.group(1)] = Prd(match.group(1), status, cards)
    return found


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def files_of(prd: Prd) -> list[str]:
    out: list[str] = []
    for card in prd.cards:
        out += [path for path in card.files if path not in out]
    return out


def contract_of(files: Iterable[str], contract: Sequence[str]) -> list[str]:
    return [path for path in files if any(covers(item, path) for item in contract)]


@dataclass(frozen=True)
class Overlap:
    other: str
    status: str
    path: str
    contract: bool

    def render(self) -> str:
        how = CONTRACT if self.contract else PARALLEL
        return f"{self.other} ({self.status}): {self.path} — {how}"


def overlaps(prds: Mapping[str, Prd], number: str, contract: Sequence[str]) -> list[Overlap]:
    """Файлы PRD `number`, общие с PRD в работе."""
    mine = files_of(_known(prds, number))
    found: list[Overlap] = []
    for other in prds.values():
        if other.number == number or other.status not in HOLDING:
            continue
        for path in shared(mine, files_of(other)):
            is_contract = bool(contract_of([path], contract))
            found.append(Overlap(other.number, other.status, path, is_contract))
    return found


def _known(prds: Mapping[str, Prd], number: str) -> Prd:
    if number not in prds:
        raise PrdBranchError(f"{number}: каталога PRD нет")
    return prds[number]


# --- блокировка файлов контракта -----------------------------------------------------


@dataclass(frozen=True)
class Blocker:
    path: str
    holder: str
    status: str

    def render(self) -> str:
        return f"{WAIT}: {self.path} — {self.holder} ({self.status})"


def lock_dir(root: Path) -> Path:
    common = _out(root, "rev-parse", "--git-common-dir")
    path = Path(common)
    return (path if path.is_absolute() else root / path) / LOCK_DIR


class _Mutex:
    def __init__(self, directory: Path) -> None:
        self.path = directory / MUTEX

    def __enter__(self) -> _Mutex:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + MUTEX_WAIT_SECONDS
        while True:
            try:
                os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            except FileExistsError:
                if time.monotonic() > deadline:
                    raise PrdBranchError(
                        f"замок блокировок занят дольше {MUTEX_WAIT_SECONDS:.0f} с: {self.path} "
                        "— другой тимлид берёт блокировку или замок остался от упавшего"
                    ) from None
                time.sleep(0.1)
            else:
                return self

    def __exit__(self, *_exc: object) -> None:
        self.path.unlink(missing_ok=True)


def _held(directory: Path) -> dict[str, list[str]]:
    held: dict[str, list[str]] = {}
    if directory.is_dir():
        for entry in sorted(directory.iterdir()):
            if model.NUMBER_RE.match(entry.name):
                lines = entry.read_text(encoding="utf-8").splitlines()
                held[entry.name] = [line for line in lines if line.strip()]
    return held


def lock(
    directory: Path, prds: Mapping[str, Prd], number: str, contract: Sequence[str]
) -> tuple[list[str], list[Blocker]]:
    """Взять файлы контракта PRD `number`: (взятые, кто мешает). Мешает хоть
    один — не берётся ничего. Блокировка PRD вне работы снимается."""
    wanted = contract_of(files_of(_known(prds, number)), contract)
    with _Mutex(directory):
        blockers: list[Blocker] = []
        for holder, paths in _held(directory).items():
            if holder == number:
                continue
            status = prds[holder].status if holder in prds else ""
            if status not in HOLDING:
                (directory / holder).unlink(missing_ok=True)
                continue
            blockers += [Blocker(path, holder, status) for path in shared(wanted, paths)]
        if blockers:
            return [], blockers
        target = directory / number
        if wanted:
            text = "".join(f"{path}\n" for path in wanted)
            target.write_text(text, encoding="utf-8", newline="\n")
        else:
            target.unlink(missing_ok=True)
        return wanted, []


def unlock(directory: Path, number: str) -> bool:
    target = directory / number
    existed = target.is_file()
    target.unlink(missing_ok=True)
    return existed


# --- git: ветки карточек и влив ------------------------------------------------------


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    done = subprocess.run(
        [GIT, *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", check=False
    )
    if check and done.returncode != 0:
        raise PrdBranchError(f"git {' '.join(args)}: {(done.stderr or done.stdout).strip()}")
    return done


def _out(cwd: Path, *args: str) -> str:
    return _git(cwd, *args).stdout.strip()


def _branch_exists(root: Path, branch: str) -> bool:
    ref = f"refs/heads/{branch}"
    return _git(root, "rev-parse", "--verify", "--quiet", ref, check=False).returncode == 0


def prd_branch(number: str) -> str:
    return f"{model.BRANCH_PREFIX}{number}"


def card_branch(root: Path, card: str) -> str | None:
    """Единственная локальная ветка карточки `t/NNN-*` / `h/NNN-*`; нет — `None`."""
    match = CARD_RE.match(card)
    if match is None:
        raise PrdBranchError(f"«{card}» — не номер карточки T-NNN/H-NNN")
    prefix = f"{match.group(1).lower()}/{match.group(2)}-"
    refs = _out(root, "for-each-ref", "--format=%(refname:short)", f"refs/heads/{prefix}*")
    names = [name for name in refs.splitlines() if name.strip()]
    if len(names) > 1:
        raise PrdBranchError(f"у {card} несколько веток: {', '.join(names)} — оставить одну")
    return names[0] if names else None


def _worktrees(root: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    path: Path | None = None
    for line in _out(root, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            path = Path(line[len("worktree ") :])
        elif line.startswith("branch refs/heads/") and path is not None:
            found[line[len("branch refs/heads/") :]] = path
    return found


def worktree_of(root: Path, branch: str) -> Path | None:
    """Каталог worktree ветки `branch`; не открыт — `None`."""
    return _worktrees(root).get(branch)


def _default_worktree(root: Path, number: str) -> Path:
    """`../<дерево>-wt-PRD-NNN` рядом с основным деревом — первым в `git worktree
    list`, — а не с тем worktree, откуда вызвана команда: из дерева карточки
    путь иначе вышел бы `<дерево>-wt-H163-wt-PRD-NNN` (прогон H-163)."""
    main = next(iter(_worktrees_all(root)), root)
    return main.parent / f"{main.name}-wt-{number}"


def _worktrees_all(root: Path) -> list[Path]:
    lines = _out(root, "worktree", "list", "--porcelain").splitlines()
    return [Path(line[len("worktree ") :]) for line in lines if line.startswith("worktree ")]


def ensure_worktree(root: Path, number: str, base: str, wanted: Path | None) -> Path:
    """Worktree ветки `p/PRD-NNN`: найденный, иначе новый (ветка — от `base`)."""
    branch = prd_branch(number)
    existing = _worktrees(root).get(branch)
    if existing is not None:
        return existing
    path = wanted or _default_worktree(root, number)
    if not _branch_exists(root, branch):
        _git(root, "worktree", "add", "-b", branch, str(path), base)
    else:
        _git(root, "worktree", "add", str(path), branch)
    return path


@dataclass(frozen=True)
class Conflict:
    card: str
    branch: str
    files: tuple[str, ...]

    def render(self, number: str) -> str:
        return (
            f"конфликт: {', '.join(self.files) or '(файл не назван git)'} — карточка "
            f"{self.card} ({self.branch}) в {prd_branch(number)}; влив отменён"
        )


def merge_cards(
    wt: Path, number: str, cards: Sequence[str]
) -> tuple[list[tuple[str, str]], Conflict | None]:
    """Влить карточки в ветку PRD, открытую в `wt`: [(карточка, итог)], конфликт.

    Остановка на первом конфликте: `merge --abort`, влитое до него остаётся."""
    if _out(wt, "status", "--porcelain", "--untracked-files=no"):
        raise PrdBranchError(f"в {wt} незакоммиченные правки — влив не начат")
    done: list[tuple[str, str]] = []
    for card in cards:
        branch = card_branch(wt, card)
        if branch is None:
            raise PrdBranchError(f"{card}: {NO_BRANCH} t/… или h/… — карточка не сдана")
        if _git(wt, "merge-base", "--is-ancestor", branch, "HEAD", check=False).returncode == 0:
            done.append((card, ALREADY_MERGED))
            continue
        message = f"merge({number}): {card} — {branch}"
        merged = _git(wt, "merge", "--no-ff", "--no-edit", "-m", message, branch, check=False)
        if merged.returncode != 0:
            files = _out(wt, "diff", "--name-only", "--diff-filter=U").splitlines()
            _git(wt, "merge", "--abort", check=False)
            return done, Conflict(card, branch, tuple(name for name in files if name))
        done.append((card, MERGED))
    return done, None


@dataclass(frozen=True)
class SyncConflict:
    """Конфликт влива основной ветки в ветку PRD: что вливали и какие файлы."""

    base: str
    files: tuple[str, ...]

    def render(self, number: str) -> str:
        return (
            f"конфликт: {', '.join(self.files) or '(файл не назван git)'} — {self.base} "
            f"в {prd_branch(number)}; влив отменён, ветка PRD не сдвинута"
        )


def sync_base(root: Path, number: str, base: str) -> tuple[Path, str, SyncConflict | None]:
    """Влить `base` в `p/PRD-NNN` в её worktree: (worktree, итог, конфликт).

    Ветку не создаёт: влив основной ветки нужен ветке, которая уже есть и
    разошлась с `base` (F-272). Worktree ветки нет — открывается рядом с
    основным деревом, как у `merge`."""
    branch = prd_branch(number)
    if not _branch_exists(root, branch):
        raise PrdBranchError(f"{branch}: {NO_BRANCH} — вливать {base} некуда")
    wt = ensure_worktree(root, number, base, None)
    if _out(wt, "status", "--porcelain", "--untracked-files=no"):
        raise PrdBranchError(f"в {wt} незакоммиченные правки — влив не начат")
    if _git(wt, "merge-base", "--is-ancestor", base, "HEAD", check=False).returncode == 0:
        return wt, ALREADY_MERGED, None
    message = f"merge({number}): {base} в {branch}"
    merged = _git(wt, "merge", "--no-ff", "--no-edit", "-m", message, base, check=False)
    if merged.returncode != 0:
        files = _out(wt, "diff", "--name-only", "--diff-filter=U").splitlines()
        _git(wt, "merge", "--abort", check=False)
        return wt, NOT_MERGED, SyncConflict(base, tuple(name for name in files if name))
    return wt, MERGED, None


def card_status(root: Path, number: str, cards: Sequence[Card]) -> list[tuple[str, str]]:
    """[(карточка, «ветка: влита / не влита» или «нет ветки»)] относительно `p/PRD-NNN`."""
    branch = prd_branch(number)
    has_prd = _branch_exists(root, branch)
    rows: list[tuple[str, str]] = []
    for card in cards:
        own = card_branch(root, card.number)
        if own is None:
            rows.append((card.number, NO_BRANCH))
            continue
        inside = has_prd and (
            _git(root, "merge-base", "--is-ancestor", own, branch, check=False).returncode == 0
        )
        rows.append((card.number, f"{own}: {MERGED if inside else NOT_MERGED}"))
    return rows


# --- команды -------------------------------------------------------------------------


def _base(root: Path) -> Path:
    relative = harness_config.load(root).prd.dir
    if not relative:
        raise PrdBranchError(f"в {harness_config.CONFIG_RELATIVE} не задан [prd] dir")
    return root.joinpath(*relative.split("/"))


def _contract(root: Path) -> tuple[str, ...]:
    return tuple(harness_config.load(root).harness3_settings().contract_files)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", type=Path, default=ROOT)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, about in (
        ("plan", "шаги декомпозиции по таблице «Карточки» design.md"),
        ("overlaps", "общие файлы с PRD в работе"),
        ("lock", "взять блокировку файлов контракта"),
        ("unlock", "снять свою блокировку"),
        ("status", "карточки дизайна: влиты ли в p/PRD-NNN"),
    ):
        commands.add_parser(name, help=about).add_argument("number")
    sync_cmd = commands.add_parser("sync", help="влить основную ветку в p/PRD-NNN")
    sync_cmd.add_argument("number")
    sync_cmd.add_argument("--base", default=DEFAULT_BASE)
    merge_cmd = commands.add_parser("merge", help="влить ветки карточек в p/PRD-NNN")
    merge_cmd.add_argument("number")
    merge_cmd.add_argument("cards", nargs="+")
    merge_cmd.add_argument("--base", default=DEFAULT_BASE)
    merge_cmd.add_argument("--worktree", type=Path, default=None)
    return parser


def _run(args: argparse.Namespace) -> int:
    root: Path = args.root.resolve()
    number: str = args.number
    if model.NUMBER_RE.match(number) is None:
        raise PrdBranchError(f"«{number}» — не номер PRD-NNN")
    if args.command == "sync":
        # Каталог PRD не нужен: влив касается только ветки и её worktree.
        wt, state, sync_conflict = sync_base(root, number, args.base)
        print(f"ветка {prd_branch(number)}: {wt}")
        if sync_conflict is not None:
            print(sync_conflict.render(number))
            return EXIT_CONFLICT
        print(f"{args.base} — {state}")
        print(f"вершина {prd_branch(number)}: {_out(wt, 'rev-parse', 'HEAD')}")
        return 0
    prds = catalog(_base(root))
    if args.command == "plan":
        design = _read(_dir_of(root, number) / model.DESIGN_FILE)
        for index, step in enumerate(plan_steps(parse_cards(design)), start=1):
            print(f"шаг {index}: {', '.join(step)}")
        return 0
    if args.command == "overlaps":
        found = overlaps(prds, number, _contract(root))
        for item in found:
            print(item.render())
        if not found:
            print("пересечений с PRD в работе нет")
        return 0
    if args.command == "lock":
        taken, blockers = lock(lock_dir(root), prds, number, _contract(root))
        for blocker in blockers:
            print(blocker.render())
        if blockers:
            return EXIT_WAIT
        print(f"взято: {', '.join(taken)}" if taken else "файлов контракта в дизайне нет")
        return 0
    if args.command == "unlock":
        print("снято" if unlock(lock_dir(root), number) else "блокировки не было")
        return 0
    if args.command == "status":
        rows = card_status(root, number, _known(prds, number).cards)
        for card, state in rows:
            print(f"{card} — {state}")
        if not rows:
            print(f"в {model.DESIGN_FILE} нет раздела «{CARDS_SECTION}» с карточками")
            return EXIT_CONFLICT
        return 0 if all(state.endswith(f": {MERGED}") for _, state in rows) else EXIT_CONFLICT
    wt = ensure_worktree(root, number, args.base, args.worktree)
    print(f"ветка {prd_branch(number)}: {wt}")
    done, conflict = merge_cards(wt, number, args.cards)
    for card, state in done:
        print(f"{card} — {state}")
    if conflict is not None:
        print(conflict.render(number))
        return EXIT_CONFLICT
    print(f"вершина {prd_branch(number)}: {_out(wt, 'rev-parse', 'HEAD')}")
    return 0


def _dir_of(root: Path, number: str) -> Path:
    base = _base(root)
    for entry in sorted(base.iterdir()) if base.is_dir() else []:
        match = model.DIR_RE.match(entry.name)
        if match and match.group(1) == number and entry.is_dir():
            return entry
    raise PrdBranchError(f"{number}: каталога PRD нет в {base}")


def main(argv: Sequence[str] | None = None) -> int:
    # Вывод — UTF-8, как у `prd.py`: консоль Windows без PYTHONIOENCODING
    # печатает кириллицу кодовой страницей, и сессия роли читала кракозябры
    # (прогон H-163).
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        return _run(_parser().parse_args(argv))
    except PrdBranchError as error:
        print(f"prd_branches: {error}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
