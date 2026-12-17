"""Один параллельный прогон pytest на машине; воркеры — по физическим ядрам (H-050).

Замер 4 ноября 2026: полный прогон с флагами `verify` рядом с одновременным
`verify` другой сессии — 11 мин 29 с при 4–5 мин на свободной машине, CPU
100 %. Каждый `verify` поднимал `-n auto` — по воркеру на логическое ядро, —
и два прогона делили двадцать ядер на сорок воркеров; под такой нагрузкой
краснели тесты с пределом времени (F-121) и умирали воркеры (F-092, F-117).

Закреплено:

* шаг pytest с раздачей по воркерам (`test`, `verify`, выборочный `test -n …`)
  берёт общую для машины блокировку (файл во временном каталоге машины);
  линтер, mypy, шаги харнесса, `test-seq` и выборочный прогон без `-n` — нет;
* второй такой шаг ждёт первый и называет его (дерево, pid, время начала) не
  чаще раза в `PYTEST_LOCK_NOTICE_SECONDS`; ожидание не входит в
  `PYTEST_RUN_TIMEOUT_SECONDS`, у него свой предел, по истечении — красный шаг с
  именем держателя;
* держатель, умерший без уборки (файл записи остался), перехватывается сразу и
  со строкой о перехвате; блокировка отпускается и при красном шаге, и при
  истёкшем пределе прогона;
* вложенный прогон (`tasks.py test` подпроцессом из теста внешнего прогона) не
  ждёт блокировку внешнего — признак `OUTER_RUN_VAR` от шага-держателя;
* `PYTEST_WORKERS` — по замеру H-050: число физических ядер выигрыша не дало,
  остаётся `auto`, цифры — в строке документации константы.

Блокировка в тестах — во временном каталоге теста (`MACHINE_LOCK` подменён,
у подпроцессов — `TEMP`/`TMP`), не машинная: тест внутри `verify` не должен
ждать сам себя.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from tools_import import load_file

ROOT = Path(__file__).resolve().parents[2]
TASKS = ROOT / "tasks.py"


def _load_tasks() -> Any:
    return load_file(TASKS, "tasks_machine_lock")


tasks = _load_tasks()

TIME_LIMITS_GROUP = "time_limits"
"""Группа тестов, меряющих стеночное время (H-043, F-091): машину друг с другом
не делят. Тот же, что в `test_time_limits.py`."""

POLL_SECONDS = 0.05
"""Опрос занятой блокировки в тестах — чаще, чем у раннера: тесту важна
последовательность событий, а не нагрузка от опроса."""
HOLD_SECONDS = 3.0
"""Сколько подложный держатель держит блокировку."""
PROCESS_ALLOWANCE_SECONDS = 60
"""Предел на подпроцесс теста — запуск интерпретатора и сам шаг; замер 5 ноября
2026: весь тест 3–6 с. Предел только против зависания теста, не мера скорости."""


@pytest.fixture
def lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Блокировка теста вместо машинной и короткий опрос; признака внешнего
    прогона (`verify`, внутри которого идёт тест) у процесса теста нет."""
    path: Path = tmp_path / "machine" / tasks.MACHINE_LOCK.name
    path.parent.mkdir()
    monkeypatch.setattr(tasks, "MACHINE_LOCK", path)
    monkeypatch.setattr(tasks, "PYTEST_LOCK_POLL_SECONDS", POLL_SECONDS)
    monkeypatch.delenv(tasks.OUTER_RUN_VAR, raising=False)
    return path


def _step_env(tmp_path: Path) -> dict[str, str]:
    env: dict[str, str] = tasks.build_env(run_dir=tmp_path / "run")
    env.pop(tasks.OUTER_RUN_VAR, None)
    return env


STAMP_STEP = """
import os, pathlib, sys, time
stamp = pathlib.Path(sys.argv[1])
stamp.with_suffix(".start").write_text(repr(time.time()), encoding="utf-8")
stamp.with_suffix(".outer").write_text(os.environ.get(sys.argv[3], ""), encoding="utf-8")
time.sleep(float(sys.argv[2]))
stamp.with_suffix(".end").write_text(repr(time.time()), encoding="utf-8")
sys.exit(int(sys.argv[4]))
"""
"""Подложный шаг pytest: отмечает начало и конец, признак внешнего прогона в
своём окружении и выходит с заданным кодом. Хвост `-n 2` — признак шага с
раздачей по воркерам; интерпретатор передаёт его скрипту как аргументы."""


def _stamp_step(stamp: Path, *, sleep: float = 0.0, code: int = 0, seconds: float = 60) -> Any:
    return tasks.Limited(
        [
            sys.executable,
            "-c",
            STAMP_STEP,
            str(stamp),
            str(sleep),
            tasks.OUTER_RUN_VAR,
            str(code),
            "-n",
            "2",
        ],
        seconds=seconds,
    )


HOLDER = """
import importlib.util, os, pathlib, sys, time
spec = importlib.util.spec_from_file_location("tasks_lock_holder", sys.argv[1])
tasks = importlib.util.module_from_spec(spec)
sys.modules["tasks_lock_holder"] = tasks
spec.loader.exec_module(tasks)
lock = tasks.MachineLock(pathlib.Path(sys.argv[2]))
while not lock.try_acquire():
    time.sleep(0.05)
lock.record()
pathlib.Path(sys.argv[3]).write_text(str(os.getpid()), encoding="utf-8")
time.sleep(float(sys.argv[4]))
if sys.argv[5] == "release":
    lock.release()
"""
"""Подложный держатель: берёт блокировку и пишет запись, как шаг раннера, затем
сообщает свой pid (у интерпретатора `.venv` на Windows pid лаунчера и pid
скрипта различны) и держит её. `release` — отпускает штатно, иначе процесс
выходит, не убирая записи, — как упавший или завершённый `taskkill`."""


@pytest.fixture
def holder(tmp_path: Path, lock: Path) -> Iterator[Any]:
    """Запуск подложного держателя: возвращает `(процесс, pid скрипта)` после
    того, как блокировка взята. Процессы, пережившие тест, завершаются."""
    started: list[subprocess.Popen[bytes]] = []

    def start(hold: float = HOLD_SECONDS, *, release: bool = True) -> tuple[Any, int]:
        script = tmp_path / "holder.py"
        script.write_text(HOLDER, encoding="utf-8")
        pid_file = tmp_path / f"holder-{len(started)}.pid"
        proc = subprocess.Popen(
            [
                sys.executable,
                str(script),
                str(TASKS),
                str(lock),
                str(pid_file),
                str(hold),
                "release" if release else "keep",
            ],
            env={k: v for k, v in os.environ.items() if k != tasks.OUTER_RUN_VAR},
        )
        started.append(proc)
        deadline = time.monotonic() + PROCESS_ALLOWANCE_SECONDS
        while not pid_file.exists() or not pid_file.read_text(encoding="utf-8"):
            assert proc.poll() is None, "держатель вышел, не взяв блокировку"
            assert time.monotonic() < deadline, "держатель не взял блокировку"
            time.sleep(POLL_SECONDS)
        return proc, int(pid_file.read_text(encoding="utf-8"))

    yield start
    for proc in started:
        if proc.poll() is None:
            tasks.kill_tree(proc.pid)
            proc.wait()


def _dead_pid() -> int:
    """pid процесса, который уже вышел: номер настоящий, процесса нет."""
    result = subprocess.run(
        [sys.executable, "-c", "import os; print(os.getpid())"],
        capture_output=True,
        text=True,
        check=True,
    )
    pid = int(result.stdout.strip())
    assert not tasks.pid_alive(pid), "pid вышедшего процесса числится живым"
    return pid


# --- кто берёт блокировку --------------------------------------------------------------


def test_only_parallel_pytest_steps_take_the_machine_lock() -> None:
    takers = {
        group: [title for title, cmd in steps if tasks.takes_machine_lock(cmd)]
        for group, steps in tasks.GROUPS.items()
    }
    assert takers["verify"] == ["pytest"], takers
    assert takers["test"] == ["pytest"], takers
    for group in ("tree", "lint", "types", "harness", "gen", tasks.SERIAL_TEST_COMMAND):
        assert takers[group] == [], f"{group}: шаг без раздачи по воркерам ждать не должен"
    assert not tasks.takes_machine_lock(tasks.selective_command(["tests/domain", "-k", "door"]))
    for flags in (["-n", "4"], ["-n4"], ["--numprocesses=4"], ["--numprocesses", "auto"]):
        assert tasks.takes_machine_lock(tasks.selective_command([*flags, "tests"])), flags
    assert not tasks.takes_machine_lock(["pytest", "-n", "4"]), "шаг без предела — не прогон"


def test_the_lock_lives_in_the_machine_temp_dir_not_in_the_tree() -> None:
    import tempfile

    assert tasks.MACHINE_LOCK.parent == Path(tempfile.gettempdir())
    assert not tasks.MACHINE_LOCK.is_relative_to(ROOT)


# --- ожидание ------------------------------------------------------------------------


# --- мёртвый держатель ----------------------------------------------------------------


def test_record_of_a_dead_holder_is_taken_over(
    tmp_path: Path, lock: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dead = _dead_pid()
    tasks.holder_record_path(lock).write_text(
        json.dumps({"pid": dead, "tree": "C:/elsewhere", "started": "2026-11-05 03:00:00"}),
        encoding="utf-8",
    )
    stamp = tmp_path / "step"
    code, _ = tasks.run_step("pytest", _stamp_step(stamp), _step_env(tmp_path))
    out = capsys.readouterr().out
    assert code == 0, out
    assert stamp.with_suffix(".end").exists()
    taken = [line for line in out.splitlines() if tasks.LOCK_TAKEN_OVER_MARK in line]
    assert taken, out
    assert f"pid {dead}" in taken[0], taken
    assert tasks.LOCK_WAITING_MARK not in out, "мёртвого держателя не ждут"


# --- отпускание ---------------------------------------------------------------------


# --- вложенные прогоны ---------------------------------------------------------------


def test_nested_run_inside_a_holder_does_not_wait(
    tmp_path: Path, lock: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    held = tasks.MachineLock(lock)
    assert held.try_acquire()
    try:
        monkeypatch.setenv(tasks.OUTER_RUN_VAR, str(os.getpid()))
        code, _ = tasks.run_step("pytest", _stamp_step(tmp_path / "s"), _step_env(tmp_path))
    finally:
        held.release()
    out = capsys.readouterr().out
    assert code == 0, out
    assert tasks.LOCK_WAITING_MARK not in out, out
    assert tasks.NESTED_RUN_MARK in out, out


NESTED_WAIT_SECONDS = 2
"""Предел ожидания в копии раннера контрольного прогона: без признака вложенный
прогон ждёт блокировку теста и краснеет за секунды, а не за час."""

_DOMAIN = "def area(width: int, depth: int) -> int:\n    return width * depth\n"
_VALIDATION = "def positive(value: int) -> bool:\n    return value > 0\n"
_TESTS = (
    "from interior.domain import area\n"
    "from interior.validation import positive\n\n\n"
    "def test_area() -> None:\n    assert area(2, 3) == 6\n\n\n"
    "def test_positive() -> None:\n    assert positive(1)\n"
)


# --- воркеры --------------------------------------------------------------------------
