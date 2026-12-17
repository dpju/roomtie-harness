"""Резервная копия на Яндекс.Диск — `tools/backup.py` (T-143).

Проверяется на временных git-репозиториях и каталогах: настоящие данные
владельца в тестах не участвуют (Н15). Отправка — в локальный bare-репозиторий
во временном каталоге, хук `pre-push` ставит сам скрипт.

Окружение пользователя Windows (H-073) в тестах подменено: настоящие
переменные владельца направили бы копию в его каталог на Диске. Тесты с хуком
(отдельный процесс, подмена туда не доходит) задают все три настройки в
окружении процесса — оно главнее окружения пользователя.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools" / "backup.py"
CI = ROOT / ".github" / "workflows" / "ci.yml"

backup: Any = tool("tools/backup.py")

REAL_USER_ENVIRONMENT = backup.user_environment
PLACES = ("параметр", "окружение процесса", "окружение пользователя")
"""Три места поиска настройки — их называет отказ (H-073)."""

GIT_ENV = {
    "GIT_AUTHOR_NAME": "test",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "test",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
}


def _env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("INTERIOR_")}
    env.update(GIT_ENV)
    env.update(extra)
    return env


def git(
    cwd: Path, *args: str, env: dict[str, str] | None = None, check: bool = True
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env or _env(),
        check=check,
    )


@pytest.fixture(autouse=True)
def no_user_environment(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Окружение пользователя Windows — пустой словарь, который тест может наполнить."""
    fake: dict[str, str] = {}
    monkeypatch.setattr(backup, "user_environment", fake.get)
    for name in backup.SETTING_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    return fake


@pytest.fixture
def layout(tmp_path: Path) -> dict[str, Path]:
    """Репозиторий с двумя ветками и тегом, outbox, данные с базой, память."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "a.txt").write_text("a\n", encoding="utf-8")
    git(repo, "add", "a.txt")
    git(repo, "commit", "-q", "-m", "first")
    git(repo, "tag", "v1")
    git(repo, "switch", "-q", "-c", "t/001-feature")
    (repo / "b.txt").write_text("b\n", encoding="utf-8")
    git(repo, "add", "b.txt")
    git(repo, "commit", "-q", "-m", "second")
    git(repo, "switch", "-q", "main")
    outbox = repo / ".claude" / "outbox"
    outbox.mkdir(parents=True)
    (outbox / "report.md").write_text("отчёт\n", encoding="utf-8")

    data = tmp_path / "data"
    (data / "plans").mkdir(parents=True)
    (data / "plans" / "p.pdf").write_bytes(b"%PDF-synthetic")
    db = sqlite3.connect(data / "catalog.sqlite3")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE t (v TEXT)")
    db.execute("INSERT INTO t VALUES ('row')")
    db.commit()
    db.close()

    memory = tmp_path / "memory"
    memory.mkdir()
    (memory / "MEMORY.md").write_text("- память\n", encoding="utf-8")
    return {
        "repo": repo,
        "data": data,
        "memory": memory,
        "dest": tmp_path / "disk",
        "tmp": tmp_path,
    }


def _args(layout: dict[str, Path], *extra: str) -> list[str]:
    return [
        "--repo",
        str(layout["repo"]),
        "--backup-dir",
        str(layout["dest"]),
        "--data-dir",
        str(layout["data"]),
        "--memory-dir",
        str(layout["memory"]),
        *extra,
    ]


def _part_files(dest: Path, part: str) -> list[Path]:
    directory = dest / part
    return (
        sorted(p for p in directory.iterdir() if backup.NAME_RE.match(p.name))
        if directory.is_dir()
        else []
    )


def test_bundle_restores_branches_and_tag(layout: dict[str, Path]) -> None:
    assert backup.main(_args(layout)) == 0
    [bundle] = _part_files(layout["dest"], "repo")
    clone = layout["tmp"] / "restored"
    git(layout["tmp"], "clone", "-q", "--mirror", str(bundle), str(clone))
    refs = ("refs/heads/main", "refs/heads/t/001-feature", "refs/tags/v1")
    for ref in refs:
        original = git(layout["repo"], "rev-parse", ref).stdout.strip()
        restored = git(clone, "rev-parse", ref).stdout.strip()
        assert restored == original, ref


def test_corrupted_bundle_is_caught_and_not_placed(
    layout: dict[str, Path], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    real_git = backup._git

    def truncating_git(repo: Path, *args: str) -> str:
        out: str = real_git(repo, *args)
        if args[:2] == ("bundle", "create"):
            built = Path(next(a for a in args if a.endswith(".bundle")))
            built.write_bytes(built.read_bytes()[: built.stat().st_size // 2])
        return out

    monkeypatch.setattr(backup, "_git", truncating_git)
    assert backup.main(_args(layout)) == 1
    assert "repo:" in capsys.readouterr().err
    repo_dir = layout["dest"] / "repo"
    assert not repo_dir.exists() or list(repo_dir.iterdir()) == []


class _FakeKey:
    def __enter__(self) -> _FakeKey:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


SETUP_SCRIPT = "migrate-to-github-2026-11-29.ps1"
MERGE_SCRIPT = "merge-branch.ps1"
MERGE_MARKER = "H-073"
"""Метка в `merge-branch.ps1`: эта версия скрипта переменные копии сама не читает.

Без метки тест пропускается с причиной, а не падает: скрипт вне индекса git, и
исправленный файл (`.claude/outbox/merge-branch.H-073.ps1`) координатор кладёт
в основное дерево после слияния волны — до того красным стал бы `verify` во
всех деревьях."""

ENV_NAME_RE = r"INTERIOR_[A-Z_]+"


def test_retention_keeps_last_and_one_per_month() -> None:
    start = datetime(2026, 9, 1, 12, 0, 0)
    stamps = [start + timedelta(days=2 * i + (i % 3)) for i in range(40)]  # сентябрь–ноябрь
    names = [f"{backup.PREFIX}-repo-{s:%Y%m%d-%H%M%S}.bundle" for s in stamps]
    names.append("чужой-файл.bundle")
    doomed = set(backup.to_delete(names, keep_last=14, keep_months=12))

    newest_first = sorted(names[:40], reverse=True)
    expected_keep = set(newest_first[:14])
    for month in {s.strftime("%Y%m") for s in stamps}:
        expected_keep.add(max(n for n in names[:40] if f"-{month}" in n))
    assert set(names[:40]) - doomed == expected_keep
    assert "чужой-файл.bundle" not in doomed
    assert len(expected_keep) < 40


def _install_and_remote(layout: dict[str, Path]) -> Path:
    remote = layout["tmp"] / "remote.git"
    git(layout["tmp"], "init", "-q", "--bare", str(remote))
    git(layout["repo"], "remote", "add", "origin", str(remote))
    assert backup.main(["--install-hook", "--repo", str(layout["repo"])]) == 0
    return remote


def test_failed_backup_blocks_push(layout: dict[str, Path]) -> None:
    """Сбой копии — каталога данных нет.

    Все три настройки — в окружении процесса: без одной из них хук (отдельный
    процесс, подмена окружения пользователя туда не доходит) нашёл бы настоящую
    у пользователя Windows и копировал бы в каталог владельца (H-073).
    """
    remote = _install_and_remote(layout)
    env = _env(
        INTERIOR_BACKUP_DIR=str(layout["dest"]),
        INTERIOR_DATA_DIR=str(layout["tmp"] / "no-such-data"),
        INTERIOR_AGENT_MEMORY_DIR=str(layout["memory"]),
    )
    result = git(layout["repo"], "push", "-q", "origin", "main", env=env, check=False)
    assert result.returncode != 0
    assert backup.ENV_DATA_DIR in result.stderr
    assert git(remote, "rev-parse", "--verify", "--quiet", "main", check=False).returncode != 0
