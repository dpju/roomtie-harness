"""Ветка PRD тимлида (H-163): шаги, сборка карточек в `p/PRD-NNN`, блокировка контракта.

Проект — `docs/harness3/architecture.md`, «Декомпозиция внутри PRD» и «Несколько
PRD одновременно». Критерий приёмки карточки: сборка двух карточек в
`p/PRD-NNN`, конфликт — отказ с файлом; блокировка файла контракта — второй PRD
ждёт слияния первого.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from tools_import import tool

from template_repo import build_template, copy_template

branches = tool("tools/prd_branches.py")
harness_config = tool("tools/harness_config.py")

ROOT = Path(__file__).resolve().parents[2]
PRD = "PRD-020"
CONTRACT = ("schemas", "src/interior/domain/constants.py", "docs/adr")


def _git(root: Path, *args: str, check: bool = True) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if check and result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {result.stderr}")
    return result.stdout.strip()


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _commit(root: Path, message: str) -> None:
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)


def _card_branch(root: Path, branch: str, path: str, text: str) -> None:
    _git(root, "checkout", "-q", "-b", branch, "main")
    _write(root / path, text)
    _commit(root, f"feat({branch}): {path}")
    _git(root, "checkout", "-q", "main")


def _build_repo(root: Path) -> None:
    """`main` с `shared.txt`; карточки: H-901 и H-902 — свои файлы, H-903 и H-904
    правят первую строку `shared.txt` по-разному."""
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "test")
    _git(root, "config", "core.autocrlf", "false")
    _write(root / "shared.txt", "первая строка\nвторая строка\n")
    _commit(root, "docs: начальное состояние")
    _card_branch(root, "h/901-a", "a.txt", "a\n")
    _card_branch(root, "h/902-b", "b.txt", "b\n")
    _card_branch(root, "h/903-c", "shared.txt", "строка H-903\nвторая строка\n")
    _card_branch(root, "h/904-d", "shared.txt", "строка H-904\nвторая строка\n")


@pytest.fixture(scope="session")
def repo_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_template(tmp_path_factory, "prd-branches", _build_repo)


@pytest.fixture
def repo(tmp_path: Path, repo_template: Path) -> Path:
    return copy_template(repo_template, tmp_path / "repo")


def _design(rows: list[str]) -> str:
    table = "\n".join(rows)
    return (
        f"# {PRD}. Дизайн — учебный\n\n## Решение\n\nтекст\n\n"
        f"## Карточки\n\n| Карточка | Зависит от | Файлы |\n| --- | --- | --- |\n{table}\n"
    )


# --- шаги декомпозиции --------------------------------------------------------------


def test_cards_without_shared_files_and_deps_go_in_one_step() -> None:
    cards = branches.parse_cards(
        _design(
            [
                "| H-901 | — | tools/a.py, tests/harness/test_a.py |",
                "| H-902 | нет | `docs/b.md` |",
                "| H-903 | H-901 | tools/c.py |",
            ]
        )
    )
    assert [card.number for card in cards] == ["H-901", "H-902", "H-903"]
    assert cards[1].files == ("docs/b.md",)
    assert branches.plan_steps(cards) == [["H-901", "H-902"], ["H-903"]]


def test_shared_file_or_covering_directory_splits_the_step() -> None:
    cards = branches.parse_cards(
        _design(
            [
                "| H-901 | — | docs/adr |",
                "| H-902 | — | docs/adr/0060-x.md |",
                "| H-903 | — | tools/a.py |",
                "| H-904 | — | tools/a.py |",
            ]
        )
    )
    assert branches.plan_steps(cards) == [["H-901", "H-903"], ["H-902", "H-904"]]


def test_dependency_cycle_is_refused_naming_the_cards() -> None:
    cards = branches.parse_cards(_design(["| H-901 | H-902 | a |", "| H-902 | H-901 | b |"]))
    with pytest.raises(branches.PrdBranchError, match="H-901, H-902"):
        branches.plan_steps(cards)


# --- сборка в p/PRD-NNN ---------------------------------------------------------------


def test_two_cards_are_merged_into_the_prd_branch_with_merge_commits(repo: Path) -> None:
    wt = branches.ensure_worktree(repo, PRD, "main", None)
    assert _git(wt, "branch", "--show-current") == f"p/{PRD}"
    done, conflict = branches.merge_cards(wt, PRD, ["H-901", "H-902"])
    assert conflict is None
    assert done == [("H-901", branches.MERGED), ("H-902", branches.MERGED)]
    assert (wt / "a.txt").is_file() and (wt / "b.txt").is_file()
    # merge, не rebase и не cherry-pick: два коммита слияния с двумя родителями.
    merges = _git(wt, "rev-list", "--merges", "main..HEAD").splitlines()
    assert len(merges) == 2
    again, _ = branches.merge_cards(wt, PRD, ["H-901"])
    assert again == [("H-901", branches.ALREADY_MERGED)]
    cards = [branches.Card("H-901", (), ()), branches.Card("H-902", (), ())]
    assert branches.card_status(repo, PRD, cards) == [
        ("H-901", f"h/901-a: {branches.MERGED}"),
        ("H-902", f"h/902-b: {branches.MERGED}"),
    ]
    # Повторный вызов находит тот же worktree, а не заводит второй.
    assert branches.ensure_worktree(repo, PRD, "main", None) == wt


def test_conflict_is_refused_with_the_file_and_the_merge_is_aborted(repo: Path) -> None:
    wt = branches.ensure_worktree(repo, PRD, "main", None)
    done, conflict = branches.merge_cards(wt, PRD, ["H-903", "H-904"])
    assert done == [("H-903", branches.MERGED)]
    assert conflict is not None
    assert conflict.card == "H-904" and conflict.files == ("shared.txt",)
    line = conflict.render(PRD)
    assert "shared.txt" in line and "H-904" in line and f"p/{PRD}" in line
    # Влив отменён: дерево чистое, MERGE_HEAD нет, влитое до отказа осталось.
    assert _git(wt, "status", "--porcelain") == ""
    assert _git(wt, "rev-parse", "-q", "--verify", "MERGE_HEAD", check=False) == ""
    assert (wt / "shared.txt").read_text(encoding="utf-8").startswith("строка H-903")


def test_status_names_a_card_not_merged_yet(repo: Path) -> None:
    cards = [branches.Card("H-901", (), ()), branches.Card("H-906", (), ())]
    assert branches.card_status(repo, PRD, cards) == [
        ("H-901", f"h/901-a: {branches.NOT_MERGED}"),
        ("H-906", branches.NO_BRANCH),
    ]


# --- влив основной ветки в ветку PRD (H-190, находка F-272) ------------------------


def _prd_with_main_ahead(repo: Path, main_file: str, main_text: str) -> Path:
    """Ветка PRD с влитой H-901, затем `main` уходит вперёд своим коммитом."""
    wt: Path = branches.ensure_worktree(repo, PRD, "main", None)
    branches.merge_cards(wt, PRD, ["H-901"])
    _write(repo / main_file, main_text)
    _commit(repo, f"docs: main ушёл вперёд — {main_file}")
    return wt


def test_sync_merges_main_into_the_prd_branch_and_repeat_says_already(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    wt = _prd_with_main_ahead(repo, "main-only.txt", "main\n")
    assert branches.main(["--root", str(repo), "sync", PRD]) == 0
    out = capsys.readouterr().out
    assert branches.MERGED in out and f"p/{PRD}" in out
    assert _git(wt, "merge-base", "--is-ancestor", "main", "HEAD", check=False) == ""
    assert (wt / "main-only.txt").is_file() and (wt / "a.txt").is_file()
    parents = _git(wt, "rev-list", "--parents", "-n", "1", "HEAD").split()
    assert len(parents) == 3, "влив --no-ff: коммит слияния с двумя родителями"
    tip = _git(wt, "rev-parse", "HEAD")

    assert branches.main(["--root", str(repo), "sync", PRD]) == 0
    assert branches.ALREADY_MERGED in capsys.readouterr().out
    assert _git(wt, "rev-parse", "HEAD") == tip


def test_sync_conflict_aborts_and_leaves_the_prd_branch_in_place(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    wt = branches.ensure_worktree(repo, PRD, "main", None)
    _write(wt / "shared.txt", "строка PRD\nвторая строка\n")
    _commit(wt, "feat: ветка PRD правит первую строку")
    tip = _git(wt, "rev-parse", "HEAD")
    _write(repo / "shared.txt", "строка main\nвторая строка\n")
    _commit(repo, "docs: main правит ту же строку")

    assert branches.main(["--root", str(repo), "sync", PRD]) == branches.EXIT_CONFLICT
    out = capsys.readouterr().out
    assert "shared.txt" in out and "main" in out and "отменён" in out
    assert _git(wt, "rev-parse", "HEAD") == tip
    assert _git(wt, "status", "--porcelain") == ""
    assert _git(wt, "rev-parse", "-q", "--verify", "MERGE_HEAD", check=False) == ""


def test_sync_refuses_a_dirty_tree_and_a_missing_branch(repo: Path) -> None:
    with pytest.raises(branches.PrdBranchError, match=branches.NO_BRANCH):
        branches.sync_base(repo, PRD, "main")
    wt = _prd_with_main_ahead(repo, "main-only.txt", "main\n")
    tip = _git(wt, "rev-parse", "HEAD")
    _write(wt / "a.txt", "грязь\n")
    with pytest.raises(branches.PrdBranchError, match="незакоммиченные"):
        branches.sync_base(repo, PRD, "main")
    assert _git(wt, "rev-parse", "HEAD") == tip


# --- пересечения и блокировка файлов контракта --------------------------------------


def _prd(base: Path, number: str, status: str, files: str) -> None:
    folder = base / f"{number}-x"
    _write(folder / "prd.md", f"# {number}. x\n\n**Статус:** {status} (2026-12-09)\n")
    _write(folder / "design.md", _design([f"| H-9{number[-2:]} | — | {files} |"]))


def test_second_prd_waits_for_a_contract_file_until_the_first_is_merged(tmp_path: Path) -> None:
    base, locks = tmp_path / "prd", tmp_path / "locks"
    _prd(base, "PRD-020", "IN PROGRESS", "schemas/scene.json, tools/a.py")
    _prd(base, "PRD-021", "IN PROGRESS", "schemas, tools/b.py")
    taken, blockers = branches.lock(locks, branches.catalog(base), "PRD-020", CONTRACT)
    assert (taken, blockers) == (["schemas/scene.json"], [])

    taken, blockers = branches.lock(locks, branches.catalog(base), "PRD-021", CONTRACT)
    assert taken == []
    assert blockers == [branches.Blocker("schemas", "PRD-020", "IN PROGRESS")]
    assert "PRD-020" in blockers[0].render() and blockers[0].render().startswith(branches.WAIT)
    assert not (locks / "PRD-021").exists()

    # Первый слит (READY) — его блокировка снимается сама, второй берёт файл.
    _prd(base, "PRD-020", "READY", "schemas/scene.json, tools/a.py")
    taken, blockers = branches.lock(locks, branches.catalog(base), "PRD-021", CONTRACT)
    assert (taken, blockers) == (["schemas"], [])
    assert not (locks / "PRD-020").exists()
    assert branches.unlock(locks, "PRD-021") and not branches.unlock(locks, "PRD-021")
