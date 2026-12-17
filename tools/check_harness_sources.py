"""Источник карточки харнесса в очереди — эпизод или решение владельца, иначе ошибка.

Задача H-072, решение владельца 29 ноября 2026 (п. 4 ограничения харнесса,
`docs/research/2026-11-29-vision-gap.md`, §7). Эпизод: 67 карточек харнесса на
149 продуктовых; источником карточки была любая находка, включая догадку
«могло бы сломаться», и очередь росла быстрее, чем владелец сливал ветки (H-071).

Правило (`CLAUDE.md`, «Если обнаружил проблему»; `tasks/H-TEMPLATE.md`, поле
«Источник»): карточка харнесса заводится, только если её источник — эпизод,
где продуктовая работа потеряла время или дала неверный результат, или решение
владельца. Гипотетическое — файлом идеи `docs/harness-ideas/` (H-190).

Что проверяется:

* карточки `tasks/H-NNN-*.md` со статусом «в очереди» или «в работе»
  (`QUEUE_STATUSES`, начало строки статуса). Готовые, предложения, закрытые
  решением владельца и `tasks/H-TEMPLATE.md` не проверяются: их не исполняют;
* в поле «Источник» — строка `**Источник:**` и её продолжение до пустой
  строки, следующего поля `**…:**` или заголовка — есть ссылка на эпизод или
  решение (`EPISODE_MARKERS`): находка `F-NNN`, задача `T-XXX`, запись шлюза
  `G-…` (`docs/gates/`), решение или поручение владельца в любом падеже.
  Ссылка в другом разделе карточки («Заметки», «Контракт») не считается;
* нет поля «Источник» — та же ошибка.

Что ссылка разрешается — `F-NNN` в `docs/FINDINGS.md`, `T-XXX` в дорожной
карте — сверяет `tools/check_references.py`; здесь не дублируется. Что эпизод
действительно стоил времени или дал неверный результат, машина не судит: это
пишет автор карточки рядом со ссылкой, а читает исполнитель и владелец.

Нарушение — **ошибка** с путём карточки: код возврата 1.

Запуск: `python tools/check_harness_sources.py [--root PATH]` (шаг `verify`
«источник карточек харнесса»). Только stdlib.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

import check_card_quotes  # noqa: E402

STEP_TITLE = "источник карточек харнесса"
"""Имя шага в `tasks.HARNESS`; тест сверяет, что шаг подключён."""

TASKS = "tasks"
IDEAS = "docs/harness-ideas.md"
IDEAS_DIR = "docs/harness-ideas"
"""Шапка журнала идей и каталог файлов идей: одна идея — один файл (H-190)."""
CARD_RE = re.compile(r"^H-\d{3}-.*\.md$")
QUEUE_STATUSES = ("в очереди", "в работе")
"""Статусы исполняемой карточки по `tasks/H-TEMPLATE.md` — контракт H-072, п. 3."""

SOURCE_RE = re.compile(r"^\*\*Источник:\*\*\s*(.*)$")
FIELD_RE = re.compile(r"^\*\*[^*]+:\*\*")
EPISODE_MARKERS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bF-\d{3}\b"),
    re.compile(r"\bT-\d{3}\b"),
    re.compile(r"\bG-(?:\d+|[A-Z][A-Za-z]*)\b"),
    re.compile(r"(?:решени|поручени)\w*\s+владельца", re.IGNORECASE),
)
"""Ссылки, которыми источник называет эпизод: находка, отчёт задачи, запись
шлюза (`docs/gates/G-*.md`) — или решение (поручение) владельца."""


@dataclass(frozen=True)
class Violation:
    """Карточка в очереди без эпизода: путь, статус и нет ли поля вовсе."""

    where: str
    status: str
    missing: bool

    def render(self) -> str:
        state = "поля «Источник» нет" if self.missing else "в «Источнике» нет эпизода"
        return (
            f"ошибка: {self.where}: статус «{self.status}», {state} — нужна ссылка на "
            "находку F-NNN, отчёт задачи T-XXX, запись шлюза G-… или решение (поручение) "
            "владельца и что эпизод стоил. Гипотетическое «могло бы сломаться» — файлом идеи "
            f"{IDEAS_DIR}/ГГГГ-ММ-ДД-<slug>.md по форме {IDEAS}, не карточкой "
            "(CLAUDE.md, «Если обнаружил проблему»; H-072, H-190)"
        )


def source_text(text: str) -> str | None:
    """Поле «Источник» с продолжением; `None` — поля нет."""
    found: list[str] | None = None
    for line in text.splitlines():
        stripped = line.strip()
        if found is None:
            match = SOURCE_RE.match(stripped)
            if match is not None:
                found = [match.group(1)]
            continue
        if not stripped or FIELD_RE.match(stripped) or check_card_quotes.HEADING_RE.match(stripped):
            break
        found.append(stripped)
    return None if found is None else "\n".join(found)


def has_episode(source: str) -> bool:
    return any(pattern.search(source) for pattern in EPISODE_MARKERS)


def queued_cards(root: Path) -> Iterator[tuple[Path, str, str]]:
    """Карточки харнесса в очереди или в работе: путь, текст, статус."""
    tasks = root / TASKS
    if not tasks.is_dir():
        return
    for path in sorted(tasks.glob("H-*.md")):
        if CARD_RE.match(path.name) is None:
            continue
        text = path.read_text(encoding="utf-8")
        status = check_card_quotes.card_status(text) or ""
        if status.lower().startswith(QUEUE_STATUSES):
            yield path, text, status


def check(root: Path = ROOT) -> list[Violation]:
    violations: list[Violation] = []
    for path, text, status in queued_cards(root):
        source = source_text(text)
        if source is not None and has_episode(source):
            continue
        violations.append(Violation(path.relative_to(root).as_posix(), status, source is None))
    return violations


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root", type=Path, default=ROOT, help="корень дерева (по умолчанию — своё)"
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    violations = check(root)
    for violation in violations:
        print(violation.render())
    if violations:
        print(f"\nисточник карточек харнесса: ошибок {len(violations)}")
        return 1
    count = sum(1 for _ in queued_cards(root))
    print(
        f"источник карточек харнесса: у каждой карточки в очереди и в работе ({count}) "
        "источник — эпизод или решение владельца"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
