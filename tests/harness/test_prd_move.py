"""Переходы статусов PRD, журнал и порядок беклога: `prd.py move/journal/order` (H-158).

Харнесс 2.0 писал статус карточки рукой, и признаком он не служил; записи
хендоффа не проверяли, что сессия сделала переход. В 3.0 статус PRD — признак
для диспетчера, поэтому закреплено:

* каждая строка таблицы «Статусы и переходы» проекта: верная роль проходит,
  чужая — отказ; новая строка таблицы без теста — красный тест полноты;
* перехода без записи журнала роли после предыдущего перехода нет;
* REJECTED и возврат из QA — только с комментарием;
* журнал только дописывается: прежние байты на месте;
* PRD проводится руками от IDEA до READY (и дальше) во временном корне;
* `order` переставляет номер, не трогая прочего; `move` толкает диспетчер.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import pytest
from tools_import import load_file, tool

ROOT = Path(__file__).resolve().parents[2]

prd = tool("tools/prd.py")
model = tool("tools/prd_model.py")
harness_config = tool("tools/harness_config.py")

BASE_CONFIG = """[docs]
roadmap = "product/roadmap.md"
tasks = "tasks"
handoff = "docs/handoff"
findings = "docs/FINDINGS.md"
ideas = "docs/harness-ideas.md"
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
implementation_commit = "tools/check_handoff.py:COMMIT_TASK_RE"
"""


def _harness3_section() -> str:
    """Раздел `[harness3]` настроек репозитория: пределы и толчок — из проекта."""
    lines = (ROOT / ".harness" / "config.toml").read_text(encoding="utf-8").splitlines()
    start = lines.index("[harness3]")
    out: list[str] = []
    for line in lines[start:]:
        if line.startswith("[") and not line.startswith("[harness3"):
            break
        out.append(line)
    return "\n".join(out) + "\n"


CONFIG = BASE_CONFIG + "\n" + _harness3_section()
DAY = date(2026, 12, 9)
NUMBER = "PRD-001"
SHA = "3f9c2ab7d41e0c88b5a6e2f1d09a7c3b4e5f6a71"
SHORT_OK = "OK (уровень: по затронутому; не исполнялись группы: blender)"


@dataclass
class FakeGit:
    """Git для временного корня: вершины веток, слитые коммиты и записи раннера
    (`interior-verified.json`: вершина → ключ уровня, H-178)."""

    tips: dict[str, str] = field(default_factory=dict)
    merged_shas: set[str] = field(default_factory=set)
    verified: dict[str, str] = field(default_factory=dict)
    prd_only: set[str] = field(default_factory=set)
    """Коммиты, после которых в ветке менялись только файлы PRD."""

    def view(self) -> object:
        return prd.GitView(
            tip=self.tips.get,
            merged=lambda sha: any(full.startswith(sha) for full in self.merged_shas),
            verified=lambda sha: next(
                (level for full, level in self.verified.items() if full.startswith(sha)), None
            ),
            prd_only_since=lambda sha, _branch: any(full.startswith(sha) for full in self.prd_only),
        )


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


@pytest.fixture
def tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv(model.ROLE_ENV, raising=False)
    _write(tmp_path / ".harness" / "config.toml", CONFIG)
    _write(tmp_path / "prd" / "ORDER", "# порядок беклога\n")
    _write(tmp_path / "prd" / "TEMPLATE.md", model.render_template())
    return tmp_path


def _counter(start: int = 1) -> Callable[[], str]:
    numbers = iter(range(start, 1000))
    return lambda: f"PRD-{next(numbers):03d}"


def _new(tree: Path, start: int = 1, kind: str = "продукт") -> Path:
    path: Path = prd.new(tree, "Заказчик видит смету", kind, today=DAY, reserve=_counter(start))
    return path


def _prd(path: Path) -> Path:
    return path / str(model.PRD_FILE)


def _set(path: Path, name: str, value: str) -> None:
    prd_path = _prd(path)
    _write(prd_path, model.set_line(prd_path.read_text(encoding="utf-8"), name, value))


def _replace(path: Path, old: str, new: str) -> None:
    prd_path = _prd(path)
    text = prd_path.read_text(encoding="utf-8")
    assert old in text
    _write(prd_path, text.replace(old, new, 1))


def _status(path: Path) -> str:
    return str(model.state_of(model.parse_prd(_prd(path).read_text(encoding="utf-8"))).render())


def _snapshot(path: Path) -> dict[str, bytes]:
    return {name: (path / name).read_bytes() for name in model.FILES}


# --- подготовка условия каждой строки таблицы ----------------------------------------


def _fill_draft(path: Path, _git: FakeGit) -> None:
    _set(path, model.F_LAUNCH, "сразу")
    _set(path, model.F_AUTODEPLOY, "да")
    _set(path, model.F_PROBLEM, "Заказчик не видит итог закупки")
    _set(path, model.F_STORY, "Открываю проект и вижу смету")
    _replace(path, "| --- | --- | --- |\n", "| --- | --- | --- |\n| смета видна | тест | так |\n")


QUESTION = "| Сколько позиций? | владелец |  |  |"
ANSWERED = "| Сколько позиций? | владелец | до 200 | 2026-12-09 |"


def _ask(path: Path, _git: FakeGit) -> None:
    _replace(path, "| --- | --- | --- | --- |\n", f"| --- | --- | --- | --- |\n{QUESTION}\n")


def _answer(path: Path, _git: FakeGit) -> None:
    _replace(path, QUESTION, ANSWERED)


def _design(path: Path, _git: FakeGit) -> None:
    design = path / model.DESIGN_FILE
    _write(design, design.read_text(encoding="utf-8") + "\nКарточки: H-900 — смета.\n")


def _approve(path: Path, _git: FakeGit) -> None:
    _set(path, model.F_APPROVAL, "2026-12-09, «делаем»")


def _branch(_path: Path, git: FakeGit) -> None:
    git.tips[f"p/{NUMBER}"] = SHA
    git.verified[SHA] = "product"


def _merge(_path: Path, git: FakeGit) -> None:
    git.merged_shas.add(SHA)
    git.verified[SHA] = model.VERIFY_FULL_LEVEL_KEY


def _nothing(_path: Path, _git: FakeGit) -> None:
    return None


@dataclass(frozen=True)
class Step:
    source: str
    """Откуда, как `State.render()`; `*` — строка «из любого»."""
    target: str
    prepare: Callable[[Path, FakeGit], None]
    done: str = "сделано"
    comment: str = ""


STEPS: dict[tuple[str, str], Step] = {
    (s.source, s.target): s
    for s in (
        Step("IDEA (черновик)", "проверка", _fill_draft),
        Step("IDEA (проверка)", "вопросы", _ask),
        Step("IDEA (вопросы)", "проверка", _answer),
        Step("IDEA (проверка)", "на одобрении", _design),
        Step("IDEA", "R4D", _approve),
        Step("R4D", "IN PROGRESS", _nothing),
        Step("IN PROGRESS", "QA", _branch, done=f"короткий verify: {SHORT_OK}; вершина {SHA[:7]}"),
        Step("QA", "IN PROGRESS", _nothing, comment="пункт DoD 1 не прошёл"),
        Step("QA", "READY", _merge, done=f"verify --full: {model.VERIFY_FULL_OK}; {SHA[:9]}"),
        Step("READY", "DEPLOY", _nothing),
        Step("DEPLOY", "PROD", _nothing),
        Step("*", "REJECTED", _nothing, comment="владелец: не делаем"),
    )
}

HAPPY = [
    ("IDEA (черновик)", "проверка"),
    ("IDEA (проверка)", "вопросы"),
    ("IDEA (вопросы)", "проверка"),
    ("IDEA (проверка)", "на одобрении"),
    ("IDEA", "R4D"),
    ("R4D", "IN PROGRESS"),
    ("IN PROGRESS", "QA"),
    ("QA", "READY"),
    ("READY", "DEPLOY"),
    ("DEPLOY", "PROD"),
]
"""Путь PRD от черновика до PROD; возврат из QA и отклонение — ответвления."""


def _key(transition: object) -> tuple[str, str]:
    source = transition.source  # type: ignore[attr-defined]
    target = transition.target  # type: ignore[attr-defined]
    return ("*" if source is None else source.render(), target.stage or target.status)


def _role(transition_key: tuple[str, str]) -> str:
    found = next(t for t in model.TRANSITIONS if _key(t) == transition_key)
    return str(found.role)


def _run(tree: Path, path: Path, git: FakeGit, key: tuple[str, str], role: str = "") -> str:
    step = STEPS[key]
    step.prepare(path, git)
    role = role or _role(key)
    prd.journal(tree, NUMBER, role, {"Сделано": step.done}, today=DAY)
    return str(
        prd.move(
            tree, NUMBER, step.target, role=role, comment=step.comment, today=DAY, git=git.view()
        )
    )


def _prefix(key: tuple[str, str]) -> list[tuple[str, str]]:
    if key in HAPPY:
        return HAPPY[: HAPPY.index(key)]
    if key == ("QA", "IN PROGRESS"):
        return HAPPY[: HAPPY.index(("QA", "READY"))]
    return []


# --- каждая строка таблицы: верная роль проходит, чужая — отказ (строка 1) -----------


def test_every_project_row_has_a_case() -> None:
    assert {_key(t) for t in model.TRANSITIONS} == set(STEPS)
    assert {t.role for t in model.TRANSITIONS} <= set(harness_config.ROLE_NAMES)
    assert model.CREATE_ROLE in harness_config.ROLE_NAMES


def test_row_right_role_passes_and_other_roles_are_refused(tree: Path) -> None:
    for key in list(STEPS):
        path, git = _new(tree), FakeGit()
        for earlier in _prefix(key):
            _run(tree, path, git, earlier)
        step, right = STEPS[key], _role(key)
        step.prepare(path, git)
        for role in harness_config.ROLE_NAMES:
            prd.journal(tree, NUMBER, role, {"Сделано": step.done}, today=DAY)
        for role in harness_config.ROLE_NAMES:
            if role == right:
                continue
            before = _snapshot(path)
            with pytest.raises(prd.PrdError, match=f"переход роли {right}, а не {role}"):
                prd.move(tree, NUMBER, step.target, role=role, comment=step.comment, git=git.view())
            assert _snapshot(path) == before
        shown = prd.move(
            tree, NUMBER, step.target, role=right, comment=step.comment, today=DAY, git=git.view()
        )
        assert shown.endswith(_status(path))
        # Каждый переход — с чистого каталога: PRD снят, порядок — как у фикстуры.
        shutil.rmtree(path)
        _write(tree / "prd" / "ORDER", "# порядок беклога\n")


def test_transition_outside_the_table_is_refused(tree: Path) -> None:
    path = _new(tree)
    prd.journal(tree, NUMBER, "product", {}, today=DAY)
    with pytest.raises(prd.PrdError, match="такого перехода нет в таблице"):
        prd.move(tree, NUMBER, "READY", role="product", git=FakeGit().view())
    with pytest.raises(prd.PrdError, match="командой new"):
        prd.move(tree, NUMBER, "IDEA", role="product", git=FakeGit().view())
    assert _status(path) == "IDEA (черновик)"


# --- запись журнала (строка 2) -------------------------------------------------------


def test_move_without_a_journal_entry_is_refused(tree: Path) -> None:
    path = _new(tree)
    _fill_draft(path, FakeGit())
    before = _snapshot(path)
    with pytest.raises(prd.PrdError, match="нет записи журнала роли product"):
        prd.move(tree, NUMBER, "проверка", role="product", git=FakeGit().view())
    assert _snapshot(path) == before


def test_journal_only_appends(tree: Path) -> None:
    path, git = _new(tree), FakeGit()
    journal = path / model.JOURNAL_FILE
    previous = journal.read_bytes()
    for key in HAPPY[:3]:
        _run(tree, path, git, key)
        current = journal.read_bytes()
        assert current.startswith(previous) and len(current) > len(previous)
        previous = current
    entries, errors = model.parse_journal(journal.read_text(encoding="utf-8"))
    assert errors == []
    assert [e.role for e in entries] == ["product", "teamlead", "product"]
    assert all(model.JOURNAL_TRANSITION in e.fields for e in entries)
    assert prd.check(tree) == []


# --- комментарий (строка 3) ----------------------------------------------------------


def test_rejected_without_a_comment_is_refused(tree: Path) -> None:
    path = _new(tree)
    prd.journal(tree, NUMBER, "product", {"Сделано": "владелец отказал"}, today=DAY)
    before = _snapshot(path)
    with pytest.raises(prd.PrdError, match="Комментарий к статусу"):
        prd.move(tree, NUMBER, "REJECTED", role="product", git=FakeGit().view())
    with pytest.raises(prd.PrdError, match="без комментария"):
        prd.reject(tree, NUMBER, " ", role="product", git=FakeGit().view())
    assert _snapshot(path) == before
    prd.reject(tree, NUMBER, "владелец: не делаем", role="product", today=DAY, git=FakeGit().view())
    doc = model.parse_prd(_prd(path).read_text(encoding="utf-8"))
    assert doc.status == "REJECTED" and doc.value(model.F_COMMENT) == "владелец: не делаем"


# --- сценарий IDEA → READY во временном корне (строка 5) ------------------------------


def test_prd_walks_from_idea_to_ready_and_prod(tree: Path) -> None:
    path, git = _new(tree), FakeGit()
    seen = [_status(path)]
    for key in HAPPY:
        _run(tree, path, git, key)
        seen.append(_status(path))
    assert seen == [
        "IDEA (черновик)",
        "IDEA (проверка)",
        "IDEA (вопросы)",
        "IDEA (проверка)",
        "IDEA (на одобрении)",
        "R4D",
        "IN PROGRESS",
        "QA",
        "READY",
        "DEPLOY",
        "PROD",
    ]
    doc = model.parse_prd(_prd(path).read_text(encoding="utf-8"))
    assert doc.lines[model.F_STATUS] == f"PROD ({DAY.isoformat()})"
    assert prd.check(tree) == []
    assert prd.listing(tree) == [f"{NUMBER} — Заказчик видит смету — PROD — {DAY.isoformat()}"]


# --- условия, проверяемые машиной ----------------------------------------------------


def _to(tree: Path, key: tuple[str, str]) -> tuple[Path, FakeGit]:
    path, git = _new(tree), FakeGit()
    for earlier in _prefix(key):
        _run(tree, path, git, earlier)
    return path, git


def test_draft_needs_r4d_fields_except_approval(tree: Path) -> None:
    _new(tree)
    prd.journal(tree, NUMBER, "product", {}, today=DAY)
    with pytest.raises(prd.PrdError, match="«Проблема» пусто") as caught:
        prd.move(tree, NUMBER, "проверка", role="product", git=FakeGit().view())
    assert "Одобрение владельца" not in str(caught.value)


def test_launch_waits_and_teamlead_places_are_limited(tree: Path) -> None:
    path, git = _to(tree, ("R4D", "IN PROGRESS"))
    prd.journal(tree, NUMBER, "teamlead", {}, today=DAY)
    _set(path, model.F_LAUNCH, "ждать")
    with pytest.raises(prd.PrdError, match="Запуск: ждать"):
        prd.move(tree, NUMBER, "IN PROGRESS", role="teamlead", git=git.view())
    _set(path, model.F_LAUNCH, "сразу")
    limit = harness_config.load(tree).harness3_settings().max_teamleads
    for start in range(2, 2 + limit):
        busy = _new(tree, start=start)
        _set(busy, model.F_STATUS, f"IN PROGRESS ({DAY.isoformat()})")
    with pytest.raises(prd.PrdError, match="мест тимлидов нет"):
        prd.move(tree, NUMBER, "IN PROGRESS", role="teamlead", git=git.view())


def test_qa_needs_verify_line_and_branch_tip(tree: Path) -> None:
    _path, git = _to(tree, ("IN PROGRESS", "QA"))
    prd.journal(tree, NUMBER, "teamlead", {"Сделано": f"{SHORT_OK}; {SHA[:7]}"}, today=DAY)
    with pytest.raises(prd.PrdError, match="нет ветки p/PRD-001"):
        prd.move(tree, NUMBER, "QA", role="teamlead", git=git.view())
    git.tips[f"p/{NUMBER}"] = "0" * 40
    with pytest.raises(prd.PrdError, match="нет вершины ветки p/PRD-001 \\(0000000\\)"):
        prd.move(tree, NUMBER, "QA", role="teamlead", git=git.view())
    git.tips[f"p/{NUMBER}"] = SHA
    prd.journal(tree, NUMBER, "teamlead", {"Сделано": f"verify красный; {SHA[:7]}"}, today=DAY)
    with pytest.raises(prd.PrdError, match="нет итоговой строки verify"):
        prd.move(tree, NUMBER, "QA", role="teamlead", git=git.view())


def test_ready_needs_full_verify_and_merge(tree: Path) -> None:
    _path, git = _to(tree, ("QA", "READY"))
    prd.journal(tree, NUMBER, "tester", {"Сделано": f"{SHORT_OK}; {SHA[:7]}"}, today=DAY)
    with pytest.raises(prd.PrdError, match="нет итога verify засчитываемого уровня") as caught:
        prd.move(tree, NUMBER, "READY", role="tester", git=git.view())
    assert "не слита" in str(caught.value)
    prd.journal(tree, NUMBER, "tester", {"Сделано": f"{model.VERIFY_FULL_OK}; {SHA[:7]}"})
    with pytest.raises(prd.PrdError, match="не слита в основную ветку"):
        prd.move(tree, NUMBER, "READY", role="tester", git=git.view())


def test_qa_and_ready_need_the_runner_record_on_the_journal_tip(tree: Path) -> None:
    """F-253 (H-178): PRD-023 ушёл в QA по строке OK, вписанной в журнал без прогона.
    Теперь переход сверяет вершину записи с записью раннера: QA — запись любого
    уровня, READY — запись того уровня, что назван итогом в журнале."""
    path, git = _to(tree, ("IN PROGRESS", "QA"))
    git.tips[f"p/{NUMBER}"] = SHA
    prd.journal(tree, NUMBER, "teamlead", {"Сделано": f"{SHORT_OK}; {SHA[:7]}"}, today=DAY)
    with pytest.raises(prd.PrdError, match=f"нет записи раннера о зелёном verify на {SHA[:7]}"):
        prd.move(tree, NUMBER, "QA", role="teamlead", git=git.view())
    git.verified[SHA] = "product"
    prd.move(tree, NUMBER, "QA", role="teamlead", today=DAY, git=git.view())
    git.merged_shas.add(SHA)
    prd.journal(tree, NUMBER, "tester", {"Сделано": f"{model.VERIFY_FULL_OK}; {SHA[:7]}"})
    with pytest.raises(prd.PrdError, match="уровня «product», а итог в журнале — «полный»"):
        prd.move(tree, NUMBER, "READY", role="tester", git=git.view())
    side = f"OK ({model.VERIFY_SIDE_SUFFIXES[2]}); {SHA[:7]}"
    prd.journal(tree, NUMBER, "tester", {"Сделано": side})
    del git.verified[SHA]
    with pytest.raises(prd.PrdError, match="нет записи раннера"):
        prd.move(tree, NUMBER, "READY", role="tester", git=git.view())
    git.verified[SHA] = "product"
    prd.move(tree, NUMBER, "READY", role="tester", today=DAY, git=git.view())
    assert _status(path) == "READY"


def test_verified_level_reads_the_runner_record_by_tree_id(tmp_path: Path) -> None:
    """`prd.verified_level` читает запись раннера там же, где `tasks.py verified`:
    общий каталог git, ключ — id дерева коммита (H-145), прежние записи — по sha."""

    def git(*args: str) -> str:
        done = subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        return done.stdout.strip()

    git("init", "-q", "-b", "main")
    (tmp_path / "a.md").write_text("a\n", encoding="utf-8")
    git("add", "a.md")
    git("commit", "-q", "-m", "a")
    sha, tree_id = git("rev-parse", "HEAD"), git("rev-parse", "HEAD^{tree}")
    record = tmp_path / ".git" / model.VERIFIED_FILE
    assert prd.verified_level(tmp_path, sha) is None
    record.write_text(json.dumps({"format": 1, "tips": {tree_id: {"level": "harness"}}}))
    assert prd.verified_level(tmp_path, sha) == "harness"
    assert prd.verified_level(tmp_path, sha[:7]) == "harness"
    record.write_text(json.dumps({"format": 1, "tips": {sha: {"level": "полный"}}}))
    assert prd.verified_level(tmp_path, sha) == "полный"
    assert prd.verified_level(tmp_path, "0" * 40) is None


def test_full_verify_line_is_the_runner_line() -> None:
    tasks = load_file(ROOT / "tasks.py", "tasks_prd_move_test")
    assert model.VERIFY_FULL_OK == tasks.FULL_OK
    assert model.VERIFY_OK_RE.search(tasks.FULL_OK)
    assert model.VERIFY_OK_RE.search(SHORT_OK)
    assert not model.VERIFY_OK_RE.search("FAIL: pytest; LOOK OK-ish")


# --- толчок диспетчера и порядок -----------------------------------------------------


def test_order_moves_one_number_and_keeps_the_rest(tree: Path) -> None:
    for start in (1, 2, 3):
        _new(tree, start=start)
    order_path = tree / "prd" / "ORDER"
    assert prd.order(tree, "PRD-003", top=True) == ["PRD-003", "PRD-001", "PRD-002"]
    assert prd.order(tree, "PRD-003", after="PRD-002") == ["PRD-001", "PRD-002", "PRD-003"]
    assert prd.order(tree, "PRD-002", before="PRD-001") == ["PRD-002", "PRD-001", "PRD-003"]
    assert order_path.read_text(encoding="utf-8").startswith("# порядок беклога\n")
    with pytest.raises(prd.PrdError, match="PRD-009: нет каталога"):
        prd.order(tree, "PRD-009", top=True)
    with pytest.raises(prd.PrdError, match="относительно себя"):
        prd.order(tree, "PRD-001", before="PRD-001")
    assert prd.check(tree) == []
    assert prd.main(["--root", str(tree), "order", "PRD-001", "--top"]) == 0
    assert prd.order(tree, "PRD-001", after="PRD-003")[-1] == "PRD-001"


def test_merge_counts_full_and_side_level_results_but_not_partial_ones() -> None:
    """H-208: READY и очередь засчитывают итог полного уровня и уровня стороны;
    хвосты — те же, что печатает раннер; «OK, но …» и прочие — нет."""
    runner = load_file(ROOT / "tasks.py", "tasks_prd_move_counted")
    assert set(model.VERIFY_SIDE_SUFFIXES) == set(runner.LEVEL_SUFFIX.values())
    assert model.VERIFY_BLENDER_OFF_TAIL == runner.BLENDER_OFF
    # H-178: уровень итога в журнале — ключ записи раннера (`interior-verified.json`).
    assert model.VERIFIED_FILE == runner.VERIFIED_FILE
    assert runner.LEVEL_KEYS[runner.FULL_LEVEL] == model.VERIFY_FULL_LEVEL_KEY
    for name, suffix in runner.LEVEL_SUFFIX.items():
        assert model.VERIFY_LEVEL_KEYS[suffix] == runner.LEVEL_KEYS[name]
        assert model.verify_level(f"OK ({suffix}); вершина abc") == runner.LEVEL_KEYS[name]
    assert model.verify_level(model.VERIFY_FULL_OK) == runner.LEVEL_KEYS[runner.FULL_LEVEL]
    assert model.verify_level("OK (уровень: по затронутому; не исполнялись группы: a)") is None
    for suffix in model.VERIFY_SIDE_SUFFIXES:
        assert model.verify_counted(f"итог: OK ({suffix}); вершина abc")
        assert model.verify_counted(f"OK ({model.VERIFY_BLENDER_OFF_TAIL}; {suffix})")
    assert model.verify_counted(model.VERIFY_FULL_OK)
    assert not model.verify_counted("OK, но без реальных данных: 3 теста пропущено (x)")
    assert not model.verify_counted("OK (уровень: по затронутому; не исполнялись группы: a)")
    assert not model.verify_counted("FAIL")


def test_qa_counts_the_verified_commit_behind_the_journal_commit(tree: Path) -> None:
    """H-198 коммитит запись журнала в ветку: вершина уходит вперёд от проверенной.
    Переход засчитывает проверенную вершину из журнала, если после неё в ветке
    менялись только файлы PRD; код после неё — нужен новый прогон."""
    path, git = _to(tree, ("IN PROGRESS", "QA"))
    checked, later = "a" * 40, "b" * 40
    git.tips[f"p/{NUMBER}"] = later
    git.verified[checked] = "product"
    prd.journal(tree, NUMBER, "teamlead", {"Сделано": f"{SHORT_OK}; {checked[:7]}"}, today=DAY)
    with pytest.raises(prd.PrdError, match="нет вершины ветки"):
        prd.move(tree, NUMBER, "QA", role="teamlead", git=git.view())
    git.prd_only.add(checked)
    prd.move(tree, NUMBER, "QA", role="teamlead", today=DAY, git=git.view())
    assert _status(path) == "QA"
