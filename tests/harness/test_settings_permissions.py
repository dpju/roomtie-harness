"""Разрешения проекта (`.claude/settings.json`): команды протокола покрыты, путей пользователя нет.

Задача H-127. 3.12.2026 координатор вехи M-Harness2 несколько раз встал на
системном «Do you want to proceed?»; ответы «всегда разрешать» осели в
`.claude/settings.local.json` правилами под одну задачу и абсолютным путём
(`additionalDirectories: C:/Users/…`). Переносимым харнессом (веха
M-HarnessRepo: Windows, macOS, Linux) такая настройка не является.

Проверяется:

* каждая команда из кода скиллов `/wave` и `/task` (встроенные и блочные
  фрагменты, начинающиеся с исполняемого файла протокола) покрыта правилом
  `allow` в обеих оболочках — в сессии `claude -p` команда вне `allow`
  отклоняется без вопроса (H-033), в режиме `auto` её судит классификатор;
* в `settings.json` нет абсолютного пути пользователя ни в каком виде;
* режим интерактивных сессий владельца — `acceptEdits` (п. 1 карточки: не
  меняется без решения владельца), `bypassPermissions` нет нигде — он
  отключает хуки;
* правила `deny` держат то, что предохранитель держит хуком.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = ROOT / ".claude" / "settings.json"

COMMAND_HEADS = ("python", "git", "uv", "powershell", "ruff", "pytest", "mypy")
"""Исполняемые файлы протокола: фрагмент кода, начинающийся с одного из них, —
команда, которую сессия исполнит в оболочке."""

SHELLS = ("Bash", "PowerShell")

USER_PATH = re.compile(
    r"(?i)(?:\b[a-z]:[\\/]|//[a-z]/|/users/|/home/|\\users\\|%userprofile%|\$home\b)"
)
"""Абсолютный путь пользователя: буква диска, форма Git Bash `//c/`, каталоги
пользователя macOS/Linux/Windows, переменные домашнего каталога."""

INLINE = re.compile(r"`([^`]+)`")
FENCE = re.compile(r"```[^\n]*\n(.*?)```", re.S)


def _settings() -> dict[str, Any]:
    settings: dict[str, Any] = json.loads(SETTINGS.read_text(encoding="utf-8"))
    return settings


def _rules(kind: str) -> list[str]:
    return list(_settings()["permissions"].get(kind, []))


def _matches(rule: str, tool: str, command: str) -> bool:
    """Правило вида `Tool(шаблон)`: `*` — любая строка, как у Claude Code."""
    match = re.fullmatch(r"(\w+)\((.*)\)", rule, re.S)
    if not match or match.group(1) != tool:
        return False
    pattern = "".join(
        ".*" if part == "*" else re.escape(part) for part in re.split(r"(\*)", match.group(2))
    )
    return re.fullmatch(pattern, command, re.S) is not None


def test_settings_have_no_absolute_user_path() -> None:
    text = SETTINGS.read_text(encoding="utf-8")
    assert USER_PATH.findall(text) == [], "личный абсолютный путь в settings.json"
    assert "additionalDirectories" not in _settings()["permissions"] or all(
        not USER_PATH.search(entry) for entry in _settings()["permissions"]["additionalDirectories"]
    )


def test_interactive_mode_is_unchanged_and_bypass_is_nowhere() -> None:
    settings = _settings()
    assert settings["permissions"]["defaultMode"] == "acceptEdits", (
        "смена режима интерактивных сессий — предложение владельцу (H-127, п. 1)"
    )
    assert "bypassPermissions" not in json.dumps(settings["permissions"])
    assert "disableBypassPermissionsMode" not in settings["permissions"]


@pytest.mark.parametrize(
    "command",
    ["git push origin main"],
)
def test_history_rewrites_are_denied_in_both_shells(command: str) -> None:
    for shell in SHELLS:
        assert any(_matches(rule, shell, command) for rule in _rules("deny")), (shell, command)


READ_ONLY_POWERSHELL = (
    "echo",
    "Select-Object",
    "Where-Object",
    "Sort-Object",
    "Measure-Object",
    "Format-Table",
    "Out-String",
    "Join-Path",
    "Split-Path",
    "Resolve-Path",
    "Get-Location",
    "Get-Date",
)
"""Утилиты, которые 3.12.2026 владелец разрешал по одной в `settings.local.json`
(составные команды координатора: `…; echo "КОД: $LASTEXITCODE"`, `| Select-Object`)."""

WRITING_HEADS = (
    "Remove-Item",
    "Set-Content",
    "Add-Content",
    "Out-File",
    "Move-Item",
    "Copy-Item",
    "rm ",
    "del ",
)


def test_allow_has_nothing_that_writes_or_deletes() -> None:
    for rule in _rules("allow"):
        inner = rule.partition("(")[2]
        assert not inner.startswith(WRITING_HEADS), rule


# --- разборщик на образцах (F-002: проверка проверяется) --------------------------------
