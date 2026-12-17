"""Действия владельца в PRD для доски 3.0: вопросы, блокеры, ответ с доски (H-172).

Проект — `docs/harness3/architecture.md`, «Вопросы владельцу» и «Доска 3.0».
Эпизод: доска 2.0 показывала сессии, а не PRD; вопрос владельцу жил в
реестре `docs/decisions/`, а в 3.0 он — строка раздела «Вопросы» `prd.md`
(адресат, текст, ответ, дата). Здесь — одно место, где разбирается, что
ждёт владельца в PRD, и куда пишется его ответ: раздел «Harness runtime»
(`tools/board_sections/runtime.py`) читает отсюда, сервер ввода
(`tools/board_server.py`, `/api/prd-answer`) пишет отсюда.

**Вопрос владельцу** — строка «Вопросы» без ответа или без даты, у которой в
«Кому» стоит владелец (`OWNER_WORD`). Варианты — в тексте вопроса после
«варианты:» через « / » (`VARIANTS_RE`): столбца вариантов в таблице нет
(Н16 — перечень столбцов один, `prd_model.FIELDS`), а продакт пишет вопрос
владельцу «с вариантами и рекомендацией» (`/product-coordinate`). Без
вариантов — только своё слово.

**Блокер тимлида** — поле «Действия владельца» записи журнала со словом
«блокер» (`docs/harness3/roles.md`) после последней отметки перехода: переход
статуса значит, что блок снят.

**Ответ** на вопрос пишется в ячейки «Ответ» и «Дата» строки в `prd.md`
дерева — PRD на этапе вопросов живёт в дереве, а не в ветке, — и сообщением
в ящик продакта (`harness_dispatcher.PRODUCT_BOX`). Ответ на блокер в
`prd.md` места не имеет (поле журнала пишет роль, а не владелец) — он
уходит только в ящик продакта, и ответ сервера это называет.

Только stdlib.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import agent_mailbox  # noqa: E402
import prd  # noqa: E402
import prd_model as model  # noqa: E402
from _write import write_text_lf  # noqa: E402

PRODUCT_BOX = "product"
"""Ящик продакта — тот же адрес, что у диспетчера (`harness_dispatcher.PRODUCT_BOX`):
модуль диспетчера здесь не импортируется — он тянет git, ветки и очередь."""

SENDER = "доска"

OWNER_WORD = "владел"
"""Признак адресата-владельца в «Кому»: «владелец», «владельцу»."""

BLOCKER_WORD = "блокер"
OWNER_ACTIONS_FIELD = model.JOURNAL_FIELDS[3]
"""«Действия владельца» записи журнала."""

VARIANTS_RE = re.compile(r"варианты\s*:\s*(?P<list>.+)$", re.IGNORECASE)
VARIANT_SEPARATOR = " / "


class AnswerError(Exception):
    """Ответ не записан: причина для человека; файл не тронут."""


@dataclass(frozen=True)
class OwnerQuestion:
    text: str
    to: str
    variants: tuple[str, ...]


@dataclass(frozen=True)
class Blocker:
    date: str
    role: str
    text: str


def _columns() -> tuple[str, ...]:
    spec = model.spec_of(model.F_QUESTIONS)
    return spec.columns if spec is not None else ()


def variants(text: str) -> tuple[str, ...]:
    """Варианты из текста вопроса: после «варианты:» через « / »."""
    match = VARIANTS_RE.search(text)
    if match is None:
        return ()
    parts = (part.strip().rstrip(".;") for part in match.group("list").split(VARIANT_SEPARATOR))
    return tuple(part for part in parts if part)


def shown_question(text: str) -> str:
    """Текст вопроса для показа: без хвоста «варианты: …», когда варианты стали кнопками.

    Хвост ищет тот же `VARIANTS_RE`, что и `variants`, — разбор и показ не расходятся.
    Разбор вариантов не дал или до хвоста пусто — текст как есть (F-262).
    """
    match = VARIANTS_RE.search(text)
    if match is None or not variants(text):
        return text
    head = text[: match.start()].rstrip()
    return head or text


def owner_questions(doc: model.Document) -> list[OwnerQuestion]:
    """Вопросы владельцу без ответа — в порядке таблицы."""
    columns = _columns()
    to, answer, day = (
        columns.index("Кому"),
        columns.index(model.Q_ANSWER),
        columns.index(model.Q_DATE),
    )
    found: list[OwnerQuestion] = []
    for row in model.table_rows(doc.value(model.F_QUESTIONS)):
        cells = [*row, *([""] * len(columns))]
        if not cells[0] or OWNER_WORD not in cells[to].lower():
            continue
        if cells[answer] and cells[day]:
            continue
        found.append(OwnerQuestion(cells[0], cells[to], variants(cells[0])))
    return found


def blockers(journal: str) -> list[Blocker]:
    """Блокеры тимлида после последней отметки перехода."""
    entries, _errors = model.parse_journal(journal)
    marks, _broken = model.transition_marks(entries)
    start = marks[-1].entry + 1 if marks else 0
    found: list[Blocker] = []
    for entry in entries[start:]:
        text = entry.fields.get(OWNER_ACTIONS_FIELD, "")
        if BLOCKER_WORD in text.lower():
            found.append(Blocker(entry.date, entry.role, text))
    return found


def prd_folder(root: Path, number: str) -> Path:
    """Каталог PRD в дереве `root`; нет — `AnswerError`."""
    try:
        base, _ = prd.prd_dir(root)
    except prd.PrdError as error:
        raise AnswerError(str(error)) from error
    if model.NUMBER_RE.match(number) is None:
        raise AnswerError(f"номер «{number}» не вида PRD-NNN")
    folders = sorted(path for path in base.glob(f"{number}-*") if path.is_dir())
    if not folders:
        raise AnswerError(f"каталога {number} в дереве нет")
    return folders[0]


def _cell(text: str) -> str:
    """Ячейка таблицы: одна строка, без черты — черту разбор таблицы принял бы за границу."""
    return " ".join(text.replace("|", "/").split())


def compose(option: str | None, words: str) -> str:
    """Ответ из варианта и своего слова: слово дописывается к варианту."""
    words = " ".join(words.split())
    if option and words:
        return f"{option} — {words}"
    return option or words


def write_answer(root: Path, number: str, question: str, text: str, today: date) -> Path:
    """Вписать ответ и дату в строку вопроса `prd.md`; строка с ответом — отказ."""
    answer = _cell(text)
    if not answer:
        raise AnswerError("пустой ответ — выберите вариант или напишите своё слово")
    path = prd_folder(root, number) / model.PRD_FILE
    columns = _columns()
    to, answer_at, day_at = (
        columns.index("Кому"),
        columns.index(model.Q_ANSWER),
        columns.index(model.Q_DATE),
    )
    lines = path.read_text(encoding="utf-8").splitlines()
    inside = False
    for index, raw in enumerate(lines):
        stripped = raw.strip()
        head = model.SECTION_RE.match(stripped)
        if head is not None:
            inside = head.group("name") == model.F_QUESTIONS
            continue
        if not inside or not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        cells += [""] * (len(columns) - len(cells))
        if cells[0] != question.strip():
            continue
        if OWNER_WORD not in cells[to].lower():
            raise AnswerError(f"вопрос адресован «{cells[to]}», а не владельцу")
        if cells[answer_at] and cells[day_at]:
            raise AnswerError(f"на вопрос уже ответили {cells[day_at]}: {cells[answer_at]}")
        cells[answer_at], cells[day_at] = answer, today.isoformat()
        lines[index] = "| " + " | ".join(cells) + " |"
        write_text_lf(path, "\n".join(lines) + "\n")
        return path
    raise AnswerError(f"в разделе «{model.F_QUESTIONS}» {number} нет вопроса «{question}»")


def tell_product(root: Path, text: str) -> agent_mailbox.Message:
    directory = agent_mailbox.mailbox_dir(root)
    directory.mkdir(parents=True, exist_ok=True)
    return agent_mailbox.append_message(
        directory, PRODUCT_BOX, text, agent=None, sender=SENDER, reply_to=None
    )


def answer_question(
    root: Path, number: str, question: str, *, option: str | None, words: str, today: date
) -> tuple[str, list[str]]:
    """Ответ на вопрос: `prd.md`, затем ящик продакта. Ответ и строки для страницы."""
    text = compose(option, words)
    path = write_answer(root, number, question, text, today)
    message = tell_product(
        root, f"{number}: владелец ответил с доски на вопрос «{question}» — {_cell(text)}"
    )
    return _cell(text), [
        f"ответ записан в {path.name} {number}",
        f"продакту в ящик: {message.id}",
    ]


def answer_blocker(root: Path, number: str, blocker: str, words: str) -> list[str]:
    """Ответ на блокер тимлида — только ящик продакта (см. docstring модуля)."""
    text = " ".join(words.split())
    if not text:
        raise AnswerError("пустой ответ на блокер")
    prd_folder(root, number)
    message = tell_product(
        root, f"{number}: владелец ответил с доски на блокер «{_cell(blocker)}» — {text}"
    )
    return [f"продакту в ящик: {message.id}", "в prd.md ответ на блокер не пишется"]
