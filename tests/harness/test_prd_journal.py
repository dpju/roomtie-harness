"""Журнал PRD вместо хендоффа в инструментах (H-170, раздел проекта «Журнал PRD вместо хендоффа»).

Эпизод: 238 записей хендоффа; «почему изменилось» не было привязано к задаче,
а правка записи в коммите красила `verify` (F-240, H-150). Харнесс 3.0 пишет
состояние работы в журнал PRD, и код, читавший хендофф, читает журнал:

* `tools/lessons.py` считает оценки уроков из поля «Оценки уроков» записей
  журнала наравне с архивом хендоффа;
* `prd.py check` (шаг `verify`) ловит смену статуса без записи: у PRD дальше
  IDEA каждая отметка перехода стоит за записью роли перехода, цепочка
  отметок доходит до статуса `prd.md`;
* `python tasks.py state` печатает PRD в работе (статус, роль, аренда),
  действия владельца из журналов и открытые вопросы PRD.

Сценарии — на синтетическом дереве (урок F-002: проверка, не испытанная на
подложных данных, молчит на всём).
"""

from __future__ import annotations

import json
from pathlib import Path

from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]

lessons = tool("tools/lessons.py")
model = tool("tools/prd_model.py")
prd = tool("tools/prd.py")
tree_state = tool("tools/tree_state.py")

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
dir = ".claude/board"
serve_port = 49256

[prd]
dir = "prd"

[git]
main = "main"
implementation_commit = "tools/check_handoff.py:COMMIT_TASK_RE"
"""
"""Пути нарочно не те, что у Roomtie: модули берут их из настроек (H-104)."""

HARNESS3 = """
[harness3]
max_teamleads = 3
poll_seconds = 5
verify_full_slots = 1
verify_full_workers = 9
verify_short_slots = 2
verify_short_workers = 4
verify_worker_ceiling = 17
card_check_workers = 2
leases_dir = "var/leases"
pause_file = "var/pause"
heartbeat_file = "var/heartbeat"
poke_file = "var/poke"

[harness3.roles.product]
model = "opus"
process = "interactive"
permission_mode = "acceptEdits"

[harness3.roles.teamlead]
model = "opus"
process = "headless"
permission_mode = "auto"

[harness3.roles.programmer]
model = "opus"
process = "subagent"
permission_mode = "auto"

[harness3.roles.tester]
model = "sonnet"
process = "headless"
permission_mode = "auto"

[harness3.roles.scm]
model = "sonnet"
process = "headless"
permission_mode = "auto"
"""
"""Раздел 3.0 — только там, где тест читает аренды: без него `state` честно
пишет, что аренд не прочесть."""

LESSON = """# H-500. Замер ×3 перед порогом времени

**Статус:** урок — на оценке
**Источник:** находка F-094 — порог по одному замеру ронял verify под нагрузкой

## Урок

**Когда:** ставишь порог времени тесту или шагу по замеру.
**Инструкция:** замерь три раза под нагрузкой и округли максимум вверх до минуты.
**Доказательство:** F-094 — порог по одному замеру падал на загруженной машине.
"""

DAY = "2026-12-10"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


def _tree(tmp_path: Path, config: str = CONFIG) -> Path:
    root = tmp_path / "repo"
    _write(root / ".harness" / "config.toml", config)
    _write(root / "cards" / "H-500-zamer.md", LESSON)
    (root / "notes" / "handoff").mkdir(parents=True)
    _write(root / "prd" / "ORDER", "# порядок беклога\n")
    _write(root / "prd" / "TEMPLATE.md", model.render_template())
    return root


def _counter(start: int) -> object:
    numbers = iter(range(start, 1000))
    return lambda: f"PRD-{next(numbers):03d}"


def _new(root: Path, start: int = 1, title: str = "Заказчик видит смету") -> Path:
    path: Path = prd.new(root, title, "исправление", reserve=_counter(start))
    return path


def _entry(role: str, *, lessons_value: str = "нет", owner: str = "нет", mark: str = "") -> str:
    """Запись журнала в форме `prd.py journal`; `mark` — отметка `prd.py move`."""
    text = (
        f"\n## {DAY} — {role}\n\n"
        f"**Сделано:** шаг роли {role}\n"
        "**Заметки для следующей роли:** нет\n"
        "**Пересечения с другими PRD:** нет\n"
        f"**Действия владельца:** {owner}\n"
        f"**Оценки уроков:** {lessons_value}\n"
    )
    return text + (f"**Переход:** {mark}\n" if mark else "")


def _append(path: Path, text: str) -> None:
    journal = path / "journal.md"
    _write(journal, journal.read_text(encoding="utf-8") + text)


def _set_status(path: Path, status: str, comment: str = "") -> None:
    """Статус `prd.md` правкой файла — как это сделала бы роль в обход `move`."""
    text = (path / "prd.md").read_text(encoding="utf-8")
    text = model.set_line(text, model.F_STATUS, f"{status} ({DAY})")
    if comment:
        text = model.set_line(text, model.F_COMMENT, comment)
    _write(path / "prd.md", text)


def _fill_fix(path: Path) -> None:
    """Поля «исправления» для R4D: что сломано и DoD."""
    text = (path / "prd.md").read_text(encoding="utf-8")
    text = model.set_line(text, "Что сломано", "смета падает на пустом проекте")
    text = text.replace(
        "| --- | --- | --- |\n", "| --- | --- | --- |\n| смета видна | тест | так |\n", 1
    )
    _write(path / "prd.md", text)


def _problems(root: Path) -> str:
    return "\n".join(problem.render() for problem in prd.check(root))


# --- оценки уроков из журнала PRD (критерий приёмки, строка 1) -------------------------


def test_lesson_verdict_from_prd_journal_counts(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    first, second = _new(root), _new(root, start=2, title="Второй")
    _append(first, _entry("teamlead", lessons_value="H-500: помогло — замер T-010 выдержал"))
    _append(second, _entry("tester", lessons_value="нет"))
    state = next(s for s in lessons.scan(root).states if s.lesson.id == "H-500")
    assert state.derived == lessons.ON_REVIEW
    assert len(state.helped) == 1 and state.helped[0].startswith(
        "prd/PRD-001-zakazchik-vidit-smetu/journal.md:"
    ), state.helped
    _append(
        second,
        _entry(
            "tester",
            lessons_value="- H-500: помогло — замер F-094 нашёл выброс\n"
            "- H-500: без эффекта — второй порог не задевали",
        ),
    )
    state = next(s for s in lessons.scan(root).states if s.lesson.id == "H-500")
    assert state.derived == lessons.TO_PROMOTE, "две записи журнала — две сессии"
    assert len(state.no_effect) == 1
    assert lessons.check(root) == []
    assert any("H-500 — к продвижению" in line for line in lessons.action_lines(root))


def test_bad_journal_verdict_is_named_with_place(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    path = _new(root)
    _append(path, _entry("tester", lessons_value="H-500: полезно — не то слово"))
    _append(path, _entry("tester", lessons_value="H-777: помогло — карточки нет"))
    messages = [problem.render() for problem in lessons.check(root)]
    assert any("journal.md:" in m and "слово не из перечня" in m for m in messages), messages
    assert any("H-777: урока с таким номером нет" in m for m in messages), messages


# --- смена статуса без записи — ошибка (критерий приёмки, строка 2) --------------------


def test_status_beyond_idea_without_transition_mark_is_an_error(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    path = _new(root)
    _fill_fix(path)
    assert prd.check(root) == [], _problems(root)
    _set_status(path, "R4D")
    out = _problems(root)
    assert "journal.md: Переход — статус R4D, а отметки перехода в журнале нет" in out, out


def test_recorded_transition_passes(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    path = _new(root)
    _fill_fix(path)
    _append(path, _entry("product", mark=f"IDEA (черновик) → R4D — product, {DAY}"))
    _set_status(path, "R4D")
    assert prd.check(root) == [], _problems(root)


def test_mark_without_entry_of_its_role_is_an_error(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    path = _new(root)
    _fill_fix(path)
    _append(path, _entry("product", mark=f"IDEA (черновик) → R4D — product, {DAY}"))
    _append(path, _entry("product", mark=f"R4D → IN PROGRESS — teamlead, {DAY}"))
    _set_status(path, "IN PROGRESS")
    out = _problems(root)
    assert "R4D → IN PROGRESS — нет записи роли teamlead после предыдущего перехода" in out, out


def test_broken_chain_and_unreadable_mark_are_errors(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    path = _new(root)
    _fill_fix(path)
    _append(path, _entry("product", mark=f"IDEA (черновик) → R4D — product, {DAY}"))
    _append(path, _entry("tester", mark=f"QA → READY — tester, {DAY}"))
    _append(path, _entry("tester", mark="готово"))
    _set_status(path, "READY")
    out = _problems(root)
    assert "QA → READY — переход не из R4D, куда вела предыдущая отметка" in out, out
    assert "отметка перехода не разобрана: «готово»" in out, out


def test_repository_prd_pass_the_transition_check() -> None:
    """`prd/` проекта — данные ролей: проверка включена без исключений и с ними
    молчит (17 PRD в IDEA на 10.12.2026, H-170)."""
    assert prd.check(ROOT) == [], "\n".join(p.render() for p in prd.check(ROOT))


# --- точка старта: tasks.py state (критерий приёмки, строка 3) -------------------------


def test_state_shows_prd_in_work_with_role_and_lease(tmp_path: Path) -> None:
    root = _tree(tmp_path, CONFIG + HARNESS3)
    idle = _new(root, title="Ждёт в черновике")
    _append(idle, _entry("product", owner="одобрить список"))
    busy = _new(root, start=2, title="Смета видна")
    _fill_fix(busy)
    _append(busy, _entry("product", mark=f"IDEA (черновик) → R4D — product, {DAY}"))
    _append(busy, _entry("teamlead", owner="выдать ключ: setx KEY …"))
    _set_status(busy, "IN PROGRESS")
    _write(
        root / "var" / "leases" / "PRD-002-teamlead.json",
        json.dumps({"prd": "PRD-002", "role": "teamlead", "pid": 4242}),
    )
    lines = tree_state.section_prd_work(root)
    text = "\n".join(lines)
    assert "PRD-002 — Смета видна — IN PROGRESS" in text, text
    assert f"последняя запись: teamlead, {DAY}" in text, text
    assert "аренда: teamlead, процесс 4242" in text, text
    assert "PRD-001" not in text, "черновик IDEA — не в работе"
    owner = "\n".join(tree_state.section_prd_owner(root))
    assert "выдать ключ: setx KEY … — PRD-002" in owner, owner
    assert "одобрить список — PRD-001" in owner, owner


def test_state_shows_open_prd_questions(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    path = _new(root)
    text = (path / "prd.md").read_text(encoding="utf-8")
    text = text.replace(
        "| --- | --- | --- | --- |\n",
        "| --- | --- | --- | --- |\n| Порог 60 или 80? | владелец | | |\n"
        "| Цвет кнопки? | продакт | синий | 2026-12-09 |\n",
        1,
    )
    _write(path / "prd.md", text)
    lines = tree_state.section_prd_questions(root)
    assert lines[0] == "открытых вопросов 1 в 1 PRD", lines
    assert "PRD-001 (IDEA): 1 — владелец 1" in lines, lines
    assert all("Цвет кнопки" not in line for line in lines), "отвеченный не открыт"
