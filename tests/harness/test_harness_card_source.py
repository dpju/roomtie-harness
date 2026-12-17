"""Источник карточки харнесса — продуктовый эпизод или решение владельца (H-072).

Решение владельца 29 ноября 2026 (п. 4 ограничения харнесса,
`docs/research/2026-11-29-vision-gap.md`, §7): на 149 продуктовых карточек
пришлось 67 карточек харнесса, источником могла быть любая догадка «могло бы
сломаться», и очередь росла быстрее, чем владелец сливал ветки. Теперь
карточка `H-NNN` «в очереди» или «в работе» называет в поле «Источник» эпизод —
`F-NNN`, `T-XXX`, запись шлюза `G-…` — или решение (поручение) владельца;
гипотетическое пишется строкой в `docs/harness-ideas.md`.

Проверка `tools/check_harness_sources.py` — шаг `verify` «источник карточек
харнесса». Здесь — подложные деревья на каждый случай, плохой образец из
`tests/harness/bad_samples/harness_cards/` и прогон на настоящем дереве.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
from tools_import import load_file, tool

ROOT = Path(__file__).resolve().parents[2]
CHECKER = ROOT / "tools" / "check_harness_sources.py"
BAD_SAMPLE = (
    ROOT / "tests" / "harness" / "bad_samples" / "harness_cards" / "H-901-hypothetical-check.md"
)
IDEAS = ROOT / "docs" / "harness-ideas.md"


def _load(name: str, path: Path) -> Any:
    return load_file(path, name)


sources = tool("tools/check_harness_sources.py")
tasks = _load("tasks_harness_sources", ROOT / "tasks.py")


def _card(status: str, source: str | None, notes: str = "") -> str:
    source_line = f"**Источник:** {source}\n" if source is not None else ""
    return f"""# H-900. Карточка харнесса

**Статус:** {status}
{source_line}**Артефакт:** `tools/`
**Зависит от:** ничего

## Контракт

Что-то меняется.

## Заметки

{notes}
"""


def _tree(tmp_path: Path, cards: dict[str, str]) -> Path:
    tasks_dir = tmp_path / "tasks"
    tasks_dir.mkdir(parents=True)
    for name, text in cards.items():
        (tasks_dir / name).write_text(text, encoding="utf-8")
    return tmp_path


def _errors(tmp_path: Path, text: str, name: str = "H-900-x.md") -> list[Any]:
    return list(sources.check(_tree(tmp_path, {name: text})))


# --- плохой образец (критерий приёмки, строка 1) ---------------------------------


def test_bad_sample_without_episode_fails_with_its_file_name(tmp_path: Path) -> None:
    root = _tree(tmp_path, {})
    shutil.copy(BAD_SAMPLE, root / "tasks" / BAD_SAMPLE.name)
    errors = sources.check(root)
    assert [error.where for error in errors] == [f"tasks/{BAD_SAMPLE.name}"]
    assert f"tasks/{BAD_SAMPLE.name}" in errors[0].render()
    assert "docs/harness-ideas.md" in errors[0].render(), "куда класть гипотетическое"


# --- хорошие образцы (критерий приёмки, строка 2) --------------------------------


@pytest.mark.parametrize(
    "source",
    ["[F-153](../docs/FINDINGS.md) — исполнитель потерял полдня на противоречии"],
)
def test_card_with_episode_or_owner_decision_passes(tmp_path: Path, source: str) -> None:
    assert _errors(tmp_path, _card("в очереди", source)) == []


# --- что считается ошибкой -------------------------------------------------------


def test_card_in_work_without_episode_is_an_error(tmp_path: Path) -> None:
    errors = _errors(tmp_path, _card("в работе", "стоило бы проверять"))
    assert [error.where for error in errors] == ["tasks/H-900-x.md"]


# --- что не проверяется ----------------------------------------------------------


@pytest.mark.parametrize(
    "status",
    ["готово"],
)
def test_cards_out_of_the_queue_are_not_checked(tmp_path: Path, status: str) -> None:
    assert _errors(tmp_path, _card(status, "могло бы сломаться")) == []


# --- настоящее дерево, verify, правило (критерий приёмки, строки 3–4) ------------
