"""Цитата карточки с названным источником привязана к коду — иначе ошибка (H-023, H-070).

Находки F-066 и F-068: карточки T-077 и T-080 цитировали строки отчёта,
которых код не печатает или печатает в другом разделе, — цитаты сняты по памяти,
не по выводу прогона. Проверка `tools/check_card_quotes.py` берёт фразы в
«ёлочках» из разделов «Контракт» и «Критерий приёмки» несделанных карточек и
ищет их в `src/`, `tests/` и `tools/`. Короткие цитаты (меньше трёх слов) не
проверяются.

H-070 (решение владельца 29.11.2026): до него каждая ненайденная цитата
печаталась предупреждением в каждом `verify` — 34 строки о 9 карточках, по
которым никто не действовал. Теперь:

* цитата без источника — описание нового текста, не проверяется;
* цитата с источником — существующим тестом или прогоном — не найдена: ошибка;
  тест, которого в `tests/` ещё нет, — тест самой карточки, не источник;
* проверяются только карточки, изменённые веткой (`git diff` от `merge-base` с
  `main`): момент действия — запись карточки. `--all` — все несделанные.

Здесь — подложное дерево с карточками на каждый случай, подложный репозиторий
для перечня карточек ветки и плохие образцы `bad_samples/cards/`.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from tools_import import load_file, tool

ROOT = Path(__file__).resolve().parents[2]
CHECKER = ROOT / "tools" / "check_card_quotes.py"
BAD_CARDS = ROOT / "tests" / "harness" / "bad_samples" / "cards"


def _load(name: str, relative: str) -> Any:
    return load_file(ROOT / relative, name)


quotes = tool("tools/check_card_quotes.py")
tasks = _load("tasks_card_quotes_test", "tasks.py")


# --- подложное дерево -----------------------------------------------------------

KNOWN = "дверь O08: направление открывания не задано"
"""Строка, закреплённая тестом в подложном `tests/` (как у F-068)."""

UNKNOWN = "пятно места на 2 см внутри стены"
"""Строка, которой в коде нет (как у F-066)."""

FINDINGS_ONLY = "вопрос из одной только находки"
"""Фраза, живущая лишь в `docs/FINDINGS.md`: путь, которым F-060 передала
несуществующую цитату карточке T-077; документы в корпус не входят намеренно."""

NEW_TEXT = "строка нового раздела отчёта"
"""Цитата без источника: карточка описывает текст, которого ещё нет."""

RUN = "прогон plan-01 от 19.10.2026, `interior run`"

OPEN_CARD = f"""# T-900. Карточка в работе

**Этап:** 9
**Зависит от:** ничего

## Контракт

1. Отчёт печатает строку «{KNOWN}» среди вопросов плана — {RUN}.
2. Прежний вопрос «{UNKNOWN}» остаётся без изменений — {RUN}.
3. Строка «{FINDINGS_ONLY}» не трогается — {RUN}.
4. Вопрос «…» задаётся один раз; раздел «6 из 12» и «строка → вид» не считаются — {RUN}.
5. Новый раздел печатает «{NEW_TEXT}».

## Критерий приёмки

| Что | Как проверяется | Ожидание |
| --- | --- | --- |
| Вопрос | `tests/test_report.py::test_agent_silent` | «агент не ответил: <категория>» |
| Подбор | {RUN} | строка «не подобрано: <причина>» в отчёте |

## Заметки

* Фраза «цитата вне проверяемых разделов» — {RUN}.
"""

WRAPPED_CARD = """# T-901. Цитата переносится на следующую строку

**Зависит от:** ничего

## Контракт

Отчёт печатает «дверь O08: направление
открывания не задано» и ещё строку «этой фразы в коде
нет вовсе» — прогон plan-01.
"""

SOURCED_CARD = """# T-902. Цитаты с названным источником

**Зависит от:** ничего

## Контракт

1. Вопрос «фраза, которой названный тест не содержит» закреплён тестом
   `tests/test_report.py::test_door_question`.
2. Строка «фраза, снятая по выводу прогона» — прогон plan-01 от 19.10.2026,
   `interior run`.
3. Вопрос «фраза нового теста карточки» закрепит новый тест
   `tests/adapters/test_plan.py::test_question_is_asked`.
4. Строка «фраза теста без пути» закреплена тестом `test_agent_silent`.
"""

DONE_T_CARD = f"""# T-903. Сделанная карточка

**Зависит от:** ничего

## Контракт

Строка «{UNKNOWN}» давно сделана — {RUN}.
"""

DONE_H_CARD = f"""# H-900. Сделанная карточка харнесса

**Статус:** готово — ветка `h/900`
**Источник:** F-001

## Контракт

Хук печатает «{UNKNOWN}» — {RUN}.
"""

OPEN_H_CARD = f"""# H-901. Карточка харнесса в очереди

**Статус:** в очереди
**Источник:** F-001

## Критерий приёмки

| Что | Как проверяется | Ожидание |
| --- | --- | --- |
| Хук | {RUN} | сообщение «{UNKNOWN}» |
"""

PROPOSAL_H_CARD = f"""# H-902. Карточка харнесса, ждущая человека

**Статус:** предложение (ждёт решения человека)
**Источник:** F-001

## Контракт

Правило говорит «{UNKNOWN}» — {RUN}.
"""

TEST_SOURCE = f'''"""Тест, закрепляющий строку отчёта."""


def test_door_question() -> None:
    report = ["дверь O08: направление открывания не задано — дуга не нарисована"]
    assert "{KNOWN}" in report[0]


def test_agent_silent() -> None:
    assert "агент не ответил: " + "прочее"
'''

FINDINGS = f"""# Находки

## F-001. Пример

**Сделано:** вопрос «{FINDINGS_ONLY}» описан только здесь.
"""


def _tree(tmp_path: Path, cards: dict[str, str]) -> Path:
    tree = tmp_path / "tree"
    (tree / "tasks").mkdir(parents=True)
    (tree / "src" / "pkg").mkdir(parents=True)
    (tree / "tests").mkdir()
    (tree / "tools").mkdir()
    (tree / "docs").mkdir()
    (tree / "src" / "pkg" / "report.py").write_text(
        'TITLE = "вопросы разбора плана"\n', encoding="utf-8"
    )
    (tree / "tests" / "test_report.py").write_text(TEST_SOURCE, encoding="utf-8")
    (tree / "tools" / "hook.py").write_text('MESSAGE = "запись в product/"\n', encoding="utf-8")
    (tree / "docs" / "FINDINGS.md").write_text(FINDINGS, encoding="utf-8")
    for name, text in cards.items():
        (tree / "tasks" / name).write_text(text, encoding="utf-8")
    return tree


def _errors(tree: Path, done: set[str] | None = None, *, no_git: bool = False) -> list[Any]:
    """Ошибки подложного дерева по всем несделанным карточкам; по умолчанию
    сделанных задач нет, `no_git=True` — сделанность неизвестна (`done=None`)."""
    found: list[Any] = quotes.check(tree, done=None if no_git else (done or set()))
    return found


def _texts(found: list[Any]) -> list[str]:
    return [w.quote for w in found]


# --- что помечается и что нет --------------------------------------------------


def test_unknown_quote_with_run_source_is_an_error_with_card_and_line(tmp_path: Path) -> None:
    """Случай F-068: цитата снята по прогону, кода с ней нет — ошибка с именем
    карточки и строкой открывающей «ёлочки»."""
    tree = _tree(tmp_path, {"T-900-open.md": OPEN_CARD})
    found = _errors(tree)
    unknown = [w for w in found if w.quote == UNKNOWN]
    assert len(unknown) == 1, _texts(found)
    error = unknown[0]
    assert error.where == "tasks/T-900-open.md:9", error
    rendered = error.render()
    assert rendered.startswith("tasks/T-900-open.md:9: ")
    assert "предупреждение" not in rendered
    assert UNKNOWN in rendered and "прогон" in rendered and "сверить" in rendered


def test_quote_without_source_is_new_text_and_not_checked(tmp_path: Path) -> None:
    """H-070: цитата без источника — описание нового текста, «ориентир, не
    критерий» по шаблону; машине сверять не с чем."""
    tree = _tree(tmp_path, {"T-900-open.md": OPEN_CARD})
    assert NEW_TEXT not in _texts(_errors(tree))


def test_quote_pinned_by_a_test_is_silent(tmp_path: Path) -> None:
    tree = _tree(tmp_path, {"T-900-open.md": OPEN_CARD})
    assert KNOWN not in _texts(_errors(tree))


def test_wrapped_quote_is_joined_and_reported_at_its_opening_line(tmp_path: Path) -> None:
    """Карточки переносят длинные строки: цитата через перенос находится в коде,
    а ненайденная — помечается строкой, где стоит открывающая «ёлочка»."""
    tree = _tree(tmp_path, {"T-901-wrapped.md": WRAPPED_CARD})
    found = _errors(tree)
    assert _texts(found) == ["этой фразы в коде нет вовсе"], _texts(found)
    assert found[0].where == "tasks/T-901-wrapped.md:8"


# --- какие карточки проверяются --------------------------------------------------


def test_done_task_card_is_skipped_by_implementation_commit(tmp_path: Path) -> None:
    tree = _tree(tmp_path, {"T-903-done.md": DONE_T_CARD})
    assert _texts(_errors(tree, done={"T-903"})) == []
    assert _texts(_errors(tree, done=set())) == [UNKNOWN]


GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.com",
}


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "core.autocrlf=false", *args],
        cwd=root,
        check=True,
        capture_output=True,
        env={**os.environ, **GIT_ENV},
    )


def _repo_on_main(tmp_path: Path, cards: dict[str, str]) -> Path:
    """Подложный репозиторий: `main` с карточками `cards` (и всем деревом)."""
    tree = _tree(tmp_path, cards)
    _git(tree, "init", "-q")
    _git(tree, "symbolic-ref", "HEAD", "refs/heads/main")
    _git(tree, "add", "-A")
    _git(tree, "commit", "-q", "-m", "docs(T-900): карточки")
    return tree


def test_branch_cards_are_the_cards_the_branch_writes(tmp_path: Path) -> None:
    """Контракт п. 2: проверка — в момент записи карточки. Перечень — коммиты
    ветки, незакоммиченное и неотслеживаемое от `merge-base` с `main`; карточка
    `main`, которой ветка не касалась, в перечень не входит."""
    tree = _repo_on_main(tmp_path, {"T-900-open.md": OPEN_CARD, "T-903-done.md": DONE_T_CARD})
    _git(tree, "checkout", "-q", "-b", "h/900-x")
    (tree / "tasks" / "T-901-wrapped.md").write_text(WRAPPED_CARD, encoding="utf-8")
    _git(tree, "add", "tasks/T-901-wrapped.md")
    _git(tree, "commit", "-q", "-m", "docs(T-901): карточка")
    (tree / "tasks" / "T-902-sourced.md").write_text(SOURCED_CARD, encoding="utf-8")
    (tree / "tasks" / "H-901-open.md").write_text(OPEN_H_CARD, encoding="utf-8")
    _git(tree, "add", "tasks/H-901-open.md")
    (tree / "tasks" / "notes.md").write_text("не карточка\n", encoding="utf-8")
    scope = quotes.branch_cards(tree)
    assert scope.cards == {
        "tasks/T-901-wrapped.md",
        "tasks/T-902-sourced.md",
        "tasks/H-901-open.md",
    }, scope
    assert "3" in scope.note and "merge-base" in scope.note


# --- точка входа и проводка ------------------------------------------------------


def _run(tree: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECKER), "--root", str(tree), *args],
        cwd=tree,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        check=False,
    )


def test_main_checks_only_the_branch_cards(tmp_path: Path) -> None:
    """Без `--all` — карточки ветки: плохая карточка `main` не роняет ветку,
    которая её не трогала; та же карточка, изменённая веткой, — роняет."""
    tree = _repo_on_main(tmp_path, {"T-900-open.md": OPEN_CARD})
    _git(tree, "checkout", "-q", "-b", "h/900-x")
    quiet = _run(tree)
    assert quiet.returncode == 0, quiet.stdout + quiet.stderr
    assert "изменённых веткой" in quiet.stdout and ": 0" in quiet.stdout
    with (tree / "tasks" / "T-900-open.md").open("a", encoding="utf-8") as card:
        card.write("\nПравка ветки.\n")
    loud = _run(tree)
    assert loud.returncode == 1, loud.stdout + loud.stderr
    assert "tasks/T-900-open.md:9" in loud.stdout


# --- плохие образцы: каждый класс-ошибка ловит свой дефект (критерий H-070) ------


BAD_SAMPLES = {
    "T-901-quote-by-test.md": "названный источник tests/test_report.py::test_door_question",
    "T-902-quote-by-run.md": "снята по прогону",
    "T-903-owner-data-without-assumptions.md": "критерий на данных владельца",
    "T-904-path-rejected-by-hygiene.md": "отвергла бы гигиена",
}


@pytest.mark.parametrize("name", sorted(BAD_SAMPLES))
def test_bad_card_sample_written_by_the_branch_fails_the_step(tmp_path: Path, name: str) -> None:
    """Образец кладётся веткой в подложный репозиторий — шаг `verify` «цитаты
    карточек привязаны к коду» краснеет и называет карточку и класс."""
    tree = _repo_on_main(tmp_path, {})
    _git(tree, "checkout", "-q", "-b", "t/901-x")
    shutil.copy(BAD_CARDS / name, tree / "tasks" / name)
    result = _run(tree)
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"tasks/{name}" in result.stdout, result.stdout
    assert BAD_SAMPLES[name] in result.stdout, result.stdout


# --- шаблоны карточек -----------------------------------------------------------
