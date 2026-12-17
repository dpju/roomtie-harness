"""Не дать закончить работу с тихой поломкой.

Хук `Stop`. Прогоняет две быстрые проверки харнесса и решает, можно ли
заканчивать. Асимметрия сознательная:

* **гигиена репозитория — блокирует.** Секрет или чертёж заказчика в индексе —
  однозначная и необратимая проблема: из истории файл удаляется только её
  перезаписью. Здесь нет случая, когда «так и было задумано». Секрет в индексе
  ловится и по имени файла, и по добавленной строке (`CONTENT_PATTERNS`, H-085):
  скрипт гигиены один, хук проверяет то же, что шаг `verify`;
* **контроль фиктивных реализаций — предупреждает.** Он может сработать на
  незакоммиченной работе человека, а хук, который начинает править чужую
  недописанную функцию, вреднее пропущенного предупреждения.

Обе проверки живут на стандартной библиотеке, поэтому хук не зависит от
окружения проекта и укладывается в доли секунды.

**Открывается при отказе:** ошибка самого хука — разрешение, не запрет.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOOKS_DIR = str(Path(__file__).resolve().parent)
if HOOKS_DIR not in sys.path:
    sys.path.append(HOOKS_DIR)

import hook_io  # noqa: E402 — вход и вывод хука в UTF-8 (H-147)

BLOCKING = (("гигиена репозитория", "tools/check_secrets.py"),)
ADVISORY = (("контроль фиктивных реализаций", "tools/check_no_fakes.py"),)


def run(script: str) -> tuple[int, str]:
    result = subprocess.run(
        [sys.executable, str(ROOT / script)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=60,
    )
    return result.returncode, (result.stdout or "") + (result.stderr or "")


def main() -> int:
    raw = hook_io.read_text()
    payload = json.loads(raw) if raw.strip() else {}
    # Хук уже останавливал агента — второй раз не мешаем, иначе получится петля.
    if payload.get("stop_hook_active"):
        return 0

    problems: list[str] = []
    for title, script in BLOCKING:
        code, output = run(script)
        if code == 1:
            problems.append(f"{title}:\n{output.strip()}")

    warnings: list[str] = []
    for title, script in ADVISORY:
        code, output = run(script)
        if code == 1:
            warnings.append(f"{title}: {output.strip().splitlines()[0]}")

    if problems:
        print(
            "Нельзя заканчивать: харнесс сообщает о проблеме, которую нельзя "
            "оставлять тихой.\n\n" + "\n\n".join(problems),
            file=sys.stderr,
        )
        return 2

    if warnings:
        print("Предупреждение харнесса (не блокирует): " + "; ".join(warnings))
    return 0


if __name__ == "__main__":
    # Отказ предохранителя — разрешение, а не запрет. SystemExit из main()
    # (сознательная блокировка) сюда не попадает: он не наследник Exception.
    try:
        exit_code = main()
    except Exception:  # noqa: BLE001
        exit_code = 0
    raise SystemExit(exit_code)
