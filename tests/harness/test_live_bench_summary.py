"""Живой замер пишет итог по ходу — проверка `tools/check_live_benches.py` (H-080).

Эпизод F-181: этап 2 живого замера чистового кадра T-170 оборвал внешний предел
выборочного прогона, а итог писался одним куском в конце — на диск не попало
ничего, итог восстанавливали повтором по хранилищу и доплачивали живыми
вызовами. Проверка называет тест замера, который пишет итог только после
цикла по единицам работы; образец — `bad_samples/live/`.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
from tools_import import load_file, tool

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = Path(__file__).parent / "bad_samples" / "live" / "test_end_only_bench_live.pysrc"


def _load(name: str, path: Path) -> Any:
    return load_file(path, name)


checker = tool("tools/check_live_benches.py")
tasks = _load("tasks_live_bench_summary", ROOT / "tasks.py")

MODULE = "tests/application/test_sample_live.py"


def _tree(tmp_path: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return tmp_path


def _check(root: Path, rel: str = MODULE) -> list[Any]:
    return list(checker.check(root, [rel]))


# --- образец ------------------------------------------------------------------------


def test_bad_sample_is_named_with_its_file_and_test(tmp_path: Path) -> None:
    root = _tree(tmp_path, {MODULE: SAMPLE.read_text(encoding="utf-8")})
    found = _check(root)
    assert [item.test for item in found] == ["test_frames_written_at_the_end"]
    text = found[0].render()
    assert MODULE in text, text
    assert "test_frames_written_at_the_end" in text, text
    assert checker.EXEMPT_MARK in text, "строка называет действие: итог по ходу или пометка"


# --- что проходит -------------------------------------------------------------------


PER_UNIT = """
import json, os
from pathlib import Path
import pytest

BENCH_ENV = "INTERIOR_SAMPLE_BENCH"


def _out() -> Path:
    if os.environ.get(BENCH_ENV) != "1":
        pytest.skip("не заказан")
    return Path(".")


def _save(out, rows):
    (out / "frames.json").write_text(json.dumps(rows), "utf-8")


def test_frames_written_after_each_frame():
    out = _out()
    rows = []
    for room in ("R01", "R02"):
        rows.append(room)
        _save(out, rows)
"""


def test_summary_after_each_unit_passes(tmp_path: Path) -> None:
    root = _tree(tmp_path, {MODULE: PER_UNIT})
    assert _check(root) == []


def test_marked_end_only_summary_passes(tmp_path: Path) -> None:
    marked = SAMPLE.read_text(encoding="utf-8").replace(
        "def test_frames_written_at_the_end() -> None:",
        f"{checker.EXEMPT_MARK} разметка без платных вызовов, секунды\n"
        "def test_frames_written_at_the_end() -> None:",
    )
    root = _tree(tmp_path, {MODULE: marked})
    assert _check(root) == []


def test_mark_without_a_reason_does_not_exempt(tmp_path: Path) -> None:
    marked = SAMPLE.read_text(encoding="utf-8").replace(
        "def test_frames_written_at_the_end() -> None:",
        f"{checker.EXEMPT_MARK}\ndef test_frames_written_at_the_end() -> None:",
    )
    root = _tree(tmp_path, {MODULE: marked})
    assert [item.test for item in _check(root)] == ["test_frames_written_at_the_end"]


# --- модули ветки ---------------------------------------------------------------------


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@example.invalid")
    _git(root, "config", "user.name", "t")
    _git(root, "config", "commit.gpgsign", "false")
    _tree(root, {"README.md": "x\n"})
    _git(root, "add", "README.md")
    _git(root, "commit", "-q", "-m", "init")
    return root


def test_branch_scope_names_only_modules_written_by_the_branch(repo: Path) -> None:
    # Модуль замера на `main` — сданный: его проверка не красит чужую ветку
    # (H-070: у ошибки есть действие только у автора модуля).
    _tree(repo, {"tests/application/test_old_live.py": SAMPLE.read_text(encoding="utf-8")})
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "старый замер")
    _git(repo, "checkout", "-q", "-b", "t/900-bench")
    scope = checker.branch_modules(repo)
    assert scope.modules == frozenset(), scope.note
    _tree(repo, {MODULE: SAMPLE.read_text(encoding="utf-8")})
    scope = checker.branch_modules(repo)
    assert scope.modules == frozenset({MODULE}), scope.note
    found = list(checker.check(repo, sorted(scope.modules)))
    assert [item.where.split(":")[0] for item in found] == [MODULE]


# --- шаг verify и согласованность с раннером -------------------------------------------


# --- документы (тест раннера группы runner их не читает: путь вне группы) ----------
