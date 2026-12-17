"""Предохранитель прав по роли в каталоге PRD (`tools/hooks/role_guard.py`, H-159).

Карточка `tasks/H-159-role-guard.md`, решение Р3 проекта 3.0
(`docs/harness3/architecture.md`, ADR-0059): `prd.md` и `ORDER` пишет продакт
(интерактивная сессия владельца), `design.md` — тимлид, журнал напрямую — никто,
программист, тестировщик и SCM в `prd/` не пишут; удаление каталога PRD — только
с подтверждением владельца.

Событие хука собирается здесь же: дерево во временном каталоге с настройками
проекта (`.harness/config.toml` копией) и каталогом PRD из раздела `[prd]`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool as load_tool

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / "tools" / "hooks" / "role_guard.py"
PRD_NAME = "PRD-012-sample"


def _hook() -> Any:
    return load_tool("tools/hooks/role_guard.py")


def _config() -> Any:
    return load_tool("tools/harness_config.py")


def _model() -> Any:
    return load_tool("tools/prd_model.py")


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """Дерево проекта с настройками и каталогом PRD (имя — из `[prd] dir`)."""
    root = tmp_path / "tree"
    (root / ".harness").mkdir(parents=True)
    shutil.copyfile(ROOT / ".harness" / "config.toml", root / ".harness" / "config.toml")
    prd = _prd_root(root)
    (prd / PRD_NAME).mkdir(parents=True)
    return root


def _prd_root(root: Path) -> Path:
    relative = _config().load(root).prd.dir
    assert relative, "в настройках проекта не задан [prd] dir"
    return root.joinpath(*relative.split("/"))


def _write_event(path: Path, tool: str = "Write", **extra: Any) -> dict[str, Any]:
    key = "notebook_path" if tool == "NotebookEdit" else "file_path"
    return {"tool_name": tool, "tool_input": {key: str(path)}, "cwd": str(path.parent), **extra}


def _shell_event(command: str, cwd: Path, tool: str = "Bash") -> dict[str, Any]:
    return {"tool_name": tool, "tool_input": {"command": command}, "cwd": str(cwd)}


# --- пары «роль — файл» -------------------------------------------------------------

ALLOW, DENY = "разрешено", "отказ"

ROLES: tuple[str | None, ...] = (None, "product", "teamlead", "programmer", "tester", "scm")
"""`None` — переменной `HARNESS_ROLE` нет: интерактивная сессия владельца."""

EXPECTED: dict[str, dict[str | None, str]] = {
    "ORDER": {None: ALLOW, "product": ALLOW},
    f"{PRD_NAME}/prd.md": {None: ALLOW, "product": ALLOW},
    f"{PRD_NAME}/design.md": {"teamlead": ALLOW},
    f"{PRD_NAME}/journal.md": {},
}
"""Кому файл каталога PRD разрешён; прочие роли — отказ (п. 2 карточки)."""


def _files(prd: Path, model: Any) -> dict[str, Path]:
    return {
        "ORDER": prd / model.ORDER_FILE,
        f"{PRD_NAME}/prd.md": prd / PRD_NAME / model.PRD_FILE,
        f"{PRD_NAME}/design.md": prd / PRD_NAME / model.DESIGN_FILE,
        f"{PRD_NAME}/journal.md": prd / PRD_NAME / model.JOURNAL_FILE,
    }


def test_roles_are_the_harness_config_roles() -> None:
    # Второго перечня ролей нет: проверяемые здесь — ровно `ROLE_NAMES` (Н16).
    assert set(ROLES) - {None} == set(_config().ROLE_NAMES)
    assert set(_hook().ROLE_TITLES) == set(_config().ROLE_NAMES)


def test_role_file_pair(tree: Path) -> None:
    for name in list(EXPECTED):
        for role in ROLES:
            for tool in ["Write", "Edit"]:
                path = _files(_prd_root(tree), _model())[name]
                verdict = _hook().decide(_write_event(path, tool), role)
                expected = EXPECTED[name].get(role, DENY)
                if expected == ALLOW:
                    assert verdict is None, verdict
                else:
                    assert verdict is not None and verdict.action == "deny", (name, role)


def test_journal_direct_edit_denied_for_every_role(tree: Path) -> None:
    for role in ROLES:
        path = _prd_root(tree) / PRD_NAME / _model().JOURNAL_FILE
        for tool in ("Write", "Edit", "NotebookEdit"):
            verdict = _hook().decide(_write_event(path, tool), role)
            assert verdict is not None and verdict.action == "deny"
            assert "tools/prd.py journal" in verdict.reason


@pytest.mark.parametrize("role", ["programmer", "tester"])
def test_programmer_tester_scm_write_nothing_in_prd(tree: Path, role: str) -> None:
    prd = _prd_root(tree)
    for path in (prd / "TEMPLATE.md", prd / PRD_NAME / "notes.md", prd / "NEW.md"):
        verdict = _hook().decide(_write_event(path), role)
        assert verdict is not None and verdict.action == "deny", path


# --- вне каталога PRD хук молчит ----------------------------------------------------


def test_outside_prd_every_role_writes(tree: Path) -> None:
    for role in ROLES:
        for path in (tree / "src" / "a.py", tree / "docs" / "design.md", tree / "journal.md"):
            assert _hook().decide(_write_event(path), role) is None, path


def test_tree_without_prd_setting_is_silent(tmp_path: Path) -> None:
    root = tmp_path / "old"
    (root / ".harness").mkdir(parents=True)
    text = (ROOT / ".harness" / "config.toml").read_text(encoding="utf-8")
    lines, section = [], ""
    for line in text.splitlines():
        if line.startswith("["):
            section = line.strip()
        if section == "[prd]" and line.strip().startswith("dir"):
            continue
        lines.append(line)
    (root / ".harness" / "config.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert _config().load(root).prd.dir == ""
    path = root / "prd" / PRD_NAME / "design.md"
    assert _hook().decide(_write_event(path), "programmer") is None


def test_subagent_of_role_session_writes_as_programmer(tree: Path) -> None:
    # Программист — субагент тимлида и наследует его окружение: роль сессии
    # субагенту не передаётся, иначе программист писал бы `design.md`.
    path = _prd_root(tree) / PRD_NAME / _model().DESIGN_FILE
    event = _write_event(path, agent_id="a1", agent_type="harness")
    verdict = _hook().decide(event, "teamlead")
    assert verdict is not None and verdict.action == "deny"
    assert "programmer" in verdict.reason
    assert _hook().decide(_write_event(path), "teamlead") is None


def test_subagent_of_interactive_session_keeps_owner_rights(tree: Path) -> None:
    # Исполнители 2.0 — субагенты интерактивной сессии без `HARNESS_ROLE`.
    path = _prd_root(tree) / PRD_NAME / _model().PRD_FILE
    event = _write_event(path, agent_id="a1", agent_type="harness")
    assert _hook().decide(event, None) is None


# --- удаление каталога PRD ----------------------------------------------------------


def test_prd_directory_removal_asks_owner(tree: Path) -> None:
    for role in ROLES:
        for tool, command in [
            ("Bash", "rm -rf prd/PRD-012-sample"),
            ("Bash", "rm -r prd/PRD-012-sample/"),
        ]:
            if _config().load(tree).prd.dir != "prd":
                pytest.skip("каталог PRD проекта назван иначе")
            verdict = _hook().decide(_shell_event(command, tree, tool), role)
            assert verdict is not None and verdict.action == "ask", command
            assert "PRD" in verdict.reason


@pytest.mark.parametrize(
    "command",
    ["rm -rf build/tmp", "echo rm -rf prd/PRD-012-sample"],
)
def test_other_commands_pass(tree: Path, command: str) -> None:
    assert _hook().decide(_shell_event(command, tree), "programmer") is None, command


# --- хук целиком: событие на входе, ответ Claude Code на выходе ---------------------


def _run(payload: dict[str, Any], role: str | None) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if key != "HARNESS_ROLE"}
    if role is not None:
        env["HARNESS_ROLE"] = role
    return subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps(payload, ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=60,
        check=False,
    )


def test_hook_denies_with_exit_code_two(tree: Path) -> None:
    path = _prd_root(tree) / PRD_NAME / _model().DESIGN_FILE
    result = _run(_write_event(path), "programmer")
    assert result.returncode == 2, result
    assert "programmer" in result.stderr and "design.md" in result.stderr


def test_hook_opens_on_garbage_input() -> None:
    result = subprocess.run(
        [sys.executable, str(HOOK)],
        input="{не json",
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert result.returncode == 0


# --- коммит в main (H-183) ----------------------------------------------------------


def _git_head(tree: Path, branch: str) -> None:
    (tree / ".git").mkdir(exist_ok=True)
    (tree / ".git" / "HEAD").write_text(f"ref: refs/heads/{branch}\n", encoding="utf-8")


def test_teamlead_and_programmer_do_not_commit_in_main(tmp_path: Path) -> None:
    # F-261: тимлид закоммитил в main основного дерева; ветка PRD названа в отказе.
    hook = _hook()
    _git_head(tmp_path, "main")
    event = _shell_event('git commit -m "x"', tmp_path)
    for role in ("teamlead", "programmer"):
        verdict = hook.decide(event, role, "PRD-027")
        assert verdict is not None and verdict.action == "deny", role
        assert "p/PRD-027" in verdict.reason and "main" in verdict.reason
    assert "p/PRD-NNN" in hook.decide(event, "teamlead", None).reason
    assert hook.decide(_shell_event("git status", tmp_path), "teamlead", "PRD-027") is None
    assert hook.decide(event, None, "PRD-027") is None, "интерактивная сессия коммитит сама"
    _git_head(tmp_path, "p/PRD-027")
    assert hook.decide(event, "programmer", "PRD-027") is None
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / ".git").write_text(f"gitdir: {tmp_path / '.git'}\n", encoding="utf-8")
    assert hook.checked_out_branch(worktree) == "p/PRD-027"
