"""Диспетчер харнесса 3.0: `tools/harness_dispatcher.py` (H-169).

Эпизод: в 2.0 владелец сам открывал координатора каждой волны; автосмена
координатора окнами не стала автономной (ADR-0056, выключена H-149). Здесь —
с подменой запуска сессий, живости процессов и часов (настоящих `claude -p`
в тестах нет):

* каждое событие таблицы «Диспетчер» проекта запускает свою роль;
* предел тимлидов: четвёртый R4D ждёт, места берутся по `ORDER`;
* аренда не даёт второй сессии после перезапуска диспетчера;
* третий сбой — действие владельцу, перезапусков больше нет;
* выход по среде (H-194): отказ API, обрыв сети, лимит — не сбой роли: паузы
  1/5/15 мин, одна проба, другие роли ждут, владельцу одна строка туда и одна
  обратно; законное ожидание роли (замок `main`) — тоже не сбой;
* остановка снимается командой `restart`, а не удалением файла (H-195);
* пауза: новых сессий нет, начатые доходят;
* второй экземпляр выходит сразу;
* статус PRD в работе берётся из несли́той ветки `p/PRD-NNN` (F-253);
* R4D читается с вершины ветки PRD (H-185, F-267): не R4D — тимлид не
  запущен, worktree чист, продакту и владельцу одна запись, повтор — после
  смены вершины или файлов PRD.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]

dispatcher = tool("tools/harness_dispatcher.py")
harness_config = tool("tools/harness_config.py")
main_lock = tool("tools/main_lock.py")
merge_queue = tool("tools/merge_queue.py")
model = tool("tools/prd_model.py")
prd = tool("tools/prd.py")
prd_branches = tool("tools/prd_branches.py")

CLI = "C:/fake/claude.exe"
START = 1_796_900_000.0


class World:
    """Подмена мира диспетчера: PRD, процессы, запуск, ящик продакта, часы."""

    def __init__(self) -> None:
        self.prds: dict[str, Any] = {}
        self.order: list[str] = []
        self.launched: list[tuple[list[str], dict[str, str]]] = []
        self.live: set[int] = set()
        self.next_pid = 1000
        self.started: list[str] = []
        self.messages: list[str] = []
        self.plan = merge_queue.Plan(merge_queue.EMPTY)
        self.clock = START
        self.pids: dict[str, int] = {}
        self.logs: dict[str, Path] = {}
        self.refuse = ""
        """Причина отказа `start_build`; пусто — переход проходит."""
        self.signature = "вершина-1"
        """Отпечаток вершины ветки и файлов PRD (H-185)."""

    def put(
        self,
        number: str,
        status: str,
        *,
        stage: str = "",
        launch: str = "",
        autodeploy: str = "нет",
    ) -> None:
        self.prds[number] = dispatcher.PrdView(
            number, f"Название {number}", status, stage, launch, autodeploy
        )
        if number not in self.order:
            self.order.append(number)

    def snapshot(self) -> Any:
        return dispatcher.Snapshot(dict(self.prds), tuple(self.order))

    def launch(self, command: list[str], env: Mapping[str, str], cwd: Path, log: Path) -> int:
        self.next_pid += 1
        self.live.add(self.next_pid)
        self.launched.append((command, dict(env)))
        # Отметка запуска — как у `launch_detached`: причина выхода читается после неё.
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(f"\n{dispatcher.LAUNCH_MARK}{self.clock:.0f} {command[0]}\n")
        self.pids[log.stem] = self.next_pid
        self.logs[log.stem] = log
        return self.next_pid

    def exit(self, key: str, output: str) -> None:
        """Сессия аренды `key` напечатала `output` и завершилась."""
        self.live.discard(self.pids[key])
        with self.logs[key].open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(output + "\n")

    def start_build(self, number: str) -> None:
        if self.refuse:
            raise prd.PrdError(self.refuse)
        self.started.append(number)
        self.put(number, model.IN_PROGRESS, launch="сразу")

    def deps(self) -> Any:
        return dispatcher.Deps(
            snapshot=self.snapshot,
            plan=lambda day: self.plan,
            launch=self.launch,
            alive=lambda pid: pid in self.live,
            start_build=self.start_build,
            notify=self.messages.append,
            cli=lambda: CLI,
            now=lambda: self.clock,
            build_signature=lambda number: self.signature,
        )

    def roles(self) -> list[tuple[str, str]]:
        """(роль, HARNESS_PRD) запущенных сессий по порядку."""
        return [(env[model.ROLE_ENV], env[dispatcher.PRD_ENV]) for _, env in self.launched]

    def kill_all(self) -> None:
        self.live.clear()


@pytest.fixture
def root(tmp_path: Path) -> Path:
    tree = tmp_path / "repo"
    (tree / ".harness").mkdir(parents=True)
    shutil.copy(ROOT / ".harness" / "config.toml", tree / ".harness" / "config.toml")
    return tree


def _dispatcher(root: Path, world: World) -> Any:
    settings = harness_config.load(root).harness3_settings()
    return dispatcher.Dispatcher(root, settings, world.deps())


def _settings(root: Path) -> Any:
    return harness_config.load(root).harness3_settings()


def _entry(number: str) -> Any:
    return merge_queue.Entry(number, f"p/{number}", "abc1234", "2026-12-10", 1)


# --- события -> роли ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "stage", "launch", "autodeploy", "role", "kind"),
    [
        (model.IDEA, "проверка", "", "нет", "teamlead", dispatcher.DESIGN),
        (model.R4D, "", "сразу", "нет", "teamlead", dispatcher.BUILD),
        (model.IN_PROGRESS, "", "сразу", "нет", "teamlead", dispatcher.BUILD),
        (model.QA, "", "сразу", "нет", "tester", dispatcher.TEST),
        (model.READY, "", "сразу", "да", "scm", dispatcher.DEPLOY),
    ],
)
def test_each_event_starts_its_role(
    root: Path, status: str, stage: str, launch: str, autodeploy: str, role: str, kind: str
) -> None:
    world = World()
    world.put("PRD-001", status, stage=stage, launch=launch, autodeploy=autodeploy)
    world.plan = merge_queue.Plan(merge_queue.CHECK, (_entry("PRD-001"),), "q/2026-12-10-001")
    _dispatcher(root, world).step()

    assert world.roles() == [(role, "PRD-001")]
    command, _ = world.launched[0]
    config = _settings(root).roles[role]
    assert command[0] == CLI
    assert command[command.index("--agent") + 1] == role
    assert command[command.index("--model") + 1] == config.model
    assert command[command.index("--permission-mode") + 1] == "auto"
    # Текст задания — после `-p`, а не за `--add-dir` (тот берёт несколько каталогов).
    assert command[-2] == "-p"
    assert command.index("--add-dir") < command.index("-p")
    lease = dispatcher.read_leases(dispatcher.Paths.of(root, _settings(root)).leases)
    assert [(lease.role, lease.kind) for lease in lease.values()] == [(role, kind)]
    assert world.started == (["PRD-001"] if status == model.R4D else [])


def test_no_session_without_an_event(root: Path) -> None:
    world = World()
    world.put("PRD-001", model.IDEA, stage="черновик")
    world.put("PRD-002", model.R4D, launch="ждать")
    world.put("PRD-003", model.READY, autodeploy="нет")
    world.put("PRD-004", model.QA)
    world.plan = merge_queue.Plan(merge_queue.WAIT)
    _dispatcher(root, world).step()
    assert world.launched == []


def test_queue_waits_while_deploy_runs_and_deploy_waits_for_tester(root: Path) -> None:
    world = World()
    world.put("PRD-001", model.READY, autodeploy="да")
    world.put("PRD-002", model.QA)
    world.plan = merge_queue.Plan(merge_queue.CHECK, (_entry("PRD-002"),), "q/x")
    _dispatcher(root, world).step()
    assert world.roles() == [("scm", "PRD-001")]

    world.launched.clear()
    _dispatcher(root, world).step()
    assert world.launched == [], "при живом SCM тестировщик не запускается"


# --- предел тимлидов -----------------------------------------------------------------


def test_fourth_r4d_waits_and_places_go_by_order(root: Path) -> None:
    world = World()
    for number in ("PRD-004", "PRD-002", "PRD-003", "PRD-001"):
        world.put(number, model.R4D, launch="сразу")
    assert _settings(root).max_teamleads == 3
    log = _dispatcher(root, world).step()
    assert world.started == ["PRD-004", "PRD-002", "PRD-003"]
    assert any("PRD-001: R4D ждёт места тимлида" in line for line in log)

    # Пока три тимлида живы, четвёртый ждёт и на следующем опросе.
    _dispatcher(root, world).step()
    assert world.started == ["PRD-004", "PRD-002", "PRD-003"]

    # PRD-002 сдан в QA, тимлид завершился — место освободилось.
    pids = {env[dispatcher.PRD_ENV]: 1001 + i for i, (_, env) in enumerate(world.launched)}
    world.live.discard(pids["PRD-002"])
    world.put("PRD-002", model.QA)
    _dispatcher(root, world).step()
    assert world.started == ["PRD-004", "PRD-002", "PRD-003", "PRD-001"]


# --- аренда ---------------------------------------------------------------------------


def test_lease_keeps_a_second_session_away_after_dispatcher_restart(root: Path) -> None:
    world = World()
    world.put("PRD-001", model.IDEA, stage="проверка")
    world.put("PRD-002", model.R4D, launch="сразу")
    _dispatcher(root, world).step()
    assert len(world.launched) == 2

    # Новый процесс диспетчера: в памяти ничего, аренды — на диске.
    fresh = _dispatcher(root, world)
    fresh.step()
    fresh.step()
    assert len(world.launched) == 2
    assert world.started == ["PRD-002"]


# --- сбои -----------------------------------------------------------------------------


def test_dead_session_is_restarted_and_the_third_failure_goes_to_the_owner(root: Path) -> None:
    world = World()
    world.put("PRD-001", model.IN_PROGRESS, launch="сразу")
    paths = dispatcher.Paths.of(root, _settings(root))
    _dispatcher(root, world).step()
    assert len(world.launched) == 1

    for failure in (1, 2):
        world.kill_all()
        world.clock += 60
        _dispatcher(root, world).step()
        assert len(world.launched) == 1 + failure, f"сбой {failure} — перезапуск"
        assert world.launched[-1] == world.launched[0]

    world.kill_all()
    log = _dispatcher(root, world).step()
    assert len(world.launched) == 3, "третий сбой — без перезапуска"
    assert any(line.startswith("действие владельцу: PRD-001") for line in log)
    actions = (paths.home / dispatcher.OWNER_ACTIONS_NAME).read_text(encoding="utf-8")
    record = json.loads(actions.splitlines()[0])
    assert record["prds"] == ["PRD-001"]
    assert record["role"] == "teamlead"
    # Строка владельцу называет команду снятия остановки дословно (H-195, п. 2).
    assert "python tools/harness_dispatcher.py restart PRD-001.teamlead" in record["text"]
    assert any("действие владельцу" in message for message in world.messages)
    assert "restart PRD-001.teamlead" in "\n".join(dispatcher.status_lines(root, alive=_dead))

    _dispatcher(root, world).step()
    assert len(world.launched) == 3, "остановленная аренда не перезапускается"
    assert len(actions.splitlines()) == 1

    # Владелец сдвинул статус — аренда снята, работа идёт заново.
    world.put("PRD-001", model.QA)
    _dispatcher(root, world).step()
    assert dispatcher.read_leases(paths.leases) == {}


def _dead(_pid: int) -> bool:
    return False


# --- среда и ожидание — не сбой роли (H-194) -------------------------------------------

HTTP_403 = (
    "API Error: Request blocked before it reached Anthropic's API (HTTP 403) · the network "
    "this request came from isn't allowed: usually an unsupported region, or a VPN"
)
ENV_SAMPLES = (
    HTTP_403,
    'API Error: 429 {"type":"error","error":{"type":"rate_limit_error","message":"exceeded"}}',
    'API Error: 500 {"type":"error","error":{"type":"api_error","message":"Internal error"}}',
    'API Error: 529 {"type":"error","error":{"type":"overloaded_error","message":"Overloaded"}}',
    "API Error: Can't reach the API server — check your internet or DNS (ENOTFOUND)",
    "API Error: Connection error. (ECONNRESET)",
    "You've hit your usage limit. Your limit will reset at 3pm (Europe/Moscow).",
)
"""Образцы строк отказа среды из журналов запуска (F-274, 15–16.12.2026) и Claude Code."""

ROLE_SAMPLES = (
    "Traceback (most recent call last):\n  File \"tools/prd.py\"\nKeyError: 'status'",
    "PRD-015 переведён в QA: обе карточки приняты.",
    'SessionEnd hook ["${CLAUDE_PLUGIN_ROOT}/scripts/te-hook"] failed: Hook cancelled',
    "Background tasks still running 10m after the last turn; stopping them.",
)
WAIT_SAMPLES = (
    "PRD-015: QA, стоп — ждёт замка main",
    "ждать: замок main держит слияние H-197 (pid 4242, с 2026-12-16 10:00)",
    "PRD-015: QA, стоп — main сдвинулся за время прогона (документы PRD-028), нужен новый заход",
)


def test_exit_cause_tells_environment_and_waiting_from_a_role_failure() -> None:
    for sample in ENV_SAMPLES:
        assert dispatcher.exit_cause(sample) == (dispatcher.EXIT_ENV, sample.strip()), sample
    for sample in ROLE_SAMPLES:
        assert dispatcher.exit_cause(sample) is None, sample
    for sample in WAIT_SAMPLES:
        assert dispatcher.exit_cause(sample) == (dispatcher.EXIT_WAIT, sample), sample
    # Решает последняя строка с признаком: роль поработала, потом умерла на запросе.
    assert dispatcher.exit_cause(ROLE_SAMPLES[1] + "\n\n" + HTTP_403)[0] == dispatcher.EXIT_ENV
    assert dispatcher.exit_cause(HTTP_403 + "\n" + WAIT_SAMPLES[0])[0] == dispatcher.EXIT_WAIT


def test_last_run_output_takes_the_tail_after_the_last_launch_mark(tmp_path: Path) -> None:
    log = tmp_path / "PRD-001.teamlead.log"
    log.write_text(
        f"\n{dispatcher.LAUNCH_MARK}1 claude\nстарый итог\n"
        f"\n{dispatcher.LAUNCH_MARK}2 claude\n{HTTP_403}\n",
        encoding="utf-8",
    )
    assert dispatcher.last_run_output(log).strip() == HTTP_403
    assert dispatcher.last_run_output(tmp_path / "нет.log") == ""


def test_environment_exit_waits_with_growing_pauses_instead_of_counting_failures(
    root: Path,
) -> None:
    world = World()
    world.put("PRD-001", model.IN_PROGRESS, launch="сразу")
    world.put("PRD-002", model.IDEA, stage="проверка")
    paths = dispatcher.Paths.of(root, _settings(root))
    _dispatcher(root, world).step()
    assert len(world.launched) == 2

    def leases() -> dict[str, Any]:
        found: dict[str, Any] = dispatcher.read_leases(paths.leases)
        return found

    def down_messages() -> list[str]:
        return [m for m in world.messages if m.startswith("среда недоступна с ")]

    # Обе сессии вышли с 403: не сбой, одна строка владельцу, повтор через минуту.
    for key in ("PRD-001.teamlead", "PRD-002.teamlead"):
        world.exit(key, HTTP_403)
    world.clock += 1
    log = _dispatcher(root, world).step()
    assert all(lease.failures == 0 and not lease.stopped for lease in leases().values())
    assert all(lease.env_down for lease in leases().values())
    assert dispatcher.read_env_state(paths.home).retry_at == world.clock + 60
    assert len(world.launched) == 2 and len(down_messages()) == 1
    assert HTTP_403[:40] in down_messages()[0]
    assert any("выход по среде" in line for line in log)

    # До срока — ничего; в срок — одна проба, вторая роль ждёт.
    world.clock += 30
    assert "следующая попытка в" in " ".join(_dispatcher(root, world).step())
    assert len(world.launched) == 2
    world.clock += 31
    _dispatcher(root, world).step()
    assert len(world.launched) == 3 and world.roles()[-1] == ("teamlead", "PRD-001")

    # Проба снова 403 — пауза 5, затем 15 минут на всю среду: вторая аренда не
    # пробует следом; счётчик сбоев по-прежнему 0.
    for minutes in (5, 15):
        world.exit("PRD-001.teamlead", HTTP_403)
        world.clock += 1
        _dispatcher(root, world).step()
        assert dispatcher.read_env_state(paths.home).retry_at == world.clock + minutes * 60
        assert all(lease.failures == 0 for lease in leases().values())
        assert "ждёт среду с" in "\n".join(dispatcher.status_lines(root, alive=_dead))
        world.clock += minutes * 60
        _dispatcher(root, world).step()
        assert world.roles()[-1] == ("teamlead", "PRD-001")
    assert len(world.launched) == 5 and len(down_messages()) == 1

    # Проба сдала работу — среда вернулась: одна строка, вторая роль перезапущена сразу.
    world.put("PRD-001", model.QA)
    world.exit("PRD-001.teamlead", "PRD-001: QA")
    world.clock += 1
    _dispatcher(root, world).step()
    assert world.messages.count("среда вернулась") == 1
    assert world.roles()[-1] == ("teamlead", "PRD-002")
    assert not leases()["PRD-002.teamlead"].env_down
    assert not (paths.home / dispatcher.ENV_NAME).exists()
    _dispatcher(root, world).step()
    assert world.messages.count("среда вернулась") == 1, "без повторов на каждый проход"


def test_waiting_for_the_main_lock_is_not_a_failure_and_repeats_after_release(
    root: Path,
) -> None:
    world = World()
    world.put("PRD-001", model.QA)
    world.plan = merge_queue.Plan(merge_queue.CHECK, (_entry("PRD-001"),), "q/x")
    paths = dispatcher.Paths.of(root, _settings(root))
    _dispatcher(root, world).step()
    assert world.roles() == [("tester", "PRD-001")]

    holder = main_lock.Holder("merge-branch", 4242, "2026-12-16 10:00", branch="h/197")
    for _ in range(3):
        world.exit(dispatcher.QUEUE_KEY, "PRD-001: QA, стоп — ждёт замка main")
        world.plan = merge_queue.Plan(merge_queue.WAIT, holder=holder)
        world.clock += 60
        log = _dispatcher(root, world).step()
        assert any("роль ждёт" in line for line in log)
        assert dispatcher.read_leases(paths.leases) == {}, "аренда снята без счёта сбоев"
        assert not (paths.home / dispatcher.OWNER_ACTIONS_NAME).exists()
        assert len(world.launched) == 1, "при занятом замке тестировщик не запускается"
        # Замок свободен — новый заход от свежего плана очереди.
        world.plan = merge_queue.Plan(merge_queue.CHECK, (_entry("PRD-001"),), "q/x")
        _dispatcher(root, world).step()
        assert world.roles()[-1] == ("tester", "PRD-001")
        world.launched.pop()
    assert world.messages == []


# --- снятие остановки командой (H-195) --------------------------------------------------


def _stopped_lease(key: str = "PRD-001.teamlead", pid: int = 0) -> Any:
    return dispatcher.Lease(
        key=key,
        role="teamlead",
        kind=dispatcher.BUILD,
        prds=["PRD-001"],
        prompt="PRD-001: реализация",
        pid=pid,
        started=START,
        states={"PRD-001": model.IN_PROGRESS},
        failures=3,
        stopped=True,
    )


def test_restart_lifts_a_stopped_lease_and_wakes_the_dispatcher(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    paths = dispatcher.Paths.of(root, _settings(root))
    dispatcher.write_lease(paths.leases, _stopped_lease())
    assert dispatcher.main(["--root", str(root), "restart", "PRD-001.teamlead"]) == 0
    lease = dispatcher.read_leases(paths.leases)["PRD-001.teamlead"]
    assert not lease.stopped and lease.failures == 0
    record = json.loads(
        (paths.home / dispatcher.OWNER_ACTIONS_NAME).read_text(encoding="utf-8").splitlines()[-1]
    )
    assert record["kind"] == dispatcher.ACTION_RESTART and record["key"] == "PRD-001.teamlead"
    assert record["text"].startswith("остановка снята: ")
    journal = (paths.home / dispatcher.SERVER_LOG_NAME).read_text(encoding="utf-8")
    assert "PRD-001.teamlead: остановка снята: " in journal
    assert paths.poke.exists(), "толчок диспетчеру"
    assert "остановка снята" in capsys.readouterr().out

    world = World()
    world.put("PRD-001", model.IN_PROGRESS, launch="сразу")
    log = _dispatcher(root, world).step()
    assert world.roles() == [("teamlead", "PRD-001")]
    assert any("перезапуск" in line for line in log)


def test_restart_refuses_a_live_lease_and_an_unknown_key(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    paths = dispatcher.Paths.of(root, _settings(root))
    live = _stopped_lease(pid=os.getpid())
    live.stopped = False
    live.failures = 1
    dispatcher.write_lease(paths.leases, live)
    for key in ("PRD-001.teamlead", "PRD-999.teamlead"):
        assert dispatcher.main(["--root", str(root), "restart", key]) == 1
        assert capsys.readouterr().err.startswith("отказ: ")
    assert dispatcher.read_leases(paths.leases)["PRD-001.teamlead"] == live
    assert not (paths.home / dispatcher.OWNER_ACTIONS_NAME).exists()
    assert not paths.poke.exists()


# --- пауза ----------------------------------------------------------------------------


def test_pause_starts_nothing_new_and_lets_running_sessions_finish(root: Path) -> None:
    world = World()
    world.put("PRD-001", model.IDEA, stage="проверка")
    _dispatcher(root, world).step()
    assert dispatcher.main(["--root", str(root), "pause"]) == 0

    world.put("PRD-002", model.R4D, launch="сразу")
    log = _dispatcher(root, world).step()
    assert len(world.launched) == 1
    assert world.started == []
    assert world.live == {1001}, "начатая сессия не тронута"
    assert any(line.startswith("пауза") for line in log)

    world.kill_all()
    _dispatcher(root, world).step()
    assert len(world.launched) == 1, "и перезапуска в паузе нет"

    assert dispatcher.main(["--root", str(root), "resume"]) == 0
    _dispatcher(root, world).step()
    assert world.roles() == [
        ("teamlead", "PRD-001"),
        ("teamlead", "PRD-001"),
        ("teamlead", "PRD-002"),
    ]


# --- один экземпляр -------------------------------------------------------------------


def test_second_instance_exits_at_once(root: Path) -> None:
    paths = dispatcher.Paths.of(root, _settings(root))
    held = dispatcher.InstanceLock(paths.home / dispatcher.LOCK_NAME)
    assert held.acquire()
    try:
        calls: list[str] = []

        def boom() -> Any:
            calls.append("snapshot")
            raise AssertionError("второй экземпляр не опрашивает")

        world = World()
        deps = world.deps()
        deps.snapshot = boom
        lines: list[str] = []
        assert dispatcher.run(root, once=True, deps=deps, out=lines.append) == 3
        assert calls == []
        assert "уже запущен" in lines[0]

        done = subprocess.run(
            [
                sys.executable,
                str(ROOT / "tools" / "harness_dispatcher.py"),
                "--root",
                str(root),
                "run",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            timeout=60,
            check=False,
        )
        assert done.returncode == dispatcher.EXIT_BUSY, done.stderr
    finally:
        held.release()

    world = World()
    assert dispatcher.run(root, once=True, deps=world.deps(), out=lambda _: None) == 0


# --- статус из ветки PRD ----------------------------------------------------------------


IDENTITY = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t",
}


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        env={**os.environ, **IDENTITY},
        check=True,
    )


def test_r4d_start_moves_the_status_in_the_prd_branch_not_in_the_tree(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in IDENTITY.items():
        monkeypatch.setenv(name, value)
    _git(root, "init", "-q", "-b", "main")
    (root / "prd").mkdir()
    (root / "prd" / "ORDER").write_text("# порядок\n", encoding="utf-8", newline="\n")
    (root / ".gitignore").write_text(".claude/board/\n", encoding="utf-8", newline="\n")
    folder = prd.new(root, "Смета", "продукт", reserve=lambda: "PRD-001", today=date(2026, 12, 9))
    prd_path = folder / model.PRD_FILE
    text = prd_path.read_text(encoding="utf-8")
    for name, value in (
        (model.F_LAUNCH, "сразу"),
        (model.F_AUTODEPLOY, "нет"),
        (model.F_PROBLEM, "Заказчик не видит итог закупки"),
        (model.F_STORY, "Открываю проект и вижу смету"),
        (model.F_APPROVAL, "2026-12-09, «делаем»"),
        (model.F_STATUS, "R4D (2026-12-09)"),
    ):
        text = model.set_line(text, name, value)
    text = text.replace(
        "| --- | --- | --- |\n", "| --- | --- | --- |\n| смета видна | тест | так |\n", 1
    )
    prd_path.write_text(text, encoding="utf-8", newline="\n")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "init")

    wt = dispatcher.start_build(root, "PRD-001")

    assert wt == root.parent / f"{root.name}-wt-PRD-001"
    clean = subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain"], capture_output=True, text=True
    )
    assert clean.stdout == "", "основное дерево не тронуто"
    assert model.parse_prd(prd_path.read_text(encoding="utf-8")).status == model.R4D
    in_branch = model.parse_prd(
        (wt / "prd" / folder.name / model.PRD_FILE).read_text(encoding="utf-8")
    )
    assert in_branch.status == model.IN_PROGRESS
    dirty = subprocess.run(
        ["git", "-C", str(wt), "status", "--porcelain"], capture_output=True, text=True
    )
    assert dirty.stdout == "", "переход закоммичен в ветке"
    assert dispatcher.read_snapshot(root).prds["PRD-001"].status == model.IN_PROGRESS


# --- H-185: R4D читается с вершины ветки, отказ не повторяется ---------------------------


def _prd_in_main(root: Path, status: str) -> Path:
    (root / "prd").mkdir()
    (root / "prd" / "ORDER").write_text("# порядок\n", encoding="utf-8", newline="\n")
    (root / ".gitignore").write_text(".claude/board/\n", encoding="utf-8", newline="\n")
    folder: Path = prd.new(
        root, "Смета", "продукт", reserve=lambda: "PRD-001", today=date(2026, 12, 9)
    )
    prd_path = folder / model.PRD_FILE
    text = prd_path.read_text(encoding="utf-8")
    for name, value in (
        (model.F_LAUNCH, "сразу"),
        (model.F_AUTODEPLOY, "нет"),
        (model.F_PROBLEM, "Заказчик не видит итог закупки"),
        (model.F_STORY, "Открываю проект и вижу смету"),
        (model.F_APPROVAL, "2026-12-09, «делаем»"),
        (model.F_STATUS, f"{status} (2026-12-09)"),
    ):
        text = model.set_line(text, name, value)
    text = text.replace(
        "| --- | --- | --- |\n", "| --- | --- | --- |\n| смета видна | тест | так |\n", 1
    )
    prd_path.write_text(text, encoding="utf-8", newline="\n")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "init")
    return folder


def test_start_build_refuses_r4d_only_in_working_files_and_leaves_the_worktree_clean(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in IDENTITY.items():
        monkeypatch.setenv(name, value)
    _git(root, "init", "-q", "-b", "main")
    folder = _prd_in_main(root, model.IDEA)
    wt = prd_branches.ensure_worktree(root, "PRD-001", "main", None)
    prd_path = wt / "prd" / folder.name / model.PRD_FILE
    text = model.set_line(prd_path.read_text(encoding="utf-8"), model.F_STATUS, "R4D (2026-12-10)")
    prd_path.write_text(text, encoding="utf-8", newline="\n")
    journal_before = (wt / "prd" / folder.name / model.JOURNAL_FILE).read_bytes()
    tip = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "p/PRD-001"], capture_output=True, text=True
    ).stdout.strip()

    with pytest.raises(prd.PrdError, match="не R4D"):
        dispatcher.start_build(root, "PRD-001")

    assert (wt / "prd" / folder.name / model.JOURNAL_FILE).read_bytes() == journal_before
    assert prd_path.read_text(encoding="utf-8") == text, "worktree не изменён"
    after = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "p/PRD-001"], capture_output=True, text=True
    ).stdout.strip()
    assert after == tip, "коммитов в ветке не прибавилось"


def test_refused_start_is_reported_once_until_the_branch_or_files_change(root: Path) -> None:
    world = World()
    world.put("PRD-001", model.R4D, launch="сразу")
    world.refuse = "в вершине p/PRD-001 — IDEA (черновик), не R4D"
    run = _dispatcher(root, world)

    for _ in range(10):
        run.step()

    assert world.launched == [] and world.started == []
    assert len(world.messages) == 1 and "не R4D" in world.messages[0]
    home = dispatcher.Paths.of(root, _settings(root)).home
    actions = (home / dispatcher.OWNER_ACTIONS_NAME).read_text(encoding="utf-8")
    records = [json.loads(line) for line in actions.splitlines()]
    assert [r["kind"] for r in records] == [dispatcher.ACTION_BUILD_REFUSED]

    world.signature = "вершина-2"
    run.step()
    assert len(world.messages) == 2, "смена вершины или файлов — новая попытка"

    world.refuse = ""
    world.signature = "вершина-3"
    run.step()
    assert world.started == ["PRD-001"] and len(world.launched) == 1


def test_role_session_does_not_inherit_the_product_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Эпизод 17.12.2026: `ANTHROPIC_API_KEY` машины (ключ Caila для продукта)
    уходил в `claude -p` роли, и та падала с «Invalid API key». Роль получает
    окружение диспетчера без него, но со своими переменными."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "caila-key")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "token")
    monkeypatch.setenv("INTERIOR_DATA_DIR", "C:/data")
    env = dispatcher.role_environment({model.ROLE_ENV: "tester"})
    assert "ANTHROPIC_API_KEY" not in env and "ANTHROPIC_AUTH_TOKEN" not in env
    assert env["INTERIOR_DATA_DIR"] == "C:/data" and env[model.ROLE_ENV] == "tester"
