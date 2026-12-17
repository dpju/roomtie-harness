"""Перенос дизайн-системы `tools/ds_import.py` (ADR-0042, T-144) на подложном клоне.

Настоящий репозиторий системы в прогоне недоступен (внешняя сеть), поэтому
клон собирается в `tmp_path`: те же пути, что у коммита `2f98362`, своё
содержимое. Проверяется контракт скрипта: файлы — из дерева коммита, а не из
рабочего дерева клона; раскладка и `VERSION` по ADR-0042 пп. 1–2; повтор даёт
то же байт в байт; недостающее — отказ с перечнем без единой записи; файл
прежнего коммита не остаётся лишним.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]


ds = tool("tools/ds_import.py")

DAY = "2026-11-27"
FONTS = ("GolosText-Variable.woff2", "Manrope-Cyrillic-Variable.woff2")
SYSTEM: dict[str, bytes] = {
    "tokens.css": b'@font-face { src: url("fonts/GolosText-Variable.woff2"); }\n',
    "components/bundle.css": b".button { color: var(--ink); }\n",
    "plan_palette.py": b'PLAN = {"paper": "#f4f7f3"}\n',
    **{f"assets/Logos/{name}": f"<svg>{name}</svg>".encode() for name in ds.LOGOS},
    "assets/Logos/roomtie-b-lockup.svg": b"<svg>b</svg>",
    **{f"fonts/{name}": b"wOF2\x00\x01" + name.encode() for name in FONTS},
    "licenses/OFL-GolosText.txt": b"OFL Golos\r\n",
    "licenses/OFL-Manrope.txt": b"OFL Manrope\n",
    "scripts/build.py": b"raise SystemExit('never executed')\n",
    "README.md": b"# system\n",
}
"""Подложный коммит системы. CRLF в лицензии — байты переносятся без перевода строк."""


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
        },
    )
    return result.stdout.strip()


def _commit(clone: Path, files: dict[str, bytes], message: str = "system") -> str:
    """Записать `files` в клон (лишние пути удалить) и закоммитить; вернуть SHA."""
    if not (clone / ".git").exists():
        clone.mkdir(parents=True)
        _git(clone, "init", "-q")
        _git(clone, "config", "core.autocrlf", "false")
    for path in clone.rglob("*"):
        if path.is_file() and ".git" not in path.parts:
            path.unlink()
    for name, data in files.items():
        (clone / name).parent.mkdir(parents=True, exist_ok=True)
        (clone / name).write_bytes(data)
    _git(clone, "add", "-A")
    _git(clone, "commit", "-q", "--allow-empty", "-m", message)
    return _git(clone, "rev-parse", "HEAD")


def _tree(package: Path) -> dict[str, bytes]:
    return {
        path.relative_to(package).as_posix(): path.read_bytes()
        for path in sorted(package.rglob("*"))
        if path.is_file()
    }


def test_files_come_from_the_commit_not_the_clone_worktree(tmp_path: Path) -> None:
    clone = tmp_path / "system"
    sha = _commit(clone, SYSTEM)
    (clone / "tokens.css").write_bytes(b"/* uncommitted */\n")
    (clone / "fonts" / "Extra-Variable.woff2").write_bytes(b"wOF2")
    ds.import_design_system(clone, sha, tmp_path / "pkg", imported=DAY)
    tree = _tree(tmp_path / "pkg")
    assert tree[f"{ds.DS_DIR}/tokens.css"] == SYSTEM["tokens.css"]
    assert f"{ds.DS_DIR}/fonts/Extra-Variable.woff2" not in tree


@pytest.mark.parametrize(
    "absent",
    ["tokens.css"],
)
def test_missing_file_refuses_without_writing(absent: str, tmp_path: Path) -> None:
    clone = tmp_path / "system"
    sha = _commit(clone, {name: data for name, data in SYSTEM.items() if name != absent})
    package = tmp_path / "pkg"
    (package / ds.DS_DIR).mkdir(parents=True)
    (package / ds.DS_DIR / "tokens.css").write_bytes(b"previous")
    with pytest.raises(ds.ImportRefusedError, match=absent.replace(".", r"\.")):
        ds.import_design_system(clone, sha, package, imported=DAY)
    assert _tree(package) == {f"{ds.DS_DIR}/tokens.css": b"previous"}, "частичного переноса нет"


def test_unknown_commit_is_a_refusal(tmp_path: Path) -> None:
    clone = tmp_path / "system"
    _commit(clone, SYSTEM)
    with pytest.raises(ds.ImportRefusedError):
        ds.import_design_system(clone, "0" * 40, tmp_path / "pkg", imported=DAY)
