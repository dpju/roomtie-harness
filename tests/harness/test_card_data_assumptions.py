"""Карточка с критерием на данных владельца называет допущения о данных (H-062).

Находка исполнителя T-142 (25.11.2026): карточка исходила из «фото маркетплейса
— на светлом однородном фоне», а на каталоге владельца однородная рамка
нашлась у 8 из 108 первых фото. Визуальный критерий оказался невыполним на
данных, задача отложена после двух отказов критика. Допущение проверялось
числом за минуты на копии каталога — до постановки, а не после реализации.

Проверка `tools/check_card_data.py` берёт несделанные карточки, в «Критерии
приёмки» которых названы данные владельца (`INTERIOR_DATA_DIR`, `plan-01`,
«каталог владельца» и подобное), и печатает ошибку с путём карточки, если
раздела «Допущения о данных» нет или он пуст. Шаг `verify` — тот же, что у
цитат карточек: `tools/check_card_quotes.py` печатает и эти ошибки, по тому же
перечню карточек — изменённых веткой (H-070); подложное дерево без git
проверяется флагом `--all`.

Здесь — подложное дерево с карточками на каждый случай; прогон на настоящем
дереве идёт отдельным тестом и проверяет только, что проверка не падает.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
QUOTES_CHECKER = ROOT / "tools" / "check_card_quotes.py"
DATA_CHECKER = ROOT / "tools" / "check_card_data.py"


data = tool("tools/check_card_data.py")


# --- подложное дерево -----------------------------------------------------------


def _card(criterion: str, extra: str = "", header: str = "# T-900. Карточка в работе") -> str:
    return f"""{header}

**Этап:** 9
**Зависит от:** ничего

## Контракт

Цвет предмета берётся с фото товара.

## Критерий приёмки

| Что | Как проверяется | Ожидание |
| --- | --- | --- |
| Цвет | {criterion} | 10 из 10 |
{extra}
## Вне scope

`src/interior/domain/`.
"""


ASSUMPTIONS = """
## Допущения о данных

| Допущение | Замер | Снимок | Дата |
| --- | --- | --- | --- |
| фото на однородном светлом фоне | 8 из 108 первых фото | копия каталога владельца | 25.11.2026 |
"""

EMPTY_ASSUMPTIONS = """
## Допущения о данных

"""

MARKED_CRITERIA = ["прогон на каталоге из `INTERIOR_DATA_DIR`"]


def _tree(tmp_path: Path, cards: dict[str, str]) -> Path:
    tasks = tmp_path / "tasks"
    tasks.mkdir()
    for name, text in cards.items():
        (tasks / name).write_text(text, encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("criterion", MARKED_CRITERIA)
def test_card_on_owner_data_without_section_is_an_error(tmp_path: Path, criterion: str) -> None:
    tree = _tree(tmp_path, {"T-900-color.md": _card(criterion)})
    found = data.check(tree, done=set())
    assert [w.where for w in found] == ["tasks/T-900-color.md"]
    rendered = found[0].render()
    assert "tasks/T-900-color.md" in rendered
    assert "Допущения о данных" in rendered


def test_card_with_filled_section_is_quiet(tmp_path: Path) -> None:
    tree = _tree(tmp_path, {"T-900-color.md": _card(MARKED_CRITERIA[0], ASSUMPTIONS)})
    assert data.check(tree, done=set()) == []


def test_done_cards_are_not_checked(tmp_path: Path) -> None:
    done_h = _card(MARKED_CRITERIA[0], header="# H-900. Сделанная\n\n**Статус:** готово")
    tree = _tree(
        tmp_path,
        {"T-903-done.md": _card(MARKED_CRITERIA[0]), "H-900-done.md": done_h},
    )
    assert data.check(tree, done={"T-903"}) == []


# --- запуск -------------------------------------------------------------------


# --- шаблон и протокол ----------------------------------------------------------


# --- допущение о внешней службе (H-086, F-192) -------------------------------------
#
# Карточка H-075 назвала адрес пробы ключа шлюза Caila без замера, и проба
# приняла бы любой ключ (F-192). Поведение внешней службы, на котором стоит
# контракт или критерий, — строка «Допущений о данных» с замером и датой.


def _service_card(contract: str, criterion: str = "тест", extra: str = "") -> str:
    return f"""# H-900. Карточка в работе

**Статус:** в работе
**Источник:** находка F-192, проба `https://caila.io/api/openai/v1/models`

## Контракт

{contract}

## Критерий приёмки

| Что | Как проверяется | Ожидание |
| --- | --- | --- |
| Проба | {criterion} | код 401 |
{extra}
## Заметки

Прежний адрес `https://caila.io/api/openai/v1/models` и шлюз Caila — F-192.
"""


SERVICE_MEASURED = """
## Допущения о данных

| Допущение | Замер | Снимок | Дата |
| --- | --- | --- | --- |
{row}
""".format(
    row="| `caila.io` отвергает поддельный ключ кодом 401 "
    "| `curl -H 'MLP-API-KEY: fake' https://caila.io/api/providers/google/v1beta/models` → 401 "
    "| шлюз Caila | 29.11.2026 |"
)

SERVICE_UNMEASURED = """
## Допущения о данных

| Допущение | Замер | Снимок | Дата |
| --- | --- | --- | --- |
| шлюз Caila отвергает поддельный ключ кодом 401 | не замерено | — | — |
"""

SERVICE_NO_DATE = """
## Допущения о данных

| Допущение | Замер | Снимок | Дата |
| --- | --- | --- | --- |
| шлюз Caila отвергает поддельный ключ кодом 401 | `curl …` → 401 | шлюз | — |
"""

PROBE_CONTRACT = "Проба ключа — `GET https://caila.io/api/openai/v1/models`, 200 — принята."


@pytest.mark.parametrize("name", ["шлюз Caila"])
def test_service_name_in_contract_without_measure_is_an_error(tmp_path: Path, name: str) -> None:
    tree = _tree(tmp_path, {"H-900-probe.md": _service_card(f"Ответ берётся у службы {name}.")})
    assert [w.where for w in data.check(tree, done=set())] == ["tasks/H-900-probe.md"]


def test_service_with_measure_and_date_is_quiet(tmp_path: Path) -> None:
    """Критерий приёмки H-086: то же с замером и датой — проходит. Имя службы
    в контракте («шлюз Caila») и адрес в замере (`caila.io`) — одна служба."""
    card = _service_card(PROBE_CONTRACT + " Шлюз Caila.", extra=SERVICE_MEASURED)
    tree = _tree(tmp_path, {"H-900-probe.md": card})
    assert data.check(tree, done=set()) == []


@pytest.mark.parametrize("url", ["http://127.0.0.1:8000/api"])
def test_own_and_local_addresses_are_not_external(tmp_path: Path, url: str) -> None:
    tree = _tree(tmp_path, {"H-900-probe.md": _service_card(f"Ответ `{url}` — 200.")})
    assert data.check(tree, done=set()) == []


# --- тексты живой части (H-086, F-173) ------------------------------------------
