"""Путь, который называет несделанная карточка, проходит гигиену репозитория — иначе ошибка.

Задача H-064, из находки F-153. Карточка T-144 и ADR-0042 назвали артефактом
логотипы `.svg`, а `tools/check_secrets.py` запрещает любой `.svg` в дереве
(правило Н15: SVG проекта — план заказчика). Противоречие нашёл исполнитель
первым прогоном гигиены после переноса файлов, а не автор карточки при
постановке.

Что проверяется:

* несделанные карточки `tasks/T-XXX-*.md`, изменённые веткой, — тот же
  перечень и признак сделанности, что у `tools/check_card_quotes.py`
  (`branch_cards`: `git diff` от `merge-base` с `main`; коммит реализации
  `feat/fix(T-XXX)`). Момент действия — запись карточки (H-070); `--all` — все
  несделанные. H-карточки не проверяются: контракт H-064 называет только
  `T-*`, а артефакт харнесса — `tools/`, `tests/`, `.claude/`;
* пути в обратных кавычках из строки `**Артефакт:**` (с её продолжением до
  следующего поля, пустой строки или заголовка) и из раздела «Контракт»;
* каждый путь прогоняется через `check_secrets.check` — те же правила, что у
  шага гигиены `verify`: секреты, допуски `fixtures/`, `DATA_SUFFIXES` с
  принятыми исключениями `DATA_ALLOWED`. Путь без каталога верхнего уровня
  (`interfaces/api/...` — карточки пишут пути от пакета) проверяется ещё и с
  приставкой `src/interior/`: ошибка — только если гигиена отвергает
  обе формы, иначе принятый допуск, записанный от пакета, давал бы ложное.

Что путём файла не считается (не проверяется): текст с пробелом (команда,
фраза), адрес `://`, абсолютный путь, путь от переменной (`$…`, `%…%`,
`INTERIOR_DATA_DIR/…` и другая переменная окружения без `$`, `~/…`) — это
вне дерева, где данным и место; путь в каталоге, который гигиена дерева не
обходит (`check_secrets.SKIP_DIRS`: `var/`, `out/`…), — туда выгрузке писать
можно; каталог (`fixtures/plans`,
`static/img/` — гигиена смотрит файлы, а не каталоги: последний компонент без
расширения и не скрытый файл); цепочка атрибутов кода
(`bpy.ops.import_scene.gltf`).

Голое имя без каталога (`accounts.sqlite3`) берётся только из «Артефакта»:
в «Контракте» оно называет существующий файл там, где он живёт (сервер,
`INTERIOR_DATA_DIR`), и места в дереве не утверждает — класс F-153 это путь в
дереве. Артефакт же по определению кладётся в дерево.

Допуск оговорён, если карточка упоминает `DATA_ALLOWED` либо ссылается на
находку `F-NNN` или ADR (`ADR-NNNN`, `docs/adr/NNNN-…`), запись которой
упоминает `DATA_ALLOWED` — то есть допуск в проверке уже обсуждён и записан.
Тогда ошибок по карточке нет.

Нарушение — **ошибка** с карточкой, путём и правилом гигиены (код возврата 1):
так решил разбор предупреждений H-070 по решению владельца 29.11.2026. Карточка,
сознательно ждущая решения владельца о допуске, ссылается на находку или ADR,
где вопрос записан со словом `DATA_ALLOWED`. Менять `DATA_SUFFIXES`/`DATA_ALLOWED`
— по-прежнему решение владельца (Н15, границы мандата H-064).

Запуск: `python tools/check_card_paths.py [--root PATH] [--all]`. В `verify`
отдельного шага нет: ошибки печатает шаг «цитаты карточек привязаны к
коду» (`tools/check_card_quotes.py` вызывает `check` этого модуля, как и
`check_card_data` из H-062) — `tasks.py` во время H-064 правила параллельная
H-058. Только stdlib.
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
import check_secrets  # noqa: E402
import findings  # noqa: E402

CONTRACT = ("Контракт",)
ALLOWANCE = "DATA_ALLOWED"
PACKAGE_PREFIX = "src/interior/"
"""Карточки пишут пути от пакета (`domain/catalog.py`, `interfaces/api/...`)."""

ARTEFACT_RE = re.compile(r"^\*\*Артефакт:\*\*")
FIELD_RE = re.compile(r"^\*\*[^*]+:\*\*")
CODE_RE = re.compile(r"`([^`\n]+)`")
OUTSIDE_RE = re.compile(r"^(?:[$%~/\\]|[A-Za-z]:[\\/]|[A-Z][A-Z0-9]*_[A-Z0-9_]+(?:/|$))")
"""Начало пути вне дерева: переменная, домашний каталог, абсолютный путь,
каталог из переменной окружения без `$` (`INTERIOR_DATA_DIR/…`,
`INTERIOR_BACKUP_DIR/…`)."""
FINDING_REF_RE = re.compile(r"\bF-(\d{3})\b")
ADR_REF_RE = re.compile(r"\bADR-(\d{4})\b|docs/adr/(\d{4})-")

open_cards = check_card_quotes.open_cards
implemented_tasks = check_card_quotes.implemented_tasks


@dataclass(frozen=True)
class Notice:
    """Путь из несделанной карточки, который отвергла бы гигиена: карточка,
    путь и правило гигиены (текст `check_secrets.Problem.message`)."""

    card: str
    path: str
    rule: str

    def render(self) -> str:
        return (
            f"{self.card}: путь `{self.path}` отвергла бы гигиена "
            f"(tools/check_secrets.py): {self.rule}"
        )


def artefact_text(text: str) -> str:
    """Строка `**Артефакт:**` с продолжением до следующего поля, пустой строки
    или заголовка."""
    collected: list[str] = []
    inside = False
    for line in text.splitlines():
        if inside:
            if not line.strip() or FIELD_RE.match(line) or check_card_quotes.HEADING_RE.match(line):
                break
            collected.append(line)
        elif ARTEFACT_RE.match(line):
            inside = True
            collected.append(line)
    return "\n".join(collected)


def section_text(text: str, sections: tuple[str, ...] = CONTRACT) -> str:
    """Текст разделов `sections` до следующего заголовка того же или более
    высокого уровня."""
    collected: list[str] = []
    level = 0
    inside = False
    for line in text.splitlines():
        heading = check_card_quotes.HEADING_RE.match(line)
        if heading is not None:
            depth = len(heading.group(1))
            if inside and depth <= level:
                inside = False
            if heading.group(2).strip() in sections:
                inside, level = True, depth
            continue
        if inside:
            collected.append(line)
    return "\n".join(collected)


def is_path(token: str, *, bare: bool) -> bool:
    """Токен в кавычках похож на путь к файлу в дереве (см. «что путём файла не
    считается»). `bare` — принимать ли имя без каталога."""
    if not token or any(char.isspace() for char in token) or "://" in token:
        return False
    if OUTSIDE_RE.match(token) or token.endswith("/"):
        return False
    if "/" not in token and not bare:
        return False
    first = token.split("/", 1)[0]
    if "/" in token and first in check_secrets.SKIP_DIRS:
        return False
    name = token.rsplit("/", 1)[-1]
    if not name.startswith(".") and "." not in name:
        return False
    parts = name.split(".")
    return not ("/" not in token and len(parts) > 2 and all(p.isidentifier() for p in parts))


def card_paths(text: str) -> list[str]:
    """Пути из «Артефакта» (и голые имена) и «Контракта» (только с каталогом) в
    порядке появления, без повторов."""
    found: list[str] = []
    for chunk, bare in ((artefact_text(text), True), (section_text(text), False)):
        for match in CODE_RE.finditer(chunk):
            token = match.group(1).strip()
            if is_path(token, bare=bare) and token not in found:
                found.append(token)
    return found


def hygiene_rule(path: str) -> str | None:
    """Правило гигиены, которое отвергло бы путь, или `None`. Путь от пакета
    отвергнут, только если отвергнута и форма с приставкой `src/interior/`."""
    problems = check_secrets.check([path])
    if not problems:
        return None
    top = path.split("/", 1)[0]
    from_package = "/" in path and top not in ("src", "tests", "tools", "docs", "fixtures")
    if from_package and not check_secrets.check([PACKAGE_PREFIX + path]):
        return None
    return problems[0].message


def _finding_records(root: Path) -> dict[str, str]:
    """Записи всех частей журнала находок (H-153): допуск может лежать в
    записи закрытой части."""
    return findings.records(root)


def _adr_text(root: Path, number: str) -> str:
    folder = root / "docs" / "adr"
    if not folder.is_dir():
        return ""
    return "\n".join(
        path.read_text(encoding="utf-8") for path in sorted(folder.glob(f"{number}-*.md"))
    )


def has_allowance(text: str, root: Path, findings: dict[str, str] | None = None) -> bool:
    """Карточка оговаривает допуск: упоминает `DATA_ALLOWED` или ссылается на
    находку/ADR, запись которой его упоминает."""
    if ALLOWANCE in text:
        return True
    records = _finding_records(root) if findings is None else findings
    for match in FINDING_REF_RE.finditer(text):
        if ALLOWANCE in records.get(match.group(1), ""):
            return True
    for match in ADR_REF_RE.finditer(text):
        if ALLOWANCE in _adr_text(root, match.group(1) or match.group(2)):
            return True
    return False


def check(
    root: Path = ROOT, done: set[str] | None = None, only: frozenset[str] | None = None
) -> list[Notice]:
    """Ошибки по несделанным T-карточкам. `done` — номера с коммитом реализации
    (`implemented_tasks`); `None` — неизвестно, проверяются все. `only` — перечень
    карточек (`check_card_quotes.branch_cards`), `None` — все."""
    warnings: list[Notice] = []
    findings: dict[str, str] | None = None
    for number, path in open_cards(root, done, only):
        if not number.startswith("T-"):
            continue
        text = path.read_text(encoding="utf-8")
        rejected = [
            (candidate, rule)
            for candidate in card_paths(text)
            if (rule := hygiene_rule(candidate)) is not None
        ]
        if not rejected:
            continue
        if findings is None:
            findings = _finding_records(root)
        if has_allowance(text, root, findings):
            continue
        relative = path.relative_to(root).as_posix()
        warnings.extend(Notice(relative, candidate, rule) for candidate, rule in rejected)
    return warnings


SUMMARY = (
    "пути карточек: ошибок {count} — несделанная карточка называет путь, который "
    "отвергла бы гигиена репозитория. Автору карточки: сменить путь, вынести данные в "
    "INTERIOR_DATA_DIR или оговорить допуск (DATA_ALLOWED в tools/check_secrets.py — "
    "решение владельца, Н15) до исполнения. Исполнителю: не класть файл молча — "
    "противоречие карточки и гигиены вопрос владельцу (H-064, F-153)"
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
            "пути карточек: каждый путь из «Артефакта» и «Контракта» проверенных "
            "несделанных карточек проходит гигиену репозитория или допуск оговорён"
        )
        return 0
    print("\n" + SUMMARY.format(count=len(errors)))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
