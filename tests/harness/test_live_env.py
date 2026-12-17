"""Предполётная проверка окружения живой части задачи (H-075, находка F-174).

T-170 выдана исполнителю с ключом шлюза Caila «в `.env`», где значение было
пустым: живая часть не исполнилась, узнал об этом исполнитель посреди работы.
Проверка читает у карточки раздел «Окружение живой части» и до выдачи задачи
отвечает по каждой переменной — без значения в выводе и журнале. Сеть тестам не
нужна: транспорт подменён.
"""

from __future__ import annotations

import io
import logging
from collections.abc import Mapping
from pathlib import Path

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]


live_env = tool("tools/live_env.py")

KEY = "caila-key-SYNTHETIC-h075"
"""Синтетический ключ: признак синтетики — в самом значении (F-191)."""

CARD = """# T-900. Живая задача

**Этап:** 1

## Контракт

Живые вызовы шлюза.

## Окружение живой части

| Переменная | Проверка | Зачем |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | шлюз Caila | модели кадра |
| `FAL_KEY` | наличие | вырезка товара |

## Критерий приёмки

Нет.
"""

OFFLINE_CARD = """# T-901. Офлайн-задача

## Контракт

Без сети.
"""


class FakeTransport:
    """Транспорт без сети: отвечает заданным кодом и запоминает запросы."""

    def __init__(self, status: int = 200, error: Exception | None = None) -> None:
        self.status = status
        self.error = error
        self.calls: list[tuple[str, dict[str, str]]] = []

    def __call__(self, url: str, headers: Mapping[str, str]) -> int:
        self.calls.append((url, dict(headers)))
        if self.error is not None:
            raise self.error
        return self.status


def _tree(tmp_path: Path, cards: dict[str, str]) -> Path:
    tasks = tmp_path / "tasks"
    tasks.mkdir()
    for name, text in cards.items():
        (tasks / name).write_text(text, encoding="utf-8")
    return tmp_path


def _run(
    tmp_path: Path, environ: Mapping[str, str], transport: FakeTransport, *names: str
) -> tuple[int, str]:
    root = _tree(tmp_path, {"T-900-live.md": CARD, "T-901-offline.md": OFFLINE_CARD})
    out = io.StringIO()
    code = live_env.main(
        [*(names or ("T-900",)), "--root", str(root)],
        environ=environ,
        transport=transport,
        out=out,
    )
    return code, out.getvalue()


# --- разбор раздела карточки ------------------------------------------------------------


def test_section_is_read_from_card() -> None:
    wanted = live_env.requirements(CARD)
    assert [(item.name, item.check) for item in wanted] == [
        ("ANTHROPIC_API_KEY", live_env.CHECK_GATEWAY),
        ("FAL_KEY", live_env.CHECK_PRESENT),
    ]


@pytest.mark.parametrize(
    ("row", "fragment"),
    [("| `ANTHROPIC_API_KEY` | спросить у владельца |", "проверка «спросить у владельца»")],
)
def test_malformed_row_is_an_error(row: str, fragment: str) -> None:
    card = f"## Окружение живой части\n\n| Переменная | Проверка |\n| --- | --- |\n{row}\n"
    with pytest.raises(live_env.CardError, match=fragment):
        live_env.requirements(card)


def test_every_card_section_in_repository_parses() -> None:
    """Раздел карточек репозитория и образец шаблона читаются без ошибки: проверка
    не узнаёт о неверной форме в момент выдачи задачи."""
    cards = sorted((ROOT / "tasks").glob("*.md"))
    assert cards
    for card in cards:
        live_env.requirements(card.read_text(encoding="utf-8"))


# --- ответы по переменным (критерий приёмки) --------------------------------------------


def test_missing_variable_is_named(tmp_path: Path) -> None:
    code, text = _run(tmp_path, {"ANTHROPIC_API_KEY": KEY}, FakeTransport())
    assert code == live_env.EXIT_NOT_READY
    assert "FAL_KEY — нет" in text


def test_rejected_key_names_the_status(tmp_path: Path) -> None:
    code, text = _run(tmp_path, {"ANTHROPIC_API_KEY": KEY, "FAL_KEY": "x"}, FakeTransport(401))
    assert code == live_env.EXIT_NOT_READY
    assert "ANTHROPIC_API_KEY — есть, отвергнута (401)" in text


def test_accepted_key_lets_the_task_go(tmp_path: Path) -> None:
    transport = FakeTransport(200)
    code, text = _run(tmp_path, {"ANTHROPIC_API_KEY": KEY, "FAL_KEY": "x"}, transport)
    assert code == live_env.EXIT_READY
    assert "ANTHROPIC_API_KEY — есть и принята" in text
    assert "FAL_KEY — есть" in text
    assert "выдавать можно" in text
    [(url, headers)] = transport.calls
    assert url == live_env.PROBE_URL
    assert headers == {live_env.KEY_HEADER: KEY}


def test_probe_is_the_route_that_refuses_a_foreign_key() -> None:
    """Список моделей маршрута OpenAI шлюз отдаёт без ключа (замер 3.12.2026: 200 и
    с поддельным ключом, и без заголовка) — он ключа не проверяет (F-192). Проба —
    маршрут, который поддельному ключу отвечает 401, тот же, что у `probe_key`."""
    assert "/api/openai/" not in live_env.PROBE_URL
    assert live_env.KEY_HEADER == "MLP-API-KEY"


def test_network_failure_is_not_acceptance(tmp_path: Path) -> None:
    transport = FakeTransport(error=OSError("сеть недоступна"))
    code, text = _run(tmp_path, {"ANTHROPIC_API_KEY": KEY, "FAL_KEY": "x"}, transport)
    assert code == live_env.EXIT_NOT_READY
    assert "ANTHROPIC_API_KEY — есть, не проверена" in text


# --- значение не утекает ----------------------------------------------------------------


@pytest.mark.parametrize(
    "transport",
    [FakeTransport(200)],
    ids=["принята"],
)
def test_value_never_leaks(
    tmp_path: Path, transport: FakeTransport, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    environ = {"ANTHROPIC_API_KEY": KEY, "FAL_KEY": "fal-SYNTHETIC-h075"}
    _code, text = _run(tmp_path, environ, transport)
    for value in environ.values():
        assert text.count(value) == 0
        assert caplog.text.count(value) == 0
