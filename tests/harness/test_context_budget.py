"""Бюджет контекста координатора (H-110): пороги, предупреждение, запрет, отказ.

Хук стоит на каждом инструменте главной нити, поэтому проверено то, чем он может
навредить или молча перестать работать:

* пороги — константы с основанием (решение владельца Р3), а не настройка;
* предупреждение приходит на пересечении 40 % и на каждом шаге, а не на каждом
  событии — иначе его перестают читать;
* на 50 % новое поручение отклоняется с причиной и путём передачи, а запись
  передачи, чтение и `git` проходят — передать работу должно оставаться можно;
* неизвестное (модели нет в таблице окон, сломанная стенограмма) — не запрет,
  а однократная строка: окно не угадывается (Н3);
* субагент (`agent_id` во входе) — тишина;
* точка входа открывается при отказе: мусор на входе и нет настроек — код 0.

Логика проверяется вызовом `handle` напрямую; точка входа — запуском процесса на
копии хука во временном дереве (живая доска дерева тут ни при чём).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest
from tools_import import tool as load_tool

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
HOOK = TOOLS / "hooks" / "context_budget_hook.py"

SESSION = "11111111-2222-3333-4444-555555555555"
MODEL = "claude-opus-5-5"
WINDOW = 1_000_000
TODAY = date(2026, 12, 4)


hook = load_tool("tools/hooks/context_budget_hook.py")
succession = hook.succession
budget_module = hook.context_budget
harness_config = hook.harness_config
Unknown = hook.Unknown

SHIPPED_SUCCESSION = hook.SUCCESSION
"""Значение выключателя в поставке — до подмены фикстурой ниже."""


@pytest.fixture(autouse=True)
def succession_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Механизм смены проверяется включённым: выключен он решением владельца
    (H-149), а не удалён, и включение обратно не должно найти его сломанным.
    Тесты выключенной смены подменяют значение обратно на `False`."""
    monkeypatch.setattr(hook, "SUCCESSION", True)


@pytest.fixture
def config(tmp_path: Path) -> Any:
    """Настройки дерева с подменённым корнем и таблицей окон из одной модели."""
    base = harness_config.load(ROOT)
    return replace(
        base,
        root=tmp_path,
        context=harness_config.ContextConfig(windows=MappingProxyType({MODEL: WINDOW})),
    )


def _turn(tokens: int, *, model: str = MODEL, tool: str | None = None) -> dict[str, Any]:
    content: list[dict[str, Any]] = [{"type": "text", "text": "ход"}]
    if tool:
        content.append({"type": "tool_use", "id": "toolu_1", "name": tool, "input": {}})
    return {
        "type": "assistant",
        "timestamp": "2026-12-04T10:00:00.000Z",
        "isSidechain": False,
        "message": {
            "role": "assistant",
            "model": model,
            "content": content,
            "usage": {
                "input_tokens": 2,
                "cache_read_input_tokens": tokens - 2,
                "cache_creation_input_tokens": 0,
                "output_tokens": 100,
            },
        },
    }


class Transcript:
    """Синтетическая стенограмма главной нити: ход за ходом дописывается расход."""

    def __init__(self, directory: Path) -> None:
        self.path = directory / f"{SESSION}.jsonl"
        self.path.write_text(
            json.dumps({"type": "user", "message": {"role": "user", "content": "старт"}}) + "\n",
            encoding="utf-8",
        )

    def turn(self, tokens: int, *, model: str = MODEL) -> None:
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(_turn(tokens, model=model), ensure_ascii=False) + "\n")


@pytest.fixture
def transcript(tmp_path: Path) -> Transcript:
    directory = tmp_path / "projects" / "c--sample"
    directory.mkdir(parents=True)
    return Transcript(directory)


def _payload(transcript: Transcript, event: str, **extra: Any) -> dict[str, Any]:
    return {
        "hook_event_name": event,
        "session_id": SESSION,
        "transcript_path": str(transcript.path),
        **extra,
    }


def _context_line(answer: dict[str, Any] | None) -> str | None:
    if answer is None:
        return None
    output = answer["hookSpecificOutput"]
    assert "permissionDecision" not in output, output
    text = output["additionalContext"]
    assert isinstance(text, str)
    return text


def _decision(answer: dict[str, Any] | None) -> str | None:
    if answer is None:
        return None
    decision = answer["hookSpecificOutput"].get("permissionDecision")
    return decision if isinstance(decision, str) else None


# --- пороги ---------------------------------------------------------------------------


def test_thresholds_are_owner_constants() -> None:
    assert budget_module.WARN_SHARE == 0.40
    assert budget_module.BLOCK_SHARE == 0.50
    assert budget_module.STEP_SHARE == 0.05


@pytest.mark.parametrize(
    ("tokens", "level"),
    [(399_999, "ok")],
)
def test_state_levels_are_inclusive(tokens: int, level: str, config: Any) -> None:
    usage = hook.transcripts.Usage(
        total=tokens,
        input_tokens=tokens,
        cache_read_tokens=0,
        cache_creation_tokens=0,
        output_tokens=0,
        source="assistant_turn",
        timestamp=None,
    )
    model = hook.transcripts.Model(name=MODEL, source="transcript")
    result = budget_module.state(usage, model, config)
    assert result.level == level
    assert result.window == WINDOW
    assert result.tokens == tokens


def test_window_from_settings_table(config: Any) -> None:
    assert budget_module.window(MODEL, config) == WINDOW


# --- предупреждение -------------------------------------------------------------------


def test_warning_once_at_40_and_once_per_step(transcript: Transcript, config: Any) -> None:
    lines: list[str] = []
    for tokens in (100_000, 390_000, 401_000, 410_000, 430_000, 449_000, 451_000, 460_000):
        transcript.turn(tokens)
        for event in ("PostToolUse", "UserPromptSubmit"):
            line = _context_line(hook.handle(_payload(transcript, event), config, today=TODAY))
            if line:
                lines.append(line)
    assert len(lines) == 2, lines
    assert "занято 401 тыс. токенов из 1000 тыс. окна модели claude-opus-5-5 — 40 %" in lines[0]
    assert "порог запрета новых поручений — 50 % (500 тыс." in lines[0]
    assert "готовьте передачу в var/succession/2026-12-04-succession-11111111.md" in lines[0]
    assert "— 45 %" in lines[1]


# --- запрет ---------------------------------------------------------------------------


def test_agent_denied_at_block(transcript: Transcript, config: Any) -> None:
    transcript.turn(500_000)
    payload = _payload(transcript, "PreToolUse", tool_name="Agent", tool_input={"prompt": "x"})
    answer = hook.handle(payload, config, today=TODAY)
    assert _decision(answer) == "deny"
    assert answer is not None
    reason = answer["hookSpecificOutput"]["permissionDecisionReason"]
    assert "занято 500 тыс. токенов из 1000 тыс. окна модели claude-opus-5-5 — 50 %" in reason
    assert "Новое поручение (Agent) не запускается" in reason
    assert "Сразу запишите передачу в var/succession/2026-12-04-succession-11111111.md" in reason
    assert "запустите смену: python tools/succession.py launch" in reason


# --- неизвестное ----------------------------------------------------------------------


def test_broken_transcript_allows_and_notes_unknown_usage(tmp_path: Path, config: Any) -> None:
    broken = tmp_path / f"{SESSION}.jsonl"
    broken.write_bytes(b"{not json\n\x00\xff garbage\n")
    payload = {
        "hook_event_name": "PreToolUse",
        "session_id": SESSION,
        "transcript_path": str(broken),
        "tool_name": "Agent",
        "tool_input": {"prompt": "x"},
    }
    first = hook.handle(payload, config, today=TODAY)
    assert _decision(first) is None
    line = _context_line(first)
    assert line
    assert "расход не читается" in line
    assert hook.handle(payload, config, today=TODAY) is None


# --- главная нить ---------------------------------------------------------------------


def test_subagent_is_silent(transcript: Transcript, config: Any) -> None:
    transcript.turn(900_000)
    for event in ("PreToolUse", "PostToolUse", "UserPromptSubmit"):
        payload = _payload(
            transcript, event, agent_id="a1000000000000001", tool_name="Agent", tool_input={}
        )
        assert hook.handle(payload, config, today=TODAY) is None


# --- точка входа ----------------------------------------------------------------------


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """Временное дерево: хук, его модули и настройки с крохотным окном модели."""
    root = tmp_path / "tree"
    (root / "tools" / "hooks").mkdir(parents=True)
    for name in ("context_budget.py", "transcripts.py", "harness_config.py", "succession.py"):
        shutil.copyfile(TOOLS / name, root / "tools" / name)
    shutil.copyfile(HOOK, root / "tools" / "hooks" / HOOK.name)
    # Помощник каналов лежит рядом с хуком и входит в него (H-147).
    shutil.copyfile(HOOK.parent / "hook_io.py", root / "tools" / "hooks" / "hook_io.py")
    (root / ".harness").mkdir()
    text = (ROOT / ".harness" / "config.toml").read_text(encoding="utf-8")
    text = re.sub(
        r"(?ms)^\[context\.windows\]\n.*?(?=^\[)",
        f'[context.windows]\n"{MODEL}" = 1000\n\n',
        text,
    )
    (root / ".harness" / "config.toml").write_text(text, encoding="utf-8")
    return root


def _run(root: Path, payload: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(root / "tools" / "hooks" / HOOK.name)],
        input=payload if isinstance(payload, str) else json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=60,
    )


@pytest.mark.parametrize("raw", [""])
def test_entry_point_fails_open_on_garbage(tree: Path, raw: str) -> None:
    result = _run(tree, raw)
    assert result.returncode == 0
    assert "deny" not in result.stdout


# --- смена координатора (H-121, ADR-0056) ---------------------------------------------

HANDOFF = "var/succession/2026-12-04-succession-11111111.md"


def _board(config: Any) -> Path:
    return Path(config.resolve(config.board.dir))


def _agent(transcript: Transcript) -> dict[str, Any]:
    return _payload(transcript, "PreToolUse", tool_name="Agent", tool_input={"prompt": "x"})


# --- смена выключена (H-149, решение владельца 8.12.2026) -----------------------------


def test_succession_shipped_off_by_owner_decision() -> None:
    assert SHIPPED_SUCCESSION is False


@pytest.fixture
def succession_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hook, "SUCCESSION", False)


@pytest.mark.usefixtures("succession_off")
def test_off_block_threshold_neither_denies_nor_demands_handoff(
    transcript: Transcript, config: Any
) -> None:
    transcript.turn(600_000)
    assert _decision(hook.handle(_agent(transcript), config, today=TODAY)) is None
    for form in (
        {"tool_name": "Skill", "tool_input": {"skill": "wave"}},
        {"tool_name": "Bash", "tool_input": {"command": "python tools/run_waves.py 3"}},
    ):
        payload = _payload(transcript, "PreToolUse", **form)
        assert _decision(hook.handle(payload, config, today=TODAY)) is None
    line = _context_line(hook.handle(_payload(transcript, "PostToolUse"), config, today=TODAY))
    assert line and "Смена координатора и запрет новых поручений выключены" in line
    assert "succession.py" not in line
    assert hook.handle(_payload(transcript, "Stop"), config, today=TODAY) is None
    assert "latch" not in succession.load_state(_board(config), SESSION)
