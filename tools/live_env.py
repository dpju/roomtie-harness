"""Предполётная проверка окружения живой части задачи (H-075, находка F-174).

T-170 выдана исполнителю с ключом шлюза Caila «в `.env` основного дерева», а там
значение было пустым: живая часть (замер моделей, перерисовка, вердикт критика) не
исполнилась, и узнал об этом исполнитель посреди работы, когда спросить уже
некого. Источник ключа был назван в брифе словами, а не проверен до выдачи.

Проверка читает у карточки раздел «Окружение живой части» (`tasks/TEMPLATE.md`) —
таблицу «переменная — проверка» — и до выдачи задачи исполнителю (`/wave`, бриф
координатора) отвечает по каждой переменной окружения процесса:

* «нет» — переменной нет или значение пустое (пробелы — тоже пусто);
* для проверки «шлюз Caila» — бесплатный запрос списка моделей с ключом в
  заголовке `MLP-API-KEY`: 200 — «есть и принята», иной код — «есть, отвергнута
  (код)», сбой сети — «есть, не проверена» (не принята: шлюз не ответил);
* для проверки «наличие» — «есть (проверено только наличие)»: бесплатной пробы
  у такой переменной нет, и проверка этого не скрывает.

Проба — маршрут Google (`PROBE_URL` продукта, `adapters/caila_spend.py`), а не
список моделей маршрута OpenAI: тот шлюз отдаёт без ключа и с поддельным ключом
(замер 3.12.2026: 200 в обоих случаях) — «принята» получил бы любой ключ (F-192).

Значение переменной не печатается и не пишется никуда: ни в вывод, ни в журнал;
всё, что выводит проверка, проходит замену значений на `***` — текст сбоя сети
может повторить заголовок запроса (образец запрета — `tools/check_secrets.py`).

Запуск — из дерева, где будет работать исполнитель (окружение процесса —
то, что он унаследует):

    python tools/live_env.py T-170 T-171
    python tools/live_env.py tasks/T-170-final-frame-measure.md

Коды возврата: 0 — выдавать можно (у всех карточек окружение принято или живой
части нет), 1 — не выдавать (итог называет карточку и переменную), 2 — ошибка
вызова или формы раздела карточки.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, TextIO

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

# Адрес пробы и заголовок ключа — из продукта: проба там проверена живым замером
# (29.11.2026), и второй копии адреса, которая разойдётся с первой, не будет (Н16).
from interior.adapters.caila_spend import KEY_HEADER, PROBE_URL  # noqa: E402

__all__ = ["KEY_HEADER", "PROBE_URL"]

SECTION: Final = "Окружение живой части"
"""Заголовок раздела карточки (`## …`); раздел необязателен."""
CHECK_GATEWAY: Final = "шлюз Caila"
CHECK_PRESENT: Final = "наличие"
CHECKS: Final = (CHECK_GATEWAY, CHECK_PRESENT)
"""Известные проверки: значение второго столбца таблицы раздела."""
PROBE_TIMEOUT_S: Final = 20.0

EXIT_READY: Final = 0
EXIT_NOT_READY: Final = 1
EXIT_USAGE: Final = 2

MASK: Final = "***"
_NAME_RE = re.compile(r"^`([A-Z_][A-Z0-9_]*)`$")
_SEPARATOR_RE = re.compile(r"^:?-{3,}:?$")

Transport = Callable[[str, Mapping[str, str]], int]
"""GET по адресу с заголовками → код ответа HTTP. Сбой сети — `OSError`."""


class CardError(ValueError):
    """Раздел «Окружение живой части» карточки не той формы."""


@dataclass(frozen=True)
class Requirement:
    """Строка раздела: переменная окружения и её проверка."""

    name: str
    check: str


@dataclass(frozen=True)
class Answer:
    """Ответ по переменной: текст без значения и годится ли для выдачи."""

    name: str
    verdict: str
    ready: bool


def urllib_status(url: str, headers: Mapping[str, str]) -> int:
    """Код ответа на GET; отказ HTTP — тоже ответ (его код), сбой сети — `OSError`."""
    request = urllib.request.Request(url, headers=dict(headers), method="GET")
    try:
        with urllib.request.urlopen(request, timeout=PROBE_TIMEOUT_S) as response:
            return int(response.status)
    except urllib.error.HTTPError as exc:
        # Не проглатывание (Н3): 401 шлюза — ответ, по которому выносится вердикт.
        return int(exc.code)


def _section(text: str) -> list[str] | None:
    """Строки раздела до следующего заголовка `## `; раздела нет — `None`."""
    lines = text.splitlines()
    heading = f"## {SECTION}"
    for start, line in enumerate(lines):
        if line.strip() == heading:
            body: list[str] = []
            for rest in lines[start + 1 :]:
                if rest.startswith("## "):
                    break
                body.append(rest)
            return body
    return None


def requirements(text: str) -> list[Requirement]:
    """Переменные раздела «Окружение живой части»; раздела нет — пусто.

    Строка таблицы: первый столбец — имя переменной в обратных кавычках, второй —
    проверка из `CHECKS`; остальные столбцы — пояснение для человека.
    """
    body = _section(text)
    if body is None:
        return []
    rows = [line.strip() for line in body if line.strip().startswith("|")]
    found: list[Requirement] = []
    for row in rows[1:]:  # первая строка таблицы — заголовок
        cells = [cell.strip() for cell in row.strip("|").split("|")]
        if all(_SEPARATOR_RE.match(cell) for cell in cells):
            continue
        if len(cells) < 2:
            raise CardError(f"строка «{row}»: нужны столбцы «переменная» и «проверка»")
        match = _NAME_RE.match(cells[0])
        if not match:
            raise CardError(
                f"строка «{row}»: имя переменной — в обратных кавычках, "
                "заглавными буквами (`ANTHROPIC_API_KEY`)"
            )
        if cells[1] not in CHECKS:
            known = ", ".join(f"«{check}»" for check in CHECKS)
            raise CardError(f"строка «{row}»: проверка «{cells[1]}» неизвестна; известны {known}")
        found.append(Requirement(match.group(1), cells[1]))
    if not found:
        raise CardError(
            f"раздел «{SECTION}» пуст: нужна таблица «переменная — проверка» "
            "(tasks/TEMPLATE.md) или раздел убрать"
        )
    return found


def check(item: Requirement, environ: Mapping[str, str], transport: Transport) -> Answer:
    """Ответ по одной переменной; значение в ответ не попадает."""
    value = environ.get(item.name, "").strip()
    if not value:
        return Answer(item.name, f"{item.name} — нет: переменная не задана или пуста", False)
    if item.check == CHECK_PRESENT:
        return Answer(item.name, f"{item.name} — есть (проверено только наличие)", True)
    try:
        status = transport(PROBE_URL, {KEY_HEADER: value})
    except OSError as exc:
        # Не проглатывание (Н3): сбой — отдельный ответ «не проверена», и задача не
        # выдаётся. Текст сбоя пойдёт в вывод только через замену значений.
        reason = f"{type(exc).__name__}: {exc}"
        return Answer(
            item.name, f"{item.name} — есть, не проверена: шлюз Caila не ответил ({reason})", False
        )
    if status == 200:
        return Answer(item.name, f"{item.name} — есть и принята (шлюз Caila, ответ 200)", True)
    return Answer(item.name, f"{item.name} — есть, отвергнута ({status})", False)


class _Out:
    """Вывод с заменой значений переменных: ни одна строка не уносит их наружу."""

    def __init__(self, out: TextIO, secrets: Iterable[str]) -> None:
        self._out = out
        # Длинные — первыми: значение, содержащее другое, заменяется целиком.
        self._secrets = sorted({s for s in secrets if s}, key=len, reverse=True)

    def __call__(self, line: str) -> None:
        for secret in self._secrets:
            line = line.replace(secret, MASK)
        print(line, file=self._out)


def _card_path(spec: str, root: Path) -> Path | None:
    """Карточка по пути или по номеру (`T-170`, `H-075`)."""
    path = Path(spec)
    if path.suffix == ".md":
        candidate = path if path.is_absolute() else root / path
        return candidate if candidate.is_file() else None
    matches = sorted((root / "tasks").glob(f"{spec}-*.md"))
    return matches[0] if len(matches) == 1 else None


def preflight(
    specs: Sequence[str],
    *,
    root: Path,
    environ: Mapping[str, str],
    transport: Transport,
    out: TextIO,
) -> int:
    """Проверить окружение живой части карточек; код возврата — `EXIT_*`."""
    cards: list[tuple[str, list[Requirement]]] = []
    for spec in specs:
        path = _card_path(spec, root)
        if path is None:
            print(f"карточка «{spec}» не найдена (ни путь .md, ни номер в tasks/)", file=out)
            return EXIT_USAGE
        number = path.name.split("-", 2)
        title = "-".join(number[:2]) if len(number) >= 2 else path.stem
        try:
            cards.append((title, requirements(path.read_text(encoding="utf-8"))))
        except CardError as exc:
            print(f"{title}: раздел «{SECTION}» не той формы — {exc}", file=out)
            return EXIT_USAGE

    names = {item.name for _title, wanted in cards for item in wanted}
    say = _Out(out, (environ.get(name, "").strip() for name in names))
    blocked: list[str] = []
    for title, wanted in cards:
        if not wanted:
            say(f"{title}: окружение живой части не объявлено")
            continue
        say(f"{title}: окружение живой части")
        refused: list[str] = []
        for item in wanted:
            answer = check(item, environ, transport)
            say(f"  {answer.verdict}")
            if not answer.ready:
                refused.append(answer.name)
        if refused:
            blocked.append(f"{title} ({', '.join(refused)})")
    if blocked:
        say(f"итог: не выдавать: {'; '.join(blocked)} — сообщить владельцу до выдачи")
        return EXIT_NOT_READY
    say("итог: выдавать можно")
    return EXIT_READY


def main(
    argv: Sequence[str] | None = None,
    environ: Mapping[str, str] | None = None,
    *,
    transport: Transport = urllib_status,
    out: TextIO | None = None,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("cards", nargs="+", help="номера (T-170) или пути карточек")
    parser.add_argument("--root", type=Path, default=ROOT, help="корень дерева с tasks/")
    args = parser.parse_args(argv)
    return preflight(
        args.cards,
        root=args.root,
        environ=os.environ if environ is None else environ,
        transport=transport,
        out=sys.stdout if out is None else out,
    )


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
