"""Упавший воркер pytest и истёкший предел на тест называются в итоге `verify` (H-044).

Находка F-092, волна 2 M-UI, 31 октября 2026: под нагрузкой двух параллельных
`verify` воркеры xdist умирали («[gwN] node down: Not properly terminated»),
прогон кончался INTERNALERROR или зависанием до предела 30 мин, а итог был
«ПРОВАЛ: pytest, шлюзы не пропущены» — без воркера, без теста, без причины.
Предел на тест (H-037, `pytest-timeout`, метод `thread`) убивает воркер через
`os._exit`, его стеки уходят в терминал воркера — `os.devnull`.

Здесь закреплено: строки xdist о гибели воркера переносятся в итог шага
pytest («воркер gwN упал на <тест>»); истёкший предел на тест пишет запись в
каталог прогона (плагин `tools/pytest_timeout_trace.py`), и итог называет тест
и предел; плагин зарегистрирован в прогоне дерева.

H-045 (F-095, F-096, F-110): под `--dist loadgroup` гибель воркера вешала
контроллер до предела шага — флаги `verify` останавливают прогон на первой
гибели (`--max-worker-restart=0`), и живые тесты гибели идут с флагами шага
`verify` из `tasks.py`, а не со своими; тест умершего воркера называет запись
плагина, а не только текст xdist; разбор снимает цвет ANSI; насос держит
ограниченный хвост вывода; вложенный прогон pytest внутри шага не пишет в
записи шага.
"""

from __future__ import annotations

import re
import shlex
import sys
import time
import tomllib
from pathlib import Path
from typing import Any

import pytest
from tools_import import load_file, tool

from runner_copy import NESTED_WORKERS

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
PLUGIN = TOOLS / "pytest_timeout_trace.py"


def _load(name: str, path: Path) -> Any:
    return load_file(path, name)


tasks = _load("tasks_crashed_worker", ROOT / "tasks.py")
trace = tool("tools/pytest_timeout_trace.py")

TIME_LIMITS_GROUP = "time_limits"
"""Группа тестов пределов времени (H-043): тест предела на тест под xdist
держит подпроцессы, спящие дольше предела; живые тесты гибели воркера (H-045)
поднимают вложенный `-n auto` и меряют стеночное время — в группе они не делят
машину друг с другом."""


# --- вложенный прогон с флагами шага `verify` (H-045, F-095) ----------------------


def verify_run_flags() -> list[str]:
    """Флаги шага pytest `verify` из `tasks.py` — все, кроме артефактов прогона.

    Покрытие (`COVERAGE`) и JUnit-отчёт (`REPORT`) пишут файлы и проверяют порог
    дерева, а не форму прогона; всё остальное — раздача по воркерам, режим
    `loadgroup`, перезапуск воркеров, пределы — берётся как есть. Живой тест H-044
    гонял вложенный `-n 2` без `--dist`, то есть режим `load`, и зависание
    `loadgroup` не видел (F-095)."""
    steps = [cmd for title, cmd in tasks.GROUPS["verify"] if title == "pytest"]
    assert len(steps) == 1, "в verify ровно один шаг pytest"
    (step,) = steps
    flags = list(step[1:])
    for artefact in (*tasks.COVERAGE, *tasks.REPORT):
        flags.remove(artefact)
    return flags


def tree_addopts() -> list[str]:
    """`addopts` дерева (`-q -ra …`): вложенный прогон во временном каталоге
    конфига дерева не видит, а форма вывода `verify` — оттуда."""
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return shlex.split(config["tool"]["pytest"]["ini_options"]["addopts"])


# Число воркеров вложенного прогона `NESTED_WORKERS` (H-048, F-116) — общее с
# копиями раннера в подложных деревьях (H-049, F-117); основание — в
# `tests/runner_copy.py`.


def nested_pytest(*args: str) -> list[str]:
    """Вложенный pytest с плагином записей и флагами `verify`; поверх них —
    `-n NESTED_WORKERS`, затем `args`, которые тоже перекрывают флаги
    (`--timeout=2`, `--tb=no`): у pytest побеждает последнее значение. Плагин
    ищется по `PYTHONPATH` (каталог `tools/`)."""
    return [
        sys.executable,
        "-m",
        "pytest",
        *tree_addopts(),
        "-p",
        "no:cacheprovider",
        "-p",
        trace.PLUGIN_NAME,
        *verify_run_flags(),
        "-n",
        NESTED_WORKERS,
        *args,
    ]


# --- образец вывода xdist ----------------------------------------------------------

XDIST_OUTPUT = """\
created: 2/2 workers
2 workers [4 items]

.[gw0] node down: Not properly terminated
F
replacing crashed worker gw0
[gw1] node down: Not properly terminated
F
replacing crashed worker gw1
.                                                                        [100%]
================================== FAILURES ===================================
________________________________ test_crash.py ________________________________
[gw0] win32 -- Python 3.12.10 C:\\venv\\Scripts\\python.exe
worker 'gw0' crashed while running 'test_crash.py::test_crashes_worker'
________________________________ test_crash.py ________________________________
[gw1] win32 -- Python 3.12.10 C:\\venv\\Scripts\\python.exe
worker 'gw1' crashed while running 'test_crash.py::test_sleeps_past_timeout'
=========================== short test summary info ===========================
FAILED test_crash.py::test_crashes_worker - worker 'gw0' crashed while runnin...
FAILED test_crash.py::test_sleeps_past_timeout - worker 'gw1' crashed while r...
======================== 2 failed, 2 passed in 28.03s =========================
"""
"""Вывод pytest-xdist 3.8 при двух упавших воркерах — дословно, из прогона
31 октября 2026 (один тест вызывал `os._exit`, другой спал дольше предела)."""

NODE_DOWN_ONLY = "........[gw6] node down: Not properly terminated\nreplacing crashed worker gw6\n"
"""Воркер умер, а тест xdist не назвал (эпизод T-095: контроллер потом завис);
строка — вслед за точками прогресса, как в режиме `-q`."""

INTERNAL_ERROR_OUTPUT = (
    ".FINTERNALERROR> Traceback (most recent call last):\n"
    'INTERNALERROR>   File "dsession.py", line 163, in loop_once\n'
    "INTERNALERROR> KeyError: <WorkerController gw11>\n"
)
"""Первая строка трассировки — вслед за знаками прогресса, как в живом прогоне
`-q -n 2` (ревью H-044); остальные — с начала строки."""


def test_crashed_workers_are_named_with_their_tests() -> None:
    notes = tasks.crash_notes(XDIST_OUTPUT.splitlines())
    assert notes == [
        "воркер gw0 упал на test_crash.py::test_crashes_worker",
        "воркер gw1 упал на test_crash.py::test_sleeps_past_timeout",
    ]


def test_internal_error_is_named_by_its_last_line() -> None:
    assert tasks.crash_notes(INTERNAL_ERROR_OUTPUT.splitlines()) == [
        "прогон оборван INTERNALERROR (KeyError: <WorkerController gw11>)"
    ]


def test_clean_output_gives_no_notes() -> None:
    assert tasks.crash_notes(["....  [100%]", "5 passed in 1.00s"]) == []


@pytest.fixture
def runner_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "runner"
    (root / "src").mkdir(parents=True)
    monkeypatch.setattr(tasks, "ROOT", root)
    return root


def _final_line(out: str) -> str:
    finals = [line for line in out.splitlines() if line.startswith("ПРОВАЛ:")]
    assert finals, out
    return finals[-1]


def test_trace_variable_is_one_name_in_the_runner_and_the_plugin() -> None:
    assert tasks.TIMEOUT_TRACE_VAR == trace.TRACE_DIR_VAR


SLEEPY_TESTS = """
import time


def test_sleeps_past_the_limit():
    time.sleep(60)


def test_quick():
    assert True
"""


# --- текст падений тестов — не строки контроллера (ревью H-044) ----------------------

ECHOING_TESTS = f"""
INNER = {XDIST_OUTPUT + NODE_DOWN_ONLY + INTERNAL_ERROR_OUTPUT!r}


def test_asserts_with_the_inner_output_as_message():
    assert "предел 2 с на тест истёк" in "ПРОВАЛ: pytest", INNER


def test_prints_the_inner_output_and_fails():
    print(INNER)
    raise AssertionError("вложенный прогон")
"""
"""Тесты харнесса, проверяющие вложенный прогон xdist, падая, печатают его вывод —
сообщением утверждения (`assert …, out`: строки `E `, а в `--tb=native` — с начала
строки) и разделом `Captured stdout call`."""


# --- строка без сброса доходит до итога (ревью H-044) ---------------------------------

UNFLUSHED_LIMIT_SECONDS = 10
"""Предел шага, повисшего после строки без сброса. Ребёнку нужно лишь запустить
интерпретатор и записать строку — доли секунды и под нагрузкой волны (F-091);
не успел — проверка говорит об этом прямо (метка `written`), а не строкой о буфере."""

LAST_PROGRESS = "." + " " * 72 + "[100%]"
NODE_DOWN = "[gw6] node down: Not properly terminated"
UNFLUSHED_THEN_HANG = f"""
import pathlib, sys, time
sys.stdout.write({LAST_PROGRESS!r})
sys.stdout.flush()
sys.stdout.write({NODE_DOWN!r} + "\\n")
pathlib.Path(sys.argv[1]).write_text("1", encoding="utf-8")
time.sleep(120)
"""
"""Контроллер xdist эпизода T-095: последний отчёт о тесте pytest сбрасывает
(конец `pytest_runtest_logreport`), «node down» пишет `TerminalReporter.write_line`
вслед за ним на той же строке и без сброса, затем контроллер висит до предела
шага (ревью H-044)."""


# --- H-045: гибель воркера под флагами `verify` не вешает шаг (F-095) ------------------

NORMAL_TESTS = 40
"""«Десятки обычных» тестов критерия карточки: при `-n auto` у каждого воркера
по несколько исполненных тестов к моменту гибели."""

LATE_CRASH_TESTS = (
    "import os\n\n\n"
    + "".join(f"def test_{index:02d}():\n    pass\n\n\n" for index in range(NORMAL_TESTS))
    + "def test_z_crash():\n    os._exit(1)\n"
)
"""Воркер умирает на последнем тесте сбора — у воркера, где он идёт, уже есть
исполненные блоки работы. Под `--dist loadgroup` без запрета перезапуска это
воспроизводит F-095 детерминированно (3 из 3 прогонов, 1 ноября 2026):
`LoadScopeScheduling.remove_node` возвращает в очередь **все** блоки упавшего
воркера, и исполненные тоже; заменяющий воркер получает блок без единого
неисполненного теста, ни о чём не отчитывается, его не перепланируют и не
гасят — контроллер ждёт его до предела шага."""

CRASH_STEP_SECONDS = 60
"""Предел шага вложенного прогона с флагами `verify` — «с запасом» из критерия
карточки; тот же у всех живых тестов H-045 с вложенным прогоном. Замер
1 ноября 2026 в полном прогоне с флагами `verify` без чужих прогонов
(`--durations`, два прогона): самый долгий — 12,35 с
(`test_worker_crash_under_verify_flags_…[no]`; `[auto]` — 12,33 с, запись под
флагами `verify` — 9,23 с); ×3 = 37 с, вверх до минуты — 60 с. Правило ×3 —
бриф координатора H-044, на подтверждении владельца (F-094); отдельным
процессом те же тесты идут 2,4–2,6 с — под xdist вчетверо-впятеро дольше.
На коде до H-045 шаг стоит до этого предела (F-095).

Тот замер — на тихой машине; на занятой вложенный `-n auto` поднимал двадцать
воркеров дольше предела (F-116). С `-n NESTED_WORKERS` (H-048) замер
4 ноября 2026 в полном `python tasks.py verify` (`--durations` через
`PYTEST_ADDOPTS`, 20 логических ядер, внешний `-n auto`): `[auto]` — 4,63 с,
`[no]` — 4,20 с, запись под флагами `verify` — 4,49 с; отдельным процессом под
загрузкой всех ядер счётом — 6,4–15,9 с (6 прогонов). Предел не менялся. С
`-n 4` без `--max-worker-restart=0` шаг по-прежнему стоит до предела — 60,3–66,8 с,
4 из 4 (F-095 ловится)."""


@pytest.mark.xdist_group(TIME_LIMITS_GROUP)
@pytest.mark.parametrize("tb", ["auto"])
def test_worker_crash_under_verify_flags_ends_the_step_and_names_worker_and_test(
    runner_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tb: str
) -> None:
    # Вложенный прогон с флагами шага `verify` из `tasks.py`: один тест вызывает
    # `os._exit`, сорок обычных. Шаг кончается сам, задолго до предела, и итог
    # называет воркер и тест; с `--tb=no` xdist теста не печатает — называет его
    # запись плагина.
    (runner_root / "test_late.py").write_text(LATE_CRASH_TESTS, encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(TOOLS))
    cmd = tasks.Limited(nested_pytest(f"--tb={tb}", "test_late.py"), seconds=CRASH_STEP_SECONDS)
    started = time.monotonic()
    assert tasks.run([("pytest", cmd)]) == 1
    elapsed = time.monotonic() - started
    out = capsys.readouterr().out
    final = _final_line(out)
    assert "предел времени" not in final, f"шаг стоял до предела: {final}"
    assert elapsed < CRASH_STEP_SECONDS, f"{elapsed:.1f} с"
    assert re.search(r"воркер gw\d+ упал на test_late\.py::test_z_crash", final), final


# --- H-045: запись плагина называет тест умершего процесса (F-095, п. 2) ---------------


def test_record_names_are_one_in_the_runner_and_the_plugin() -> None:
    assert tasks.RUNNING_SUFFIX == trace.RUNNING_SUFFIX
    assert tasks.MAIN_PROCESS == trace.MAIN_PROCESS


PROBE_TESTS = """
import os, pathlib


def test_sees_its_own_record():
    records = pathlib.Path(os.environ["PROBE_RECORDS"])
    name = os.environ.get("PROBE_NAME") or os.environ["PYTEST_XDIST_WORKER"]
    record = records / (name + os.environ["PROBE_SUFFIX"])
    assert record.read_text(encoding="utf-8") == "test_probe.py::test_sees_its_own_record"
    assert os.environ["PROBE_VAR"] not in os.environ, "каталог записей наследуется вложенными"
"""
"""Тест вложенного прогона читает свою запись, пока идёт: в начале теста запись
есть и называет его; переменной каталога в окружении теста уже нет."""


# --- F-110: вложенный прогон внутри шага не пишет в записи шага ----------------------

OUTER_TESTS = '''
import subprocess, sys

INNER = """
import time


def test_inner_sleeps_past_its_limit():
    time.sleep(60)
"""


def test_runs_an_inner_pytest(tmp_path):
    (tmp_path / "test_inner.py").write_text(INNER, encoding="utf-8")
    inner = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "-p", "pytest_timeout_trace", "--timeout=1", "--timeout-method=thread",
         "test_inner.py"],
        cwd=tmp_path, capture_output=True, timeout=120,
    )
    assert inner.returncode != 0
'''
"""Тест харнесса, проверяющий вложенный прогон с плагином: вложенный тест
истекает по своему пределу. Окружение вложенного — копия окружения теста, как у
`subprocess.run` без `env`."""


# --- H-045: цвет ANSI не прячет упавший воркер (F-096, п. 1) ---------------------------

PLAIN_CRASH_OUTPUT = """\
bringing up nodes...
bringing up nodes...

....[gw0] node down: Not properly terminated
F                                                                        [100%]
================================== FAILURES ===================================
__________________________________ test_m.py __________________________________
[gw0] win32 -- Python 3.12.10 C:\\venv\\Scripts\\python.exe
worker 'gw0' crashed while running 'test_m.py::test_c_crash'
=========================== short test summary info ===========================
FAILED test_m.py::test_c_crash - worker 'gw0' crashed while running 'test_m.p...
1 failed, 4 passed in 0.59s
"""
"""Вывод `-q -ra -n 2 --dist loadgroup --max-worker-restart=0` без цвета, тест
с `os._exit(1)` — дословно, 1 ноября 2026 (путь интерпретатора заменён)."""

COLORED_CRASH_OUTPUT = (
    "bringing up nodes...\n"
    "bringing up nodes...\n"
    "\n"
    "\x1b[32m.\x1b[0m\x1b[32m.\x1b[0m\x1b[32m.\x1b[0m\x1b[32m.\x1b[0m"
    "[gw0] node down: Not properly terminated\n"
    "\x1b[31mF\x1b[0m\x1b[31m" + " " * 72 + "[100%]\x1b[0m\n"
    "================================== FAILURES ===================================\n"
    "\x1b[31m\x1b[1m__________________________________ test_m.py "
    "__________________________________\x1b[0m\n"
    "[gw0] win32 -- Python 3.12.10 C:\\venv\\Scripts\\python.exe\n"
    "worker 'gw0' crashed while running 'test_m.py::test_c_crash'\n"
    "\x1b[36m\x1b[1m=========================== short test summary info "
    "===========================\x1b[0m\n"
    "\x1b[31mFAILED\x1b[0m test_m.py::\x1b[1mtest_c_crash\x1b[0m - worker 'gw0' crashed "
    "while running 'test_m.py::test_c_crash'\n"
    "\x1b[31m\x1b[31m\x1b[1m1 failed\x1b[0m, \x1b[32m4 passed\x1b[0m\x1b[31m in 0.62s"
    "\x1b[0m\x1b[0m\n"
)
"""Тот же прогон с `PY_COLORS=1` — дословно (путь интерпретатора заменён).
`FORCE_COLOR=1` и `--color=yes` дают те же коды: их пишет один `TerminalWriter`."""

GREEN_DOT = "\x1b[32m.\x1b[0m"
COLORED_NODE_DOWN_ONLY = GREEN_DOT * 8 + "[gw6] node down: Not properly terminated\n"
COLORED_INTERNAL_ERROR = GREEN_DOT + "\x1b[31mF\x1b[0m" + INTERNAL_ERROR_OUTPUT.split("F", 1)[1]
"""Те же строки, что `NODE_DOWN_ONLY` и `INTERNAL_ERROR_OUTPUT`, со знаками
прогресса в цвете — как их пишет `-q` с `PY_COLORS=1`."""


# --- H-045: насос не держит весь вывод шага (F-096, п. 2) -----------------------------

NOISY_LIMIT_SECONDS = UNFLUSHED_LIMIT_SECONDS
"""Предел шага, печатающего до предела: ребёнку нужно лишь запуститься и
напечатать первые строки — основание то же, что у `UNFLUSHED_LIMIT_SECONDS`."""


@pytest.mark.xdist_group(TIME_LIMITS_GROUP)
def test_pump_keeps_a_bounded_tail_and_still_notes_every_node_down(tmp_path: Path) -> None:
    # F-096: насос хранил каждую строку — тест, печатающий в цикле, за 3 с занял
    # 2,4 ГБ памяти раннера. Теперь хранится хвост ограниченной длины, а разбор
    # идёт по ходу: «node down» в начале вывода заметку даёт, хотя в хвост не попал.
    burst = tasks.PUMP_TAIL_LINES * 2
    written = tmp_path / "written"
    script = tmp_path / "noisy.py"
    script.write_text(
        "import pathlib, sys, time\n"
        f"sys.stdout.write({LAST_PROGRESS + NODE_DOWN!r} + '\\n')\n"
        f"sys.stdout.write('шум\\n' * {burst})\n"
        "sys.stdout.write('[gw7] node down: Not properly terminated\\n')\n"
        "sys.stdout.flush()\n"
        "pathlib.Path(sys.argv[1]).write_text('1', encoding='utf-8')\n"
        "while True:\n"
        "    sys.stdout.write('шум\\n' * 1000)\n"
        "    sys.stdout.flush()\n"
        "    time.sleep(0.01)\n",
        encoding="utf-8",
    )
    code, expired, output = tasks.run_watched(
        [sys.executable, str(script), str(written)], NOISY_LIMIT_SECONDS, cwd=tmp_path
    )
    assert expired and code != 0
    assert written.exists(), f"ребёнок не начал печатать за {NOISY_LIMIT_SECONDS} с"
    assert output.seen > burst + 2, output.seen
    assert len(output.tail) <= tasks.PUMP_TAIL_LINES, len(output.tail)
    assert LAST_PROGRESS + NODE_DOWN not in output.tail, "первая строка вытеснена из хвоста"
    assert output.scan.notes() == [
        "воркер gw6 упал (Not properly terminated)",
        "воркер gw7 упал (Not properly terminated)",
    ]


# --- RUNBOOK объясняет каждую заметку шага pytest (H-045, п. 6) ---------------------

RUNBOOK_FORM = {"worker": "gwN", "test": "<тест>", "reason": "<причина>", "process": "воркер gwN"}
"""Как `docs/RUNBOOK.md` пишет подстановки заметок: «воркер gwN упал на <тест>»."""
