"""Журнал идей харнесса: одна идея — один файл (H-190).

Журнал был таблицей `docs/harness-ideas.md`, куда каждая сессия дописывала
строку в конец, — тот же класс, что журнал находок до H-190: две ветки с
новыми строками сливались с конфликтом (F-272). Решение владельца 16.12.2026 —
общий журнал, куда только дописывают, переводится на файл на запись.

* **идея** — файл `docs/harness-ideas/ГГГГ-ММ-ДД-<slug>.md`: поля «Дата»,
  «Идея», «Откуда», «Карточка», каждое ровно один раз; дата поля — дата имени.
  Номера у идеи нет и доска его не выдаёт: имя из даты и смыслового `slug`
  (латиница, цифры, дефис) уникально без раздатчика, порядок по имени —
  порядок внесения, а совпадение имён двух веток git покажет конфликтом
  добавления, а не склеит молча;
* **шапка** `docs/harness-ideas.md` — правило и форма, строк идей не держит.
  Строка таблицы в шапке — ошибка `check`.

Идея, ставшая карточкой, получает номер `H-NNN` в поле «Карточка»; файл не
удаляется (правило H-072). Сводный список печатает `list`; сводного файла в
репозитории нет.

```
python tools/harness_ideas.py check
python tools/harness_ideas.py list
```
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

HEADER = "docs/harness-ideas.md"
IDEAS_DIR = "docs/harness-ideas"

NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-[a-z0-9]+(?:-[a-z0-9]+)*\.md$")
FIELDS = ("Дата", "Идея", "Откуда", "Карточка")
"""Поля идеи — столбцы прежней таблицы, каждое ровно один раз."""

ROW_RE = re.compile(r"^\|\s*\d{4}-\d{2}-\d{2}\s*\|", re.MULTILINE)
"""Строка идеи прежней таблицы: в шапке её быть не должно."""


def field_re(name: str) -> re.Pattern[str]:
    return re.compile(rf"^\*\*{name}:\*\*[ \t]*(.*)$", re.MULTILINE)


def idea_files(root: Path) -> list[Path]:
    folder = root / IDEAS_DIR
    return sorted(path for path in folder.iterdir() if path.is_file()) if folder.is_dir() else []


def fields(text: str) -> dict[str, list[str]]:
    """Поле → значения в тексте идеи (значение — первая строка поля)."""
    return {name: [m.group(1).strip() for m in field_re(name).finditer(text)] for name in FIELDS}


def problems(root: Path) -> list[str]:
    """Нарушения формы «одна идея — один файл» и строки идей в шапке."""
    found: list[str] = []
    header = root / HEADER
    if header.is_file() and ROW_RE.search(header.read_text(encoding="utf-8")):
        found.append(
            f"{HEADER}: строка идеи в шапке — идея пишется файлом "
            f"{IDEAS_DIR}/ГГГГ-ММ-ДД-<slug>.md (H-190)"
        )
    for path in idea_files(root):
        rel = path.relative_to(root).as_posix()
        name = NAME_RE.match(path.name)
        if name is None:
            found.append(f"{rel}: имя не по форме ГГГГ-ММ-ДД-<slug>.md (латиница, цифры, дефис)")
            continue
        values = fields(path.read_text(encoding="utf-8"))
        for field, got in values.items():
            if len(got) != 1:
                found.append(f"{rel}: полей «{field}» {len(got)}, нужно ровно одно")
        if values["Дата"] and values["Дата"][0] != name.group(1):
            found.append(f"{rel}: «Дата» {values['Дата'][0]} не совпадает с датой имени")
    return found


def summary(root: Path) -> list[str]:
    """Сводный список: «дата — идея (карточка)», по порядку имён."""
    lines: list[str] = []
    for path in idea_files(root):
        values = fields(path.read_text(encoding="utf-8"))
        date = next(iter(values["Дата"]), "?")
        idea = next(iter(values["Идея"]), "?")
        card = next(iter(values["Карточка"]), "—") or "—"
        lines.append(f"{date} — {idea} (карточка: {card}; {path.name})")
    return lines


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(description="Журнал идей харнесса: идея на файл (H-190).")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="форма каталога идей и шапки")
    commands.add_parser("list", help="сводный список идей")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args(argv)
    root: Path = args.root
    if args.command == "list":
        print("\n".join(summary(root)) or "идей нет")
        return 0
    found = problems(root)
    for problem in found:
        print(problem)
    if found:
        print(f"журнал идей: проблем {len(found)}")
        return 1
    print(f"журнал идей: файлов {len(idea_files(root))}, форма в порядке")
    return 0


if __name__ == "__main__":
    sys.exit(main())
