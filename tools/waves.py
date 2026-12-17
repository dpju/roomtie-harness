"""Волны вехи: состав — из таблицы бэклога, состояние задач — из git.

Задача H-031. Остаток M2 (19–20 октября 2026) координатор вёл волнами, держа
состав и состояние в памяти сессии и в отчёте `.claude/outbox/M2-waves-…`;
после сброса контекста это терялось, а запуск задачи дважды удерживала только
дисциплина. Здесь ничего не хранится — как у `python tasks.py state` (H-021),
всё вычисляется при каждом вызове:

* **состав волн** — таблица «Волны» документа бэклога вехи (по умолчанию
  `docs/ui/backlog.md`): строки `| N | T-…, T-…, H-… | … | … |`, первая
  ячейка — номер волны, вторая — задачи. Номера берутся регулярным выражением,
  а не по запятым: в ячейке стоят пояснения словами; текст в скобках не
  читается — это комментарий, а не состав (как у `check_references`, F-022).
  Колонки «Что делит» и «Условие старта» не читаются вовсе: там зависимости.
  Порядок волн — порядок строк, скрипт его не меняет;
* **состояние задачи** — по git текущей ветки и по `tasks/`:
  `сдана` — в истории `HEAD` есть коммит реализации по `COMMIT_TASK_RE`
  проверки хендоффа (`feat/fix(T-NNN)`, `harness/feat(H-NNN)` — один признак
  на проект, Н16); `в работе` — такого коммита нет, но есть ветка
  `t/NNN-*` или `h/NNN-*` (локальная или удалённая; форма `t/071-072-slug`
  называет обе задачи); иначе `не начата`. Коммит в несли́той ветке задачу не
  сдаёт: интеграция (H-032) по этому и узнаёт, что переносить. Статус в
  карточке признаком не служит — он пишется рукой. Из карточки берётся лишь
  визуальный пункт критерия приёмки (строка «| Визуально |» или слово
  «критик» в колонке проверки): таким задачам бриф велит звать `critic`.

Команды:

    python tools/waves.py status [--backlog PATH] [--root PATH] [--ref REF]   # вся таблица
    python tools/waves.py next   [--backlog PATH] [--root PATH] [--ref REF] [--exit-code]

`next` печатает одну волну — первую, где есть задача не в состоянии «сдана»;
если такой нет — строку «волн не осталось» и волны без номеров задач (шлюз
владельца), код 0. Ошибка источника — нет файла, нет таблицы, git недоступен —
код 2: по этому выводу запускают агентов, и догадка «не начата» дороже отказа.

`--ref REF` — история, по которой считается «сдана»: по умолчанию `HEAD`
текущей ветки; цикл волн (H-033) передаёт интеграционную ветку
`m/<веха>-waves`, потому что сданное в ней до слияния в `main` не
попадает, а следующая волна стартует от неё. `--exit-code` у `next` —
машинный признак для цикла: код 3, когда волн не осталось (текст тот же);
без флага код 0 в обоих случаях, как прежде.

Только stdlib: вызывается из сессии координатора до любых установок.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

import check_handoff  # noqa: E402

GIT = "git"
DEFAULT_BACKLOG = "docs/ui/backlog.md"

COMMIT_TASK_RE = check_handoff.COMMIT_TASK_RE
"""Коммит реализации — тот же признак, что у проверки хендоффа и `tasks.py state`."""

TASK_RE = re.compile(r"\b([TH])-(\d{3})\b")
PARENTHESISED_RE = re.compile(r"\([^()]*\)")
WAVE_HEADER_RE = re.compile(r"^\|\s*Волна\s*\|", re.IGNORECASE)
TABLE_ROW_RE = re.compile(r"^\|(.+)\|\s*$")
BRANCH_RE = re.compile(r"(?:^|/)([th])/((?:\d{3}-)*\d{3})(?=-|$)")
"""Ветка задачи: `t/094-slug`, `h/031-slug`, `t/071-072-slug`; с префиксом
`origin/` — удалённая. Одни цифры (`t/094`) тоже считаются."""
CARD_RE = re.compile(r"^([TH])-(\d{3})-")
VISUAL_ROW_RE = re.compile(r"^\|\s*([^|]*)\|\s*([^|]*)\|", re.MULTILINE)

DONE = "сдана"
IN_PROGRESS = "в работе"
NOT_STARTED = "не начата"
NO_WAVES_LEFT = "волн не осталось"
EXIT_NO_WAVES_LEFT = 3
"""Код `next --exit-code`, когда все задачи с номерами сданы: 0 и 2 заняты
(«волна есть» и «источник недоступен»), 1 — общий признак отказа у оболочек."""
CRITIC_MARK = "визуальный пункт — critic до сдачи"
NO_CARD = "карточки нет"
NO_TABLE = "таблица «Волны» не найдена"


class WavesError(Exception):
    """Источник недоступен: файл, таблица или git. Состояние не вычислить."""


@dataclass(frozen=True)
class Wave:
    number: int
    tasks: tuple[str, ...]
    summary: str
    """Вторая ячейка строки как есть — для волн без номеров (шлюз) это всё описание."""


@dataclass(frozen=True)
class TaskState:
    state: str
    branches: tuple[str, ...]
    card: str | None
    visual: bool


@dataclass(frozen=True)
class WaveState:
    wave: Wave
    states: tuple[tuple[str, TaskState], ...]

    @property
    def done(self) -> int:
        return sum(1 for _, state in self.states if state.state == DONE)

    @property
    def finished(self) -> bool:
        return all(state.state == DONE for _, state in self.states)


def _cells(line: str) -> list[str] | None:
    match = TABLE_ROW_RE.match(line.strip())
    if match is None:
        return None
    return [cell.strip() for cell in match.group(1).split("|")]


def parse_waves(text: str) -> list[Wave]:
    """Волны из таблицы, чей заголовок начинается ячейкой «Волна». Нет таблицы — []."""
    waves: list[Wave] = []
    inside = False
    for line in text.splitlines():
        cells = _cells(line)
        if cells is None:
            inside = False
            continue
        if WAVE_HEADER_RE.match(line.strip()):
            inside = True
            continue
        if not inside or len(cells) < 2:
            continue
        if not cells[0].isdigit():
            continue
        summary = cells[1]
        numbers = TASK_RE.findall(PARENTHESISED_RE.sub(" ", summary))
        tasks = tuple(dict.fromkeys(f"{kind}-{digits}" for kind, digits in numbers))
        waves.append(Wave(int(cells[0]), tasks, summary))
    return waves


def _git(root: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            [GIT, *args],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise WavesError(f"git недоступен: {exc}") from exc
    if result.returncode != 0:
        raise WavesError(f"git {' '.join(args)}: {result.stderr.strip() or 'отказ'}")
    return result.stdout


def implemented_tasks(root: Path, ref: str | None = None) -> set[str]:
    """Задачи с коммитом реализации в истории `ref` (по умолчанию — текущей ветки)."""
    done: set[str] = set()
    for subject in _git(root, "log", "--format=%s", ref or "HEAD", "--").splitlines():
        match = COMMIT_TASK_RE.match(subject)
        if match:
            done.add(f"{match.group(1)}-{match.group(2)}")
    return done


def task_branches(root: Path) -> dict[str, tuple[str, ...]]:
    """Задача → ветки `t/NNN-*` / `h/NNN-*`, локальные и удалённые."""
    found: dict[str, list[str]] = {}
    refs = _git(root, "for-each-ref", "--format=%(refname:short)", "refs/heads", "refs/remotes")
    for name in refs.splitlines():
        match = BRANCH_RE.search(name.strip())
        if match is None:
            continue
        kind = match.group(1).upper()
        for digits in match.group(2).split("-"):
            found.setdefault(f"{kind}-{digits}", []).append(name.strip())
    return {task: tuple(sorted(branches)) for task, branches in found.items()}


def cards(root: Path) -> dict[str, Path]:
    tasks = root / "tasks"
    if not tasks.is_dir():
        return {}
    result: dict[str, Path] = {}
    for path in sorted(tasks.glob("*.md")):
        match = CARD_RE.match(path.name)
        if match:
            result.setdefault(f"{match.group(1)}-{match.group(2)}", path)
    return result


def has_visual_item(card: Path) -> bool:
    """Строка критерия приёмки с визуальным пунктом или критиком в колонке проверки."""
    text = card.read_text(encoding="utf-8")
    for first, second in VISUAL_ROW_RE.findall(text):
        if first.strip().lower().startswith("визуальн") or "критик" in second.lower():
            return True
    return False


def inspect(
    root: Path = ROOT, backlog: str = DEFAULT_BACKLOG, ref: str | None = None
) -> list[WaveState]:
    path = root / backlog
    if not path.is_file():
        raise WavesError(f"бэклога нет: {backlog}")
    waves = parse_waves(path.read_text(encoding="utf-8"))
    if not waves:
        raise WavesError(f"{NO_TABLE} в {backlog}")
    done = implemented_tasks(root, ref)
    branches = task_branches(root)
    known_cards = cards(root)
    result: list[WaveState] = []
    for wave in waves:
        states: list[tuple[str, TaskState]] = []
        for task in wave.tasks:
            if task in done:
                state = DONE
            elif task in branches:
                state = IN_PROGRESS
            else:
                state = NOT_STARTED
            card = known_cards.get(task)
            states.append(
                (
                    task,
                    TaskState(
                        state=state,
                        branches=branches.get(task, ()),
                        card=card.relative_to(root).as_posix() if card else None,
                        visual=has_visual_item(card) if card else False,
                    ),
                )
            )
        result.append(WaveState(wave, tuple(states)))
    return result


def _task_line(task: str, state: TaskState) -> str:
    notes: list[str] = []
    if state.state == IN_PROGRESS:
        notes.append("ветка " + ", ".join(state.branches))
    notes.append(state.card or NO_CARD)
    if state.visual:
        notes.append(CRITIC_MARK)
    return f"  {task}  {state.state:<10} {'; '.join(notes)}"


def _wave_lines(item: WaveState) -> list[str]:
    if not item.wave.tasks:
        return [
            f"волна {item.wave.number} — задач с номером нет, за владельцем: {item.wave.summary}"
        ]
    lines = [f"волна {item.wave.number} — сдано {item.done} из {len(item.wave.tasks)}"]
    lines.extend(_task_line(task, state) for task, state in item.states)
    return lines


def _head(root: Path, ref: str | None = None) -> str:
    if ref:
        head = _git(root, "log", "-1", "--format=%h", ref, "--").strip()
        return f"история {ref}, вершина {head}"
    branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD").strip()
    head = _git(root, "log", "-1", "--format=%h").strip()
    return f"ветка {branch}, HEAD {head}"


def next_unfinished(items: list[WaveState]) -> WaveState | None:
    """Первая волна с задачей не в состоянии «сдана»; нет такой — None.
    Волны без номеров (шлюз владельца) пропускаются: их машина не исполняет."""
    for item in items:
        if item.wave.tasks and not item.finished:
            return item
    return None


def render_status(root: Path = ROOT, backlog: str = DEFAULT_BACKLOG, ref: str | None = None) -> str:
    items = inspect(root, backlog, ref)
    lines = [f"# Волны {backlog} — {_head(root, ref)}", ""]
    for item in items:
        lines.extend(_wave_lines(item))
        lines.append("")
    return "\n".join(lines)


def render_next(root: Path = ROOT, backlog: str = DEFAULT_BACKLOG, ref: str | None = None) -> str:
    items = inspect(root, backlog, ref)
    lines = [f"# Следующая волна {backlog} — {_head(root, ref)}", ""]
    item = next_unfinished(items)
    if item is not None:
        lines.append(f"{_wave_lines(item)[0]} — первая с несданными задачами")
        lines.extend(_wave_lines(item)[1:])
        lines.append("")
        return "\n".join(lines)
    lines.append(f"{NO_WAVES_LEFT}: все задачи с номерами сданы")
    for item in items:
        if not item.wave.tasks:
            lines.extend(_wave_lines(item))
    lines.append("")
    return "\n".join(lines)


COMMANDS = {"status": render_status, "next": render_next}


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Волны вехи: состав из бэклога, состояние из git.")
    parser.add_argument("command", choices=sorted(COMMANDS))
    parser.add_argument("--backlog", default=DEFAULT_BACKLOG, help="путь к бэклогу от корня")
    parser.add_argument("--root", default=str(ROOT), help="корень дерева (для тестов)")
    parser.add_argument(
        "--ref",
        default=None,
        help="история, по которой считать «сдана» (по умолчанию HEAD; цикл волн — m/<веха>-waves)",
    )
    parser.add_argument(
        "--exit-code",
        action="store_true",
        help=f"у next: код {EXIT_NO_WAVES_LEFT}, когда волн не осталось (без флага — 0)",
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    root = Path(args.root).resolve()
    try:
        text = COMMANDS[args.command](root, args.backlog, args.ref)
        nothing_left = (
            args.command == "next"
            and next_unfinished(inspect(root, args.backlog, args.ref)) is None
        )
    except WavesError as exc:
        sys.stderr.write(f"waves: {exc}\n")
        return 2
    sys.stdout.write(text)
    if args.exit_code and nothing_left:
        return EXIT_NO_WAVES_LEFT
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
