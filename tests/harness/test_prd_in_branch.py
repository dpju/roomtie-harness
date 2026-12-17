"""PRD живёт в своей ветке `p/PRD-NNN` с заведения (H-198, F-276; п. 2–3 H-185).

Эпизод: черновики PRD-027 и PRD-028 лежали незакоммиченными в общем дереве,
блокировали чужие слияния, а диспетчер отрезал `p/PRD-027` от `main` без PRD.
Здесь — одноразовый клон на тест (копия заготовки, H-052):

* `new` заводит ветку, worktree и коммит заготовки; общее дерево чистое;
* `journal`/`move` правят и коммитят в worktree ветки — коммит на команду;
* `list` и `check` видят PRD, живущий только в ветке, со статусом с её вершины;
* сквозной путь двух PRD: A — IDEA → R4D → IN PROGRESS (диспетчер берёт
  ветку) → слит; B не тронут и сливается следом без конфликта в `ORDER`;
* перенос незакоммиченного черновика из общего дерева в ветку;
* переходы слитого PRD (READY → DEPLOY → PROD, журнал SCM) коммитятся в `main`
  под замком, без замка — отказ до правки файлов;
* отклонённый на IDEA PRD виден в `list` из ветки; `delete` убирает ветку.
"""

from __future__ import annotations

import os
import subprocess
from datetime import date
from pathlib import Path

import pytest
from tools_import import tool

from template_repo import build_template, copy_template

dispatcher = tool("tools/harness_dispatcher.py")
main_lock = tool("tools/main_lock.py")
model = tool("tools/prd_model.py")
prd = tool("tools/prd.py")

ROOT = Path(__file__).resolve().parents[2]
DAY = date(2026, 12, 17)
IDENTITY = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t",
}


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, **IDENTITY},
        check=False,
    )
    assert done.returncode == 0, f"git {' '.join(args)}: {done.stderr}"
    return done.stdout.strip()


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _build(root: Path) -> None:
    config = ROOT / ".harness" / "config.toml"
    _write(root / ".harness" / "config.toml", config.read_text(encoding="utf-8"))
    _write(root / "prd" / "ORDER", "# порядок беклога\n")
    _write(root / "prd" / "TEMPLATE.md", model.render_template())
    _write(root / ".gitignore", ".claude/board/\n")
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "core.autocrlf", "false")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "init")


@pytest.fixture(scope="session")
def repo_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_template(tmp_path_factory, "prd-in-branch", _build)


@pytest.fixture
def repo(tmp_path: Path, repo_template: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name, value in IDENTITY.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv(model.ROLE_ENV, raising=False)
    return copy_template(repo_template, tmp_path / "Tree")


def _clean(root: Path) -> bool:
    return _git(root, "status", "--porcelain") == ""


def _commits_ahead(root: Path, branch: str) -> int:
    return int(_git(root, "rev-list", "--count", f"main..{branch}"))


def _new(root: Path, number: str, title: str = "Заказчик видит смету") -> tuple[Path, Path]:
    wt, folder = prd.new_in_branch(root, title, "продукт", today=DAY, reserve=lambda: number)
    return wt, folder


def _fill_draft(folder: Path) -> None:
    path = folder / model.PRD_FILE
    text = path.read_text(encoding="utf-8")
    for name, value in (
        (model.F_PROBLEM, "Заказчик не видит итог закупки"),
        (model.F_STORY, "Открываю проект и вижу смету"),
        (model.F_LAUNCH, "сразу"),
        (model.F_AUTODEPLOY, "нет"),
    ):
        text = model.set_line(text, name, value)
    text = text.replace(
        "| --- | --- | --- |\n", "| --- | --- | --- |\n| смета видна | тест | так |\n", 1
    )
    _write(path, text)


def _cli(root: Path, *args: str, role: str = "") -> int:
    env = {model.ROLE_ENV: role} if role else {}
    saved = os.environ.get(model.ROLE_ENV)
    os.environ.update(env)
    if not role:
        os.environ.pop(model.ROLE_ENV, None)
    try:
        return int(prd.main(["--root", str(root), *args]))
    finally:
        if saved is None:
            os.environ.pop(model.ROLE_ENV, None)
        else:
            os.environ[model.ROLE_ENV] = saved


def _journal(root: Path, number: str, role: str) -> None:
    assert _cli(root, "journal", number, "--role", role, "--done", "шаг", role=role) == 0


def _move(root: Path, number: str, target: str, role: str) -> None:
    _journal(root, number, role)
    assert _cli(root, "move", number, target, role=role) == 0


def _to_r4d(root: Path, wt: Path, folder: Path, number: str) -> None:
    """IDEA (черновик) → проверка → на одобрении → R4D руками продакта и тимлида
    в worktree ветки, как в жизни."""
    _fill_draft(folder)
    _move(root, number, "проверка", model.ROLE_PRODUCT)
    _write(folder / model.DESIGN_FILE, f"# {number}. Дизайн\n\n## Решение\n\nделаем так\n")
    _move(root, number, "на одобрении", model.ROLE_TEAMLEAD)
    path = folder / model.PRD_FILE
    text = model.set_line(
        path.read_text(encoding="utf-8"), model.F_APPROVAL, "2026-12-17, «делаем»"
    )
    _write(path, text)
    _move(root, number, model.R4D, model.ROLE_PRODUCT)


# --- заведение, правка и коммит в ветке ---------------------------------------------


def test_new_makes_the_branch_worktree_and_commit_and_leaves_the_tree_clean(repo: Path) -> None:
    wt, folder = _new(repo, "PRD-001")

    assert wt == repo.parent / f"{repo.name}-wt-PRD-001"
    assert folder == wt / "prd" / "PRD-001-zakazchik-vidit-smetu"
    assert _clean(repo), "общее дерево после new без изменений"
    assert _clean(wt) and _commits_ahead(repo, "p/PRD-001") == 1
    committed = _git(
        repo, "ls-tree", "--name-only", "-r", "p/PRD-001", "prd/PRD-001-zakazchik-vidit-smetu"
    )
    assert sorted(Path(p).name for p in committed.splitlines()) == [
        "design.md",
        "journal.md",
        "prd.md",
    ]
    assert _git(repo, "show", "p/PRD-001:prd/ORDER") == _git(repo, "show", "main:prd/ORDER")
    assert not (repo / "prd" / "PRD-001-zakazchik-vidit-smetu").exists()


def test_commands_find_the_worktree_and_commit_once_per_command(repo: Path) -> None:
    wt, folder = _new(repo, "PRD-001")
    _fill_draft(folder)  # правка продакта руками — войдёт в коммит ближайшей команды

    _journal(repo, "PRD-001", model.ROLE_PRODUCT)
    assert _clean(repo) and _clean(wt) and _commits_ahead(repo, "p/PRD-001") == 2

    assert _cli(repo, "move", "PRD-001", "проверка") == 0
    assert _clean(repo) and _clean(wt) and _commits_ahead(repo, "p/PRD-001") == 3
    shown = _git(repo, "show", "p/PRD-001:prd/PRD-001-zakazchik-vidit-smetu/prd.md")
    assert model.parse_prd(shown).lines[model.F_STAGE] == "проверка"
    assert (repo / ".claude" / "board" / "dispatcher" / "poke").exists(), (
        "толчок — основному дереву"
    )


def test_list_and_check_see_a_prd_living_only_in_its_branch(repo: Path) -> None:
    _new(repo, "PRD-001")

    assert prd.listing(repo) == [
        f"PRD-001 — Заказчик видит смету — IDEA (черновик) — {DAY.isoformat()} — p/PRD-001"
    ]
    assert prd.check(repo) == []
    assert dispatcher.read_snapshot(repo).prds["PRD-001"].status == model.IDEA


# --- сквозной путь двух PRD (H-198 и H-185) -----------------------------------------


def test_two_prds_walk_in_parallel_and_merge_in_any_order(repo: Path) -> None:
    wt_a, folder_a = _new(repo, "PRD-001", "Первый")
    _, _ = _new(repo, "PRD-002", "Второй")
    tip_b = _git(repo, "rev-parse", "p/PRD-002")

    _to_r4d(repo, wt_a, folder_a, "PRD-001")
    assert _clean(repo), "общее дерево чистое на каждом шаге стадии IDEA"
    assert dispatcher.read_snapshot(repo).prds["PRD-001"].status == model.R4D

    assert dispatcher.start_build(repo, "PRD-001") == wt_a
    assert _git(repo, "rev-parse", "p/PRD-002") == tip_b, "ветка B не тронута"
    in_branch = model.parse_prd(_git(repo, "show", f"p/PRD-001:prd/{folder_a.name}/prd.md"))
    assert in_branch.status == model.IN_PROGRESS
    assert _git(repo, "show", f"p/PRD-001:prd/{folder_a.name}/design.md").startswith("# PRD-001")
    assert _clean(wt_a) and _clean(repo)

    # Слияние A в main, как это делает скрипт слияния; затем B — без конфликта.
    _git(repo, "merge", "--no-ff", "-m", "merge: p/PRD-001", "p/PRD-001")
    _git(repo, "merge", "--no-ff", "-m", "merge: p/PRD-002", "p/PRD-002")
    assert _git(repo, "show", "main:prd/ORDER") == "# порядок беклога"
    assert _clean(repo) and prd.check(repo) == []
    assert [line.split(" — ")[0] for line in prd.listing(repo)] == ["PRD-001", "PRD-002"]


# --- перенос черновика из общего дерева -----------------------------------------------


def test_attach_moves_an_uncommitted_draft_into_its_branch(repo: Path) -> None:
    draft = prd.new(repo, "Черновик", "продукт", today=DAY, reserve=lambda: "PRD-003")
    assert not _clean(repo)

    wt, moved = prd.attach(repo, "PRD-003")

    assert moved == wt / "prd" / draft.name and _commits_ahead(repo, "p/PRD-003") == 1
    assert not draft.exists() and _clean(repo), "копии и строки ORDER в общем дереве нет"
    assert prd.listing(repo)[-1].startswith("PRD-003 — Черновик — IDEA (черновик)")


# --- переходы слитого PRD коммитятся в main под замком ---------------------------------


def _ready_in_main(repo: Path, number: str) -> Path:
    folder: Path = prd.new(repo, "Слитый", "продукт", today=DAY, reserve=lambda: number)
    _fill_draft(folder)
    path = folder / model.PRD_FILE
    text = path.read_text(encoding="utf-8")
    for name, value in (
        (model.F_STATUS, f"{model.READY} (2026-12-16)"),
        (model.F_APPROVAL, "2026-12-16, «делаем»"),
        (model.F_AUTODEPLOY, "да"),
    ):
        text = model.set_line(text, name, value)
    _write(path, text)
    for a, b, role in (
        ("IDEA (черновик)", model.R4D, "product"),
        (model.R4D, model.IN_PROGRESS, "teamlead"),
        (model.IN_PROGRESS, model.QA, "teamlead"),
        (model.QA, model.READY, "tester"),
    ):
        journal = prd.journal(repo, number, role, {model.JOURNAL_DONE: "путь"}, today=DAY)
        mark = f"**{model.JOURNAL_TRANSITION}:** {a} → {b} — {role}, 2026-12-16\n"
        _write(journal, journal.read_text(encoding="utf-8") + mark)
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", f"{number}: READY в main")
    return folder


def test_scm_transitions_commit_in_main_only_under_the_lock(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = _ready_in_main(repo, "PRD-004")
    before = _git(repo, "rev-parse", "HEAD")

    assert _cli(repo, "journal", "PRD-004", "--role", "scm", "--done", "выкатка", role="scm") == 1
    assert "замком main" in capsys.readouterr().out
    assert _clean(repo) and _git(repo, "rev-parse", "HEAD") == before, "без замка файлы не тронуты"

    path = main_lock.lock_path(repo)
    holder = main_lock.Holder("scm", os.getpid(), "2026-12-17 10:00", prd="PRD-004")
    busy, _ = main_lock.acquire(path, holder)
    assert busy is None
    try:
        _move(repo, "PRD-004", model.DEPLOY, model.ROLE_SCM)
        assert _clean(repo) and _git(repo, "rev-list", "--count", f"{before}..HEAD") == "2"
        # Упавшая выкатка: PRD остаётся в DEPLOY, запись журнала закоммичена, дерево чистое.
        _journal(repo, "PRD-004", model.ROLE_SCM)
        assert _clean(repo)
        assert (
            model.parse_prd((folder / model.PRD_FILE).read_text(encoding="utf-8")).status
            == model.DEPLOY
        )
        _move(repo, "PRD-004", model.PROD, model.ROLE_SCM)
        assert _clean(repo) and _git(repo, "branch", "--show-current") == "main"
        assert (
            model.parse_prd(_git(repo, "show", f"main:prd/{folder.name}/prd.md")).status
            == model.PROD
        )
    finally:
        main_lock.release(path, "scm", os.getpid())


# --- отклонённый на IDEA: виден из ветки, delete убирает ветку ------------------------


def test_rejected_on_idea_is_listed_from_its_branch_and_delete_drops_the_branch(repo: Path) -> None:
    wt, _ = _new(repo, "PRD-005", "Лишний")
    _journal(repo, "PRD-005", model.ROLE_PRODUCT)

    assert _cli(repo, "reject", "PRD-005", "--comment", "уже есть: смета") == 0
    assert _clean(repo) and _clean(wt)
    assert prd.listing(repo, status=model.REJECTED) == [
        f"PRD-005 — Лишний — REJECTED — {DAY.isoformat()} — p/PRD-005"
    ]

    prd.delete(repo, "PRD-005")
    assert _git(repo, "branch", "--list", "p/PRD-005") == "" and not wt.exists()
    assert prd.listing(repo) == []
