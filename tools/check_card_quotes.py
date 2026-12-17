"""Цитата карточки с названным источником привязана к коду — иначе ошибка (карточки ветки).

Задача H-023, из находок F-066 и F-068; место и момент проверки — H-070.
Карточки T-077 и T-080 цитировали строки отчёта, которых код не печатает
(вопрос «пятно места на 2 см внутри стены») или печатает в другом разделе
(«дверь O08: направление открывания не задано» стоит в «неполноте ведомости»,
а не среди вопросов плана). Обе цитаты сняты по памяти, не по выводу прогона, и
исполнитель мог либо «сохранить» несуществующий текст, добавив его, либо
положить строку не туда. Цитата в карточке — подсказка того же рода, что
`file:line`: перед реализацией её ищут в коде, расхождение — находка, не правка
под цитату.

Что проверяется:

* карточки, **изменённые веткой**: `tasks/T-XXX-*.md` и `tasks/H-NNN-*.md` из
  `git diff` от `merge-base` с `main` до рабочего дерева плюс неотслеживаемые
  (тот же перечень, что у выбора уровня `tasks.changed_paths`, H-054). Момент
  действия — запись карточки: её автор в своей ветке и исправляет. Карточки, не
  тронутые веткой, — сданные, отложенные, чужие в очереди — не проверяются
  (H-070: 34 предупреждения о них печатались в каждом `verify`, и по ним никто
  не действовал). Дерево на `main`, нет git или `merge-base` — карточек ветки
  нет, о чём печатается строка. `--all` — все несделанные карточки (разбор);
* из них — **несделанные**: H-карточка, пока её `**Статус:**` не начинается с
  «готово» или «предложение» (конечные статусы `tasks/H-TEMPLATE.md`);
  T-карточка — пока в истории git нет коммита реализации `feat/fix(T-XXX)` (тот
  же признак, что у `tools/check_handoff.py` и `python tasks.py state`);
* фразы в «ёлочках» из разделов «Контракт» и «Критерий приёмки», в абзаце
  которых **назван источник** (`tasks/TEMPLATE.md`): существующий тест
  (`tests/…::test_…` или `test_…`, определённый в `tests/`) — случай F-066 — или
  прогон (слово «прогон» в абзаце) — случай F-068. Цитата без источника —
  описание нового текста, «ориентир, не критерий» по шаблону: её исполнитель
  ищет в коде сам (протокол), машине сверять не с чем. Тест, которого в
  `tests/` ещё нет, — тест самой карточки («тесты новые»), не источник;
* фраза ищется в `src/`, `tests/` и `tools/` — текст отчёта печатает `src/`,
  закрепляет `tests/`, сообщения проверок и хуков живут в `tools/`. Документы
  (`docs/`, `tasks/`, `product/`) в корпус не входят намеренно: F-060 передала
  несуществующий вопрос карточке T-077 именно через `docs/FINDINGS.md`;
* сравнение после нормализации: пробелы и переносы схлопнуты (карточки
  переносят длинные строки), регистр не различается, обратные кавычки сняты;
  подстановки «<…>», «…», «...» и одиночные заглавные латинские буквы («W»,
  «N» — поля f-строк) режут цитату на фрагменты, ищется каждый фрагмент
  длиной от трёх слов, фрагменты короче пропускаются;
* цитата короче трёх слов (слово — токен с буквой; «6 из 12» — одно слово) не
  проверяется: отсечение ложных срабатываний по контракту карточки.

Ненайденная цитата с источником — **ошибка** (код возврата 1) с карточкой и
строкой открывающей «ёлочки»: автор карточки сверяет цитату с тестом или
текущим выводом прогона и правит её либо записывает находку.

Запуск: `python tools/check_card_quotes.py [--root PATH] [--all]` (шаг
`verify` «цитаты карточек привязаны к коду»). Тот же шаг и с тем же перечнем
карточек исполняет `tools/check_card_data.py` (H-062: критерий на данных
владельца без раздела «Допущения о данных») и `tools/check_card_paths.py`
(H-064: путь из карточки, который отвергла бы гигиена) — тоже ошибками (H-070);
`tools/check_card_wire.py` (H-076: карточка «готово» на записанных ответах, а
тесты артефакта — на предполагаемых) — предупреждением.
Только stdlib; регулярное выражение коммита реализации — из `check_handoff`.
"""

from __future__ import annotations

import argparse
import bisect
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

import check_handoff  # noqa: E402

TASKS = "tasks"
CORPUS_DIRS = ("src", "tests", "tools")
CORPUS_SUFFIXES = (".py", ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".html", ".j2")
SECTIONS = ("Контракт", "Критерий приёмки")
"""Разделы карточки, где цитата — утверждение о тексте, который печатает код.
«Заметки» и «Анкеры» — пояснения, там цитаты не проверяются."""
MIN_WORDS = 3
TERMINAL_STATUSES = ("готово", "предложение")
"""Конечные статусы H-карточки по `tasks/H-TEMPLATE.md`; «в очереди», «в работе»,
«ждёт …» — карточка ещё не исполнена, цитаты в ней проверяются."""

CARD_RE = re.compile(r"^([TH]-\d{3})-.*\.md$")
STATUS_RE = re.compile(r"^\*\*Статус:\*\*\s*(.+?)\s*$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
QUOTE_RE = re.compile(r"«([^«»]+)»")
"""Вложенные ёлочки («вопрос «…»») дают внутреннюю цитату — внешняя без
внутренней не является текстом отчёта."""
PLACEHOLDER_RE = re.compile(r"<[^<>]*>|…|\.\.\.|\b[A-Z]\b")
"""Подстановки: «<категория>», многоточие и одиночная заглавная латинская буква
(«заходит в стену W на N см» — так карточки записывают поля f-строк)."""
WORD_RE = re.compile(r"[^\W\d_]")
"""Слово — токен хотя бы с одной буквой: числа и стрелки словами не считаются."""
TEST_REF_RE = re.compile(r"`?(tests/[\w./-]+\.py(?:::\w+)?|test_\w+)`?")
RUN_WORD_RE = re.compile(r"\bпрогон", re.IGNORECASE)
PARAGRAPH_START_RE = re.compile(r"^\s*(?:[*\-+]|\d+[.)])\s+|^\s*\|")
"""Новый абзац: пункт списка или строка таблицы — у них свои границы, даже без
пустой строки между ними."""
CORPUS = ", ".join(f"{folder}/" for folder in CORPUS_DIRS)


SOURCE_RUN = "прогон"
BASE_BRANCH = "main"
"""От чего считаются карточки ветки: `merge-base` с этой веткой (как
`tasks.LEVEL_BASE_BRANCH`)."""

SCOPE_ALL = "все несделанные карточки (--all)"
SCOPE_BRANCH = "карточек, изменённых веткой от merge-base {base} с {branch}: {count}"
SCOPE_ON_BASE = "дерево на {branch}: карточек ветки нет — карточки не проверялись"
SCOPE_NO_BASE = (
    "merge-base с {branch} не найден ({reason}): карточки ветки неизвестны — не проверялись"
)


@dataclass(frozen=True)
class Notice:
    """Ненайденная цитата с источником: карточка и строка открывающей
    «ёлочки», текст, названный в абзаце источник (тест или «прогон»)."""

    where: str
    quote: str
    source: str

    def render(self) -> str:
        base = f"{self.where}: цитата «{self.quote}» не найдена в {CORPUS}"
        if self.source == SOURCE_RUN:
            return f"{base}; снята по прогону — сверить с текущим выводом"
        return f"{base}; названный источник {self.source} её не содержит"


@dataclass(frozen=True)
class Scope:
    """Какие карточки проверяются: относительные пути (`tasks/…`), `None` —
    все несделанные; строка — для вывода шага."""

    cards: frozenset[str] | None
    note: str


def is_card_path(path: str) -> bool:
    """`tasks/T-XXX-….md` или `tasks/H-NNN-….md` прямо в `tasks/`."""
    folder, _, name = path.partition("/")
    return folder == TASKS and "/" not in name and CARD_RE.match(name) is not None


def branch_cards(root: Path, base_branch: str = BASE_BRANCH) -> Scope:
    """Карточки, изменённые веткой: `git diff` от `merge-base` с `base_branch` до
    рабочего дерева (коммиты ветки, индекс, незакоммиченное) и неотслеживаемые —
    как `tasks.changed_paths`. Дерево на `base_branch`, нет git или `merge-base` —
    пустой перечень и причина: проверка действует при записи карточки в ветке.

    Сам перечень путей ветки считает `check_handoff.branch_diff` — одно место на
    все проверки ветки (H-107: тем же перечнем берутся записи хендоффа, и копия
    разошлась бы молча)."""
    found = check_handoff.branch_diff(root, base_branch)
    if found.paths is None:
        if found.reason == check_handoff.ON_BASE:
            return Scope(frozenset(), SCOPE_ON_BASE.format(branch=base_branch))
        return Scope(frozenset(), SCOPE_NO_BASE.format(branch=base_branch, reason=found.reason))
    cards = frozenset(path for path in found.paths if is_card_path(path))
    note = SCOPE_BRANCH.format(base=found.base, branch=base_branch, count=len(cards))
    return Scope(cards, note)


def all_cards() -> Scope:
    return Scope(None, SCOPE_ALL)


@dataclass(frozen=True)
class Quote:
    """Цитата из проверяемого раздела: строка карточки (1-based) и абзац, в
    котором она стоит, — по нему определяется названный источник."""

    line: int
    text: str
    paragraph: str


def implemented_tasks(root: Path) -> set[str] | None:
    """Номера задач с коммитом реализации в истории `root`; `None` — git
    недоступен или каталог не репозиторий."""
    try:
        result = subprocess.run(
            ["git", "log", "--format=%s"],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except (OSError, ValueError):
        return None
    if result.returncode != 0:
        return None
    done: set[str] = set()
    for subject in result.stdout.splitlines():
        match = check_handoff.COMMIT_TASK_RE.match(subject)
        if match:
            done.add(f"{match.group(1)}-{match.group(2)}")
    return done


def card_status(text: str) -> str | None:
    for line in text.splitlines():
        match = STATUS_RE.match(line.strip())
        if match:
            return match.group(1)
    return None


def is_open(number: str, text: str, done: set[str] | None) -> bool:
    """Карточка ещё не исполнена: H — по статусу, T — по коммиту реализации."""
    if number.startswith("H-"):
        status = card_status(text) or ""
        return not status.lower().startswith(TERMINAL_STATUSES)
    return done is None or number not in done


def _paragraphs(lines: list[tuple[int, str]]) -> list[list[tuple[int, str]]]:
    paragraphs: list[list[tuple[int, str]]] = []
    current: list[tuple[int, str]] = []
    for number, line in lines:
        if not line.strip():
            if current:
                paragraphs.append(current)
                current = []
            continue
        if current and PARAGRAPH_START_RE.match(line):
            paragraphs.append(current)
            current = []
        current.append((number, line))
    if current:
        paragraphs.append(current)
    return paragraphs


def section_quotes(text: str, sections: tuple[str, ...] = SECTIONS) -> list[Quote]:
    """Цитаты из разделов `sections` карточки с номером строки открывающей
    «ёлочки». Раздел — от заголовка `## Имя` до следующего заголовка того же или
    более высокого уровня."""
    collected: list[tuple[int, str]] = []
    level = 0
    inside = False
    for number, line in enumerate(text.splitlines(), start=1):
        heading = HEADING_RE.match(line)
        if heading is not None:
            depth = len(heading.group(1))
            if inside and depth <= level:
                inside = False
            if heading.group(2).strip() in sections:
                inside, level = True, depth
            continue
        if inside:
            collected.append((number, line))

    found: list[Quote] = []
    for paragraph in _paragraphs(collected):
        joined_parts: list[str] = []
        starts: list[int] = []
        offset = 0
        for _, line in paragraph:
            starts.append(offset)
            stripped = line.strip()
            joined_parts.append(stripped)
            offset += len(stripped) + 1
        joined = " ".join(joined_parts)
        for match in QUOTE_RE.finditer(joined):
            index = bisect.bisect_right(starts, match.start()) - 1
            found.append(Quote(paragraph[index][0], match.group(1), joined))
    return found


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("`", "")).strip().casefold()


def _word_count(text: str) -> int:
    return sum(1 for token in text.split() if WORD_RE.search(token))


def fragments(quote: str) -> list[str]:
    """Искомые части цитаты: без подстановок, каждая от `MIN_WORDS` слов.
    Пустой список — цитата не проверяется."""
    parts = [normalize(part) for part in PLACEHOLDER_RE.split(quote)]
    return [part for part in parts if _word_count(part) >= MIN_WORDS]


def load_corpus(root: Path) -> str:
    """Нормализованный текст `src/`, `tests/` и `tools/` одной строкой."""
    chunks: list[str] = []
    for folder in CORPUS_DIRS:
        base = root / folder
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.suffix not in CORPUS_SUFFIXES:
                continue
            try:
                chunks.append(path.read_text(encoding="utf-8"))
            except (UnicodeDecodeError, OSError):
                continue
    return normalize("\n".join(chunks))


def source_of(paragraph: str) -> str | None:
    """Источник, названный в абзаце цитаты: имя теста, слово «прогон» или ничего."""
    match = TEST_REF_RE.search(paragraph)
    if match is not None:
        return match.group(1)
    if RUN_WORD_RE.search(paragraph):
        return SOURCE_RUN
    return None


def tests_source(root: Path) -> str:
    """Исходный текст `tests/**/*.py` одной строкой — для поиска `def test_…`."""
    base = root / "tests"
    if not base.is_dir():
        return ""
    chunks: list[str] = []
    for path in sorted(base.rglob("*.py")):
        try:
            chunks.append(path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, OSError):
            continue
    return "\n".join(chunks)


def source_exists(root: Path, source: str, tests_text: str) -> bool:
    """Названный источник есть: прогон — всегда; тест — если функция
    определена в `tests/` (путь без функции — если файл есть). Теста ещё нет —
    это тест самой карточки, не источник цитаты (T-167: «тесты новые»)."""
    if source == SOURCE_RUN:
        return True
    path, _, name = source.partition("::")
    if not name and path.startswith("tests/"):
        return (root / path).is_file()
    function = re.escape(name or path)
    pattern = rf"^\s*(?:async\s+)?def\s+{function}\b"
    return re.search(pattern, tests_text, re.MULTILINE) is not None


def open_cards(
    root: Path, done: set[str] | None, only: frozenset[str] | None = None
) -> list[tuple[str, Path]]:
    """Несделанные карточки дерева; `only` — только эти относительные пути
    (`Scope.cards`), `None` — все."""
    tasks = root / TASKS
    if not tasks.is_dir():
        return []
    found: list[tuple[str, Path]] = []
    for path in sorted(tasks.glob("*.md")):
        match = CARD_RE.match(path.name)
        if match is None:
            continue
        if only is not None and path.relative_to(root).as_posix() not in only:
            continue
        if is_open(match.group(1), path.read_text(encoding="utf-8"), done):
            found.append((match.group(1), path))
    return found


def check(
    root: Path = ROOT, done: set[str] | None = None, only: frozenset[str] | None = None
) -> list[Notice]:
    """Ошибки по несделанным карточкам: ненайденные цитаты с названным
    источником. `done` — номера с коммитом реализации (`implemented_tasks`);
    `None` — неизвестно, T-карточки проверяются все. `only` — перечень карточек
    (`branch_cards`), `None` — все несделанные."""
    corpus: str | None = None
    tests_text: str | None = None
    errors: list[Notice] = []
    for _, path in open_cards(root, done, only):
        relative = path.relative_to(root).as_posix()
        for quote in section_quotes(path.read_text(encoding="utf-8")):
            source = source_of(quote.paragraph)
            parts = fragments(quote.text)
            if source is None or not parts:
                continue
            if corpus is None:
                corpus = load_corpus(root)
            if all(part in corpus for part in parts):
                continue
            if tests_text is None:
                tests_text = tests_source(root)
            if source_exists(root, source, tests_text):
                errors.append(Notice(f"{relative}:{quote.line}", quote.text.strip(), source))
    return errors


SUMMARY = (
    "цитаты карточек: ошибок {count} — цитата с названным источником (тест или прогон) "
    "не найдена в {corpus}. Автору карточки: сверить цитату с тестом или текущим выводом "
    "прогона и поправить её; расхождение с кодом — находка F-NNN, не правка кода под "
    "цитату (tasks/TEMPLATE.md, F-066, F-068)"
)
QUIET = (
    "цитаты карточек: каждая цитата с названным источником в «Контракте» и «Критерии "
    "приёмки» найдена в {corpus}"
)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root", type=Path, default=ROOT, help="корень дерева (по умолчанию — своё)"
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="все несделанные карточки, а не только изменённые веткой (разбор)",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    done = implemented_tasks(root)
    if done is None:
        print("git недоступен: сделанность T-карточек неизвестна, проверяются все")
    scope = all_cards() if args.all else branch_cards(root)
    print(scope.note)
    errors = check(root, done, scope.cards)
    for error in errors:
        print(error.render())
    if errors:
        print("\n" + SUMMARY.format(count=len(errors), corpus=CORPUS))
    else:
        print(QUIET.format(corpus=CORPUS))
    # Допущения о данных (H-062) и пути карточек (H-064) — тот же шаг verify и
    # тот же перечень карточек: своего шага в tasks.py у них нет. Импорт здесь,
    # а не в начале модуля: оба модуля сами импортируют этот.
    import check_card_data
    import check_card_paths

    assumptions = check_card_data.check(root, done, scope.cards)
    for notice in assumptions:
        print(notice.render())
    if assumptions:
        print("\n" + check_card_data.SUMMARY.format(count=len(assumptions)))
    hygiene = check_card_paths.check(root, done, scope.cards)
    for path_notice in hygiene:
        print(path_notice.render())
    if hygiene:
        print("\n" + check_card_paths.SUMMARY.format(count=len(hygiene)))
    # Карточка «готово» на записанных ответах с мечеными тестами артефакта
    # (H-076) — предупреждение по тому же перечню; код возврата не меняет. С
    # `--all` — все карточки: проверка смотрит сданные, а не несделанные.
    import check_card_wire

    for wire_notice in check_card_wire.check(root, scope.cards):
        print(wire_notice.render())
    return 1 if errors or assumptions or hygiene else 0


if __name__ == "__main__":
    raise SystemExit(main())
