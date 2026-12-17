"""Поручение владельца сессии: что он поручил, в его словах (H-140).

Эпизод 6.12.2026: по доске нельзя было понять, что каждая сессия делает для
владельца — у сессии номер карточки, а чаще «задача не объявлена» (одна из
пяти в момент поручения) и тронутые файлы, у агента — последний инструмент.
Владелец переключался между окнами сессий.

Поручение — сообщение владельца (`UserPromptSubmit`, для сессии, поднятой
`--resume` без нового сообщения, — стенограмма), очищенное от служебных вставок.
Короткая реплика, продолжающая начатое, поручение не подменяет: она хранится
отдельно как последний ответ владельца.

**Граница реплики** (сверено по стенограммам проекта 7.12.2026: 58 главных
нитей, 861 запись `user` без признаков `isMeta`/сжатия, из них 388 с текстом
владельца — остальное уведомления фоновых задач и вставки):

* первое содержательное сообщение сессии — поручение всегда, даже короткое:
  13 из 58 первых сообщений короче `REPLY_MAX_CHARS` («слей h/080 и h/084»,
  «деплой main на прод») и всё же поручения;
* команда (`/wave 1 …`) — поручение всегда: это новый запуск;
* сообщение не длиннее `REPLY_MAX_CHARS` знаков — реплика: среди таких
  почти все — согласие и продолжение («да, перенеси», «продолжай», «слил,
  запускай шаг 1», «ключ в Pageant загрузил»);
* длиннее, но начинается словом согласия или отказа (`REPLY_OPENERS`) — тоже
  реплика: «принимаю 1, 2, 3 и 4, заводи карточки», «да, сливай … и выкатывай»;
* прочее — новое поручение.

Только stdlib: модуль читает хук доски (системный python).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

REPLY_MAX_CHARS = 40
"""Сообщение не длиннее — реплика, а не поручение. Основание — разбор выше:
медиана содержательных сообщений владельца 54 знака, 30-й процентиль 34; до 40
знаков — ответы и подтверждения, длиннее — в основном новые просьбы."""

REPLY_OPENERS = (
    "да",
    "нет",
    "ок",
    "окей",
    "ага",
    "хорошо",
    "продолжай",
    "готово",
    "согласен",
    "принимаю",
)
"""Слова согласия и отказа в начале сообщения: с ними и длинное — реплика."""

ORDER_LIMIT_CHARS = 1000
"""Сколько знаков поручения хранить. 90 % сообщений владельца короче 260
знаков; длинный бриф координатору обрезается с пометкой (`chars` — полная
длина), целиком он в стенограмме."""

REPLY_LIMIT_CHARS = 300
"""Предел последнего ответа владельца: реплика коротка по определению."""

PROMPT_LIMIT_CHARS = 300
"""Начало поручения субагента для карточки «Агенты»: описание задачи вызова
уже есть, текст поручения — пояснение к нему."""

SERVICE_TAGS = (
    "system-reminder",
    "task-notification",
    "local-command-stdout",
    "local-command-stderr",
    "local-command-caveat",
    "user-prompt-submit-hook",
    "ide_opened_file",
    "ide_diagnostics",
    "bash-input",
    "bash-stdout",
    "bash-stderr",
    "command-message",
)
"""Вставки, которые не текст владельца: напоминания, уведомления фоновых задач,
вывод хуков и локальных команд, открытый в редакторе файл. Удаляются целиком.
Прочие теги (`pasted_content`, `ide_selection`) — вставка самого владельца:
снимается только тег, смысл остаётся."""

INTERRUPTED_PREFIX = "[Request interrupted by user"
"""Отметка прерывания, которую клиент пишет записью `user`; не сообщение."""

_SERVICE_RE = re.compile(
    r"<(" + "|".join(re.escape(tag) for tag in SERVICE_TAGS) + r")\b[^>]*>.*?</\1\s*>",
    re.DOTALL,
)
_COMMAND_NAME_RE = re.compile(r"<command-name>(.*?)</command-name>", re.DOTALL)
_COMMAND_ARGS_RE = re.compile(r"<command-args>(.*?)</command-args>", re.DOTALL)
_COMMAND_RE = re.compile(r"<(command-name|command-args)>.*?</\1>", re.DOTALL)
_TAG_RE = re.compile(r"</?[A-Za-z][\w:-]*(?:\s[^<>]*)?/?>")
_BLANK_LINES_RE = re.compile(r"\n{3,}")
_WORD_RE = re.compile(r"[\wё]+", re.IGNORECASE)

ORDER = "order"
REPLY = "reply"


def clean(text: str) -> str:
    """Текст владельца без служебных вставок и тегов; команда — `/имя аргументы`."""
    name = _COMMAND_NAME_RE.search(text)
    command = ""
    if name:
        args = _COMMAND_ARGS_RE.search(text)
        command = " ".join(
            part.strip() for part in (name.group(1), args.group(1) if args else "") if part.strip()
        )
    body = _SERVICE_RE.sub("", text)
    body = _COMMAND_RE.sub("", body)
    body = _TAG_RE.sub("", body)
    body = "\n".join(line.rstrip() for line in body.strip().splitlines())
    body = _BLANK_LINES_RE.sub("\n\n", body).strip()
    if body.startswith(INTERRUPTED_PREFIX):
        body = ""
    return "\n".join(part for part in (command, body) if part)


def classify(text: str, *, has_order: bool) -> str | None:
    """`ORDER`, `REPLY` или `None` (пустое после очистки — не сообщение)."""
    if not text:
        return None
    if not has_order or text.startswith("/"):
        return ORDER
    if len(text) <= REPLY_MAX_CHARS:
        return REPLY
    first = _WORD_RE.search(text)
    if first and first.start() == 0 and first.group(0).lower() in REPLY_OPENERS:
        return REPLY
    return ORDER


def entry(
    text: str, *, since: float, source: str, limit: int = ORDER_LIMIT_CHARS
) -> dict[str, Any]:
    """Запись поручения или реплики: текст не длиннее `limit`, `chars` — полная длина."""
    shown = text if len(text) <= limit else text[:limit].rstrip() + "…"
    return {"text": shown, "chars": len(text), "since": since, "source": source}


SOURCE_HOOK = "сообщение"
SOURCE_TRANSCRIPT = "стенограмма"


@dataclass(frozen=True)
class Found:
    """Итог чтения стенограммы: последнее поручение и реплика после него."""

    order: dict[str, Any] | None
    reply: dict[str, Any] | None


def _content_text(message: object) -> str | None:
    """Текст записи `user`; результат инструмента — `None`."""
    if not isinstance(message, dict):
        return None
    content = message.get("content")
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return None
    texts: list[str] = []
    for part in content:
        if not isinstance(part, dict):
            continue
        if part.get("type") == "tool_result":
            return None
        if part.get("type") == "text" and isinstance(part.get("text"), str):
            texts.append(part["text"])
    return "\n".join(texts) if texts else None


def _moment(record: dict[str, Any]) -> float:
    raw = record.get("timestamp")
    if isinstance(raw, str):
        try:
            return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return 0.0
    return 0.0


def owner_messages(path: Path) -> list[tuple[str, float]]:
    """Сообщения владельца главной нити стенограммы по порядку; `OSError` — наружу.

    Пропускаются: записи субагентов (`isSidechain`), служебные (`isMeta`),
    пересказ после сжатия (`isCompactSummary`), результаты инструментов и
    сообщения, пустые после `clean`. Разбираются только строки с `"user"`:
    стенограммы — десятки мегабайт, остальное разбирать незачем.
    """
    found: list[tuple[str, float]] = []
    with path.open("rb") as handle:
        for raw in handle:
            if b'"user"' not in raw:
                continue
            try:
                record = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(record, dict) or record.get("type") != "user":
                continue
            if record.get("isSidechain") or record.get("isMeta") or record.get("isCompactSummary"):
                continue
            text = _content_text(record.get("message"))
            cleaned = clean(text) if text is not None else ""
            if cleaned:
                found.append((cleaned, _moment(record)))
    return found


def from_transcript(path: Path) -> Found:
    """Поручение и реплика по стенограмме — тем же правилом, что у хука."""
    order: dict[str, Any] | None = None
    reply: dict[str, Any] | None = None
    for text, since in owner_messages(path):
        kind = classify(text, has_order=order is not None)
        if kind == ORDER:
            order, reply = entry(text, since=since, source=SOURCE_TRANSCRIPT), None
        elif kind == REPLY:
            reply = entry(text, since=since, source=SOURCE_TRANSCRIPT, limit=REPLY_LIMIT_CHARS)
    return Found(order=order, reply=reply)


def first_prompt(records: list[dict[str, Any]]) -> str | None:
    """Текст поручения субагента — первая запись `user` его стенограммы."""
    for record in records:
        if record.get("type") != "user":
            continue
        text = _content_text(record.get("message"))
        return clean(text) or None if text is not None else None
    return None


CARD_TITLE_RE = re.compile(r"^#\s+([THQ]-\d{3})\.?\s*(.*)$")


def card_title(root: Path, number: str) -> str | None:
    """Название карточки `number` из первой строки `tasks/<номер>-*.md`; нет — `None`."""
    for path in sorted((root / "tasks").glob(f"{number}-*.md")):
        try:
            with path.open(encoding="utf-8") as handle:
                first = handle.readline().strip()
        except OSError:
            continue
        match = CARD_TITLE_RE.match(first)
        if match and match.group(1) == number and match.group(2).strip():
            return match.group(2).strip()
    return None
