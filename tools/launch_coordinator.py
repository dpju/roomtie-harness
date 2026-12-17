"""Окно координатора волны: `claude` в режиме `auto` со скиллом `/wave` первым сообщением.

Задача H-127. 3.12.2026 координатор вехи M-Harness2 открыли вручную собранной
командой `claude $prompt` в окне Windows Terminal; на старте волны 1 он несколько
раз встал на системном «Do you want to proceed?» (`git worktree add`, чтение
`..\\InteriorDesign-wt-H104\\**`, составная команда `live_env.py`), и волна
стояла до ответа владельца. Решение владельца того же дня: координатор и всё,
что он запускает, — в режиме `auto`, рутину он решает сам. Ручной `claude
$prompt` в протоколе больше не встречается: окно координатора открывает этот
скрипт (преемника при смене — `tools/succession.py launch`, H-138).

    python tools/launch_coordinator.py --wave N --backlog <путь> [--claude <cli>] [--dry-run]

Команда окна — `succession.launch_command` (та же, что у преемника):

* `--permission-mode auto`; `bypassPermissions` не передаётся никогда — он
  отключает хуки (H-033);
* `--add-dir ..` — родитель корня рабочим каталогом: worktree задач и вех лежат
  рядом с деревом (`../<дерево>-wt-*`), путь относительный, окно открывается в
  корне (`-d`);
* `--append-system-prompt BRIEF` — абзац автономии (п. 6 карточки), тот же, что
  в скилле `/wave`; без `;` и кавычек — Windows Terminal режет по `;`;
* первое сообщение — `/wave N <бэклог>`: слеш-команда работает, только когда
  сообщение с неё начинается, поэтому бриф идёт отдельной опцией.

Нет `wt` — отдельная консоль с той же командой. CLI — `--claude`, переменная
`succession.CLI_ENV` или поиск `succession.find_cli` (F-212). Только stdlib.
"""

from __future__ import annotations

import argparse
import shlex
import shutil
import sys
import uuid
from pathlib import Path
from typing import Final

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

import succession  # noqa: E402

MODE: Final = "auto"
"""Режим окна координатора — решение владельца 3.12.2026 (H-127)."""

BRIEF: Final = (
    "Ты координатор волны в режиме auto (H-127, решение владельца 3.12.2026). "
    "Рутину решай сам, без владельца: ветки, worktree, запуск исполнителей, проверки "
    "окружения, коммиты в ветках задач. Вопрос владельцу — только по разделу «Что "
    "остаётся за владельцем» CLAUDE.md, слияние в main — по шагу 6 скилла /wave "
    "(H-136). Системный вопрос разрешения в этой сессии — дефект настройки: назови "
    "в отчёте волны правило, которого не хватило, процитируй отказ со строкой "
    "команды и не жди следующего такого же вопроса."
)
"""Абзац автономии (п. 6 карточки H-127); тот же смысл — в скилле `/wave`."""


def wave_message(wave: int | None, backlog: str | None) -> str:
    return " ".join(
        ["/wave", *([str(wave)] if wave is not None else []), *([backlog] if backlog else [])]
    )


def build(
    claude: str,
    root: Path,
    *,
    wave: int | None,
    backlog: str | None,
    session_id: str,
    wt: str | None,
) -> list[str]:
    """Команда окна координатора (или консоли, если `wt` нет)."""
    return succession.launch_command(
        claude,
        root,
        name=f"coord-{session_id[:8]}",
        session_id=session_id,
        permission_mode=MODE,
        message=wave_message(wave, backlog),
        wt=wt,
        extra=["--append-system-prompt", BRIEF],
    )


RETIRED = (
    "с 17.12.2026 не используется: работа идёт по PRD (`prd/`, `python tools/prd.py`; "
    "решение владельца, H-174, H-207)"
)
"""Отказ точки входа 2.0 (H-207 п. 3): модуль остаётся для чтения архивов до M-HarnessRepo."""


def main(argv: list[str] | None = None) -> int:
    del argv  # подпись 2.0 сохранена для вызывающих
    print(RETIRED, file=sys.stderr)
    return 1


def main_2_0(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--wave", type=int, help="номер волны (нет — первая незакрытая)")
    parser.add_argument("--backlog", help="путь бэклога (нет — по умолчанию скилла /wave)")
    parser.add_argument("--claude", help="путь к CLI claude (F-212)")
    parser.add_argument("--dry-run", action="store_true", help="напечатать команду, не открывать")
    args = parser.parse_args(argv)
    try:
        cli = succession.find_cli(args.claude)
    except succession.SuccessionError as exc:
        print(exc, file=sys.stderr)
        return 2
    command = build(
        cli,
        ROOT,
        wave=args.wave,
        backlog=args.backlog,
        session_id=str(uuid.uuid4()),
        wt=shutil.which("wt"),
    )
    print(shlex.join(command))
    if args.dry_run:
        return 0
    pid = succession._spawn(command, ROOT)
    print(f"окно координатора открыто: процесс {pid}; сессия видна в `claude agents --json`")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
