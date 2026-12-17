"""Ответ с доски снимает блок сессии (H-143): хук `Stop`, `PermissionRequest`, сервер.

Каждый сценарий — на временном дереве со своими настройками `.harness/config.toml`
(каталог доски `var/desk`); доска, ящики и сервер дерева проекта не трогаются.
Время и сон хука подменены: тест не ждёт предела, а сообщение «приходит» во время
сна — так же, как его кладёт сервер доски, пока хук опрашивает ящик.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / "hooks"))

board = tool("tools/board.py")
unblock = tool("tools/board_unblock.py")
mailbox = tool("tools/agent_mailbox.py")
board_hook = tool("tools/hooks/board_hook.py")
server_mod = tool("tools/board_server.py")
agents = tool("tools/board_sections/agents.py")

SESSION = "11111111-2222-3333-4444-555555555555"
AGENT = "a5d81c23f8e4b7517"
TOKEN = "token-for-tests"

CONFIG = """[docs]
roadmap = "product/roadmap.md"
tasks = "tasks"
handoff = "docs/handoff"
findings = "docs/FINDINGS.md"
ideas = "docs/harness-ideas.md"
backlogs = []

[registry]
dir = "docs/decisions"
stale_days = 7

[board]
dir = "var/desk"
serve_port = 49257
theme_files = []

[git]
implementation_commit = "tools/commit_re.py:COMMIT_TASK_RE"
"""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    _write(root / ".harness" / "config.toml", CONFIG)
    _write(root / "var" / "desk" / "board.html", "<html><head></head></html>")
    return root


@pytest.fixture
def desk(tree: Path) -> Any:
    instance = board.Board(base=tree / "var" / "desk", root=tree)
    instance.register(SESSION)
    return instance


@pytest.fixture
def projects(tmp_path: Path) -> Path:
    directory = tmp_path / "projects" / "C--repo"
    record = {"type": "user", "entrypoint": "claude-vscode", "sessionId": SESSION}
    _write(directory / f"{SESSION}.jsonl", json.dumps(record) + "\n")
    return directory


class FakeTime:
    """Часы и сон хука: сон двигает часы и исполняет то, что «случилось» за шаг."""

    def __init__(self) -> None:
        self.now = 1_000_000.0
        self.steps: list[Callable[[], None]] = []
        self.slept = 0

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        self.slept += 1
        if self.steps:
            self.steps.pop(0)()


def _box(desk: Any) -> Path:
    return Path(desk.base) / "mailbox"


def _flag(desk: Any, key: str = "") -> dict[str, object] | None:
    record = desk.session_record(SESSION)
    return board.waiting_of(record).get(key) if record else None


def _stop(desk: Any, fake: FakeTime, **kwargs: Any) -> Any:
    return unblock.stop_wait(
        desk,
        _box(desk),
        {"hook_event_name": "Stop", "session_id": SESSION},
        seconds=kwargs.pop("seconds", 30),
        poll=1.0,
        clock=fake.clock,
        sleep=fake.sleep,
        alive=kwargs.pop("alive", lambda: True),
        **kwargs,
    )


# --- хук Stop -------------------------------------------------------------------------


def test_stop_without_declaration_is_an_ordinary_stop(desk: Any) -> None:
    fake = FakeTime()
    assert _stop(desk, fake) is None
    assert fake.slept == 0 and _flag(desk) is None


def test_answer_from_board_continues_the_turn(tree: Path, desk: Any, projects: Path) -> None:
    unblock.declare(desk, SESSION, "Q-042", "порядок волн")
    fake = FakeTime()
    seen: list[dict[str, object] | None] = []

    def owner_answers() -> None:
        flag = _flag(desk)
        seen.append(flag)
        assert flag is not None
        unblock.answer(
            desk,
            tree,
            desk.base,
            SESSION,
            None,
            str(flag["wait_id"]),
            text="Сначала волна 2",
            projects_dir=projects,
            now=fake.now,
        )

    fake.steps.append(owner_answers)
    result = _stop(desk, fake)
    assert result is not None and result["decision"] == "block"
    assert "Сначала волна 2" in result["reason"] and "ответ на Q-042" in result["reason"]
    [flag] = seen
    assert flag is not None
    assert flag["kind"] == board.WAITING_INPUT and flag["unblock"] is True
    assert flag["question"] == "Q-042"
    assert _flag(desk) is None, "ответ доставлен — флаг снят"
    assert unblock.declared(desk, SESSION) is None, "объявление израсходовано"
    assert mailbox.read_delivered(_box(desk), SESSION), "отметка доставки стоит"


def test_deadline_releases_session_and_keeps_flag_with_reason(desk: Any) -> None:
    unblock.declare(desk, SESSION, None)
    fake = FakeTime()
    assert _stop(desk, fake, seconds=5) is None
    assert fake.slept == 5
    flag = _flag(desk)
    assert flag is not None and flag["kind"] == board.WAITING_INPUT
    assert flag["unblock"] is False and flag["wait_id"] is None
    assert str(flag["unblock_note"]).startswith("с доски не снимается: хук Stop ждал 5 с")
    assert "предел" in str(flag["unblock_note"])


def test_owner_typing_in_terminal_ends_the_wait(desk: Any) -> None:
    unblock.declare(desk, SESSION, None)
    fake = FakeTime()
    prompt = {"hook_event_name": "UserPromptSubmit", "session_id": SESSION, "prompt": "да"}
    fake.steps.append(lambda: board_hook.handle(prompt, desk))
    assert _stop(desk, fake, seconds=60) is None
    assert fake.slept == 1, "хук вышел на следующем шаге, а не по пределу"
    assert _flag(desk) is None and unblock.declared(desk, SESSION) is None


# --- хук PermissionRequest ------------------------------------------------------------


def _permission_payload(command: str) -> dict[str, object]:
    return {
        "hook_event_name": "PermissionRequest",
        "session_id": SESSION,
        "tool_name": "Bash",
        "tool_input": {"command": command},
    }


def _permission(desk: Any, tree: Path, fake: FakeTime, command: str, **kwargs: Any) -> Any:
    payload = _permission_payload(command)
    desk.set_waiting(SESSION, None, board.WAITING_PERMISSION, event="PermissionRequest")
    return unblock.permission_wait(
        desk,
        desk.base,
        payload,
        seconds=kwargs.pop("seconds", 30),
        poll=1.0,
        clock=fake.clock,
        sleep=fake.sleep,
        alive=lambda: True,
        **kwargs,
    )


def _decide(desk: Any, tree: Path, fake: FakeTime, decision: str) -> Callable[[], None]:
    def step() -> None:
        flag = _flag(desk)
        assert flag is not None
        unblock.answer(
            desk,
            tree,
            desk.base,
            SESSION,
            None,
            str(flag["wait_id"]),
            decision=decision,
            now=fake.now,
        )

    return step


def test_board_allows_exactly_this_request(desk: Any, tree: Path) -> None:
    fake = FakeTime()
    fake.steps.append(_decide(desk, tree, fake, unblock.ALLOW))
    output = _permission(desk, tree, fake, "git status")
    assert output == {
        "hookSpecificOutput": {
            "hookEventName": "PermissionRequest",
            "decision": {"behavior": "allow"},
        }
    }
    assert "updatedPermissions" not in json.dumps(output), "разрешение — одному запросу"
    assert _flag(desk) is None


def test_board_allow_does_not_override_guard(desk: Any, tree: Path) -> None:
    fake = FakeTime()
    fake.steps.append(_decide(desk, tree, fake, unblock.ALLOW))
    output = _permission(desk, tree, fake, "pkill python")
    decision = output["hookSpecificOutput"]["decision"]
    assert decision["behavior"] == "deny"
    assert "не перекрывает предохранитель" in decision["message"]


def test_second_decision_on_same_wait_is_refused(desk: Any, tree: Path) -> None:
    desk.set_waiting(SESSION, None, board.WAITING_PERMISSION, event="PermissionRequest")
    desk.annotate_waiting(SESSION, "", {"wait_id": "w1", "unblock": True, "until": 9e18})
    unblock.answer(desk, tree, desk.base, SESSION, None, "w1", decision=unblock.DENY)
    with pytest.raises(unblock.UnblockError, match="уже ответили"):
        unblock.answer(desk, tree, desk.base, SESSION, None, "w1", decision=unblock.ALLOW)


# --- закрытая сессия ------------------------------------------------------------------


# --- сервер ---------------------------------------------------------------------------


class FakeProcess:
    """Процесс продолжения: `code is None` — жив к концу проверки запуска."""

    def __init__(self, code: int | None) -> None:
        self.code = code
        self.pid = 4242

    def wait(self, timeout: float | None = None) -> int:
        if self.code is None:
            raise subprocess.TimeoutExpired("claude", timeout or 0)
        return self.code


def _recording_launcher(calls: list[list[str]], code: int | None) -> Any:
    def launch(command: list[str], cwd: Path, log: Path) -> FakeProcess:
        calls.append(command)
        return FakeProcess(code)

    return launch


@pytest.fixture
def served(tree: Path, projects: Path) -> Iterator[Any]:
    server = server_mod.BoardServer(tree, 0, token=TOKEN, projects_dir=projects)
    calls: list[list[str]] = []
    server.resume_cli = lambda explicit: "claude-x"
    server.resume_launcher = _recording_launcher(calls, None)
    server.resume_calls = calls
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)


def _post(server: Any, path: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    import http.client

    connection = http.client.HTTPConnection(server_mod.HOST, server.port, timeout=10)
    payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
    connection.request(
        "POST",
        path,
        payload,
        {
            "Host": f"127.0.0.1:{server.port}",
            "Origin": f"http://127.0.0.1:{server.port}",
            server_mod.TOKEN_HEADER: TOKEN,
            "Content-Type": "application/json",
        },
    )
    response = connection.getresponse()
    data = json.loads(response.read().decode("utf-8"))
    connection.close()
    return response.status, data


def test_answer_to_missing_wait_is_refused_and_box_untouched(served: Any, tree: Path) -> None:
    desk = board.Board(base=tree / "var" / "desk", root=tree)
    desk.register(SESSION)
    status, data = _post(
        served, "/api/unblock", {"session_id": SESSION, "wait_id": "w1", "text": "да"}
    )
    assert status == 409 and "сессия ничего не ждёт" in data["error"]
    desk.set_waiting(SESSION, None, board.WAITING_INPUT, event="Stop")
    desk.annotate_waiting(SESSION, "", {"wait_id": "w2", "unblock": True, "until": 9e18})
    status, data = _post(
        served, "/api/unblock", {"session_id": SESSION, "wait_id": "w1", "text": "да"}
    )
    assert status == 409 and "ожидания w1 нет" in data["error"]
    assert not (tree / "var" / "desk" / "mailbox").exists(), "ящик не тронут"
    status, data = _post(
        served, "/api/unblock", {"session_id": SESSION, "wait_id": "w2", "text": "да"}
    )
    assert status == 200, data
    [message] = mailbox.read_messages(tree / "var" / "desk" / "mailbox", SESSION)[0]
    assert message.text == "да"
