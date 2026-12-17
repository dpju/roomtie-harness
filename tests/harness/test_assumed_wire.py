"""Происхождение ответа у двойника транспорта: записанный или предполагаемый (H-076).

Эпизод F-179: адаптер облачного финиша T-170 и его тесты стояли на ответе
маршрута fal «по документации» (кадр в ответе на `POST`), а живой маршрут шлюза —
очередь; первый вызов каждой модели кончился бы отказом со списанием цены кадра.
Карточка требовала тестов на записанных ответах; что ответы сочинены, было видно
только из docstring модуля тестов.

Закреплено:

* метка `@pytest.mark.assumed_wire("причина")` зарегистрирована, без строки
  причины — ошибка сбора (`tests/conftest.py`);
* итог pytest печатает строку неполноты — число тестов с меткой и их модули
  (`conftest.assumed_wire_line`), одним процессом и под xdist (числа воркера
  приходят контроллеру через `workeroutput`); `verify` показывает её в выводе
  шага, итог от неё не краснеет, предупреждением она не считается;
* карточка в статусе «готово» с критерием приёмки на записанных ответах, в
  модулях тестов артефакта которой есть меченый тест, — предупреждение с
  карточкой и тестами (`tools/check_card_wire.py`, шаг `verify` «цитаты
  карточек привязаны к коду»).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from tools_import import load_file, tool

import conftest as plugin  # настоящий tests/conftest.py: метка assumed_wire (H-206)

ROOT = Path(__file__).resolve().parents[2]
CONFTEST_PATH = ROOT / "tests" / "conftest.py"


def _load(name: str, path: Path) -> Any:
    return load_file(path, name)


tasks = _load("tasks_assumed_wire", ROOT / "tasks.py")
wire = tool("tools/check_card_wire.py")
quotes = tool("tools/check_card_quotes.py")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


# --- метка зарегистрирована и требует причину -----------------------------------


def test_marker_is_registered_by_the_project_conftest(pytestconfig: pytest.Config) -> None:
    names = [line.split(":", 1)[0].split("(", 1)[0] for line in pytestconfig.getini("markers")]
    assert plugin.ASSUMED_WIRE_MARK in names
    assert wire.MARK == plugin.ASSUMED_WIRE_MARK, "проверка карточек ищет ту же метку"


CONFTEST = f"""
import importlib.util
import sys

_spec = importlib.util.spec_from_file_location("interior_tests_conftest", {str(CONFTEST_PATH)!r})
_module = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _module
_spec.loader.exec_module(_module)

from interior_tests_conftest import *  # noqa: F403 — хуки и маркеры настоящего conftest
"""
"""Conftest вложенного прогона — настоящий `tests/conftest.py`: проверяется та
обработка метки, что работает в `verify` (как у `tests/tools/test_plan_cache.py`)."""

MODULE_WIRE = """
import pytest


@pytest.mark.assumed_wire("ответ очереди fal по документации, живого вызова не было")
def test_queue():
    pass


@pytest.mark.assumed_wire("отказ шлюза сочинён")
def test_refusal():
    pass


def test_recorded():
    pass
"""


@pytest.fixture
def wire_tree(tmp_path: Path) -> Path:
    root = tmp_path / "wt"
    _write(root / "pytest.ini", "[pytest]\naddopts = --strict-markers\n")
    _write(root / "conftest.py", CONFTEST)
    _write(root / "test_wire_mod.py", MODULE_WIRE)
    _write(root / "test_plain.py", "def test_plain():\n    pass\n")
    return root


# --- предупреждение по карточке «готово» ------------------------------------------


def _card(
    status: str = "готово",
    criterion: str = "| Адаптер | тест на записанных ответах | отказ с причиной |",
    artefact: str = "`adapters/fake_cloud.py`",
    notes: str = "",
    number: str = "T-901",
) -> str:
    return f"""# {number}. Облачная модель

**Статус:** {status}
**Артефакт:** {artefact}
**Зависит от:** ничего

## Контракт

Адаптер шлёт кадр в облако.

## Критерий приёмки

| Что | Как проверяется | Ожидание |
| --- | --- | --- |
{criterion}

## Заметки

{notes}
"""


TEST_MARKED = """
import pytest

from interior.adapters.fake_cloud import Cloud


@pytest.mark.assumed_wire("очередь по документации")
def test_queue():
    assert Cloud


def test_plain():
    assert Cloud
"""


def _tree(tmp_path: Path, card: str, test_source: str = TEST_MARKED) -> Path:
    root = tmp_path / "cards"
    _write(root / "tasks" / "T-901-fake-cloud.md", card)
    _write(root / "src" / "interior" / "adapters" / "fake_cloud.py", "class Cloud:\n    pass\n")
    _write(root / "tests" / "adapters" / "test_fake_cloud.py", test_source)
    return root


def test_done_card_on_recorded_answers_with_a_marked_test_is_warned(tmp_path: Path) -> None:
    """Критерий приёмки: синтетическая карточка «готово» с критерием «записанных
    ответах» и меченым тестом — предупреждение с номером карточки."""
    notices = wire.check(_tree(tmp_path, _card()))
    assert len(notices) == 1, notices
    text = notices[0].render()
    assert text.startswith("предупреждение:")
    assert "T-901" in text
    assert "tests/adapters/test_fake_cloud.py::test_queue" in text
    assert "test_plain" not in text


@pytest.mark.parametrize(
    "card",
    [_card(status="в работе")],
    ids=["в работе"],
)
def test_no_warning_outside_the_contract(tmp_path: Path, card: str) -> None:
    assert wire.check(_tree(tmp_path, card)) == []


def test_warning_does_not_fail_the_step(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _tree(tmp_path, _card())
    assert wire.main(["--root", str(root), "--all"]) == 0
    out = capsys.readouterr().out
    assert "предупреждение: tasks/T-901-fake-cloud.md" in out
    assert quotes.main(["--root", str(root), "--all"]) == 0, "шаг verify не краснеет"
    out = capsys.readouterr().out
    assert "предупреждение: tasks/T-901-fake-cloud.md" in out, "шаг verify печатает предупреждение"
