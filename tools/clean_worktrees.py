"""Уборка worktree задач и вех, чьё содержимое уже в `main`.

Задача H-065. К 29 ноября 2026 рядом с деревом накопилось 34 worktree
(`..\\<дерево>-wt-T020` … `-wt-M-Acc`), около 19 ГБ, все чистые и все слитые.
Копятся они по трём причинам: изоляция Agent (`isolation: "worktree"`) на этой
машине отказывает из-за регистра буквы диска, и координатор заводит worktree
задач руками; `integrate_wave.py` создаёт `..\\<дерево>-wt-<веха>` и не
убирает; шаг 8 скрипта слияния владельца удаляет ветки только из
`git branch --merged main`, а ветки задач переносятся cherry-pick'ом, и `main`
их предком не становится.

    python tasks.py worktrees                    # таблица вердиктов, ничего не меняет
    python tasks.py worktrees --apply            # git worktree remove + prune
    python tasks.py worktrees --apply --delete-branches   # и git branch -D убранных

Перебираются записи `git worktree list --porcelain`, кроме основного дерева.
Вердикт «оставить» с причиной, если:

* worktree заблокирован (`git worktree lock`), в нём извлечена `main` или это
  дерево, из которого запущена команда;
* в нём идёт cherry-pick, слияние, revert, rebase или bisect;
* есть незакоммиченное — `git status --porcelain` с неигнорируемыми
  неотслеживаемыми файлами (игнорируемое, вроде `.venv/`, не мешает);
* живая сессия доски (`tools/board.py`) трогала файл в нём — доска основного
  дерева и доска самого worktree;
* хотя бы один коммит `main..<ветка>` не доказан как вошедший в `main`;
* `main..<ветка>` пуст, а ветка — заготовка исполнителя (H-130, F-211): номер
  из имени `t/NNN-…` или `h/NNN-…` называет карточку `tasks/` в `main`, чей
  статус не «готово»/«сделана»/«сделано», либо worktree создан меньше суток
  назад. Пустое множество коммитов слитость не доказывает: оно такое же у
  worktree, выданного исполнителю минуту назад, — а незакоммиченного и касаний
  доски у него в первые минуты ещё нет. Время создания — старейшая отметка
  метаданных `git worktree` (`commondir`, `gitdir` в общем каталоге git) и
  файла `.git` копии; у записи без каталога его не измерить, держит только
  карточка. Карточка читается из `main`, а не из дерева: старая копия хранит
  статус на момент извлечения.

Иначе — «убрать». Коммит доказан, если (по порядку):

1. он предок `main` (такие в `main..<ветка>` не попадают вовсе);
2. `git cherry main <ветка>` помечает его `-` — равный патч;
3. журнал переноса `integrate_wave.py` называет его копию, и копия — предок
   `main`. Журнал — `<общий каталог git>/integrate-wave/<веха>-wave-N.tsv`,
   файл на волну, файлы не удаляются: читаются все, поэтому журнал
   накопительный без правки `integrate_wave.py`. Формат — тот, что пишет
   `integrate_wave.State.save` (сверяет тест).

Совпадение номера задачи в теме коммита доказательством не считается: два
коммита `feat(T-148)` — обычное дело (у переноса с правкой конфликта patch-id
расходится; на эпизоде 29.11.2026 — у 12 веток из 29).

Без `--apply` ничего не меняется. С `--apply` для «убрать» — `git worktree
remove` без `--force` (запись без каталога, `prunable`, снимает `prune`), затем
`git worktree prune`. Ветки остаются — любую копию можно пересоздать;
`--delete-branches` (только вместе с `--apply`) удаляет `git branch -D` ветки
убранных worktree. Отказ `worktree remove` (на Windows — файл занят) — строка с
причиной, остальные продолжаются, код возврата 1. Ошибка источника (не
репозиторий, нет `main`) — код 2. Размер копий не считается: `du` по 34 копиям
шёл больше пяти минут.

Только stdlib.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

import board  # noqa: E402

GIT = "git"
DEFAULT_MAIN = "main"
JOURNAL_DIR = "integrate-wave"
"""Каталог журнала переноса в общем каталоге git — `integrate_wave.STATE_DIR`
(сверяет тест: модуль интеграции здесь не импортируется, он тянет `tasks.py`)."""
JOURNAL_GLOB = "*.tsv"
BOARD_DIR = Path(".claude") / "board"
SESSION_ID = "__clean_worktrees__"
"""Имя для доски: `Board.others` исключает только его — видны все живые сессии."""

REMOVE = "убрать"
KEEP = "оставить"
REMOVABLE_LINE = "к уборке {count}"
APPLY_HINT = "python tasks.py worktrees --apply"
IN_PROGRESS = (
    ("CHERRY_PICK_HEAD", "cherry-pick"),
    ("MERGE_HEAD", "слияние"),
    ("REVERT_HEAD", "revert"),
    ("rebase-merge", "rebase"),
    ("rebase-apply", "rebase"),
    ("BISECT_LOG", "bisect"),
)
"""Файлы каталога git worktree, означающие незавершённую операцию."""
DIRTY_SHOWN = 3
UNPROVEN_SHOWN = 3

FRESH_SECONDS = 24 * 60 * 60
"""Моложе суток пустая ветка — заготовка исполнителя (H-130): исполнитель волны
коммитит в пределах сессии, суточная заготовка без коммита — уже не его."""
CREATION_MARKS = ("commondir", "gitdir")
"""Файлы каталога worktree в общем git, которые пишет `git worktree add`."""
BRANCH_TASK_RE = re.compile(r"^([th])/(\d{3,})(?:-|$)")
"""Номер задачи в имени ветки: `t/NNN-…` → T-NNN, `h/NNN-…` → H-NNN."""
TASKS_DIR = "tasks"
CARD_STATUS_RE = re.compile(r"^\*\*Статус:\*\*\s*(.+?)\s*$")
DONE_STATUS_WORDS = ("готово", "сделана", "сделано")
"""Первое слово статуса сданной карточки (в `tasks/` встречаются все три)."""
SPARE = "ветка без своих коммитов — заготовка исполнителя"


class CleanError(Exception):
    """Источник не позволяет вынести вердикты: код 2."""


@dataclass(frozen=True)
class Worktree:
    """Запись `git worktree list --porcelain`."""

    path: Path
    head: str
    branch: str | None
    """Короткое имя ветки; None — отделённый HEAD."""
    locked: str | None = None
    """Причина блокировки (пустая строка — без причины); None — не заблокирован."""
    prunable: bool = False


@dataclass(frozen=True)
class Verdict:
    worktree: Worktree
    remove: bool
    reason: str

    @property
    def word(self) -> str:
        return REMOVE if self.remove else KEEP


def _run(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            [GIT, *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise CleanError(f"git недоступен: {exc}") from exc


def _out(cwd: Path, *args: str) -> str:
    result = _run(cwd, *args)
    if result.returncode != 0:
        raise CleanError(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout.strip()


def _key(path: Path | str) -> str:
    """Сравнимый вид пути: регистр буквы диска и разделители на Windows
    расходятся (`c:` против `C:` — та же причина, по которой отказывает
    изоляция Agent)."""
    return os.path.normcase(str(Path(path).resolve()))


def _inside(path: str, directory: Path) -> bool:
    key, base = _key(path), _key(directory)
    return key == base or key.startswith(base.rstrip(os.sep) + os.sep)


def list_worktrees(root: Path) -> list[Worktree]:
    """Все записи `git worktree list --porcelain`, основное дерево первым."""
    found: list[Worktree] = []
    for block in _out(root, "worktree", "list", "--porcelain").split("\n\n"):
        fields: dict[str, str] = {}
        for line in block.splitlines():
            name, _, value = line.partition(" ")
            fields[name] = value
        if "worktree" not in fields or "bare" in fields:
            continue
        branch = fields.get("branch")
        found.append(
            Worktree(
                path=Path(fields["worktree"]),
                head=fields.get("HEAD", ""),
                branch=branch.removeprefix("refs/heads/") if branch else None,
                locked=fields.get("locked"),
                prunable="prunable" in fields,
            )
        )
    return found


def read_journal(root: Path) -> dict[str, list[str]]:
    """Оригинал → копии по всем журналам переноса `integrate_wave.py`.

    Запись без копии (cherry-pick не завершён) не доказывает ничего."""
    common = Path(_out(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    pairs: dict[str, list[str]] = {}
    directory = common / JOURNAL_DIR
    if not directory.is_dir():
        return pairs
    for path in sorted(directory.glob(JOURNAL_GLOB)):
        for line in path.read_text(encoding="utf-8").splitlines():
            fields = line.split("\t")
            if len(fields) < 3 or fields[0] != "picked":
                continue
            original, copy = fields[1].strip().lower(), fields[2].strip().lower()
            if original and copy and copy not in pairs.setdefault(original, []):
                pairs[original].append(copy)
    return {original: copies for original, copies in pairs.items() if copies}


def _operation(path: Path) -> str | None:
    git_dir = Path(_out(path, "rev-parse", "--absolute-git-dir"))
    for name, label in IN_PROGRESS:
        if (git_dir / name).exists():
            return label
    return None


def _dirty(path: Path) -> list[str]:
    out = _out(path, "status", "--porcelain", "--untracked-files=normal")
    return [line for line in out.splitlines() if line.strip()]


def _live_touchers(boards: list[Path], wt: Path) -> list[str]:
    """Живые сессии, трогавшие файл в `wt`, по доскам `boards` (корень дерева
    доски → её каталог)."""
    names: list[str] = []
    for tree in boards:
        base = tree / BOARD_DIR
        if not base.is_dir():
            continue
        for info in board.Board(base=base, root=tree).others(SESSION_ID):
            for touched in info.touched:
                absolute = touched if Path(touched).is_absolute() else str(tree / touched)
                if tree == wt or _inside(absolute, wt):
                    if info.short_id not in names:
                        names.append(info.short_id)
                    break
    return names


def _unproven(
    root: Path, main: str, rev: str, journal: dict[str, list[str]]
) -> tuple[list[str], bool]:
    """Коммиты `main..rev`, не доказанные как вошедшие в `main` (sha полностью),
    и признак «хоть один вошёл копией, а не родством».

    Копии узнаёт общий с пределом очереди признак `board.branch_in_main`
    (H-137): patch-id либо дата автора с заголовком. Коммиты слияния он не
    сравнивает; уборка строже — слияние ветки доказывает только журнал
    переноса: каталог удаляется, а разрешение конфликта в слиянии не
    копируется никуда.
    """
    try:
        presence = board.branch_in_main(root, rev, main)
    except board._GitUnavailableError as exc:
        raise CleanError(str(exc)) from exc
    merges = _out(root, "rev-list", "--reverse", "--merges", f"{main}..{rev}").split()
    unproven: list[str] = []
    copied = bool(presence.copied)
    for sha in [*presence.missing, *merges]:
        copies = journal.get(sha.lower(), [])
        if any(
            _run(root, "merge-base", "--is-ancestor", copy, main).returncode == 0 for copy in copies
        ):
            copied = True
            continue
        unproven.append(sha)
    return unproven, copied


def _without_own_commits(root: Path, main: str, wt: Worktree, rev: str) -> bool:
    """Ветка не несёт своих коммитов — заготовка, а не слитая работа.

    Пустой `main..<ветка>` этого не доказывает: он пуст и у ветки, слитой
    `merge --no-ff` или перемоткой. Признак — журнал ссылки ветки: ветка не
    сдвигалась с создания (все записи — её нынешняя вершина). Журнала нет
    (отделённый HEAD, журнал истёк) — вершина лежит на первородительской цепи
    `main`, то есть ветку взяли с `main`, а не влили в него."""
    if _out(root, "rev-list", "--max-count=1", f"{main}..{rev}"):
        return False
    tip = _out(root, "rev-parse", f"{rev}^{{commit}}").lower()
    if wt.branch:
        log = _run(root, "reflog", "show", "--format=%H", f"refs/heads/{wt.branch}", "--")
        shas = {line.strip().lower() for line in log.stdout.splitlines() if line.strip()}
        if log.returncode == 0 and shas:
            return shas == {tip}
    chain = _out(root, "rev-list", "--first-parent", main).split()
    return tip in {sha.lower() for sha in chain}


def _card_status(root: Path, main: str, branch: str | None) -> tuple[str, str] | None:
    """Номер задачи из имени ветки и статус её карточки в `main`; None — номера
    в имени нет, карточки в `main` нет или статус не указан."""
    match = BRANCH_TASK_RE.match(branch or "")
    if match is None:
        return None
    number = f"{match.group(1).upper()}-{match.group(2)}"
    listed = _run(root, "ls-tree", "-z", "--name-only", main, "--", f"{TASKS_DIR}/")
    if listed.returncode != 0:
        return None
    for name in listed.stdout.split("\0"):
        if not Path(name).name.startswith(f"{number}-") or not name.endswith(".md"):
            continue
        shown = _run(root, "show", f"{main}:{name}")
        if shown.returncode != 0:
            continue
        for line in shown.stdout.splitlines():
            status = CARD_STATUS_RE.match(line.strip())
            if status:
                return number, status.group(1)
    return None


def _card_done(status: str) -> bool:
    return status.lower().startswith(DONE_STATUS_WORDS)


def _age_seconds(wt: Worktree) -> float | None:
    """Сколько секунд назад создан worktree: старейшая отметка метаданных
    `git worktree add`. None — каталога нет, измерить нечем."""
    if wt.prunable or not wt.path.is_dir():
        return None
    admin = Path(_out(wt.path, "rev-parse", "--absolute-git-dir"))
    marks = [admin / name for name in CREATION_MARKS] + [wt.path / ".git"]
    stamps = [path.stat().st_mtime for path in marks if path.exists()]
    if not stamps:
        return None
    return time.time() - min(stamps)


def _spare(root: Path, main: str, wt: Worktree) -> str | None:
    """Причина держать ветку без своих коммитов (H-130) или None."""
    card = _card_status(root, main, wt.branch)
    if card is not None and not _card_done(card[1]):
        number, status = card
        return f"{SPARE}: карточка {number} «{status}»"
    age = _age_seconds(wt)
    if age is not None and age < FRESH_SECONDS:
        hours = max(0, int(age // 3600))
        return f"{SPARE}: worktree создан {hours} ч назад, моложе суток"
    return None


def _describe(root: Path, shas: list[str]) -> str:
    shown = [_out(root, "log", "-1", "--format=%h %s", sha) for sha in shas[:UNPROVEN_SHOWN]]
    more = f" и ещё {len(shas) - UNPROVEN_SHOWN}" if len(shas) > UNPROVEN_SHOWN else ""
    return "; ".join(shown) + more


def _verdict(
    root: Path,
    main: str,
    main_tree: Path,
    wt: Worktree,
    journal: dict[str, list[str]],
) -> Verdict:
    keep: list[str] = []
    if wt.locked is not None:
        keep.append("заблокирован (git worktree lock" + (f": {wt.locked})" if wt.locked else ")"))
    if wt.branch == main:
        keep.append(f"в нём извлечена {main}")
    if _key(wt.path) == _key(root):
        keep.append("дерево, из которого запущена команда")
    if not wt.prunable:
        operation = _operation(wt.path)
        if operation:
            keep.append(f"идёт {operation}")
        dirty = _dirty(wt.path)
        if dirty:
            more = f" и ещё {len(dirty) - DIRTY_SHOWN}" if len(dirty) > DIRTY_SHOWN else ""
            keep.append(
                "есть незакоммиченное: " + ", ".join(d.strip() for d in dirty[:DIRTY_SHOWN]) + more
            )
    sessions = _live_touchers([main_tree, wt.path], wt.path)
    if sessions:
        keep.append("живая сессия доски трогала файлы в нём: " + ", ".join(sessions))
    if keep:
        return Verdict(wt, False, "; ".join(keep))
    rev = wt.branch or wt.head
    if _without_own_commits(root, main, wt, rev):
        spare = _spare(root, main, wt)
        if spare:
            return Verdict(wt, False, spare)
    unproven, copied = _unproven(root, main, rev, journal)
    if unproven:
        described = _describe(root, unproven)
        return Verdict(wt, False, f"не доказано вхождение в {main} ({len(unproven)}): {described}")
    gone = "каталога нет, запись снимет git worktree prune; " if wt.prunable else ""
    if copied:
        return Verdict(wt, True, f"{gone}слита копиями в {main}")
    return Verdict(wt, True, f"{gone}все коммиты ветки уже в {main}")


def survey(root: Path, main: str = DEFAULT_MAIN) -> list[Verdict]:
    """Вердикт каждому worktree, кроме основного дерева; ничего не меняет."""
    if _run(root, "rev-parse", "--verify", "--quiet", f"{main}^{{commit}}").returncode != 0:
        raise CleanError(f"ветки {main} нет")
    worktrees = list_worktrees(root)
    if not worktrees:
        return []
    main_tree = worktrees[0].path
    journal = read_journal(root)
    return [_verdict(root, main, main_tree, wt, journal) for wt in worktrees[1:]]


def removable(root: Path, main: str = DEFAULT_MAIN) -> int:
    """Сколько worktree к уборке — для строки `tasks.py state`."""
    return sum(1 for verdict in survey(root, main) if verdict.remove)


def render(verdicts: list[Verdict]) -> str:
    lines = ["| путь | ветка | вердикт | причина |", "| --- | --- | --- | --- |"]
    for verdict in verdicts:
        wt = verdict.worktree
        branch = wt.branch or f"(отделённый HEAD {wt.head[:7]})"
        lines.append(f"| {wt.path} | {branch} | {verdict.word} | {verdict.reason} |")
    count = sum(1 for verdict in verdicts if verdict.remove)
    lines.extend(["", REMOVABLE_LINE.format(count=count)])
    return "\n".join(lines) + "\n"


def remove_worktree(root: Path, path: Path) -> str | None:
    """`git worktree remove` без `--force`; причина отказа или None."""
    result = _run(root, "worktree", "remove", str(path))
    if result.returncode != 0:
        return result.stderr.strip() or f"код {result.returncode}"
    return None


def apply(root: Path, verdicts: list[Verdict], delete_branches: bool) -> int:
    """Убрать worktree с вердиктом «убрать»; код 1, если был отказ."""
    failed = False
    removed: list[Worktree] = []
    for verdict in verdicts:
        if not verdict.remove:
            continue
        wt = verdict.worktree
        if not wt.prunable:
            reason = remove_worktree(root, wt.path)
            if reason is not None:
                failed = True
                print(f"не убран {wt.path}: {reason}")
                continue
        removed.append(wt)
        print(f"убран {wt.path}")
    prune = _run(root, "worktree", "prune")
    if prune.returncode != 0:
        failed = True
        print(f"git worktree prune: {prune.stderr.strip()}")
    if delete_branches:
        for wt in removed:
            if wt.branch is None:
                continue
            result = _run(root, "branch", "-D", wt.branch)
            if result.returncode != 0:
                failed = True
                print(f"ветка {wt.branch} не удалена: {result.stderr.strip()}")
            else:
                print(f"удалена ветка {wt.branch}")
    print(f"убрано {len(removed)}, отказов {sum(1 for v in verdicts if v.remove) - len(removed)}")
    return 1 if failed else 0


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        prog="python tasks.py worktrees",
        description="Уборка worktree, чьё содержимое уже в main (H-065).",
    )
    parser.add_argument("--root", default=str(ROOT), help="корень дерева (по умолчанию — это)")
    parser.add_argument("--main", default=DEFAULT_MAIN, help="ветка, куда сливают")
    parser.add_argument("--apply", action="store_true", help="git worktree remove + prune")
    parser.add_argument(
        "--delete-branches",
        action="store_true",
        help="с --apply: git branch -D ветки убранных worktree",
    )
    args = parser.parse_args(argv)
    if args.delete_branches and not args.apply:
        print("--delete-branches только вместе с --apply")
        return 2
    root = Path(args.root).resolve()
    try:
        verdicts = survey(root, args.main)
        sys.stdout.write(render(verdicts))
        if not args.apply:
            return 0
        return apply(root, verdicts, args.delete_branches)
    except CleanError as exc:
        print(f"уборка worktree невозможна: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
