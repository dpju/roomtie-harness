"""Живые замеры — своей командой раннера, без внешнего предела шага (H-080).

Эпизод F-181 (повтор T-170, 29 ноября 2026): этап 2 живого замера чистового
кадра запускался `python tasks.py test <модуль> -s --timeout=0`; `--timeout=0`
снимал предел pytest на тест, но не предел шага выборочного прогона (30 мин), и
замер оборвался без итога. Здесь на подложном дереве с копией раннера, где
предел шага — 2 с, а на тест — 1 с: замер дольше обоих пределов командой
`bench` доходит до конца и пишет итог, `test` с переменной заказа отказывает и
называет команду, а без заказа предел шага в копии действует как прежде.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from tools_import import load_file

from runner_copy import copy_runner

ROOT = Path(__file__).resolve().parents[2]


def _load_tasks() -> Any:
    return load_file(ROOT / "tasks.py", "tasks_live_bench")


tasks = _load_tasks()

STEP_LIMIT_SECONDS = 2
"""Предел шага pytest в копии раннера вместо 30 мин дерева."""
TEST_LIMIT_SECONDS = 1
"""Предел на тест в копии вместо 300 с дерева."""
UNITS = 4
UNIT_SECONDS = 1.0
"""Замер — четыре единицы по секунде: дольше предела шага и предела на тест."""

ORDER_VAR = "INTERIOR_FAKE_BENCH"
OUT_VAR = "FAKE_BENCH_OUT"

FAKE_BENCH = f'''
import json, os, time
from pathlib import Path

import pytest

BENCH_ENV = "{ORDER_VAR}"


def test_fake_bench():
    if os.environ.get(BENCH_ENV) != "1":
        pytest.skip("замер не заказан")
    out = Path(os.environ["{OUT_VAR}"])
    done = []
    for unit in range({UNITS}):
        time.sleep({UNIT_SECONDS})
        done.append(unit)
        out.write_text(json.dumps({{"done": done}}), "utf-8")
'''

SLOW_PLAIN = f"""
import time


def test_slow_plain():
    time.sleep({UNITS * UNIT_SECONDS})
"""


def _substitute(text: str, pattern: str, line: str) -> str:
    replaced, count = re.subn(pattern, line, text, flags=re.MULTILINE)
    assert count == 1, f"в копии раннера нет строки {pattern!r}: подмена не на месте"
    return replaced


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """Подложное дерево: копия раннера с короткими пределами, пакет `interior` и
    два модуля — замер дольше пределов и обычный тест той же длины."""
    root = tmp_path / "tree"
    package = root / "src" / "interior"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    runner = copy_runner(root)
    text = runner.read_text(encoding="utf-8")
    text = _substitute(
        text,
        r"^PYTEST_RUN_TIMEOUT_SECONDS = .*$",
        f"PYTEST_RUN_TIMEOUT_SECONDS = {STEP_LIMIT_SECONDS}",
    )
    text = _substitute(
        text, r"^TEST_TIMEOUT_SECONDS = .*$", f"TEST_TIMEOUT_SECONDS = {TEST_LIMIT_SECONDS}"
    )
    runner.write_text(text, encoding="utf-8", newline="")
    tests = root / "tests"
    tests.mkdir()
    (tests / "test_fake_live.py").write_text(FAKE_BENCH, encoding="utf-8")
    (tests / "test_slow_plain.py").write_text(SLOW_PLAIN, encoding="utf-8")
    return root


def _run(tree: Path, *args: str, **extra: str) -> subprocess.CompletedProcess[str]:
    env = {
        key: value for key, value in os.environ.items() if not tasks.BENCH_ORDER_RE.fullmatch(key)
    }
    # Признак вложенного прогона с живым pid: замер блокировку машины не ждёт —
    # чужой `verify` на машине не задерживает тест.
    env.update(
        {"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", tasks.OUTER_RUN_VAR: str(os.getpid())}
    )
    env.update(extra)
    return subprocess.run(
        [sys.executable, "tasks.py", *args],
        cwd=tree,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def test_test_with_the_order_variable_refuses_and_names_the_command(
    tree: Path, tmp_path: Path
) -> None:
    out = tmp_path / "summary.json"
    result = _run(
        tree, "test", "tests/test_fake_live.py", "-s", **{ORDER_VAR: "1", OUT_VAR: str(out)}
    )
    output = result.stdout + result.stderr
    assert result.returncode == 2, output
    assert ORDER_VAR in output, output
    assert "python tasks.py bench tests/test_fake_live.py -s" in output, output
    assert not out.exists(), "замер не начинался"


# --- команда и отказ без подпроцесса --------------------------------------------------


def test_bench_command_has_no_step_limit_and_no_per_test_limit_and_takes_the_lock() -> None:
    cmd = tasks.bench_command(["tests/application/test_final_frame_live.py", "-k", "x"])
    assert cmd.seconds is None, "внешнего предела шага у замера нет"
    assert cmd[:3] == ["pytest", "--timeout=0", "-s"]
    assert cmd[3:] == ["tests/application/test_final_frame_live.py", "-k", "x"]
    assert tasks.takes_machine_lock(cmd), "замер занимает машину: чужой verify ждёт (H-050)"


def test_order_variables_are_named_only_when_ordered() -> None:
    env = {
        "INTERIOR_FINAL_FRAME_BENCH": "1",
        "INTERIOR_RENDER_BENCH": "0",
        "INTERIOR_RENDER_BENCH_OUT": "1",
        "INTERIOR_FINAL_FRAME_T176_BENCH": "1",
    }
    assert tasks.bench_orders(env) == [
        "INTERIOR_FINAL_FRAME_BENCH",
        "INTERIOR_FINAL_FRAME_T176_BENCH",
    ]
