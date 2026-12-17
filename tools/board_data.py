"""Снимок данных доски 2.0: `<board.dir>/board-data.js` (H-114).

Доска H-003 держала данные в самом HTML и перезагружала страницу `meta refresh`
каждые 15 с — поиск, фильтр и раскрытая карточка сбрасывались бы на каждом
тике. Теперь данные — отдельный файл `board-data.js`
(`window.__BOARD__ = {...};`), который страница перечитывает вставкой тега
`<script>`: `fetch()` с `file://` браузеры запрещают, `<script src>` — нет
(`docs/harness2/architecture.md`, «Обновление»).

Снимок:

* `format` — версия формата (`FORMAT`);
* `generated` — момент сборки, мс эпохи: от него страница считает «данные N с
  назад» и плашку «данные застыли» (H-004);
* `refresh_seconds` — период перечитывания из настроек;
* `template` — отпечаток шаблона страницы: страница, собранная по другому
  шаблону, перезагружает себя сама;
* `sections` — по разделу на модуль пакета `tools/board_sections/`: `name`,
  `title`, `order`, `data`, `incomplete` (Н12) и `error` — ошибка одного
  раздела не роняет снимок, она в его поле (Н3);
* `failure` — `None` или текст провала последней сборки: прежние данные
  остаются, страница показывает плашку (`mark_failure`).

Запись атомарна (`_write.replace_text_lf`): страница, перечитавшая файл
посреди записи, получила бы обрезанный скрипт.

    python tools/board_data.py      # собрать снимок, напечатать путь

Только stdlib: модуль вызывает асинхронный хук `board_refresh.py`.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import board_sections  # noqa: E402
import harness_config  # noqa: E402
from _write import replace_text_lf  # noqa: E402

FORMAT = 1
DATA_FILE = "board-data.js"
PREFIX = "window.__BOARD__ = "
SUFFIX = ";\n"


def data_path(root: Path, config: harness_config.HarnessConfig) -> Path:
    return root / config.board.dir / DATA_FILE


def collect_section(item: board_sections.Discovered, root: Path, config: Any) -> dict[str, Any]:
    """Раздел снимка; исключение `collect` — поле `error`, а не падение снимка."""
    section: dict[str, Any] = {
        "name": item.name,
        "title": item.title,
        "order": item.order,
        "data": None,
        "incomplete": [],
        "error": item.error,
    }
    if item.collect is None:
        return section
    try:
        result = item.collect(root, config)
        section["data"] = result.get("data")
        section["incomplete"] = [str(line) for line in result.get("incomplete", [])]
        json.dumps(section, ensure_ascii=False)  # несериализуемое — ошибка раздела, не снимка
    except Exception as exc:  # noqa: BLE001 — Н3: ошибка видна в разделе
        section["data"] = None
        section["incomplete"] = []
        section["error"] = f"{type(exc).__name__}: {exc}"
    return section


def build(
    root: Path,
    config: harness_config.HarnessConfig | None = None,
    *,
    now: float | None = None,
    template: str | None = None,
    sections_dir: Path = board_sections.SECTIONS_DIR,
) -> dict[str, Any]:
    """Снимок доски: разделы пакета, момент сборки, неполнота каждого."""
    settings = harness_config.load(root) if config is None else config
    moment = time.time() if now is None else now
    sections = [
        collect_section(item, root, settings) for item in board_sections.discover(sections_dir)
    ]
    return {
        "format": FORMAT,
        "generated": round(moment * 1000),
        "refresh_seconds": settings.board.refresh_seconds,
        "template": template,
        "theme_missing": [
            path
            for path in (settings.board.theme_css, *settings.board.theme_files)
            if path and not (root / path).is_file()
        ],
        "sections": sections,
        "failure": None,
    }


def to_js(snapshot: dict[str, Any]) -> str:
    # `<` экранируется: снимок могут вставить и в HTML — текст из файлов не
    # должен закрыть тег `<script>`.
    payload = json.dumps(snapshot, ensure_ascii=False, sort_keys=True).replace("<", "\\u003c")
    return f"{PREFIX}{payload}{SUFFIX}"


def parse_js(text: str) -> dict[str, Any] | None:
    """Снимок из текста `board-data.js`; не тот формат — `None`."""
    stripped = text.strip()
    if not stripped.startswith(PREFIX.strip()):
        return None
    body = stripped[len(PREFIX.strip()) :].strip().rstrip(";")
    try:
        value = json.loads(body)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def read(path: Path) -> dict[str, Any] | None:
    try:
        return parse_js(path.read_text(encoding="utf-8"))
    except OSError:
        return None


def write(root: Path, snapshot: dict[str, Any], config: harness_config.HarnessConfig) -> Path:
    path = data_path(root, config)
    replace_text_lf(path, to_js(snapshot))
    return path


def mark_failure(
    root: Path,
    config: harness_config.HarnessConfig,
    exc: BaseException,
    *,
    now: float | None = None,
) -> Path:
    """Оставить в снимке след провала сборки, не потеряв прежних данных.

    `generated` прежнего снимка не трогается: возраст данных продолжает расти, и
    страница честно скажет «данные застыли». Снимка ещё нет — пишется пустой со
    следом провала.
    """
    moment = time.time() if now is None else now
    path = data_path(root, config)
    previous = read(path) or {
        "format": FORMAT,
        "generated": None,
        "refresh_seconds": config.board.refresh_seconds,
        "template": None,
        "theme_missing": [],
        "sections": [],
    }
    previous["failure"] = {
        "at": round(moment * 1000),
        "text": f"{type(exc).__name__}: {exc}",
    }
    replace_text_lf(path, to_js(previous))
    return path


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    root = TOOLS.parent
    config = harness_config.load(root)
    print(write(root, build(root, config), config))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
