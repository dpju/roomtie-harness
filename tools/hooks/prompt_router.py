"""Подсказать нужный маршрут по виду запроса.

Хук `UserPromptSubmit`. Ничего не запрещает и ничем не управляет — добавляет в
контекст одну-две строки о том, какой протокол применим.

Смысл узкий: два правила проекта чаще всего забываются именно на входе, до
начала работы. Задачу начинают без карточки, а найденный дефект молча
исправляют. Напоминание в момент запроса дешевле разбора после. Третья
подсказка (H-010, H-021): при упоминании задачи — начать с последней записи
`docs/handoff/` и вывода `python tasks.py state`, вместо восстановления
состояния заново.

Вывод в stdout попадает в контекст модели. Только stdlib.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HOOKS_DIR = str(Path(__file__).resolve().parent)
if HOOKS_DIR not in sys.path:
    sys.path.append(HOOKS_DIR)

import hook_io  # noqa: E402 — вход и вывод хука в UTF-8 (H-147)

TASK_RE = re.compile(r"\bT-\d{3}\b", re.IGNORECASE)
DEFECT_WORDS = (
    "баг",
    "дефект",
    "падает",
    "не работает",
    "ошибка",
    "неверно",
    "сломал",
    "сломано",
    "почини",
    "исправь",
    "почему-то",
)
IMPLEMENT_WORDS = ("реализуй", "напиши реализацию", "доделай", "внедри", "сделай задачу")


def hints(prompt: str) -> list[str]:
    low = prompt.lower()
    found: list[str] = []

    match = TASK_RE.search(prompt)
    if match:
        found.append(
            f"Запрос упоминает задачу {match.group(0).upper()}: открыть карточку в tasks/, "
            f"перепроверить анкеры поиском (file:line — подсказка, не факт), "
            f"разложить критерий приёмки на числовые утверждения. Протокол: /task."
        )
        # H-010: состояние после предыдущей задачи по карте лежит в репозитории,
        # а не в памяти прошлой сессии — начинать с него, а не восстанавливать.
        found.append(
            "Начни с последней записи docs/handoff/ (итог предыдущей задачи, открытые "
            "решения владельца, что проверить перед стартом) и вывода python tasks.py "
            "state — ветки, живые сессии, несделанные карточки."
        )
    elif any(word in low for word in IMPLEMENT_WORDS):
        found.append(
            "Похоже на запрос реализации: работа начинается с карточки в tasks/. "
            "Нет карточки — собрать по tasks/TEMPLATE.md и согласовать, не начинать вслепую."
        )

    if any(word in low for word in DEFECT_WORDS):
        found.append(
            "Похоже на дефект: правило Н13 — молча починить нельзя. Нужен падающий тест, "
            "запись F-NNN файлом docs/findings/F-NNN.md с ответом «что поймало бы это раньше» и "
            "системное улучшение. Протокол: /finding."
        )

    return found


def main() -> int:
    raw = hook_io.read_text()
    if not raw.strip():
        return 0
    payload = json.loads(raw)
    prompt = payload.get("prompt", "")
    if not isinstance(prompt, str) or not prompt.strip():
        return 0
    for hint in hints(prompt):
        print(hint)
    return 0


if __name__ == "__main__":
    # Отказ предохранителя — разрешение, а не запрет. SystemExit из main()
    # (сознательная блокировка) сюда не попадает: он не наследник Exception.
    try:
        exit_code = main()
    except Exception:  # noqa: BLE001
        exit_code = 0
    raise SystemExit(exit_code)
