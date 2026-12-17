"""Каналы хука Claude Code: вход и вывод — UTF-8 при любой кодировке консоли.

Claude Code пишет в stdin хука JSON в UTF-8 и читает его stdout как UTF-8.
Хуки же запускаются системным `python`, а тот берёт для каналов кодировку
консоли: на машине владельца `sys.stdin.encoding == "cp1251"`. Чтение
`sys.stdin.read()` превращало кириллицу в мусор — поручение владельца на доске
записывалось кракозябрами, путь с кириллицей предохранитель видел не тем путём
(находка F-234, H-147).

Поэтому вход читается **байтами** и раскодируется как UTF-8 здесь, в одном
месте, а вывод переводится в UTF-8 тем же вызовом — забыть одно при другом
нельзя. Хук сам к `sys.stdin` и к `.reconfigure(` каналов не обращается:
сторож `tests/harness/test_hook_stdin_encoding.py` ловит такое место с путём и
строкой, и проверяет, что каждый хук читает вход через этот модуль.

Подключение в хуке — каталог хука в `sys.path` (тесты загружают хук по пути
файла, без него) и `import hook_io`. Только stdlib и только `sys`: модуль
грузится на быстром пути `mailbox_deliver.py`, где каждый импорт на счету
(замер H-123).
"""

from __future__ import annotations

import sys

ENCODING = "utf-8"
"""Кодировка каналов Claude Code ↔ хук в обе стороны."""

INPUT_DECODING = "utf-8-sig"
"""Раскодировка входа: UTF-8, метка порядка байтов в начале, если её
подставила оболочка, отбрасывается — `json.loads` на ней падает."""


def utf8_output() -> None:
    """Перевести stdout и stderr в UTF-8; непредставимое — заменой, не падением.

    Отдельно от чтения нужна, только когда хук пишет до чтения входа (отказ на
    импорте модулей, `context_budget_hook.py`).
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding=ENCODING, errors="replace")


def read_bytes() -> bytes:
    """Вход хука байтами как есть; вывод — в UTF-8 (`utf8_output`).

    Нет канала (`pythonw`, закрытый stdin) — пустой вход: хук на пустом входе
    молчит. У подменённого в тесте текстового канала (`io.StringIO`) байтов
    нет — его текст уже раскодирован и отдаётся в UTF-8.
    """
    utf8_output()
    stdin = sys.stdin
    if stdin is None:
        return b""
    buffer = getattr(stdin, "buffer", None)
    if buffer is None:
        return str(stdin.read()).encode(ENCODING)
    data = buffer.read()
    return data if isinstance(data, bytes) else bytes(data)


def read_text() -> str:
    """Вход хука текстом, раскодированным как UTF-8; вывод — в UTF-8.

    Испорченный байт заменяется `�`, а не роняет хук: Claude Code пишет
    корректный UTF-8, а отказ хука на одном символе — потерянное событие
    доски или предохранителя целиком.
    """
    return read_bytes().decode(INPUT_DECODING, errors="replace")
