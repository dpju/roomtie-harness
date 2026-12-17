"""Хуки читают вход Claude Code как UTF-8 и печатают UTF-8 при любой консоли (H-147).

Claude Code пишет в stdin хука JSON в UTF-8 и читает его stdout как UTF-8, а
системный `python`, которым запускаются хуки, берёт для каналов кодировку
консоли — на машине владельца cp1251. Хук, читавший `sys.stdin.read()`,
получал кириллицу кракозябрами: поручение владельца на доске записывалось
«�� � �������� …» (находка F-234), а путь с кириллицей предохранитель видел
не тем путём.

Здесь — два слоя проверки:

* **поведение**: хуки запускаются подпроцессом с `PYTHONIOENCODING=cp1251`
  (кодировка каналов машины владельца на любой машине, в том числе в CI на
  Linux) и получают байты UTF-8 — ровно то, что подаёт Claude Code;
* **сторож по исходникам**: ни один модуль `tools/hooks/` не трогает
  `sys.stdin` и не перенастраивает каналы сам, мимо помощника
  `tools/hooks/hook_io.py`, и каждый хук им пользуется. Класс закрыт целиком:
  новый хук с `sys.stdin.read()` — красный `verify` с путём и строкой.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

import pytest

# Хуки запускаются подпроцессом из корня дерева и читают его доску и настройки —
# модуль целиком идёт одним воркером с прочими такими тестами (H-020).
pytestmark = pytest.mark.xdist_group("repo_tree")

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
HOOKS = TOOLS / "hooks"
HELPER = "hook_io.py"

CONSOLE_ENCODING = "cp1251"
"""Кодировка каналов системного python на машине владельца (F-234)."""

ORDER_TEXT = "Проверь доску: поручение владельца — «ёжик» №5, без кракозябр"


def _console_env(encoding: str = CONSOLE_ENCODING) -> dict[str, str]:
    """Окружение процесса хука с каналами в кодировке `encoding`.

    `PYTHONUTF8` снимается: режим UTF-8 интерпретатора замаскировал бы дефект,
    а у системного python владельца его нет.
    """
    env = {key: value for key, value in os.environ.items() if key != "PYTHONUTF8"}
    env["PYTHONIOENCODING"] = encoding
    return env


def _run(
    script: Path, payload: Mapping[str, object], cwd: Path, encoding: str = CONSOLE_ENCODING
) -> subprocess.CompletedProcess[bytes]:
    """Хук подпроцессом; вход — байты UTF-8, как их пишет Claude Code."""
    return subprocess.run(
        [sys.executable, str(script)],
        input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        cwd=cwd,
        env=_console_env(encoding),
        capture_output=True,
        check=False,
        timeout=60,
    )


# --- поведение ----------------------------------------------------------------


def _write_decision(encoding: str) -> subprocess.CompletedProcess[bytes]:
    payload = {
        "session_id": "f234abcd",
        "tool_name": "Write",
        "tool_input": {"file_path": "product/заметки-владельца.md", "content": "x"},
    }
    return _run(HOOKS / "guard.py", payload, cwd=ROOT, encoding=encoding)


def test_guard_sees_cyrillic_path_as_written_under_cp1251_console() -> None:
    # Решение предохранителя по пути с кириллицей не зависит от кодировки консоли.
    console = _write_decision(CONSOLE_ENCODING)
    native = _write_decision("utf-8")
    assert console.returncode == native.returncode == 0
    assert console.stdout == native.stdout
    answer = json.loads(console.stdout.decode("utf-8"))["hookSpecificOutput"]
    assert answer["permissionDecision"] == "ask"
    assert "заметки-владельца.md" in answer["permissionDecisionReason"]


# --- сторож по исходникам -----------------------------------------------------


def _is_sys_attribute(node: ast.AST, names: tuple[str, ...]) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and node.attr in names
        and isinstance(node.value, ast.Name)
        and node.value.id == "sys"
    )


def channel_violations(path: Path) -> list[str]:
    """Места модуля хука, работающие с каналами мимо `hook_io`: `путь:строка: что`.

    Нарушение — любое обращение к `sys.stdin` (чтение текста в кодировке
    консоли — дефект F-234; байтами — тоже только через помощника, чтобы
    правило было одно) и любой `.reconfigure(` (перенастройка вывода — работа
    помощника, копия по хукам расходится).
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and _is_sys_attribute(node, ("stdin",)):
            found.append(f"{path}:{node.lineno}: sys.stdin мимо hook_io")
        elif isinstance(node, ast.ImportFrom) and node.module == "sys":
            if any(alias.name == "stdin" for alias in node.names):
                found.append(f"{path}:{node.lineno}: from sys import stdin мимо hook_io")
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "reconfigure"
        ):
            found.append(f"{path}:{node.lineno}: reconfigure каналов мимо hook_io")
    return found


def uses_helper(path: Path) -> bool:
    """Модуль читает вход через `hook_io.read_text` или `hook_io.read_bytes`."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return any(
        isinstance(node, ast.Attribute)
        and node.attr in ("read_text", "read_bytes")
        and isinstance(node.value, ast.Name)
        and node.value.id == "hook_io"
        for node in ast.walk(tree)
    )


def _hook_modules() -> list[Path]:
    return sorted(path for path in HOOKS.glob("*.py") if path.name != HELPER)


def test_every_hook_reads_input_through_helper() -> None:
    for path in _hook_modules():
        assert uses_helper(path), f"{path}: вход хука читается не через hook_io"


@pytest.mark.parametrize(
    ("source", "expected"),
    [("import sys\nraw = sys.stdin.read()\n", "2: sys.stdin")],
)
def test_sentinel_names_path_and_line(tmp_path: Path, source: str, expected: str) -> None:
    sample = tmp_path / "bad_hook.py"
    sample.write_text(source, encoding="utf-8")
    violations = channel_violations(sample)
    assert len(violations) == 1, violations
    assert violations[0].startswith(f"{sample}:{expected}"), violations
