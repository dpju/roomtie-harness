"""Реестр решений и вопросов владельцу: записи `Q-NNN` (H-108).

Задача H-108, решение владельца 3.12.2026 (Roomtie Harness 2.0, п. 2;
`docs/harness2/architecture.md`, «Реестр решений и вопросов»). Эпизоды:
допущения исполнителей на вопросах владельца, которые он потом переиначил, и
это стало задачами переделки — T-066/T-067 → T-079 (ответ через 14 дней,
«добавлено девять тестов, три переписаны»), T-073 → T-082/T-083/T-085/T-090,
T-068 → T-078, T-059 → T-062/T-063; решения по шлюзу G-2 ждали 14 дней.
Вопрос жил абзацем «Открытые решения владельца» записи хендоффа, допущение —
строкой отчёта: не ищется, не стареет на глазах, не связан с карточкой,
которая его реализовала.

## Запись

Файл `<registry.dir>/Q-NNN-slug.md` — по файлу на запись: общий файл
параллельные ветки дописывали бы в конец, и каждое слияние двух веток с новыми
записями было бы конфликтом. Каталог — настройка `[registry] dir` в
`.harness/config.toml` (`tools/harness_config.py`, H-104); у Roomtie —
`docs/decisions/`. Прочие файлы каталога, кроме `README.md`, — ошибка.

```markdown
# Q-012. Ось времени диаграммы Ганта

**Вид:** вопрос
**Статус:** открыт
**Задан:** 2026-12-03, H-110 (сессия 0b6371a7, агент harness)
**Блокирует:** H-119
**Умолчание:** нет — ждём
**Источник:** docs/harness2/architecture.md, «Роадмап продукта: Гант»
**Ответ владельца:** нет
**Реализация:** нет

## Суть

Вопрос одним абзацем, варианты с ценой каждого.
```

Поля (`FIELDS` — единственный перечень, правило Н16; новая запись строится
по нему же):

* **Вид** — `вопрос` (агент спрашивает), `допущение` (исполнитель сам решил
  вопрос из зоны владельца, чтобы не стоять; владелец может оспорить),
  `решение` (владелец решил без заданного вопроса — запись ради связи с
  реализацией);
* **Статус** — `открыт`; `отвечен (ГГГГ-ММ-ДД)`; `снят — причина (ГГГГ-ММ-ДД)`
  (у снятых до H-157 — без даты);
  `принято умолчание (ГГГГ-ММ-ДД)`;
* **Задан** — дата, задача, в скобках сессия и, у субагента, агент: адрес,
  куда доставить ответ (H-123). Начинается датой — от неё считается возраст;
* **Блокирует** — номера карточек `T-XXX`/`H-NNN` или `ничего`;
* **Умолчание** — что агент делает без ответа (`нет — ждём`); у допущения —
  что исполнитель принял;
* **Источник** — откуда вопрос: документ, отчёт, находка;
* **Ответ владельца** — `нет` или дословно, в кавычках, с датой в скобках;
* **Реализация** — `нет` (не назначена), номера `T-XXX`/`H-NNN` или
  `не требуется — причина`;
* раздел `## Суть` — вопрос и варианты с ценой;
* раздел `## Варианты` — необязательный (H-141): варианты ответа на вопрос,
  по строке на вариант, формат один — `- А. Формулировка — цена: что стоит`
  (`OPTION_RE`): ключ — заглавная буква или номер до двух цифр, уникальный;
  вариантов не меньше двух. Доска рисует по кнопке на вариант, и ответ кнопкой
  — текст варианта «А. Формулировка». Записи без раздела верны: на доске у них
  умолчание и поле своего ответа. Разметка вариантов по прозе «Сути» не
  угадывается — в Q-496 «1) … 2) …» два независимых предложения, а не выбор.

Связь «решение → реализация» — в обе стороны: поле «Реализация» записи и номер
`Q-NNN` в поле «Источник» карточки; `show` сводит обе и говорит, сдана ли
реализация — по коммиту реализации (`[git] implementation_commit` настроек,
у Roomtie `tools/check_handoff.py:COMMIT_TASK_RE`, `feat/fix/harness(…)`).

## Команды

    python tools/decisions.py add --kind вопрос|допущение|решение
        [--blocks …] [--default …] --source … [--task …] [--session …]
        [--agent …] [--words …] [--slug …] [--date ГГГГ-ММ-ДД]
        [--option "А. Формулировка — цена: …"]… "суть"
    python tools/decisions.py answer Q-NNN --words "дословно" [--date …]
                                             # и ответ — в ящик спросившего (H-123)
    python tools/decisions.py implement Q-NNN T-XXX|H-NNN
    python tools/decisions.py implement Q-NNN --not-needed "причина"
    python tools/decisions.py withdraw Q-NNN… --reason "причина" [--date …]
    python tools/decisions.py withdraw --all-open --reason "причина" [--date …]
    python tools/decisions.py topics --reason "причина"   # снятые вопросы о продукте
    python tools/decisions.py default Q-NNN [--date …]
    python tools/decisions.py proposal H-NNN accept|reject|own [--words …] [--date …]
    python tools/decisions.py list [--open] [--kind …]
    python tools/decisions.py search СЛОВО…
    python tools/decisions.py show Q-NNN
    python tools/decisions.py check          # шаг `verify` «реестр решений в порядке»

Ответ с доски (H-141, `tools/board_server.py`, путь `/api/decide`) — функция
`decide`: вариант, свой ответ или умолчание у вопроса, «подтвердить» или
«оспорить» у допущения. Она пишет только через `answer`/`accept_default` и
кладёт сообщение в ящик спросившего; закрытую запись не трогает.

Ответ на карточку-предложение с доски (H-144, путь `/api/proposal`; без
сервера — команда `proposal`) — функция `answer_proposal`: «принять»,
«отклонить» или свой ответ. Ответ — запись вида «решение» со связью в обе
стороны (поле «Реализация» записи, номер записи в «Источнике» карточки), а
статус карточки: «принять» → «готово», если реализация уже в основной ветке
(тот же признак, что пометка «сдано» доски, `roadmap_model.finished_marks`), иначе
«в очереди» (решение владельца 7.12.2026); «отклонить» → «закрыта решением
владельца — ответ», свой ответ статус не меняет. Карточку не в статусе
«предложение» она не трогает, как и реестр.

`add` бронирует номер `python tools/board.py reserve Q` (атомарная бронь и
проверка занятости по веткам и worktree, H-066) и печатает его. Решение
владельца (`--kind решение`) пишется сразу отвеченным: `--words` обязательны.
Допущение без `--default` — ошибка: допущение без того, что принято, никому
не видно. `--date` — день вместо сегодняшнего: им переносятся накопленные
решения задним числом (H-113).

Команды правки меняют только свою строку поля: ручные правки других строк
записи сохраняются; запись атомарна (`_write.replace_text_lf`).

`withdraw` (H-157) снимает только открытые записи: статус «снят — причина
(дата)», прочие поля как были. Номер закрытой записи пропускается с
пометкой, неизвестный — ошибка до первой правки; повторный прогон ничего не
меняет. `--all-open` — все открытые разом: так реестр снят при переезде на
Харнесс 3.0 (ADR-0059, Р7). `topics` — кандидаты в перечень живых тем
продукта из снятых этой причиной: вид «вопрос», задача не харнесса (`H-NNN`);
отбор «продукт или техника» среди них — человеком
(`docs/harness3/q-topics.md`).

`check` — ошибка или ничего (H-070): у записи все поля и известные значения,
номера в «Блокирует» и «Реализация» — существующие карточки, «отвечен» без
«Ответа владельца» — ошибка, ответ при статусе «открыт» — тоже.

`list --open` и `python tasks.py state` (раздел «Открытые вопросы владельцу»)
показывают возраст в днях; открытая запись старше `[registry] stale_days`
(7 дней, решение владельца 3.12.2026, Р6) помечается. `state` печатает итог и не
больше `[registry] state_limit` записей, полный перечень — `list --open` (H-131).

Только stdlib.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

import agent_mailbox  # noqa: E402
import board  # noqa: E402
import check_harness_sources  # noqa: E402
import harness_config  # noqa: E402
import roadmap_model  # noqa: E402
from _write import replace_text_lf  # noqa: E402

STEP_TITLE = "реестр решений в порядке"
"""Имя шага в `tasks.HARNESS`; тест сверяет, что шаг подключён."""

KIND_QUESTION = "вопрос"
KIND_ASSUMPTION = "допущение"
KIND_DECISION = "решение"
KINDS: tuple[str, ...] = (KIND_QUESTION, KIND_ASSUMPTION, KIND_DECISION)

F_KIND = "Вид"
F_STATUS = "Статус"
F_ASKED = "Задан"
F_BLOCKS = "Блокирует"
F_DEFAULT = "Умолчание"
F_SOURCE = "Источник"
F_ANSWER = "Ответ владельца"
F_IMPLEMENTATION = "Реализация"
FIELDS: tuple[str, ...] = (
    F_KIND,
    F_STATUS,
    F_ASKED,
    F_BLOCKS,
    F_DEFAULT,
    F_SOURCE,
    F_ANSWER,
    F_IMPLEMENTATION,
)
"""Поля записи в порядке файла — единственный перечень (Н16): по нему строится
новая запись и проверяется существующая."""

ESSENCE = "Суть"
"""Раздел `## Суть` — вопрос и варианты с ценой."""

OPTIONS = "Варианты"
"""Необязательный раздел `## Варианты` — варианты ответа кнопками (H-141)."""

OPTION_RE = re.compile(
    r"^(?P<key>[А-ЯЁA-Z]|\d{1,2})\.\s+(?P<text>\S.*?)\s+—\s+цена:\s+(?P<cost>\S.*?)\s*$"
)
"""Вариант: «А. Формулировка — цена: что стоит». В файле — пунктом списка «- …»,
во флаге `--option` — без «- »."""
OPTION_FORM = "«- А. Формулировка — цена: что стоит»"
MIN_OPTIONS = 2
"""Один вариант — не выбор: вопрос «да или нет» — два варианта."""

STATUS_OPEN = "открыт"
STATUS_ANSWERED = "отвечен"
STATUS_WITHDRAWN = "снят"
STATUS_DEFAULTED = "принято умолчание"
NONE_BLOCKS = "ничего"
NONE_YET = "нет"
"""«Ответа нет» и «реализация не назначена» — одно слово, как в хендоффе."""
NO_DEFAULT = "нет — ждём"
NOT_NEEDED = "не требуется"
README = "README.md"

STATUS_RES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (STATUS_OPEN, re.compile(r"^открыт$")),
    (STATUS_ANSWERED, re.compile(r"^отвечен \((\d{4}-\d{2}-\d{2})\)$")),
    (STATUS_WITHDRAWN, re.compile(r"^снят — \S.*$")),
    (STATUS_DEFAULTED, re.compile(r"^принято умолчание \((\d{4}-\d{2}-\d{2})\)$")),
)
"""Известные статусы: слово и полная форма строки."""

NUMBER_RE = re.compile(r"^Q-\d{3}$")
FILE_RE = re.compile(r"^(Q-\d{3})-[a-z0-9]+(?:-[a-z0-9]+)*\.md$")
TITLE_RE = re.compile(r"^#\s+(Q-\d{3})\.\s+(\S.*?)\s*$")
FIELD_RE = re.compile(r"^\*\*(?P<name>[^*]+?):\*\*\s*(?P<value>.*?)\s*$")
HEADING_RE = re.compile(r"^#{1,6}\s")
CARD_ID_RE = re.compile(r"\b([TH]-\d{3})\b")
CARD_FILE_RE = re.compile(r"^([TH]-\d{3})-.*\.md$")
DATE_PREFIX_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\b")
SENTENCE_END_RE = re.compile(r"(?<=[.?!…])\s")
TITLE_LIMIT = 90
SLUG_WORDS = 6
SLUG_LIMIT = 48

_TRANSLIT: dict[str, str] = {
    "а": "a",
    "б": "b",
    "в": "v",
    "г": "g",
    "д": "d",
    "е": "e",
    "ё": "e",
    "ж": "zh",
    "з": "z",
    "и": "i",
    "й": "i",
    "к": "k",
    "л": "l",
    "м": "m",
    "н": "n",
    "о": "o",
    "п": "p",
    "р": "r",
    "с": "s",
    "т": "t",
    "у": "u",
    "ф": "f",
    "х": "kh",
    "ц": "ts",
    "ч": "ch",
    "ш": "sh",
    "щ": "shch",
    "ъ": "",
    "ы": "y",
    "ь": "",
    "э": "e",
    "ю": "yu",
    "я": "ya",
}
"""Транслитерация для имени файла: имя латиницей, как у карточек `tasks/`."""


class RegistryError(Exception):
    """Команда реестра не исполнима: нет записи, неверный аргумент, сломанный файл."""


@dataclass(frozen=True)
class Problem:
    where: str
    message: str

    def render(self) -> str:
        return f"{self.where}: {self.message}"


@dataclass(frozen=True)
class Record:
    """Запись реестра, прочитанная из файла."""

    number: str
    path: Path
    title: str
    fields: dict[str, str]
    essence: str
    text: str
    options_text: str | None = None
    """Тело раздела `## Варианты` как в файле; None — раздела нет."""

    @property
    def kind(self) -> str:
        return self.fields.get(F_KIND, "")

    @property
    def status(self) -> str:
        return self.fields.get(F_STATUS, "")

    @property
    def is_open(self) -> bool:
        return self.status == STATUS_OPEN

    def asked_on(self) -> date | None:
        match = DATE_PREFIX_RE.match(self.fields.get(F_ASKED, ""))
        if match is None:
            return None
        try:
            return date.fromisoformat(match.group(1))
        except ValueError:
            return None

    def first_phrase(self) -> str:
        return first_phrase(self.essence) or self.title


# --- разбор ---------------------------------------------------------------------------


def first_phrase(text: str) -> str:
    """Первая фраза сути одной строкой, не длиннее `TITLE_LIMIT`."""
    flat = " ".join(text.split())
    phrase = SENTENCE_END_RE.split(flat, maxsplit=1)[0] if flat else ""
    if len(phrase) > TITLE_LIMIT:
        phrase = phrase[: TITLE_LIMIT - 1].rstrip() + "…"
    return phrase


def field_spans(lines: list[str]) -> dict[str, tuple[int, int]]:
    """Поле → полуинтервал строк `[начало, конец)`: строка `**Поле:**` и её
    продолжение до пустой строки, следующего поля или заголовка. Первое
    вхождение поля — его место; повтор ловит `check`."""
    spans: dict[str, tuple[int, int]] = {}
    index = 0
    while index < len(lines):
        match = FIELD_RE.match(lines[index].strip())
        if match is None:
            index += 1
            continue
        end = index + 1
        while end < len(lines):
            stripped = lines[end].strip()
            if not stripped or FIELD_RE.match(stripped) or HEADING_RE.match(stripped):
                break
            end += 1
        spans.setdefault(match.group("name").strip(), (index, end))
        index = end
    return spans


def _field_value(lines: list[str], span: tuple[int, int]) -> str:
    start, end = span
    match = FIELD_RE.match(lines[start].strip())
    head = match.group("value") if match else ""
    return " ".join([head, *(line.strip() for line in lines[start + 1 : end])]).strip()


def _section(lines: list[str], name: str) -> str | None:
    """Тело раздела `## name` до следующего заголовка второго уровня."""
    body: list[str] | None = None
    for line in lines:
        if line.startswith("## "):
            if body is not None:
                break
            if line[3:].strip() == name:
                body = []
            continue
        if body is not None:
            body.append(line)
    return None if body is None else "\n".join(body).strip()


def parse(path: Path) -> Record:
    """Запись из файла; номер — из имени, если заголовок его не называет."""
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    title_match = next((TITLE_RE.match(line) for line in lines if TITLE_RE.match(line)), None)
    name_match = FILE_RE.match(path.name)
    number = (
        title_match.group(1)
        if title_match
        else (name_match.group(1) if name_match else path.stem[:5])
    )
    spans = field_spans(lines)
    fields = {name: _field_value(lines, span) for name, span in spans.items()}
    return Record(
        number=number,
        path=path,
        title=title_match.group(2) if title_match else "",
        fields=fields,
        essence=_section(lines, ESSENCE) or "",
        text=text,
        options_text=_section(lines, OPTIONS),
    )


@dataclass(frozen=True)
class Option:
    """Вариант ответа раздела `## Варианты`."""

    key: str
    text: str
    cost: str

    @property
    def label(self) -> str:
        """Текст варианта для ответа владельца: буква и формулировка."""
        return f"{self.key}. {self.text}"

    def line(self) -> str:
        return f"- {self.key}. {self.text} — цена: {self.cost}"


def parse_option(text: str) -> Option:
    """Вариант из строки «А. Формулировка — цена: …» (флаг `--option`)."""
    match = OPTION_RE.match(_one_line(text))
    if match is None:
        raise RegistryError(f"вариант {text!r} не по форме {OPTION_FORM} (без «- »)")
    return Option(match.group("key"), match.group("text"), match.group("cost"))


def record_options(record: Record) -> tuple[list[Option], list[str]]:
    """Варианты записи и ошибки формата раздела; раздела нет — `([], [])`."""
    if record.options_text is None:
        return [], []
    options: list[Option] = []
    errors: list[str] = []
    for line in record.options_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        match = OPTION_RE.match(stripped[2:]) if stripped.startswith("- ") else None
        if match is None:
            errors.append(f"раздел «## {OPTIONS}»: строка {stripped!r} — ожидается {OPTION_FORM}")
            continue
        option = Option(match.group("key"), match.group("text"), match.group("cost"))
        if any(known.key == option.key for known in options):
            errors.append(f"раздел «## {OPTIONS}»: ключ «{option.key}» повторён")
            continue
        options.append(option)
    if not errors and len(options) < MIN_OPTIONS:
        errors.append(
            f"раздел «## {OPTIONS}»: вариантов {len(options)} — нужно не меньше {MIN_OPTIONS}"
        )
    return options, errors


# --- дерево ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Registry:
    """Реестр дерева `root`: каталог записей и каталог карточек — из настроек."""

    root: Path
    config: harness_config.HarnessConfig

    @classmethod
    def open(cls, root: Path) -> Registry:
        return cls(root=root, config=harness_config.load(root))

    @property
    def directory(self) -> Path:
        return self.config.resolve(self.config.registry.dir)

    @property
    def relative_dir(self) -> str:
        return self.config.registry.dir

    @property
    def stale_days(self) -> int:
        return self.config.registry.stale_days

    def files(self) -> list[Path]:
        if not self.directory.is_dir():
            return []
        return sorted(path for path in self.directory.iterdir() if path.is_file())

    def records(self) -> list[Record]:
        return [parse(path) for path in self.files() if FILE_RE.match(path.name)]

    def numbers(self) -> set[str]:
        return {match.group(1) for path in self.files() if (match := FILE_RE.match(path.name))}

    def find(self, number: str) -> Record:
        wanted = number.strip().upper()
        if NUMBER_RE.match(wanted) is None:
            raise RegistryError(f"номер {number!r} не вида Q-NNN")
        found = [record for record in self.records() if record.number == wanted]
        if not found:
            raise RegistryError(f"записи {wanted} нет в {self.relative_dir}/")
        return found[0]

    def card_paths(self) -> dict[str, Path]:
        """Карточки `T-XXX`/`H-NNN` каталога задач: номер → файл."""
        tasks = self.config.resolve(self.config.docs.tasks)
        found: dict[str, Path] = {}
        if tasks.is_dir():
            for path in sorted(tasks.glob("*.md")):
                match = CARD_FILE_RE.match(path.name)
                if match:
                    found.setdefault(match.group(1), path)
        return found

    def where(self, record: Record) -> str:
        return f"{self.relative_dir}/{record.path.name}"


# --- запись и правка ------------------------------------------------------------------


def slugify(text: str) -> str:
    """Имя файла латиницей из первых слов сути."""
    letters = "".join(_TRANSLIT.get(char, char) for char in text.lower())
    words = re.findall(r"[a-z0-9]+", letters)
    slug = "-".join(words[:SLUG_WORDS])[:SLUG_LIMIT].strip("-")
    return slug or "zapis"


def _one_line(value: str) -> str:
    return " ".join(value.split())


def _asked(day: date, task: str | None, session: str | None, agent: str | None) -> str:
    parts = [day.isoformat()]
    if task:
        parts.append(task.strip())
    extra = [f"сессия {session.strip()}"] if session else []
    if agent:
        extra.append(f"агент {agent.strip()}")
    text = ", ".join(parts)
    return f"{text} ({', '.join(extra)})" if extra else text


def render_new(
    number: str,
    title: str,
    values: dict[str, str],
    essence: str,
    options: Sequence[Option] = (),
) -> str:
    """Текст новой записи: поля по `FIELDS`, затем `## Суть` и, если есть, `## Варианты`."""
    if set(values) != set(FIELDS):
        raise RegistryError(f"поля новой записи {sorted(values)} не совпадают с {FIELDS}")
    lines = [f"# {number}. {title}", ""]
    lines.extend(f"**{name}:** {_one_line(values[name])}" for name in FIELDS)
    lines.extend(["", f"## {ESSENCE}", "", essence.strip(), ""])
    if options:
        lines.extend([f"## {OPTIONS}", "", *(option.line() for option in options), ""])
    return "\n".join(lines)


def _parse_options(texts: Sequence[str], kind: str) -> list[Option]:
    if not texts:
        return []
    if kind != KIND_QUESTION:
        raise RegistryError(f"--option — только у вопроса: у вида «{kind}» выбирать не из чего")
    options = [parse_option(text) for text in texts]
    keys = [option.key for option in options]
    if len(set(keys)) != len(keys):
        raise RegistryError(f"--option: ключи вариантов повторяются ({', '.join(keys)})")
    if len(options) < MIN_OPTIONS:
        raise RegistryError(f"--option: вариант один — нужно не меньше {MIN_OPTIONS}")
    return options


def _card_numbers(text: str) -> list[str]:
    return CARD_ID_RE.findall(text)


def _require_cards(registry: Registry, text: str, what: str) -> None:
    known = registry.card_paths()
    missing = [number for number in _card_numbers(text) if number not in known]
    if missing:
        raise RegistryError(
            f"{what}: нет карточек {', '.join(missing)} в {registry.config.docs.tasks}/"
        )


def add(
    root: Path,
    kind: str,
    essence: str,
    *,
    source: str,
    blocks: str = NONE_BLOCKS,
    default: str | None = None,
    task: str | None = None,
    session: str | None = None,
    agent: str | None = None,
    words: str | None = None,
    slug: str | None = None,
    today: date | None = None,
    options: Sequence[str] = (),
) -> Path:
    """Новая запись с забронированным номером; путь созданного файла."""
    registry = Registry.open(root)
    day = today or date.today()
    if kind not in KINDS:
        raise RegistryError(f"вид {kind!r} неизвестен: {', '.join(KINDS)}")
    if not essence.strip():
        raise RegistryError("суть пуста: запись без вопроса никому не нужна")
    if not source.strip():
        raise RegistryError("источник пуст: откуда вопрос — обязательно")
    if kind == KIND_ASSUMPTION and not (default and default.strip()):
        raise RegistryError(
            "допущение без --default: что исполнитель принял — и есть содержание допущения"
        )
    if kind == KIND_DECISION and not (words and words.strip()):
        raise RegistryError("решение владельца без --words: запись хранит его слова дословно")
    if kind != KIND_DECISION and words:
        raise RegistryError("--words при добавлении — только у решения; ответ — командой answer")
    parsed_options = _parse_options(options, kind)
    blocks_text = _one_line(blocks) or NONE_BLOCKS
    _require_cards(registry, "" if blocks_text == NONE_BLOCKS else blocks_text, "Блокирует")
    values = {
        F_KIND: kind,
        F_STATUS: (
            f"{STATUS_ANSWERED} ({day.isoformat()})" if kind == KIND_DECISION else STATUS_OPEN
        ),
        F_ASKED: _asked(day, task, session, agent),
        F_BLOCKS: blocks_text,
        F_DEFAULT: _one_line(default or "") or NO_DEFAULT,
        F_SOURCE: _one_line(source),
        F_ANSWER: _quoted(words, day) if kind == KIND_DECISION and words else NONE_YET,
        F_IMPLEMENTATION: NONE_YET,
    }
    title = first_phrase(essence)
    desk = board.Board(base=registry.config.resolve(registry.config.board.dir), root=root)
    number = desk.reserve("Q", session_id=session or "decisions")
    name = f"{number}-{slugify(slug or title)}.md"
    path = registry.directory / name
    replace_text_lf(path, render_new(number, title, values, essence, parsed_options))
    return path


def _quoted(words: str, day: date) -> str:
    return f"«{_one_line(words)}» ({day.isoformat()})"


def _set_field(record: Record, name: str, value: str) -> None:
    """Заменить строку поля (с её продолжением) одной строкой; прочее — как было."""
    lines = record.text.splitlines()
    span = field_spans(lines).get(name)
    if span is None:
        raise RegistryError(f"{record.path.name}: нет поля «{name}» — запись правили руками?")
    start, end = span
    lines[start:end] = [f"**{name}:** {_one_line(value)}"]
    replace_text_lf(record.path, "\n".join(lines) + "\n")


def _reread(record: Record) -> Record:
    return parse(record.path)


def answer(root: Path, number: str, words: str, today: date | None = None) -> Record:
    """Ответ владельца дословно; статус «отвечен (дата)»."""
    if not words.strip():
        raise RegistryError("ответ пуст: --words — слова владельца дословно")
    record = Registry.open(root).find(number)
    if record.status.startswith((STATUS_ANSWERED, STATUS_WITHDRAWN)):
        raise RegistryError(
            f"{record.number} уже «{record.status}»: новый ответ — новой записью "
            f"(вид «решение»), прежний ответ остаётся как был"
        )
    day = today or date.today()
    _set_field(record, F_ANSWER, _quoted(words, day))
    _set_field(_reread(record), F_STATUS, f"{STATUS_ANSWERED} ({day.isoformat()})")
    return _reread(record)


ASKER_SESSION_RE = re.compile(r"сессия\s+([^,()\s]+)")
ASKER_AGENT_RE = re.compile(r"агент\s+([^,()\s]+)")
"""Адрес спросившего в поле «Задан» — как его пишет `_asked`: «(сессия S, агент A)»."""


def asker_address(record: Record) -> tuple[str | None, str | None]:
    """Сессия и агент спросившего из поля «Задан»; нет адреса — `(None, None)`."""
    asked = record.fields.get(F_ASKED, "")
    session = ASKER_SESSION_RE.search(asked)
    agent = ASKER_AGENT_RE.search(asked)
    return (session.group(1) if session else None, agent.group(1) if agent else None)


def answer_and_deliver(
    root: Path,
    number: str,
    words: str,
    today: date | None = None,
    *,
    projects_dir: Path | None = None,
) -> tuple[Record, list[str]]:
    """Ответ владельца в реестр и, если в «Задан» есть адрес, — в ящик спросившего (H-123).

    Сообщение — с `reply_to: Q-NNN`; доставляет его хук `mailbox_deliver.py`
    следующим вызовом инструмента спросившего. Строки — что стало с сообщением
    (`agent_mailbox.send`); адреса нет — пустой список. Запись реестра
    пишется первой: ответ владельца не теряется, даже если ящик не принял
    сообщение (`agent_mailbox.MailboxError` летит вызывающему)."""
    record = answer(root, number, words, today)
    text = f"Ответ владельца на {record.number} («{record.title}»): «{_one_line(words)}»."
    return record, _deliver(root, record, text, projects_dir)


def _deliver(root: Path, record: Record, text: str, projects_dir: Path | None) -> list[str]:
    """Сообщение спросившему с `reply_to: Q-NNN`; адреса в «Задан» нет — пусто."""
    session, agent = asker_address(record)
    if session is None:
        return []
    result = agent_mailbox.send(
        root,
        session,
        f"{text} Запись — {Registry.open(root).where(record)}",
        agent=agent,
        reply_to=record.number,
        projects_dir=projects_dir,
    )
    return result.lines


ACTION_OPTION = "option"
ACTION_OWN = "own"
ACTION_DEFAULT = "default"
ACTION_CONFIRM = "confirm"
ACTION_DISPUTE = "dispute"
ACTIONS: dict[str, tuple[str, ...]] = {
    KIND_QUESTION: (ACTION_OPTION, ACTION_OWN, ACTION_DEFAULT),
    KIND_ASSUMPTION: (ACTION_CONFIRM, ACTION_DISPUTE),
}
"""Ответ одним действием с доски (H-141): что можно сделать с открытой записью
какого вида. У решения действий нет — оно записано отвеченным."""

DISPUTED = "Оспорено"


def decide(
    root: Path,
    number: str,
    action: str,
    *,
    option: str | None = None,
    words: str | None = None,
    today: date | None = None,
    projects_dir: Path | None = None,
) -> tuple[Record, list[str]]:
    """Ответ владельца одним действием (H-141) — только через `answer` и
    `accept_default`; сообщение — в ящик спросившего (H-123).

    * `option` — ответ текстом варианта «А. Формулировка», `words` — уточнение
      к нему через « — »;
    * `own` — свой ответ `words` дословно;
    * `default` / `confirm` — статус «принято умолчание (дата)»: у вопроса —
      умолчание, у допущения — принятое исполнителем;
    * `dispute` — возражение `words` (обязательно) ответом владельца
      «Оспорено: …» и сообщение спросившему, что допущение оспорено.

    Запись не открыта — отказ до записи: файл не меняется. Строки — что стало
    с сообщением; `agent_mailbox.MailboxError` летит после записи реестра."""
    record = Registry.open(root).find(number)
    if not record.is_open:
        raise RegistryError(
            f"{record.number} уже «{record.status}»: ответ с доски — только открытой "
            f"записи; новый ответ — новой записью (вид «решение»)"
        )
    allowed = ACTIONS.get(record.kind, ())
    if action not in allowed:
        raise RegistryError(
            f"{record.number} — {record.kind or 'вид не указан'}: действие «{action}» "
            f"не из {', '.join(allowed) or 'никаких'}"
        )
    extra = _one_line(words or "")
    default = record.fields.get(F_DEFAULT, "")
    if action == ACTION_OPTION:
        options, errors = record_options(record)
        if errors:
            raise RegistryError(f"{record.number}: {errors[0]}")
        wanted = (option or "").strip()
        chosen = next((item for item in options if item.key == wanted), None)
        if chosen is None:
            known = ", ".join(item.key for item in options) or "их нет"
            raise RegistryError(f"{record.number}: варианта «{wanted}» нет (варианты: {known})")
        return answer_and_deliver(
            root,
            record.number,
            chosen.label + (f" — {extra}" if extra else ""),
            today,
            projects_dir=projects_dir,
        )
    if action == ACTION_OWN:
        if not extra:
            raise RegistryError("свой ответ пуст: слова владельца дословно")
        return answer_and_deliver(root, record.number, extra, today, projects_dir=projects_dir)
    if action == ACTION_DISPUTE:
        if not extra:
            raise RegistryError("оспорить без возражения нельзя: что не так с принятым")
        recorded = answer(root, record.number, f"{DISPUTED}: {extra}", today)
        text = (
            f"Владелец оспорил допущение {recorded.number} («{recorded.title}»): «{extra}». "
            f"Принятое «{default}» не действует — переделать по возражению."
        )
        return recorded, _deliver(root, recorded, text, projects_dir)
    recorded = accept_default(root, record.number, today)
    text = (
        f"Владелец подтвердил допущение {recorded.number} («{recorded.title}»): «{default}»."
        if action == ACTION_CONFIRM
        else f"Владелец принял умолчание по {recorded.number} («{recorded.title}»): «{default}»."
    )
    return recorded, _deliver(root, recorded, text, projects_dir)


def implement(
    root: Path, number: str, card: str | None = None, not_needed: str | None = None
) -> Record:
    """Связать запись с карточкой-реализацией или отметить, что она не нужна."""
    registry = Registry.open(root)
    record = registry.find(number)
    if (card is None) == (not_needed is None):
        raise RegistryError("нужно одно из двух: номер карточки или --not-needed с причиной")
    current = record.fields.get(F_IMPLEMENTATION, NONE_YET)
    if not_needed is not None:
        if not not_needed.strip():
            raise RegistryError("--not-needed без причины")
        value = f"{NOT_NEEDED} — {_one_line(not_needed)}"
    else:
        assert card is not None
        wanted = card.strip().upper()
        if CARD_ID_RE.fullmatch(wanted) is None:
            raise RegistryError(f"номер {card!r} не вида T-XXX или H-NNN")
        _require_cards(registry, wanted, "Реализация")
        numbers = _card_numbers(current) if not current.startswith(NOT_NEEDED) else []
        if wanted not in numbers:
            numbers.append(wanted)
        value = ", ".join(numbers)
    _set_field(record, F_IMPLEMENTATION, value)
    return _reread(record)


def withdrawn_status(reason: str, day: date) -> str:
    """Строка статуса снятой записи: причина одной строкой и день снятия."""
    return f"{STATUS_WITHDRAWN} — {_one_line(reason)} ({day.isoformat()})"


@dataclass(frozen=True)
class Withdrawal:
    """Итог снятия: снятые сейчас и пропущенные — уже не открытые."""

    withdrawn: list[Record]
    skipped: list[Record]


def withdraw_many(
    root: Path, numbers: Sequence[str] | None, reason: str, today: date | None = None
) -> Withdrawal:
    """Снять открытые записи с причиной (H-157); `numbers=None` — все открытые.

    Меняется только строка «Статус» и только у открытой записи: закрытая
    (отвечена, снята, принято умолчание) пропускается — повторный прогон ничего
    не меняет. Неизвестный номер — ошибка до первой правки, чтобы опечатка не
    оставила реестр снятым наполовину.
    """
    if not reason.strip():
        raise RegistryError("снять без причины нельзя: --reason")
    registry = Registry.open(root)
    if numbers is None:
        chosen = registry.records()
    else:
        if not numbers:
            raise RegistryError("нечего снимать: номера Q-NNN или --all-open")
        chosen = [registry.find(number) for number in dict.fromkeys(numbers)]
    status = withdrawn_status(reason, today or date.today())
    withdrawn: list[Record] = []
    skipped: list[Record] = []
    for record in chosen:
        if not record.is_open:
            if numbers is not None:
                skipped.append(record)
            continue
        _set_field(record, F_STATUS, status)
        withdrawn.append(_reread(record))
    return Withdrawal(withdrawn=withdrawn, skipped=skipped)


def withdraw(root: Path, number: str, reason: str, today: date | None = None) -> Record:
    """Снять одну открытую запись; закрытая — ошибка (H-157: только открытые)."""
    done = withdraw_many(root, [number], reason, today)
    if done.skipped:
        record = done.skipped[0]
        raise RegistryError(f"{record.number} не открыт («{record.status}»): снимать нечего")
    return done.withdrawn[0]


TASK_IN_ASKED_RE = re.compile(r"^\d{4}-\d{2}-\d{2},\s*([TH]-\d{3})\b")
"""Задача, в которой задан вопрос: первое после даты в поле «Задан»."""


def asked_task(record: Record) -> str | None:
    """Номер задачи из поля «Задан» или None, если задача не названа."""
    match = TASK_IN_ASKED_RE.match(record.fields.get(F_ASKED, ""))
    return match.group(1) if match else None


def topic_candidates(root: Path, reason: str) -> list[Record]:
    """Снятые причиной `reason` вопросы вне харнесса — кандидаты в темы продукта.

    Отбор машинный по двум полям: вид «вопрос» (допущение — уже принятое
    исполнителем, не тема) и задача не `H-NNN` (вопросы харнесса уходят тимлиду,
    ADR-0059 Р7). Среди кандидатов технические вопросы отсеивает человек:
    по полям их не отличить.
    """
    prefix = f"{STATUS_WITHDRAWN} — {_one_line(reason)}"
    found: list[Record] = []
    for record in Registry.open(root).records():
        if record.kind != KIND_QUESTION or not record.status.startswith(prefix):
            continue
        task = asked_task(record)
        if task is not None and task.startswith("H-"):
            continue
        found.append(record)
    return found


PROPOSAL_STATUS = "предложение"
PROPOSAL_ACCEPT = "accept"
PROPOSAL_REJECT = "reject"
PROPOSAL_OWN = "own"
PROPOSAL_ACTIONS = (PROPOSAL_ACCEPT, PROPOSAL_REJECT, PROPOSAL_OWN)
"""Ответ на карточку-предложение харнесса (H-144): ровно три действия."""
PROPOSAL_QUEUED = roadmap_model.ACCEPTED_QUEUED
PROPOSAL_DONE = roadmap_model.ACCEPTED_DONE
PROPOSAL_CLOSED = "закрыта решением владельца"
PROPOSAL_REJECTED_DEFAULT = "отклонено с доски"
PROPOSAL_CARD_RE = re.compile(r"^H-\d{3}$")
CARD_HEADING_RE = re.compile(r"^#\s+[TH]-\d{3}\.\s*(.+?)\s*$", re.MULTILINE)
CARD_STATUS_FIELD = "Статус"
CARD_SOURCE_FIELD = "Источник"


@dataclass(frozen=True)
class ProposalAnswer:
    """Что записал ответ на предложение: запись реестра, карточка, её статус."""

    record: Record
    card: str
    card_path: Path
    card_status: str


def answer_proposal(
    root: Path,
    card: str,
    action: str,
    words: str | None = None,
    today: date | None = None,
) -> ProposalAnswer:
    """Ответ владельца на карточку харнесса в статусе «предложение» (H-144).

    * `accept` — статус карточки «готово», если реализация уже в основной ветке
      (`roadmap_model.finished_marks` — признак пометки «сдано» доски), иначе
      «в очереди» (решение владельца 7.12.2026: сданное предложение ждало
      одобрения, в очереди его взял бы `/harness-drain` второй раз); `words` —
      уточнение, необязательно. git не прочитан — отказ: без признака статус
      не выбрать;
    * `reject` — статус «закрыта решением владельца — ответ (Q-NNN, дата)»;
      без `words` ответ — «отклонено с доски»;
    * `own` — свой ответ `words` (обязательно), статус не меняется.

    Ответ — запись реестра вида «решение» (слова владельца дословно), связь в
    обе стороны: «Реализация» записи — номер карточки (у отклонённой — «не
    требуется»), «Источник» карточки дописан строкой с номером записи и словом
    «решение владельца» — его ищет исполнитель и проверка источников H-072.

    Всё проверяется до записи: карточка не `H-NNN`, её нет, она не в статусе
    «предложение», действие не из трёх, пустой свой ответ — отказ, файлы не
    тронуты."""
    registry = Registry.open(root)
    number = card.strip().upper()
    if PROPOSAL_CARD_RE.fullmatch(number) is None:
        raise RegistryError(f"номер {card!r} не вида H-NNN: с доски отвечают на карточку харнесса")
    if action not in PROPOSAL_ACTIONS:
        raise RegistryError(f"действие «{action}» не из {', '.join(PROPOSAL_ACTIONS)}")
    path = registry.card_paths().get(number)
    if path is None:
        raise RegistryError(f"карточки {number} нет в {registry.config.docs.tasks}/")
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    spans = field_spans(lines)
    status_span = spans.get(CARD_STATUS_FIELD)
    source_span = spans.get(CARD_SOURCE_FIELD)
    if status_span is None or source_span is None:
        missing = CARD_STATUS_FIELD if status_span is None else CARD_SOURCE_FIELD
        raise RegistryError(f"{path.name}: нет поля «{missing}» — карточку правили руками?")
    status = _field_value(lines, status_span)
    if not status.startswith(PROPOSAL_STATUS):
        raise RegistryError(
            f"{number} — «{status}», не «{PROPOSAL_STATUS}»: с доски отвечают только на "
            f"предложение, карточка не тронута"
        )
    extra = _one_line(words or "")
    if action == PROPOSAL_OWN and not extra:
        raise RegistryError("свой ответ пуст: слова владельца дословно")
    mark: roadmap_model.GitMark | None = None
    if action == PROPOSAL_ACCEPT:
        marks, git_error = roadmap_model.finished_marks(root)
        if git_error is not None:
            raise RegistryError(
                f"не узнать, сдана ли {number} ({git_error}): «Принять» ставит сданной "
                f"«{PROPOSAL_DONE}», несданной — «{PROPOSAL_QUEUED}»; ответ не записан"
            )
        mark = marks.get(number)
    heading = CARD_HEADING_RE.search(text)
    title = heading.group(1) if heading else path.stem
    day = today or date.today()
    accepted = roadmap_model.accepted_status(mark)
    delivered_note = f"реализация уже в основной ветке ({mark.commit[:7]})" if mark else ""
    outcome = {
        PROPOSAL_ACCEPT: f"статус карточки — «{accepted}»"
        + (f": {delivered_note}" if delivered_note else ""),
        PROPOSAL_REJECT: f"статус карточки — «{PROPOSAL_CLOSED}»",
        PROPOSAL_OWN: "статус карточки не менялся",
    }[action]
    if action == PROPOSAL_ACCEPT:
        said = f"Принять предложение {number}" + (f": {extra}" if extra else "")
    elif action == PROPOSAL_REJECT:
        said = f"Отклонить предложение {number}: {extra or PROPOSAL_REJECTED_DEFAULT}"
    else:
        said = extra
    record_path = add(
        root,
        KIND_DECISION,
        f"Ответ владельца на предложение {number} «{title}» — с доски.",
        source=(
            f"карточка {number} в статусе «{PROPOSAL_STATUS}», ответ с доски (H-144); "
            f"итог — {outcome}"
        ),
        task=number,
        words=said,
        slug=f"{number.lower()} proposal answer",
        today=day,
    )
    record = parse(record_path)
    if action == PROPOSAL_REJECT:
        record = implement(root, record.number, not_needed=f"предложение {number} отклонено")
    else:
        record = implement(root, record.number, number)
    verdict = {
        PROPOSAL_ACCEPT: (
            f"принято, {delivered_note} — статус «{PROPOSAL_DONE}»" if mark else "принято в очередь"
        ),
        PROPOSAL_REJECT: "отклонено",
        PROPOSAL_OWN: "свой ответ, статус не менялся",
    }[action]
    new_status = status
    if action == PROPOSAL_ACCEPT:
        new_status = accepted
    elif action == PROPOSAL_REJECT:
        new_status = (
            f"{PROPOSAL_CLOSED} — {extra or PROPOSAL_REJECTED_DEFAULT} ({record.number}, "
            f"{day.isoformat()})"
        )
    note = f"Решение владельца с доски — {record.number} ({day.isoformat()}): {verdict}."
    # Правки — снизу вверх: нижняя не сдвигает номера строк верхней, в каком бы
    # порядке поля ни стояли в карточке.
    edits = [(source_span[1], source_span[1], [note])]
    if new_status != status:
        edits.append((*status_span, [f"**{CARD_STATUS_FIELD}:** {new_status}"]))
    for begin, finish, replacement in sorted(edits, key=lambda edit: edit[:2], reverse=True):
        lines[begin:finish] = replacement
    replace_text_lf(path, "\n".join(lines) + "\n")
    return ProposalAnswer(record=record, card=number, card_path=path, card_status=new_status)


def has_default(value: str) -> bool:
    """Есть ли умолчание: не пусто и не «нет» / «нет — ждём»."""
    return bool(value) and not (value == NONE_YET or value.startswith(f"{NONE_YET} —"))


def accept_default(root: Path, number: str, today: date | None = None) -> Record:
    """Статус «принято умолчание (дата)» — только у открытой записи с умолчанием."""
    record = Registry.open(root).find(number)
    if not record.is_open:
        raise RegistryError(f"{record.number} не открыт («{record.status}»): умолчание не к чему")
    default = record.fields.get(F_DEFAULT, NO_DEFAULT)
    if not has_default(default):
        raise RegistryError(f"{record.number}: умолчания нет («{record.fields.get(F_DEFAULT)}»)")
    day = today or date.today()
    _set_field(record, F_STATUS, f"{STATUS_DEFAULTED} ({day.isoformat()})")
    return _reread(record)


# --- чтение ---------------------------------------------------------------------------


def age_days(record: Record, today: date) -> int | None:
    asked = record.asked_on()
    return None if asked is None else (today - asked).days


def summary_line(record: Record, today: date, stale_days: int) -> str:
    """`Q-012 вопрос, 9 дн. — старше 7 дн.; блокирует H-119 — первая фраза`."""
    age = age_days(record, today)
    age_text = "возраст неизвестен" if age is None else f"{age} дн."
    stale = f" — СТАРШЕ {stale_days} дн." if age is not None and age > stale_days else ""
    status = "" if record.is_open else f", {record.status}"
    blocks = record.fields.get(F_BLOCKS, NONE_BLOCKS)
    blocking = "" if blocks == NONE_BLOCKS else f"; блокирует {blocks}"
    head = f"{record.number} {record.kind}{status}, {age_text}{stale}{blocking}"
    return f"{head} — {record.first_phrase()}"


def listing(
    root: Path, open_only: bool = False, kind: str | None = None, today: date | None = None
) -> list[str]:
    registry = Registry.open(root)
    day = today or date.today()
    return [
        summary_line(record, day, registry.stale_days)
        for record in registry.records()
        if (not open_only or record.is_open) and (kind is None or record.kind == kind)
    ]


ACTIVE_CARD_STATUSES = ("в очереди", "в работе")
"""Статусы карточки, которую открытый вопрос держит: такие записи `state`
печатает первыми (H-131)."""
CARD_STATUS_RE = re.compile(r"^\*\*Статус:\*\*\s*(.+?)\s*$", re.MULTILINE)
MORE_COMMAND = "`python tools/decisions.py list --open`"


def _active_cards(registry: Registry) -> set[str]:
    active: set[str] = set()
    for number, path in registry.card_paths().items():
        match = CARD_STATUS_RE.search(path.read_text(encoding="utf-8"))
        if match and match.group(1).startswith(ACTIVE_CARD_STATUSES):
            active.add(number)
    return active


def open_lines(root: Path, today: date | None = None, limit: int | None = None) -> list[str]:
    """Раздел «Открытые вопросы владельцу» `tasks.py state` (H-108, H-131).

    Строка итога (открыто, из них блокирующих карточку «в очереди»/«в работе»,
    свежих — не старше `stale_days`, перенесённых — с меткой `migrated_source` в
    «Источнике»), затем не больше `limit` записей (по умолчанию `[registry]
    state_limit`): блокирующие, старшие сначала; свежие, новые сначала; прочие,
    старшие сначала — и строка «ещё K», если записей больше. Полный перечень —
    `list --open`: 426 записей H-113 растянули сводку старта до 668 строк (F-207).
    Открытых нет — пустой список."""
    registry = Registry.open(root)
    settings = registry.config.registry
    day = today or date.today()
    records = [record for record in registry.records() if record.is_open]
    if not records:
        return []
    active = _active_cards(registry)
    marker = settings.migrated_source

    def blocking(record: Record) -> bool:
        return not active.isdisjoint(_card_numbers(record.fields.get(F_BLOCKS, "")))

    def fresh(record: Record) -> bool:
        age = age_days(record, day)
        return age is not None and age <= settings.stale_days

    def order(record: Record) -> tuple[int, int, str]:
        asked = (record.asked_on() or day).toordinal()
        if blocking(record):
            return (0, asked, record.number)
        return (1, -asked, record.number) if fresh(record) else (2, asked, record.number)

    records.sort(key=order)
    migrated = sum(1 for record in records if marker and marker in record.fields.get(F_SOURCE, ""))
    head = (
        f"открыто {len(records)}: блокируют карточку в очереди или в работе — "
        f"{sum(map(blocking, records))}, свежих (до {settings.stale_days} дн.) — "
        f"{sum(map(fresh, records))}, перенесённых задним числом — {migrated}"
    )
    shown = records[: settings.state_limit if limit is None else limit]
    lines = [head, *(summary_line(record, day, settings.stale_days) for record in shown)]
    if len(records) > len(shown):
        lines.append(f"ещё {len(records) - len(shown)} — {MORE_COMMAND}")
    return lines


def search(root: Path, words: Sequence[str]) -> list[Record]:
    """Записи, где есть все слова (без регистра) — в полях, заголовке или сути."""
    wanted = [word.casefold() for word in words if word.strip()]
    if not wanted:
        raise RegistryError("search без слов")
    return [
        record
        for record in Registry.open(root).records()
        if all(word in record.text.casefold() for word in wanted)
    ]


def back_references(registry: Registry, number: str) -> list[str]:
    """Карточки, чьё поле «Источник» называет номер записи."""
    pattern = re.compile(rf"\b{re.escape(number)}\b")
    found: list[str] = []
    for card, path in registry.card_paths().items():
        source = check_harness_sources.source_text(path.read_text(encoding="utf-8"))
        if source is not None and pattern.search(source):
            found.append(card)
    return found


def delivered(registry: Registry) -> dict[str, str] | None:
    """Номер карточки → последний коммит реализации (`sha заголовок`) в `HEAD`.
    None — git не ответил."""
    pattern = registry.config.implementation_commit_re()
    try:
        result = subprocess.run(
            ["git", "log", "--format=%h %s"],
            cwd=registry.root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    found: dict[str, str] = {}
    for line in result.stdout.splitlines():
        sha, _, subject = line.partition(" ")
        match = pattern.match(subject)
        if match is None:
            continue
        card = CARD_ID_RE.search(match.group(0))
        if card is not None:
            found.setdefault(card.group(1), f"{sha} {subject}")
    return found


def show(root: Path, number: str) -> str:
    """Запись целиком, обратные ссылки карточек и сдана ли реализация."""
    registry = Registry.open(root)
    record = registry.find(number)
    implementation = record.fields.get(F_IMPLEMENTATION, NONE_YET)
    named = _card_numbers(implementation) if not implementation.startswith(NOT_NEEDED) else []
    backs = back_references(registry, record.number)
    out = [record.text.rstrip(), "", "---", ""]
    out.append(
        f"карточки, чей «Источник» называет {record.number}: "
        + (", ".join(backs) if backs else "нет")
    )
    cards = list(dict.fromkeys([*named, *backs]))
    if not cards:
        out.append("реализация: не назначена")
        return "\n".join(out) + "\n"
    commits = delivered(registry)
    for card in cards:
        if commits is None:
            state = "неизвестно — git недоступен"
        elif card in commits:
            state = f"сдана — {commits[card]}"
        else:
            state = "не сдана — коммита реализации нет"
        out.append(f"реализация {card}: {state}")
    return "\n".join(out) + "\n"


# --- проверка -------------------------------------------------------------------------


def _status_word(status: str) -> str | None:
    for word, pattern in STATUS_RES:
        if pattern.match(status):
            return word
    return None


def _record_problems(registry: Registry, record: Record, cards: set[str]) -> list[Problem]:
    where = registry.where(record)
    problems: list[Problem] = []
    name_match = FILE_RE.match(record.path.name)
    if not record.title:
        problems.append(Problem(where, f"нет заголовка «# {record.number}. Суть кратко»"))
    elif name_match and name_match.group(1) != record.number:
        problems.append(
            Problem(where, f"заголовок называет {record.number}, имя файла — {name_match.group(1)}")
        )
    lines = record.text.splitlines()
    counts: dict[str, int] = {}
    for line in lines:
        match = FIELD_RE.match(line.strip())
        if match:
            counts[match.group("name").strip()] = counts.get(match.group("name").strip(), 0) + 1
    for name in FIELDS:
        value = record.fields.get(name)
        if value is None:
            problems.append(Problem(where, f"нет поля «{name}» (строка «**{name}:** …»)"))
        elif not value:
            problems.append(Problem(where, f"поле «{name}» пусто"))
        elif counts.get(name, 0) > 1:
            problems.append(Problem(where, f"поле «{name}» повторено {counts[name]} раза"))
    kind = record.fields.get(F_KIND)
    if kind and kind not in KINDS:
        problems.append(Problem(where, f"поле «{F_KIND}»: {kind!r} — не из {', '.join(KINDS)}"))
    status = record.fields.get(F_STATUS)
    word = _status_word(status) if status else None
    if status and word is None:
        problems.append(
            Problem(
                where,
                f"поле «{F_STATUS}»: {status!r} — ожидается «открыт», «отвечен (ГГГГ-ММ-ДД)», "
                f"«снят — причина» или «принято умолчание (ГГГГ-ММ-ДД)»",
            )
        )
    asked = record.fields.get(F_ASKED)
    if asked and record.asked_on() is None:
        problems.append(
            Problem(where, f"поле «{F_ASKED}»: {asked!r} не начинается датой ГГГГ-ММ-ДД")
        )
    answer_text = record.fields.get(F_ANSWER)
    if word == STATUS_ANSWERED and answer_text == NONE_YET:
        problems.append(
            Problem(where, f"статус «{status}», а «{F_ANSWER}» — «нет»: ответ пишется дословно")
        )
    if word == STATUS_OPEN and answer_text and answer_text != NONE_YET:
        problems.append(
            Problem(where, f"«{F_ANSWER}» заполнен, а статус «открыт» — `decisions.py answer`")
        )
    blocks = record.fields.get(F_BLOCKS)
    if blocks and blocks != NONE_BLOCKS and not _card_numbers(blocks):
        problems.append(
            Problem(where, f"поле «{F_BLOCKS}»: {blocks!r} — номера карточек или «ничего»")
        )
    implementation = record.fields.get(F_IMPLEMENTATION)
    if (
        implementation
        and implementation != NONE_YET
        and not implementation.startswith(f"{NOT_NEEDED} — ")
        and not _card_numbers(implementation)
    ):
        problems.append(
            Problem(
                where,
                f"поле «{F_IMPLEMENTATION}»: {implementation!r} — номера карточек, «нет» "
                f"или «{NOT_NEEDED} — причина»",
            )
        )
    for name in (F_BLOCKS, F_IMPLEMENTATION):
        value = record.fields.get(name) or ""
        if name == F_IMPLEMENTATION and value.startswith(NOT_NEEDED):
            continue
        missing = [number for number in _card_numbers(value) if number not in cards]
        if missing:
            problems.append(
                Problem(
                    where,
                    f"поле «{name}» называет {', '.join(missing)} — карточки нет в "
                    f"{registry.config.docs.tasks}/",
                )
            )
    if not record.essence:
        problems.append(Problem(where, f"раздел «## {ESSENCE}» пуст или отсутствует"))
    problems.extend(Problem(where, error) for error in record_options(record)[1])
    return problems


def check(root: Path = ROOT) -> list[Problem]:
    """Ошибки формата всех записей реестра; пустой список — реестр в порядке."""
    try:
        registry = Registry.open(root)
    except harness_config.ConfigError as error:
        return [Problem(harness_config.CONFIG_RELATIVE, str(error))]
    problems: list[Problem] = []
    cards = set(registry.card_paths())
    seen: dict[str, str] = {}
    for path in registry.files():
        relative = f"{registry.relative_dir}/{path.name}"
        if path.name == README:
            continue
        match = FILE_RE.match(path.name)
        if match is None:
            problems.append(
                Problem(
                    relative,
                    f"в каталоге реестра только записи Q-NNN-slug.md (латиница, дефисы) и {README}",
                )
            )
            continue
        if match.group(1) in seen:
            problems.append(
                Problem(relative, f"номер {match.group(1)} уже у {seen[match.group(1)]}")
            )
        seen.setdefault(match.group(1), path.name)
        problems.extend(_record_problems(registry, parse(path), cards))
    return problems


# --- CLI ------------------------------------------------------------------------------


def _day(text: str | None) -> date | None:
    if text is None:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError as error:
        raise RegistryError(f"--date {text!r} не ГГГГ-ММ-ДД") from error


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=ROOT, help="корень дерева")
    commands = parser.add_subparsers(dest="command", required=True)

    add_cmd = commands.add_parser("add", help="новая запись; печатает номер")
    add_cmd.add_argument("--kind", required=True, choices=KINDS)
    add_cmd.add_argument("--blocks", default=NONE_BLOCKS, help="номера карточек или «ничего»")
    add_cmd.add_argument("--default", dest="default_text", help="что делается без ответа")
    add_cmd.add_argument("--source", required=True, help="откуда вопрос")
    add_cmd.add_argument("--task", help="задача, в которой задан")
    add_cmd.add_argument("--session", help="сессия (адрес ответа, H-123)")
    add_cmd.add_argument("--agent", help="агент-субагент (адрес ответа, H-123)")
    add_cmd.add_argument("--words", help="слова владельца — только у вида «решение»")
    add_cmd.add_argument("--slug", help="имя файла вместо первых слов сути")
    add_cmd.add_argument("--date", help="день вместо сегодняшнего, ГГГГ-ММ-ДД")
    add_cmd.add_argument(
        "--option",
        action="append",
        default=[],
        dest="options",
        help="вариант ответа «А. Формулировка — цена: …»; повторяется (H-141)",
    )
    add_cmd.add_argument("essence", nargs="+", help="суть: вопрос и варианты с ценой")

    answer_cmd = commands.add_parser("answer", help="ответ владельца дословно")
    answer_cmd.add_argument("number")
    answer_cmd.add_argument("--words", required=True)
    answer_cmd.add_argument("--date")

    implement_cmd = commands.add_parser("implement", help="карточка-реализация")
    implement_cmd.add_argument("number")
    implement_cmd.add_argument("card", nargs="?")
    implement_cmd.add_argument("--not-needed", dest="not_needed")

    withdraw_cmd = commands.add_parser("withdraw", help="снять открытые с причиной")
    withdraw_cmd.add_argument("numbers", nargs="*", help="номера Q-NNN")
    withdraw_cmd.add_argument("--all-open", action="store_true", dest="all_open")
    withdraw_cmd.add_argument("--reason", required=True)
    withdraw_cmd.add_argument("--date")

    topics_cmd = commands.add_parser(
        "topics", help="снятые причиной вопросы вне харнесса — кандидаты в темы (H-157)"
    )
    topics_cmd.add_argument("--reason", required=True)

    default_cmd = commands.add_parser("default", help="принято умолчание")
    default_cmd.add_argument("number")
    default_cmd.add_argument("--date")

    proposal_cmd = commands.add_parser(
        "proposal", help="ответ на карточку-предложение харнесса (H-144)"
    )
    proposal_cmd.add_argument("card", help="H-NNN в статусе «предложение»")
    proposal_cmd.add_argument("action", choices=PROPOSAL_ACTIONS)
    proposal_cmd.add_argument("--words", default="", help="ответ дословно; у own — обязательно")
    proposal_cmd.add_argument("--date")

    list_cmd = commands.add_parser("list", help="записи с возрастом")
    list_cmd.add_argument("--open", action="store_true", dest="open_only")
    list_cmd.add_argument("--kind", choices=KINDS)

    search_cmd = commands.add_parser("search", help="все слова, любой статус")
    search_cmd.add_argument("words", nargs="+")

    show_cmd = commands.add_parser("show", help="запись, обратные ссылки, сдана ли реализация")
    show_cmd.add_argument("number")

    commands.add_parser("check", help="проверка формата (шаг verify)")
    return parser


def _run(args: argparse.Namespace) -> int:
    root: Path = args.root.resolve()
    if args.command == "check":
        problems = check(root)
        for problem in problems:
            print(problem.render())
        if problems:
            print(f"\n{STEP_TITLE}: ошибок {len(problems)}")
            return 1
        registry = Registry.open(root)
        records = registry.records()
        opened = sum(1 for record in records if record.is_open)
        print(f"{STEP_TITLE}: записей {len(records)}, открытых {opened}")
        return 0
    if args.command == "add":
        # H-207 п. 3: новые записи реестра не заводятся — вопросы владельцу идут
        # через PRD (`python tools/prd.py`); чтение, `check` и `list` работают.
        print(f"реестр решений: {ADD_RETIRED}")
        return 1
    if args.command == "answer":
        try:
            record, delivery = answer_and_deliver(root, args.number, args.words, _day(args.date))
        except agent_mailbox.MailboxError as error:
            print(f"{args.number}: ответ записан, в ящик спросившего не положен — {error}")
            return 1
        print(f"{record.number}: {record.status}")
        for line in delivery:
            print(f"ящик спросившего: {line}")
        return 0
    if args.command == "implement":
        record = implement(root, args.number, args.card, args.not_needed)
        print(f"{record.number}: реализация — {record.fields.get(F_IMPLEMENTATION)}")
        return 0
    if args.command == "withdraw":
        if args.all_open == bool(args.numbers):
            raise RegistryError("нужно одно из двух: номера Q-NNN или --all-open")
        numbers = None if args.all_open else args.numbers
        withdrawal = withdraw_many(root, numbers, args.reason, _day(args.date))
        for record in withdrawal.withdrawn:
            print(f"{record.number}: {record.status}")
        for record in withdrawal.skipped:
            print(f"{record.number}: не открыт («{record.status}») — пропущен")
        print(f"снято: {len(withdrawal.withdrawn)}, пропущено: {len(withdrawal.skipped)}")
        return 0
    if args.command == "topics":
        for record in topic_candidates(root, args.reason):
            print(f"{record.number} | {asked_task(record) or '—'} | {record.title}")
        return 0
    if args.command == "default":
        record = accept_default(root, args.number, _day(args.date))
        print(f"{record.number}: {record.status}")
        return 0
    if args.command == "proposal":
        done = answer_proposal(root, args.card, args.action, args.words, _day(args.date))
        print(f"{done.record.number}: {done.record.status}")
        print(f"{done.card}: статус — {done.card_status}")
        return 0
    if args.command == "list":
        lines = listing(root, args.open_only, args.kind)
        print("\n".join(lines) if lines else "записей нет")
        return 0
    if args.command == "search":
        found = search(root, args.words)
        registry = Registry.open(root)
        for record in found:
            print(f"{record.number} [{record.status}] {registry.where(record)} — {record.title}")
        if not found:
            print("не найдено")
        return 0
    if args.command == "show":
        sys.stdout.write(show(root, args.number))
        return 0
    raise RegistryError(f"команда {args.command!r} не предусмотрена")


ADD_RETIRED = (
    "новая запись с 17.12.2026 не заводится: вопросы владельцу идут через PRD "
    "(`prd/`, `python tools/prd.py`; решение владельца, H-174, H-207)"
)


def main(argv: Sequence[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = _parser().parse_args(argv)
    try:
        return _run(args)
    except (RegistryError, harness_config.ConfigError) as error:
        print(f"реестр решений: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
