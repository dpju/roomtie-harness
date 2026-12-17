"""Места проверок вместо одной блокировки машины (H-167).

Блокировка H-050 держала один шаг pytest с раздачей по воркерам на машину: при
трёх тимлидах и тестировщике это поставило бы все PRD в очередь за одним полным
прогоном. Проект 3.0 (Р13) — места: полный `verify` — `verify_full_slots` мест,
короткий — `verify_short_slots` мест по `verify_short_workers` процессов pytest.
Замер H-166 показал, что проектные 1 полный на все ядра + 4 × 4 коротких — 33
воркера — в память машины не помещаются (Q-505), поэтому сверх мест есть общий
потолок воркеров на машину (`verify_worker_ceiling`): шаг идёт, когда свободно
место его вида и воркеры всех держателей с ним не выходят за потолок. Значения
`.harness/config.toml` — ответ владельца на Q-505 «Б»: полный `-n 9` и два
коротких места по 4, потолок 17.

Счётчик проверяется напрямую (`tasks.SlotClaim.try_acquire`), без настоящих
прогонов pytest: в одном процессе места — разные дескрипторы файлов, и ОС
различает их так же, как у разных процессов. Файлы мест — во временном каталоге
теста, не машинные: тест внутри `verify` не должен ждать сам себя.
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

tasks: Any = load_file(TASKS, "tasks_verify_slots")

PROJECT = tasks.SlotSettings(
    full_slots=1, full_workers=0, short_slots=4, short_workers=4, ceiling=33
)
"""Проект 3.0 как есть (вариант В Q-505): полный на все ядра, 4 места по 4."""
CEILING_17 = tasks.SlotSettings(
    full_slots=1, full_workers=9, short_slots=4, short_workers=4, ceiling=17
)
"""Вариант Б Q-505: потолок 17 воркеров — полный `-n 9` и два коротких по 4."""
CPUS = 17
"""Логических процессоров у подложной машины — как у машины замера H-166."""
PROCESS_ALLOWANCE_SECONDS = 60
"""Предел на подпроцесс держателя — только против зависания теста."""


@pytest.fixture
def lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path: Path = tmp_path / "machine" / tasks.MACHINE_LOCK.name
    path.parent.mkdir()
    monkeypatch.setattr(tasks, "MACHINE_LOCK", path)
    monkeypatch.setattr(tasks, "logical_cpus", lambda: CPUS)
    monkeypatch.setattr(tasks, "PYTEST_LOCK_POLL_SECONDS", 0.05)
    monkeypatch.delenv(tasks.OUTER_RUN_VAR, raising=False)
    return path


@pytest.fixture
def claims() -> Iterator[list[Any]]:
    """Взятые тестом места; не отпущенные тестом отпускаются после него."""
    taken: list[Any] = []
    yield taken
    for claim in taken:
        claim.release()


def _verify_cmd(*, full: bool) -> Any:
    level = tasks.full_level("тест") if full else tasks.harness_level(("tools/x.py",), "тест")
    return tasks.Limited(
        ["pytest", *tasks.PARALLEL, "tests"], seconds=60, saves_durations=full, level=level
    )


def _claim(lock: Path, settings: Any, *, full: bool, taken: list[Any]) -> Any:
    kind, units, _ = tasks.step_slot(_verify_cmd(full=full), settings)
    claim = tasks.SlotClaim(lock, kind, units, settings)
    if claim.try_acquire():
        taken.append(claim)
    return claim


# --- критерии приёмки ----------------------------------------------------------------


def test_four_shorts_go_and_the_fifth_waits(lock: Path, claims: list[Any]) -> None:
    for _ in range(4):
        _claim(lock, PROJECT, full=False, taken=claims)
    assert len(claims) == 4, "четыре коротких места — четыре прогона сразу"
    fifth = _claim(lock, PROJECT, full=False, taken=claims)
    assert fifth not in claims, "пятый короткий пошёл сверх мест"
    holders = fifth.holder_records()
    assert len(holders) == 4, holders
    assert {record["pid"] for record in holders} == {os.getpid()}
    assert {record["kind"] for record in holders} == {tasks.SHORT_SLOT}
    claims.pop().release()
    assert fifth.try_acquire(), "освободившееся место не досталось ждущему"
    claims.append(fifth)


def test_second_full_waits_while_shorts_go_beside_the_first(lock: Path, claims: list[Any]) -> None:
    _claim(lock, PROJECT, full=True, taken=claims)
    assert len(claims) == 1
    second = _claim(lock, PROJECT, full=True, taken=claims)
    assert second not in claims, "второй полный пошёл при одном месте"
    for _ in range(4):
        _claim(lock, PROJECT, full=False, taken=claims)
    assert len(claims) == 5, "короткие места не зависят от полного (проект: 17 + 4 × 4)"
    claims.pop(0).release()
    assert second.try_acquire(), "освободившееся полное место не досталось ждущему"
    claims.append(second)


HOLDER = """
import importlib.util, json, os, pathlib, sys, time
spec = importlib.util.spec_from_file_location("tasks_slot_holder", sys.argv[1])
tasks = importlib.util.module_from_spec(spec)
sys.modules["tasks_slot_holder"] = tasks
spec.loader.exec_module(tasks)
settings = tasks.SlotSettings(**json.loads(sys.argv[3]))
claim = tasks.SlotClaim(pathlib.Path(sys.argv[2]), tasks.SHORT_SLOT, 4, settings)
while not claim.try_acquire():
    time.sleep(0.05)
pathlib.Path(sys.argv[4]).write_text(str(os.getpid()), encoding="utf-8")
time.sleep(600)
"""
"""Подложный держатель короткого места: берёт его, сообщает свой pid и держит,
пока его не снимут, — без `release`, как упавший прогон или `taskkill`."""


def test_dead_holder_frees_its_place(
    tmp_path: Path, lock: Path, claims: list[Any], capsys: pytest.CaptureFixture[str]
) -> None:
    one = tasks.SlotSettings(
        full_slots=1, full_workers=0, short_slots=1, short_workers=4, ceiling=33
    )
    script = tmp_path / "holder.py"
    script.write_text(HOLDER, encoding="utf-8")
    pid_file = tmp_path / "holder.pid"
    proc = subprocess.Popen(
        [
            sys.executable,
            str(script),
            str(TASKS),
            str(lock),
            json.dumps(one._asdict()),
            str(pid_file),
        ]
    )
    try:
        deadline = time.monotonic() + PROCESS_ALLOWANCE_SECONDS
        while not pid_file.exists() or not pid_file.read_text(encoding="utf-8"):
            assert proc.poll() is None, "держатель вышел, не взяв место"
            assert time.monotonic() < deadline, "держатель не взял место"
            time.sleep(0.05)
        holder_pid = int(pid_file.read_text(encoding="utf-8"))
        waiting = _claim(lock, one, full=False, taken=claims)
        assert waiting not in claims, "место живого держателя занято"
        assert [record["pid"] for record in waiting.holder_records()] == [holder_pid]
    finally:
        tasks.kill_tree(proc.pid)
        proc.wait()
    claim = tasks.SlotClaim(lock, tasks.SHORT_SLOT, 4, one)
    assert tasks.wait_machine_lock("pytest", claim) == "", (
        "место мёртвого держателя не освободилось"
    )
    claims.append(claim)
    out = capsys.readouterr().out
    taken = [line for line in out.splitlines() if tasks.LOCK_TAKEN_OVER_MARK in line]
    assert taken and f"pid {holder_pid}" in taken[0], out


# --- потолок воркеров и одна полоса (Q-505) ------------------------------------------


def test_worker_ceiling_holds_back_a_short_beside_a_full(lock: Path, claims: list[Any]) -> None:
    _claim(lock, CEILING_17, full=True, taken=claims)
    _claim(lock, CEILING_17, full=False, taken=claims)
    _claim(lock, CEILING_17, full=False, taken=claims)
    assert len(claims) == 3, "9 + 4 + 4 = 17 — в потолке"
    third = _claim(lock, CEILING_17, full=False, taken=claims)
    assert third not in claims, "третий короткий вышел за потолок при свободном месте"


def test_step_runs_with_the_workers_of_its_place() -> None:
    _, units, cmd = tasks.step_slot(_verify_cmd(full=False), CEILING_17)
    assert cmd[cmd.index("-n") + 1] == "4" and units == 4
    _, units, cmd = tasks.step_slot(_verify_cmd(full=True), CEILING_17)
    assert cmd[cmd.index("-n") + 1] == "9" and units == 9
    assert cmd.level is not None and cmd.saves_durations, "свойства шага потеряны"
    _, units, cmd = tasks.step_slot(_verify_cmd(full=True), PROJECT)
    assert cmd[cmd.index("-n") + 1] == tasks.PYTEST_WORKERS, "все ядра — `-n auto`"
