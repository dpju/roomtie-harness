"""Кроссплатформенный раннер проверок. Единственная точка входа для CI и агента.

    python tasks.py verify     # полный набор ворот качества (критерий готовности задачи)
    python tasks.py test
    python tasks.py test-seq   # тот же полный прогон, но в один процесс
    python tasks.py test tests/domain -k door_swing   # выборочно, без порога покрытия
    python tasks.py lint
    python tasks.py types
    python tasks.py tree       # пакет interior разрешается в src/ этого дерева
    python tasks.py gen        # перегенерировать STATUS.md и schemas/
    python tasks.py state      # состояние дерева из git и доски (H-021)
    python tasks.py worktrees  # какие worktree уже слиты; --apply убирает (H-065)
    python tasks.py bench tests/application/test_x_live.py  # живой замер (H-080)
    python tasks.py check-card tasks/H-156-card-check-level.md  # проверка карточки (H-156)

Правило харнесса: задача считается выполненной только после зелёного `verify`.
См. docs/AGENT_PROTOCOL.md.

Проверяется код того дерева, из которого запущен раннер (H-006). Editable-
установка пакета привязана к одному каталогу, поэтому из git worktree
`import interior` без подстановки пути уходил в основное дерево, и зелёный
`verify` в worktree говорил о чужом коде. Каждый шаг получает `PYTHONPATH`
с `<ROOT>/src` впереди, а первым шагом идёт контроль: куда на самом деле
разрешился пакет.

Выборочный прогон — тоже через раннер (H-008): аргументы после `test` уходят
в pytest тем же подпроцессом с тем же окружением. Голый `pytest tests/domain`
из worktree подстановки не получает и проверяет код основного дерева.

Реальные данные (H-028): `INTERIOR_DATA_DIR` берётся из окружения, а если его
там нет — из `.env` (своего дерева, у worktree — ещё и основного). Из файла
читается только этот ключ. Когда тесты на реальных данных пропущены из-за
отсутствия каталога целиком, итоговая строка `verify` называет их число и
причину — прогон без данных законен (CI), но не должен выглядеть полным.

Данные покрытия (H-029): у каждого прогона свой `COVERAGE_FILE` во временном
каталоге машины, а не `.coverage` в корне дерева. `pytest-cov` стирает файлы
данных в начале прогона и складывает все найденные в конце; два прогона в
одном дереве стирали и забирали файлы воркеров друг друга, и покрытие падало до
84 % без единого упавшего теста (F-081). Каталог прогона убирается после него.

Пределы времени (H-037): на тест — `pytest-timeout` (`TEST_TIMEOUT_SECONDS`),
на прогон pytest целиком — `PYTEST_RUN_TIMEOUT_SECONDS`; по истечении дерево
процессов шага завершается (`kill_tree`), шаг красный с текстом предела.
Зависший прогон 31 октября 2026 стоял девять часов, и снять его мог только
человек: агенту завершать процессы запрещено классификатором разрешений, а
цикл без присутствия ждал бы вечно. Здесь — единственное место, где зависание
снимается само, независимо от разрешений. `run_limited`/`kill_tree` используют
и `tools/integrate_wave.py`, и `tools/run_waves.py`.

Упавший воркер назван (H-044): вывод шага pytest идёт в консоль через канал
раннера, и строки xdist о гибели воркера и INTERNALERROR переносятся в итог
шага («воркер gwN упал на <тест>»); истёкший предел на тест оставляет запись в
каталоге прогона (плагин `tools/pytest_timeout_trace.py`), итог называет тест и
предел, стеки печатаются после шага. Под нагрузкой двух `verify` 31 октября 2026
итог был «ПРОВАЛ: pytest, шлюзы не пропущены» без воркера, теста и причины
(F-092).

Гибель воркера не вешает шаг (H-045): под `--dist loadgroup` контроллер xdist
после замены упавшего воркера мог ждать до предела шага (F-095), поэтому
`verify` не заменяет воркеры (`WORKER_RESTARTS`) и прогон кончается на первой
гибели. Тест, на котором процесс умер, называет запись плагина — она есть и
тогда, когда xdist теста не печатает; разбор вывода снимает цвет ANSI, а насос
держит ограниченный хвост вывода, не весь (F-096).

Один параллельный прогон pytest на машине (H-050): шаг pytest с раздачей по
воркерам берёт блокировку ОС на файле во временном каталоге машины
(`MACHINE_LOCK`); второй такой шаг — из любого дерева — ждёт, называя держателя,
и стартует после него. Ожидание в предел прогона не входит, у него свой
(`PYTEST_LOCK_WAIT_SECONDS`); мёртвого держателя ОС освобождает сама, запись о
нём перехватывается строкой. Вложенные прогоны тестов харнесса блокировку не
ждут (`OUTER_RUN_VAR`). 4 ноября 2026 полный прогон рядом с чужим `verify`
шёл 11 мин 29 с вместо 4–5 мин — два `-n auto` делили двадцать логических
ядер на сорок воркеров. Число воркеров по физическим ядрам замер не оправдал
(`PYTEST_WORKERS`).

Места проверок вместо одной блокировки (H-167, проект 3.0, Р13): полный шаг
занимает полное место, неполный — короткое (`step_slot`, `SlotClaim`); шаг ждёт,
пока свободно место его вида и воркеры держателей с ним не выходят за потолок
машины. Числа — `[harness3]` настроек (`slot_settings`): по ответу владельца на
Q-505 «Б» (замер H-166: проектные 33 воркера не помещаются в память) — полный
`-n 9` и два коротких места по 4, потолок 17.

Живой платный замер — своя команда `bench` (H-080): без внешнего предела шага и
предела на тест, с блокировкой машины. Повтор T-170 29 ноября 2026 шёл
выборочным прогоном, и предел шага (30 мин) оборвал замер без итога (F-181);
`test` с заказанным замером (`INTERIOR_…_BENCH=1`) отказывает и называет команду.
"""

from __future__ import annotations

import codecs
import contextlib
import importlib
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
from pathlib import Path
from typing import IO, Any, NamedTuple

ROOT = Path(__file__).parent
SRC = ROOT / "src"

Step = tuple[str, list[str] | Callable[[], int]]


DATA_DIR_VAR = "INTERIOR_DATA_DIR"
ENV_FILE = ".env"
"""Откуда берётся каталог реальных данных, если его нет в окружении (H-028).
Переменная записана в `.env`, но ни раннер, ни conftest файл не читали: в
среде Windows её экспортировали в терминал руками, и у владельца `verify`
шёл без данных с тем же итогом, что и полный."""


def read_env_value(path: Path, name: str) -> str | None:
    """Значение одного ключа из файла `KEY=VALUE`; остальные ключи не читаются.

    Файл целиком не загружается намеренно: рядом лежат `ANTHROPIC_API_KEY` и
    адреса внешних сервисов, которые превратили бы синтетический тест в
    обращение к живому API. Комментарии и пустые строки пропускаются, кавычки
    вокруг значения снимаются; пустое значение — всё равно что ключа нет.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep or key.strip() != name:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        return value or None
    return None


def main_tree_of(root: Path) -> Path | None:
    """Основное дерево, если `root` — git worktree; иначе `None`.

    У worktree `.git` — не каталог, а файл `gitdir: <main>/.git/worktrees/<имя>`.
    Читается он, а не `git rev-parse --git-common-dir`: формат документирован,
    а подпроцесс git в каждом `build_env` не нужен.
    """
    dotgit = root / ".git"
    if not dotgit.is_file():
        return None
    try:
        text = dotgit.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    prefix = "gitdir:"
    if not text.startswith(prefix):
        return None
    gitdir = Path(text[len(prefix) :].strip())
    if not gitdir.is_absolute():
        gitdir = (root / gitdir).resolve()
    if gitdir.parent.name != "worktrees":
        return None
    return gitdir.parent.parent.parent


def env_files(root: Path) -> list[Path]:
    """Где искать `.env`: своё дерево, затем основное — worktree своего не имеет
    (`.env` не в индексе), и без отката `verify` в нём шёл бы без данных."""
    files = [root / ENV_FILE]
    main = main_tree_of(root)
    if main is not None:
        files.append(main / ENV_FILE)
    return files


def data_dir_from_files(root: Path) -> tuple[str, Path] | None:
    """`INTERIOR_DATA_DIR` из первого `.env`, где он задан, и сам файл."""
    for path in env_files(root):
        value = read_env_value(path, DATA_DIR_VAR)
        if value:
            return value, path
    return None


COVERAGE_FILE_VAR = "COVERAGE_FILE"
"""Переменная `coverage.py` с путём файла данных (H-029). Главнее
`[tool.coverage.run] data_file`; читают её и контроллер `pytest-cov`, и воркеры
`xdist` — они наследуют окружение контроллера. Конфиг для уникального пути не
годится: путь обязан меняться на каждый прогон."""

RUN_DIR_PREFIX = "interior-run-"
"""Имя каталога артефактов прогона во временной папке машины."""

TIMEOUT_TRACE_VAR = "INTERIOR_TIMEOUT_TRACE_DIR"
"""Каталог записей плагина `tools/pytest_timeout_trace.py` внутри каталога
прогона: об истечении предела на тест (H-044, F-092) и о тесте, который идёт в
процессе (H-045). Пишет их процесс, исполняющий тесты, — под xdist это воркер,
чей вывод контроллер не показывает; шаг pytest читает их после прогона. Имя то
же, что `TRACE_DIR_VAR` плагина (сверяет тест). Процесс pytest, получивший
переменную, снимает её со своего окружения (F-110): вложенные прогоны тестов
шага её не наследуют."""
TIMEOUT_TRACE_DIR = "timeouts"
RUNNING_SUFFIX = ".running"
"""Запись о тесте, идущем в процессе: `<процесс><суффикс>`, внутри — nodeid
теста, между тестами пусто, после прогона файла нет (H-045). Осталась
непустой — процесс не дошёл до конца теста. Тот же, что у плагина."""
MAIN_PROCESS = "main"
"""Имя процесса без xdist — тот же процесс исполняет тесты. Тот же, что у плагина."""


def new_run_dir() -> Path:
    """Путь каталога одного прогона — уникальный, вне рабочего дерева, **не созданный**.

    Создавать нечего: `coverage.py` сам заводит каталог под файл данных, когда
    пишет его. Поэтому `check_own_tree` и выборочный прогон, которые строят
    окружение сами и покрытия не пишут, пустых каталогов после себя не оставляют.
    Убирает каталог `run` — после всех шагов, в том числе при провале.
    """
    return Path(tempfile.gettempdir()) / f"{RUN_DIR_PREFIX}{uuid.uuid4().hex}"


def build_env(
    base: Mapping[str, str] | None = None, *, root: Path | None = None, run_dir: Path | None = None
) -> dict[str, str]:
    """Окружение подпроцессов: UTF-8, `src/` этого дерева впереди `PYTHONPATH`,
    `INTERIOR_DATA_DIR` из `.env`, если в окружении его нет, и свой
    `COVERAGE_FILE` в каталоге прогона.

    `PYTHONPATH` попадает в `sys.path` раньше site-packages, где лежит `.pth`
    editable-установки, — так worktree проверяет собственный код независимо от
    того, в какой каталог установлен пакет. Уже заданный `PYTHONPATH` не
    теряется, а идёт следом.

    Переменная окружения главнее файла, в том числе заданная пустой: это
    единственный способ намеренно прогнать `verify` без данных на машине, где
    `.env` их называет.

    `COVERAGE_FILE`, напротив, из окружения **не** наследуется: внешнее значение
    — это каталог другого прогона (внешнего, когда `tasks.py` запущен из теста),
    и вложенный прогон стёр бы его данные ровно так, как соседняя сессия. Без
    `run_dir` путь выдаётся новый на каждый вызов. Так же — каталог записей об
    истечении предела на тест (`TIMEOUT_TRACE_VAR`, H-044).
    """
    env = dict(os.environ if base is None else base)
    prior = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(SRC) if not prior else str(SRC) + os.pathsep + prior
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    if DATA_DIR_VAR not in env:
        found = data_dir_from_files(ROOT if root is None else root)
        if found is not None:
            env[DATA_DIR_VAR] = found[0]
    run = new_run_dir() if run_dir is None else run_dir
    env[COVERAGE_FILE_VAR] = str(run / ".coverage")
    env[TIMEOUT_TRACE_VAR] = str(run / TIMEOUT_TRACE_DIR)
    return env


def data_dir_note(base: Mapping[str, str], *, root: Path | None = None) -> str:
    """Одна строка в начале прогона: откуда взят каталог данных или почему его нет."""
    if DATA_DIR_VAR in base:
        value = base[DATA_DIR_VAR].strip()
        if value:
            return f"{DATA_DIR_VAR} из окружения: {value}"
        return f"{DATA_DIR_VAR} задан пустым: прогон намеренно без реальных данных"
    found = data_dir_from_files(ROOT if root is None else root)
    if found is not None:
        value, path = found
        return f"{DATA_DIR_VAR} из {path}: {value}"
    return (
        f"{DATA_DIR_VAR} не задан ни в окружении, ни в {ENV_FILE}: "
        "тесты на реальных данных будут пропущены"
    )


RESOLVE_SNIPPET = "import interior, sys; sys.stdout.write(interior.__file__)"


def check_own_tree(env: Mapping[str, str] | None = None) -> int:
    """Контроль: `interior` в окружении шагов разрешается внутрь `<ROOT>/src`.

    Подстановка `PYTHONPATH` может не сработать (другой интерпретатор, чужая
    переменная, пакета в дереве нет) — тогда шаг падает первым и называет оба
    пути: где ожидали и где нашли. Тихий зелёный `verify` по чужому коду —
    ровно то, против чего написано правило Н8.
    """
    expected = SRC.resolve()
    result = subprocess.run(
        [sys.executable, "-c", RESOLVE_SNIPPET],
        cwd=ROOT,
        env=build_env() if env is None else env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0 or not result.stdout.strip():
        print(f"пакет interior не импортируется; ожидался в {expected}")
        print(result.stderr.strip())
        return 1
    found = Path(result.stdout.strip()).resolve()
    if not found.is_relative_to(expected):
        print("пакет interior разрешается в чужое дерево:")
        print(f"  ожидалось внутри  {expected}")
        print(f"  найдено           {found}")
        print(
            "Причина — editable-установка, привязанная к другому каталогу. "
            "См. docs/RUNBOOK.md, «Если verify падает»."
        )
        return 1
    print(f"код дерева: {found}")
    for note in tool_origin_notes(ROOT, os.environ if env is None else env):
        say(note)
    return 0


TOOLS_FROM_PATH = ("pytest", "ruff", "mypy")
"""Инструменты шагов, которые раннер берёт голым именем из PATH. Код дерева
подставляется через `PYTHONPATH`, а интерпретатор и плагины — чьи окажутся в
PATH: в worktree при PATH на `.venv` основного дерева тесты идут его python'ом
и его зависимостями, и новая зависимость ветки (`pytest-timeout`, H-037) там
отсутствует (F-087). Пока это строка-предупреждение, не отказ: как разрешать
инструменты (`sys.executable -m …`) — решение владельца."""
FOREIGN_TOOL = "предупреждение: {tool} берётся из {found}, а не из {venv} этого дерева"


def tool_origin_notes(root: Path, env: Mapping[str, str]) -> list[str]:
    """Строки об инструментах шагов, найденных вне `.venv` этого дерева (F-087);
    без `.venv` в корне сравнивать не с чем — молчание."""
    venv = root / ".venv"
    if not venv.is_dir():
        return []
    notes: list[str] = []
    for tool in TOOLS_FROM_PATH:
        found = shutil.which(tool, path=env.get("PATH"))
        if found is None:
            notes.append(f"предупреждение: {tool} не найден в PATH")
        elif not Path(found).resolve().is_relative_to(venv.resolve()):
            notes.append(
                FOREIGN_TOOL.format(tool=tool, found=found, venv=venv)
                + " — зависимости ветки в нём могут отсутствовать (F-087)"
            )
    return notes


OWN_TREE: list[Step] = [("код своего дерева", check_own_tree)]
LINT: list[Step] = [
    ("ruff format --check", ["ruff", "format", "--check", "."]),
    ("ruff lint", ["ruff", "check", "."]),
]
CI_PLATFORM = "linux"
"""Платформа CI (`.github/workflows/ci.yml`, `ubuntu-latest`) — значение
`sys.platform` и аргумент `mypy --platform`."""

CI_PLATFORM_CACHE = ".mypy_cache/platform-linux"
"""Каталог кэша mypy за платформу CI (H-061). Кэш mypy привязан к целевой
платформе: с общим каталогом проходы сбрасывали бы его друг другу, и оба шли бы
холодными на каждом `verify` (замер карточки на машине владельца: ~70 с против
~2 с). Путь относительный — у каждого worktree свой, параллельные исполнители в
один кэш не пишут. Внутри `.mypy_cache/`, а не рядом: каталог уже в
`.gitignore`, и гигиена репозитория (`tools/check_secrets.py`, `SKIP_DIRS`)
не принимает SQLite-файлы кэша `cache.N.db` за базы данных (F-023); основной
проход пишет в `.mypy_cache/<версия python>/` и подкаталог не трогает, а сброс
кэша одним каталогом сбрасывает оба."""


def types_steps(platform: str = sys.platform) -> list[Step]:
    """Шаги mypy (H-061, F-148): проход за платформу машины и, если она не
    Linux, — за платформу CI отдельным шагом. Развилка по `sys.platform`
    (ранний `return`, `os.killpg`, `signal.SIGKILL`) типизируется на каждой
    платформе по-своему, и `verify` у владельца был зелёным при красном CI.
    Шаг за CI назван платформой: его провал в итоговой строке не сливается с
    основным проходом."""
    steps: list[Step] = [("mypy", ["mypy"])]
    if platform != CI_PLATFORM:
        cmd = ["mypy", "--platform", CI_PLATFORM, "--cache-dir", CI_PLATFORM_CACHE]
        steps.append((f"mypy за платформу {CI_PLATFORM}", cmd))
    return steps


TYPES: list[Step] = types_steps()
CORE_COVERAGE_FLOOR = "90"
"""Порог покрытия домена и валидации. Не цель, а защита от тихой просадки:
новый код в ядре без теста роняет сборку. Поднимается вместе с ростом
фактического покрытия, но никогда не опускается без записи в FINDINGS.md."""

COVERAGE: list[str] = [
    "--cov=interior.domain",
    "--cov=interior.validation",
    f"--cov-fail-under={CORE_COVERAGE_FLOOR}",
]
"""Флаги покрытия. Одни и те же у параллельного и последовательного прогона:
`pytest-cov` складывает файлы `.coverage.*` воркеров сам, так что порог
применяется к сумме, а не к доле одного процесса. Где лежат эти файлы, решает
`COVERAGE_FILE` из `build_env` — у каждого прогона свой каталог (H-029)."""


PYTEST_WORKERS = "auto"
"""Сколько процессов раздают тесты (H-020). `auto` — по числу ядер машины:
солвер намеренно однопоточный, и на двадцатиядерной машине один занятый поток
означал девятнадцать простаивающих. У xdist без `psutil` `auto` — логические
ядра (`os.cpu_count()`).

Число физических ядер вместо `auto` проверено замером H-050 (5 ноября 2026;
AMD Ryzen AI 9 H 365, 10 ядер / 20 потоков; полный `verify` в worktree без
чужих прогонов, `-n 10` и `-n auto` поочерёдно, по четыре прогона, pytest в
секундах): `-n 10` — 292, 369, 235, 244; `-n auto` — 327, 226, 224, 230. В трёх
парах из четырёх быстрее `auto`, в двух последних, самых ровных, — на 11 и 14 с
(около 5 %); выигрыша нет, по постановке H-050 остаётся `auto`. Делить ядра с
чужим прогоном с H-050 не приходится — блокировка машины (`MACHINE_LOCK`), — и
одному прогону двадцать воркеров не мешают. Значение — на подтверждение
владельца при слиянии."""

WORKER_RESTARTS = "0"
"""Сколько упавших воркеров xdist заменять новыми (H-045, F-095): ни одного —
первая гибель останавливает раздачу, живые воркеры доделывают розданное, и шаг
кончается красным за секунды. Значение — на подтверждение владельца.

Почему не замена: под `--dist loadgroup` (`LoadScopeScheduling.remove_node`)
xdist 3.8.0 возвращает в очередь **все** блоки работы упавшего воркера, и уже
исполненные тоже. Заменяющий воркер может получить блок без единого
неисполненного теста: он ни о чём не отчитывается, его не перепланируют и не
гасят, а контроллер ждёт его до предела шага (30 мин) — так повисли эпизод T-095
и прогоны проверки H-044 (F-095). Блок с упавшим тестом тоже идёт в очередь
заново: заменяющие воркеры падали на нём один за другим, до сорока раз при
`-n auto` (по умолчанию xdist заменяет до четырёх воркеров на каждый). В
выпусках новее 3.8.0 исправления нет — 3.8.0 последний на 1 ноября 2026.

Цена: тесты, ещё не розданные воркерам, в этом прогоне не исполняются, а тест,
убивший воркер, может успеть уйти живому воркеру до остановки и убить и его —
не больше одного раза: после остановки блоки не раздаются. Прогон всё равно
красный, повторный — после починки названного теста."""

PARALLEL: list[str] = [
    "-n",
    PYTEST_WORKERS,
    "--dist",
    "loadgroup",
    "--no-loadscope-reorder",
    f"--max-worker-restart={WORKER_RESTARTS}",
]
"""`loadgroup` раздаёт тесты по одному, но уважает маркер `xdist_group`: модули
с общим изменяемым состоянием вне `tmp_path` (подпроцессы, читающие рабочее
дерево и живую доску) остаются в одном процессе. Перечень таких модулей ведут
сами тесты, сверяет `tests/harness/test_parallel_run.py`. Упавший воркер не
заменяется (`WORKER_RESTARTS`).

`--no-loadscope-reorder` (H-053): блоки работы раздаются в порядке сбора, а
сбор — по убыванию длительностей прошлого полного прогона
(`tools/pytest_slowest_first.py`). По умолчанию xdist 3.8.0
(`LoadScopeScheduling.schedule`) сам переставляет блоки по числу тестов в них —
группы первыми, одиночные тесты в порядке сбора, — и одиночный тест на
200–260 с, собранный последним, начинался последним."""

TEST_TIMEOUT_SECONDS = 300
"""Предел времени на один тест (H-037, `pytest-timeout`; решение владельца
31 октября 2026). Самый долгий тест дерева — два разбора `plan-01` без кеша,
около минуты (`test_plan01_ids_are_the_same_in_two_parses`); 300 секунд —
пятикратный запас. Тест, не уложившийся, падает с именем и стеком — это и
есть виновник, которого в эпизоде зависания 31 октября 2026 не нашли.
Менять — одной строкой здесь и в тесте `tests/harness/test_time_limits.py`."""

TIMEOUT: list[str] = [f"--timeout={TEST_TIMEOUT_SECONDS}", "--timeout-method=thread"]
"""Метод `thread`: на Windows `signal` недоступен. Под xdist по истечении
воркер печатает стеки всех потоков и выходит, контроллер называет упавший
тест, и прогон останавливается (`WORKER_RESTARTS`); в выборочном прогоне флаги
пользователя идут после и перекрывают эти."""

PYTEST_RUN_TIMEOUT_SECONDS = 30 * 60
"""Предел на прогон pytest целиком (H-037; решение владельца 31 октября 2026).
Полный прогон — 4–5 минут, предел — шестикратный запас. Закрывает случай,
который предел на тест не видит: 31 октября 2026 `verify` простоял девять
часов — зависли не тесты, а контроллер xdist, ждавший уже вышедших воркеров.
По истечении дерево процессов шага завершается целиком (воркеры xdist —
внуки шага; `Popen.kill()` на Windows потомков не трогает), шаг красный с
текстом `TIME_LIMIT_EXPIRED`, итоговая строка называет шаг."""

TIME_LIMIT_EXPIRED = "предел времени {limit} истёк — прогон завис"


def limit_text(seconds: float) -> str:
    """`30 мин`, `6 ч`, `2 с` — как в решении владельца, не в секундах."""
    if seconds >= 3600 and seconds % 3600 == 0:
        return f"{int(seconds // 3600)} ч"
    if seconds >= 60 and seconds % 60 == 0:
        return f"{int(seconds // 60)} мин"
    return f"{seconds:g} с"


class Limited(list[str]):
    """Команда шага с пределом времени: список аргументов, как у остальных
    шагов (тесты читают `cmd[0]`, `"-n" in cmd`), плюс предел в секундах.

    `saves_durations` — шаг pytest полного прогона: после него длительности
    тестов из `TEST_REPORT` переносятся в файл, по которому следующий прогон
    раздаёт долгие тесты первыми (H-053, `save_test_durations`).

    `level` — уровень `verify` шага pytest (H-054, H-206): после шага раннер
    берёт из вывода число снятых тестов Blender (`StepOutput.blender_off`).

    `machine_lock` — шаг берёт блокировку машины (H-050) и без раздачи по
    воркерам: прогон тестов Blender одним процессом занимает машину надолго
    (H-068, `blender_command`).

    `seconds=None` — внешнего предела у шага нет: так идёт только живой замер
    (H-080, `bench_command`), предел шага тестов рассчитан на зависания, а не на
    платный прогон в час."""

    def __init__(
        self,
        cmd: Iterable[str],
        *,
        seconds: float | None,
        saves_durations: bool = False,
        level: Level | None = None,
        machine_lock: bool = False,
    ) -> None:
        super().__init__(cmd)
        self.seconds = seconds
        self.saves_durations = saves_durations
        self.level = level
        self.machine_lock = machine_lock


def popen_tree(cmd: list[str], **kwargs: Any) -> subprocess.Popen[Any]:
    """Запуск, после которого дерево процессов можно завершить целиком: на
    POSIX — своя группа процессов, на Windows группу строит `taskkill /T`."""
    if os.name != "nt":
        kwargs.setdefault("start_new_session", True)
    return subprocess.Popen(cmd, **kwargs)


def kill_tree(pid: int) -> None:
    """Завершить процесс и всех его потомков: xdist-воркеры — внуки шага."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, check=False)
        return
    # Через getattr: mypy на Windows не знает `os.killpg`/`os.getpgid`, а ветка
    # по `sys.platform` была бы для него недостижимой (`warn_unreachable`).
    killpg = getattr(os, "killpg", None)
    getpgid = getattr(os, "getpgid", None)
    if killpg is None or getpgid is None:
        return
    with contextlib.suppress(ProcessLookupError):
        killpg(getpgid(pid), getattr(signal, "SIGKILL", signal.SIGTERM))


# --- ожидание очереди pytest не засчитывается во внешние пределы (H-067) ---------------

QUEUE_WAIT_VAR = "INTERIOR_QUEUE_WAIT_DIRS"
"""Каталоги учёта очереди всех пределов, под которыми идёт процесс (H-067;
решение владельца 29 ноября 2026: ожидание в очереди в предел не засчитывается).
Список через `os.pathsep`: `run_limited` дописывает свой каталог к
унаследованным, а не заменяет их — цепочки `run_waves` → сессия агента →
`verify` и `integrate_wave` → `verify` учитываются обе, и вложенный предел
отодвигается вместе с внешним.

Окружение, а не дерево процессов: перечислять потомков на Windows дорого, а
переменная, выставленная до запуска `claude -p`, доходит до Bash его
субагентов — проверено 29 ноября 2026 прогоном `claude -p` с субагентом
(`printenv` в обоих вернул метку)."""

QUEUE_WAIT_PREFIX = "interior-queue-wait-"
"""Каталог учёта предела — во временном каталоге машины, удаляется по выходе
`run_limited`."""

QUEUE_WAIT_POLL_SECONDS = 1.0
"""Как часто предел перечитывает свой каталог учёта: ожидание отмечается раз в
опрос блокировки (`PYTEST_LOCK_POLL_SECONDS`, секунда), чаще читать незачем.
Без ожиданий срок не сдвигается, и предел истекает точно в срок: опрос не
длиннее остатка (`_wait_limited`)."""

QUEUE_STALE_SECONDS = 30.0
"""Отметка ожидающего (файл учёта предела, метка в очереди) старше этого —
ожидающего нет, даже если его pid жив: Windows быстро отдаёт номер вышедшего
процесса другому, и метка убитого ожидающего с чужим живым pid держала бы
очередь, а его отметка — отодвигала чужой срок, пока жив тот, чужой. Живой
ожидающий обновляет отметки раз в опрос (`PYTEST_LOCK_POLL_SECONDS`, секунда);
тридцать — запас на машину под полной нагрузкой."""

QUEUE_WAIT_MARK = "ожидание очереди pytest"
QUEUE_WAIT_NOT_COUNTED = (
    "шёл {ran}, из них {queued} — " + QUEUE_WAIT_MARK + ", в предел не засчитано"
)
"""Хвост строки истёкшего предела (H-067): без него «45 мин истекли» после часа
в очереди выглядит ошибкой."""


def duration_text(seconds: float) -> str:
    """`1 ч 5 мин 2 с`, `40 мин`, `0 с` — округлено до секунды."""
    total = round(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    parts = [f"{hours} ч"] if hours else []
    if minutes:
        parts.append(f"{minutes} мин")
    if secs or not parts:
        parts.append(f"{secs} с")
    return " ".join(parts)


def queue_wait_note(ran: float, queued: float) -> str:
    """Сколько процесс шёл и сколько из этого ждал очередь — для строки истёкшего
    предела."""
    return QUEUE_WAIT_NOT_COUNTED.format(ran=duration_text(ran), queued=duration_text(queued))


def queue_wait_dirs(env: Mapping[str, str] | None = None) -> list[Path]:
    """Каталоги учёта из `QUEUE_WAIT_VAR` окружения (по умолчанию — процесса)."""
    value = (os.environ if env is None else env).get(QUEUE_WAIT_VAR, "")
    return [Path(part) for part in value.split(os.pathsep) if part]


class QueueWaitMark:
    """Отметка ожидающего в каталогах учёта всех пределов над ним (H-067).

    Каждый ожидающий пишет свой файл `<время>-<pid>.json` в каждый каталог: в
    одной сессии разом ждут несколько `verify`, и общий файл они бы
    переписывали друг другу. В записи — pid, начало ожидания и последняя
    отметка (`until`, стеночное время: процессы разные, монотонные часы у них
    несравнимы); по концу — `done`. Ожидающий, умерший без конца, читается
    по последней отметке (`queue_wait_seconds`): его ожидание не отодвигает
    чужой срок вечно."""

    def __init__(self, dirs: list[Path]) -> None:
        self.dirs = dirs
        self.start = time.time()
        self.name = f"{time.time_ns()}-{os.getpid()}.json"

    def _write(self, done: bool) -> None:
        text = json.dumps(
            {"pid": os.getpid(), "start": self.start, "until": time.time(), "done": done}
        )
        for directory in self.dirs:
            # Каталога нет — его предел уже вышел (`run_limited` удаляет каталог
            # по выходе): отодвигать нечего, пропуск — не потеря.
            if not directory.is_dir():
                continue
            target = directory / self.name
            temp = target.with_suffix(".tmp")
            try:
                temp.write_text(text, encoding="utf-8")
                temp.replace(target)
            except (FileNotFoundError, PermissionError):
                # Каталог удалён между проверкой и записью — предел вышел; либо
                # Windows: файл в эту секунду открыт читающим пределом. Отметка
                # повторится через секунду; прежняя запись цела и читается.
                temp.unlink(missing_ok=True)

    def beat(self) -> None:
        """Ожидание идёт: последняя отметка — сейчас."""
        self._write(done=False)

    def finish(self) -> None:
        """Ожидание кончилось (взята блокировка, истёк предел ожидания, ошибка)."""
        self._write(done=True)


def queue_wait_seconds(directory: Path, *, since: float, now: float | None = None) -> float:
    """Сколько секунд после `since` (стеночное время) хоть один ожидающий из
    каталога учёта ждал очередь: объединение отрезков, а не сумма — три
    `verify` одной сессии, ждущие разом, отодвигают её срок на время ожидания,
    а не втрое. Конец отрезка — `until` у кончившегося или умершего ожидающего
    (pid не жив или отметка старше `QUEUE_STALE_SECONDS`), «сейчас» у живого и
    ещё ждущего. Нечитаемая запись пропускается: она прочтётся на следующем
    опросе."""
    current = time.time() if now is None else now
    spans: list[tuple[float, float]] = []
    for path in directory.glob("*.json"):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(record, dict):
            continue
        start, until, pid = record.get("start"), record.get("until"), record.get("pid")
        if not isinstance(start, (int, float)) or not isinstance(until, (int, float)):
            continue
        ongoing = (
            not record.get("done")
            and current - until < QUEUE_STALE_SECONDS
            and isinstance(pid, int)
            and pid_alive(pid)
        )
        end = current if ongoing else float(until)
        begin = max(float(start), since)
        if end > begin:
            spans.append((begin, end))
    total, reach = 0.0, float("-inf")
    for begin, end in sorted(spans):
        if end <= reach:
            continue
        total += end - max(begin, reach)
        reach = end
    return total


class LimitedRun(NamedTuple):
    """Итог `run_limited`: код выхода, признак «предел истёк», сколько процесс
    шёл (`ran`) и сколько из этого потомки ждали очередь pytest (`queued`, в
    предел не засчитано) — секунды."""

    code: int
    expired: bool
    ran: float
    queued: float


def run_limited(
    cmd: list[str],
    seconds: float,
    *,
    cwd: Path | str,
    env: Mapping[str, str] | None = None,
    stdout: IO[Any] | int | None = None,
    stderr: IO[Any] | int | None = None,
) -> LimitedRun:
    """Процесс с пределом времени, в который не входит ожидание очереди pytest
    его потомками (H-067): потомки получают каталог учёта этого предела в
    `QUEUE_WAIT_VAR`, предел отодвигается на отмеченное в нём ожидание, в том
    числе ещё идущее. По истечении дерево процессов завершено, код выхода — не
    ноль. Ожидание ограничено и так — `PYTEST_LOCK_WAIT_SECONDS` у ожидающего."""
    wait_dir = Path(tempfile.mkdtemp(prefix=QUEUE_WAIT_PREFIX))
    try:
        child_env = dict(os.environ if env is None else env)
        inherited = child_env.get(QUEUE_WAIT_VAR, "")
        child_env[QUEUE_WAIT_VAR] = (
            inherited + os.pathsep + str(wait_dir) if inherited else str(wait_dir)
        )
        since = time.time()
        proc = popen_tree(cmd, cwd=cwd, env=child_env, stdout=stdout, stderr=stderr)
        return _wait_limited(proc, seconds, wait_dir, since)
    finally:
        shutil.rmtree(wait_dir, ignore_errors=True)


def _wait_limited(
    proc: subprocess.Popen[Any], seconds: float, wait_dir: Path, since: float
) -> LimitedRun:
    """Ждать процесс до срока `seconds` плюс отмеченное ожидание очереди."""
    started = time.monotonic()
    while True:
        queued = queue_wait_seconds(wait_dir, since=since)
        left = seconds + queued - (time.monotonic() - started)
        if left <= 0:
            kill_tree(proc.pid)
            proc.wait()
            return LimitedRun(proc.returncode or 1, True, time.monotonic() - started, queued)
        try:
            code = proc.wait(timeout=min(left, QUEUE_WAIT_POLL_SECONDS))
        except subprocess.TimeoutExpired:
            continue
        return LimitedRun(code, False, time.monotonic() - started, queued)


# --- один параллельный прогон pytest на машине (H-050) ---------------------------------

MACHINE_LOCK = Path(tempfile.gettempdir()) / "interior-pytest.lock"
"""Блокировка шага pytest с раздачей по воркерам — одна на машину (H-050).
Во временном каталоге машины, а не в рабочем дереве: у каждого worktree своё
дерево, а ядра общие. 4 ноября 2026 полный прогон рядом с чужим `verify` шёл
11 мин 29 с вместо 4–5 мин при CPU 100 %; волна из трёх субагентов поднимала
60 воркеров на 20 логических ядрах (F-121; родственные F-092, F-094, F-095,
F-116, F-117).

Механизм — блокировка ОС на файле (`msvcrt.locking` / `fcntl.flock`), а не
«файл есть — занято»: ОС снимает её сама, когда процесс-держатель умирает,
как бы он ни умер, и перехват мёртвого держателя не зависит от того, убрал ли
он за собой файл. Кто держит — пишет рядом запись (`holder_record_path`):
дерево, pid, время начала; её читает ожидающий. Файл блокировки не удаляется
никогда."""

OUTER_RUN_VAR = "INTERIOR_PYTEST_OUTER_RUN"
"""Признак вложенного прогона (H-050): шаг pytest раннера ставит в окружение
своих потомков pid раннера. Тесты харнесса запускают `tasks.py test|verify`
подпроцессом в подложных деревьях — внутри внешнего прогона, который держит
блокировку; вложенный, ждущий её, ждал бы сам себя до предела. Шаг, у
которого в окружении признак с живым pid, блокировку не берёт. Признак ставит
и выборочный прогон, блокировку не берущий: вложенным прогонам его тестов
ждать чужой `verify` незачем — их воркеров фиксированное число
(`tests/runner_copy.py`, H-049). Признак с pid, которого уже нет (утёк в
окружение консоли), не действует."""

PYTEST_LOCK_WAIT_SECONDS = 2 * PYTEST_RUN_TIMEOUT_SECONDS
"""Предел ожидания блокировки (H-050) — 60 мин; в `PYTEST_RUN_TIMEOUT_SECONDS`
ожидание не входит: тот предел меряет прогон, а не очередь. Основание:
держатель не держит дольше своего предела прогона (30 мин — по истечении его
шаг снят, блокировка отпущена), так что 60 мин — один зависший держатель и ещё
один прогон в очереди перед этим. Обычная очередь — 4–5 мин на прогон: волна
из трёх субагентов ждёт до двух прогонов. Истёк — держатель жив и держит
дольше любого прогона: шаг красный с именем держателя, а не ожидание вечно.
Внешние пределы харнесса — шаг `verify` в `tools/integrate_wave.py` (45 мин),
сессия `tools/run_waves.py` (6 ч) — ожидание тоже не считают: оно отмечается в
их каталогах учёта (`QUEUE_WAIT_VAR`, H-067), и этот предел — единственный, что
ограничивает очередь."""

PYTEST_LOCK_NOTICE_SECONDS = 60
"""Как часто ожидающий шаг напоминает о держателе: первая строка — сразу, затем
не чаще раза в минуту (постановка H-050)."""

PYTEST_LOCK_POLL_SECONDS = 1.0
"""Опрос занятой блокировки: секунда против прогона в минуты — задержка старта
не заметна, нагрузки от опроса нет."""

LOCK_WAITING_MARK = "ждёт другой прогон pytest на машине"
LOCK_QUEUE_PLACE = "место в очереди {place}"
LOCK_WAITING = LOCK_WAITING_MARK + " — держит {holder}; {place}; ждём {waited}"
LOCK_WAIT_EXPIRED_MARK = "ожидание другого прогона pytest истекло"
LOCK_WAIT_EXPIRED = LOCK_WAIT_EXPIRED_MARK + " ({limit}): держит {holder}"
LOCK_TAKEN_OVER_MARK = "блокировка прогона pytest перехвачена"
LOCK_TAKEN_OVER = LOCK_TAKEN_OVER_MARK + ": прежний держатель ({holder}) {reason}"
NESTED_RUN_MARK = "вложенный прогон"
NESTED_RUN = NESTED_RUN_MARK + ": блокировку машины держит внешний (pid {pid}), шаг её не ждёт"
HOLDER_UNKNOWN = "процесс, ещё не записавший себя"
RECORD_GRACE_SECONDS = 5.0
"""Сколько ожидающий молчит, пока держатель не записал себя: блокировку и
запись держатель делает двумя действиями, и второй прогон, стартовавший
одновременно, видел занятую блокировку без записи (замер H-050, «ждём 0 с»).
Строку без имени держателя печатать незачем, если через секунду оно будет."""
HOLDER_GONE = "процесс не найден"


def pid_alive(pid: int) -> bool:
    """Жив ли процесс. На Windows — `OpenProcess` и код выхода (`os.kill(pid, 0)`
    там не проверка, а `TerminateProcess`); на POSIX — сигнал 0."""
    if pid <= 0:
        return False
    if os.name == "nt":
        ctypes = importlib.import_module("ctypes")
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        query_limited_information, still_active, access_denied = 0x1000, 259, 5
        handle = kernel32.OpenProcess(query_limited_information, False, pid)
        if not handle:
            return bool(ctypes.get_last_error() == access_denied)
        try:
            code = ctypes.c_ulong(0)
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return bool(code.value == still_active)
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def holder_record_path(lock: Path) -> Path:
    """Запись держателя — рядом с файлом блокировки, отдельным файлом: на Windows
    запертый байт файла блокировки другой процесс не прочтёт."""
    return lock.with_name(lock.name + ".holder")


def describe_holder(record: Mapping[str, Any] | None) -> str:
    """«дерево …, pid N, начат …», и «процесс не найден», если pid не жив."""
    if not record:
        return HOLDER_UNKNOWN
    pid = record.get("pid")
    text = f"дерево {record.get('tree', '?')}, pid {pid}, начат {record.get('started', '?')}"
    if isinstance(pid, int) and not pid_alive(pid):
        text += f", {HOLDER_GONE}"
    kind = record.get("kind")
    if kind in SLOT_LABELS:
        text += f", место {SLOT_LABELS[kind]}, воркеров {record.get('units', '?')}"
    return text


def describe_holders(records: Iterable[Mapping[str, Any] | None]) -> str:
    """Держатели через точку с запятой — места проверок держат несколько (H-167)."""
    return "; ".join(describe_holder(record) for record in records) or HOLDER_UNKNOWN


class MachineLock:
    """Блокировка ОС на файле `path` (H-050). Берётся без ожидания
    (`try_acquire`); ожидание с напоминаниями — `wait_machine_lock`."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.record_path = holder_record_path(path)
        self._fd: int | None = None

    def try_acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o666)
        try:
            if os.name == "nt":
                msvcrt = importlib.import_module("msvcrt")
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                fcntl = importlib.import_module("fcntl")
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return False
        self._fd = fd
        return True

    def read_record(self) -> dict[str, Any] | None:
        """Запись держателя; нет файла, пустая или недописанная — `None`."""
        try:
            text = self.record_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        if not text.strip():
            return None
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, dict) else None

    def record(self, **extra: Any) -> None:
        """Записать себя держателем: дерево, pid, время начала; место проверки —
        ещё вид места и число воркеров (`extra`, H-167)."""
        started = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        self.record_path.write_text(
            json.dumps(
                {"tree": str(ROOT.resolve()), "pid": os.getpid(), "started": started, **extra}
            ),
            encoding="utf-8",
        )

    def holder_records(self) -> list[dict[str, Any] | None]:
        """Записи тех, кого ждёт ожидающий (`wait_machine_lock`): у одной
        блокировки — её держатель."""
        return [self.read_record()]

    def release(self) -> None:
        """Сначала очистить запись, потом снять блокировку: в обратном порядке
        следующий держатель успел бы записаться и потерять запись. Запись
        очищается, а не удаляется: файл, открытый ожидающим на чтение, Windows
        удалить не даёт."""
        if self._fd is None:
            return
        try:
            self.record_path.write_text("", encoding="utf-8")
        finally:
            self.unlock()

    def unlock(self) -> None:
        """Снять блокировку, не трогая записи: так отпускает место, взятое только
        на погляд (`SlotClaim`), — запись в нём чужая, мёртвого держателя её
        называет тот, кто место займёт."""
        if self._fd is None:
            return
        fd, self._fd = self._fd, None
        try:
            if os.name == "nt":
                msvcrt = importlib.import_module("msvcrt")
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                fcntl = importlib.import_module("fcntl")
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


# --- места проверок вместо одной блокировки машины (H-167) ---------------------------

FULL_SLOT = "full"
SHORT_SLOT = "short"
SLOT_LABELS = {FULL_SLOT: "полный", SHORT_SLOT: "короткий"}


class SlotSettings(NamedTuple):
    """Места проверок на машину (H-167) — из раздела `[harness3]` настроек
    (`tools/harness_config.py`, H-155). Число процессов `0` — все логические
    процессоры (`-n auto`); потолок `0` — их число."""

    full_slots: int
    full_workers: int
    short_slots: int
    short_workers: int
    ceiling: int


ONE_LANE = SlotSettings(full_slots=1, full_workers=0, short_slots=1, short_workers=0, ceiling=0)
"""Одна полоса pytest, как блокировка H-050: каждый шаг — на все процессоры и
во весь потолок. Так идёт дерево без раздела `[harness3]` (харнесс 2.0,
подложные деревья тестов раннера); у дерева с разделом числа задают
настройки (ответ на Q-505 — вариант Б)."""

HARNESS_CONFIG_MODULE = Path("tools") / "harness_config.py"


def logical_cpus() -> int:
    """Логических процессоров — столько воркеров поднимает `-n auto` у xdist
    без `psutil`, как на машине проекта (замер H-166: 17)."""
    return os.cpu_count() or 1


def slot_settings(root: Path | None = None) -> SlotSettings:
    """Места проверок дерева. Нет модуля или файла настроек, нет раздела
    `[harness3]` — `ONE_LANE` (это режим дерева 2.0, а не замена ошибки);
    ошибка в настройках — исключение с адресом ключа."""
    tree = ROOT if root is None else root
    module_path = tree / HARNESS_CONFIG_MODULE
    if not module_path.is_file():
        return ONE_LANE
    spec = importlib.util.spec_from_file_location("harness_config_tasks", module_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"модуль настроек харнесса не загружается: {module_path}")
    module = importlib.util.module_from_spec(spec)
    # `dataclass` ищет модуль класса в `sys.modules`.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    if not (tree / module.CONFIG_RELATIVE).is_file():
        return ONE_LANE
    section = module.load(tree).harness3
    if section is None:
        return ONE_LANE
    return SlotSettings(
        full_slots=section.verify_full_slots,
        full_workers=section.verify_full_workers,
        short_slots=section.verify_short_slots,
        short_workers=section.verify_short_workers,
        ceiling=section.verify_worker_ceiling,
    )


def _all_cpus_if_zero(count: int) -> int:
    return count if count > 0 else logical_cpus()


def workers_of(cmd: list[str]) -> str | None:
    """Значение `-n`/`--numprocesses` команды в любом написании; нет — `None`."""
    for index, arg in enumerate(cmd[1:], start=1):
        if arg in WORKERS_FLAGS:
            return cmd[index + 1] if index + 1 < len(cmd) else None
        if arg.startswith("--numprocesses="):
            return arg.partition("=")[2]
        if arg.startswith("-n") and not arg.startswith("--"):
            return arg[2:]
    return None


def step_slot(cmd: Limited, settings: SlotSettings) -> tuple[str, int, Limited]:
    """Вид места шага, сколько воркеров он занимает в потолке и команда с числом
    воркеров места.

    Полный — шаг pytest полного уровня `verify` и полный `test` (оба пишут
    длительности); короткий — неполный уровень, уровень документов и выборочный
    `test -n …`. Тесты Blender и живой замер (`Limited.machine_lock`) занимают
    весь потолок: машину они держат целиком, как при H-050. Число воркеров
    места подставляется только вместо `-n` раннера (`PYTEST_WORKERS`) у шагов
    `verify`/`test`, не вместо числа, заданного руками. Занятое в потолке —
    большее из числа воркеров места и фактического `-n` (`auto` — все
    процессоры), но не больше потолка: шаг крупнее потолка идёт один."""
    ceiling = _all_cpus_if_zero(settings.ceiling)
    if cmd.machine_lock:
        return FULL_SLOT, ceiling, cmd
    full = cmd.level.runs_product_tests if cmd.level is not None else cmd.saves_durations
    kind = FULL_SLOT if full else SHORT_SLOT
    place_workers = settings.full_workers if full else settings.short_workers
    declared = workers_of(cmd)
    runner_step = cmd.level is not None or cmd.saves_durations
    if place_workers > 0 and runner_step and declared == PYTEST_WORKERS and "-n" in cmd:
        args = list(cmd)
        args[args.index("-n") + 1] = str(place_workers)
        cmd = Limited(
            args,
            seconds=cmd.seconds,
            saves_durations=cmd.saves_durations,
            level=cmd.level,
            machine_lock=cmd.machine_lock,
        )
        declared = str(place_workers)
    actual = int(declared) if declared and declared.isdigit() else logical_cpus()
    return kind, min(ceiling, max(actual, _all_cpus_if_zero(place_workers))), cmd


SLOT_NAME_RE = r"\.(?P<kind>full|short)-(?P<index>\d+)$"


class SlotClaim:
    """Место проверки на машине (H-167): берётся без ожидания (`try_acquire`),
    ожидание с напоминаниями и очередью — тот же `wait_machine_lock`, что у
    блокировки H-050.

    Место — блокировка ОС на своём файле рядом с `path`
    (`interior-pytest.lock.short-2`): умерший держатель освобождает место сам,
    как бы ни умер. Запись держателя места называет вид и число воркеров;
    потолок считается по записям держателей живых мест.

    Занятие места — под блокировкой `path` (прежней блокировкой машины, теперь
    короткой): просмотр мест и запись себя идут атомарно, два пришедших не
    займут одно последнее место потолка. Прогон дерева до H-167 держит `path`
    весь шаг — новые ждут его, называя; он же места новых не видит и может
    пойти рядом с ними: так до слияния H-167 во все деревья."""

    def __init__(self, path: Path, kind: str, units: int, settings: SlotSettings) -> None:
        self.path = path
        self.kind = kind
        self.units = units
        self.settings = settings
        self._slot: MachineLock | None = None
        self._stale: dict[str, Any] | None = None

    def _count(self, kind: str) -> int:
        return self.settings.full_slots if kind == FULL_SLOT else self.settings.short_slots

    def _slot_paths(self) -> list[tuple[str, int, Path]]:
        """Места настроек и файлы мест, оставшиеся от прежних чисел: место сверх
        нынешнего числа не занимается, но его держатель в потолке считается."""
        found: dict[tuple[str, int], Path] = {}
        for kind in (FULL_SLOT, SHORT_SLOT):
            for index in range(self._count(kind)):
                found[(kind, index)] = self.path.with_name(f"{self.path.name}.{kind}-{index}")
        pattern = re.compile(re.escape(self.path.name) + SLOT_NAME_RE)
        if self.path.parent.is_dir():
            for entry in self.path.parent.iterdir():
                match = pattern.match(entry.name)
                if match:
                    found.setdefault((match["kind"], int(match["index"])), entry)
        return [(kind, index, path) for (kind, index), path in sorted(found.items())]

    def _units_of(self, record: Mapping[str, Any] | None) -> int:
        """Воркеры держателя; записи нет или в ней нет числа — весь потолок:
        неизвестного держателя безопаснее считать большим."""
        units = record.get("units") if record else None
        ceiling = _all_cpus_if_zero(self.settings.ceiling)
        return units if isinstance(units, int) and not isinstance(units, bool) else ceiling

    def _scan(self, take: bool) -> tuple[list[dict[str, Any] | None], MachineLock | None]:
        """Записи держателей занятых мест и, если `take`, — своё свободное место
        (взятое); прочие свободные отпускаются без правки записи."""
        held: list[dict[str, Any] | None] = []
        used = 0
        mine: MachineLock | None = None
        for kind, index, path in self._slot_paths():
            slot = MachineLock(path)
            if slot.try_acquire():
                if take and mine is None and kind == self.kind and index < self._count(kind):
                    mine = slot
                else:
                    slot.unlock()
                continue
            record = slot.read_record()
            held.append(record)
            used += self._units_of(record)
        if mine is not None and used + self.units > _all_cpus_if_zero(self.settings.ceiling):
            mine.unlock()
            mine = None
        return held, mine

    def try_acquire(self) -> bool:
        admission = MachineLock(self.path)
        if not admission.try_acquire():
            return False
        taken = False
        try:
            before = admission.read_record()
            _, mine = self._scan(take=True)
            if mine is None:
                return False
            self._stale = mine.read_record() or before
            mine.record(kind=self.kind, units=self.units)
            self._slot = mine
            taken = True
            return True
        finally:
            # Запись блокировки `path` очищается, только когда место взято: в
            # ней может лежать мёртвый держатель дерева до H-167 — его называет
            # строка перехвата того, кто пройдёт.
            if taken:
                admission.release()
            else:
                admission.unlock()

    def read_record(self) -> dict[str, Any] | None:
        """Запись прежнего держателя взятого места — непустая, если он умер, не
        отпустив; своя запись уже сделана при взятии."""
        return self._stale

    def record(self) -> None:
        """Запись делается при взятии места, под блокировкой `path`: иначе
        соседний просмотр увидел бы занятое место без числа воркеров."""

    def holder_records(self) -> list[dict[str, Any] | None]:
        """Кого ждёт место: держатель `path` (прогон дерева до H-167) либо
        держатели всех занятых мест."""
        admission = MachineLock(self.path)
        if not admission.try_acquire():
            return [admission.read_record()]
        try:
            held, _ = self._scan(take=False)
        finally:
            admission.unlock()
        return held

    def release(self) -> None:
        if self._slot is not None:
            slot, self._slot = self._slot, None
            slot.release()


LOCK_QUEUE_TICKET_RE = re.compile(r"^(?P<arrived>\d+)-(?P<pid>\d+)$")
"""Метка прихода в очереди: `<время прихода, нс, 20 знаков>-<pid>`. Имя
сортируется по времени прихода строкой; pid — чтобы узнать мёртвого."""


LOCK_QUEUE_LEAVE_ATTEMPTS = 5


def _stale(path: Path, now: float) -> bool:
    """Метка не обновлялась дольше `QUEUE_STALE_SECONDS`; исчезнувшая — тоже."""
    try:
        return now - path.stat().st_mtime >= QUEUE_STALE_SECONDS
    except FileNotFoundError:
        return True


def lock_queue_path(lock: Path) -> Path:
    """Каталог очереди — рядом с файлом блокировки, как и запись держателя."""
    return lock.with_name(lock.name + ".queue")


class LockQueue:
    """Очередь ожидающих блокировку машины по порядку прихода (H-067).

    До H-067 ожидающие раз в секунду опрашивали `try_acquire`, и блокировку
    забирал первый, кто попал на опрос после освобождения: 29 ноября 2026
    прогон карточки H-067 простоял больше девяти минут, его обогнали трое
    пришедших позже. Теперь каждый ожидающий кладёт метку в каталог очереди и
    пробует блокировку, только когда его метка первая среди живых. Метку
    мёртвого (`pid_alive`) убирает любой живой: она очередь не держит. Своя
    метка снимается после захвата и при уходе (`leave`, в `finally`).

    Шаг старой версии `tasks.py` (дерево без H-067) очереди не знает и
    опрашивает блокировку напрямую: он может обогнать очередь, но не
    остановить её."""

    def __init__(self, lock: Path) -> None:
        self.dir = lock_queue_path(lock)
        self.name = f"{time.time_ns():020d}-{os.getpid()}"
        self.path = self.dir / self.name
        self._enter()

    def _enter(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps({"tree": str(ROOT.resolve()), "pid": os.getpid()}), encoding="utf-8"
        )

    def place(self) -> int:
        """Место своей метки среди живых, с единицы; своя метка обновляется
        (время изменения — отметка жизни). Мёртвые метки убираются."""
        self._touch()
        now = time.time()
        live: list[str] = []
        for path in sorted(self.dir.iterdir()):
            entry = path.name
            match = LOCK_QUEUE_TICKET_RE.match(entry)
            if match is None:
                continue
            pid = int(match.group("pid"))
            # Чужая метка своего же pid — остаток прежнего ожидания этого
            # процесса (шаги раннера ждут по одному): держать очередь ей незачем.
            # Метка без обновления дольше `QUEUE_STALE_SECONDS` — её ожидающего
            # нет, а pid мог достаться чужому живому процессу.
            if entry != self.name and (
                pid == os.getpid() or not pid_alive(pid) or _stale(path, now)
            ):
                # Убрать может и другой живой в ту же секунду: тогда файла уже нет.
                with contextlib.suppress(OSError):
                    (self.dir / entry).unlink()
                continue
            live.append(entry)
        if self.name not in live:
            # Свою метку убрать некому (её pid жив), но каталог могли стереть
            # руками: встать на прежнее место — время прихода то же.
            self._enter()
            live = sorted([*live, self.name])
        return live.index(self.name) + 1

    def _touch(self) -> None:
        try:
            os.utime(self.path)
        except FileNotFoundError:
            self._enter()

    def leave(self) -> None:
        """Снять свою метку. Метки никто не открывает (очередь читает только
        имена), так что удаление не упирается в чужое чтение; несколько попыток —
        против антивируса, держащего свежий файл."""
        for _ in range(LOCK_QUEUE_LEAVE_ATTEMPTS):
            try:
                self.path.unlink(missing_ok=True)
            except PermissionError:
                time.sleep(PYTEST_LOCK_POLL_SECONDS / 10)
            else:
                return
        self.path.unlink(missing_ok=True)


def wait_machine_lock(title: str, lock: MachineLock | SlotClaim) -> str:
    """Взять блокировку или место проверки (H-167), дождавшись держателей.
    Пустая строка — взято; иначе — заметка шага об истёкшем ожидании с именами
    держателей.

    Ожидание печатает строку с держателем, как только тот записал себя (не
    позже `RECORD_GRACE_SECONDS`), и затем не чаще раза в
    `PYTEST_LOCK_NOTICE_SECONDS`. Взяв блокировку, смотрит запись прежнего
    держателя: непустая — тот умер, не отпустив (ОС сняла блокировку вместе с
    процессом, а запись осталась), — строка о перехвате.

    Очередь — по порядку прихода (H-067): ожидающий встаёт в неё меткой
    (`LockQueue`) и пробует блокировку, только когда его метка первая среди
    живых; строка ожидания называет место. Пока ждёт, отмечает ожидание в
    каталогах учёта пределов над собой (`QueueWaitMark`) — внешние пределы его
    не засчитывают."""
    started = time.monotonic()
    noticed: float | None = None
    queue = LockQueue(lock.path)
    mark: QueueWaitMark | None = None
    try:
        while True:
            place = queue.place()
            if place == 1 and lock.try_acquire():
                break
            if mark is None:
                mark = QueueWaitMark(queue_wait_dirs())
            mark.beat()
            now = time.monotonic()
            waited = now - started
            if waited >= PYTEST_LOCK_WAIT_SECONDS:
                note = LOCK_WAIT_EXPIRED.format(
                    limit=limit_text(PYTEST_LOCK_WAIT_SECONDS),
                    holder=describe_holders(lock.holder_records()),
                )
                print(f"\n{title}: {note}", flush=True)
                return note
            due = noticed is None or now - noticed >= PYTEST_LOCK_NOTICE_SECONDS
            records = lock.holder_records() if due else []
            if due and (any(records) or waited >= RECORD_GRACE_SECONDS):
                noticed = now
                line = LOCK_WAITING.format(
                    holder=describe_holders(records),
                    place=LOCK_QUEUE_PLACE.format(place=place),
                    waited=f"{waited:.0f} с",
                )
                print(f"{title}: {line}", flush=True)
            time.sleep(PYTEST_LOCK_POLL_SECONDS)
    finally:
        queue.leave()
        if mark is not None:
            mark.finish()
    stale = lock.read_record()
    if stale:
        pid = stale.get("pid")
        reason = (
            "жив, но блокировку не держит" if isinstance(pid, int) and pid_alive(pid) else "не жив"
        )
        line = LOCK_TAKEN_OVER.format(holder=describe_holder(stale), reason=reason)
        print(f"{title}: {line}", flush=True)
    lock.record()
    return ""


WORKERS_FLAGS = ("-n", "--numprocesses")


def takes_machine_lock(cmd: list[str] | Callable[[], int]) -> bool:
    """Шаг pytest с раздачей по воркерам: команда с пределом (`Limited`) и флагом
    `-n`/`--numprocesses` в любом написании, либо команда, требующая блокировки
    явно (`Limited.machine_lock`: тесты Blender, H-068). Линтер, mypy, шаги
    харнесса, `test-seq` и выборочный прогон без `-n` блокировку не берут: они
    дешёвые, их ожидание не окупается."""
    if not isinstance(cmd, Limited):
        return False
    if cmd.machine_lock:
        return True
    return any(
        arg in WORKERS_FLAGS
        or arg.startswith("--numprocesses=")
        or (arg.startswith("-n") and not arg.startswith("--"))
        for arg in cmd[1:]
    )


def outer_run_pid() -> int | None:
    """pid внешнего прогона из `OUTER_RUN_VAR`, если тот процесс жив."""
    value = os.environ.get(OUTER_RUN_VAR, "")
    if not value.isdigit():
        return None
    pid = int(value)
    return pid if pid_alive(pid) else None


# --- упавший воркер и истёкший предел на тест называются (H-044, F-092; H-045) -------

SUMMARY_HEADING_RE = re.compile(r"^=+ (?P<title>.*\S) =+\s*$")
"""Заголовок раздела pytest (`write_sep("=")`). Первый, кроме `SESSION_STARTS`, —
начало итогов: FAILURES, сводка, итог. До него — ход прогона, куда под xdist
пишет только контроллер: вывод воркеров уходит в канал execnet, тестов — в
перехват pytest."""
SESSION_STARTS = "test session starts"
PROGRESS_PREFIX = r"^[.A-Za-z]*(?: *\[ *\d+(?:%|/\d+)\])?"
"""Что может стоять в строке хода прогона перед строкой контроллера: строку
пишет `TerminalReporter.write_line` без перевода строки перед ней, вслед за
знаками прогресса режима `-q` (`.[gw0] node down: …`) или за последним
процентом (`…  [100%][gw6] node down: …`). Пробелы внутри — только перед
процентом: строки трассировок с отступом (стеки `pytest-timeout` без xdist) —
не строки контроллера."""
ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
"""Управляющая последовательность терминала (CSI) — цвет и стиль, которые pytest
пишет при `PY_COLORS=1`, `FORCE_COLOR=1` или `--color=yes` (F-096): каждый знак
прогресса `-q` в своём цвете (`ESC[32m.ESC[0m`), заголовки разделов — в цвете
раздела. Снимается со строки до сопоставления: образцы ниже описывают текст, а не
оформление, и без снятия «node down» после цветной точки не находился (H-045)."""
WORKER_DOWN_RE = re.compile(
    PROGRESS_PREFIX + r"\[(?P<worker>gw\d+)\] node down: (?P<reason>.+?)\s*$"
)
"""Строка контроллера xdist о гибели воркера (`xdist/dsession.py`,
`pytest_testnodedown`) — в ходе прогона."""
WORKER_INFO_RE = re.compile(r"^\[(?P<worker>gw\d+)\] \S+ -- Python ")
"""Заголовок воркера в блоке FAILURES (`_pytest/reports.py::getworkerinfoline`)."""
WORKER_CRASHED_RE = re.compile(
    r"^worker '(?P<worker>gw\d+)' crashed while running (?P<q>['\"])(?P<test>.+)(?P=q)\s*$"
)
"""Отчёт xdist о тесте, на котором воркер умер (`handle_crashitem`): всё тело его
блока в FAILURES, без префикса `E `, сразу за заголовком того же воркера; имя
теста — `repr`, кавычки одинарные, у имени с апострофом — двойные."""
INTERNAL_ERROR_RE = re.compile(PROGRESS_PREFIX + r"INTERNALERROR> (?P<text>\S.*?)\s*$")
"""Строки трассировки INTERNALERROR (`TerminalReporter.pytest_internalerror`) — в
ходе прогона, до итогов; первая — вслед за знаками прогресса, последняя — само
исключение."""
WORKER_CRASHED = "воркер {worker} упал на {test}"
WORKER_DOWN = "воркер {worker} упал ({reason})"
PROCESS_CRASHED = "процесс pytest упал на {test}"
"""Запись осталась у процесса без xdist: он и исполнял тесты, итогов не напечатал."""
RUNNING_AT_LIMIT = "в работе при истечении предела: {test} ({process})"
"""Запись осталась у процесса, которого нет среди упавших, а шаг снят по
пределу: тест шёл, когда раннер завершил дерево процессов."""
INTERNAL_ERROR = "прогон оборван INTERNALERROR ({text})"
TIMEOUT_TRACE_HEADER = "запись предела на тест (стеки потоков процесса, где он истёк)"


def _process_label(process: str) -> str:
    return "процесс pytest" if process == MAIN_PROCESS else f"воркер {process}"


class CrashScan:
    """Разбор вывода шага pytest по одной строке, по ходу вывода (H-045).

    Заметки к шагу: упавшие воркеры xdist — с тестом, иначе с причиной из «node
    down»; INTERNALERROR — последней строкой трассировки. Без них итог `verify`
    был «ПРОВАЛ: pytest», и какой тест убил воркер, приходилось искать в выводе
    (F-092). Прежде разбор получал весь вывод списком, а насос хранил его
    целиком: тест, печатающий в цикле с `-s`, за 3 с занял 2,4 ГБ памяти раннера
    (F-096). Состояние разбора — по имени воркера, а не по строкам: его размер не
    зависит от длины вывода.

    Заметки — только из строк самого контроллера (ревью H-044): «node down» и
    INTERNALERROR — в ходе прогона, до первого раздела итогов; «worker … crashed
    while running …» — в итогах, сразу за заголовком воркера, и только у воркера,
    чей «node down» был в ходе прогона (xdist печатает его перед отчётом об
    элементе). Текст падений тестов — строки `E `, исходник, разделы `Captured
    …`, сообщение в `--tb=native` — стоит в итогах: тест харнесса, проверяющий
    вложенный прогон xdist, печатает там тот же текст, и итог назвал бы воркер,
    который не падал, и тест, которого в дереве нет. Предел разбора — запуск с
    `-s` без xdist: вывод тестов тогда идёт в ход прогона. Цвет снимается до
    сопоставления (`ANSI_RE`).

    `feed` зовёт поток насоса, `notes` — раннер; если насос не кончил чтение за
    `PUMP_JOIN_SECONDS`, они встречаются — отсюда замок."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._down: dict[str, str] = {}
        self._crashed: dict[str, str] = {}
        self._internal = ""
        self._summary = False
        self._previous = ""

    def feed(self, raw: str) -> None:
        line = ANSI_RE.sub("", raw.rstrip("\r\n"))
        with self._lock:
            heading = SUMMARY_HEADING_RE.match(line)
            if heading and heading["title"] != SESSION_STARTS:
                self._summary = True
            if not self._summary:
                if match := WORKER_DOWN_RE.match(line):
                    self._down.setdefault(match["worker"], match["reason"])
                elif match := INTERNAL_ERROR_RE.match(line):
                    self._internal = match["text"]
            elif (
                (info := WORKER_INFO_RE.match(self._previous))
                and (found := WORKER_CRASHED_RE.match(line))
                and found["worker"] == info["worker"]
                and found["worker"] in self._down
            ):
                self._crashed.setdefault(found["worker"], found["test"])
            self._previous = line

    def notes(
        self, running: Mapping[str, str] | None = None, *, expired: bool = False
    ) -> list[str]:
        """Заметки по разобранному выводу и записям плагина о тестах в работе.

        `running` — тест, который процесс начал и не кончил (`read_trace`, H-045):
        у упавшего воркера он главнее текста xdist — xdist называет первый
        неисполненный тест блока по своему счёту и не называет вовсе, если повис
        или запущен с `--tb=no` (F-095). Запись процесса, которого нет среди
        упавших, — тоже гибель посреди теста (строка «node down» не дошла, процесс
        без xdist), а при истечении предела шага — тест, шедший, когда раннер
        завершил дерево процессов."""
        left = dict(running or {})
        with self._lock:
            down = dict(self._down)
            crashed = dict(self._crashed)
            internal = self._internal
        named: list[str] = []
        unnamed: list[str] = []
        for worker, reason in down.items():
            test = left.pop(worker, None) or crashed.get(worker)
            if test:
                named.append(WORKER_CRASHED.format(worker=worker, test=test))
            else:
                unnamed.append(WORKER_DOWN.format(worker=worker, reason=reason))
        for process, test in left.items():
            if expired:
                named.append(RUNNING_AT_LIMIT.format(test=test, process=_process_label(process)))
            elif process == MAIN_PROCESS:
                named.append(PROCESS_CRASHED.format(test=test))
            else:
                named.append(WORKER_CRASHED.format(worker=process, test=test))
        notes = named + unnamed
        if internal:
            notes.append(INTERNAL_ERROR.format(text=internal))
        return notes


def crash_notes(
    lines: Iterable[str], running: Mapping[str, str] | None = None, *, expired: bool = False
) -> list[str]:
    """Заметки `CrashScan` по готовому списку строк — для образцов и проверок."""
    scan = CrashScan()
    for line in lines:
        scan.feed(line)
    return scan.notes(running, expired=expired)


PUMP_CHUNK = 64 * 1024
PUMP_JOIN_SECONDS = 10.0
"""Сколько ждать конца вывода после выхода шага: чтение кончается, когда закрыт
последний дескриптор канала, а процесс вне дерева шага мог его унаследовать."""
PUMP_TAIL_LINES = 200
"""Сколько последних строк вывода шага насос держит в памяти (H-045, F-096).
Итог шага строится разбором всех строк по ходу (`CrashScan`), не по хвосту;
хвост — для проверок и для разбора руками после шага. Двести строк — последний
экран вывода с запасом: итоги pytest при упавшем воркере — десятки строк."""
PUMP_LINE_CHARS = 16 * 1024
"""Сколько знаков одной строки насос держит — и для хвоста, и для разбора
(H-045, F-096); дальше строка обрезается. Строки, которые ищет разбор, короче на
порядки: «node down» в режиме `-q` стоит за знаками прогресса одной строки
терминала (80 знаков, в цвете — около 800), прочие — с начала строки. Без
обрезки строка без перевода (тест с `-s`, печатающий без `\\n`) копилась бы
до конца шага. Память насоса — не больше `PUMP_TAIL_LINES` строк по
`PUMP_LINE_CHARS` знаков и одной недописанной строки той же длины."""


WARNING_PREFIX = "предупреждение:"
"""Начало строки предупреждения в выводе любого шага и самого раннера (H-070).
Так их печатают все проверки дерева; у каждого класса таких строк по
`docs/RUNBOOK.md` («Предупреждения verify») есть действие."""
WARNINGS_LINE = "предупреждений: {count}"
WARNINGS_HINT = " — у каждого класса действие: docs/RUNBOOK.md, «Предупреждения verify»"


def is_warning(line: str) -> bool:
    """Строка вывода — предупреждение: начинается с `WARNING_PREFIX` (цвет и
    отступ сняты)."""
    return ANSI_RE.sub("", line).lstrip().startswith(WARNING_PREFIX)


def warnings_line(count: int) -> str:
    """Строка итога с числом предупреждений прогона (H-070, п. 4): печатается
    всегда, и при нуле, — рост виден сравнением двух итогов."""
    return WARNINGS_LINE.format(count=count) + (WARNINGS_HINT if count else "")


class WarningTally:
    """Сколько строк-предупреждений напечатали шаги прогона `run` и сам раннер.

    Считает насос вывода шагов (`_Pump`) — у шагов с пределом и без — и `say`
    для строк раннера. До H-070 предупреждения терялись среди вывода: 49 строк
    в прогоне 29.11.2026, ни одно не роняло сборку, и новое среди них было не
    видно. Насос — отдельный поток, отсюда замок."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._count = 0

    def reset(self) -> None:
        with self._lock:
            self._count = 0

    def feed(self, line: str) -> None:
        if is_warning(line):
            with self._lock:
                self._count += 1

    @property
    def count(self) -> int:
        with self._lock:
            return self._count


WARNED = WarningTally()


def say(line: str) -> None:
    """Строка раннера в вывод прогона — со счётом предупреждений."""
    print(line, flush=True)
    WARNED.feed(line)


BLENDER_OFF_NOTE = (
    "тесты Blender сняты из сбора: {count} (заморожен, ADR-0048); явный запуск — "
    "python tasks.py test --blender"
)
"""Строка итога pytest о снятых тестах Blender (H-068) — та же, что
`BLENDER_OFF_LINE` в `tests/conftest.py` (сверяет тест). По ней насос вывода шага
считает число для итога `verify` (H-206): отчёта о сборе больше нет, под xdist
строку печатает контроллер по числам воркера."""
BLENDER_OFF_RE = re.compile(
    r"^\s*" + re.escape(BLENDER_OFF_NOTE).replace(re.escape("{count}"), r"(?P<count>\d+)") + r"\s*$"
)


def blender_off_count(line: str) -> int:
    """Число снятых тестов Blender по строке вывода; не та строка — 0."""
    match = BLENDER_OFF_RE.match(ANSI_RE.sub("", line))
    return int(match["count"]) if match else 0


class StepOutput(NamedTuple):
    """Вывод шага с пределом после `run_watched` (H-045)."""

    scan: CrashScan
    """Разбор всех строк вывода."""
    tail: list[str]
    """Последние `PUMP_TAIL_LINES` строк, каждая не длиннее `PUMP_LINE_CHARS`."""
    seen: int
    """Сколько строк вывода прошло через насос."""
    blender_off: int = 0
    """Сколько тестов Blender снял сбор — по строке итога pytest (`BLENDER_OFF_RE`)."""


class _Pump(threading.Thread):
    """Вывод шага — в консоль как есть, по строкам — в разбор и в хвост.

    Байты идут в `sys.stdout.buffer` без перекодировки (переводы строк шага уже
    в них), разбор — по декодированному UTF-8: его задаёт шагу `build_env`.
    Весь вывод в памяти не держится (F-096): строка сразу идёт в разбор
    (`CrashScan`), а хранится только хвост — `PUMP_TAIL_LINES` строк не длиннее
    `PUMP_LINE_CHARS` знаков; недописанная строка — тоже не длиннее."""

    def __init__(self, stream: IO[bytes]) -> None:
        super().__init__(name="tasks-pump", daemon=True)
        self.stream = stream
        self.scan = CrashScan()
        self._lock = threading.Lock()
        self._tail: deque[str] = deque(maxlen=PUMP_TAIL_LINES)
        self._seen = 0
        self._blender_off = 0

    def _echo(self, chunk: bytes, text: str) -> None:
        sys.stdout.flush()
        buffer = getattr(sys.stdout, "buffer", None)
        if buffer is not None:
            buffer.write(chunk)
            buffer.flush()
        else:
            sys.stdout.write(text.replace("\r\n", "\n"))
            sys.stdout.flush()

    def _keep(self, lines: Iterable[str]) -> None:
        for raw in lines:
            line = raw.rstrip("\r")[:PUMP_LINE_CHARS]
            self.scan.feed(line)
            WARNED.feed(line)
            with self._lock:
                self._tail.append(line)
                self._seen += 1
                self._blender_off += blender_off_count(line)

    def output(self) -> StepOutput:
        with self._lock:
            return StepOutput(self.scan, list(self._tail), self._seen, self._blender_off)

    def run(self) -> None:
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        read = getattr(self.stream, "read1", self.stream.read)
        pending = ""
        while chunk := read(PUMP_CHUNK):
            text = decoder.decode(chunk)
            self._echo(chunk, text)
            *complete, rest = (pending + text).split("\n")
            self._keep(complete)
            pending = rest[:PUMP_LINE_CHARS]
        if tail := pending + decoder.decode(b"", final=True):
            self._keep([tail])


UNBUFFERED_VAR = "PYTHONUNBUFFERED"
"""Вывод шага в канал — без буфера (ревью H-044). В канал stdout Python
буферизован блоком (8 КБ), а xdist пишет «node down» через
`TerminalReporter.write_line` без сброса: контроллер, повисший сразу после этой
строки (эпизод T-095), гибнет по пределу шага (`TerminateProcess`) вместе с
буфером, и итог — без воркера и причины. Переменная, а не `python -u`: шаг —
консольный скрипт `pytest` (`cmd[0]`), а адресация инструментов через
`sys.executable -m` — открытое решение владельца (F-087). Ставит её
`run_watched`, а не `build_env`: канал есть только у шагов с пределом, у
остальных вывод идёт прямо в консоль. Подпроцессы тестов наследуют её от шага,
как и всё его окружение."""


def run_watched(
    cmd: list[str], seconds: float | None, *, cwd: Path, env: Mapping[str, str] | None = None
) -> tuple[int, bool, StepOutput]:
    """`run_limited`, но вывод шага (stdout и stderr вместе, без буфера —
    `UNBUFFERED_VAR`) идёт через канал: в консоль — целиком и сразу, третьим
    элементом — разбор всех его строк и ограниченный хвост (`StepOutput`).
    `seconds=None` — без предела (живой замер, H-080)."""
    child_env = dict(os.environ if env is None else env)
    child_env[UNBUFFERED_VAR] = "1"
    proc = popen_tree(cmd, cwd=cwd, env=child_env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if proc.stdout is None:
        raise RuntimeError("канал вывода шага не открыт")
    pump = _Pump(proc.stdout)
    pump.start()
    try:
        code, expired = proc.wait(timeout=seconds), False
    except subprocess.TimeoutExpired:
        kill_tree(proc.pid)
        proc.wait()
        code, expired = (proc.returncode or 1), True
    pump.join(PUMP_JOIN_SECONDS)
    return code, expired, pump.output()


class TraceRecords(NamedTuple):
    """Записи плагина `tools/pytest_timeout_trace.py` одного шага."""

    timeouts: list[str]
    """Записи истёкшего предела на тест, каждая целиком: первая строка —
    «предел N с на тест истёк: <тест>», дальше стеки (H-044)."""
    running: dict[str, str]
    """Тест, который процесс начал и не кончил, — по имени процесса (`gwN` или
    `MAIN_PROCESS`); пустые записи (процесс между тестами) отброшены (H-045)."""


def _process_order(path: Path) -> tuple[int, str]:
    """`gw2` раньше `gw10`."""
    return len(path.name), path.name


def read_trace(env: Mapping[str, str]) -> TraceRecords:
    """Записи плагина этого шага. Каталог после чтения удаляется — записи
    относятся к одному шагу."""
    value = env.get(TIMEOUT_TRACE_VAR)
    if not value:
        return TraceRecords([], {})
    directory = Path(value)
    if not directory.is_dir():
        return TraceRecords([], {})
    timeouts = [
        path.read_text(encoding="utf-8", errors="replace")
        for path in sorted(directory.glob("*.txt"))
    ]
    running: dict[str, str] = {}
    for path in sorted(directory.glob(f"*{RUNNING_SUFFIX}"), key=_process_order):
        test = path.read_text(encoding="utf-8", errors="replace").strip()
        if test:
            running[path.name[: -len(RUNNING_SUFFIX)]] = test
    shutil.rmtree(directory, ignore_errors=True)
    return TraceRecords([record for record in timeouts if record.strip()], running)


TEST_REPORT = ".pytest_cache/junit.xml"
"""JUnit-отчёт шага pytest (H-022). Его читает следующий шаг «шлюзы не
пропущены»: модуль `tests/gates/*`, пропущенный `importorskip` целиком, в
сводке pytest неотличим от штатных пропусков по данным — так шлюз M2 не
исполнялся при зелёном `verify` (F-063). Путь относительно корня дерева, тот
же по умолчанию в `tools/check_gates.py`; каталог кеша pytest git не видит."""

SKIPS_SUMMARY = ".pytest_cache/skips.json"
"""Сводка пропусков прогона (H-028): её пишет шаг «шлюзы не пропущены» из того
же JUnit-отчёта, а `run` читает после всех шагов и удаляет. Из неё итоговая
строка узнаёт, сколько тестов пропущено из-за отсутствия каталога реальных
данных и по какой из двух причин conftest, а также сколько тестов браузерного
стенда пропущено без браузера и почему (H-058)."""

REPORT: list[str] = [f"--junitxml={TEST_REPORT}"]
GATES: list[Step] = [
    (
        "шлюзы не пропущены",
        [
            sys.executable,
            "tools/check_gates.py",
            "--report",
            TEST_REPORT,
            "--summary",
            SKIPS_SUMMARY,
        ],
    ),
]
"""Шаг идёт сразу за pytest в каждой группе с полным прогоном и читает отчёт
один раз (после чтения удаляет): прошлый отчёт не засчитается за прогон,
который упал раньше записи. Печатает разбивку пропусков по причине —
данные / extras / прочее — и краснеет, если шлюз пропущен не по данным."""

TEST: list[Step] = [
    (
        "pytest",
        Limited(
            ["pytest", *PARALLEL, *TIMEOUT, *COVERAGE, *REPORT],
            seconds=PYTEST_RUN_TIMEOUT_SECONDS,
            saves_durations=True,
        ),
    ),
    *GATES,
]
TEST_SERIAL: list[Step] = [
    (
        "pytest, один процесс",
        Limited(
            ["pytest", *TIMEOUT, *COVERAGE, *REPORT],
            seconds=PYTEST_RUN_TIMEOUT_SECONDS,
            saves_durations=True,
        ),
    ),
    *GATES,
]
"""Тот же полный прогон с тем же порогом, но без раздачи по воркерам: при
разборе падения параллельный вывод читать нечем — строки трёх процессов
перемешаны, а `-x` останавливает не там, где упало."""
HARNESS: list[Step] = [
    ("контроль фиктивных реализаций", [sys.executable, "tools/check_no_fakes.py"]),
    ("сверка ссылок", [sys.executable, "tools/check_references.py"]),
    ("цитаты карточек привязаны к коду", [sys.executable, "tools/check_card_quotes.py"]),
    ("источник карточек харнесса", [sys.executable, "tools/check_harness_sources.py"]),
    # H-108: записи `Q-NNN` реестра решений — поля, статусы, номера карточек.
    ("реестр решений в порядке", [sys.executable, "tools/decisions.py", "check"]),
    # H-154: формат PRD харнесса 3.0 — поля, статусы, пределы длины, `prd/ORDER`.
    ("PRD в порядке", [sys.executable, "tools/prd.py", "check"]),
    # H-115: уроки `## Урок` в карточках H и оценки «Оценки уроков» в записях хендоффа.
    ("уроки и оценки в порядке", [sys.executable, "tools/lessons.py", "check"]),
    ("живые замеры пишут итог по ходу", [sys.executable, "tools/check_live_benches.py"]),
    # H-153: файл журнала находок ближе 10 % к пределу гигиены — закрыть часть
    # до того, как гигиена откажет каждой новой записи (F-242).
    ("журнал находок не у предела", [sys.executable, "tools/findings.py", "check"]),
    ("гигиена репозитория", [sys.executable, "tools/check_secrets.py"]),
    ("STATUS.md актуален", [sys.executable, "tools/gen_status.py", "--check"]),
    ("схемы заморожены", [sys.executable, "tools/gen_schemas.py", "--check"]),
    ("нормы показаны человеку", [sys.executable, "tools/gen_norms.py", "--check"]),
    ("справочник предметов актуален", [sys.executable, "tools/gen_item_support.py", "--check"]),
    # Шага «хендофф актуален» нет с H-207: запись хендоффа не требуется, журнал — PRD (H-170).
]
GEN: list[Step] = [
    ("генерация схем", [sys.executable, "tools/gen_schemas.py"]),
    ("генерация STATUS.md", [sys.executable, "tools/gen_status.py"]),
    ("генерация представления норм", [sys.executable, "tools/gen_norms.py"]),
    ("генерация справочника предметов", [sys.executable, "tools/gen_item_support.py"]),
]

REPORTS: dict[str, list[str]] = {
    "state": [sys.executable, "tools/tree_state.py"],
    "worktrees": [sys.executable, "tools/clean_worktrees.py"],
    "slow": [sys.executable, "tools/slow_tests.py"],
    "check-card": [sys.executable, "tools/card_check.py"],
}
"""Команды-отчёты: печатают, а не проверяют, и `verify` в них не входят.

`state` (H-021) — состояние дерева из git, доски сессий, `tasks/` и
`docs/FINDINGS.md`. Раньше его переписывали руками в хендофф, и снимок
устаревал к слиянию; теперь он вычисляется при каждом старте сессии. С H-170 —
и точка старта харнесса 3.0: PRD в работе (статус, роль, аренда), действия
владельца из журналов PRD, открытые вопросы PRD; раздел хендоффа — до H-174.

`worktrees` (H-065) — вердикт «убрать/оставить» каждому worktree по признаку
«содержимое уже в `main`»; без `--apply` ничего не меняет.

`slow` (H-070) — долгие тесты по файлу длительностей прошлого полного прогона
(порог `tools/slow_tests.py`). Прежде их печатал каждый `verify --full` предупреждениями, по
которым никто не действовал; действие есть у того, кто ускоряет `verify`.

`check-card` (H-156, Р13) — проверка карточки программистом: тесты изменённых
модулей и названные в карточке не больше чем в двух процессах, `ruff` и `mypy`
изменённых файлов; блокировки машины не берёт, готовности не засчитывает."""

SERIAL_TEST_COMMAND = "test-seq"
"""Имя команды последовательного прогона. Названо константой, потому что на него
ссылаются и `docs/RUNBOOK.md`, и проверка харнесса: переименование без правки
документа обязано ронять сборку."""

# Линтер пакет не импортирует — контроль дерева ему не нужен. Остальные группы
# начинаются с него: без честного импорта их зелёный ничего не значит.
GROUPS: dict[str, list[Step]] = {
    "tree": OWN_TREE,
    "lint": LINT,
    "types": OWN_TREE + TYPES,
    "test": OWN_TREE + TEST,
    "harness": OWN_TREE + HARNESS,
    "gen": OWN_TREE + GEN,
    "verify": OWN_TREE + LINT + TYPES + TEST + HARNESS,
    SERIAL_TEST_COMMAND: OWN_TREE + TEST_SERIAL,
}

SELECTIVE_NOTE = "покрытие не считается: выборочный прогон"
"""Печатается один раз при `test` с аргументами. Порог `CORE_COVERAGE_FLOOR`
на подмножестве тестов заведомо не достигается, и провал был бы ложным; сам
порог при этом не меняется — полный `test` и `verify` применяют его как прежде."""


def selective_command(args: list[str]) -> Limited:
    """Команда выборочного прогона: предел на тест впереди аргументов
    пользователя (его `--timeout` перекроет), предел на прогон — тот же."""
    return Limited(["pytest", *TIMEOUT, *args], seconds=PYTEST_RUN_TIMEOUT_SECONDS)


def selective_pytest(args: list[str]) -> Callable[[], int]:
    """Шаг pytest с аргументами пользователя вместо флагов покрытия.

    Тот же подпроцесс и то же окружение `build_env()`, что у полного прогона:
    иначе выборочный запуск снова стал бы каналом, где worktree проверяет чужой
    код (H-006). Единственное отличие — нет `--cov*`, и об этом сказано строкой.
    """

    def step() -> int:
        print(SELECTIVE_NOTE, flush=True)
        return run_step("pytest, выборочный прогон", selective_command(args), build_env())[0]

    return step


# --- тесты Blender вне verify (H-068, ADR-0048 п. 6) ----------------------------------

BLENDER_FLAG = "--blender"
"""`python tasks.py test --blender` — единственный прогон, где исполняются тесты
с маркером `blender` (и только они). Тот же флаг у pytest — его объявляет
плагин `tools/pytest_levels.py` (`BLENDER_OPTION`, сверяет тест)."""
BLENDER_ENV_VAR = "INTERIOR_BLENDER_BIN"
BLENDER_TITLE = "pytest, тесты Blender"
BLENDER_OFF = "не исполнялись: тесты Blender (заморожен, ADR-0048)"
"""Часть итоговой строки `verify`, когда шаг pytest снял тесты Blender (H-068)."""
BLENDER_ENV_NOTE = "{var} из {source}: {value}"
BLENDER_ENV_ABSENT = (
    "{var} не задан ни в окружении, ни в .env — тесты Blender пропустятся с причиной"
)


def blender_command(extra: Iterable[str] = ()) -> Limited:
    """Команда явного прогона тестов Blender: одним процессом — каждый тест
    поднимает Blender на гигабайт с лишним, и двадцать воркеров не ускорили бы,
    а задушили машину, — с пределами на тест и на прогон, без покрытия (оно
    меряет ядро) и с блокировкой машины (H-050): прогон долгий. `extra` —
    аргументы pytest после флага (модуль, `-s`, `--timeout=0` замера); флаги
    пользователя идут после и перекрывают предел на тест."""
    return Limited(
        ["pytest", *TIMEOUT, BLENDER_FLAG, *extra],
        seconds=PYTEST_RUN_TIMEOUT_SECONDS,
        machine_lock=True,
    )


def blender_env(
    base: Mapping[str, str] | None = None, *, root: Path | None = None
) -> tuple[dict[str, str], str]:
    """Окружение явного прогона и строка, откуда взят путь к Blender.

    `build_env` берёт из `.env` только каталог данных; здесь — ещё
    `INTERIOR_BLENDER_BIN` (тем же `read_env_value`, один ключ): без него явная
    команда у владельца, держащего путь в `.env`, пропустила бы все тесты, и
    проверить размороженный Blender было бы нечем. Окружение главнее файла."""
    env = build_env(base, root=root)
    source = (base if base is not None else os.environ).get(BLENDER_ENV_VAR)
    if source is not None:
        return env, BLENDER_ENV_NOTE.format(var=BLENDER_ENV_VAR, source="окружения", value=source)
    for path in env_files(ROOT if root is None else root):
        value = read_env_value(path, BLENDER_ENV_VAR)
        if value:
            env[BLENDER_ENV_VAR] = value
            return env, BLENDER_ENV_NOTE.format(var=BLENDER_ENV_VAR, source=path, value=value)
    return env, BLENDER_ENV_ABSENT.format(var=BLENDER_ENV_VAR)


def blender_pytest(extra: list[str]) -> Callable[[], int]:
    """Шаг явного прогона: окружение с путём к Blender, блокировка машины."""

    def step() -> int:
        env, note = blender_env()
        print(note, flush=True)
        return run_step(BLENDER_TITLE, blender_command(extra), env)[0]

    return step


# --- живые замеры без внешнего предела шага (H-080, F-181) -----------------------------

BENCH_COMMAND = "bench"
"""`python tasks.py bench <модуль *_live.py> [аргументы pytest]` — запуск живого
платного замера. Повтор T-170, 29 ноября 2026 (F-181): этап 2 замера чистового
кадра шёл выборочным прогоном `test … -s --timeout=0`; `--timeout=0` снимал
предел pytest на тест, но не предел шага (`PYTEST_RUN_TIMEOUT_SECONDS`, 30 мин),
и замер оборвался без итога — его восстанавливали повтором по хранилищу с
доплатой живыми вызовами. Предел шага тестов рассчитан на зависание, а не на
платный прогон в 40–60 минут; у замера его нет, итог по ходу (после каждой
единицы работы) требует `tools/check_live_benches.py`."""

BENCH_TITLE = "pytest, живой замер"
BENCH_MODULE_SUFFIX = "_live.py"
"""Модули живых тестов — `tests/**/*_live.py`; `bench` запускает только их."""

BENCH_ORDER_RE = re.compile(r"INTERIOR_[A-Z0-9_]*_BENCH")
"""Имя переменной заказа живого замера (`INTERIOR_FINAL_FRAME_BENCH`,
`INTERIOR_FINAL_FRAME_T176_BENCH`, `INTERIOR_RENDER_BENCH`); заказ — значение
`1`, как его проверяют модули замеров. Та же форма у проверки итога по ходу
(`tools/check_live_benches.py:ORDER_RE`, сверяет тест)."""

BENCH_ORDER_VALUE = "1"

BENCH_FLAGS: tuple[str, ...] = ("--timeout=0", "-s")
"""Без предела на тест (единица замера — минуты) и без перехвата вывода: строки
замера о сделанном идут в консоль сразу. Аргументы пользователя — после и
перекрывают."""

BENCH_REFUSAL = (
    "задана переменная заказа живого замера {names}: `python tasks.py {name}` с ней не "
    "запускается — предел шага тестов ({limit}) оборвал бы замер посреди трат (F-181). "
    "Живой замер — без внешнего предела шага (H-080): {command}"
)
BENCH_USAGE = "python tasks.py bench <модуль tests/**/*_live.py> [аргументы pytest]"
BENCH_NOT_LIVE = (
    "bench запускает только модули живых замеров tests/**/*{suffix}: в аргументах {args} "
    "их нет; " + BENCH_USAGE
)
BENCH_ORDERED = "заказ живого замера: {names}"
BENCH_NOT_ORDERED = (
    "переменная заказа INTERIOR_…_BENCH=1 не задана: тесты замера пропустятся с причиной"
)
BENCH_LOCK_NOTE = "замер держит блокировку машины (H-050) до конца: чужой verify на машине ждёт его"


def bench_orders(env: Mapping[str, str]) -> list[str]:
    """Заказанные замеры: переменные `BENCH_ORDER_RE` со значением `1`."""
    return sorted(
        name
        for name, value in env.items()
        if BENCH_ORDER_RE.fullmatch(name) and value.strip() == BENCH_ORDER_VALUE
    )


def bench_refusal(name: str, args: list[str], env: Mapping[str, str]) -> str | None:
    """Отказ `test`/`test-seq` при заказанном замере — с командой, которую звать
    вместо; `None` — заказа нет. Отказ, а не тихий переход в режим замера: полный
    `test` с заказом запустил бы платные замеры внутри прогона с покрытием."""
    if name not in ("test", SERIAL_TEST_COMMAND):
        return None
    orders = bench_orders(env)
    if not orders:
        return None
    command = f"python tasks.py {BENCH_COMMAND} {' '.join(args)}" if args else BENCH_USAGE
    return BENCH_REFUSAL.format(
        names=", ".join(f"{order}={BENCH_ORDER_VALUE}" for order in orders),
        name=name,
        limit=limit_text(PYTEST_RUN_TIMEOUT_SECONDS),
        command=command,
    )


def bench_modules(args: Iterable[str]) -> list[str]:
    """Аргументы-модули живых замеров: путь (до `::`) кончается на `_live.py`."""
    return [arg for arg in args if arg.split("::", 1)[0].endswith(BENCH_MODULE_SUFFIX)]


def bench_command(args: Iterable[str]) -> Limited:
    """Команда живого замера: без внешнего предела шага (`seconds=None`), без
    предела на тест, с блокировкой машины (H-050) — параллельный `verify`
    испортил бы время замера, а замер — его. Покрытия нет: оно меряет ядро."""
    return Limited(["pytest", *BENCH_FLAGS, *args], seconds=None, machine_lock=True)


def bench_pytest(args: list[str]) -> Callable[[], int]:
    """Шаг живого замера: окружение явного прогона Blender (замеры рендера берут
    путь к Blender из `.env`), строка о заказе, блокировка машины."""

    def step() -> int:
        env, note = blender_env()
        if BLENDER_FLAG in args:
            print(note, flush=True)
        orders = bench_orders(env)
        print(
            BENCH_ORDERED.format(names=", ".join(orders)) if orders else BENCH_NOT_ORDERED,
            flush=True,
        )
        print(BENCH_LOCK_NOTE, flush=True)
        return run_step(BENCH_TITLE, bench_command(args), env)[0]

    return step


def bench_steps(args: list[str]) -> list[Step]:
    """Шаги `bench`: контроль дерева и замер. Без модуля `*_live.py` в
    аргументах — отказ: команда без предела не канал для обычных тестов."""
    if not bench_modules(args):
        raise ValueError(BENCH_NOT_LIVE.format(suffix=BENCH_MODULE_SUFFIX, args=args or "пусто"))
    return [*OWN_TREE, (BENCH_TITLE, bench_pytest(args))]


def steps_for(name: str, args: list[str]) -> list[Step]:
    """Шаги команды. Аргументы предусмотрены только у `test`: контроль дерева
    остаётся первым, полный прогон без аргументов не меняется. `test --blender
    [аргументы pytest]` — прогон одних тестов Blender (H-068)."""
    if not args:
        return GROUPS[name]
    if name != "test":
        raise ValueError(f"команда {name!r} аргументов не принимает; они есть только у test")
    if BLENDER_FLAG in args:
        extra = [arg for arg in args if arg != BLENDER_FLAG]
        return [*OWN_TREE, (BLENDER_TITLE, blender_pytest(extra))]
    return [*OWN_TREE, ("pytest, выборочный прогон", selective_pytest(args))]


# --- уровни verify по стороне каталога (H-206) --------------------------------------
#
# Решение владельца 17.12.2026: харнесс и продукт независимы, механика групп и
# маркеров уровня (H-054) упразднена. Сторона пути — по каталогу, перечни —
# плоские константы без замыканий импортов. Четыре уровня: «документы»,
# «харнесс», «продукт», полный; выбор — по изменённым путям от `merge-base` с
# `main` (на `main` — от первого родителя слияния).

LEVEL_FULL_PATHS: tuple[str, ...] = (
    "tasks.py",
    "tests/conftest.py",
    "pyproject.toml",
    "uv.lock",
    ".gitignore",
    ".gitattributes",
)
"""Стык: изменение — полный уровень. Сам раннер (`tasks.py`), общие фикстуры и
маркеры (`tests/conftest.py`), конфигурация pytest и зависимости
(`pyproject.toml`, `uv.lock`), `.gitignore` (решает, что git считает
неотслеживаемым), `.gitattributes` (перевод строк при выписке — то, что видит
каждый тест)."""

PRODUCT_TOOLS: tuple[str, ...] = (
    "check_gates.py",
    "check_no_fakes.py",
    "check_secrets.py",
    "ds_import.py",
    "gateway_probe.py",
    "gen_item_support.py",
    "gen_norms.py",
    "gen_pictograms.py",
    "gen_schemas.py",
    "gen_status.py",
    "plan_questions_reference.py",
    "pytest_slowest_first.py",
    "pytest_timeout_trace.py",
    "ui_snapshots.py",
)
"""Модули `tools/`, которые называют тесты продукта или `tests/conftest.py`, —
стык: их правку проверяют и тесты продукта, которых уровень «харнесс» не
исполняет, и тесты харнесса, которых не исполняет «продукт». Перечень руками;
полноту сверяет `tests/harness/test_verify_sides.py` одним сканом тестов
продукта (Н16): модуль `tools/<имя>.py`, названный строковым литералом в тесте
продукта (`tests/` без `tests/harness/`, в том числе `tests/tools/`) или в
`tests/conftest.py`, обязан быть здесь, а модуль перечня, который никто не
называет, роняет тест."""

DOCS_PATHS: tuple[str, ...] = (
    "docs/",
    "tasks/",
    "product/",
    "prd/",
    "CLAUDE.md",
    "README.md",
    "STATUS.md",
)
"""Пути документов (H-069): ветка, все изменения которой лежат здесь — кроме
`DOCS_READ_BY_CODE`, — ветка документов, её `verify` — уровня «документы».
Шаблоны: `каталог/` — всё под ним, иначе путь файла целиком."""

DOCS_READ_BY_CODE: tuple[str, ...] = (
    "docs/RUNBOOK.md",
    "docs/accounts/architecture.md",
    "docs/ui/architecture.md",
    "product/item-support.md",
    "product/norms.yaml",
)
"""Пути под `DOCS_PATHS`, которые читает код: `src/`, тесты продукта и
инструменты, которые те запускают (`tools/gen_item_support.py` собирает из
`product/item-support.md` данные `src/`). Это данные продукта, а не документы:
их правку проверяют тесты продукта. `product/norms.yaml` — нормы как данные
(ADR-0020). Полноту сверяет `tests/harness/test_verify_sides.py` одним сканом
кода и тестов продукта (Н16): путь документов, который код читает, обязан быть
здесь, а путь, который код больше не читает, роняет тест."""

DOCS_SKIPPED_STEPS: frozenset[str] = frozenset(
    {
        "контроль фиктивных реализаций",
        "схемы заморожены",
        "справочник предметов актуален",
    }
)
"""Шаги харнесса, которых уровень «документы» не исполняет: они читают только
код (`src/`) и данные из `DOCS_READ_BY_CODE`, а в ветке документов те не
меняются. Перечень исключений, а не включений: новый шаг харнесса исполняется
и в этом уровне, пока его сюда не внесли."""

HARNESS_PATHS: tuple[str, ...] = (
    "tools/",
    ".claude/",
    ".harness/",
    "tests/harness/",
    "tests/runner_copy.py",
    "tests/template_repo.py",
    "AGENTS.md",
)
"""Пути харнесса (H-201): ветка, все изменения которой — здесь или в документах,
получает уровень «харнесс». `tests/runner_copy.py` и `tests/template_repo.py` —
помощники тестов харнесса, тесты продукта их не импортируют. Модуль `tools/` из
`PRODUCT_TOOLS` — стык, а не харнесс."""

HARNESS_TESTS = "tests/harness"
"""Тесты харнесса: их исполняют уровни «документы» и «харнесс», а «продукт»
исполняет всё остальное под `tests/`. Модуль здесь не импортирует `interior`
(граница тестов, сверяет `tests/harness/test_verify_sides.py`); тесты
продуктовых проверок и инструментов — `tests/tools/`."""

LEVEL_BASE_BRANCH = "main"
"""От чего считаются изменённые пути: `merge-base` с этой веткой."""

FULL_FLAG = "--full"

FULL_LEVEL = "полный"
DOCS_LEVEL = "документы"
HARNESS_LEVEL = "харнесс"
PRODUCT_LEVEL = "продукт"
SEAM = "стык"
"""Сторона пути, которую не проверить одной стороной: `LEVEL_FULL_PATHS` и
`PRODUCT_TOOLS`; любой такой путь — полный уровень."""

DOCS_LEVEL_KEY = "docs"
HARNESS_LEVEL_KEY = "harness"
PRODUCT_LEVEL_KEY = "product"
LEVEL_KEYS: dict[str, str] = {
    FULL_LEVEL: FULL_LEVEL,
    DOCS_LEVEL: DOCS_LEVEL_KEY,
    HARNESS_LEVEL: HARNESS_LEVEL_KEY,
    PRODUCT_LEVEL: PRODUCT_LEVEL_KEY,
}
"""Уровень → ключ в записи проверенной вершины (`interior-verified.json`)."""

LEVEL_ONLY: dict[str, str] = {
    DOCS_LEVEL: "документы",
    HARNESS_LEVEL: "харнесс и документы",
    PRODUCT_LEVEL: "продукт и документы",
}
"""Что изменено у ветки каждого неполного уровня — для строк прогона и `verified`."""

LEVEL_SKIPS: dict[str, str] = {
    DOCS_LEVEL: "ruff, mypy, pytest продукта, покрытие, шлюзы",
    HARNESS_LEVEL: "pytest продукта, покрытие, шлюзы",
    PRODUCT_LEVEL: "тесты харнесса",
}
"""Что неполный уровень не исполняет — строка начала прогона."""

LEVEL_SUFFIX: dict[str, str] = {
    DOCS_LEVEL: f"уровень: {DOCS_LEVEL}",
    HARNESS_LEVEL: f"уровень: {HARNESS_LEVEL}; не исполнялись: тесты продукта",
    PRODUCT_LEVEL: f"уровень: {PRODUCT_LEVEL}; не исполнялись: тесты харнесса",
}
"""Хвост итоговой строки неполного уровня: с `FULL_OK` не совпадает никогда."""


class Level(NamedTuple):
    """Уровень прогона `verify`: один из четырёх (`kind`)."""

    kind: str
    reason: str
    """Почему полный, либо от чего считались изменённые пути."""
    changed: tuple[str, ...] = ()

    @property
    def full(self) -> bool:
        return self.kind == FULL_LEVEL

    @property
    def docs(self) -> bool:
        return self.kind == DOCS_LEVEL

    @property
    def harness(self) -> bool:
        return self.kind == HARNESS_LEVEL

    @property
    def product(self) -> bool:
        return self.kind == PRODUCT_LEVEL

    @property
    def runs_product_tests(self) -> bool:
        """Шаг pytest идёт по всем тестам продукта — место полного прогона (H-167)."""
        return self.full or self.product

    def name(self) -> str:
        return self.kind

    def key(self) -> str:
        """Уровень в записи проверенной вершины."""
        return LEVEL_KEYS[self.kind]

    def describe(self) -> str:
        """Строка начала прогона."""
        if self.full:
            return f"уровень verify: {FULL_LEVEL} — {self.reason}"
        shown = ", ".join(self.changed[:3])
        if len(self.changed) > 3:
            shown += f" и ещё {len(self.changed) - 3}"
        return "\n".join(
            (
                f"уровень verify: {self.kind} — {self.reason}",
                f"  изменены только {LEVEL_ONLY[self.kind]}: {shown}",
                f"  не исполняются: {LEVEL_SKIPS[self.kind]}",
            )
        )

    def suffix(self) -> str:
        """Хвост итоговой строки неполного уровня."""
        return LEVEL_SUFFIX[self.kind]


def full_level(reason: str) -> Level:
    return Level(FULL_LEVEL, reason)


def docs_level(paths: Iterable[str], reason: str) -> Level:
    return Level(DOCS_LEVEL, reason, tuple(sorted(set(paths))))


def harness_level(paths: Iterable[str], reason: str) -> Level:
    return Level(HARNESS_LEVEL, reason, tuple(sorted(set(paths))))


def product_level(paths: Iterable[str], reason: str) -> Level:
    return Level(PRODUCT_LEVEL, reason, tuple(sorted(set(paths))))


def _matches(path: str, pattern: str) -> bool:
    return path.startswith(pattern) if pattern.endswith("/") else path == pattern


def side_of(path: str) -> str:
    """Сторона пути: `SEAM`, `DOCS_LEVEL`, `HARNESS_LEVEL` или `PRODUCT_LEVEL`.

    По порядку: стык (`LEVEL_FULL_PATHS`, `PRODUCT_TOOLS`); документ — под
    `DOCS_PATHS` и не в `DOCS_READ_BY_CODE`; харнесс — под `HARNESS_PATHS`;
    всё остальное — продукт (в том числе данные кода из `DOCS_READ_BY_CODE`)."""
    if path in LEVEL_FULL_PATHS or path in {f"tools/{name}" for name in PRODUCT_TOOLS}:
        return SEAM
    if any(_matches(path, pattern) for pattern in DOCS_PATHS) and not any(
        _matches(path, pattern) for pattern in DOCS_READ_BY_CODE
    ):
        return DOCS_LEVEL
    if any(_matches(path, pattern) for pattern in HARNESS_PATHS):
        return HARNESS_LEVEL
    return PRODUCT_LEVEL


def level_of_paths(paths: Iterable[str], reason: str) -> Level:
    """Уровень по изменённым путям — без git.

    Пустой перечень — полный (не от чего считать); путь стыка — полный; и
    харнесс, и продукт — полный; только харнесс (и документы) — «харнесс»;
    только продукт (и документы) — «продукт»; одни документы — «документы»."""
    changed = sorted(set(paths))
    if not changed:
        return full_level(f"{reason}: изменённых путей нет")
    sides = {path: side_of(path) for path in changed}
    seam = [path for path, side in sides.items() if side == SEAM]
    if seam:
        return full_level(f"{reason}: изменён путь стыка {seam[0]}")
    found = set(sides.values())
    if HARNESS_LEVEL in found and PRODUCT_LEVEL in found:
        first_harness = next(path for path, side in sides.items() if side == HARNESS_LEVEL)
        first_product = next(path for path, side in sides.items() if side == PRODUCT_LEVEL)
        return full_level(f"{reason}: и харнесс ({first_harness}), и продукт ({first_product})")
    if HARNESS_LEVEL in found:
        return harness_level(changed, reason)
    if PRODUCT_LEVEL in found:
        return product_level(changed, reason)
    return docs_level(changed, reason)


def foreign_paths(paths: Iterable[str], kind: str) -> list[str]:
    """Пути, которых у ветки уровня `kind` быть не может: стык, чужая сторона.
    Пустой список — все пути своей стороны (или документы)."""
    allowed = {DOCS_LEVEL, kind}
    return [path for path in paths if side_of(path) not in allowed]


def _git_lines(root: Path, *args: str) -> list[str]:
    """Вывод git, разделённый `\\0` (`-z`) или строками; ошибка — `OSError`."""
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise OSError(result.stderr.strip() or f"git {' '.join(args)}: код {result.returncode}")
    separator = "\0" if "-z" in args else "\n"
    return [line for line in result.stdout.split(separator) if line.strip()]


TEST_MODULE_RE = re.compile(r"^tests/(?:.+/)?test_[^/]+\.py$")
"""Путь модуля тестов от корня дерева (читает `tools/card_check.py`)."""


def _is_ancestor(root: Path, older: str, newer: str) -> bool:
    """`older` — предок `newer` (или он сам); читает и `tools/card_check.py`."""
    result = subprocess.run(
        ["git", "merge-base", "--is-ancestor", older, newer],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if result.returncode not in (0, 1):
        raise OSError(f"git merge-base --is-ancestor {older} {newer}: код {result.returncode}")
    return result.returncode == 0


def changed_paths(root: Path, base: str) -> list[str]:
    """Изменённые пути: от `base` до рабочего дерева (коммиты ветки, индекс и
    незакоммиченное — `git diff <base>` сравнивает с рабочим деревом), удалённые
    и переименованные — обоими именами (`--no-renames`), плюс неотслеживаемые
    (`--exclude-standard`: игнорируемое в дерево задачи не входит)."""
    diff = _git_lines(root, "diff", "--name-only", "--no-renames", "-z", base)
    untracked = _git_lines(root, "ls-files", "--others", "--exclude-standard", "-z")
    return sorted({*diff, *untracked})


def main_level(root: Path) -> Level:
    """Уровень на `main` (H-146): `HEAD` — слияние, уровень — по изменениям от
    первого родителя (с рабочим деревом): первый родитель — прежний `main`, его
    проверил прежний прогон. Обычный коммит на `main` — полный."""
    try:
        (line,) = _git_lines(root, "rev-list", "--parents", "-n", "1", "HEAD")
        parents = line.split()[1:]
        if len(parents) < 2:
            return full_level(f"дерево на {LEVEL_BASE_BRANCH}")
        paths = changed_paths(root, parents[0])
    except (OSError, ValueError) as exc:
        return full_level(f"дерево на {LEVEL_BASE_BRANCH} ({exc})")
    return level_of_paths(
        paths,
        f"слияние в {LEVEL_BASE_BRANCH}: от первого родителя {parents[0][:7]}, путей: {len(paths)}",
    )


def select_level(root: Path, *, full: bool) -> Level:
    """Уровень `verify` — машиной, не агентом (H-054, п. 2; H-206).

    Полный: флаг `--full`; дерево на `main` — кроме слияния одной стороны
    (`main_level`); `merge-base` с `main` не найден или git недоступен. Иначе —
    по изменённым путям от `merge-base` с `main` (`level_of_paths`)."""
    if full:
        return full_level(f"флаг {FULL_FLAG}")
    try:
        branch = _git_lines(root, "rev-parse", "--abbrev-ref", "HEAD")
        if branch == [LEVEL_BASE_BRANCH]:
            return main_level(root)
        (base,) = _git_lines(root, "merge-base", "HEAD", LEVEL_BASE_BRANCH)
        paths = changed_paths(root, base)
    except (OSError, ValueError) as exc:
        return full_level(f"merge-base с {LEVEL_BASE_BRANCH} не найден ({exc})")
    return level_of_paths(
        paths, f"от merge-base {base[:7]} с {LEVEL_BASE_BRANCH}, путей: {len(paths)}"
    )


def verify_level(args: list[str], root: Path | None = None) -> Level:
    """Уровень по флагам `verify`: `--full` или ничего. Прочие аргументы — `ValueError`."""
    if args and args != [FULL_FLAG]:
        raise ValueError(f"verify принимает один флаг {FULL_FLAG}, получено: {args}")
    if args:
        return full_level(f"флаг {FULL_FLAG}")
    return select_level(ROOT if root is None else root, full=False)


def verify_steps(level: Level) -> list[Step]:
    """Шаги `verify` уровня: полный — `GROUPS["verify"]` с уровнем у шага pytest
    (после него пишутся длительности); остальные — свои перечни."""
    if level.docs:
        return docs_steps(level)
    if level.harness:
        return harness_steps(level)
    if level.product:
        return product_steps(level)
    steps: list[Step] = []
    for title, cmd in GROUPS["verify"]:
        if isinstance(cmd, Limited) and title == "pytest":
            cmd = Limited(cmd, seconds=cmd.seconds, saves_durations=True, level=level)
        steps.append((title, cmd))
    return steps


HARNESS_PYTEST_TITLE = "pytest, тесты харнесса"
PRODUCT_PYTEST_TITLE = "pytest, тесты продукта"


def _harness_pytest(level: Level) -> Limited:
    """Шаг pytest по `HARNESS_TESTS`: без покрытия — оно меряет продукт. С `-n` —
    берёт блокировку машины, как любой (H-050), — короткую."""
    return Limited(
        ["pytest", *PARALLEL, *TIMEOUT, HARNESS_TESTS],
        seconds=PYTEST_RUN_TIMEOUT_SECONDS,
        level=level,
    )


def docs_steps(level: Level) -> list[Step]:
    """Шаги уровня «документы» (H-069): контроль дерева, тесты харнесса и шаги
    харнесса, кроме `DOCS_SKIPPED_STEPS`. Без ruff, mypy, pytest продукта и
    шага шлюзов: в ветке документов кода нет."""
    harness = [(title, cmd) for title, cmd in HARNESS if title not in DOCS_SKIPPED_STEPS]
    return [*OWN_TREE, (HARNESS_PYTEST_TITLE, _harness_pytest(level)), *harness]


def harness_steps(level: Level) -> list[Step]:
    """Шаги уровня «харнесс» (H-201): контроль дерева, ruff, mypy, тесты харнесса
    и все шаги харнесса. Без pytest продукта и шага шлюзов: шлюзы — тесты
    продукта, их отчёта у прогона нет."""
    return [*OWN_TREE, *LINT, *TYPES, (HARNESS_PYTEST_TITLE, _harness_pytest(level)), *HARNESS]


def product_steps(level: Level) -> list[Step]:
    """Шаги уровня «продукт» (H-206): контроль дерева, ruff, mypy, pytest по
    `tests/` без `HARNESS_TESTS` с порогом покрытия, шлюзы, все шаги харнесса
    (генераторы `--check` среди них). Отличие от полного — только тесты харнесса."""
    pytest_cmd = Limited(
        ["pytest", *PARALLEL, *TIMEOUT, *COVERAGE, *REPORT, f"--ignore={HARNESS_TESTS}"],
        seconds=PYTEST_RUN_TIMEOUT_SECONDS,
        level=level,
    )
    return [*OWN_TREE, *LINT, *TYPES, (PRODUCT_PYTEST_TITLE, pytest_cmd), *GATES, *HARNESS]


class StepTally:
    """Что шаги pytest прогона `run` сняли отбором (H-068): число тестов Blender
    по строке итога pytest (`BLENDER_OFF_RE`). Обнуляет `run` перед шагами,
    пишет `_run_limited_step`, читает итоговая строка."""

    blender_off = 0


TALLY = StepTally()


# --- проверенная вершина: запись для скрипта слияния (H-054, п. 3) --------------------

VERIFIED_FILE = "interior-verified.json"
"""Запись зелёных `verify` по вершинам — в общем каталоге git (`--git-common-dir`):
его видят основное дерево и все worktree, в индекс он не входит. Читает её
`python tasks.py verified <вершина>` — проверка `-VerifiedTip` скрипта слияния."""
VERIFIED_KEEP = 200
VERIFIED_COMMAND = "verified"
VERIFIED_OK = "verify полного уровня зелёный на {sha} ({at}, дерево {tree})"
VERIFIED_UNKNOWN = "на {sha} verify уровня {level}: такого уровня verified не знает"
VERIFIED_NONE = "на {sha} записи о зелёном verify нет"
VERIFIED_SIDE_OK = (
    "verify уровня «{level}» зелёный на {sha} ({at}, дерево {tree}); изменения от"
    " merge-base {base} с main — только {only}, путей: {count}"
)
VERIFIED_SIDE_NOT_ONLY = (
    "на {sha} verify уровня «{level}», но изменения от merge-base {base} с main"
    " не только {only}: {paths} — для слияния нужен полный"
)
VERIFIED_SIDE_EMPTY = "на {sha} verify уровня «{level}», но изменений от merge-base с main нет"
VERIFIED_SIDE_MERGE_OK = (
    "verify уровня «{level}» зелёный на {sha} ({at}, дерево {tree}); слияние в main,"
    " изменения от первого родителя {base} — только {only}, путей: {count}"
)
VERIFIED_SIDE_MERGE_NOT_ONLY = (
    "на {sha} verify уровня «{level}», но изменения слияния от первого родителя {base}"
    " не только {only}: {paths} — нужен полный"
)
VERIFIED_SIDE_NOT_MERGE = (
    "на {sha} verify уровня «{level}», но {sha} уже в main и не слияние: изменений сверх main нет"
)
MERGE_LEVELS_TEXT = (
    "по полному уровню, по уровню «документы» у ветки одних документов, по уровню"
    " «харнесс» у ветки одного харнесса либо по уровню «продукт» у ветки одного продукта"
)
"""Что засчитывает `verified` — одной формулировкой. Её же дословно несут
инструкции, предписывающие `verify` перед слиянием (`MERGE_LEVELS_DOCS`): тест
сверяет и тексты, и то, что `verified` принимает ровно эти четыре уровня (H-145,
H-201, H-206)."""
MERGE_LEVELS_DOCS = (
    "CLAUDE.md",
    "docs/AGENT_PROTOCOL.md",
    ".claude/agents/harness.md",
    ".claude/commands/harness-drain.md",
)
RECORDED_CLEAN = "вершина {sha} (дерево {content}) записана как проверенная (уровень: {level})"
RECORDED_ENOUGH = (
    "; для слияния этого уровня достаточно — `verify --full` не нужен"
    " (скрипт слияния засчитывает вершину " + MERGE_LEVELS_TEXT + ")"
)
RECORDED_DIRTY = (
    "содержимое (дерево {content}) записано как проверенное (уровень: {level}), но в"
    " дереве незакоммиченные изменения — вершина {sha} ещё не засчитана. Следующий шаг:"
    " закоммитить ровно эти изменения, вместе с неотслеживаемыми файлами, — вершина"
    " засчитается без повтора; коммит другого содержимого — повторить"
    " `python tasks.py verify`"
)
RECORDED_DIRTY_MERGE = " — для слияния засчитается уровнем «{level}»"
NOT_RECORDED_CHANGED = (
    "содержимое не записано как проверенное: дерево менялось во время прогона"
    " (было {before}, стало {after}) — повторить `python tasks.py verify`"
)
FULL_NOT_NEEDED_DOCS = (
    "Заблокировано: `verify --full` здесь не нужен — дерево чистое, а изменения ветки от"
    " merge-base {base} с main только документы (путей: {count}). Нужна команда"
    " `python tasks.py verify`: её уровень «документы» скрипт слияния засчитывает так же,"
    " как полный (засчитывается вершина " + MERGE_LEVELS_TEXT + "; H-069, H-145)"
)
FULL_ALREADY_VERIFIED = (
    "Заблокировано: `verify --full` здесь не нужен — содержимое вершины {sha} уже"
    " проверено полным уровнем: {at}, дерево {tree}. `python tasks.py verified {sha}`"
    " засчитает его скрипту слияния без повтора (один полный на одно содержимое, H-145)"
)


def _verified_path(root: Path) -> Path:
    (common,) = _git_lines(root, "rev-parse", "--git-common-dir")
    path = Path(common)
    return (path if path.is_absolute() else root / path) / VERIFIED_FILE


def _read_verified(path: Path, *, strict: bool = False) -> dict[str, Any]:
    """Записи журнала. `strict` — нечитаемый журнал не пустой, а `ValueError`:
    предохранитель называет причину, а не молчит (H-145, Н3)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as exc:
        if strict:
            raise ValueError(f"журнал {path} не читается: {exc}") from exc
        return {}
    tips = data.get("tips") if isinstance(data, dict) else None
    return tips if isinstance(tips, dict) else {}


def record_verified(root: Path, level: Level, before: str | None = None) -> str:
    """Записать зелёный `verify` содержимого дерева; строка для вывода.

    Ключ записи — id дерева git проверенного содержимого (`content_tree`:
    индекс, рабочие файлы и неотслеживаемые), а не sha коммита (H-145):
    коммит ровно проверенного содержимого засчитывается без второго прогона, а
    коммит без неотслеживаемого файла или с лишним даёт другое дерево и не
    засчитывается. `before` — дерево начала прогона: изменилось за прогон —
    проверено не то, что лежит сейчас, запись не делается. Запись хранит
    уровень (`Level.key`); `verified` пересчитывает состав ветки. Git
    недоступен — пустая строка: записывать нечего."""
    try:
        dirty = bool(_git_lines(root, "status", "--porcelain"))
        (sha,) = _git_lines(root, "rev-parse", "HEAD")
        content = content_tree(root)
        path = _verified_path(root)
    except (OSError, ValueError):
        return ""
    if before is not None and before != content:
        return NOT_RECORDED_CHANGED.format(before=before[:7], after=content[:7])
    tips = _read_verified(path)
    tips[content] = {
        "level": level.key(),
        "reason": level.reason,
        "at": datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S"),
        "tree": str(root.resolve()),
        "head": sha,
    }
    kept = dict(sorted(tips.items(), key=lambda pair: str(pair[1].get("at", "")))[-VERIFIED_KEEP:])
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps({"format": 1, "tips": kept}, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    temporary.replace(path)
    return recorded_note(level, sha=sha, content=content, dirty=dirty)


def recorded_note(level: Level, *, sha: str, content: str, dirty: bool) -> str:
    """Строка записи с следующим шагом (H-145): на грязном дереве — закоммитить
    ровно проверенное, и вершина засчитается без повтора; на чистом дереве
    неполного уровня — что для слияния его достаточно."""
    name = level.name()
    if dirty:
        note = RECORDED_DIRTY.format(content=content[:7], level=name, sha=sha[:7])
        return note + RECORDED_DIRTY_MERGE.format(level=name)
    note = RECORDED_CLEAN.format(sha=sha[:7], content=content[:7], level=name)
    return note if level.full else note + RECORDED_ENOUGH


def _git_env_lines(root: Path, env: Mapping[str, str], *args: str) -> list[str]:
    """`_git_lines` с окружением (`GIT_INDEX_FILE` временного индекса)."""
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        env={**os.environ, **env},
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise OSError(result.stderr.strip() or f"git {' '.join(args)}: код {result.returncode}")
    return [line for line in result.stdout.splitlines() if line.strip()]


def content_tree(root: Path) -> str:
    """id дерева git того, что лежит в рабочем дереве: индекс, рабочие файлы и
    неотслеживаемые (игнорируемые — нет, в коммит они не входят) (H-145).

    Чистое дерево — дерево `HEAD`. Иначе — `git add -A` во временную копию
    индекса и `git write-tree`: свой индекс не трогается, объекты пишутся в
    общий каталог git, как у `git stash`. Ошибка git — `OSError`."""
    if not _git_lines(root, "status", "--porcelain"):
        (tree,) = _git_lines(root, "rev-parse", "HEAD^{tree}")
        return tree
    (index,) = _git_lines(root, "rev-parse", "--git-path", "index")
    index_path = Path(index) if Path(index).is_absolute() else root / index
    with tempfile.TemporaryDirectory(prefix="interior-content-") as temporary:
        copy = Path(temporary) / "index"
        if index_path.is_file():
            shutil.copyfile(index_path, copy)
        env = {"GIT_INDEX_FILE": str(copy)}
        _git_env_lines(root, env, "add", "-A", "--", ".")
        (tree,) = _git_env_lines(root, env, "write-tree")
    return tree


def _verified_entry(root: Path, sha: str, tips: Mapping[str, Any]) -> Any:
    """Запись журнала о коммите `sha`: по id его дерева (H-145), прежние
    записи — по самому sha (журнал до H-145 и деревья на старом `tasks.py`)."""
    (tree,) = _git_lines(root, "rev-parse", f"{sha}^{{tree}}")
    entry = tips.get(tree)
    return entry if isinstance(entry, dict) else tips.get(sha)


def full_verify_needless(root: Path) -> str:
    """Причина, по которой `verify --full` в дереве `root` ничего не добавит
    для слияния, — или пустая строка (H-145; читает предохранитель `guard.py`).

    Оба случая — только на чистом дереве: грязное проверяется заново.

    * содержимое `HEAD` уже записано полным уровнем — `FULL_ALREADY_VERIFIED`;
    * изменения от `merge-base` с `main` до `HEAD` — одни документы
      (`level_of_paths`, тот же признак, что у `verified`) —
      `FULL_NOT_NEEDED_DOCS`.

    Ошибка git — `OSError`, нечитаемый журнал — `ValueError`: решает
    вызывающий, причина не глотается."""
    if _git_lines(root, "status", "--porcelain"):
        return ""
    (sha,) = _git_lines(root, "rev-parse", "HEAD")
    tips = _read_verified(_verified_path(root), strict=True)
    entry = _verified_entry(root, sha, tips)
    if isinstance(entry, dict) and entry.get("level") == FULL_LEVEL:
        return FULL_ALREADY_VERIFIED.format(sha=sha[:7], at=entry.get("at"), tree=entry.get("tree"))
    (base,) = _git_lines(root, "merge-base", "HEAD", LEVEL_BASE_BRANCH)
    paths = _git_lines(root, "diff", "--name-only", "--no-renames", "-z", base, "HEAD")
    if level_of_paths(paths, "").docs:
        return FULL_NOT_NEEDED_DOCS.format(base=base[:7], count=len(paths))
    return ""


def verified(root: Path, rev: str) -> tuple[bool, str]:
    """Засчитан ли `rev` скриптом слияния: зелёный `verify` полного уровня либо
    уровня своей стороны — «документы», «харнесс», «продукт» — только если
    изменения `rev` от `merge-base` с `main` (у слияния в `main` — от первого
    родителя) и сейчас пути этой стороны (`foreign_paths`). Состав
    пересчитывается по git правилами этого дерева, записи не доверяется: путь
    мог стать данными кода (`DOCS_READ_BY_CODE`) после записи."""
    try:
        (sha,) = _git_lines(root, "rev-parse", "--verify", f"{rev}^{{commit}}")
        tips = _read_verified(_verified_path(root))
        entry = _verified_entry(root, sha, tips)
    except (OSError, ValueError) as exc:
        return False, f"{rev}: не разрешается ({exc})"
    if not isinstance(entry, dict):
        return False, VERIFIED_NONE.format(sha=sha[:7])
    key = entry.get("level")
    if key == FULL_LEVEL:
        return True, VERIFIED_OK.format(sha=sha[:7], at=entry.get("at"), tree=entry.get("tree"))
    kinds = {value: name for name, value in LEVEL_KEYS.items() if name != FULL_LEVEL}
    if key not in kinds:
        return False, VERIFIED_UNKNOWN.format(sha=sha[:7], level=key)
    return _verified_side(root, sha, entry, kinds[key])


def _shown(paths: list[str]) -> str:
    return ", ".join(paths[:5]) + (f" и ещё {len(paths) - 5}" if len(paths) > 5 else "")


def _verified_side(root: Path, sha: str, entry: Mapping[str, Any], kind: str) -> tuple[bool, str]:
    """Запись неполного уровня `kind` на `sha`: изменения от `merge-base` с `main`
    до `sha` (коммиты, не рабочее дерево) — пути своей стороны и документы;
    вершина уже в `main` — слияние, и так же от первого родителя (H-146)."""
    shown = {"sha": sha[:7], "level": kind, "only": LEVEL_ONLY[kind]}
    found = {"at": entry.get("at"), "tree": entry.get("tree")}
    try:
        (base,) = _git_lines(root, "merge-base", sha, LEVEL_BASE_BRANCH)
        if base == sha:
            (line,) = _git_lines(root, "rev-list", "--parents", "-n", "1", sha)
            parents = line.split()[1:]
            if len(parents) < 2:
                return False, VERIFIED_SIDE_NOT_MERGE.format(**shown)
            first = parents[0]
            paths = _git_lines(root, "diff", "--name-only", "--no-renames", "-z", first, sha)
            other = foreign_paths(paths, kind)
            if not paths or other:
                return False, VERIFIED_SIDE_MERGE_NOT_ONLY.format(
                    **shown, base=first[:7], paths=_shown(other) or "изменений нет"
                )
            return True, VERIFIED_SIDE_MERGE_OK.format(
                **shown, **found, base=first[:7], count=len(paths)
            )
        paths = _git_lines(root, "diff", "--name-only", "--no-renames", "-z", base, sha)
    except (OSError, ValueError) as exc:
        return False, f"на {sha[:7]} merge-base с {LEVEL_BASE_BRANCH} не найден ({exc})"
    if not paths:
        return False, VERIFIED_SIDE_EMPTY.format(**shown)
    other = foreign_paths(paths, kind)
    if other:
        return False, VERIFIED_SIDE_NOT_ONLY.format(**shown, base=base[:7], paths=_shown(other))
    return True, VERIFIED_SIDE_OK.format(**shown, **found, base=base[:7], count=len(paths))


MERGED_FLAG = "--merged"
MAIN_MOVED_ALLOWED: dict[str, tuple[str, ...]] = {
    FULL_LEVEL: (DOCS_LEVEL,),
    HARNESS_LEVEL: (DOCS_LEVEL, PRODUCT_LEVEL),
    PRODUCT_LEVEL: (DOCS_LEVEL, HARNESS_LEVEL),
    DOCS_LEVEL: (),
}
"""Чем вправе уйти `main` после прогона уровня записи, чтобы слияние обошлось
без повтора `verify` на дереве слияния (H-208): документами — после полного
и уровня стороны (документы код не проверяет), чужой стороной — после уровня
стороны (её тесты эта сторона не исполняет, а стык даёт полный). После уровня
«документы» повтор нужен всегда: он дешёв и ловит ссылку на файл, который
`main` переименовал. Стык — повтор всегда."""
MAIN_MOVED_OK = (
    "main ушёл от merge-base {base} с {sha}: путей {count}, все — {allowed}; повтор"
    " verify на дереве слияния не нужен (H-208)"
)
MAIN_MOVED_NOT_ONLY = (
    "main ушёл от merge-base {base} с {sha} не только {allowed}: {paths} — нужен"
    " verify на дереве слияния"
)
MAIN_MOVED_NONE = "main не ушёл от merge-base с {sha}: повторять нечего"


def verified_after_main_move(root: Path, rev: str) -> tuple[bool, str]:
    """`verified` плюс проверка сдвига `main` (H-208): вершина засчитана, и всё,
    что `main` изменил от `merge-base` с ней, — пути из `MAIN_MOVED_ALLOWED`
    уровня записи. Тогда скрипт слияния не повторяет `verify` на дереве
    слияния. Любой другой путь — повтор нужен (уровень выберет `main_level`)."""
    ok, line = verified(root, rev)
    if not ok:
        return ok, line
    try:
        (sha,) = _git_lines(root, "rev-parse", "--verify", f"{rev}^{{commit}}")
        entry = _verified_entry(root, sha, _read_verified(_verified_path(root)))
        (base,) = _git_lines(root, "merge-base", sha, LEVEL_BASE_BRANCH)
        paths = _git_lines(
            root, "diff", "--name-only", "--no-renames", "-z", base, LEVEL_BASE_BRANCH
        )
    except (OSError, ValueError) as exc:
        return False, f"{rev}: сдвиг main не прочесть ({exc})"
    key = entry.get("level") if isinstance(entry, dict) else None
    kind = next((name for name, value in LEVEL_KEYS.items() if value == key), FULL_LEVEL)
    allowed = MAIN_MOVED_ALLOWED[kind]
    shown = {"base": base[:7], "sha": sha[:7], "allowed": " или ".join(allowed) or "ничего"}
    if not paths:
        return True, f"{line}; " + MAIN_MOVED_NONE.format(**shown)
    other = [path for path in paths if side_of(path) not in allowed]
    if other:
        return False, f"{line}; " + MAIN_MOVED_NOT_ONLY.format(**shown, paths=_shown(other))
    return True, f"{line}; " + MAIN_MOVED_OK.format(**shown, count=len(paths))


FULL_OK = "OK: все проверки пройдены"
"""Итог полного прогона. Печатается только когда ни один тест не пропущен из-за
отсутствия каталога реальных данных — иначе итог называет неполноту (H-028) —
и только полным уровнем (H-054): неполный называет неисполненные группы."""


def _tests_word(count: int) -> str:
    tail, two = count % 10, count % 100
    if tail == 1 and two != 11:
        return "тест"
    if tail in (2, 3, 4) and two not in (12, 13, 14):
        return "теста"
    return "тестов"


def final_line(
    summary: Mapping[str, Any] | None, level: Level | None = None, *, blender_off: int = 0
) -> str:
    """Итоговая строка по сводке пропусков шага шлюзов, уровню и снятым тестам
    Blender.

    Шаг pytest снял тесты Blender (`blender_off`, H-068) — итог называет
    исключение (`BLENDER_OFF`) и с `FULL_OK` не совпадает: «OK (не исполнялись:
    тесты Blender (заморожен, ADR-0048))». Хвост неполного уровня — последним.

    Неполный уровень (H-054, H-206) называет, чего не исполнял, и с `FULL_OK` не
    совпадает никогда: «OK (уровень: харнесс; не исполнялись: тесты продукта)».

    Пропуски из-за отсутствия каталога данных целиком — число и причина
    (`INTERIOR_DATA_DIR не задан` либо `каталог из INTERIOR_DATA_DIR не найден`);
    такая строка не совпадает с итогом полного прогона. Частичные пропуски по
    данным (план не принят, эталон не объявлен) итог не меняют: данные есть, и
    они уже показаны разбивкой шага «шлюзы не пропущены».

    Пропуски браузерного стенда (H-058) — так же число и причина: «без
    браузерного стенда: 10 тестов пропущено (INTERIOR_BROWSER задан пустым — …)».
    Код возврата от них не зависит: браузера на сервере и в CI нет законно.
    """
    parts: list[str] = []
    for key, what in (
        ("real_data_absent", "реальных данных"),
        ("browser_bench_absent", "браузерного стенда"),
    ):
        found: dict[str, int] = dict(summary.get(key, {})) if summary else {}
        total = sum(found.values())
        if total:
            reasons = "; ".join(label for label in sorted(found) if found[label])
            parts.append(f"без {what}: {total} {_tests_word(total)} пропущено ({reasons})")
    tail = [BLENDER_OFF] if blender_off else []
    if level is not None and not level.full:
        tail.append(level.suffix())
    suffix = "; ".join(tail)
    if not parts:
        return f"OK ({suffix})" if suffix else FULL_OK
    line = "OK, но " + "; ".join(parts)
    return f"{line}; {suffix}" if suffix else line


def read_skips_summary(root: Path | None = None) -> dict[str, Any] | None:
    """Прочитать и удалить сводку пропусков; нет файла — `None`.

    Удаляется всегда, в том числе при провале прогона: сводка от одного
    запуска не должна окрасить итог следующего.
    """
    path = (ROOT if root is None else root) / SKIPS_SUMMARY
    if not path.is_file():
        return None
    try:
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    finally:
        path.unlink()
    return data


def run_step(title: str, cmd: list[str], env: Mapping[str, str]) -> tuple[int, str]:
    """Код выхода шага-подпроцесса и пометка к имени шага в итоговой строке:
    `предел времени … истёк`, упавшие воркеры и INTERNALERROR из вывода шага,
    истёкшие пределы на тест (H-044) и тесты, на которых процессы умерли
    (H-045), — из записей плагина; пустая — если шаг прошёл без них.

    Шаг pytest с раздачей по воркерам сначала берёт место проверки своего вида
    (H-167, `SlotClaim`; до H-167 — одна блокировка машины H-050): ожидание
    идёт до запуска шага и в его предел не входит; истёкшее ожидание — красный
    шаг с заметкой, называющей держателей. Шаг идёт с числом воркеров места
    (`step_slot`). Шаг внутри внешнего прогона (`OUTER_RUN_VAR`) места не
    берёт."""
    if not isinstance(cmd, Limited):
        return run_echoed(cmd, env), ""
    if not takes_machine_lock(cmd):
        return _run_limited_step(title, cmd, env)
    outer = outer_run_pid()
    if outer is not None:
        print(f"{title}: {NESTED_RUN.format(pid=outer)}", flush=True)
        return _run_limited_step(title, cmd, env)
    settings = slot_settings()
    kind, units, cmd = step_slot(cmd, settings)
    lock = SlotClaim(MACHINE_LOCK, kind, units, settings)
    expired_wait = wait_machine_lock(title, lock)
    if expired_wait:
        return 1, expired_wait
    # Отпускается тем же путём при зелёном, красном шаге и истёкшем пределе:
    # предел завершает дерево шага, а не раннер, держащий блокировку.
    try:
        return _run_limited_step(title, cmd, env)
    finally:
        lock.release()


def run_echoed(cmd: list[str], env: Mapping[str, str]) -> int:
    """Шаг без предела: вывод через насос (`_Pump`) — в консоль целиком и сразу,
    в счёт предупреждений (`WARNED`, H-070). Прежде такой шаг шёл
    `subprocess.call` прямо в консоль, и раннер не видел его строк. Без буфера
    (`UNBUFFERED_VAR`) — иначе вывод скрипта в канал шёл бы блоком в конце шага."""
    child_env = {**env, UNBUFFERED_VAR: "1"}
    proc = subprocess.Popen(
        cmd, cwd=ROOT, env=child_env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    )
    if proc.stdout is None:
        raise RuntimeError("канал вывода шага не открыт")
    pump = _Pump(proc.stdout)
    pump.start()
    try:
        code = proc.wait()
    except BaseException:
        # Как `subprocess.call`: прерванный раннер не оставляет шаг сиротой.
        proc.kill()
        raise
    pump.join(PUMP_JOIN_SECONDS)
    return code


def _run_limited_step(title: str, cmd: Limited, env: Mapping[str, str]) -> tuple[int, str]:
    """Шаг с пределом: потомки шага получают признак вложенного прогона
    (`OUTER_RUN_VAR`) — их `tasks.py` блокировку машины не ждёт."""
    child_env = {**env, OUTER_RUN_VAR: str(os.getpid())}
    code, expired, output = run_watched(cmd, cmd.seconds, cwd=ROOT, env=child_env)
    notes: list[str] = []
    if expired and cmd.seconds is not None:
        note = TIME_LIMIT_EXPIRED.format(limit=limit_text(cmd.seconds))
        print(f"\n{title}: {note}; дерево процессов шага завершено", flush=True)
        notes.append(note)
    records = read_trace(env)
    notes.extend(output.scan.notes(records.running, expired=expired))
    for record in records.timeouts:
        print(f"\n{title}: {TIMEOUT_TRACE_HEADER}\n{record.rstrip()}", flush=True)
        notes.append(record.splitlines()[0].strip())
    if cmd.level is not None:
        TALLY.blender_off += output.blender_off
    if cmd.saves_durations:
        print(save_test_durations(ROOT, complete=code == 0), flush=True)
    elif cmd.level is not None:
        print(DURATIONS_NOT_SAVED_BY_LEVEL.format(level=cmd.level.name()), flush=True)
    return code, "; ".join(notes)


SLOWEST_FIRST = Path("tools") / "pytest_slowest_first.py"
"""Плагин порядка сбора и записи длительностей (H-053), относительно корня
дерева. Загружается по пути, как в `tests/conftest.py`: `tools/` не пакет."""

DURATIONS_PLUGIN_MISSING = "длительности тестов не сохранены: нет плагина {path}"
DURATIONS_NOT_SAVED_BY_LEVEL = (
    "длительности тестов не сохранены: уровень {level} — файл пишет полный прогон"
)
"""Неполный уровень файл длительностей не трогает (H-054): в нём — тесты полного
прогона, по ним порядок раздачи и список `python tasks.py slow` (H-070)."""


def save_test_durations(root: Path, *, complete: bool) -> str:
    """Длительности тестов полного прогона из `TEST_REPORT` дерева `root` — в
    файл порядка следующего прогона; строка для вывода шага. Пишет только
    раннер и только после шага pytest: во время прогона файл неизменен, а шаг
    шлюзов отчёт удалит следом. Выборочный прогон сюда не приходит — его
    команда без `saves_durations`, иначе в файле остались бы только выбранные
    тесты.

    Плагина в дереве нет (подложное дерево теста раннера) — строка об этом, шаг
    не падает: порядок тестов на результат прогона не влияет."""
    path = root / SLOWEST_FIRST
    if not path.is_file():
        return DURATIONS_PLUGIN_MISSING.format(path=SLOWEST_FIRST.as_posix())
    spec = importlib.util.spec_from_file_location("pytest_slowest_first_tasks", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"плагин порядка тестов не загружается: {path}")
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    note: str = plugin.save_durations(root / TEST_REPORT, root, complete=complete)
    return note


def started_content(root: Path) -> str | None:
    """Дерево содержимого в начале прогона — для `record_verified`: запись
    засчитывает то, что проверялось, а не то, что лежит к концу (H-145). Git
    недоступен — `None` и строка: запись тогда сверит только конец."""
    try:
        return content_tree(root)
    except (OSError, ValueError) as exc:
        print(f"дерево содержимого в начале прогона не снято: {exc}", flush=True)
        return None


def run(steps: list[Step], *, level: Level | None = None) -> int:
    """Шаги по порядку и итоговая строка. `level` — у `verify` (H-054): строка
    уровня в начале, уровень в итоге, запись проверенной вершины перед итогом."""
    failed: list[str] = []
    read_skips_summary()  # сводка прерванного прогона — не этого
    TALLY.blender_off = 0
    WARNED.reset()
    run_dir = new_run_dir()
    env = build_env(run_dir=run_dir)
    print(data_dir_note(os.environ), flush=True)
    if level is not None:
        print(level.describe(), flush=True)
    before = started_content(ROOT) if level is not None else None
    try:
        for title, cmd in steps:
            print(f"\n=== {title} ===", flush=True)
            if callable(cmd):
                code, note = cmd(), ""
            else:
                code, note = run_step(title, cmd, env)
            if code != 0:
                failed.append(f"{title} ({note})" if note else title)
    finally:
        # Данные покрытия — артефакт этого прогона: порог уже применён шагом
        # pytest, хранить их незачем, а чужой прогон их не найдёт и так.
        shutil.rmtree(run_dir, ignore_errors=True)
    summary = read_skips_summary()
    if level is not None and not failed and (note := record_verified(ROOT, level, before)):
        print(note, flush=True)
    print("\n" + "=" * 60)
    # Число предупреждений — строкой перед итогом (H-070, п. 4); итог остаётся
    # последней строкой: её читают скрипты волн и тесты раннера.
    print(warnings_line(WARNED.count))
    if failed:
        print("ПРОВАЛ: " + ", ".join(failed))
        return 1
    print(final_line(summary, level, blender_off=TALLY.blender_off))
    return 0


HELP = """Проверки проекта. Единственный критерий готовности задачи — verify.

  verify   ворота качества; уровень — по стороне изменённых путей от merge-base
           с main (H-206): одни документы — «документы», харнесс и документы —
           «харнесс» (без тестов продукта), продукт и документы — «продукт»
           (без тестов харнесса), стык или обе стороны — полный;
           verify --full — полный уровень всегда; предохранитель отказывает,
           если для слияния он ничего не добавит (H-145)
  test     тесты с порогом покрытия ядра в несколько процессов; с аргументами —
           выборочный прогон в один процесс и без порога:
           test tests/domain, test -k door_swing, test -- <args>
  test --blender
           только тесты, запускающие Blender: verify и test их не исполняют
           никогда (заморожен, ADR-0048); путь — INTERIOR_BLENDER_BIN
  bench <модуль *_live.py> [аргументы pytest]
           живой платный замер (переменная заказа INTERIOR_…_BENCH=1): без
           внешнего предела шага и предела на тест, вывод сразу (-s), с
           блокировкой машины; test и test-seq при заказе отказывают (H-080)
  test-seq тот же полный прогон с покрытием, но в один процесс: для разбора
           падения, когда параллельный вывод нечитаем
  lint     формат и линтер
  types    mypy strict за платформу машины и, вне Linux, за linux (CI)
  tree     пакет interior разрешается в src/ этого дерева, не в чужое
  harness  только проверки харнесса
  gen      перегенерировать STATUS.md, schemas/ и product/ergonomics.md
  state    состояние дерева: ветки, несли́тое, сессии, PRD в работе, действия
           владельца и вопросы PRD, несделанные карточки, открытые находки,
           последние записи хендоффа — из git и файлов, не из текста
  worktrees [--apply [--delete-branches]]
           какие worktree уже слиты в main (таблица); --apply убирает их
  slow     долгие тесты по длительностям прошлого полного прогона (H-070):
           список для того, кто ускоряет verify
  check-card <карточка>
           проверка карточки программистом (H-156): тесты изменённых модулей и
           названные в карточке, до 2 процессов pytest, ruff и mypy изменённых
           файлов; без блокировки машины и без засчёта готовности
  verified <вершина> [--merged]
           зелёный ли verify на содержимом вершины — полного уровня либо
           уровня своей стороны у ветки одной стороны (для скрипта слияния);
           --merged — и что main после прогона ушёл только документами или
           другой стороной: повтор на дереве слияния не нужен (H-208)
"""


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    name = sys.argv[1] if len(sys.argv) > 1 else "verify"
    if name in ("help", "--help", "-h"):
        print(HELP)
        return 0
    if name in REPORTS:
        return subprocess.call([*REPORTS[name], *sys.argv[2:]], cwd=ROOT, env=build_env())
    if name == VERIFIED_COMMAND:
        rest = [arg for arg in sys.argv[2:] if arg != MERGED_FLAG]
        if len(rest) != 1:
            print(f"{VERIFIED_COMMAND} ждёт одну вершину\n")
            print(HELP)
            return 2
        check = verified_after_main_move if MERGED_FLAG in sys.argv[2:] else verified
        ok, line = check(ROOT, rest[0])
        print(line)
        return 0 if ok else 1
    if name == BENCH_COMMAND:
        bench_args = sys.argv[2:]
        if bench_args and bench_args[0] == "--":
            bench_args = bench_args[1:]
        try:
            bench = bench_steps(bench_args)
        except ValueError as exc:
            print(f"{exc}\n")
            print(HELP)
            return 2
        return run(bench)
    if name not in GROUPS:
        print(f"неизвестная команда {name!r}\n")
        print(HELP)
        return 2
    # Разделитель `--` допустим, но не обязателен: `test -- tests/domain` и
    # `test tests/domain` — одно и то же.
    args = sys.argv[2:]
    if name == "verify":
        try:
            level = verify_level(args)
        except ValueError as exc:
            print(f"{exc}\n")
            print(HELP)
            return 2
        return run(verify_steps(level), level=level)
    if args and args[0] == "--":
        args = args[1:]
    if (refusal := bench_refusal(name, args, os.environ)) is not None:
        print(refusal)
        return 2
    try:
        steps = steps_for(name, args)
    except ValueError as exc:
        print(f"{exc}\n")
        print(HELP)
        return 2
    return run(steps)


if __name__ == "__main__":
    raise SystemExit(main())
