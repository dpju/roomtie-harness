"""PRD как данные: формат каталога `prd/`, поля `prd.md`, журнал, проверка (H-154).

Харнесс 3.0 (ADR-0059, `docs/harness3/architecture.md`, раздел «PRD») делает
единицей работы PRD — каталог с требованием, дизайном и журналом. Работа
харнесса 2.0 была разложена по карточкам, бэклогам вех и сотням записей
реестра, и по задаче не было видно, почему изменился продукт. Здесь — только
формат и его проверка; переходы статусов и запись журнала — H-158, права по
роли — H-159.

## Каталог

```
<[prd] dir>/
  ORDER                 порядок беклога: номер на строку, первые — вверху
  TEMPLATE.md           справочник формата; генерирует `tools/prd.py template`
  PRD-012-<slug>/
    prd.md              продакт и владелец
    design.md           тимлид (у типа «исправление» не обязателен)
    journal.md          все роли, только дописывается
```

Каталог — настройка `[prd] dir` в `.harness/config.toml` (`tools/harness_config.py`):
имён проекта в коде нет (Р11). Прочие файлы в каталоге — ошибка: беклог не
должен обрастать безымянными заметками.

## `prd.md`

Заголовок `# PRD-012. Название`, затем поля строками `**Поле:** значение` —
как у карточек `tasks/`; строка без поля, идущая следом, продолжает значение.
Поля-таблицы (DoD, вопросы) и списки — разделы `## Имя`. Перечень полей —
`FIELDS`, единственный (правило Н16): его читают проверка, заготовка `new` и
шаблон `TEMPLATE.md`. Обязательность и пределы длины — из таблицы «Поля
`prd.md`» проекта; менять пределы — словом владельца.

`**Статус:**` пишется с датой перевода: `IDEA (2026-12-09)` — как статусы
реестра решений (`отвечен (ГГГГ-ММ-ДД)`); дату печатает `prd.py list`.

## Журнал

Запись — раздел `## ГГГГ-ММ-ДД — роль` с полями `JOURNAL_FIELDS`, все
обязательны (значение «нет» — ответ, пустое — нет). Разбор — `parse_journal`.
Отметку перехода `**Переход:**` (`JOURNAL_TRANSITION`) дописывает в конец
журнала `prd.py move` (H-158); руками её не пишут.

## Переходы

Таблица переходов статусов — `TRANSITIONS` (H-158), строка на строку таблицы
«Статусы и переходы» проекта: откуда, куда, роль и проверка условия. Команда
`prd.py move` ищет в ней переход, сверяет роль, запись журнала и условие.

Только stdlib: модуль импортируют хуки, запускаемые системным python.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

# --- типы, статусы, этапы -------------------------------------------------------------

TYPE_PRODUCT: Final = "продукт"
TYPE_HARNESS: Final = "харнесс"
TYPE_FIX: Final = "исправление"
TYPES: Final[tuple[str, ...]] = (TYPE_PRODUCT, TYPE_HARNESS, TYPE_FIX)
"""Тип PRD. «Исправление» — короткая форма: название, «что сломано», DoD, журнал."""

FULL_TYPES: Final[tuple[str, ...]] = (TYPE_PRODUCT, TYPE_HARNESS)

IDEA: Final = "IDEA"
R4D: Final = "R4D"
IN_PROGRESS: Final = "IN PROGRESS"
QA: Final = "QA"
READY: Final = "READY"
DEPLOY: Final = "DEPLOY"
PROD: Final = "PROD"
REJECTED: Final = "REJECTED"
STATUSES: Final[tuple[str, ...]] = (IDEA, R4D, IN_PROGRESS, QA, READY, DEPLOY, PROD, REJECTED)
"""Статусы в порядке жизни PRD. Переходы между ними — H-158 (`prd.py move`)."""

APPROVED_STATUSES: Final[frozenset[str]] = frozenset({R4D, IN_PROGRESS, QA, READY, DEPLOY, PROD})
"""Статусы «для R4D» таблицы проекта: PRD одобрен и дальше. REJECTED сюда не
входит — отклонённый PRD полей одобрения не требует."""

STAGES: Final[tuple[str, ...]] = ("черновик", "проверка", "вопросы", "на одобрении")
"""Этапы IDEA."""

LAUNCH_VALUES: Final[tuple[str, ...]] = ("сразу", "ждать")
AUTODEPLOY_VALUES: Final[tuple[str, ...]] = ("да", "нет")

# --- перечень полей (Н16) -------------------------------------------------------------

LINE: Final = "строка"
"""Поле строкой `**Поле:** значение` в заголовке `prd.md`."""
SECTION: Final = "раздел"
"""Поле разделом `## Поле`: таблица или список."""
TABLE: Final = "таблица"
"""Раздел-таблица: пуст, пока в нём нет строки данных под шапкой."""

Rule = Callable[[str, str], bool]
"""Обязательность поля: (тип, статус) → обязательно ли непустое значение."""


def _always(_kind: str, _status: str) -> bool:
    return True


def _never(_kind: str, _status: str) -> bool:
    return False


def _in_idea(_kind: str, status: str) -> bool:
    return status == IDEA


def _rejected(_kind: str, status: str) -> bool:
    # «Возврат QA» (QA → IN PROGRESS) по одному файлу не виден: комментарий при
    # нём требует переход `prd.py move` (H-158), здесь — только REJECTED.
    return status == REJECTED


def _approved_full(kind: str, status: str) -> bool:
    return kind in FULL_TYPES and status in APPROVED_STATUSES


def _approved_any(_kind: str, status: str) -> bool:
    return status in APPROVED_STATUSES


@dataclass(frozen=True)
class Field:
    """Поле `prd.md`: имя, форма, обязательность, предел, допустимые значения."""

    name: str
    form: str
    required: Rule
    when: str
    """Обязательность словами — для шаблона и сообщений."""
    limit: int | None = None
    """Предел длины значения в символах; `None` — без предела."""
    values: tuple[str, ...] = ()
    """Допустимые значения; пусто — свободный текст."""
    types: tuple[str, ...] = TYPES
    """Типы PRD, у которых поле есть; у прочих оно — ошибка."""
    hint: str = ""
    """Что писать — для шаблона."""
    columns: tuple[str, ...] = ()
    """Шапка раздела-таблицы."""


F_NUMBER: Final = "Номер"
F_TITLE: Final = "Название"
F_TYPE: Final = "Тип"
F_STATUS: Final = "Статус"
F_COMMENT: Final = "Комментарий к статусу"
F_STAGE: Final = "Этап IDEA"
F_APPROVAL: Final = "Одобрение владельца"
F_LAUNCH: Final = "Запуск"
F_AUTODEPLOY: Final = "Автодеплой"
F_PROBLEM: Final = "Проблема"
F_STORY: Final = "Пользовательская история"
F_BROKEN: Final = "Что сломано"
F_DOD: Final = "DoD"
F_OWNER_DECISIONS: Final = "Решения владельца"
F_QUESTIONS: Final = "Вопросы"

FIELDS: Final[tuple[Field, ...]] = (
    Field(F_NUMBER, LINE, _always, "всегда", hint="PRD-NNN, как имя каталога"),
    Field(
        F_TITLE, LINE, _always, "всегда", limit=80, hint="ценность для пользователя, одной фразой"
    ),
    Field(F_TYPE, LINE, _always, "всегда", values=TYPES),
    Field(
        F_STATUS,
        LINE,
        _always,
        "всегда",
        values=STATUSES,
        hint="статус и дата перевода: IDEA (ГГГГ-ММ-ДД)",
    ),
    Field(
        F_COMMENT,
        LINE,
        _rejected,
        "у REJECTED и возврата из QA",
        limit=300,
        hint="почему статус такой",
    ),
    Field(F_STAGE, LINE, _in_idea, "в IDEA", values=STAGES),
    Field(
        F_APPROVAL,
        LINE,
        _approved_full,
        "для R4D",
        hint="ГГГГ-ММ-ДД, слова владельца дословно",
    ),
    Field(F_LAUNCH, LINE, _approved_full, "для R4D", values=LAUNCH_VALUES),
    Field(F_AUTODEPLOY, LINE, _approved_full, "для R4D", values=AUTODEPLOY_VALUES),
    Field(
        F_PROBLEM,
        LINE,
        _approved_full,
        "для R4D",
        limit=600,
        types=FULL_TYPES,
        hint="JTBD: кто, в какой ситуации, что хочет получить",
    ),
    Field(
        F_STORY,
        LINE,
        _approved_full,
        "для R4D",
        limit=1500,
        types=FULL_TYPES,
        hint="как пользователь проходит путь после сдачи",
    ),
    Field(
        F_BROKEN,
        LINE,
        _approved_any,
        "для R4D",
        types=(TYPE_FIX,),
        hint="что сломано и как это видно",
    ),
    Field(
        F_DOD,
        TABLE,
        _approved_any,
        "для R4D",
        hint="проверяемые утверждения, как «Критерий приёмки» карточки",
        columns=("Что", "Как проверяется", "Ожидание"),
    ),
    Field(
        F_OWNER_DECISIONS,
        SECTION,
        _never,
        "если есть",
        hint="цена, новый сервис, отказ от возможности — строкой на решение",
    ),
    Field(
        F_QUESTIONS,
        TABLE,
        _never,
        "пока есть",
        hint="вопрос с адресатом, ответом и датой ответа",
        columns=("Вопрос", "Кому", "Ответ", "Дата"),
    ),
)
"""Поля `prd.md` — единственный перечень (Н16). Источник — таблица «Поля
`prd.md`» в `docs/harness3/architecture.md`; пределы длины — оттуда же."""


def spec_of(name: str) -> Field | None:
    """Поле перечня по имени — поиском по `FIELDS` при каждом вызове: копии
    перечня в словаре нет, подмена `FIELDS` в тесте видна всем (Н16)."""
    return next((spec for spec in FIELDS if spec.name == name), None)


JOURNAL_DONE: Final = "Сделано"
JOURNAL_FIELDS: Final[tuple[str, ...]] = (
    JOURNAL_DONE,
    "Заметки для следующей роли",
    "Пересечения с другими PRD",
    "Действия владельца",
    "Оценки уроков",
)
"""Поля записи журнала (раздел «Журнал PRD вместо хендоффа» проекта)."""

JOURNAL_TRANSITION: Final = "Переход"
"""Отметка перехода (H-158): `prd.py move` дописывает её в конец журнала —
полем последней записи — `**Переход:** откуда → куда — роль, дата`. Байты
прежних записей не меняются; по отметке `move` отличает записи, сделанные
после предыдущего перехода, — дата записи для этого груба: за день PRD
проходит несколько переходов. Поле не обязательно."""

# --- имена и разбор строк -------------------------------------------------------------

PREFIX: Final = "PRD"
ORDER_FILE: Final = "ORDER"
TEMPLATE_FILE: Final = "TEMPLATE.md"
PRD_FILE: Final = "prd.md"
DESIGN_FILE: Final = "design.md"
JOURNAL_FILE: Final = "journal.md"
FILES: Final[tuple[str, ...]] = (PRD_FILE, DESIGN_FILE, JOURNAL_FILE)

NUMBER_RE: Final = re.compile(r"^PRD-\d{3}$")
DIR_RE: Final = re.compile(r"^(PRD-\d{3})-[a-z0-9]+(?:-[a-z0-9]+)*$")
TITLE_RE: Final = re.compile(r"^#\s+(\S+?)\.\s+(\S.*?)\s*$")
FIELD_RE: Final = re.compile(r"^\*\*(?P<name>[^*]+?):\*\*\s*(?P<value>.*?)\s*$")
"""Строка поля — та же форма, что у карточек `tasks/` и реестра решений."""
SECTION_RE: Final = re.compile(r"^##\s+(?P<name>\S.*?)\s*$")
STATUS_RE: Final = re.compile(r"^(?P<status>[A-Z][A-Z0-9 ]*?)\s*\((?P<date>\d{4}-\d{2}-\d{2})\)$")
JOURNAL_HEAD_RE: Final = re.compile(r"^##\s+(?P<date>\d{4}-\d{2}-\d{2})\s+—\s+(?P<role>\S.*?)\s*$")
TABLE_ROW_RE: Final = re.compile(r"^\|.*\|$")
TABLE_RULE_RE: Final = re.compile(r"^\|[\s:|-]+\|$")


@dataclass(frozen=True)
class Problem:
    """Ошибка формата: путь от корня дерева, поле (или пусто) и что не так."""

    where: str
    field: str
    message: str

    def render(self) -> str:
        place = f"{self.where}: {self.field}" if self.field else self.where
        return f"{place} — {self.message}"


@dataclass
class Document:
    """Разобранный `prd.md`: заголовок, поля-строки, разделы и что не так с формой."""

    heading: tuple[str, str] | None
    lines: dict[str, str] = field(default_factory=dict)
    sections: dict[str, str] = field(default_factory=dict)
    order: list[str] = field(default_factory=list)
    """Имена полей и разделов в порядке файла, с повторами."""

    def value(self, name: str) -> str:
        return self.lines.get(name, self.sections.get(name, ""))

    @property
    def kind(self) -> str:
        return self.lines.get(F_TYPE, "")

    @property
    def status(self) -> str:
        """Статус без даты; неразборчивое значение — как есть."""
        raw = self.lines.get(F_STATUS, "")
        match = STATUS_RE.match(raw)
        return match.group("status") if match else raw

    @property
    def status_date(self) -> str:
        match = STATUS_RE.match(self.lines.get(F_STATUS, ""))
        return match.group("date") if match else ""


def parse_prd(text: str) -> Document:
    """`prd.md` → поля. Поля-строки — до первого раздела `## `; после — разделы."""
    lines = text.splitlines()
    heading = next(
        ((m.group(1), m.group(2)) for m in map(TITLE_RE.match, lines) if m is not None), None
    )
    doc = Document(heading)
    current: str | None = None
    section: str | None = None
    body: list[str] = []
    for raw in lines:
        stripped = raw.strip()
        head = SECTION_RE.match(stripped)
        if head is not None:
            if section is not None:
                doc.sections.setdefault(section, "\n".join(body).strip())
            section, body, current = head.group("name"), [], None
            doc.order.append(section)
            continue
        if section is not None:
            body.append(raw)
            continue
        match = FIELD_RE.match(stripped)
        if match is not None:
            current = match.group("name").strip()
            doc.order.append(current)
            if current not in doc.lines:
                doc.lines[current] = match.group("value")
            else:
                current = None  # повтор: значение первого, повтор ловит проверка
            continue
        if not stripped or stripped.startswith("#"):
            current = None
            continue
        if current is not None:
            doc.lines[current] = f"{doc.lines[current]} {stripped}".strip()
    if section is not None:
        doc.sections.setdefault(section, "\n".join(body).strip())
    return doc


def table_rows(body: str) -> list[list[str]]:
    """Строки данных таблицы раздела: без шапки и линейки."""
    rows = [line.strip() for line in body.splitlines() if TABLE_ROW_RE.match(line.strip())]
    data = rows[2:] if len(rows) >= 2 and TABLE_RULE_RE.match(rows[1]) else rows
    return [[cell.strip() for cell in row.strip("|").split("|")] for row in data]


def is_empty(spec: Field, value: str) -> bool:
    if spec.form == TABLE:
        return not any(any(cell for cell in row) for row in table_rows(value))
    return not value.strip()


@dataclass(frozen=True)
class JournalEntry:
    """Запись журнала: дата и роль из заголовка, поля записи."""

    date: str
    role: str
    fields: dict[str, str]
    line: int
    """Номер строки заголовка (с 1) — для сообщений."""


def parse_journal(text: str) -> tuple[list[JournalEntry], list[tuple[int, str]]]:
    """`journal.md` → записи и ошибки формы (номер строки, текст).

    Запись — раздел `## ГГГГ-ММ-ДД — роль`; поля — строками до следующего
    раздела. Раздел второго уровня другой формы — ошибка: журнал читают
    машины (H-158, `lessons.py`), запись, которую они не узнают, пропала бы."""
    entries: list[JournalEntry] = []
    errors: list[tuple[int, str]] = []
    head: re.Match[str] | None = None
    start = 0
    values: dict[str, str] = {}
    current: str | None = None

    def close() -> None:
        if head is not None:
            entries.append(JournalEntry(head.group("date"), head.group("role"), values, start))

    for number, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if stripped.startswith("## "):
            close()
            head, start, values, current = JOURNAL_HEAD_RE.match(stripped), number, {}, None
            if head is None:
                errors.append((number, f"заголовок записи не «## ГГГГ-ММ-ДД — роль»: {stripped}"))
            continue
        match = FIELD_RE.match(stripped)
        if match is not None:
            current = match.group("name").strip()
            if head is None:
                errors.append((number, f"поле «{current}» вне записи"))
                current = None
            elif current in values:
                errors.append((number, f"поле «{current}» повторено в записи"))
                current = None
            else:
                values[current] = match.group("value")
            continue
        if not stripped:
            current = None
        elif current is not None:
            values[current] = f"{values[current]} {stripped}".strip()
    close()
    return entries, errors


# --- шаблон ---------------------------------------------------------------------------


def fields_of(kind: str) -> tuple[Field, ...]:
    return tuple(spec for spec in FIELDS if kind in spec.types)


def render_prd(number: str, title: str, kind: str, day: str) -> str:
    """Заготовка `prd.md` типа `kind`: заполнены номер, название, тип, статус
    IDEA с датой и этап «черновик»; прочие поля — пустые строки и разделы."""
    known = {
        F_NUMBER: number,
        F_TITLE: title,
        F_TYPE: kind,
        F_STATUS: f"{IDEA} ({day})",
        F_STAGE: STAGES[0],
    }
    out = [f"# {number}. {title}", ""]
    specs = fields_of(kind)
    out += [
        f"**{spec.name}:** {known.get(spec.name, '')}".rstrip()
        for spec in specs
        if spec.form == LINE
    ]
    for spec in specs:
        if spec.form == LINE:
            continue
        out += ["", f"## {spec.name}"]
        if spec.columns:
            out += ["", "| " + " | ".join(spec.columns) + " |", "|" + " --- |" * len(spec.columns)]
    return "\n".join(out) + "\n"


def render_design(number: str, title: str) -> str:
    return (
        f"# {number}. Дизайн — {title}\n\n"
        "Пишет тимлид: решения, файлы, карточки и их зависимости.\n"
    )


def render_journal(number: str, title: str) -> str:
    return (
        f"# {number}. Журнал — {title}\n\n"
        "Записи только дописываются: `## ГГГГ-ММ-ДД — роль` и поля "
        + ", ".join(f"«{name}»" for name in JOURNAL_FIELDS)
        + ".\n"
    )


def render_template() -> str:
    """`TEMPLATE.md`: таблица полей и заготовки по типам — из `FIELDS`."""
    out = [
        "# Шаблон PRD",
        "",
        "Файл генерирует `python tools/prd.py template` из перечня полей",
        "`tools/prd_model.py` (`FIELDS`); руками не править — `prd.py check`",
        "сверяет его с перечнем. Новый PRD — `python tools/prd.py new`.",
        "",
        "## Поля `prd.md`",
        "",
        "| Поле | Форма | Обязательно | Предел | Значения | Типы |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for spec in FIELDS:
        limit = f"≤ {spec.limit} символов" if spec.limit else "—"
        values = " / ".join(spec.values) if spec.values else (spec.hint or "—")
        types = "все" if spec.types == TYPES else " / ".join(spec.types)
        out.append(f"| {spec.name} | {spec.form} | {spec.when} | {limit} | {values} | {types} |")
    out += [
        "",
        "Статус пишется с датой перевода: `IDEA (ГГГГ-ММ-ДД)`.",
        "",
        "## Запись журнала",
        "",
        "Заголовок `## ГГГГ-ММ-ДД — роль`, поля строками, все обязательны:",
        "",
        *(f"* **{name}**" for name in JOURNAL_FIELDS),
    ]
    for kind in (TYPE_PRODUCT, TYPE_FIX):
        sample = render_prd("PRD-NNN", "Название", kind, "ГГГГ-ММ-ДД")
        label = " / ".join(FULL_TYPES) if kind == TYPE_PRODUCT else kind
        out += ["", f"## Заготовка `prd.md`: {label}", "", "```markdown", sample.rstrip(), "```"]
    return "\n".join(out) + "\n"


# --- проверка -------------------------------------------------------------------------


def check_document(where: str, number: str, doc: Document) -> list[Problem]:
    """Ошибки `prd.md` одного PRD: поля, значения, пределы, обязательность."""
    problems: list[Problem] = []

    def add(name: str, message: str) -> None:
        problems.append(Problem(where, name, message))

    seen: set[str] = set()
    for name in doc.order:
        if name in seen:
            add(name, "поле повторено")
        seen.add(name)
    kind = doc.kind
    if kind and kind not in TYPES:
        add(F_TYPE, f"неизвестный тип «{kind}»; известные: {', '.join(TYPES)}")
    raw_status = doc.lines.get(F_STATUS, "")
    if raw_status and STATUS_RE.match(raw_status) is None:
        add(F_STATUS, f"«{raw_status}» не в форме «СТАТУС (ГГГГ-ММ-ДД)»")
    for name in [*doc.lines, *doc.sections]:
        spec = spec_of(name)
        if spec is None:
            add(name, f"неизвестное поле; известные: {', '.join(s.name for s in FIELDS)}")
            continue
        form = "строкой «**Поле:**»" if spec.form == LINE else "разделом «## Поле»"
        if (spec.form == LINE) != (name in doc.lines):
            add(name, f"поле пишется {form}")
        if kind in TYPES and kind not in spec.types:
            add(name, f"поля нет у типа «{kind}»")
        value = doc.value(name)
        if spec.limit is not None and len(value) > spec.limit:
            add(name, f"длина {len(value)} символов, предел {spec.limit}")
        checked = value
        if name == F_STATUS:
            # Неверная форма уже названа выше; значение без даты не сверяется.
            checked = doc.status if STATUS_RE.match(raw_status) else ""
        if spec.values and checked and checked not in spec.values:
            add(name, f"неизвестное значение «{checked}»; допустимы: {', '.join(spec.values)}")
    status = doc.status
    if kind in TYPES and status in STATUSES:
        for spec in fields_of(kind):
            if spec.required(kind, status) and is_empty(spec, doc.value(spec.name)):
                add(spec.name, f"обязательно ({spec.when}) и пусто при статусе {status}")
    else:
        for name in (F_NUMBER, F_TITLE, F_TYPE, F_STATUS):
            if not doc.value(name):
                add(name, "обязательно (всегда) и пусто")
    if doc.lines.get(F_NUMBER) and doc.lines[F_NUMBER] != number:
        add(F_NUMBER, f"«{doc.lines[F_NUMBER]}» расходится с именем каталога {number}")
    expected = (doc.lines.get(F_NUMBER, ""), doc.lines.get(F_TITLE, ""))
    if doc.heading is None:
        add("", "нет заголовка «# PRD-NNN. Название»")
    elif doc.heading != expected:
        add(
            "",
            f"заголовок «# {doc.heading[0]}. {doc.heading[1]}» расходится "
            "с полями номера и названия",
        )
    return problems


def check_journal(where: str, text: str) -> list[Problem]:
    entries, errors = parse_journal(text)
    problems = [Problem(f"{where}:{line}", "", message) for line, message in errors]
    for entry in entries:
        place = f"{where}:{entry.line}"
        for name in entry.fields:
            if name not in JOURNAL_FIELDS and name != JOURNAL_TRANSITION:
                problems.append(Problem(place, name, "неизвестное поле записи журнала"))
        for name in JOURNAL_FIELDS:
            if not entry.fields.get(name, "").strip():
                problems.append(Problem(place, name, "поле записи журнала пусто или его нет"))
    return problems


def read_order(text: str) -> tuple[list[str], list[tuple[int, str]]]:
    """`ORDER` → номера по порядку и ошибки (номер строки, текст).

    Пустые строки и строки с `#` пропускаются."""
    numbers: list[str] = []
    errors: list[tuple[int, str]] = []
    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if NUMBER_RE.match(line) is None:
            errors.append((line_no, f"строка «{line}» — не номер PRD-NNN"))
        else:
            numbers.append(line)
    return numbers, errors


def check_tree(base: Path, shown: str, elsewhere: Iterable[str] = ()) -> list[Problem]:
    """Ошибки каталога PRD `base`; `shown` — его путь от корня для сообщений.

    `elsewhere` — номера PRD, живущих вне каталога (в несли́тых ветках
    `p/PRD-NNN`, H-198): их строка в `ORDER` — не висячая. Каталог без строки в
    `ORDER` — не ошибка: ветка PRD `ORDER` не трогает, чтобы две ветки сливались в
    любом порядке без конфликта; такие PRD идут в конце беклога по номеру."""
    if not base.is_dir():
        return [Problem(shown, "", "нет каталога PRD (настройка [prd] dir)")]
    problems: list[Problem] = []
    order_path = base / ORDER_FILE
    order: list[str] = []
    if not order_path.is_file():
        problems.append(Problem(f"{shown}/{ORDER_FILE}", "", "нет файла порядка беклога"))
    else:
        order, errors = read_order(order_path.read_text(encoding="utf-8"))
        problems += [Problem(f"{shown}/{ORDER_FILE}:{n}", "", m) for n, m in errors]
        for number in sorted({n for n in order if order.count(n) > 1}):
            problems.append(Problem(f"{shown}/{ORDER_FILE}", "", f"{number} повторён"))
    template = base / TEMPLATE_FILE
    if not template.is_file() or template.read_text(encoding="utf-8") != render_template():
        problems.append(
            Problem(
                f"{shown}/{TEMPLATE_FILE}",
                "",
                "шаблон расходится с перечнем полей: python tools/prd.py template",
            )
        )
    dirs: dict[str, list[str]] = {}
    for entry in sorted(base.iterdir(), key=lambda path: path.name):
        if entry.name in (ORDER_FILE, TEMPLATE_FILE):
            continue
        match = DIR_RE.match(entry.name) if entry.is_dir() else None
        if match is None:
            problems.append(
                Problem(f"{shown}/{entry.name}", "", "лишнее в каталоге: ждётся PRD-NNN-<slug>/")
            )
            continue
        dirs.setdefault(match.group(1), []).append(entry.name)
    for number, names in sorted(dirs.items()):
        if len(names) > 1:
            listed = ", ".join(names)
            problems.append(Problem(shown, "", f"номер {number} повторён в каталогах: {listed}"))
        for name in names:
            problems += check_prd_dir(base / name, f"{shown}/{name}", number)
    known = set(dirs) | set(elsewhere)
    for number in dict.fromkeys(order):
        if number not in known:
            problems.append(
                Problem(f"{shown}/{ORDER_FILE}", "", f"{number} в порядке, а каталога нет")
            )
    return problems


def check_prd_dir(path: Path, shown: str, number: str) -> list[Problem]:
    problems: list[Problem] = []
    prd = path / PRD_FILE
    if not prd.is_file():
        return [Problem(f"{shown}/{PRD_FILE}", "", "нет файла")]
    doc = parse_prd(prd.read_text(encoding="utf-8"))
    problems += check_document(f"{shown}/{PRD_FILE}", number, doc)
    needed = (PRD_FILE, JOURNAL_FILE) if doc.kind == TYPE_FIX else FILES
    for name in needed[1:]:
        if not (path / name).is_file():
            problems.append(Problem(f"{shown}/{name}", "", "нет файла"))
    journal = path / JOURNAL_FILE
    if journal.is_file():
        text = journal.read_text(encoding="utf-8")
        problems += check_journal(f"{shown}/{JOURNAL_FILE}", text)
        problems += check_transitions(f"{shown}/{JOURNAL_FILE}", doc, text)
    return problems


def render_problems(problems: Iterable[Problem]) -> str:
    return "\n".join(problem.render() for problem in problems)


# --- переходы статусов (H-158) --------------------------------------------------------

ROLE_ENV: Final = "HARNESS_ROLE"
"""Переменная окружения с ролью сессии; её ставит диспетчер (H-169). Нет
переменной — интерактивная сессия владельца и продакта."""

ROLE_PRODUCT: Final = "product"
ROLE_TEAMLEAD: Final = "teamlead"
ROLE_TESTER: Final = "tester"
ROLE_SCM: Final = "scm"
"""Роли, переводящие статусы. Перечень ролей — `harness_config.ROLE_NAMES`;
что эти имена в нём есть, сверяет тест (модуль настроек сюда не тянется:
модель читают хуки)."""

CREATE_ROLE: Final = ROLE_PRODUCT
"""Строка «→ IDEA (черновик)» таблицы: PRD заводит продакт (`prd.py new`)."""

BRANCH_PREFIX: Final = "p/"
"""Ветка PRD — `p/PRD-NNN` (как `card_check.PRD_BRANCHES`)."""

VERIFY_FULL_OK: Final = "OK: все проверки пройдены"
"""Итог зелёного полного `verify` — `tasks.FULL_OK`; совпадение сверяет тест
(раннер сюда не импортируется: он тяжёл и не stdlib-модуль `tools/`)."""

VERIFY_FULL_BLENDER_OFF: Final = "OK (не исполнялись: тесты Blender (заморожен, ADR-0048))"
"""Итог зелёного полного `verify`, пока тесты Blender сняты из сбора (H-068,
ADR-0048): `tasks.final_line` печатает его вместо `FULL_OK` на каждом полном
прогоне. Без него переход QA → READY был недостижим честной записью (F-253,
H-164). Неполный уровень сюда не проходит: у него за `ADR-0048)` идёт `; уровень`,
а не `)`. Совпадение с раннером сверяет `tests/harness/test_prd_move.py`."""

VERIFY_FULL_GREEN: Final[tuple[str, ...]] = (VERIFY_FULL_OK, VERIFY_FULL_BLENDER_OFF)
"""Итоговые строки зелёного полного `verify`."""

VERIFY_BLENDER_OFF_TAIL: Final = "не исполнялись: тесты Blender (заморожен, ADR-0048)"
VERIFY_FULL_LEVEL_KEY: Final = "полный"
"""Ключ полного уровня в записи раннера — `tasks.LEVEL_KEYS[tasks.FULL_LEVEL]`."""
VERIFY_LEVEL_KEYS: Final[dict[str, str]] = {
    "уровень: документы": "docs",
    "уровень: харнесс; не исполнялись: тесты продукта": "harness",
    "уровень: продукт; не исполнялись: тесты харнесса": "product",
}
"""Хвост итога зелёного `verify` уровня стороны (`tasks.LEVEL_SUFFIX`, H-206) →
ключ уровня в записи раннера (`tasks.LEVEL_KEYS`): переход READY сверяет
уровень из журнала с записью на той же вершине (H-178). Снимок констант раннера:
`tasks.py` тяжёл и сюда не импортируется; совпадение сверяет
`tests/harness/test_prd_move.py`."""
VERIFY_SIDE_SUFFIXES: Final[tuple[str, ...]] = tuple(VERIFY_LEVEL_KEYS)
VERIFIED_FILE: Final = "interior-verified.json"
"""Запись зелёных `verify` раннера по вершинам в общем каталоге git — `tasks.VERIFIED_FILE`;
читает её `prd.verified_level`, как `tasks.py verified`."""

VERIFY_COUNTED_RE: Final = re.compile(
    r"OK \((?:"
    + re.escape(VERIFY_BLENDER_OFF_TAIL)
    + r"; )?(?P<suffix>"
    + "|".join(re.escape(suffix) for suffix in VERIFY_SIDE_SUFFIXES)
    + r")\)"
)


def verify_level(text: str) -> str | None:
    """Ключ уровня (как в записи раннера) итога зелёного `verify`, который
    засчитывает слияние (H-208): полный либо уровень стороны; иначе `None`.
    «OK, но …» (пропуски по данным) и итоги иных уровней — нет; что уровень
    записи отвечает составу ветки, пересчитывает `tasks.py verified` по git."""
    if any(line in text for line in VERIFY_FULL_GREEN):
        return VERIFY_FULL_LEVEL_KEY
    found = VERIFY_COUNTED_RE.search(text)
    return VERIFY_LEVEL_KEYS[found.group("suffix")] if found else None


def verify_counted(text: str) -> bool:
    """Есть ли в тексте итог зелёного `verify`, который засчитывает слияние."""
    return verify_level(text) is not None


VERIFY_NOT_COUNTED: Final = (
    "нет итога verify засчитываемого уровня — полного «{full}» либо уровня стороны (H-208)"
)

VERIFY_OK_RE: Final = re.compile(r"(?<!\w)OK(?::|\s\(|,\s)")
"""Итог зелёного `verify` любого уровня: «OK: …», «OK (уровень: …)», «OK, но …»."""

SHA_RE: Final = re.compile(r"(?<![0-9A-Za-z])[0-9a-f]{7,40}(?![0-9A-Za-z])")
APPROVAL_RE: Final = re.compile(r"^\d{4}-\d{2}-\d{2}(?![\d-])\W*(?P<words>.*\w.*)$")
"""«Одобрение владельца»: дата, затем слова владельца."""

Q_ANSWER: Final = "Ответ"
Q_DATE: Final = "Дата"


@dataclass(frozen=True)
class State:
    """Статус и, у IDEA, этап. Этап пуст в строке таблицы — любой этап статуса."""

    status: str
    stage: str = ""

    def render(self) -> str:
        return f"{self.status} ({self.stage})" if self.stage else self.status


def state_of(doc: Document) -> State:
    stage = doc.lines.get(F_STAGE, "") if doc.status == IDEA else ""
    return State(doc.status, stage)


def parse_target(text: str) -> State:
    """Цель `move`: статус или этап IDEA (этап — переход внутри IDEA)."""
    target = " ".join(text.split())
    if target in STAGES:
        return State(IDEA, target)
    if target.upper() in STATUSES:
        return State(target.upper())
    known = ", ".join((*STATUSES, *STAGES))
    raise ValueError(f"неизвестная цель «{text}»; известные: {known}")


@dataclass(frozen=True)
class MoveContext:
    """Что видит проверка условия перехода."""

    number: str
    before: Document
    after: Document
    """`prd.md` после перехода — каким его запишет `move`."""
    design: str
    """Текст `design.md`; нет файла — пусто."""
    entry: JournalEntry
    """Запись журнала от роли перехода, сделанная после предыдущего перехода."""
    others: Mapping[str, Document]
    """Прочие PRD каталога по номеру."""
    max_teamleads: int
    tip: Callable[[], str | None]
    """Вершина ветки `p/PRD-NNN`; нет ветки — `None`."""
    merged: Callable[[str], bool]
    """Коммит уже в основной ветке."""
    verified: Callable[[str], str | None]
    """Ключ уровня записи раннера о зелёном `verify` на коммите; нет записи — `None`
    (H-178, F-253: одного текста журнала мало)."""
    prd_only_since: Callable[[str], bool]
    """Коммит — предок вершины ветки, и после него в ветке менялись только файлы
    PRD (`prd/`): запись журнала и статус коммитит сама команда `prd.py` (H-198),
    поэтому проверенная вершина из журнала отстаёт от вершины ветки на эти
    коммиты, и они не требуют нового прогона."""

    @property
    def branch(self) -> str:
        return f"{BRANCH_PREFIX}{self.number}"


Check = Callable[[MoveContext], list[str]]


@dataclass(frozen=True)
class Transition:
    """Строка таблицы «Статусы и переходы»: `None` в `source` — из любого статуса."""

    source: State | None
    target: State
    role: str
    when: str
    """Условие словами — для отказа и справки."""
    check: Check

    def matches(self, source: State, target: State) -> bool:
        if target != self.target or source == target:
            return False
        if self.source is None:
            return True
        return self.source.status == source.status and self.source.stage in ("", source.stage)


def _r4d_fields(doc: Document, skip: tuple[str, ...] = ()) -> list[str]:
    kind = doc.kind
    return [
        f"«{spec.name}» пусто — обязательно {spec.when}"
        for spec in fields_of(kind)
        if spec.name not in skip
        and spec.required(kind, R4D)
        and is_empty(spec, doc.value(spec.name))
    ]


def open_questions(doc: Document) -> list[str]:
    """Вопросы раздела «Вопросы» без ответа или без даты ответа."""
    spec = spec_of(F_QUESTIONS)
    columns = spec.columns if spec is not None else ()
    answer, day = columns.index(Q_ANSWER), columns.index(Q_DATE)
    found: list[str] = []
    for row in table_rows(doc.value(F_QUESTIONS)):
        if not any(row):
            continue
        cells = [*row, *([""] * len(columns))]
        if not cells[answer] or not cells[day]:
            found.append(cells[0] or "(без текста)")
    return found


def design_filled(ctx: MoveContext) -> bool:
    """`design.md` дописан тимлидом: не пуст и не заготовка `new`."""
    title = ctx.before.lines.get(F_TITLE, "")
    return bool(ctx.design.strip()) and (
        ctx.design.strip() != render_design(ctx.number, title).strip()
    )


def _check_draft(ctx: MoveContext) -> list[str]:
    # «Кроме дизайна»: design.md пишет тимлид на проверке; одобрения владельца на
    # черновике ещё нет — его требует IDEA → R4D.
    return _r4d_fields(ctx.after, skip=(F_APPROVAL,))


def _check_questions_written(ctx: MoveContext) -> list[str]:
    if open_questions(ctx.after):
        return []
    return [f"в разделе «{F_QUESTIONS}» нет вопроса без ответа"]


def _check_questions_answered(ctx: MoveContext) -> list[str]:
    return [f"вопрос без ответа: {question}" for question in open_questions(ctx.after)]


def _check_for_approval(ctx: MoveContext) -> list[str]:
    reasons = _check_questions_answered(ctx)
    if ctx.after.kind in FULL_TYPES and not design_filled(ctx):
        reasons.append(f"{DESIGN_FILE} не заполнен")
    return reasons


def _check_approval(ctx: MoveContext) -> list[str]:
    # Пустое обязательное поле называет проверка формата `check_document`; здесь —
    # форма заполненного: дата и слова владельца.
    value = ctx.after.value(F_APPROVAL)
    if value and APPROVAL_RE.match(value) is None:
        return [f"«{F_APPROVAL}» — дата и слова владельца: ГГГГ-ММ-ДД, «…»; сейчас «{value}»"]
    return []


def _check_launch(ctx: MoveContext) -> list[str]:
    reasons: list[str] = []
    launch = ctx.after.value(F_LAUNCH)
    if launch != LAUNCH_VALUES[0]:
        reasons.append(
            f"«{F_LAUNCH}: {launch or '—'}» — тимлид берёт PRD при «{F_LAUNCH}: "
            f"{LAUNCH_VALUES[0]}»; команду владельца продакт вписывает этим полем"
        )
    busy = sorted(n for n, doc in ctx.others.items() if doc.status == IN_PROGRESS)
    if len(busy) >= ctx.max_teamleads:
        reasons.append(
            f"мест тимлидов нет: {IN_PROGRESS} у {', '.join(busy)} при пределе {ctx.max_teamleads}"
        )
    return reasons


def _verify_reasons(ctx: MoveContext, *, full: bool) -> tuple[list[str], list[str]]:
    """Отказы по итогу `verify` и вершине в «Сделано» записи; кандидаты вершины."""
    done = ctx.entry.fields.get(JOURNAL_DONE, "")
    reasons: list[str] = []
    if full and not verify_counted(done):
        reasons.append(
            f"в «{JOURNAL_DONE}» записи журнала " + VERIFY_NOT_COUNTED.format(full=VERIFY_FULL_OK)
        )
    if not full and VERIFY_OK_RE.search(done) is None:
        reasons.append(f"в «{JOURNAL_DONE}» записи журнала нет итоговой строки verify «OK…»")
    shas = SHA_RE.findall(done)
    tip = ctx.tip()
    if tip is not None:
        shas = [sha for sha in shas if tip.startswith(sha) or ctx.prd_only_since(sha)]
    if not shas:
        named = f"вершины ветки {ctx.branch}" + (f" ({tip[:7]})" if tip else "")
        reasons.append(f"в «{JOURNAL_DONE}» записи журнала нет {named}")
    return reasons, shas


def _runner_record(ctx: MoveContext, shas: list[str], level: str | None) -> list[str]:
    """Отказы по записи раннера на вершине из журнала (H-178, F-253): записи нет —
    строка итога вписана без прогона; уровень записи не тот, что назван в
    журнале, — вписан итог другого прогона. `level` — `None` у перехода в QA:
    проект требует короткий `verify`, уровень его выбирает машина."""
    if not shas:
        return []
    sha = shas[0]
    recorded = ctx.verified(sha)
    if recorded is None:
        return [
            f"нет записи раннера о зелёном verify на {sha[:7]} ({VERIFIED_FILE}): итог в"
            " журнале без прогона не засчитывается (F-253) — python tasks.py verify на вершине"
        ]
    if level is not None and recorded != level:
        return [
            f"запись раннера на {sha[:7]} — verify уровня «{recorded}», а итог в журнале —"
            f" «{level}»: в «{JOURNAL_DONE}» нужен итог того прогона, что записан"
        ]
    return []


def _check_to_qa(ctx: MoveContext) -> list[str]:
    if ctx.tip() is None:
        return [f"нет ветки {ctx.branch}"]
    reasons, shas = _verify_reasons(ctx, full=False)
    return reasons + _runner_record(ctx, shas, None)


def _check_comment(ctx: MoveContext) -> list[str]:
    if ctx.after.value(F_COMMENT).strip():
        return []
    return [f"нужен «{F_COMMENT}»: почему PRD возвращён (--comment)"]


def _check_to_ready(ctx: MoveContext) -> list[str]:
    reasons, shas = _verify_reasons(ctx, full=True)
    if shas and not any(ctx.merged(sha) for sha in shas):
        reasons.append(f"вершина {shas[0]} из записи журнала не слита в основную ветку")
    level = verify_level(ctx.entry.fields.get(JOURNAL_DONE, ""))
    return reasons + _runner_record(ctx, shas, level)


def _check_autodeploy(ctx: MoveContext) -> list[str]:
    # «У какого-либо READY»: PRD сборки уходят в DEPLOY по одному, и тот, что
    # её запустил, может уже стоять в DEPLOY — его автодеплой тоже в счёт.
    docs = [ctx.before, *(doc for doc in ctx.others.values() if doc.status in (READY, DEPLOY))]
    if any(doc.value(F_AUTODEPLOY) == AUTODEPLOY_VALUES[0] for doc in docs):
        return []
    return [f"ни у одного PRD в {READY} нет «{F_AUTODEPLOY}: {AUTODEPLOY_VALUES[0]}»"]


def _no_condition(_ctx: MoveContext) -> list[str]:
    return []


TRANSITIONS: Final[tuple[Transition, ...]] = (
    Transition(
        State(IDEA, STAGES[0]),
        State(IDEA, STAGES[1]),
        ROLE_PRODUCT,
        "заполнены поля для R4D, кроме одобрения и дизайна",
        _check_draft,
    ),
    Transition(
        State(IDEA, STAGES[1]),
        State(IDEA, STAGES[2]),
        ROLE_TEAMLEAD,
        "вопросы записаны в PRD",
        _check_questions_written,
    ),
    Transition(
        State(IDEA, STAGES[2]),
        State(IDEA, STAGES[1]),
        ROLE_PRODUCT,
        "на все вопросы есть ответы",
        _check_questions_answered,
    ),
    Transition(
        State(IDEA, STAGES[1]),
        State(IDEA, STAGES[3]),
        ROLE_TEAMLEAD,
        f"{DESIGN_FILE} заполнен, вопросов без ответа нет",
        _check_for_approval,
    ),
    Transition(
        State(IDEA),
        State(R4D),
        ROLE_PRODUCT,
        f"«{F_APPROVAL}» с датой и словами владельца, поля для R4D заполнены",
        _check_approval,
    ),
    Transition(
        State(R4D),
        State(IN_PROGRESS),
        ROLE_TEAMLEAD,
        f"«{F_LAUNCH}: {LAUNCH_VALUES[0]}», есть место тимлида",
        _check_launch,
    ),
    Transition(
        State(IN_PROGRESS),
        State(QA),
        ROLE_TEAMLEAD,
        "в записи журнала — итог короткого verify и вершина ветки PRD",
        _check_to_qa,
    ),
    Transition(
        State(QA),
        State(IN_PROGRESS),
        ROLE_TESTER,
        "причина в журнале и комментарий к статусу",
        _check_comment,
    ),
    Transition(
        State(QA),
        State(READY),
        ROLE_TESTER,
        "в записи журнала — итог verify засчитываемого уровня и вершина ветки, слитая в основную",
        _check_to_ready,
    ),
    Transition(
        State(READY),
        State(DEPLOY),
        ROLE_SCM,
        f"«{F_AUTODEPLOY}: {AUTODEPLOY_VALUES[0]}» у какого-либо READY",
        _check_autodeploy,
    ),
    Transition(
        State(DEPLOY), State(PROD), ROLE_SCM, "выкатка прошла — запись журнала", _no_condition
    ),
    Transition(None, State(REJECTED), ROLE_PRODUCT, "комментарий к статусу", _no_condition),
)
"""Таблица «Статусы и переходы» проекта, кроме строки «→ IDEA» (`CREATE_ROLE`).
Комментарий у REJECTED и поля для R4D требует и проверка формата
`check_document` нового `prd.md` — `move` исполняет её после условия перехода."""


def find_transition(source: State, target: State) -> Transition | None:
    return next((t for t in TRANSITIONS if t.matches(source, target)), None)


def entry_after_last_transition(entries: list[JournalEntry], role: str) -> JournalEntry | None:
    """Последняя запись роли после записи с отметкой предыдущего перехода."""
    marked = max((i for i, e in enumerate(entries) if JOURNAL_TRANSITION in e.fields), default=-1)
    own = [entry for entry in entries[marked + 1 :] if entry.role == role]
    return own[-1] if own else None


def set_line(text: str, name: str, value: str, *, after: str = F_STATUS) -> str:
    """`prd.md` с новым значением поля-строки `name`.

    Строки продолжения прежнего значения уходят вместе с ним. Поля нет — оно
    встаёт следом за полем `after`. Прочие строки файла не меняются."""
    lines = text.splitlines()
    line = f"**{name}:** {value}".rstrip()
    head = next((i for i, raw in enumerate(lines) if SECTION_RE.match(raw.strip())), len(lines))

    def field_at(index: int) -> str | None:
        match = FIELD_RE.match(lines[index].strip())
        return match.group("name").strip() if match else None

    found = next((i for i in range(head) if field_at(i) == name), None)
    if found is None:
        anchor = next((i for i in range(head) if field_at(i) == after), None)
        at = head if anchor is None else anchor + 1
        while anchor is not None and at < head and _continues(lines[at]):
            at += 1
        lines.insert(at, line)
    else:
        end = found + 1
        while end < head and _continues(lines[end]):
            end += 1
        lines[found:end] = [line]
    return "\n".join(lines) + "\n"


def _continues(raw: str) -> bool:
    """Строка продолжает значение поля-строки (как разбирает `parse_prd`)."""
    stripped = raw.strip()
    return bool(stripped) and not stripped.startswith("#") and FIELD_RE.match(stripped) is None


# --- смена статуса только с записью журнала (H-170) -----------------------------------

MARK_RE: Final = re.compile(
    r"^(?P<source>\S.*?)\s+→\s+(?P<target>\S.*?)\s+—\s+(?P<role>[^,]+?),\s*"
    r"(?P<date>\d{4}-\d{2}-\d{2})$"
)
"""Значение отметки `**Переход:**` — как её пишет `prd.py move`:
`откуда → куда — роль, ГГГГ-ММ-ДД`; состояния — `State.render`."""


@dataclass(frozen=True)
class Mark:
    """Отметка перехода: из какого и в какое состояние, роль, индекс записи."""

    source: str
    target: str
    role: str
    entry: int
    """Индекс записи журнала, полем которой стоит отметка."""
    line: int


def transition_marks(
    entries: list[JournalEntry],
) -> tuple[list[Mark], list[tuple[int, str]]]:
    """Отметки переходов по порядку и неразобранные (строка записи, значение)."""
    marks: list[Mark] = []
    broken: list[tuple[int, str]] = []
    for index, entry in enumerate(entries):
        raw = entry.fields.get(JOURNAL_TRANSITION)
        if raw is None:
            continue
        match = MARK_RE.match(raw.strip())
        if match is None:
            broken.append((entry.line, raw.strip()))
            continue
        marks.append(
            Mark(
                match.group("source"),
                match.group("target"),
                match.group("role").strip(),
                index,
                entry.line,
            )
        )
    return marks, broken


def _status_of(rendered: str) -> str:
    """Статус из `State.render`: «IDEA (проверка)» → «IDEA»."""
    return rendered.split(" (", 1)[0].strip()


def check_transitions(where: str, doc: Document, journal: str) -> list[Problem]:
    """Смена статуса без записи журнала (H-170, раздел «Журнал PRD вместо хендоффа»).

    У PRD дальше IDEA (REJECTED тоже: в него приходят из любого статуса
    переходом) статус меняет только `prd.py move`, и каждая смена оставляет
    отметку `**Переход:**` за записью роли перехода. Проверка видит то же, что
    `move` требует до записи, — после неё: правку статуса руками в обход
    `move`, отметку без записи её роли, разрыв цепочки отметок. Поля самих
    записей сверяет `check_journal`.

    Действует для всех PRD без исключения по дате: на 10.12.2026 все 17 PRD
    `prd/` — IDEA, заведены переносом H-161 без переходов, и ни один не
    нарушает правила; переходы через `move` (H-158) отметку пишут с первого.
    PRD в IDEA не проверяется: этапы внутри IDEA — тоже переходы `move`, но
    статус в них не меняется, а запись продакта при заведении `new` не пишет."""
    if doc.status == IDEA or doc.status not in STATUSES:
        return []  # неизвестный статус называет `check_document`
    entries, _ = parse_journal(journal)
    marks, broken = transition_marks(entries)
    problems = [
        Problem(
            f"{where}:{line}",
            JOURNAL_TRANSITION,
            f"отметка перехода не разобрана: «{raw}» — пишет её только prd.py move",
        )
        for line, raw in broken
    ]
    if not marks:
        problems.append(
            Problem(
                where,
                JOURNAL_TRANSITION,
                f"статус {doc.status}, а отметки перехода в журнале нет — статус "
                "меняют только python tools/prd.py move, с записью роли",
            )
        )
        return problems
    previous: Mark | None = None
    for mark in marks:
        head = f"{mark.source} → {mark.target}"
        if previous is None and _status_of(mark.source) != IDEA:
            problems.append(
                Problem(
                    f"{where}:{mark.line}",
                    JOURNAL_TRANSITION,
                    f"{head} — первая отметка не из {IDEA}: PRD заводится в {IDEA}",
                )
            )
        if previous is not None and mark.source != previous.target:
            problems.append(
                Problem(
                    f"{where}:{mark.line}",
                    JOURNAL_TRANSITION,
                    f"{head} — переход не из {previous.target}, куда вела предыдущая "
                    "отметка: смена статуса между ними без записи",
                )
            )
        start = previous.entry + 1 if previous is not None else 0
        if not any(e.role == mark.role for e in entries[start : mark.entry + 1]):
            problems.append(
                Problem(
                    f"{where}:{mark.line}",
                    JOURNAL_TRANSITION,
                    f"{head} — нет записи роли {mark.role} после предыдущего перехода",
                )
            )
        previous = mark
    if previous is not None and _status_of(previous.target) != doc.status:
        problems.append(
            Problem(
                where,
                JOURNAL_TRANSITION,
                f"статус {doc.status}, а последняя отметка перехода ведёт в "
                f"{previous.target}: смена статуса без записи",
            )
        )
    return problems
