"""Локальный сервер ввода доски (H-124): адрес, защита, две формы записи.

Каждый сценарий — на временном дереве со своими настройками `.harness/config.toml`
(каталог доски `var/desk`, не `.claude/board`: путь берётся из настроек) и своим
реестром `docs/decisions`; ящики и реестр дерева проекта тесты не трогают.
Сервер поднимается в потоке на свободном порту петли и гасится в конце теста.
Страницу в настоящем браузере проверяет `test_board_server_browser.py`.
"""

from __future__ import annotations

import http.client
import json
import os
import socket
import subprocess
import sys
import threading
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))


# Модули харнесса — уже загруженной копией (`import_module`), а не второй под
# другим именем: класс исключения из другой копии не ловится (F-215).
server_mod = tool("tools/board_server.py")
mailbox = tool("tools/agent_mailbox.py")
decisions = tool("tools/decisions.py")

SESSION = "11111111-2222-3333-4444-555555555555"
AGENT = "a5d81c23f8e4b7517"
TOKEN = "token-for-tests"
XSS = "<script>window.__pwned = 1</script>"
TODAY = date(2026, 12, 5)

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
serve_port = 49256
theme_files = ["ds/tokens.css"]

[git]
implementation_commit = "tools/commit_re.py:COMMIT_TASK_RE"
"""

PAGE = (
    '<!doctype html>\n<html lang="ru">\n<head>\n<meta charset="utf-8">\n'
    "<title>Доска</title>\n</head>\n<body>доска</body>\n</html>\n"
)
DATA = 'window.__BOARD__ = {"generated": 1};\n'


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    _write(root / ".harness" / "config.toml", CONFIG)
    _write(root / "var" / "desk" / "board.html", PAGE)
    _write(root / "var" / "desk" / "board-data.js", DATA)
    _write(root / "ds" / "tokens.css", '@font-face { src: url("fonts/Face.woff2"); }\n')
    (root / "ds" / "fonts").mkdir()
    (root / "ds" / "fonts" / "Face.woff2").write_bytes(b"wOF2-font")
    return root


@pytest.fixture
def projects(tmp_path: Path) -> Path:
    """Каталог стенограмм: главная нить и живой субагент."""
    directory = tmp_path / "projects" / "C--repo"
    record = {"type": "user", "entrypoint": "claude-vscode", "sessionId": SESSION}
    _write(directory / f"{SESSION}.jsonl", json.dumps(record) + "\n")
    subagents = directory / SESSION / "subagents"
    _write(subagents / f"agent-{AGENT}.jsonl", json.dumps({"type": "user"}) + "\n")
    _write(subagents / f"agent-{AGENT}.meta.json", json.dumps({"agentType": "harness"}))
    return directory


@pytest.fixture
def served(tree: Path, projects: Path) -> Iterator[Any]:
    server = server_mod.BoardServer(tree, 0, token=TOKEN, projects_dir=projects, today=TODAY)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)


def _request(
    server: Any,
    method: str,
    path: str,
    body: Any = None,
    *,
    token: str | None = TOKEN,
    origin: str | None = "default",
    host: str | None = None,
    content_type: str = "application/json",
    raw: bytes | None = None,
) -> tuple[int, dict[str, str], bytes]:
    """Запрос с явными `Host`/`Origin`: http.client иначе подставит свои."""
    connection = http.client.HTTPConnection(server_mod.HOST, server.port, timeout=10)
    connection.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
    connection.putheader("Host", host or f"127.0.0.1:{server.port}")
    if origin == "default":
        origin = f"http://127.0.0.1:{server.port}"
    if origin is not None:
        connection.putheader("Origin", origin)
    if token is not None:
        connection.putheader(server_mod.TOKEN_HEADER, token)
    payload = (
        raw
        if raw is not None
        else (json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else b"")
    )
    if method == "POST":
        connection.putheader("Content-Type", content_type)
        connection.putheader("Content-Length", str(len(payload)))
    connection.endheaders(payload if method == "POST" else None)
    response = connection.getresponse()
    data = response.read()
    headers = {key.lower(): value for key, value in response.getheaders()}
    connection.close()
    return response.status, headers, data


def _box(tree: Path) -> Path:
    return tree / "var" / "desk" / "mailbox"


def _messages(tree: Path) -> list[dict[str, Any]]:
    path = _box(tree) / f"{SESSION}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


# --- адрес и порт -------------------------------------------------------------------


def test_listens_only_on_loopback_without_host_option(served: Any) -> None:
    assert served.server_address[0] == "127.0.0.1"
    assert server_mod.HOST == "127.0.0.1"
    options = {action.dest for action in server_mod._parser()._actions}
    assert options == {"help", "port", "dispatcher"}  # --dispatcher — H-171
    with pytest.raises(SystemExit):
        server_mod._parser().parse_args(["--host", "0.0.0.0"])


def test_port_comes_from_settings(tree: Path) -> None:
    assert server_mod.configured_port(tree) == 49256


# --- что отдаёт ---------------------------------------------------------------------


def test_page_and_data_are_the_board_files_and_page_carries_token(served: Any) -> None:
    for path in ("/", "/board.html"):
        status, headers, body = _request(served, "GET", path, origin=None, token=None)
        assert status == 200
        assert headers["content-type"].startswith("text/html")
        page = body.decode("utf-8")
        meta = (
            f'<meta name="board-token" content="{TOKEN}" '
            f'data-max-text="{server_mod.MAX_TEXT_CHARS}">'
        )
        assert meta in page
        assert page.replace("\n" + meta, "") == PAGE
    status, headers, body = _request(served, "GET", "/board-data.js", origin=None, token=None)
    assert status == 200 and body.decode("utf-8") == DATA
    assert headers["cache-control"] == "no-store"
    # Файл на диске не тронут: токен — только в отданной копии.
    assert (served.board_dir / "board.html").read_text(encoding="utf-8") == PAGE


def test_reading_api_needs_token_and_own_host(served: Any) -> None:
    assert _request(served, "GET", "/api/ping", origin=None)[0] == 200
    assert _request(served, "GET", "/api/ping", origin=None, token=None)[0] == 403
    assert _request(served, "GET", "/api/mailbox", origin=None, token="x")[0] == 403
    rebound = _request(served, "GET", "/", origin=None, host=f"evil.example:{served.port}")
    assert rebound[0] == 403


# --- защита записи ------------------------------------------------------------------

REFUSAL_REPEATS = 30
"""Повторов каждого отказа в одном прогоне (H-139): сброс соединения вместо кода
(F-230) случался через раз — за десяток повторов он виден."""


@pytest.mark.parametrize(
    ("case", "expected"),
    [("no-token", 403), ("wrong-token", 403)],
)
def test_refused_post_writes_nothing(served: Any, tree: Path, case: str, expected: int) -> None:
    body: dict[str, Any] = {"session_id": SESSION, "agent_id": "", "text": "привет"}
    kwargs: dict[str, Any] = {}
    port = served.port
    if case == "no-token":
        kwargs["token"] = None
    elif case == "wrong-token":
        kwargs["token"] = TOKEN + "x"
    elif case == "foreign-origin":
        kwargs["origin"] = "https://evil.example"
    elif case == "no-origin":
        kwargs["origin"] = None
    elif case == "foreign-host":
        kwargs["host"] = f"evil.example:{port}"
        kwargs["origin"] = f"http://evil.example:{port}"
    elif case == "other-port-host":
        kwargs["host"] = f"127.0.0.1:{port + 1}"
    elif case == "not-json":
        kwargs["content_type"] = "text/plain"
    elif case == "too-long-body":
        kwargs["raw"] = b" " * (server_mod.MAX_BODY_BYTES + 1)
    elif case == "too-long-text":
        body["text"] = "я" * (server_mod.MAX_TEXT_CHARS + 1)
    for attempt in range(REFUSAL_REPEATS):
        status, headers, data = _request(served, "POST", "/api/message", body, **kwargs)
        assert status == expected, attempt
        assert headers["content-type"].startswith("application/json")
        assert json.loads(data)["ok"] is False
    assert not _box(tree).exists()


def test_too_long_body_gets_413_and_server_closes_connection(served: Any, tree: Path) -> None:
    """Тело сверх предела не читается в память: ответ 413 с `Connection: close`, после
    ответа сервер закрывает соединение сам (H-139)."""
    payload = b" " * (server_mod.MAX_BODY_BYTES + 1)
    lines = [
        "POST /api/message HTTP/1.1",
        f"Host: 127.0.0.1:{served.port}",
        f"Origin: http://127.0.0.1:{served.port}",
        f"{server_mod.TOKEN_HEADER}: {TOKEN}",
        "Content-Type: application/json",
        f"Content-Length: {len(payload)}",
    ]
    head = ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")
    for attempt in range(REFUSAL_REPEATS):
        with socket.create_connection((server_mod.HOST, served.port), timeout=10) as client:
            client.sendall(head + payload)
            received = b""
            # Чтение до конца потока: сервер закрыл соединение — recv вернул b"".
            while chunk := client.recv(65536):
                received += chunk
        status_line, _sep, rest = received.partition(b"\r\n")
        assert status_line.split()[1] == b"413", (attempt, status_line)
        headers_raw, _sep, data = rest.partition(b"\r\n\r\n")
        assert b"connection: close" in headers_raw.lower(), attempt
        assert json.loads(data)["ok"] is False
    assert not _box(tree).exists()


# --- формы --------------------------------------------------------------------------


def test_message_lands_in_mailbox_and_shows_delivery(served: Any, tree: Path) -> None:
    status, _headers, data = _request(
        served,
        "POST",
        "/api/message",
        {"session_id": SESSION, "agent_id": AGENT, "text": "проверь шаг 3"},
    )
    reply = json.loads(data)
    assert status == 200 and reply["ok"] is True
    [message] = _messages(tree)
    assert message["text"] == "проверь шаг 3"
    assert message["to_agent"] == AGENT
    assert message["from"] == mailbox.OWNER
    assert message["id"] == reply["id"]
    assert any("положено в ящик" in line for line in reply["lines"])

    _status, _headers, data = _request(served, "GET", "/api/mailbox", origin=None)
    [entry] = json.loads(data)["last"]
    assert entry["session"] == SESSION and entry["agent"] == AGENT
    assert entry["delivered_at"] is None
    delivered = _box(tree) / f"{SESSION}.delivered.jsonl"
    mark = {"id": reply["id"], "at": "2026-12-05T12:00:00+03:00", "agent_id": AGENT}
    delivered.write_text(json.dumps(mark) + "\n", encoding="utf-8")
    _status, _headers, data = _request(served, "GET", "/api/mailbox", origin=None)
    assert json.loads(data)["last"][0]["delivered_at"] == "2026-12-05T12:00:00+03:00"


def _registry_tree(root: Path) -> None:
    """Дерево с git и карточкой: реестр сверяет карточки и читает историю."""
    check_handoff = tool("tools/check_handoff.py")
    _write(
        root / "tools" / "commit_re.py",
        f"import re\nCOMMIT_TASK_RE = re.compile({check_handoff.COMMIT_TASK_RE.pattern!r})\n",
    )
    _write(root / "tasks" / "H-002-second.md", "# H-002. Вторая\n\n**Источник:** план\n")
    _write(root / "docs" / "decisions" / "README.md", "# Реестр\n")
    _write(root / ".gitignore", "var/\n")
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    for args in (
        ["init", "-q", "-b", "main"],
        ["config", "core.autocrlf", "false"],
        ["config", "commit.gpgsign", "false"],
        ["config", "core.hooksPath", ".no-hooks"],
        ["add", "-A"],
        ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "base"],
    ):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, env=env)


def test_answer_marks_registry_and_reaches_askers_mailbox(served: Any, tree: Path) -> None:
    _registry_tree(tree)
    decisions.add(
        tree,
        "вопрос",
        "Какая ось времени? Недели или дни.",
        source="план",
        blocks="H-002",
        task="H-002",
        session=SESSION,
        agent=AGENT,
        today=date(2026, 12, 4),
    )
    status, _headers, data = _request(
        served, "POST", "/api/answer", {"number": "Q-001", "words": "Недели, не дни"}
    )
    reply = json.loads(data)
    assert status == 200 and reply["ok"] is True, reply
    assert reply["status"] == "отвечен (2026-12-05)"
    record = decisions.Registry.open(tree).find("Q-001")
    assert record.status == "отвечен (2026-12-05)"
    assert "Недели, не дни" in record.fields[decisions.F_ANSWER]
    [message] = _messages(tree)
    assert message["reply_to"] == "Q-001"
    assert message["to_agent"] == AGENT
    assert "Недели, не дни" in message["text"]

    status, _headers, data = _request(
        served, "POST", "/api/answer", {"number": "Q-001", "words": "передумал"}
    )
    assert status == 400 and "уже" in json.loads(data)["error"]
    assert len(_messages(tree)) == 1
    status, _headers, data = _request(
        served, "POST", "/api/answer", {"number": "../Q-001", "words": "да"}
    )
    assert status == 400


def test_text_is_data_not_markup(served: Any, tree: Path) -> None:
    status, headers, _data = _request(
        served, "POST", "/api/message", {"session_id": SESSION, "agent_id": "", "text": XSS}
    )
    assert status == 200
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["content-type"].startswith("application/json")
    assert _messages(tree)[0]["text"] == XSS
    status, headers, _data = _request(
        served, "POST", "/api/message", {"session_id": XSS, "agent_id": "", "text": "x"}
    )
    assert headers["content-type"].startswith("application/json")
    # Имя файла ящика из id сессии очищено: разметка не стала путём.
    assert all("<" not in path.name for path in _box(tree).iterdir())


# --- устройство ---------------------------------------------------------------------
