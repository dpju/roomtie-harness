"""Журнал находок: одна запись — один файл (H-190), одно место, откуда его читают все.

Журнал был одним файлом `docs/FINDINGS.md`, куда каждая ветка дописывала запись
в конец. Две ветки, дописавшие по записи, сливались с конфликтом всегда: обе
вставляли в одно место (F-272 — возврат PRD-015 из QA). Решение владельца
16.12.2026 — запись на файл, по образцу `docs/handoff/`. `merge=union`
отклонён: он молча склеивает две правки одной строки. Устройство:

* **запись** — файл `docs/findings/F-NNN.md`: заголовок `## F-NNN. …` и поля
  формы, ровно одно поле «Статус». Номер даёт доска (`board.py reserve F`), имя
  файла по номеру уникально, поэтому две ветки с новыми записями сливаются без
  конфликта по построению. Правка статуса — в файле записи;
* **шапка** `docs/FINDINGS.md` — правило Н13 и форма записи, без записей:
  общего журнала, куда дописывают в конец, больше нет. Запись в шапке —
  ошибка `check` с командой `split` (ветка, начатая до H-190, дописала по-старому);
* **архив** `docs/FINDINGS-<n>.md` — записи до F-`ARCHIVE_LAST`, закрытые части
  H-153, заморожены как есть: в них ссылаются неизменяемые записи хендоффа
  (H-021), история правок записи цела, а новых записей архив не принимает
  (запись с номером больше `ARCHIVE_LAST` — ошибка `check`). Статус старой
  записи правится на месте, в её части: точечная правка разных записей
  слиянию не мешает.

Сводного файла нет и в репозиторий он не коммитится (коммит генератором снова
сделал бы его горячим): сводный список печатает `list`. Читатели журнала —
выдача номера `board.py reserve F`, сверка ссылок, раздел «Открытые находки»
`state`, допуски карточек, нестабильные тесты очереди — берут записи отсюда,
по архиву и каталогу записей, а не по пути `docs/FINDINGS.md`.

Ссылка вида `[F-138](../FINDINGS-2.md)` ведёт в файл, где запись лежит: цель
правит `relink` (относительно файла со ссылкой), неверную цель ловит
`tools/check_references.py`. Записи хендоффа (`docs/handoff/`) неизменяемы
(H-021) — их ссылки описывают журнал на свой день и не правятся.

`check` (шаг `verify`): форма каталога записей (`form_problems`) и запас
архива до предела гигиены (`headroom_problems`).

```
python tools/findings.py check
python tools/findings.py list
python tools/findings.py split     # записи из шапки — в файлы, затем relink
python tools/findings.py relink
```
"""

from __future__ import annotations

import argparse
import posixpath
import re
import sys
from pathlib import Path

DOCS_DIR = "docs"
ACTIVE_NAME = "FINDINGS.md"
ACTIVE = f"{DOCS_DIR}/{ACTIVE_NAME}"
"""Шапка журнала: правило и форма записи; записей не держит (H-190)."""

RECORDS_DIR = f"{DOCS_DIR}/findings"
"""Каталог записей: `F-NNN.md`, одна запись на файл (H-190)."""

RECORD_NAME_RE = re.compile(r"^F-(\d{3})\.md$")

PART_NAME_RE = re.compile(r"^FINDINGS-(\d+)\.md$")
"""Имя закрытой части архива в `docs/`: `FINDINGS-1.md`, `FINDINGS-2.md`."""

ARCHIVE_LAST = 166
"""Наибольший номер в архиве на день перевода журнала (H-190): F-167 и
дальше лежали в `docs/FINDINGS.md` и перенесены в `docs/findings/`."""

HEADING_RE = re.compile(r"^[ \t]*##[ \t]+F-(\d{3})\b", re.MULTILINE)
"""Заголовок записи `## F-NNN.`; строка формы `## F-NNN.` (буквы) не подходит."""

STATUS_RE = re.compile(r"^\*\*Статус:\*\*", re.MULTILINE)
"""Поле «Статус» записи: ровно одно на запись (H-190)."""

LINK_RE = re.compile(
    r"\[F-(\d{3})\]\(((?:\.{1,2}/)*(?:[\w.-]+/)*)((?:FINDINGS(?:-\d+)?|F-\d{3})\.md)(#[^()\s]*)?\)"
)
"""Ссылка на запись журнала: подпись `F-NNN`, цель — файл журнала.

Группы: номер, каталог цели (относительно файла со ссылкой), имя файла, якорь."""

MD_LINK_RE = re.compile(r"(\]\()([^()\s]+)(\))")
"""Цель markdown-ссылки — для сдвига относительных путей записи в подкаталог."""

LINK_SKIP = ("docs/handoff/",)
"""Где ссылки не правятся и не проверяются: записи хендоффа неизменяемы (H-021)."""

HEADROOM_SHARE = 0.10
"""Запас до предела гигиены, при котором `check` требует разделить файл.

Карточка H-153: предупреждение за 10 % до отказа. После H-190 растут только
части архива — правками статусов; запись на файл до предела не дорастает."""


class JournalError(Exception):
    """Перенести записи нельзя — причина в тексте."""


def part_number(name: str) -> int | None:
    """Номер закрытой части по имени файла; не часть — `None`."""
    match = PART_NAME_RE.match(name)
    return int(match.group(1)) if match else None


def record_number(name: str) -> int | None:
    """Номер записи по имени файла `F-NNN.md`; не запись — `None`."""
    match = RECORD_NAME_RE.match(name)
    return int(match.group(1)) if match else None


def is_journal_name(name: str) -> bool:
    """Имя файла в `docs/` — файл журнала: шапка или часть архива."""
    return name == ACTIVE_NAME or part_number(name) is not None


def is_journal_path(path: str) -> bool:
    """Путь от корня — файл журнала: шапка, часть архива или запись."""
    folder, _, name = path.replace("\\", "/").rpartition("/")
    if folder == RECORDS_DIR:
        return record_number(name) is not None
    return folder == DOCS_DIR and is_journal_name(name)


def sort_names(names: list[str]) -> list[str]:
    """Имена файлов журнала в `docs/`: части архива по номеру, шапка последней."""
    parts = sorted((part_number(name), name) for name in names if part_number(name) is not None)
    ordered = [name for _, name in parts]
    if ACTIVE_NAME in names:
        ordered.append(ACTIVE_NAME)
    return ordered


def record_files(root: Path) -> list[Path]:
    """Файлы каталога записей по номеру; файлы не по форме имени — в конце."""
    folder = root / RECORDS_DIR
    if not folder.is_dir():
        return []
    files = [path for path in folder.iterdir() if path.is_file()]
    return sorted(files, key=lambda path: (record_number(path.name) is None, path.name))


def journal_files(root: Path) -> list[Path]:
    """Файлы журнала: части архива по номеру, шапка, затем записи по номеру."""
    folder = root / DOCS_DIR
    if not folder.is_dir():
        return []
    names = [path.name for path in folder.iterdir() if path.is_file()]
    in_docs = [folder / name for name in sort_names([n for n in names if is_journal_name(n)])]
    records = [path for path in record_files(root) if record_number(path.name) is not None]
    return in_docs + records


def relative(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def read_journal(root: Path) -> list[tuple[str, str]]:
    """Пары «путь от корня, текст» всех файлов журнала по порядку."""
    return [
        (relative(root, path), path.read_text(encoding="utf-8")) for path in journal_files(root)
    ]


def journal_text(root: Path) -> str:
    """Весь журнал одним текстом — для разбора, которому файлы безразличны."""
    return "\n".join(text for _, text in read_journal(root))


def numbers_in_text(text: str) -> set[int]:
    return {int(match.group(1)) for match in HEADING_RE.finditer(text)}


def numbers(root: Path) -> set[int]:
    """Номера записей журнала дерева `root`: заголовки и имена файлов записей.

    Имя считается и без заголовка: файл, заведённый под номер доски, номер
    уже занял, даже если запись ещё не дописана."""
    found: set[int] = set()
    for _, text in read_journal(root):
        found |= numbers_in_text(text)
    found |= {n for n in (record_number(p.name) for p in record_files(root)) if n is not None}
    return found


def records_in_text(text: str) -> dict[str, str]:
    """Записи одного файла: `NNN` → текст от заголовка до следующего заголовка."""
    heads = list(HEADING_RE.finditer(text))
    records: dict[str, str] = {}
    for index, head in enumerate(heads):
        end = heads[index + 1].start() if index + 1 < len(heads) else len(text)
        records[head.group(1)] = text[head.start() : end]
    return records


def records(root: Path) -> dict[str, str]:
    """Записи всего журнала: `NNN` → текст записи."""
    found: dict[str, str] = {}
    for _, text in read_journal(root):
        found.update(records_in_text(text))
    return found


def places(root: Path) -> dict[str, str]:
    """`NNN` → путь от корня файла, где стоит запись (`docs/findings/F-272.md`)."""
    found: dict[str, str] = {}
    for rel, text in read_journal(root):
        for number in numbers_in_text(text):
            found[f"{number:03d}"] = rel
    return found


def _resolve(source: str, target: str) -> str:
    """Цель ссылки от корня: путь `target` относительно файла `source`."""
    return posixpath.normpath(posixpath.join(posixpath.dirname(source), target))


def _target(source: str, home: str) -> str:
    """Относительный путь из файла `source` к файлу `home` (оба — от корня)."""
    return posixpath.relpath(home, posixpath.dirname(source) or ".")


def misplaced_links(line: str, where: dict[str, str], source: str) -> list[tuple[str, str]]:
    """Ссылки строки файла `source` на запись не в том файле: «ссылка, файл записи».

    Ссылка на номер, которого нет в журнале, сюда не попадает — её ловит
    сверка номеров `check_references`."""
    wrong: list[tuple[str, str]] = []
    for match in LINK_RE.finditer(line):
        home = where.get(match.group(1))
        if home is not None and _resolve(source, match.group(2) + match.group(3)) != home:
            wrong.append((match.group(0), home))
    return wrong


def relink_text(text: str, where: dict[str, str], source: str) -> str:
    """Текст файла `source`, где каждая ссылка `[F-NNN](…)` ведёт в файл записи."""

    def fix(match: re.Match[str]) -> str:
        home = where.get(match.group(1))
        if home is None or _resolve(source, match.group(2) + match.group(3)) == home:
            return match.group(0)
        # Якорь в прежний общий файл в файле записи не нужен: запись — весь файл.
        return f"[F-{match.group(1)}]({_target(source, home)})"

    return LINK_RE.sub(fix, text)


def link_files(root: Path) -> list[Path]:
    """Документы, где ищутся ссылки на записи: те же, что сверяет
    `check_references` (`docs/`, `product/`, `tasks/`, корневые), без `LINK_SKIP`."""
    found: list[Path] = []
    for folder, pattern in ((DOCS_DIR, "**/*.md"), ("product", "**/*.md"), ("tasks", "*.md")):
        if (root / folder).is_dir():
            found.extend(sorted((root / folder).glob(pattern)))
    found.extend(root / name for name in ("CLAUDE.md", "AGENTS.md", "README.md"))
    return [
        path for path in found if path.is_file() and not relative(root, path).startswith(LINK_SKIP)
    ]


def relink(root: Path) -> list[str]:
    """Переписать цели ссылок на записи по месту записей; вернуть изменённые пути."""
    where = places(root)
    changed: list[str] = []
    for path in link_files(root):
        text = path.read_text(encoding="utf-8")
        fixed = relink_text(text, where, relative(root, path))
        if fixed != text:
            path.write_text(fixed, encoding="utf-8", newline="\n")
            changed.append(relative(root, path))
    return changed


def shift_links(text: str) -> str:
    """Относительные цели ссылок записи — на каталог ниже (`docs/` → `docs/findings/`).

    Записи ссылаются от `docs/` (`adr/…`, `../tools/…`); перенос в подкаталог
    без сдвига сломал бы их. Адреса, якоря и абсолютные пути не трогаются."""

    def fix(match: re.Match[str]) -> str:
        target = match.group(2)
        if target.startswith(("#", "/")) or "://" in target or target.startswith("mailto:"):
            return match.group(0)
        return f"{match.group(1)}../{target}{match.group(3)}"

    return MD_LINK_RE.sub(fix, text)


def record_body(text: str) -> str:
    """Текст записи без разделителя `---` и пустых строк в конце."""
    body = text.rstrip()
    while body.endswith("---"):
        body = body[: -len("---")].rstrip()
    return body + "\n"


def split(root: Path) -> list[Path]:
    """Записи из шапки `docs/FINDINGS.md` — в файлы `docs/findings/F-NNN.md`.

    Запись переносится дословно, кроме сдвига относительных ссылок
    (`shift_links`); в шапке остаётся текст до первой записи. Файл записи уже
    есть — `JournalError`, ничего не тронуто. Возвращает созданные файлы."""
    active = root / ACTIVE
    if not active.is_file():
        raise JournalError(f"{ACTIVE} нет")
    text = active.read_text(encoding="utf-8")
    found = records_in_text(text)
    if not found:
        return []
    targets = {number: root / RECORDS_DIR / f"F-{number}.md" for number in found}
    taken = sorted(
        rel for rel in (relative(root, p) for p in targets.values()) if Path(root, rel).exists()
    )
    if taken:
        raise JournalError(f"файлы записей уже есть: {', '.join(taken)} — перенос не начат")
    (root / RECORDS_DIR).mkdir(parents=True, exist_ok=True)
    for number, record in found.items():
        targets[number].write_text(shift_links(record_body(record)), encoding="utf-8", newline="\n")
    first = HEADING_RE.search(text)
    assert first is not None  # записи есть — заголовок есть
    active.write_text(text[: first.start()].rstrip() + "\n", encoding="utf-8", newline="\n")
    return [targets[number] for number in sorted(found)]


def form_problems(root: Path) -> list[str]:
    """Нарушения формы журнала «одна запись — один файл» (H-190).

    Каждая проверка держит отсутствие общего файла, куда дописывают в конец:
    запись в шапке, новая запись в архиве, файл каталога не с одной записью."""
    problems: list[str] = []
    active = root / ACTIVE
    if active.is_file():
        inside = sorted(numbers_in_text(active.read_text(encoding="utf-8")))
        if inside:
            listed = ", ".join(f"F-{n:03d}" for n in inside)
            problems.append(
                f"{ACTIVE}: записи {listed} в шапке — запись пишется файлом "
                f"{RECORDS_DIR}/F-NNN.md; перенести: python tools/findings.py split"
            )
    for path in journal_files(root):
        if part_number(path.name) is None:
            continue
        late = sorted(
            n for n in numbers_in_text(path.read_text(encoding="utf-8")) if n > ARCHIVE_LAST
        )
        if late:
            listed = ", ".join(f"F-{n:03d}" for n in late)
            problems.append(
                f"{relative(root, path)}: записи {listed} в архиве (он закрыт на "
                f"F-{ARCHIVE_LAST}) — запись пишется файлом {RECORDS_DIR}/F-NNN.md"
            )
    for path in record_files(root):
        rel = relative(root, path)
        number = record_number(path.name)
        if number is None:
            problems.append(f"{rel}: в {RECORDS_DIR}/ только записи F-NNN.md")
            continue
        text = path.read_text(encoding="utf-8")
        heads = [int(match.group(1)) for match in HEADING_RE.finditer(text)]
        if heads != [number]:
            got = ", ".join(f"F-{n:03d}" for n in heads) or "нет"
            problems.append(
                f"{rel}: ровно одна запись ## F-{number:03d} по имени файла, заголовки: {got}"
            )
        statuses = len(STATUS_RE.findall(text))
        if statuses != 1:
            problems.append(f"{rel}: полей «Статус» {statuses}, нужно ровно одно")
    return problems


def _hygiene_limit() -> int:
    """Предел гигиены `check_secrets.MAX_TRACKED_BYTES` — один, в гигиене (Н16).

    Модуль грузится по требованию: выдача номера доской запаса не считает."""
    tools = str(Path(__file__).resolve().parent)
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import check_secrets  # по требованию, см. docstring

    return int(check_secrets.MAX_TRACKED_BYTES)


def headroom_limit() -> int:
    """Размер, с которого файл журнала у предела: предел гигиены минус запас."""
    return int(_hygiene_limit() * (1 - HEADROOM_SHARE))


def headroom_problems(root: Path) -> list[str]:
    """Файлы журнала у предела гигиены ближе `HEADROOM_SHARE`; номер в двух файлах."""
    limit = headroom_limit()
    problems: list[str] = []
    for path in journal_files(root):
        size = path.stat().st_size
        if size > limit:
            problems.append(
                f"{relative(root, path)}: {size} байт — до предела гигиены "
                f"{_hygiene_limit()} меньше {HEADROOM_SHARE:.0%}: раздели часть архива на "
                "две вручную, записи дословно (H-153)"
            )
    duplicates = _duplicates(root)
    if duplicates:
        problems.append(
            "номер записи стоит в журнале дважды: "
            + ", ".join(f"F-{number} ({', '.join(where)})" for number, where in duplicates)
        )
    return problems


def _duplicates(root: Path) -> list[tuple[str, list[str]]]:
    """Номера, чей заголовок стоит в разных файлах: след сбоя переноса."""
    seen: dict[str, list[str]] = {}
    for rel, text in read_journal(root):
        for number in {f"{n:03d}" for n in numbers_in_text(text)}:
            seen.setdefault(number, []).append(rel)
    return sorted((number, where) for number, where in seen.items() if len(where) > 1)


def summary(root: Path) -> list[str]:
    """Сводный список журнала по номеру: «F-NNN. заголовок — статус (файл)»."""
    where = places(root)
    lines: list[str] = []
    for number, text in sorted(records(root).items()):
        head = text.splitlines()[0].strip().lstrip("#").strip()
        status = next(
            (
                line[len("**Статус:**") :].strip()
                for line in text.splitlines()
                if STATUS_RE.match(line)
            ),
            "статуса нет",
        )
        lines.append(f"{head} — {status} ({where[number]})")
    return lines


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(description="Журнал находок: запись на файл (H-190).")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="форма каталога записей и запас архива")
    commands.add_parser("list", help="сводный список записей по номеру")
    commands.add_parser("split", help="записи из шапки docs/FINDINGS.md — в файлы")
    commands.add_parser("relink", help="ссылки [F-NNN](…) — в файл, где стоит запись")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args(argv)
    root: Path = args.root
    if args.command == "check":
        problems = form_problems(root) + headroom_problems(root)
        for problem in problems:
            print(problem)
        if problems:
            print(f"журнал находок: проблем {len(problems)}")
            return 1
        print(
            f"журнал находок: записей в {RECORDS_DIR}/ {len(record_files(root))}, "
            "форма и запас архива в порядке"
        )
        return 0
    if args.command == "list":
        print("\n".join(summary(root)) or "записей нет")
        return 0
    if args.command == "relink":
        changed = relink(root)
        print("\n".join(changed) if changed else "ссылки на записи ведут в свои файлы")
        return 0
    try:
        created = split(root)
    except JournalError as error:
        print(f"split: {error}", file=sys.stderr)
        return 2
    print(f"записей перенесено в {RECORDS_DIR}/: {len(created)}")
    changed = relink(root)
    if changed:
        print(f"ссылки на перенесённые записи исправлены: {len(changed)} файлов")
    return 0


if __name__ == "__main__":
    sys.exit(main())
