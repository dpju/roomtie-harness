"""Переключение на 3.0 в коде (H-174 п. 2, H-207 п. 3): точки входа 2.0 — цикл волн,
интеграция волны, окно координатора, новая запись реестра решений — отвечают отказом
с отсылкой к PRD, а шага «хендофф актуален» в `verify` нет. Сами модули остаются для
чтения архивов до M-HarnessRepo."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from tools_import import load_file
from tools_import import tool as load_tool

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    ("module", "argv"),
    [
        ("run_waves", ["--max-attempts", "1"]),
        ("integrate_wave", ["--wave", "1"]),
        ("launch_coordinator", ["--dry-run"]),
        ("decisions", ["add", "--kind", "вопрос", "--source", "тест", "суть"]),
    ],
)
def test_entry_point_of_2_0_refuses_and_points_to_prd(
    module: str, argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert load_tool(f"tools/{module}.py").main(argv) == 1
    captured = capsys.readouterr()
    text = captured.out + captured.err
    assert "prd/" in text and "tools/prd.py" in text, text
    assert "17.12.2026" in text


def test_decisions_still_reads_checks_and_lists(tmp_path: Path) -> None:
    # Отказ — только новым записям: чтение реестра работает (H-207 п. 3).
    decisions: Any = load_tool("tools/decisions.py")
    assert decisions.main(["--root", str(ROOT), "check"]) == 0


def test_verify_has_no_handoff_step() -> None:
    tasks: Any = load_file(ROOT / "tasks.py", "tasks_switch")
    commands = [cmd for _title, cmd in tasks.HARNESS]
    assert not any("check_handoff" in " ".join(cmd) for cmd in commands), commands
    assert not any("хендофф" in title for title, _cmd in tasks.HARNESS)


def test_wave_skill_says_it_is_retired() -> None:
    # Текст скилла — аргумент: его читает сессия вместо запуска волны.
    text = (ROOT / ".claude" / "commands" / "wave.md").read_text(encoding="utf-8")
    assert "Не используется с 17.12.2026" in text and "prd/" in text
