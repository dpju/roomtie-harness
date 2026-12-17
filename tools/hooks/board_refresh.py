"""Асинхронный хук: пересборка снимка доски 2.0 (H-114).

Снимок `board-data.js` читает стенограммы, карточки и реестр — это дольше, чем
допустимо синхронному хуку на каждом вызове инструмента. Поэтому сборка — в
отдельном хуке с `"async": true` в `.claude/settings.json`
(`docs/harness2/architecture.md`, «Обновление»), а `board_hook.py` страницу
больше не трогает.

События — те, что меняют данные доски: `SessionStart`, `UserPromptSubmit`,
`PostToolUse`, `SubagentStart`, `SubagentStop`, `Notification`, `Stop`,
`SessionEnd`. На `PostToolUse` хук срабатывает часто, страница перечитывает
снимок раз в `refresh_seconds`, поэтому сборка чаще раза в `MIN_INTERVAL`
секунд пропускается: замок-файл `<board.dir>/board-refresh.stamp` хранит момент
последней сборки.

Провал сборки не глотается: `board_page.refresh` оставляет в снимке поле
`failure` (страница покажет плашку с текстом), а здесь след уходит в stderr.
Сам хук открывается при отказе — внутренняя ошибка не мешает сессии.

Только stdlib: запускается системным python.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
HOOKS_DIR = str(Path(__file__).resolve().parent)
if HOOKS_DIR not in sys.path:
    sys.path.append(HOOKS_DIR)

import hook_io  # noqa: E402 — вход и вывод хука в UTF-8 (H-147)

import board_page  # noqa: E402
import harness_config  # noqa: E402

MIN_INTERVAL = 3.0
"""Сборка чаще раза в 3 с пропускается (контракт H-114, п. 6): снимок читается
страницей раз в 15 с, лишние сборки только нагружают диск."""

STAMP_FILE = "board-refresh.stamp"

EVENTS = frozenset(
    {
        "SessionStart",
        "UserPromptSubmit",
        "PostToolUse",
        "SubagentStart",
        "SubagentStop",
        "Notification",
        "Stop",
        "SessionEnd",
    }
)


def due(stamp: Path, now: float) -> bool:
    """Пора ли собирать: замка нет, он нечитаем или старше `MIN_INTERVAL`."""
    try:
        last = float(stamp.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return True
    return not 0 <= now - last < MIN_INTERVAL


def handle(payload: dict[str, object], root: Path = ROOT, now: float | None = None) -> str:
    """Собрать снимок по событию; итог — `built`, `skipped` или `ignored`."""
    if payload.get("hook_event_name") not in EVENTS:
        return "ignored"
    moment = time.time() if now is None else now
    config = harness_config.load(root)
    stamp = root / config.board.dir / STAMP_FILE
    if not due(stamp, moment):
        return "skipped"
    stamp.parent.mkdir(parents=True, exist_ok=True)
    # Момент пишется до сборки: параллельный вызов в эти 3 с её не повторит.
    stamp.write_text(repr(moment), encoding="utf-8", newline="\n")
    board_page.refresh(root, config, now=moment)
    return "built"


def main() -> int:
    raw = hook_io.read_text()
    payload = json.loads(raw) if raw.strip() else {}
    if isinstance(payload, dict):
        try:
            handle(payload, ROOT)
        except Exception as exc:  # noqa: BLE001 — след в снимке оставил board_page.refresh
            print(
                f"board_refresh: снимок доски не собран — {type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
    return 0


if __name__ == "__main__":
    # Отказ доски — разрешение, а не запрет: она удобство, не предохранитель.
    try:
        exit_code = main()
    except Exception:  # noqa: BLE001
        exit_code = 0
    raise SystemExit(exit_code)
