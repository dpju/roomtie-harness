"""Карточка с критерием на данных владельца называет допущения о данных — иначе ошибка.

Задача H-062, из находки исполнителя T-142 (25.11.2026). Карточка T-142
исходила из «фото маркетплейса — на светлом однородном фоне»; на каталоге
владельца однородная рамка нашлась у 8 из 108 первых фото, фото 2–4 не
добавили ни одного цвета. Задача сделана, но визуальный критерий оказался
невыполним на данных и отложен владельцем после двух отказов критика. Допущение
проверялось числом за минуты на копии каталога — до постановки.

Что проверяется:

* несделанные карточки `tasks/T-XXX-*.md` и `tasks/H-NNN-*.md`, изменённые
  веткой, — тот же перечень и признак сделанности, что у
  `tools/check_card_quotes.py` (`branch_cards`: `git diff` от `merge-base` с
  `main`; H — по конечному статусу, T — по коммиту реализации `feat/fix(T-XXX)`).
  Момент действия — запись карточки (H-070); `--all` — все несделанные;
* в разделе «Критерий приёмки» назван признак данных владельца
  (`DATA_MARKERS`: `INTERIOR_DATA_DIR`, `plan-NN`, «каталог владельца»,
  «библиотека владельца», «фото владельца», «данные владельца» в любом
  падеже). Признак вне критерия (в «Заметках», «Фикстурах») не считается:
  контракт H-062 — «карточки с критерием на данных владельца»;
* у такой карточки должен быть раздел «Допущения о данных» (`SECTION`, любой
  уровень заголовка) хотя бы с одной непустой строкой — пустой раздел равен
  отсутствующему.

Допущение о внешней службе (H-086, F-192): в «Контракте» или «Критерии
приёмки» назван адрес `http(s)://` чужого хоста или имя службы
(`EXTERNAL_SERVICES`: Caila, fal.ai, OpenRouter, Ozon, Wildberries, Яндекс) —
у карточки должна быть строка «Допущений о данных», которая называет эту службу
(имя или хост), несёт дату замера (`ДД.ММ.ГГГГ` или `ГГГГ-ММ-ДД`) и не помечена
«не замерено» (`measured_row`). Иначе — ошибка с путём карточки и номером строки,
где служба названа. «Не замерено», допустимое для данных владельца, здесь не
годится: поведение службы (код ответа, бесплатность, заголовок, формат, предел)
замеряется одной командой при постановке — F-192, проба ключа H-075 приняла бы
любой ключ. Свои и локальные адреса (`OWN_HOSTS`) — не внешняя служба. Адрес в
«Источнике» (строка шапки) и в «Заметках» не считается — там ссылка на эпизод, а
не контракт.

Что в разделе о данных владельца — числа замера, снимок, дата или «не
замерено» — проверка не разбирает: форма задана образцом в `tasks/TEMPLATE.md`, а содержание читает
исполнитель первым шагом (`docs/AGENT_PROTOCOL.md`, «Замерить допущения о данных
до кода»).

Нарушение — **ошибка** с путём карточки (код возврата 1): так решил разбор
предупреждений H-070 по решению владельца 29.11.2026 — предупреждение о
карточке T-142 печаталось в каждом `verify`, и по нему никто не действовал.
Автор карточки, которую ветка пишет, добавляет раздел — хотя бы «не замерено».

Запуск: `python tools/check_card_data.py [--root PATH] [--all]`. В `verify`
отдельного шага нет: ошибки печатает шаг «цитаты карточек привязаны к коду»
(`tools/check_card_quotes.py` вызывает `check` этого модуля) — `tasks.py`
во время H-062 правила параллельная H-058. Только stdlib.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

import check_card_quotes  # noqa: E402

SECTION = "Допущения о данных"
CRITERION = "Критерий приёмки"
DATA_MARKERS: tuple[re.Pattern[str], ...] = (
    re.compile(r"INTERIOR_DATA_DIR"),
    re.compile(r"\bplan-\d{2}\b", re.IGNORECASE),
    re.compile(r"\b(?:каталог|библиотек|фото|данн|план)\w*\s+владельца\b", re.IGNORECASE),
)
"""Признаки критерия на данных владельца. `plan-NN` — его планы в
`INTERIOR_DATA_DIR` (Н15: в репозитории их нет), остальное — как карточки
называют каталог, библиотеку моделей и фото владельца словами."""

SCANNED = ("Контракт", CRITERION)
"""Разделы, где названная служба — опора карточки (H-086). «Источник» — строка
шапки, «Заметки» и прочие разделы — ссылки, а не контракт."""

EXTERNAL_SERVICES: dict[str, re.Pattern[str]] = {
    "Caila": re.compile(r"\bcaila\b", re.IGNORECASE),
    "fal.ai": re.compile(r"\bfal\.ai\b", re.IGNORECASE),
    "OpenRouter": re.compile(r"\bopenrouter\b", re.IGNORECASE),
    "Ozon": re.compile(r"\bozon\b", re.IGNORECASE),
    "Wildberries": re.compile(r"\bwildberries\b", re.IGNORECASE),
    "Яндекс": re.compile(r"(?<![\w])(?:яндекс|yandex)", re.IGNORECASE),
}
"""Внешние службы, которыми пользуется проект, по имени: шлюз моделей, вырезка,
резервный маршрут шлюза, маркетплейсы, вход и метрика. Имя ловит и их адреса
(`caila.io`, `api.ozon.ru`), поэтому строка замера с адресом засчитывается
имени в контракте и наоборот."""

OWN_HOSTS = re.compile(
    r"^(?:localhost|127\.\d+\.\d+\.\d+|0\.0\.0\.0|(?:[\w-]+\.)*roomtie\.ru)$", re.IGNORECASE
)
"""Свои и локальные адреса: стенд, свой сервер. Его поведение проверяют тесты
продукта, а не замер чужой службы."""

URL_RE = re.compile(r"https?://([\w.-]+)", re.IGNORECASE)
DATE_RE = re.compile(r"\b\d{1,2}\.\d{1,2}\.\d{4}\b|\b\d{4}-\d{2}-\d{2}\b")
UNMEASURED = "не замерено"

HEADING_RE = check_card_quotes.HEADING_RE
implemented_tasks = check_card_quotes.implemented_tasks


@dataclass(frozen=True)
class Notice:
    """Карточка с критерием на данных владельца без допущений: путь, признак
    данных из критерия и пуст ли раздел (`True`) или его нет (`False`)."""

    where: str
    marker: str
    empty: bool

    def render(self) -> str:
        state = "раздел пуст" if self.empty else "раздела нет"
        return (
            f"{self.where}: критерий на данных владельца ({self.marker}), "
            f"«{SECTION}»: {state} — допущение записать с числом замера, снимком и датой "
            "либо пометить «не замерено» (tasks/TEMPLATE.md)"
        )


@dataclass(frozen=True)
class ServiceNotice:
    """Карточка называет внешнюю службу в контракте или критерии, а замера с
    датой у неё нет: путь, номер строки (с 1), служба (имя или хост)."""

    where: str
    line: int
    service: str

    def render(self) -> str:
        return (
            f"{self.where}:{self.line}: контракт стоит на внешней службе ({self.service}), "
            f"в «{SECTION}» нет строки о ней с замером и датой — что допускается "
            "(код ответа, бесплатность, заголовок, формат, предел), команда замера и дата "
            "(tasks/TEMPLATE.md; H-086, F-192)"
        )


def section_rows(text: str, name: str) -> list[tuple[int, str]] | None:
    """Строки раздела `name` с номерами (с 1) до следующего заголовка того же или
    более высокого уровня; `None` — раздела нет."""
    rows: list[tuple[int, str]] | None = None
    level = 0
    for number, line in enumerate(text.splitlines(), start=1):
        heading = HEADING_RE.match(line)
        if heading is not None:
            depth = len(heading.group(1))
            if rows is not None and depth <= level:
                return rows
            if rows is None and heading.group(2).strip() == name:
                rows, level = [], depth
            continue
        if rows is not None:
            rows.append((number, line))
    return rows


def section_lines(text: str, name: str) -> list[str] | None:
    """Строки раздела `name` до следующего заголовка того же или более высокого
    уровня; `None` — раздела нет."""
    rows = section_rows(text, name)
    return None if rows is None else [line for _, line in rows]


def services_in(line: str) -> list[str]:
    """Внешние службы строки: имена `EXTERNAL_SERVICES` и хосты адресов, которые
    ни одно имя не ловит и которые не свои (`OWN_HOSTS`)."""
    found = [name for name, pattern in EXTERNAL_SERVICES.items() if pattern.search(line)]
    for match in URL_RE.finditer(line):
        host = match.group(1).rstrip(".").lower()
        if OWN_HOSTS.match(host) or any(p.search(host) for p in EXTERNAL_SERVICES.values()):
            continue
        if host not in found:
            found.append(host)
    return found


def measured_row(line: str) -> bool:
    """Строка допущения с замером: есть дата замера, нет пометки «не замерено»,
    а у строки таблицы непуста вторая ячейка (замер)."""
    if UNMEASURED in line.lower() or DATE_RE.search(line) is None:
        return False
    stripped = line.strip()
    if stripped.startswith("|"):
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        return len(cells) > 1 and cells[1] not in ("", "—", "-", "–")
    return True


def unmeasured_services(text: str) -> list[tuple[int, str]]:
    """Службы из «Контракта» и «Критерия приёмки» без строки замера с датой в
    «Допущениях о данных»: номер строки первого упоминания и служба."""
    measured: set[str] = set()
    for line in section_lines(text, SECTION) or []:
        if measured_row(line):
            measured.update(services_in(line))
    missing: dict[str, int] = {}
    for name in SCANNED:
        for number, line in section_rows(text, name) or []:
            for service in services_in(line):
                if service not in measured and service not in missing:
                    missing[service] = number
    return sorted(((number, service) for service, number in missing.items()))


def has_assumptions(text: str) -> bool:
    """Раздел «Допущения о данных» есть и в нём хотя бы одна непустая строка."""
    lines = section_lines(text, SECTION)
    return lines is not None and any(line.strip() for line in lines)


def data_marker(text: str) -> str | None:
    """Первый признак данных владельца в «Критерии приёмки» или `None`."""
    lines = section_lines(text, CRITERION)
    if not lines:
        return None
    criterion = "\n".join(lines)
    for pattern in DATA_MARKERS:
        match = pattern.search(criterion)
        if match is not None:
            return match.group(0)
    return None


def check(
    root: Path = ROOT, done: set[str] | None = None, only: frozenset[str] | None = None
) -> list[Notice | ServiceNotice]:
    """Ошибки по несделанным карточкам. `done` — номера с коммитом реализации
    (`implemented_tasks`); `None` — неизвестно, T-карточки проверяются все.
    `only` — перечень карточек (`check_card_quotes.branch_cards`), `None` — все."""
    warnings: list[Notice | ServiceNotice] = []
    for _, path in check_card_quotes.open_cards(root, done, only):
        text = path.read_text(encoding="utf-8")
        where = path.relative_to(root).as_posix()
        marker = data_marker(text)
        if marker is not None and not has_assumptions(text):
            empty = section_lines(text, SECTION) is not None
            warnings.append(Notice(where, marker, empty))
        for number, service in unmeasured_services(text):
            warnings.append(ServiceNotice(where, number, service))
    return warnings


SUMMARY = (
    "допущения о данных: ошибок {count} — критерий на данных владельца без "
    "раздела «Допущения о данных» или контракт на внешней службе без строки замера "
    "с датой (H-086). Исполнителю: первым шагом замерить допущения на "
    "снимке данных, расхождение — находка F-NNN и вопрос владельцу до кода "
    "(docs/AGENT_PROTOCOL.md). Автору карточки: раздел по tasks/TEMPLATE.md (H-062, T-142)"
)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root", type=Path, default=ROOT, help="корень дерева (по умолчанию — своё)"
    )
    parser.add_argument(
        "--all", action="store_true", help="все несделанные карточки, а не только карточки ветки"
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    scope = check_card_quotes.all_cards() if args.all else check_card_quotes.branch_cards(root)
    print(scope.note)
    errors = check(root, implemented_tasks(root), scope.cards)
    for error in errors:
        print(error.render())
    if not errors:
        print(
            "допущения о данных: у каждой проверенной несделанной карточки с критерием на "
            "данных владельца есть раздел «Допущения о данных», у внешней службы в "
            "контракте — строка замера с датой"
        )
        return 0
    print("\n" + SUMMARY.format(count=len(errors)))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
