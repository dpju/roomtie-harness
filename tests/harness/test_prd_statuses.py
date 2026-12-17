"""Статусы PRD с поправкой на ветки — одна функция `prd.effective_docs` (H-180, F-259).

Статус PRD в работе живёт в его несли́той ветке `p/PRD-NNN` (F-253), поэтому
условие перехода R4D → IN PROGRESS считало места тимлидов по `prd.md` своего
дерева и не срабатывало никогда. Здесь:

* правило H-169 на подставных документах: дальний по ходу побеждает, REJECTED
  дерева — всегда он, PRD только в ветке — из ветки;
* временный репозиторий: три PRD IN PROGRESS в ветках, четвёртый `move` в
  IN PROGRESS — отказ с тремя номерами.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]

prd = tool("tools/prd.py")
model = tool("tools/prd_model.py")

DAY = date(2026, 12, 9)
IDENTITY = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t",
}


def _doc(status: str) -> object:
    text = model.render_prd("PRD-001", "Смета", "продукт", DAY.isoformat())
    return model.parse_prd(model.set_line(text, model.F_STATUS, f"{status} ({DAY.isoformat()})"))


def _branch(status: str) -> object:
    return prd.BranchDoc("p/PRD-001", "abc1234", "prd/PRD-001-smeta/prd.md", _doc(status))


@pytest.mark.parametrize(
    ("tree", "branch", "expected"),
    [
        (model.R4D, model.IN_PROGRESS, model.IN_PROGRESS),
        (model.QA, model.IN_PROGRESS, model.QA),
        (model.REJECTED, model.QA, model.REJECTED),
        (None, model.QA, model.QA),
    ],
)
def test_farther_status_wins_and_rejected_tree_always(
    tmp_path: Path, tree: str | None, branch: str, expected: str
) -> None:
    docs = {"PRD-001": _doc(tree)} if tree is not None else {}
    seen = prd.effective_docs(tmp_path, tree=docs, branches={"PRD-001": _branch(branch)})
    assert seen["PRD-001"].status == expected


# --- временный репозиторий --------------------------------------------------------------


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        env={**os.environ, **IDENTITY},
        check=True,
    )


def _fill(path: Path, status: str) -> None:
    prd_path = path / model.PRD_FILE
    text = prd_path.read_text(encoding="utf-8")
    for name, value in (
        (model.F_LAUNCH, "сразу"),
        (model.F_AUTODEPLOY, "нет"),
        (model.F_PROBLEM, "Заказчик не видит итог закупки"),
        (model.F_STORY, "Открываю проект и вижу смету"),
        (model.F_APPROVAL, "2026-12-09, «делаем»"),
        (model.F_STATUS, f"{status} ({DAY.isoformat()})"),
    ):
        text = model.set_line(text, name, value)
    text = text.replace(
        "| --- | --- | --- |\n", "| --- | --- | --- |\n| смета видна | тест | так |\n", 1
    )
    prd_path.write_text(text, encoding="utf-8", newline="\n")


def test_fourth_move_to_in_progress_names_three_prds_in_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in IDENTITY.items():
        monkeypatch.setenv(name, value)
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    shutil.copytree(ROOT / ".harness", repo / ".harness")
    (repo / "prd").mkdir()
    (repo / "prd" / "ORDER").write_text("# порядок\n", encoding="utf-8", newline="\n")
    (repo / ".gitignore").write_text(".claude/board/\n", encoding="utf-8", newline="\n")
    folders = {}
    for number in ("PRD-001", "PRD-002", "PRD-003", "PRD-004"):
        folders[number] = prd.new(
            repo, f"Смета {number}", "продукт", reserve=lambda n=number: n, today=DAY
        )
        _fill(folders[number], model.R4D)
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "init")
    # IN PROGRESS трёх PRD — только в их ветках; в дереве все четыре в R4D.
    for number in ("PRD-002", "PRD-003", "PRD-004"):
        _git(repo, "switch", "-q", "-c", f"p/{number}", "main")
        _fill(folders[number], model.IN_PROGRESS)
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", f"{number}: в работе")
        _git(repo, "switch", "-q", "main")
    prd.journal(repo, "PRD-001", "teamlead", {}, today=DAY)

    with pytest.raises(prd.PrdError, match="PRD-002, PRD-003, PRD-004") as caught:
        prd.move(repo, "PRD-001", model.IN_PROGRESS, role="teamlead", today=DAY)
    assert "мест тимлидов нет" in str(caught.value)
    assert (
        model.parse_prd((folders["PRD-001"] / model.PRD_FILE).read_text("utf-8")).status
        == model.R4D
    )
