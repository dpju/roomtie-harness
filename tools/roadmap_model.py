"""Модель роадмапа и карточек: задачи, вехи, волны, зависимости, DoD, даты из git.

Задача H-109 (веха M-Harness2). Эпизод — F-021: карточка зависела от задачи,
стоящей позже неё в дорожной карте, и нашли это только проверкой H-011; порядок,
зависимости и критерии сотен строк `product/roadmap.md` и карточек `tasks/`
сводил в голове координатор. Модель собирает их одним вызовом `load(root)` —
для доски (разделы «Роадмап продукта» H-119 и «Роадмап харнесса» H-120) и для
человека (`python tools/roadmap_model.py`).

Что читается и откуда — пути из настроек `.harness/config.toml` (H-104,
`[docs] roadmap`, `tasks`, `backlogs`; `[git] main`, `implementation_commit`);
вшитых путей проекта здесь нет:

* **вехи** — разделы `### M….` дорожной карты со строкой `**Задачи:**`; порядок
  вех — порядок разделов, порядок задач — порядок в строке;
* **задача продукта** `T-XXX` — строки таблиц этапов `| T-XXX | описание |
  артефакт |` и строки `**Задачи:**`; карточка `tasks/T-XXX-*.md` — её статус
  (первая строка `**Статус:**`), «Зависит от» и DoD (тело раздела «Критерий
  приёмки» текстом). Задача вне строк `**Задачи:**` вехи не имеет
  (`milestone = None`) и стоит после задач вех в порядке строк карты;
* **карточка харнесса** `H-NNN` — название, статус и его группа (как у панели
  доски `tools/board_page.py`: в очереди / в работе / предложение / готово /
  прочее), пометка вехи и волны из статуса («веха M-Harness2, волна 2»,
  «волна 3 вехи M-Harness»), источник (поле «Источник» с продолжением —
  разбор `tools/check_harness_sources.py`), «Зависит от», DoD, признак урока
  (раздел `## Урок`, формат H-115);
* **волны** — таблицы «Волны» бэклогов из настроек; разбор
  `tools/waves.py` (`parse_waves`), не копия;
* **даты из git** — начало: коммит, добавивший файл карточки; конец: первый
  коммит реализации (признак из настроек, `COMMIT_TASK_RE` проверки хендоффа)
  в истории основной ветки. Коммит в несли́той ветке задачу не сдаёт. Дата —
  дата автора (`%aI`): перенос коммита между ветками при интеграции волны
  меняет дату коммиттера, но не время работы. Всё — **одним** вызовом
  `git log` на всю историю основной ветки (`--relative` к каталогу карточек
  оставляет в выводе все коммиты, а имена файлов — только карточек). Нет
  карточки или коммита — `None`: плановых дат модель не выдумывает (Н1, Р1).

«Зависит от» разбирает `check_references.parse_depends` — тот же разбор, что
у сверки порядка зависимостей (номера в скобках — пояснение, F-022; Н16); от
выражения сверки отличается только тем, что номером считаются и `T-XXX`, и
`H-NNN`. Таблицы этапов и строки `**Задачи:**` — тоже разбором сверки
(`parse_roadmap_rows`, `parse_milestones`).

Неполнота — полем результата `incomplete` (Н12): задачи карты без карточки,
карточки `T-XXX` без строки в карте, задачи строки `**Задачи:**` без строки
таблицы, нераспознанные строки (строка задачи, не разобранная таблицей;
«Зависит от» без номеров или без строки; бэклог из настроек, которого нет;
повтор номера) и причина, по которой даты git не прочитаны. Ошибка git не
глотается: даты остаются `None`, причина — в `incomplete.git`. Нет файла
настроек или дорожной карты — исключение: молча пустая модель выглядела бы
как «задач нет».

Только чтение, ничего не хранит (как `tasks.py state`, H-021); только stdlib;
результат сериализуется в JSON (`Roadmap.to_json`) для снимка доски.

    python tools/roadmap_model.py [--root PATH] [--json]
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import re
import subprocess
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

import board_page  # noqa: E402
import check_handoff  # noqa: E402
import check_harness_sources  # noqa: E402
import check_references  # noqa: E402
import harness_config  # noqa: E402
import waves  # noqa: E402

GIT = "git"

ID_RE = re.compile(r"\b[TH]-\d{3}\b")
"""Номер задачи продукта или харнесса целиком: без групп `findall` отдаёт
`T-001`/`H-104`, а не цифры, — так «Зависит от» харнесса не теряет `H-NNN`."""

TASK_ROW_START_RE = re.compile(r"^\|\s*T-(\d{3})\b")
"""Строка, похожая на строку задачи таблицы этапов: если её не разобрал
`check_references.ROADMAP_ROW_RE`, она нераспознанная, а не пропущенная."""

T_CARD_TITLE_RE = re.compile(r"^#\s+T-\d{3}\.\s*(.+?)\s*$", re.MULTILINE)
MILESTONE_MARK_RE = re.compile(r"вех[аиы]\s+(M[\w-]+)")
WAVE_MARK_RE = re.compile(r"волн[аыеу]\s+(\d+)")

DOD_SECTION = "Критерий приёмки"
LESSON_SECTION = "Урок"
OTHER_GROUP = "прочее"
"""Группа статуса вне `board_page.STATUS_ORDER` — то же слово, что у панели
доски; совпадение групп на всех карточках дерева сверяет тест."""

RECORD_SEP = "\x1e"
FIELD_SEP = "\x1f"
LOG_FORMAT = f"{RECORD_SEP}%H{FIELD_SEP}%aI{FIELD_SEP}%s"


class RoadmapModelError(Exception):
    """Дорожная карта из настроек не читается — модель не строится."""


@dataclass(frozen=True)
class GitMark:
    """Коммит-веха задачи: дата автора (ISO 8601), полный sha и тема."""

    date: str
    commit: str
    subject: str


@dataclass(frozen=True)
class WaveRef:
    """Место задачи в таблице «Волны»: бэклог (путь от корня) и номер волны."""

    backlog: str
    number: int


@dataclass(frozen=True)
class Wave:
    """Строка таблицы «Волны» бэклога: номер, задачи (вне скобок), текст ячейки."""

    backlog: str
    number: int
    tasks: tuple[str, ...]
    summary: str


@dataclass(frozen=True)
class Milestone:
    """Веха дорожной карты: имя, текст заголовка, строка `**Задачи:**` (с единицы)
    и номера её задач в порядке строки."""

    name: str
    title: str
    line: int
    tasks: tuple[str, ...]


@dataclass(frozen=True)
class ProductTask:
    """Задача продукта `T-XXX`.

    `position` — место в строке `**Задачи:**` вехи (с единицы); `None` у задачи
    вне вех. `description`/`artifact` — из строки таблицы этапа, `None` — строки
    нет. `card`, `status`, `dod` — из карточки, `None` — карточки (раздела) нет;
    `depends_on` — `None`, если карточки нет или поле не разобрано (тогда
    причина — в `incomplete.unrecognized`)."""

    id: str
    milestone: str | None
    position: int | None
    description: str | None
    artifact: str | None
    roadmap_line: int | None
    card: str | None
    title: str | None
    status: str | None
    depends_on: tuple[str, ...] | None
    dod: str | None
    waves: tuple[WaveRef, ...]
    started: GitMark | None
    finished: GitMark | None


@dataclass(frozen=True)
class HarnessCard:
    """Карточка харнесса `H-NNN`.

    `status` — первая строка поля как есть; `group` — группа панели доски;
    `milestone`/`wave` — пометка в статусе, `None` — пометки нет."""

    id: str
    card: str
    title: str
    status: str
    group: str
    milestone: str | None
    wave: int | None
    source: str | None
    depends_on: tuple[str, ...] | None
    dod: str | None
    lesson: bool
    waves: tuple[WaveRef, ...]
    started: GitMark | None
    finished: GitMark | None


@dataclass(frozen=True)
class Gap:
    """Нераспознанное место: путь (со строкой, если она есть) и что не так."""

    where: str
    message: str


@dataclass(frozen=True)
class Incompleteness:
    """Чего модель не увидела (Н12). Пустые перечни и `git is None` — увидела всё."""

    tasks_without_card: tuple[str, ...]
    cards_without_row: tuple[str, ...]
    tasks_without_row: tuple[str, ...]
    unrecognized: tuple[Gap, ...]
    git: str | None
    """Почему даты git не прочитаны; `None` — прочитаны."""


@dataclass(frozen=True)
class Roadmap:
    main: str
    milestones: tuple[Milestone, ...]
    tasks: tuple[ProductTask, ...]
    harness: tuple[HarnessCard, ...]
    waves: tuple[Wave, ...]
    incomplete: Incompleteness

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.as_dict(), ensure_ascii=False)


# --- разбор ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _History:
    started: dict[str, GitMark]
    finished: dict[str, GitMark]
    error: str | None


def _git_history(root: Path, main: str, tasks_dir: str, task_commit: re.Pattern[str]) -> _History:
    """Даты начала и конца всех задач одним `git log` основной ветки."""
    args = [
        GIT,
        "-c",
        "core.quotepath=off",
        "log",
        main,
        f"--format={LOG_FORMAT}",
        "--name-status",
        "--no-renames",
        f"--relative={tasks_dir}/",
        "--",
    ]
    try:
        result = subprocess.run(
            args,
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        return _History({}, {}, f"git недоступен: {exc}")
    if result.returncode != 0:
        reason = result.stderr.strip().splitlines()
        return _History({}, {}, f"git log {main}: {reason[0] if reason else 'отказ'}")
    started: dict[str, GitMark] = {}
    finished: dict[str, GitMark] = {}
    # Вывод — от новых к старым: перезапись оставляет самый ранний коммит.
    for record in result.stdout.split(RECORD_SEP):
        if not record.strip():
            continue
        header, _, body = record.partition("\n")
        sha, date, subject = header.split(FIELD_SEP, 2)
        mark = GitMark(date=date, commit=sha, subject=subject)
        match = task_commit.match(subject)
        if match is not None:
            finished[f"{match.group(1)}-{match.group(2)}"] = mark
        for line in body.splitlines():
            status, _, name = line.partition("\t")
            if status != "A":
                continue
            # Путь вывода git — всегда через `/`; номер — по имени файла.
            card = check_handoff.CARD_RE.match(name.rsplit("/", 1)[-1])
            if card is not None:
                started[f"{card.group(1)}-{card.group(2)}"] = mark
    return _History(started, finished, None)


def _history(base: Path, config: Any) -> _History:
    return _git_history(base, config.git.main, config.docs.tasks, config.implementation_commit_re())


def finished_marks(root: Path | str | None = None) -> tuple[dict[str, GitMark], str | None]:
    """Первый коммит реализации каждой задачи в основной ветке и причина, если git
    не прочитан (иначе `None`).

    Тот же признак, что `HarnessCard.finished` / `ProductTask.finished` модели —
    пометка «сдано …» доски и группа «Готово» роадмапа харнесса: ответ на
    предложение (`decisions.answer_proposal`, H-144) решает по нему, а не по
    второму, расходящемуся (коммит в несли́той ветке задачу не сдаёт)."""
    base = Path(root) if root is not None else ROOT
    history = _history(base, harness_config.load(base))
    return history.finished, history.error


ACCEPTED_DONE = "готово"
ACCEPTED_QUEUED = "в очереди"


def accepted_status(finished: GitMark | None) -> str:
    """Статус карточки-предложения после «Принять» (решение владельца 7.12.2026,
    H-144): реализация уже в основной ветке — «готово» (предложение значило
    «сделанное ждёт одобрения», в очереди его взял бы `/harness-drain` второй
    раз); нет — «в очереди» (идея идёт исполнителю)."""
    return ACCEPTED_DONE if finished is not None else ACCEPTED_QUEUED


def _status(text: str) -> str | None:
    match = board_page.STATUS_RE.search(text)
    return match.group(1) if match else None


def status_group(status: str) -> str:
    """Группа статуса карточки харнесса — как у панели доски (`board_page`)."""
    return next(
        (known for known in board_page.STATUS_ORDER if status.startswith(known)), OTHER_GROUP
    )


def _depends(text: str, where: str, gaps: list[Gap]) -> tuple[str, ...] | None:
    field = check_references.parse_depends(text, ID_RE)
    if field is None:
        gaps.append(Gap(where, "нет строки «**Зависит от:**» — зависимости не видны"))
        return None
    if field.numbers is None:
        gaps.append(
            Gap(
                f"{where}:{field.line}",
                f"«Зависит от» без номеров T-XXX/H-NNN и без слова «ничего»: {field.text!r}",
            )
        )
    return field.numbers


def _card_files(tasks_path: Path) -> dict[str, Path]:
    """Карточки каталога: номер → файл (первый по имени при повторе номера)."""
    found: dict[str, Path] = {}
    if not tasks_path.is_dir():
        return found
    for path in sorted(tasks_path.glob("*.md")):
        match = check_handoff.CARD_RE.match(path.name)
        if match is not None:
            found.setdefault(f"{match.group(1)}-{match.group(2)}", path)
    return found


def _waves(root: Path, backlogs: Iterable[str], gaps: list[Gap]) -> list[Wave]:
    found: list[Wave] = []
    for backlog in backlogs:
        path = root.joinpath(*backlog.split("/"))
        if not path.is_file():
            gaps.append(Gap(backlog, "бэклог из настроек `[docs] backlogs` не найден"))
            continue
        parsed = waves.parse_waves(path.read_text(encoding="utf-8"))
        if not parsed:
            gaps.append(Gap(backlog, f"{waves.NO_TABLE} — волны бэклога не видны"))
        found.extend(Wave(backlog, wave.number, wave.tasks, wave.summary) for wave in parsed)
    return found


def _wave_refs(all_waves: list[Wave]) -> dict[str, tuple[WaveRef, ...]]:
    refs: dict[str, list[WaveRef]] = {}
    for wave in all_waves:
        for task in wave.tasks:
            refs.setdefault(task, []).append(WaveRef(wave.backlog, wave.number))
    return {task: tuple(items) for task, items in refs.items()}


def load(root: Path | str | None = None) -> Roadmap:
    """Модель дерева `root` (по умолчанию — дерево этого файла). Только чтение.

    Нет настроек — `harness_config.ConfigError`; нет дорожной карты —
    `RoadmapModelError`. Всё прочее, чего не видно, — в `incomplete`."""
    base = Path(root) if root is not None else ROOT
    config = harness_config.load(base)
    roadmap_path = config.resolve(config.docs.roadmap)
    try:
        roadmap_text = roadmap_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RoadmapModelError(
            f"дорожная карта {config.docs.roadmap} (`[docs] roadmap`) не читается: {exc}"
        ) from exc

    gaps: list[Gap] = []
    where_roadmap = config.docs.roadmap
    rows, row_lines, row_problems = check_references.parse_roadmap_rows(roadmap_text, where_roadmap)
    gaps.extend(Gap(problem.where, problem.message) for problem in row_problems)
    for index, line in enumerate(roadmap_text.splitlines(), start=1):
        start = TASK_ROW_START_RE.match(line.strip())
        if start is not None and check_references.ROADMAP_ROW_RE.match(line.strip()) is None:
            gaps.append(
                Gap(
                    f"{where_roadmap}:{index}",
                    f"строка T-{start.group(1)} не разобрана как `| T-XXX | описание | артефакт |`",
                )
            )

    milestones: list[Milestone] = []
    position: dict[str, tuple[str, int]] = {}
    for parsed in check_references.parse_milestones(roadmap_text):
        ids = tuple(f"T-{number}" for number in parsed.tasks)
        milestones.append(Milestone(parsed.name, parsed.title, parsed.line, ids))
        for index, task in enumerate(ids, start=1):
            if task in position:
                gaps.append(
                    Gap(
                        f"{where_roadmap}:{parsed.line}",
                        f"{task} стоит в строках «Задачи» дважды — место взято первое "
                        f"({position[task][0]}, №{position[task][1]})",
                    )
                )
                continue
            position[task] = (parsed.name, index)

    all_waves = _waves(base, config.docs.backlogs, gaps)
    wave_refs = _wave_refs(all_waves)
    history = _history(base, config)
    card_files = _card_files(config.resolve(config.docs.tasks))

    def relative(path: Path) -> str:
        return path.relative_to(base).as_posix()

    ordered = list(position) + [f"T-{n}" for n in rows if f"T-{n}" not in position]
    tasks: list[ProductTask] = []
    for task in ordered:
        row = rows.get(task[2:])
        card = card_files.get(task)
        text = card.read_text(encoding="utf-8") if card is not None else None
        depends_on: tuple[str, ...] | None = None
        dod: str | None = None
        title: str | None = None
        if card is not None and text is not None:
            depends_on = _depends(text, relative(card), gaps)
            dod = check_handoff.sections(text).get(DOD_SECTION) or None
            heading = T_CARD_TITLE_RE.search(text)
            title = heading.group(1) if heading else None
        milestone, place = position.get(task, (None, None))
        tasks.append(
            ProductTask(
                id=task,
                milestone=milestone,
                position=place,
                description=row.summary if row else None,
                artifact=row.artifact if row else None,
                roadmap_line=row_lines.get(task[2:]),
                card=relative(card) if card is not None else None,
                title=title,
                status=_status(text) if text is not None else None,
                depends_on=depends_on,
                dod=dod,
                waves=wave_refs.get(task, ()),
                started=history.started.get(task),
                finished=history.finished.get(task),
            )
        )

    harness: list[HarnessCard] = []
    for number, path in card_files.items():
        if not number.startswith("H-"):
            continue
        text = path.read_text(encoding="utf-8")
        status = _status(text) or ""
        heading = board_page.TITLE_RE.search(text)
        milestone_mark = MILESTONE_MARK_RE.search(status)
        wave_mark = WAVE_MARK_RE.search(status)
        found = check_handoff.sections(text)
        harness.append(
            HarnessCard(
                id=number,
                card=relative(path),
                title=heading.group(1) if heading else path.stem,
                status=status,
                group=status_group(status),
                milestone=milestone_mark.group(1) if milestone_mark else None,
                wave=int(wave_mark.group(1)) if wave_mark else None,
                source=check_harness_sources.source_text(text),
                depends_on=_depends(text, relative(path), gaps),
                dod=found.get(DOD_SECTION) or None,
                lesson=LESSON_SECTION in found,
                waves=wave_refs.get(number, ()),
                started=history.started.get(number),
                finished=history.finished.get(number),
            )
        )

    known = {task.id for task in tasks}
    product_cards = [number for number in card_files if number.startswith("T-")]
    incomplete = Incompleteness(
        tasks_without_card=tuple(task.id for task in tasks if task.card is None),
        cards_without_row=tuple(
            number for number in product_cards if number[2:] not in rows and number not in known
        ),
        tasks_without_row=tuple(task.id for task in tasks if task.description is None),
        unrecognized=tuple(gaps),
        git=history.error,
    )
    return Roadmap(
        main=config.git.main,
        milestones=tuple(milestones),
        tasks=tuple(tasks),
        harness=tuple(harness),
        waves=tuple(all_waves),
        incomplete=incomplete,
    )


# --- показ для человека --------------------------------------------------------------


def render(roadmap: Roadmap, seconds: float) -> str:
    done = sum(1 for task in roadmap.tasks if task.finished is not None)
    gaps = roadmap.incomplete
    lines = [
        f"роадмап: вех {len(roadmap.milestones)}, задач {len(roadmap.tasks)} (сдано по git "
        f"{done}), карточек харнесса {len(roadmap.harness)}, волн {len(roadmap.waves)}; "
        f"сборка {seconds:.2f} с",
        f"задачи без карточки: {len(gaps.tasks_without_card)}"
        + (f" ({', '.join(gaps.tasks_without_card)})" if gaps.tasks_without_card else ""),
        f"карточки без строки в карте: {', '.join(gaps.cards_without_row) or 'нет'}",
        f"задачи «Задачи:» без строки таблицы: {', '.join(gaps.tasks_without_row) or 'нет'}",
        f"даты git: {gaps.git or 'прочитаны'} (основная ветка {roadmap.main})",
        f"нераспознанные строки: {len(gaps.unrecognized) or 'нет'}",
    ]
    lines.extend(f"  {gap.where}: {gap.message}" for gap in gaps.unrecognized)
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Модель роадмапа и карточек (H-109).")
    parser.add_argument("--root", default=str(ROOT), help="корень дерева")
    parser.add_argument("--json", action="store_true", help="напечатать модель JSON")
    args = parser.parse_args(argv)
    began = time.perf_counter()
    try:
        roadmap = load(Path(args.root))
    except (harness_config.ConfigError, RoadmapModelError) as exc:
        sys.stderr.write(f"roadmap_model: {exc}\n")
        return 2
    seconds = time.perf_counter() - began
    sys.stdout.write(roadmap.to_json() + "\n" if args.json else render(roadmap, seconds))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
