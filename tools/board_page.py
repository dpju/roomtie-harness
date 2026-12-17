"""Доска харнесса 2.0: сборка страницы `<board.dir>/board.html` (H-114).

Доска H-003 держала данные в HTML и перезагружала себя `meta refresh` каждые
15 с: поиск, фильтр и раскрытая карточка, которых требует владелец (решение
3.12.2026, Roomtie Harness 2.0), сбрасывались бы на каждом тике. Теперь:

* данные — отдельный снимок `board-data.js` (`tools/board_data.py`), страница
  перечитывает его вставкой `<script>` и перерисовывает разделы, сохраняя
  вкладку, поиск, фильтры, раскрытое и прокрутку (`location.hash`,
  `sessionStorage`);
* страница пересобирается **только при смене шаблона**: отпечаток входов
  (шаблон, ядро, фрагменты разделов, тема) записан в `data-template`, и
  `ensure_page` переписывает файл лишь при расхождении; снимок несёт тот же
  отпечаток, и страница старого шаблона перезагружает себя сама;
* разделы — модули пакета `tools/board_sections/` с фрагментами
  `tools/board_assets/sections/<имя>.js|.css`, каркас находит их обходом;
* два режима (решение владельца Р5): открыта через `file://` — только чтение,
  от локального сервера H-124 — то же плюс поля ввода; режим — по
  `location.protocol`, функция отправки формы ядра (`Board.submit`) в
  `file://` отсутствует;
* тема — отдельный слой: ядро стилей пишет только на `--board-*`, тема
  проекта (`[board] theme_css`) подменяет значения и назначает ролям классы
  дизайн-системы, файлы дизайн-системы (`[board] theme_files`) вставляются
  как есть, с путями `url()` от каталога доски. Нет темы — доска нейтральна.

Честность о свежести (H-004) сохраняется в ядре скрипта: «данные N с назад» от
момента сборки снимка, три периода без новой сборки — «данные застыли»,
провал сборки — прежние данные и плашка с текстом ошибки (`board_data`).

    python tools/board_page.py     # собрать снимок и страницу, напечатать путь страницы

Пути — только из настроек `.harness/config.toml` (H-104); только stdlib —
модуль вызывает асинхронный хук `tools/hooks/board_refresh.py`.
"""

from __future__ import annotations

import hashlib
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import board  # noqa: E402
import board_data  # noqa: E402
import board_sections  # noqa: E402
import harness_config  # noqa: E402

ASSETS_DIR = TOOLS / "board_assets"
SECTION_ASSETS_DIR = ASSETS_DIR / "sections"
PAGE_FILE = "board.html"
OUTBOX = ".claude/outbox"
"""Каталог отчётов субагентов от корня дерева — соглашение Claude Code-харнесса,
а не путь продукта; ссылка «отчёт» у карточки ведёт туда."""

STATUS_ORDER = ("в очереди", "в работе", "предложение", "готово")
"""Порядок групп — от требующего внимания к завершённому."""

STATUS_RE = re.compile(r"^\*\*Статус:\*\*\s*(.+?)\s*$", re.MULTILINE)
TITLE_RE = re.compile(r"^#\s+H-\d{3}\.\s*(.+?)\s*$", re.MULTILINE)
PLACEHOLDER_RE = re.compile(r"\{\{(\w+)\}\}")
TEMPLATE_ATTR_RE = re.compile(r'data-template="([0-9a-f]*)"')
CSS_URL_RE = re.compile(r"""url\(\s*(['"]?)([^'")]+)\1\s*\)""")


@dataclass(frozen=True)
class CardInfo:
    """H-карточка глазами доски."""

    name: str
    title: str
    status: str
    report: str | None


def status_group(raw_status: str) -> str:
    """Группа статуса карточки по строке `**Статус:**` — одна на доску и модель
    карточек H-109 (`tools/roadmap_model.py` сверяет с ней свои группы, Н16)."""
    return next((known for known in STATUS_ORDER if raw_status.startswith(known)), "прочее")


def cards_in(tasks_dir: Path, outbox: Path) -> list[CardInfo]:
    """H-карточки каталога `tasks_dir`; ссылка на отчёт — если он есть в `outbox`."""
    cards: list[CardInfo] = []
    for path in sorted(tasks_dir.glob("H-*.md")):
        match = board.CARD_NUMBER_RE.match(path.name)
        if not match:  # H-TEMPLATE.md и подобное
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        status_match = STATUS_RE.search(text)
        title_match = TITLE_RE.search(text)
        number = f"{match.group(1)}-{match.group(2)}"
        cards.append(
            CardInfo(
                name=number,
                title=title_match.group(1) if title_match else path.stem,
                status=status_group(status_match.group(1) if status_match else ""),
                report=f"../outbox/{number}.md" if (outbox / f"{number}.md").exists() else None,
            )
        )
    return cards


def harness_cards(desk: board.Board) -> list[CardInfo]:
    """H-карточки дерева доски `desk` (прежний вход панели H-003)."""
    return cards_in(desk.root / "tasks", desk.root / OUTBOX)


# --- страница ----------------------------------------------------------------


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _rebase_urls(css: str, source: Path, board_dir: Path) -> str:
    """`url()` файла темы — от каталога доски: CSS вставляется в страницу, и
    относительный путь шрифта иначе считался бы от неё, а не от файла."""

    def replace(match: re.Match[str]) -> str:
        target = match.group(2).strip()
        if re.match(r"^([a-z][a-z0-9+.-]*:|#|/)", target, re.IGNORECASE):
            return match.group(0)
        rebased = Path(os.path.relpath(source.parent / target, board_dir)).as_posix()
        return f'url("{rebased}")'

    return CSS_URL_RE.sub(replace, css)


def _section_assets(
    sections_dir: Path, section_assets_dir: Path, suffix: str
) -> list[tuple[str, str]]:
    parts: list[tuple[str, str]] = []
    for item in board_sections.discover(sections_dir):
        path = section_assets_dir / f"{item.name}{suffix}"
        if path.is_file():
            parts.append((item.name, _read(path)))
    return parts


def render(
    root: Path,
    config: harness_config.HarnessConfig,
    *,
    sections_dir: Path = board_sections.SECTIONS_DIR,
    section_assets_dir: Path = SECTION_ASSETS_DIR,
) -> tuple[str, str]:
    """Страница и её отпечаток: шаблон, ядро, фрагменты разделов и тема инлайном."""
    board_dir = root / config.board.dir
    theme_files_css = "\n".join(
        f"/* {rel} */\n{_rebase_urls(_read(root / rel), root / rel, board_dir)}"
        for rel in config.board.theme_files
        if (root / rel).is_file()
    )
    theme_path = root / config.board.theme_css if config.board.theme_css else None
    theme_css = _read(theme_path) if theme_path is not None and theme_path.is_file() else ""
    section_js = "\n".join(
        f"/* {name} */\n{text}"
        for name, text in _section_assets(sections_dir, section_assets_dir, ".js")
    )
    section_css = "\n".join(
        f"/* {name} */\n{text}"
        for name, text in _section_assets(sections_dir, section_assets_dir, ".css")
    )
    values = {
        "core_css": _read(ASSETS_DIR / "core.css"),
        "section_css": section_css,
        "theme_files_css": theme_files_css,
        "theme_css": theme_css,
        # `</script` внутри инлайн-скрипта закрыл бы тег раньше времени.
        "core_js": _read(ASSETS_DIR / "core.js").replace("</script", "<\\/script"),
        "section_js": section_js.replace("</script", "<\\/script"),
        "refresh_seconds": str(config.board.refresh_seconds),
        "data_file": board_data.DATA_FILE,
    }
    template = _read(ASSETS_DIR / "page.html")
    digest = hashlib.sha256()
    for key in sorted(values):
        digest.update(f"\0{key}\0{values[key]}".encode())
    digest.update(template.encode("utf-8"))
    values["template"] = digest.hexdigest()[:16]
    page = PLACEHOLDER_RE.sub(lambda match: values[match.group(1)], template)
    return page, values["template"]


def page_path(root: Path, config: harness_config.HarnessConfig) -> Path:
    return root / config.board.dir / PAGE_FILE


def ensure_page(
    root: Path, config: harness_config.HarnessConfig, **kwargs: Any
) -> tuple[Path, str]:
    """Переписать страницу, только если изменился её шаблон; отдать путь и отпечаток."""
    page, digest = render(root, config, **kwargs)
    path = page_path(root, config)
    try:
        current = TEMPLATE_ATTR_RE.search(path.read_text(encoding="utf-8"))
    except OSError:
        current = None
    if current is None or current.group(1) != digest:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(page, encoding="utf-8")
    return path, digest


def refresh(
    root: Path,
    config: harness_config.HarnessConfig | None = None,
    *,
    now: float | None = None,
    **kwargs: Any,
) -> Path:
    """Страница (по надобности) и свежий снимок; провал не глотается.

    Исключение сборки оставляет след в снимке (`board_data.mark_failure`:
    прежние данные и поле `failure`) и пробрасывается — хук пишет его в stderr.
    """
    settings = harness_config.load(root) if config is None else config
    moment = time.time() if now is None else now
    try:
        path, digest = ensure_page(root, settings, **kwargs)
        snapshot = board_data.build(
            root,
            settings,
            now=moment,
            template=digest,
            sections_dir=kwargs.get("sections_dir", board_sections.SECTIONS_DIR),
        )
        board_data.write(root, snapshot, settings)
    except Exception as exc:
        board_data.mark_failure(root, settings, exc, now=moment)
        raise
    return path


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(refresh(TOOLS.parent))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
