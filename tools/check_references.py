"""Сверка ссылок между кодом и документами.

Появилась из-за находки F-003: заглушка солвера ссылалась на задачу T-006,
которая в дорожной карте означала совсем другую работу. Код и документ жили
двумя независимыми списками номеров, и ничто их не связывало.

Что проверяется:

* `T-XXX` из кода ведёт на задачу, чей **артефакт** в дорожной карте совпадает
  с путём файла, где стоит ссылка. Это и есть защита от расхождения смысла, а
  не только от битой ссылки;
* номера задач в дорожной карте не дублируются;
* каждая карточка в `tasks/` присутствует в дорожной карте;
* `ADR-NNNN` разрешается в файл `docs/adr/`;
* `F-NNN` разрешается в запись журнала находок — файл `docs/findings/F-NNN.md`
  (H-190) или архив `docs/FINDINGS-<n>.md` (H-153); ссылка `[F-NNN](…)` ведёт
  в файл записи — цель считается от файла со ссылкой;
* `RNNN` в документации разрешается в правило реестра валидации;
* **порядок зависимостей карточек** (H-011, из находки F-021): строка
  `**Зависит от:**` карточки `tasks/T-XXX-*.md` называет только задачи, стоящие
  в порядке исполнения дорожной карты (строки `**Задачи:**` вех) не позже самой
  карточки; задача более ранней вехи считается более ранней. Цикл зависимостей —
  ошибка с перечнем участников; зависимость на задачу позже по карте — ошибка с
  обоими номерами и позициями, чтобы исполнитель видел, какой из двух документов
  неправ. Номера в скобках — пояснение, не зависимость (F-022). Строка
  «Зависит от» без разбираемых номеров или её отсутствие — тоже ошибка (H-070:
  предупреждение, введённое для карточек, писавшихся до проверки, к 29.11.2026
  не срабатывало ни разу — все карточки исправлены, а новая карточка без
  перечня ломает порядок волн молча);
* **у каждой задачи открытой вехи есть карточка** (H-014, из находки F-031):
  веха открыта, если в её строке `**Задачи:**` стоит задача, которую
  последняя запись хендоффа `docs/handoff/` называет сделанной или следующей
  (первые номера разделов и выбор записи — те же, что у
  `tools/check_handoff.py`, H-021); `H-NNN` и слово «нет» веху
  не открывают. У каждой `T-XXX` открытой вехи обязана быть карточка
  `tasks/T-XXX-*.md` — иначе ошибка с перечнем номеров и вехой. Вехи, не
  открытые хендоффом, не проверяются: их карточки заводятся к началу вехи.
  Отсутствие самого хендоффа — ошибка `check_handoff`, здесь не дублируется.

Предупреждения печатаются, но код возврата не портят; ошибки — портят.

Разбор текста отделён от чтения файлов (H-109): `parse_roadmap_rows`,
`parse_milestones` и `parse_depends` принимают текст и не знают путей дерева —
их же вызывает модель роадмапа `tools/roadmap_model.py`, чтобы доска и сверка
читали дорожную карту и «Зависит от» одним разбором (Н16, F-022). Реестр
правил валидации импортируется только в `check()`: разбор нужен модулям,
которые запускаются системным python без пакета `interior`.

Запуск: `python tools/check_references.py` (входит в `python tasks.py verify`).
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
DOCS = ROOT / "docs"
TASKS = ROOT / "tasks"
PRODUCT = ROOT / "product"
ROADMAP = PRODUCT / "roadmap.md"
HANDOFF_ROOT = ROOT
"""Корень, в котором ищется последняя запись хендоффа (подменяется в тестах)."""
TEMPLATE = "tasks/TEMPLATE.md"
# Формулировка правила из tasks/README.md (решение владельца 17.09.2026): текст
# ошибки повторяет её дословно, чтобы проверка и правило не разошлись.
MILESTONE_RULE = "веха открывается — карточки заводятся на все её задачи разом"

sys.path.insert(0, str(SRC))
sys.path.insert(0, str(ROOT / "tools"))

import check_handoff  # noqa: E402
import findings as findings_journal  # noqa: E402

TASK_RE = re.compile(r"\bT-(\d{3})\b")
ADR_RE = re.compile(r"\bADR-(\d{4})\b")
FINDING_RE = re.compile(r"\bF-(\d{3})\b")
RULE_RE = re.compile(r"\bR(\d{3})\b")
ROADMAP_ROW_RE = re.compile(r"^\|\s*T-(\d{3})\s*\|(.+?)\|\s*`?([^`|]+?)`?\s*\|\s*$")
CARD_RE = re.compile(r"^T-(\d{3})-")
# Порядок исполнения: строки «**Задачи:** …» вех в product/roadmap.md.
MILESTONE_HEADING_RE = re.compile(r"^###\s+(M[\w-]+)\.\s*(.*)$")
ROADMAP_ORDER_LINE_RE = re.compile(r"^\*\*Задачи:\*\*\s*(.*)$")
# Диапазон «T-037-T-041» разворачивается в пять номеров.
TASK_OR_RANGE_RE = re.compile(r"\bT-(\d{3})(?:\s*[-–]\s*T-(\d{3}))?\b")
DEPENDS_LINE_RE = re.compile(r"^\*\*Зависит от:\*\*\s*(.*)$")
# «ничего»/«нет» в начале строки — пустой перечень, даже если дальше в
# пояснении встречаются номера («ничего; выполняется до T-002»).
NO_DEPENDENCIES_WORDS = ("ничего", "нет")
# Текст в скобках — пояснение к перечню, а не его часть: номер там упоминается
# («сквозной прогон — T-033»), но зависимостью не является (F-022).
PARENTHESISED_RE = re.compile(r"\([^()]*\)")


@dataclass(frozen=True)
class Problem:
    where: str
    message: str

    def render(self) -> str:
        return f"{self.where}: {self.message}"


@dataclass(frozen=True)
class RoadmapTask:
    number: str
    summary: str
    artifact: str


@dataclass(frozen=True)
class RoadmapPosition:
    """Место задачи в порядке исполнения: веха и номер внутри вехи."""

    milestone: str
    milestone_index: int
    index: int

    def key(self) -> tuple[int, int]:
        return (self.milestone_index, self.index)

    def render(self) -> str:
        return f"{self.milestone}, №{self.index}"


@dataclass(frozen=True)
class Milestone:
    """Веха дорожной карты: имя из заголовка `### M…`, строка `**Задачи:**`
    (1-based) и номера её задач в порядке перечисления."""

    name: str
    line: int
    tasks: tuple[str, ...]
    title: str = ""
    """Текст заголовка после имени (`### M1. Оболочка из PDF` → «Оболочка из PDF»)."""


@dataclass(frozen=True)
class CardDependencies:
    number: str
    where: str
    depends_on: tuple[str, ...]


def parse_roadmap_rows(
    text: str, where: str = "product/roadmap.md"
) -> tuple[dict[str, RoadmapTask], dict[str, int], list[Problem]]:
    """Строки таблиц этапов `| T-XXX | описание | артефакт |`: задачи, номер
    строки каждой (с единицы) и проблемы — повтор номера, пустой артефакт.
    `where` — имя файла в сообщениях."""
    tasks: dict[str, RoadmapTask] = {}
    lines_of: dict[str, int] = {}
    problems: list[Problem] = []
    for index, line in enumerate(text.splitlines(), start=1):
        match = ROADMAP_ROW_RE.match(line.strip())
        if match is None:
            continue
        number, summary, artifact = match.group(1), match.group(2).strip(), match.group(3).strip()
        if number in tasks:
            problems.append(
                Problem(
                    f"{where}:{index}",
                    f"номер T-{number} встречается дважды — номера не переиспользуются",
                )
            )
            continue
        if not artifact:
            problems.append(Problem(f"{where}:{index}", f"у задачи T-{number} не указан артефакт"))
        tasks[number] = RoadmapTask(number=number, summary=summary, artifact=artifact)
        lines_of[number] = index
    return tasks, lines_of, problems


def roadmap_tasks() -> tuple[dict[str, RoadmapTask], list[Problem]]:
    tasks, _, problems = parse_roadmap_rows(ROADMAP.read_text(encoding="utf-8"))
    return tasks, problems


def cards() -> dict[str, Path]:
    found: dict[str, Path] = {}
    for path in sorted(TASKS.glob("T-*.md")):
        match = CARD_RE.match(path.name)
        if match:
            found[match.group(1)] = path
    return found


def _block(lines: list[str], start: int) -> str:
    """Строка `start` (0-based) и её перенос: продолжение до пустой строки или
    следующего поля `**…**` / заголовка. Карточки переносят длинные строки."""
    parts = [lines[start]]
    for line in lines[start + 1 :]:
        stripped = line.strip()
        if not stripped or stripped.startswith(("**", "#", "|")):
            break
        parts.append(stripped)
    return " ".join(parts)


def _expand_tasks(text: str) -> list[str]:
    numbers: list[str] = []
    for match in TASK_OR_RANGE_RE.finditer(text):
        first, last = match.group(1), match.group(2)
        if last is None:
            numbers.append(first)
            continue
        numbers.extend(f"{n:03d}" for n in range(int(first), int(last) + 1))
    return numbers


def parse_milestones(text: str) -> list[Milestone]:
    """Вехи текста дорожной карты со строками `**Задачи:**` в порядке следования.

    Номера и диапазоны (`T-037-T-041`) разворачивает `_expand_tasks`; проза в
    той же строке («остальные планы, 50 товаров») пропускается.
    """
    found: list[Milestone] = []
    lines = text.splitlines()
    name, title = "?", ""
    for start, line in enumerate(lines):
        heading = MILESTONE_HEADING_RE.match(line.strip())
        if heading is not None:
            name, title = heading.group(1), heading.group(2).strip()
            continue
        if ROADMAP_ORDER_LINE_RE.match(line.strip()) is None:
            continue
        found.append(Milestone(name, start + 1, tuple(_expand_tasks(_block(lines, start))), title))
    return found


def milestones() -> list[Milestone]:
    """Вехи дорожной карты дерева (`parse_milestones` над `ROADMAP`)."""
    return parse_milestones(ROADMAP.read_text(encoding="utf-8"))


def roadmap_order() -> tuple[dict[str, RoadmapPosition], list[Problem]]:
    """Порядок исполнения из строк `**Задачи:**` вех дорожной карты.

    Задачи вне этих строк (например, T-042..T-045 в таблицах этапов) позиции не
    имеют — для них порядок не проверяется. Задача, перечисленная дважды, —
    ошибка: две позиции у одной работы делают сравнение бессмысленным.
    """
    order: dict[str, RoadmapPosition] = {}
    problems: list[Problem] = []
    for milestone_index, milestone in enumerate(milestones(), start=1):
        for index, number in enumerate(milestone.tasks, start=1):
            if number in order:
                problems.append(
                    Problem(
                        f"product/roadmap.md:{milestone.line}",
                        f"T-{number} стоит в порядке исполнения дважды "
                        f"({order[number].render()} и {milestone.name}, №{index}) — "
                        "у задачи одно место в очереди",
                    )
                )
                continue
            order[number] = RoadmapPosition(milestone.name, milestone_index, index)
    return order, problems


def check_open_milestone_cards() -> list[Problem]:
    """У каждой задачи открытой вехи есть карточка (H-014, F-031).

    Открытость вехи выводится из последней записи `docs/handoff/` — единственного
    места, где машинно записано «какая задача сделана и какая следующая» (H-021).
    Запись выбирает `check_handoff.latest_record`; без git она последняя по
    имени, и проверка честна и так. Задачи харнесса `H-NNN` вех не открывают.
    """
    record = check_handoff.latest_record(HANDOFF_ROOT)
    if record is None:
        return []
    done, next_task = check_handoff.handoff_tasks(record.path.read_text(encoding="utf-8"))
    openers = {task[2:] for task in (done, next_task) if task is not None and task[0] == "T"}
    if not openers:
        return []
    known_cards = cards()
    problems: list[Problem] = []
    for milestone in milestones():
        named = [number for number in milestone.tasks if number in openers]
        if not named:
            continue
        missing = [number for number in milestone.tasks if number not in known_cards]
        if not missing:
            continue
        problems.append(
            Problem(
                f"product/roadmap.md:{milestone.line}",
                f"веха {milestone.name} открыта хендоффом ({record.relative} называет "
                f"{', '.join(f'T-{n}' for n in named)}), а у её задач нет карточек: "
                f"{', '.join(f'T-{n}' for n in missing)} — {MILESTONE_RULE}: завести "
                f"по {TEMPLATE} отдельным коммитом docs(T-XXX)",
            )
        )
    return problems


def _without_parentheses(text: str) -> str:
    """Снять скобки любой вложенности: перечень — то, что вне них."""
    while (stripped := PARENTHESISED_RE.sub(" ", text)) != text:
        text = stripped
    return text


@dataclass(frozen=True)
class DependsField:
    """Разобранное поле `**Зависит от:**` карточки.

    `line` — номер строки поля (с единицы); `text` — значение с переносами;
    `numbers` — перечень вне скобок без повторов, `()` — «ничего»/«нет»;
    `None` — номеров нет, а слова «ничего» тоже нет (свободный текст, H-070)."""

    line: int
    text: str
    numbers: tuple[str, ...] | None


def parse_depends(text: str, pattern: re.Pattern[str] = TASK_RE) -> DependsField | None:
    """Поле «Зависит от» текста карточки; `None` — строки поля нет.

    Номера в скобках — пояснение, не зависимость (F-022); «ничего»/«нет» в
    начале — пустой перечень, даже если дальше в пояснении есть номера.
    `pattern` решает, что считать номером, и форму его в `numbers`
    (`findall`): у `TASK_RE` — цифры задачи `T-XXX`; модель роадмапа передаёт
    выражение без групп для `T-XXX` и `H-NNN` целиком (H-109)."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if DEPENDS_LINE_RE.match(line.strip())), None)
    if start is None:
        return None
    match = DEPENDS_LINE_RE.match(_block(lines, start).strip())
    assert match is not None
    value = match.group(1).strip()
    if value.lower().startswith(NO_DEPENDENCIES_WORDS):
        return DependsField(start + 1, value, ())
    numbers = tuple(dict.fromkeys(pattern.findall(_without_parentheses(value))))
    return DependsField(start + 1, value, numbers or None)


def card_dependencies() -> tuple[dict[str, CardDependencies], list[Problem]]:
    """Перечень `**Зависит от:**` каждой карточки; номера в скобках — пояснение,
    не зависимость. Свободный текст без номеров и отсутствие строки — ошибки
    (H-070). Разбор поля — `parse_depends`."""
    result: dict[str, CardDependencies] = {}
    problems: list[Problem] = []
    for number, path in cards().items():
        relative = path.relative_to(ROOT).as_posix()
        field = parse_depends(path.read_text(encoding="utf-8"))
        if field is None:
            problems.append(
                Problem(
                    relative,
                    f"в карточке T-{number} нет строки «**Зависит от:**» — "
                    "порядок зависимостей не проверить",
                )
            )
            continue
        where = f"{relative}:{field.line}"
        text = field.text
        depends_on = field.numbers
        if depends_on is None:
            problems.append(
                Problem(
                    where,
                    f"строка «Зависит от» карточки T-{number} не содержит номеров T-XXX "
                    f"({text!r}) — порядок зависимостей не проверить; "
                    "перечислить задачи или написать «ничего»",
                )
            )
            continue
        result[number] = CardDependencies(number, where, depends_on)
    return result, problems


def _cycles(deps: dict[str, CardDependencies]) -> list[tuple[str, ...]]:
    """Сильно связные компоненты графа карточек размером больше одной (или с
    петлёй) — каждая один цикл. Тарьян, итеративно не нужен: карточек десятки."""
    index_of: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    cycles: list[tuple[str, ...]] = []
    counter = 0

    def visit(node: str) -> None:
        nonlocal counter
        index_of[node] = low[node] = counter
        counter += 1
        stack.append(node)
        on_stack.add(node)
        for target in deps[node].depends_on:
            if target not in deps:
                continue
            if target not in index_of:
                visit(target)
                low[node] = min(low[node], low[target])
            elif target in on_stack:
                low[node] = min(low[node], index_of[target])
        if low[node] == index_of[node]:
            component: list[str] = []
            while True:
                member = stack.pop()
                on_stack.discard(member)
                component.append(member)
                if member == node:
                    break
            if len(component) > 1 or node in deps[node].depends_on:
                cycles.append(tuple(sorted(component)))

    for node in sorted(deps):
        if node not in index_of:
            visit(node)
    return cycles


def dependency_problems(
    deps: dict[str, CardDependencies],
    order: dict[str, RoadmapPosition],
) -> list[Problem]:
    """Циклы и зависимости «вперёд по карте» — всегда ошибки. Перечня исключений
    нет намеренно (решение владельца 16.09.2026): расхождение снимается правкой
    карточки или карты, а не записью в проверке."""
    problems: list[Problem] = []
    in_cycle: set[tuple[str, str]] = set()
    for members in _cycles(deps):
        chain = " → ".join(f"T-{m}" for m in members)
        first = deps[members[0]]
        problems.append(
            Problem(
                first.where,
                f"цикл зависимостей между карточками: {chain} → T-{members[0]} — "
                "ни одну из них нельзя начать первой",
            )
        )
        in_cycle.update((a, b) for a in members for b in members)

    for card in sorted(deps.values(), key=lambda c: c.number):
        position = order.get(card.number)
        if position is None:
            continue
        for dependency in card.depends_on:
            if (card.number, dependency) in in_cycle:
                continue
            dep_position = order.get(dependency)
            if dep_position is None or dep_position.key() <= position.key():
                continue
            problems.append(
                Problem(
                    card.where,
                    f"T-{card.number} зависит от T-{dependency}, но в карте T-{dependency} стоит "
                    f"позже ({dep_position.render()}), чем T-{card.number} ({position.render()}): "
                    "либо зависимость в карточке лишняя, либо порядок в product/roadmap.md неверен",
                )
            )
    return problems


def check_dependencies() -> list[Problem]:
    """Сверка порядка зависимостей карточек с дорожной картой (H-011)."""
    order, problems = roadmap_order()
    deps, card_problems = card_dependencies()
    problems.extend(card_problems)
    problems.extend(dependency_problems(deps, order))
    return problems


def findings() -> set[str]:
    """Номера записей журнала находок: файлы записей и архив (H-153, H-190)."""
    return {f"{number:03d}" for number in findings_journal.numbers(ROOT)}


def finding_problems(where: str, line: str, known: set[str]) -> list[Problem]:
    """Ссылки `F-NNN` строки, не разрешённые ни в одну запись журнала (H-153, H-190)."""
    return [
        Problem(
            where,
            f"ссылка на F-{match.group(1)}, записи нет в журнале находок "
            "(docs/findings/F-NNN.md, архив docs/FINDINGS-<n>.md)",
        )
        for match in FINDING_RE.finditer(line)
        if match.group(1) not in known
    ]


def link_problems(where: str, line: str, places: dict[str, str], source: str) -> list[Problem]:
    """Ссылки `[F-NNN](…)` строки файла `source`, ведущие не в файл записи (H-153, H-190)."""
    return [
        Problem(
            where,
            f"ссылка {link} ведёт не туда: запись в {home} — python tools/findings.py relink",
        )
        for link, home in findings_journal.misplaced_links(line, places, source)
    ]


def adr_numbers() -> set[str]:
    return {path.name[:4] for path in (DOCS / "adr").glob("*.md") if path.name[:4].isdigit()}


def _scan(paths: list[Path]) -> list[tuple[Path, int, str]]:
    lines: list[tuple[Path, int, str]] = []
    for path in paths:
        for index, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            lines.append((path, index, line))
    return lines


def check() -> list[Problem]:
    problems: list[Problem] = []
    tasks, roadmap_problems = roadmap_tasks()
    problems.extend(roadmap_problems)
    known_cards = cards()
    known_findings = findings()
    known_adrs = adr_numbers()
    # Импорт здесь, а не в начале модуля: разбор (`parse_*`) импортируют модули
    # харнесса без пакета `interior` в окружении (H-109).
    from interior.validation.rules import REGISTRY

    rule_ids = {rule.id for rule in REGISTRY}

    source_files = sorted(SRC.rglob("*.py"))
    doc_files = [
        *sorted(DOCS.rglob("*.md")),
        *sorted(PRODUCT.rglob("*.md")),
        *sorted(TASKS.glob("*.md")),
        ROOT / "CLAUDE.md",
        ROOT / "AGENTS.md",
        ROOT / "README.md",
    ]

    # Ссылка на задачу из кода обязана вести на задачу про этот же артефакт.
    for path, line_number, line in _scan(source_files):
        relative = path.relative_to(ROOT).as_posix()
        for match in TASK_RE.finditer(line):
            number = match.group(1)
            task = tasks.get(number)
            if task is None:
                problems.append(
                    Problem(
                        f"{relative}:{line_number}",
                        f"ссылка на T-{number}, которой нет в дорожной карте",
                    )
                )
                continue
            if not artifact_matches(task.artifact, relative):
                problems.append(
                    Problem(
                        f"{relative}:{line_number}",
                        f"ссылка на T-{number}, но её артефакт — {task.artifact!r}; "
                        f"либо номер задачи неверен, либо артефакт в дорожной карте устарел",
                    )
                )

    finding_places = findings_journal.places(ROOT)
    for path, line_number, line in _scan([p for p in doc_files if p.exists()]):
        relative = path.relative_to(ROOT).as_posix()
        if not relative.startswith(findings_journal.LINK_SKIP):
            problems.extend(
                link_problems(f"{relative}:{line_number}", line, finding_places, relative)
            )
        for match in TASK_RE.finditer(line):
            number = match.group(1)
            if number not in tasks and number not in known_cards:
                problems.append(
                    Problem(
                        f"{relative}:{line_number}",
                        f"ссылка на T-{number}: нет ни строки в карте, ни карточки",
                    )
                )
        for match in ADR_RE.finditer(line):
            if match.group(1) not in known_adrs:
                problems.append(
                    Problem(
                        f"{relative}:{line_number}",
                        f"ссылка на ADR-{match.group(1)}, файла нет в docs/adr/",
                    )
                )
        problems.extend(finding_problems(f"{relative}:{line_number}", line, known_findings))
        if relative != "product/roadmap.md":
            for match in RULE_RE.finditer(line):
                rule = f"R{match.group(1)}"
                if rule not in rule_ids:
                    problems.append(
                        Problem(
                            f"{relative}:{line_number}",
                            f"ссылка на правило {rule}, которого нет в реестре валидации",
                        )
                    )

    for number, path in known_cards.items():
        if number not in tasks:
            problems.append(
                Problem(
                    path.relative_to(ROOT).as_posix(),
                    f"карточка T-{number} не упомянута в дорожной карте — работа вне плана",
                )
            )

    problems.extend(check_dependencies())
    problems.extend(check_open_milestone_cards())
    return problems


def artifact_matches(artifact: str, relative_path: str) -> bool:
    """Совпадает ли артефакт задачи с файлом, где стоит ссылка.

    Сравнение по вхождению: артефакт может быть каталогом (`render/blender`)
    или файлом (`adapters/placer_cpsat.py`).
    """
    return artifact.strip("`/") in relative_path


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    errors = check()
    if not errors:
        print("ссылки согласованы: задачи, ADR, находки и правила разрешаются")
        return 0
    print(f"\nсверка ссылок: расхождений {len(errors)}\n")
    for problem in errors:
        print(problem.render())
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
