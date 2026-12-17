"""Бюджет контекста координатора: пороги, окно модели, состояние (H-110).

Эпизод: координаторы волн доходили до автосжатия посреди волны — в стенограммах
проекта на 3.12.2026 шесть автосжатий при 207–365 тыс. токенов; после сжатия
координатор терял состав волны и брифы (так появился H-031). Расхода он не
видел: во входе хуков полей расхода нет, источник один — стенограмма
(`tools/transcripts.py`, H-105).

Модуль — **общий для двух потребителей**:

* хук `tools/hooks/context_budget_hook.py` — предупреждение на 40 %, запрет новых
  поручений на 50 % окна;
* раздел «Агенты» доски (H-117) — цвет карточки агента по тем же порогам.

Поэтому пороги, окно и уровень живут здесь, а слова сообщений — в хуке.

Окно модели в стенограмме не записано — оно берётся из таблицы
`[context.windows]` настроек (`tools/harness_config.py`, H-104) по имени модели
сессии. Модели нет в таблице, модель или расход не читаются, настройки не
читаются — уровень `unknown` с причиной: доля неизвестна, и запрета нет. Окно не
угадывается (Н3), а ноль вместо расхода был бы ложным «всё спокойно» (Н12).

Только stdlib: модуль импортирует хук, запускаемый системным python. Путей и имён
Roomtie здесь нет — всё проектное приходит из настроек.
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Final

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import harness_config  # noqa: E402
import transcripts  # noqa: E402
from transcripts import Model, Unknown, Usage  # noqa: E402

WARN_SHARE: Final = 0.40
"""Доля окна, с которой координатор получает предупреждение.

Основание — решение владельца 3.12.2026 (Р3, `docs/harness2/architecture.md`):
предупреждение на 40 % максимального контекста модели. Не настройка и не итог
замера: смена — только словом владельца."""

BLOCK_SHARE: Final = 0.50
"""Доля окна, с которой новые поручения запрещены.

Основание — решение владельца 3.12.2026 (Р3): запрет на 50 % максимального
контекста модели; на пороге — сразу передача и новый координатор. Не настройка
и не итог замера: смена — только словом владельца."""

STEP_SHARE: Final = 0.05
"""Шаг повторного предупреждения после 40 %: 45 %, 50 %, 55 %…

Выбор исполнителя H-110 (карточка оставила его агенту): строка контекста не чаще
раза на 5 п. п. Предупреждение на каждом событии стало бы шумом, который
координатор перестаёт читать, а одно-единственное на 40 % тонет за сотню тысяч
токенов до запрета. Шаг 5 п. п. даёт между предупреждением и запретом ровно одно
напоминание (45 %) и дальше по одному на каждые 5 п. п. сверх запрета."""

OK: Final = "ok"
WARN: Final = "warn"
BLOCK: Final = "block"
UNKNOWN: Final = "unknown"
"""Уровень бюджета: ниже предупреждения, предупреждение, запрет, доля неизвестна."""

KEY_USAGE: Final = "usage"
KEY_MODEL: Final = "model"
KEY_CONFIG: Final = "config"
WINDOW_KEY_PREFIX: Final = "window:"
"""Вид неизвестности — ключ однократного сообщения: расход, модель, настройки или
окно конкретной модели (`window:<имя>`). Причина может меняться от вызова к
вызову (размер прочитанного хвоста), вид — нет."""

_ROUNDING: Final = 9
"""Знаков после запятой при делении долей на шаг: (0.45 - 0.40) / 0.05 в двоичной
арифметике — 0.9999…, и без округления шаг 45 % потерялся бы."""


@dataclass(frozen=True)
class Budget:
    """Бюджет контекста главной нити: уровень, расход, окно, доля, неполнота."""

    level: str
    """`OK`, `WARN`, `BLOCK` или `UNKNOWN`."""

    tokens: int | None
    """Занятый контекст последнего хода; `None` — расход не читается."""

    window: int | None
    """Окно модели в токенах; `None` — неизвестно (причина в `reason`)."""

    share: float | None
    """`tokens / window`; `None`, если одно из двух неизвестно."""

    model: str | None
    """Имя модели сессии; `None` — модель не читается."""

    reason: str | None = None
    """Почему уровень `UNKNOWN`: у известного уровня — `None`."""

    unknown_key: str | None = None
    """Вид неизвестности (`KEY_*`, `window:<модель>`) — для однократного сообщения."""

    @property
    def blocks(self) -> bool:
        """Новые поручения запрещены: только при известной доле не ниже порога."""
        return self.level == BLOCK


def step_of(share: float | None) -> int | None:
    """Номер шага предупреждения: 0 — с 40 %, 1 — с 45 %…; ниже 40 % — `None`."""
    if share is None or share < WARN_SHARE:
        return None
    return math.floor(round((share - WARN_SHARE) / STEP_SHARE, _ROUNDING))


def window(
    model: Model | Unknown | str, config: harness_config.HarnessConfig | Unknown
) -> int | Unknown:
    """Окно модели сессии по таблице `[context.windows]` настроек.

    Модель не читается, настроек нет, модели нет в таблице — `Unknown` с причиной:
    окно не угадывается (Н3)."""
    if isinstance(config, Unknown):
        return Unknown(f"настройки не читаются — {config.reason}")
    if isinstance(model, Unknown):
        return Unknown(f"модель сессии не читается — {model.reason}")
    name = model.name if isinstance(model, Model) else model
    size = config.window_for(name)
    if size is None:
        return Unknown(
            f"окно модели {name} не задано в настройках "
            f"({harness_config.CONFIG_RELATIVE}, [context.windows])"
        )
    return size


def _unknown_key(model: Model | Unknown, config: harness_config.HarnessConfig | Unknown) -> str:
    if isinstance(config, Unknown):
        return KEY_CONFIG
    if isinstance(model, Unknown):
        return KEY_MODEL
    return WINDOW_KEY_PREFIX + model.name


def state(
    usage: Usage | Unknown,
    model: Model | Unknown,
    config: harness_config.HarnessConfig | Unknown,
) -> Budget:
    """Уровень бюджета по расходу последнего хода и модели сессии.

    Порог включительный: ровно 40 % — предупреждение, ровно 50 % — запрет."""
    name = model.name if isinstance(model, Model) else None
    if isinstance(usage, Unknown):
        return Budget(
            level=UNKNOWN,
            tokens=None,
            window=None,
            share=None,
            model=name,
            reason=f"расход не читается — {usage.reason}",
            unknown_key=KEY_USAGE,
        )
    size = window(model, config)
    if isinstance(size, Unknown):
        return Budget(
            level=UNKNOWN,
            tokens=usage.total,
            window=None,
            share=None,
            model=name,
            reason=size.reason,
            unknown_key=_unknown_key(model, config),
        )
    share = usage.total / size
    if share >= BLOCK_SHARE:
        level = BLOCK
    elif share >= WARN_SHARE:
        level = WARN
    else:
        level = OK
    return Budget(level=level, tokens=usage.total, window=size, share=share, model=name)


def session_model(transcript: Path | str) -> Model | Unknown:
    """Модель главной нити: последняя несинтетическая `message.model` стенограммы.

    Читается публичной `transcripts.session_model` (H-117) тем же обходом хвоста,
    что и расход: дерево агентов (`session_view`) читало бы ещё и всех
    субагентов — на каждом вызове хука это лишнее. Файл не читается — `Unknown`
    с причиной, не исключение."""
    return transcripts.session_model(transcript)


def for_main_thread(
    transcript: Path | str | None,
    usage: Usage | Unknown,
    config: harness_config.HarnessConfig | Unknown,
) -> Budget:
    """Бюджет главной нити: расход уже прочитан (`transcripts.for_hook`), модель — здесь."""
    if transcript is None:
        model: Model | Unknown = Unknown("во входе нет пути стенограммы")
    else:
        model = session_model(transcript)
    return state(usage, model, config)


def percent(share: float) -> int:
    """Доля в целых процентах для сообщений: вниз, чтобы 49,9 % не выглядело как 50 %."""
    return math.floor(round(share * 100, _ROUNDING))


def thousands(tokens: int) -> int:
    """Токены в тысячах для сообщений — так их считает и замер, и владелец."""
    return round(tokens / 1000)
