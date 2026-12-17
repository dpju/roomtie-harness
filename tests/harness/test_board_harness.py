"""Раздел «Роадмап харнесса» доски 2.0 (H-120) на синтетическом дереве.

Эпизод: панель H-003/H-114 показывала очередь H списком названий — без
источника, зависимостей и критерия, карточку открывали файлом. Раздел строится
на модели карточек H-109 и уроках H-115; здесь проверено, что три раздела
собраны по группе статуса, статусы вне трёх не пропадают, «Готово» идёт по дате
коммита реализации, у урока — счётчики и производный статус, а критерий приёмки
дошёл до страницы таблицей.

Пути синтетического дерева нарочно не те, что у Roomtie: раздел берёт их из
настроек (H-104).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


# Модули харнесса — импортом по пути `tools/`, а не загрузкой по файлу
# с подменой `sys.modules`: вторая копия `board_page` или `harness_config`
# разводила классы и подмены соседних модулей тестов того же процесса
# (`board_refresh` видел не тот `board_page`, `tree_state` не ловил чужой
# `ConfigError`) — под xdist это роняло тесты доски и `tasks.py state`.
# `import_module` отдаёт уже загруженную копию, если она есть.
harness_config: Any = tool("tools/harness_config.py")
board_data: Any = tool("tools/board_data.py")


def _section() -> Any:
    """Модуль раздела — при первом вызове, а не при сборе тестов: обход F-215
    до H-129, когда соседний модуль тестов подменял `harness_config` в
    `sys.modules`. Копия модуля теперь одна (`tools_import.tool`)."""
    return tool("tools/board_sections/harness.py")


CONFIG = """[docs]
roadmap = "plan/roadmap.md"
tasks = "cards"
handoff = "notes/handoff"
findings = "docs/FINDINGS.md"
ideas = "docs/ideas.md"
backlogs = []

[registry]
dir = "docs/decisions"
stale_days = 7

[board]
dir = "var/board"
serve_port = 49256

[git]
main = "main"
implementation_commit = "tools/check_handoff.py:COMMIT_TASK_RE"
"""

ROADMAP = "# Дорожная карта\n\n### M1. Веха\n\n**Задачи:** нет.\n"

DOD = (
    "| Что | Как проверяется | Ожидание |\n"
    "| --- | --- | --- |\n"
    "| поиск | стенд | находит `маркер-критерия` \\| и только |\n"
    "| verify | `python tasks.py verify` | зелёный |\n"
    "\n"
    "Абзац после таблицы\nпродолжается.\n"
)


def _card(number: str, title: str, status: str, extra: str = "", depends: str = "ничего") -> str:
    return (
        f"# {number}. {title}\n\n**Статус:** {status}\n"
        f"**Источник:** находка F-001 — эпизод {number}\n"
        f"**Зависит от:** {depends}\n\n## Контракт\n\nТекст.\n{extra}"
    )


LESSON = """# H-030. Замер ×3 перед порогом

**Статус:** урок — на оценке
**Источник:** находка F-094 — порог по одному замеру ронял verify
**Зависит от:** ничего

## Урок

**Когда:** ставишь порог времени.
**Инструкция:** замерь три раза под нагрузкой.
**Доказательство:** F-094 — порог падал под нагрузкой.
"""

LESSON_WITHDRAWN = LESSON.replace("H-030. Замер ×3 перед порогом", "H-031. Снятый урок").replace(
    "урок — на оценке", "урок — снят: не помог 2026-01-09"
)

CARDS = {
    "H-010-queued.md": _card("H-010", "Очередная", "в очереди — веха M-Harness2, волна 4 (/wave)"),
    "H-011-active.md": _card(
        "H-011", "Рабочая", "в работе — веха M-Harness2, волна 4", depends="H-010, T-001"
    ),
    "H-012-proposal.md": _card("H-012", "Предложенная", "предложение (ждёт решения человека)"),
    "H-013-done-old.md": _card(
        "H-013", "Старая сделанная", "готово", f"\n## Критерий приёмки\n\n{DOD}"
    ),
    "H-014-done-new.md": _card("H-014", "Новая сделанная", "готово — ветка `h/014`"),
    "H-015-closed.md": _card("H-015", "Закрытая", "закрыта решением владельца — не исполняется"),
    "H-016-unfinished.md": _card("H-016", "Без коммита", "готово"),
    "H-030-lesson.md": LESSON,
    "H-031-lesson.md": LESSON_WITHDRAWN,
}


def _record(verdicts: str, task: str) -> str:
    return (
        f"# Хендофф: итог {task}\n\n## Сделано в этой сессии\n\n* Задача: {task}.\n"
        "\n## Открытые решения владельца\n\nнет\n"
        "\n## Следующая задача по карте\n\nнет\n"
        f"\n## Оценки уроков\n\n{verdicts}\n"
        "\n## Технические заметки\n\nнет\n"
    )


RECORDS = {
    "2026-01-03-T-001.md": _record("- H-030: помогло — порог выдержал", "T-001"),
    "2026-01-04-T-002.md": _record(
        "- H-030: помогло — снова выдержал\n- H-030: без эффекта — не было порогов", "T-002"
    ),
    "2026-01-05-T-003.md": _record("- H-030: не различить — шум", "T-003"),
}


def _git(root: Path, *args: str, date: str | None = None) -> None:
    env = dict(os.environ)
    if date is not None:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = date
    subprocess.run(
        ["git", *args], cwd=root, env=env, check=True, capture_output=True, encoding="utf-8"
    )


def _tree(root: Path, *, git: bool = True) -> Path:
    for rel, text in (
        (".harness/config.toml", CONFIG),
        ("plan/roadmap.md", ROADMAP),
        *((f"cards/{name}", text) for name, text in CARDS.items()),
        *((f"notes/handoff/{name}", text) for name, text in RECORDS.items()),
        (".claude/outbox/H-014.md", "# отчёт\n"),
        # Признак коммита реализации — ссылка настроек на выражение этого файла.
        ("tools/check_handoff.py", (TOOLS / "check_handoff.py").read_text(encoding="utf-8")),
    ):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    if not git:
        return root
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "test")
    _git(root, "config", "commit.gpgsign", "false")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "docs: дерево", date="2026-01-01T09:00:00+03:00")
    # Пояса авторов разные: «новый» коммит позже по моменту, хотя строкой раньше.
    _git(
        root,
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "harness/feat(H-013): старая",
        date="2026-01-02T23:30:00-05:00",
    )
    _git(
        root,
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "feat(H-014): новая",
        date="2026-01-03T09:00:00+03:00",
    )
    return root


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return _tree(tmp_path / "repo")


def _collect(root: Path) -> dict[str, Any]:
    result: dict[str, Any] = _section().collect(root, harness_config.load(root))
    return result


def _groups(result: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    return {group["key"]: group["cards"] for group in result["data"]["groups"]}


def _by_id(result: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {card["id"]: card for cards in _groups(result).values() for card in cards}


def test_three_sections_in_order_with_titles(repo: Path) -> None:
    groups = _collect(repo)["data"]["groups"]
    assert [(g["key"], g["title"]) for g in groups] == [
        ("queue", "В очереди"),
        ("proposal", "Предложение"),
        ("done", "Готово"),
    ]


def test_active_inside_queue_first_with_milestone_mark(repo: Path) -> None:
    result = _collect(repo)
    queue = _groups(result)["queue"]
    assert [card["id"] for card in queue] == ["H-011", "H-010"]
    active, queued = queue
    assert active["active"] is True and queued["active"] is False
    assert (active["milestone"], active["wave"]) == ("M-Harness2", 4)
    assert active["depends_on"] == ["H-010", "T-001"]
    assert queued["depends_on"] == []
    assert queued["source"].startswith("находка F-001")
    assert [card["id"] for card in _groups(result)["proposal"]] == ["H-012"]
    assert result["data"]["count"] == 3


def test_other_statuses_land_in_done_with_label(repo: Path) -> None:
    cards = _by_id(_collect(repo))
    done_ids = [card["id"] for card in _groups(_collect(repo))["done"]]
    for number in ("H-015", "H-030", "H-031"):
        assert number in done_ids, number
    assert cards["H-015"]["label"] == "закрыта решением владельца — не исполняется"
    assert cards["H-013"]["label"] is None
    # У урока подпись — его метка: закрытый статус со следом, без второй подписи.
    assert cards["H-031"]["label"] is None
    assert cards["H-031"]["lesson"]["status"] == "урок — снят: не помог 2026-01-09"
    assert cards["H-030"]["label"] is None
    assert cards["H-030"]["lesson"]["status"] is None


def test_lessons_counters_and_marks(repo: Path) -> None:
    result = _collect(repo)
    cards = _by_id(result)
    assert cards["H-030"]["lesson"] == {
        "derived": "к продвижению",
        "status": None,
        "helped": 2,
        "harmed": 0,
        "no_effect": 1,
        "unclear": 1,
    }
    assert cards["H-031"]["lesson"]["derived"] == "снят"
    assert cards["H-010"]["lesson"] is None
    assert result["data"]["lessons"] == {"total": 2, "to_promote": 1, "to_withdraw": 0}


def test_section_in_snapshot_without_error(repo: Path) -> None:
    snapshot = board_data.build(repo, harness_config.load(repo))
    names = [item["name"] for item in snapshot["sections"]]
    assert "harness" in names
    assert "harness_queue" not in names, "временный раздел H-114 удаляется (заметка H-114)"
    section = next(item for item in snapshot["sections"] if item["name"] == "harness")
    assert section["error"] is None, section["error"]
    json.dumps(section, ensure_ascii=False)


# --- H-144: «В очереди» — работающая, готовые, ждущие -------------------------------

READY_CARDS = {
    "H-020-waits-queued.md": _card("H-020", "Ждёт очередную", "в очереди", depends="H-010"),
    "H-021-ready-done-dep.md": _card(
        "H-021", "Готова: зависимость сдана", "в очереди", depends="H-013 (правит то же)"
    ),
    "H-022-waits-two.md": _card(
        "H-022", "Ждёт две", "в очереди", depends="H-013, H-012; H-011 — если через сервер"
    ),
    "H-023-unknown-dep.md": _card(
        "H-023", "Зависимость вне каталога", "в очереди", depends="H-999"
    ),
    "H-024-text-dep.md": _card(
        "H-024", "Зависимость текстом", "в очереди", depends="после слияния волны"
    ),
    "H-025-closed-dep.md": _card("H-025", "Ждёт закрытую", "в очереди", depends="H-015"),
}


@pytest.fixture
def ready_repo(tmp_path: Path) -> Path:
    root = _tree(tmp_path / "ready", git=False)
    for name, text in READY_CARDS.items():
        (root / "cards" / name).write_text(text, encoding="utf-8")
    return root


def test_queue_orders_active_then_ready_then_waiting(ready_repo: Path) -> None:
    """H-144: готовую карточку видно сразу — она стоит выше ждущих, по номеру."""
    queue = _groups(_collect(ready_repo))["queue"]
    assert [card["id"] for card in queue] == [
        "H-011",  # в работе — первой, даже ждущая
        "H-010",
        "H-021",  # готовые: зависимостей нет или все сданы
        "H-020",
        "H-022",
        "H-023",
        "H-024",
        "H-025",  # ждущие — по номеру
    ]
    cards = {card["id"]: card for card in queue}
    assert cards["H-010"]["ready"] is True and cards["H-010"]["waits"] == []
    assert cards["H-021"]["ready"] is True and cards["H-021"]["waits"] == []
    assert cards["H-020"]["ready"] is False and cards["H-020"]["waits"] == ["H-010"]
    # Сданная H-013 не названа; предложение H-012 и работающая H-011 — не сданы.
    assert cards["H-022"]["waits"] == ["H-012", "H-011"]
    # «Закрыта решением владельца» — не «готово» (модель H-109): ждёт, видно чего.
    assert cards["H-025"]["waits"] == ["H-015"]
    # Работающая тоже несёт пометку: T-001 в дорожной карте нет.
    assert cards["H-011"]["waits"] == ["H-010", "T-001 (нет в каталоге)"]
    # Вне очереди пометок нет: порядок «Предложение» и «Готово» не меняется.
    for key in ("proposal", "done"):
        for card in _groups(_collect(ready_repo))[key]:
            assert card["ready"] is False and card["waits"] == [], card["id"]


def test_unknown_dependency_waits_with_incompleteness(ready_repo: Path) -> None:
    """Зависимость вне каталога и «Зависит от» текстом — не готовая карточка, а
    ждущая с причиной и строкой неполноты раздела."""
    result = _collect(ready_repo)
    cards = _by_id(result)
    assert cards["H-023"]["ready"] is False
    assert cards["H-023"]["waits"] == ["H-999 (нет в каталоге)"]
    assert cards["H-024"]["ready"] is False
    assert cards["H-024"]["waits"] == ["«Зависит от» не разобрано"]
    text = "\n".join(result["incomplete"])
    assert "H-023-unknown-dep.md: зависимость H-999 — нет в каталоге" in text
    assert "H-024-text-dep.md" in text and "Зависит от" in text


# --- H-144: «Принять» у сданного предложения — «готово» (решение владельца 7.12.2026) ---

DELIVERED = _card("H-017", "Сданное предложение", "предложение (ждёт одобрения сделанного)")


@pytest.fixture
def delivered_repo(repo: Path) -> Path:
    """Предложение H-017, реализация которого уже в основной ветке (как H-026 —
    3cf05b2, H-072 — 935c0b4 в дереве проекта), рядом с несделанной идеей H-012."""
    (repo / "cards" / "H-017-delivered.md").write_text(DELIVERED, encoding="utf-8")
    (repo / "docs" / "decisions").mkdir(parents=True)
    (repo / "docs" / "decisions" / "README.md").write_text("# Реестр\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "docs: предложение H-017")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "feat(H-017): реализация")
    return repo


def test_accepted_delivered_proposal_goes_to_done_not_queue(delivered_repo: Path) -> None:
    """Сданное предложение после «Принять» — «готово»: в очередь не встаёт, и
    `/harness-drain` не взял бы его второй раз; идея — «в очереди»."""
    decisions: Any = tool("tools/decisions.py")
    done = decisions.answer_proposal(delivered_repo, "H-017", "accept")
    assert done.card_status == "готово"
    idea = decisions.answer_proposal(delivered_repo, "H-012", "accept")
    assert idea.card_status == "в очереди"
    groups = _groups(_collect(delivered_repo))
    assert "H-017" in [card["id"] for card in groups["done"]]
    assert "H-017" not in [card["id"] for card in groups["queue"]]
    assert "H-012" in [card["id"] for card in groups["queue"]]
    text = (delivered_repo / "cards" / "H-017-delivered.md").read_text(encoding="utf-8")
    assert "**Статус:** готово\n" in text
    assert "реализация уже в основной ветке (" in text and "статус «готово»" in text
    # Запись реестра называет итоговый статус.
    source = done.record.fields["Источник"]
    assert "итог — статус карточки — «готово»: реализация уже в основной ветке" in source
    assert "итог — статус карточки — «в очереди»" in idea.record.fields["Источник"]
