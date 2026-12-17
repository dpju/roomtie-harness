"""Уроки с оценками: карточки-уроки, оценки в хендоффе и журналах PRD, производный статус.

Задача H-115 (веха M-Harness2, решение владельца 3.12.2026, п. 1 — механизм
уроков delamain). Эпизод: правила Н11–Н14 пришли из находок, но после записи
правила никто не проверял, помогает ли оно; правило брифа «замер ×3, вверх до
минуты» (F-094) жило в брифе координатора без подтверждения владельца и без
оценки следующих сессий.

Место урока в системе (`docs/harness2/architecture.md`, «Уроки с оценками»):
гипотеза без эпизода — журнал идей; урок, ловимый машиной, — обычная карточка
на проверку; урок-инструкция прозой — карточка `H-NNN` с разделом `## Урок`;
продвинутый урок — строка правила в `CLAUDE.md` или `docs/AGENT_PROTOCOL.md`.

Формат:

* **урок** — карточка каталога карточек (`[docs] tasks` настроек H-104) с
  разделом `## Урок` (признак урока модели карточек H-109,
  `roadmap_model.LESSON_SECTION`) и строками `**Когда:**`, `**Инструкция:**`,
  `**Доказательство:**`; строка продолжается до пустой строки или следующего
  поля. В доказательстве — эпизод: находка `F-NNN`, задача `T-XXX`, шлюз
  `G-…` (те же маркеры, что у источника карточки, `check_harness_sources`) или
  запись хендоффа `<ГГГГ-ММ-ДД>-<номер>`. Статус карточки — `урок — на оценке`,
  `урок — продвинут: <файл> <дата>` или `урок — снят: <причина> <дата>`;
* **оценка** — раздел `## Оценки уроков` записи хендоффа (`[docs] handoff`),
  строка `- H-NNN: <слово> — <доказательство>`, слово из `VERDICTS`; строка
  продолжается строками с отступом. Прочий текст раздела и слово «нет» не
  разбираются, но строка-пункт обязана разобраться;
* **оценка в журнале PRD** (H-170, харнесс 3.0: журнал PRD вместо хендоффа) —
  поле `**Оценки уроков:**` записи `journal.md` каталога `[prd] dir`
  (`tools/prd_model.py`): значение поля и каждая его строка продолжения — по
  оценке `H-NNN: <слово> — <доказательство>`, маркер пункта `- ` не обязателен
  (`prd.py journal` пишет строки значения без него). Строка, начатая номером
  `H-NNN` или маркером, обязана разобраться; «нет» и прочий текст — нет.
  Оценки журнала считаются наравне с архивом хендоффа; ключа `[prd] dir` нет —
  журналов нет.

Производный статус (руками не пишется): урок «продвинут» или «снят» по
карточке остаётся таким; иначе любое «навредило» — **к снятию**; «помогло» из
двух разных записей и ни одного «навредило» — **к продвижению**; прочее — **на
оценке**. «Без эффекта» и «не различить» не считаются. Разные сессии — разные
файлы записей: идентификатора сессии в записи нет, а запись одна на задачу
(H-021), так что две оценки одной записи — одна сессия. В журнале PRD сессия
роли пишет свою запись (`## ГГГГ-ММ-ДД — роль`), так что запись — это
`<журнал>:<строка заголовка>`: две записи одного журнала — две сессии.

Продвижение не автоматическое (решение владельца 3.12.2026, Р7): статус «к
продвижению» — повод агенту подготовить строку правила и ветку, статус
«продвинут» карточка получает после слияния владельцем.

Разбор карточек — примитивы модели карточек H-109 (`roadmap_model`: файлы
карточек, статус, признак урока; разделы — `check_handoff.section_lines`), а не
`roadmap_model.load`: урокам не нужны даты git, а полный `git log` в каждом
`verify` — лишние секунды.

    python tools/lessons.py [--root PATH] [--json]   # таблица уроков
    python tools/lessons.py [--root PATH] check      # шаг `verify` «уроки и оценки в порядке»

Проверка печатает ошибку или ничего (кроме итоговой строки): у урока все три
строки и эпизод в доказательстве, статус из перечня; у оценки — номер урока,
слово из перечня и доказательство. Нет настроек — код 2. Только stdlib.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import re
import sys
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
import harness_config  # noqa: E402
import prd_model  # noqa: E402
import roadmap_model  # noqa: E402

STEP_TITLE = "уроки и оценки в порядке"
"""Имя шага в `tasks.HARNESS`; тест сверяет, что шаг подключён."""

LESSON_SECTION = roadmap_model.LESSON_SECTION
VERDICT_SECTION = "Оценки уроков"
LESSON_FIELDS: tuple[str, ...] = ("Когда", "Инструкция", "Доказательство")
WHEN, INSTRUCTION, EVIDENCE = LESSON_FIELDS

HELPED, HARMED, NO_EFFECT, UNCLEAR = "помогло", "навредило", "без эффекта", "не различить"
VERDICTS: tuple[str, ...] = (HELPED, HARMED, NO_EFFECT, UNCLEAR)

ON_REVIEW = "на оценке"
TO_PROMOTE = "к продвижению"
TO_WITHDRAW = "к снятию"
PROMOTED = "продвинут"
WITHDRAWN = "снят"
ACTION = (TO_PROMOTE, TO_WITHDRAW)
PROMOTE_AFTER = 2
"""Сколько разных записей с «помогло» делают урок кандидатом в правило."""

STATUS_RE = re.compile(r"^урок\s+[—–-]\s+(на оценке|продвинут|снят)\s*(:\s*(.*))?$")
"""Статус карточки-урока: «урок — на оценке» | «урок — продвинут: <файл> <дата>»
| «урок — снят: <причина> <дата>»."""
STATUS_FORMS = (
    "«урок — на оценке», «урок — продвинут: <файл> <дата>», «урок — снят: <причина> <дата>»"
)

FIELD_RE = re.compile(r"^\*\*([^*]+):\*\*\s*(.*)$")
BULLET_RE = re.compile(r"^[-*]\s+(.*)$")
VERDICT_RE = re.compile(r"^(H-\d{3})\s*:\s*(.*)$")
JOURNAL_ITEM_RE = re.compile(r"^H-\d{3}\b")
"""Строка поля оценок журнала PRD, которая обязана разобраться: начата номером."""
NO_VERDICTS = ("нет", "нет.")
DASH_RE = re.compile(r"^[—–-]\s*(.*)$")
RECORD_REF_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}-[TH]-\d{3}\b")
EVIDENCE_MARKERS: tuple[re.Pattern[str], ...] = (
    *(p for p in check_harness_sources.EPISODE_MARKERS if "владельца" not in p.pattern),
    RECORD_REF_RE,
)
"""Эпизод в доказательстве урока: находка, задача, шлюз или запись хендоффа.
Решение владельца — источник карточки, но не доказательство урока: урок
опирается на случившееся, а не на поручение."""


@dataclass(frozen=True)
class Problem:
    """Нарушение формата: путь (со строкой, если есть) и что не так."""

    where: str
    message: str

    def render(self) -> str:
        return f"{self.where}: {self.message}"


@dataclass(frozen=True)
class Lesson:
    """Карточка-урок; поле `None` — строки нет или она пуста."""

    id: str
    card: str
    title: str
    status: str
    kind: str | None
    """«на оценке» | «продвинут» | «снят»; `None` — статус не из перечня."""
    when: str | None
    instruction: str | None
    evidence: str | None


@dataclass(frozen=True)
class Verdict:
    """Оценка урока в записи хендоффа."""

    lesson: str
    verdict: str
    evidence: str
    record: str
    line: int


@dataclass(frozen=True)
class LessonState:
    """Урок, его оценки по словам (пути записей, без повторов) и производный статус."""

    lesson: Lesson
    helped: tuple[str, ...]
    harmed: tuple[str, ...]
    no_effect: tuple[str, ...]
    unclear: tuple[str, ...]
    derived: str


@dataclass(frozen=True)
class Report:
    states: tuple[LessonState, ...]
    verdicts: tuple[Verdict, ...]
    problems: tuple[Problem, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "lessons": [
                {**dataclasses.asdict(state.lesson), **_counts(state), "derived": state.derived}
                for state in self.states
            ],
            "verdicts": [dataclasses.asdict(verdict) for verdict in self.verdicts],
            "problems": [problem.render() for problem in self.problems],
        }


def _counts(state: LessonState) -> dict[str, Any]:
    return {
        "helped": list(state.helped),
        "harmed": list(state.harmed),
        "no_effect": list(state.no_effect),
        "unclear": list(state.unclear),
    }


# --- разбор карточек -----------------------------------------------------------------


def _fields(lines: Iterable[str]) -> dict[str, str]:
    """Поля `**Имя:** текст` раздела; продолжение — до пустой строки или поля."""
    found: dict[str, str] = {}
    current: str | None = None
    for raw in lines:
        line = raw.strip()
        match = FIELD_RE.match(line)
        if match:
            current = match.group(1).strip()
            found[current] = match.group(2).strip()
        elif not line:
            current = None
        elif current is not None:
            found[current] = f"{found[current]} {line}".strip()
    return found


def _lesson(number: str, path: Path, relative: str) -> Lesson | None:
    text = path.read_text(encoding="utf-8")
    body = check_handoff.section_lines(text).get(LESSON_SECTION)
    if body is None:
        return None
    fields = _fields(line for _, line in body)
    status = roadmap_model._status(text) or ""
    status_match = STATUS_RE.match(status)
    kind = status_match.group(1) if status_match else None
    if kind in (PROMOTED, WITHDRAWN) and not (
        status_match and (status_match.group(3) or "").strip()
    ):
        kind = None  # «продвинут»/«снят» без файла или причины — статус не из перечня
    heading = board_page.TITLE_RE.search(text)
    return Lesson(
        id=number,
        card=relative,
        title=heading.group(1) if heading else path.stem,
        status=status,
        kind=kind,
        when=fields.get(WHEN) or None,
        instruction=fields.get(INSTRUCTION) or None,
        evidence=fields.get(EVIDENCE) or None,
    )


def _lesson_problems(lesson: Lesson) -> list[Problem]:
    problems: list[Problem] = []
    values = {WHEN: lesson.when, INSTRUCTION: lesson.instruction, EVIDENCE: lesson.evidence}
    for field, value in values.items():
        if value is None:
            problems.append(
                Problem(
                    lesson.card,
                    f"у урока нет строки «**{field}:**» или она пуста — урок без трёх "
                    "строк (когда, инструкция, доказательство) следующая сессия не исполнит",
                )
            )
    if lesson.evidence is not None and not any(
        marker.search(lesson.evidence) for marker in EVIDENCE_MARKERS
    ):
        problems.append(
            Problem(
                lesson.card,
                "в «Доказательстве» урока нет эпизода — находки F-NNN, задачи T-XXX, "
                "шлюза G-… или записи хендоффа <ГГГГ-ММ-ДД>-<номер>",
            )
        )
    if lesson.kind is None:
        problems.append(
            Problem(
                lesson.card,
                f"Статус карточки-урока «{lesson.status}» не из перечня: {STATUS_FORMS}",
            )
        )
    return problems


# --- разбор записей хендоффа ------------------------------------------------------------


def _verdict_lines(body: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """Пункты раздела оценок с продолжениями (строки с отступом) — склеенными."""
    items: list[tuple[int, str]] = []
    for number, raw in body:
        bullet = BULLET_RE.match(raw)
        if bullet:
            items.append((number, bullet.group(1).strip()))
        elif raw[:1].isspace() and raw.strip() and items:
            first, text = items[-1]
            items[-1] = (first, f"{text} {raw.strip()}")
    return items


def _parse_verdict(text: str) -> tuple[str, str, str] | str:
    """`(номер, слово, доказательство)` или текст ошибки."""
    match = VERDICT_RE.match(text)
    if match is None:
        return f"строка оценки не разобрана: «{text}» — форма «- H-NNN: <слово> — <доказательство>»"
    number, rest = match.group(1), match.group(2).strip()
    word = next((w for w in VERDICTS if rest == w or re.match(rf"{w}(?=\W|$)", rest)), None)
    if word is None:
        return f"оценка {number}: слово не из перечня ({', '.join(VERDICTS)}) — «{rest}»"
    tail = rest[len(word) :].strip()
    dash = DASH_RE.match(tail)
    evidence = (dash.group(1) if dash else tail).strip()
    if not evidence:
        return f"оценка {number}: «{word}» без доказательства — после тире эпизод сессии"
    return number, word, evidence


def journal_verdict_lines(text: str) -> list[tuple[int, int, str]]:
    """Оценки поля «Оценки уроков» записей журнала PRD.

    `(строка заголовка записи, строка оценки, текст)`; запись — сессия роли.
    Строка поля — как разбирает `prd_model.parse_journal`: значение и
    продолжения до пустой строки, следующего поля или заголовка."""
    items: list[tuple[int, int, str]] = []
    entry: int | None = None
    inside = False
    for number, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if stripped.startswith("## "):
            head = prd_model.JOURNAL_HEAD_RE.match(stripped)
            entry, inside = (number if head else None), False
            continue
        field = prd_model.FIELD_RE.match(stripped)
        if field is not None:
            inside = entry is not None and field.group("name").strip() == VERDICT_SECTION
            value = field.group("value").strip() if inside else ""
        elif not stripped:
            inside = False
            continue
        elif inside:
            value = stripped
        else:
            continue
        bullet = BULLET_RE.match(value)
        item = bullet.group(1).strip() if bullet else value
        if entry is None or not item or item.lower() in NO_VERDICTS:
            continue
        if bullet or JOURNAL_ITEM_RE.match(item):
            items.append((entry, number, item))
    return items


def _journals(config: harness_config.HarnessConfig) -> list[Path]:
    """`journal.md` каталогов PRD; ключа `[prd] dir` нет — журналов нет."""
    if not config.prd.dir:
        return []
    base = config.resolve(config.prd.dir)
    if not base.is_dir():
        return []
    return sorted(
        path / prd_model.JOURNAL_FILE
        for path in base.iterdir()
        if path.is_dir()
        and prd_model.DIR_RE.match(path.name)
        and (path / prd_model.JOURNAL_FILE).is_file()
    )


# --- сборка --------------------------------------------------------------------------


def scan(root: Path | str | None = None) -> Report:
    """Уроки, оценки и нарушения дерева `root`; пути — из настроек (H-104)."""
    base = Path(root) if root is not None else ROOT
    config = harness_config.load(base)

    def relative(path: Path) -> str:
        return path.relative_to(base).as_posix()

    problems: list[Problem] = []
    lessons: dict[str, Lesson] = {}
    card_files = roadmap_model._card_files(config.resolve(config.docs.tasks))
    cards = {number for number in card_files if number.startswith("H-")}
    for number in sorted(cards):
        lesson = _lesson(number, card_files[number], relative(card_files[number]))
        if lesson is not None:
            lessons[number] = lesson
            problems.extend(_lesson_problems(lesson))

    verdicts: list[Verdict] = []
    handoff = config.resolve(config.docs.handoff)
    records = sorted(
        path
        for path in (handoff.iterdir() if handoff.is_dir() else ())
        if path.is_file() and check_handoff.RECORD_NAME_RE.match(path.name)
    )
    for path in records:
        body = check_handoff.section_lines(path.read_text(encoding="utf-8")).get(VERDICT_SECTION)
        for line, text in _verdict_lines(body or []):
            parsed = _verdict(text, f"{relative(path)}:{line}", lessons, cards, problems)
            if parsed is not None:
                number, word, evidence = parsed
                verdicts.append(Verdict(number, word, evidence, relative(path), line))

    for journal in _journals(config):
        shown = relative(journal)
        for entry, line, text in journal_verdict_lines(journal.read_text(encoding="utf-8")):
            verdict = _verdict(text, f"{shown}:{line}", lessons, cards, problems)
            if verdict is not None:
                number, word, evidence = verdict
                verdicts.append(Verdict(number, word, evidence, f"{shown}:{entry}", line))

    states = tuple(_state(lesson, verdicts) for lesson in lessons.values())
    return Report(states=states, verdicts=tuple(verdicts), problems=tuple(problems))


def _verdict(
    text: str,
    where: str,
    lessons: dict[str, Lesson],
    cards: set[str],
    problems: list[Problem],
) -> tuple[str, str, str] | None:
    """Разобранная оценка урока или `None` с ошибкой в `problems`."""
    parsed = _parse_verdict(text)
    if isinstance(parsed, str):
        problems.append(Problem(where, parsed))
        return None
    number = parsed[0]
    if number not in lessons:
        reason = "карточка не урок (нет раздела «## Урок»)" if number in cards else "карточки нет"
        problems.append(Problem(where, f"оценка {number}: урока с таким номером нет — {reason}"))
        return None
    return parsed


def _records(verdicts: Iterable[Verdict], word: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(v.record for v in verdicts if v.verdict == word))


def _state(lesson: Lesson, verdicts: list[Verdict]) -> LessonState:
    own = [verdict for verdict in verdicts if verdict.lesson == lesson.id]
    helped, harmed = _records(own, HELPED), _records(own, HARMED)
    return LessonState(
        lesson=lesson,
        helped=helped,
        harmed=harmed,
        no_effect=_records(own, NO_EFFECT),
        unclear=_records(own, UNCLEAR),
        derived=derive(lesson.kind, helped, harmed),
    )


def derive(kind: str | None, helped: tuple[str, ...], harmed: tuple[str, ...]) -> str:
    """Производный статус: закрытый карточкой — как есть; иначе по оценкам."""
    if kind in (PROMOTED, WITHDRAWN):
        return kind
    if harmed:
        return TO_WITHDRAW
    if len(helped) >= PROMOTE_AFTER:
        return TO_PROMOTE
    return ON_REVIEW


def check(root: Path | str | None = None) -> list[Problem]:
    return list(scan(root).problems)


def _summary(state: LessonState) -> str:
    return (
        f"{state.lesson.id} — {state.derived} (помогло {len(state.helped)}, навредило "
        f"{len(state.harmed)}, без эффекта {len(state.no_effect)}, не различить "
        f"{len(state.unclear)}): {state.lesson.title}"
    )


def action_lines(root: Path | str | None = None) -> list[str]:
    """Уроки «к продвижению» и «к снятию» — для `tasks.py state`; пусто — нечего делать."""
    lines = [_summary(state) for state in scan(root).states if state.derived in ACTION]
    if lines:
        lines.append(
            "  продвижение — предложением владельцу (строка правила и ветка, Р7); "
            "снятие — статус карточки «урок — снят: <причина> <дата>»"
        )
    return lines


def render(report: Report) -> str:
    lines = [_summary(state) for state in report.states] or ["уроков нет"]
    lines.extend(f"ошибка: {problem.render()}" for problem in report.problems)
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Уроки с оценками (H-115).")
    parser.add_argument("command", nargs="?", choices=["check"], help="шаг verify")
    parser.add_argument("--root", default=str(ROOT), help="корень дерева")
    parser.add_argument("--json", action="store_true", help="напечатать JSON")
    args = parser.parse_args(argv)
    try:
        report = scan(Path(args.root))
    except harness_config.ConfigError as exc:
        sys.stderr.write(f"lessons: {exc}\n")
        return 2
    if args.command == "check":
        for problem in report.problems:
            sys.stdout.write(f"ошибка: {problem.render()}\n")
        sys.stdout.write(
            f"{STEP_TITLE}: уроков {len(report.states)}, оценок {len(report.verdicts)}, "
            f"ошибок {len(report.problems)}\n"
        )
        return 1 if report.problems else 0
    sys.stdout.write(
        json.dumps(report.as_dict(), ensure_ascii=False, indent=2) + "\n"
        if args.json
        else render(report)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
