"""Путь из несделанной карточки сверяется с гигиеной репозитория (H-064).

Находка F-153: карточка T-144 и ADR-0042 назвали артефактом логотипы `.svg`, а
`tools/check_secrets.py` запрещает любой `.svg` в дереве. Противоречие нашёл
исполнитель первым прогоном гигиены, а не автор карточки при постановке.

Проверка `tools/check_card_paths.py` берёт пути в обратных кавычках из строки
«Артефакт» и раздела «Контракт» несделанных T-карточек, прогоняет их через
`check_secrets.check` и печатает ошибку с карточкой, путём и правилом, если
гигиена путь отвергла бы, а карточка допуск не оговаривает (H-070: была
предупреждением). Шаг `verify` — тот же, что у цитат карточек, и перечень тот
же — карточки, изменённые веткой; подложное дерево без git — флагом `--all`.

Здесь — подложное дерево с карточками на каждый случай и прогон по настоящему
`tasks/` на ложные срабатывания.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
QUOTES_CHECKER = ROOT / "tools" / "check_card_quotes.py"
PATHS_CHECKER = ROOT / "tools" / "check_card_paths.py"


paths = tool("tools/check_card_paths.py")
secrets = tool("tools/check_secrets.py")


# --- подложное дерево -----------------------------------------------------------


def _card(
    artefact: str = "`static/img/foo.svg`",
    contract: str = "Логотип кладётся в каталог статики.",
    extra: str = "",
    header: str = "# T-900. Карточка в работе",
) -> str:
    return f"""{header}

**Этап:** 9
**Артефакт:** {artefact}
**Слой:** interfaces/api
**Зависит от:** ничего

## Контракт

{contract}

## Критерий приёмки

| Что | Как проверяется | Ожидание |
| --- | --- | --- |
| Логотип | тест `tests/interfaces/test_logo.py` | виден |
{extra}
## Вне scope

`src/interior/domain/`.
"""


def _tree(tmp_path: Path, cards: dict[str, str], findings: str | None = None) -> Path:
    tasks = tmp_path / "tasks"
    tasks.mkdir()
    for name, text in cards.items():
        (tasks / name).write_text(text, encoding="utf-8")
    if findings is not None:
        docs = tmp_path / "docs"
        docs.mkdir()
        (docs / "FINDINGS.md").write_text(findings, encoding="utf-8")
    return tmp_path


def test_forbidden_artefact_path_is_an_error(tmp_path: Path) -> None:
    """Критерий приёмки: `static/img/foo.svg` в «Артефакте» — одно предупреждение
    с именем карточки и путём."""
    tree = _tree(tmp_path, {"T-900-logo.md": _card()})
    found = paths.check(tree, done=set())
    assert [(w.card, w.path) for w in found] == [("tasks/T-900-logo.md", "static/img/foo.svg")]
    rendered = found[0].render()
    assert "tasks/T-900-logo.md" in rendered
    assert "static/img/foo.svg" in rendered
    assert ".svg" in found[0].rule


def test_data_allowed_mention_silences_card(tmp_path: Path) -> None:
    """Критерий приёмки: та же карточка с упоминанием `DATA_ALLOWED` — 0."""
    contract = "Логотип — допуск `DATA_ALLOWED` в `tools/check_secrets.py`, ждёт владельца."
    tree = _tree(tmp_path, {"T-900-logo.md": _card(contract=contract)})
    assert paths.check(tree, done=set()) == []


def test_done_cards_are_not_checked(tmp_path: Path) -> None:
    """Критерий приёмки: сделанная карточка — 0 (T — по коммиту реализации)."""
    tree = _tree(tmp_path, {"T-903-done.md": _card()})
    assert paths.check(tree, done={"T-903"}) == []


def test_harness_cards_are_not_checked(tmp_path: Path) -> None:
    """Контракт H-064 называет только `tasks/T-*.md`: и открытая, и сделанная
    H-карточка не проверяются."""
    tree = _tree(
        tmp_path,
        {
            "H-900-open.md": _card(header="# H-900. Открытая\n\n**Статус:** в очереди"),
            "H-901-done.md": _card(header="# H-901. Сделанная\n\n**Статус:** готово"),
        },
    )
    assert paths.check(tree, done=set()) == []


def test_each_hygiene_rule_is_seen(tmp_path: Path) -> None:
    # Секреты, допуск `fixtures/` и `DATA_SUFFIXES` — все правила гигиены.
    for index, token in enumerate(
        [
            ".env",
            "deploy/credentials.json",
            "fixtures/plans/plan-01.pdf",
            "fixtures/photo.png",
            "data/catalog.sqlite3",
            "export/bill.xlsx",
        ]
    ):
        (tmp_path / str(index)).mkdir()
        tree = _tree(tmp_path / str(index), {"T-900-a.md": _card(artefact=f"`{token}`")})
        assert [w.path for w in paths.check(tree, done=set())] == [token]


@pytest.mark.parametrize(
    "token",
    ["src/interior/domain/catalog.py", "tests/harness/test_x.py::test_y"],
)
def test_allowed_or_not_a_path_is_quiet(tmp_path: Path, token: str) -> None:
    """Пути, которые гигиена пропустит, и то, что путём файла в дереве не
    является: каталог, путь вне дерева, код, команда. Последний — допуск
    логотипа `DATA_ALLOWED`, записанный от пакета (`src/interior/` подставляется)."""
    tree = _tree(tmp_path, {"T-900-a.md": _card(artefact=f"`{token}`", contract=f"См. `{token}`.")})
    assert paths.check(tree, done=set()) == []


# --- настоящее дерево -----------------------------------------------------------


# --- запуск -------------------------------------------------------------------
