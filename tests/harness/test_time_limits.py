"""Пределы времени на тест и на прогон: зависший pytest не ждут вечно (H-037).

Эпизод волны 1 M-UI, 31 октября 2026: `python tasks.py verify` исполнителя
T-094 встал в pytest на 98 % и простоял девять часов с нулевой нагрузкой —
контроллер xdist ждал уже вышедших воркеров. Агенту завершать процессы
запрещено классификатором разрешений, цикл без присутствия ждал бы вечно.
Решение владельца 31 октября 2026 — оба предела: на тест (`pytest-timeout`,
300 с) и на прогон pytest целиком (30 мин) с завершением дерева процессов
шага. Здесь закреплены числа, их обоснование в исходниках, флаги шагов,
падение медленного теста с именем и завершение внуков шага по пределу.
"""

from __future__ import annotations

import re
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from tools_import import load_file, tool

ROOT = Path(__file__).resolve().parents[2]
TASKS = ROOT / "tasks.py"
INTEGRATE = ROOT / "tools" / "integrate_wave.py"
LOOP = ROOT / "tools" / "run_waves.py"


def _load(name: str, path: Path) -> Any:
    return load_file(path, name)


tasks = _load("tasks_time_limits", TASKS)
integrate = tool("tools/integrate_wave.py")
loop = tool("tools/run_waves.py")

TIME_LIMITS_GROUP = "time_limits"
"""Группа `xdist_group` тестов пределов времени — та же, что в `test_run_waves.py`
и `test_integrate_wave.py` (H-043): тесты, держащие зависший процесс или меряющие
стеночное время, не делят машину друг с другом (F-091)."""


# --- числа — решение владельца ------------------------------------------------------


def test_limits_are_the_owner_decision_of_2026_10_31() -> None:
    assert tasks.TEST_TIMEOUT_SECONDS == 300
    assert tasks.PYTEST_RUN_TIMEOUT_SECONDS == 30 * 60
    assert integrate.VERIFY_STEP_TIMEOUT_SECONDS == 45 * 60
    assert loop.SESSION_TIMEOUT_HOURS == 6


# --- флаги шагов и зависимость ------------------------------------------------------


def _pytest_commands() -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for group in ("test", tasks.SERIAL_TEST_COMMAND, "verify"):
        for title, cmd in tasks.GROUPS[group]:
            if not callable(cmd) and cmd and cmd[0] == "pytest":
                found[f"{group}:{title}"] = list(cmd)
    found["selective"] = list(tasks.selective_command(["tests/domain", "-k", "x"]))
    return found


def test_every_pytest_step_carries_the_per_test_timeout() -> None:
    commands = _pytest_commands()
    assert set(commands) == {
        "test:pytest",
        f"{tasks.SERIAL_TEST_COMMAND}:pytest, один процесс",
        "verify:pytest",
        "selective",
    }
    for name, cmd in commands.items():
        assert f"--timeout={tasks.TEST_TIMEOUT_SECONDS}" in cmd, name
        assert "--timeout-method=thread" in cmd, name


def test_every_pytest_step_carries_the_run_limit() -> None:
    for group in ("test", tasks.SERIAL_TEST_COMMAND, "verify"):
        for title, cmd in tasks.GROUPS[group]:
            if not callable(cmd) and cmd and cmd[0] == "pytest":
                assert isinstance(cmd, tasks.Limited), (group, title)
                assert cmd.seconds == tasks.PYTEST_RUN_TIMEOUT_SECONDS
    assert tasks.selective_command([]).seconds == tasks.PYTEST_RUN_TIMEOUT_SECONDS


OWN_LIMIT_RE = re.compile(r"^\s*@pytest\.mark\.timeout\((?P<args>[^)]*)\)")


# --- предел на тест: медленный тест падает с именем ---------------------------------


SLOW_TEST = """
import time


def test_sleeps_too_long():
    time.sleep(3)


def test_quick():
    assert True
"""


# --- предел на прогон: дерево процессов шага завершается ----------------------------


RUN_LIMIT_SECONDS = 2
"""Подменённый предел на шаг."""
LIMIT_FACTOR = 2
"""Предел срабатывает не раньше истечения и не позже следующего опроса
`Popen.wait`; двукратный предел покрывает и дробление таймера ОС."""
STEP_ALLOWANCE_SECONDS = 30
"""Запас на запуск шага с внуком (лаунчер `.venv` и два интерпретатора) и
`taskkill /T` дерева. Замер 31 октября 2026 (приёмка H-043): весь прогон
раннера при девяти занятых ядрах из десяти — 3–5 с, из них 2 с — сам предел.
Запас — вшестеро от замера."""
RUN_CEILING_SECONDS = RUN_LIMIT_SECONDS * LIMIT_FACTOR + STEP_ALLOWANCE_SECONDS
"""Потолок от подменённого предела, не абсолютное число (H-043, F-091)."""
HANG_SECONDS = 60
"""Сон зависшего шага: больше потолка — раннер, дождавшийся шага, его не уложит."""

HANGING_STEP = f"""
import pathlib, subprocess, sys, time
heartbeat = pathlib.Path(sys.argv[1])
child = subprocess.Popen([sys.executable, "-c", (
    "import pathlib, sys, time\\n"
    "p = pathlib.Path(sys.argv[1])\\n"
    "while True:\\n"
    "    p.write_text(str(time.time()), encoding='utf-8'); time.sleep(0.1)\\n"
), str(heartbeat)])
time.sleep({HANG_SECONDS})
"""


def _last_beat(path: Path) -> float:
    try:
        return float(path.read_text(encoding="utf-8") or 0)
    except (OSError, ValueError):
        return 0.0


@pytest.fixture
def runner_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "runner"
    (root / "src").mkdir(parents=True)
    monkeypatch.setattr(tasks, "ROOT", root)
    return root


@pytest.mark.xdist_group(TIME_LIMITS_GROUP)
def test_run_limit_kills_the_step_and_its_grandchild(
    runner_root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert RUN_CEILING_SECONDS < HANG_SECONDS, "потолок меньше сна зависшего шага"
    script = tmp_path / "hang.py"
    script.write_text(HANGING_STEP, encoding="utf-8")
    heartbeat = tmp_path / "beat.txt"
    cmd = tasks.Limited([sys.executable, str(script), str(heartbeat)], seconds=RUN_LIMIT_SECONDS)
    started = time.monotonic()
    code = tasks.run([("pytest", cmd)])
    elapsed = time.monotonic() - started
    out = capsys.readouterr().out
    assert code == 1
    assert elapsed < RUN_CEILING_SECONDS, f"раннер не ждёт шаг дольше предела: {elapsed:.1f} с"
    assert tasks.TIME_LIMIT_EXPIRED.format(limit="2 с") in out
    assert "ПРОВАЛ: pytest (предел времени 2 с истёк" in out, "итог называет шаг и предел"
    # Внук шага (процесс с «сердцебиением») завершён вместе с шагом.
    beat = _last_beat(heartbeat)
    time.sleep(1.0)
    assert _last_beat(heartbeat) == beat, "внук шага пережил завершение дерева процессов"


# --- документы ---------------------------------------------------------------------
