"""Ящик агента: сообщения работающему агенту и доставка хуком в контекст (H-123).

Модуль — `tools/agent_mailbox.py`, а не `tools/mailbox.py` карточки: имя
`mailbox` занято стандартной библиотекой, и mypy (файлы `tools/` без пакетов)
отказывается проверять модуль, затеняющий библиотечный.

Каждый сценарий — на временном дереве: настройки `.harness/config.toml`,
каталог доски, синтетический каталог стенограмм (`meta.json` субагента,
`entrypoint` главной нити). Ящики дерева проекта тесты не трогают; домашний
каталог с настоящими стенограммами не читается — каталог стенограмм
передаётся явно.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))


mailbox = tool("tools/agent_mailbox.py")
hook = tool("tools/hooks/mailbox_deliver.py")
decisions = tool("tools/decisions.py")
harness_config = tool("tools/harness_config.py")

SESSION = "11111111-2222-3333-4444-555555555555"
AGENT = "a5d81c23f8e4b7517"
OTHER_AGENT = "addbfeaf3e9a3c24e"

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

[git]
implementation_commit = "tools/commit_re.py:COMMIT_TASK_RE"
"""
"""Каталог доски — не `.claude/board`, как у Roomtie: путь берётся из настроек,
а не вшит (контракт п. 6)."""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    _write(root / ".harness" / "config.toml", CONFIG)
    return root


@pytest.fixture
def projects(tmp_path: Path) -> Path:
    """Каталог стенограмм проекта: главная нить `sdk-cli`, два субагента."""
    directory = tmp_path / "projects" / "C--repo"
    record = {"type": "user", "entrypoint": "sdk-cli", "sessionId": SESSION}
    _write(directory / f"{SESSION}.jsonl", json.dumps(record) + "\n")
    subagents = directory / SESSION / "subagents"
    for agent, finished in ((AGENT, False), (OTHER_AGENT, True)):
        _write(subagents / f"agent-{agent}.jsonl", json.dumps({"type": "user"}) + "\n")
        meta = {"agentType": "harness", "finished": finished}
        _write(subagents / f"agent-{agent}.meta.json", json.dumps(meta))
    return directory


def _box(tree: Path) -> Path:
    return tree / "var" / "desk" / "mailbox"


def _payload(event: str = "PostToolUse", agent: str | None = None, **extra: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "session_id": SESSION,
        "hook_event_name": event,
        "tool_name": "Bash",
        "transcript_path": "",
    }
    if agent:
        payload["agent_id"] = agent
        payload["agent_type"] = "harness"
    payload.update(extra)
    return payload


def _context(output: str | None) -> str:
    assert output, "хук ничего не вывел"
    data = json.loads(output)
    return str(data["hookSpecificOutput"]["additionalContext"])


# --- ящик ------------------------------------------------------------------------------


def test_send_appends_message_with_contract_fields(tree: Path, projects: Path) -> None:
    result = mailbox.send(tree, SESSION, "проверь шаг 3", projects_dir=projects)
    lines = (_box(tree) / f"{SESSION}.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert set(record) == {"id", "at", "from", "to_session", "to_agent", "text", "reply_to"}
    assert record["to_session"] == SESSION
    assert record["to_agent"] is None
    assert record["text"] == "проверь шаг 3"
    assert record["from"] == mailbox.OWNER
    assert record["id"] == result.message.id
    second = mailbox.send(tree, SESSION, "ещё", projects_dir=projects)
    assert second.message.id != result.message.id
    assert len((_box(tree) / f"{SESSION}.jsonl").read_text(encoding="utf-8").splitlines()) == 2


def test_list_pending_shows_only_undelivered(tree: Path, projects: Path) -> None:
    mailbox.send(tree, SESSION, "первое", projects_dir=projects)
    assert any("первое" in line for line in mailbox.listing(tree, SESSION, pending_only=True))
    hook.handle(_payload(), root=tree)
    assert mailbox.listing(tree, SESSION, pending_only=True) == []
    assert any("доставлено" in line for line in mailbox.listing(tree, SESSION))


# --- доставка хуком --------------------------------------------------------------------


def test_delivers_to_main_thread_once(tree: Path, projects: Path) -> None:
    mailbox.send(tree, SESSION, "главной нити", projects_dir=projects)
    text = _context(hook.handle(_payload(), root=tree))
    assert "главной нити" in text
    assert "сообщение владельца через доску" in text
    marks = (_box(tree) / f"{SESSION}.delivered.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(marks) == 1
    assert set(json.loads(marks[0])) >= {"id", "at", "agent_id"}
    assert hook.handle(_payload(), root=tree) is None


def test_subagent_gets_only_its_own(tree: Path, projects: Path) -> None:
    mailbox.send(tree, SESSION, "сессии", projects_dir=projects)
    mailbox.send(tree, SESSION, "агенту", agent=AGENT, projects_dir=projects)
    text = _context(hook.handle(_payload(agent=AGENT), root=tree))
    assert "агенту" in text
    assert "сессии" not in text
    assert hook.handle(_payload(agent=AGENT), root=tree) is None
    main = _context(hook.handle(_payload(), root=tree))
    assert "сессии" in main
    assert "агенту" not in main


def test_long_message_is_cut_with_mailbox_path(tree: Path, projects: Path) -> None:
    mailbox.send(tree, SESSION, "x" * 15_000, projects_dir=projects)
    text = _context(hook.handle(_payload(), root=tree))
    assert len(text) <= mailbox.CONTEXT_LIMIT
    assert f"{SESSION}.jsonl" in text


def test_internal_error_is_open_and_logged(tree: Path, projects: Path, monkeypatch: Any) -> None:
    mailbox.send(tree, SESSION, "сломается", projects_dir=projects)

    def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("сбой чтения")

    monkeypatch.setattr(hook, "deliver_slow", broken)
    assert hook.handle(_payload(), root=tree) is None
    journal = (tree / "var" / "desk" / "journal.jsonl").read_text(encoding="utf-8")
    assert "сбой чтения" in journal


# --- адресат закончил ------------------------------------------------------------------


def test_finished_subagent_is_redirected_to_coordinator(tree: Path, projects: Path) -> None:
    result = mailbox.send(tree, SESSION, "поздно", agent=OTHER_AGENT, projects_dir=projects)
    assert result.message.to_agent is None
    assert f"адресат {OTHER_AGENT} завершён" in result.message.text
    assert any("перенаправлено" in line for line in result.lines)
    text = _context(hook.handle(_payload(), root=tree))
    assert f"адресат {OTHER_AGENT} завершён" in text


def test_session_prefix_resolves_to_full_id(tree: Path, projects: Path) -> None:
    result = mailbox.send(tree, SESSION[:8], "по префиксу", projects_dir=projects)
    assert result.message.to_session == SESSION


# --- ответ владельца -------------------------------------------------------------------


def _registry_tree(root: Path) -> None:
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


def test_owner_answer_lands_in_askers_mailbox(tree: Path, projects: Path) -> None:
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
    record, lines = decisions.answer_and_deliver(
        tree, "Q-001", "недели", date(2026, 12, 5), projects_dir=projects
    )
    assert record.status == "отвечен (2026-12-05)"
    assert lines
    messages = [
        json.loads(line)
        for line in (_box(tree) / f"{SESSION}.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(messages) == 1
    assert messages[0]["reply_to"] == "Q-001"
    assert messages[0]["to_agent"] == AGENT
    assert "недели" in messages[0]["text"]
    text = _context(hook.handle(_payload(agent=AGENT), root=tree))
    assert "Q-001" in text


# --- подключение -----------------------------------------------------------------------
