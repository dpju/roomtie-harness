"""Чтец стенограмм Claude Code (H-105): расход, модель, дерево агентов, действие.

Стенограмма — чужой формат, который меняется между версиями CLI и расширения,
и на нём стоят две будущие проверки: бюджет контекста координатора (H-110) и
раздел «Агенты» доски (H-117). Поэтому здесь проверяется не «работает вообще»,
а ровно то, чем чтец может молча испортиться:

* расход берётся из **последнего** хода главной нити, а не из первого
  попавшегося, и боковые записи субагента в него не попадают;
* после автосжатия расход — `postTokens`, иначе координатор увидел бы
  предсжатые 358 тыс. и решил, что контекст кончился;
* битая строка не обнуляет расход и не бросает исключение, а считается;
* модель — обязательное поле (решение владельца Р4): либо имя с источником,
  либо `Unknown` с причиной, но не пустая строка;
* вложенный субагент находит родителя и по `parentAgentId`, и по `toolUseId`.

Образцы стенограмм — `bad_samples/transcripts/` (синтетические: настоящие
стенограммы проекта в репозиторий не кладутся, Н15). Дерево проекта тест
собирает в `tmp_path`: имена каталогов задаёт Claude Code, и подделать их
проще, чем зависеть от машины разработчика.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from shutil import copyfile, copytree
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
SAMPLES = Path(__file__).parent / "bad_samples" / "transcripts"

SESSION = "11111111-2222-3333-4444-555555555555"
OTHER_SESSION = "99999999-8888-7777-6666-555555555555"
A1 = "a1000000000000001"
B2 = "b2000000000000002"
C3 = "c3000000000000003"
D4 = "d4000000000000004"

LONG_COMMAND = (
    "python tasks.py verify --full && python tools/board.py queue && echo done with the wave"
)


transcripts = tool("tools/transcripts.py")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Каталог стенограмм проекта: две сессии, у первой — три субагента."""
    directory = tmp_path / ".claude" / "projects" / "c--sample-project"
    directory.mkdir(parents=True)
    copyfile(SAMPLES / "main-thread.jsonl", directory / f"{SESSION}.jsonl")
    copyfile(SAMPLES / "compacted.jsonl", directory / f"{OTHER_SESSION}.jsonl")
    copytree(SAMPLES / "subagents", directory / SESSION / "subagents")
    return directory


def _node(view: Any, agent_id: str) -> Any:
    found = [node for node in view.agents if node.agent_id == agent_id]
    assert found, f"субагент {agent_id} не найден среди {[n.agent_id for n in view.agents]}"
    return found[0]


# --- каталог стенограмм ---------------------------------------------------------------


def test_project_dir_tries_both_drive_letter_cases(tmp_path: Path) -> None:
    """Расширение VS Code пишет `c:\\…`, CLI — `C:\\…`; каталог один, регистр разный."""
    base = tmp_path / ".claude" / "projects" / "c--Users-<владелец>-projects-InteriorDesign"
    base.mkdir(parents=True)
    found = transcripts.project_dir(r"C:\Users\<user>\projects\InteriorDesign", home=tmp_path)
    assert found == base
    assert found.name == base.name, (
        "возвращается написание с диска: на Windows путь открылся бы и с чужим "
        "регистром, но показывать нужно существующее имя"
    )


# --- расход контекста -----------------------------------------------------------------


def test_usage_sums_three_fields_of_the_last_turn() -> None:
    """Занятый контекст — вход плюс чтение кеша плюс запись кеша последнего хода."""
    usage = transcripts.context_usage(SAMPLES / "main-thread.jsonl")
    assert usage
    assert (usage.input_tokens, usage.cache_read_tokens, usage.cache_creation_tokens) == (
        3,
        180_000,
        1_200,
    )
    assert usage.total == 181_203
    assert usage.output_tokens == 400, "ответ модели показывается, но в занятый контекст не входит"
    assert usage.source == transcripts.SOURCE_TURN
    assert usage.bad_lines == 0
    assert usage.timestamp == datetime(2026, 12, 3, 15, 2, 0, tzinfo=UTC)


def test_usage_after_compaction_is_post_tokens() -> None:
    """Граница сжатия после хода отменяет его число: контекст уже сжат."""
    usage = transcripts.context_usage(SAMPLES / "compacted.jsonl")
    assert usage.total == 16_665, "358 044 предсжатых токена читались бы как переполнение"
    assert usage.source == transcripts.SOURCE_COMPACT
    assert usage.notes


def test_broken_lines_are_counted_not_swallowed() -> None:
    """Две битые строки и ни одного хода с расходом: `Unknown` со счётчиком (Н3, Н12)."""
    usage = transcripts.context_usage(SAMPLES / "broken.jsonl")
    assert not usage
    assert usage.bad_lines == 2
    assert "message.usage" in usage.reason


# --- модель ---------------------------------------------------------------------------


def test_main_thread_model_is_the_last_non_synthetic_one(project: Path) -> None:
    """Последняя запись — `<synthetic>`: служебная, моделью сессии не считается."""
    view = transcripts.session_view(project / f"{SESSION}.jsonl")
    assert view.root.model.name == "claude-opus-5-5"
    assert view.root.model.source == transcripts.SOURCE_TRANSCRIPT


def test_subagent_model_comes_from_meta(project: Path) -> None:
    view = transcripts.session_view(project / f"{SESSION}.jsonl")
    model = _node(view, A1).model
    assert (model.name, model.source) == ("claude-opus-5-5", transcripts.SOURCE_META)
    assert model.inherited is True, "modelNotNamed: модель при вызове не названа"


# --- дерево агентов -------------------------------------------------------------------


def test_tree_has_three_levels(project: Path) -> None:
    """Координатор → субагент → вложенный субагент."""
    view = transcripts.session_view(project / f"{SESSION}.jsonl")
    assert view.root.kind == transcripts.KIND_SESSION
    assert [node.agent_id for node in view.root.children] == [A1, D4]
    first = _node(view, A1)
    assert sorted(node.agent_id for node in first.children) == [B2, C3]
    assert _node(view, B2).children == []


def test_nested_agent_without_parent_id_is_matched_by_tool_use_id(project: Path) -> None:
    """Запасная привязка: родитель — тот, в чьей стенограмме есть вызов с этим id."""
    view = transcripts.session_view(project / f"{SESSION}.jsonl")
    nested = _node(view, C3)
    assert nested.parent_agent_id is None
    assert nested.tool_use_id == "toolu_spawn_c3"
    assert nested in _node(view, A1).children


# --- последнее действие ---------------------------------------------------------------


def _one_call(path: Path, tool: str, payload: dict[str, str]) -> Any:
    """Стенограмма из одной записи ассистента с одним вызовом инструмента."""
    record = {
        "type": "assistant",
        "timestamp": "2026-12-03T18:00:00.000Z",
        "isSidechain": False,
        "message": {
            "role": "assistant",
            "model": "claude-opus-5-5",
            "usage": {"input_tokens": 1, "cache_read_input_tokens": 10},
            "content": [{"type": "tool_use", "name": tool, "input": payload}],
        },
    }
    path.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")
    return transcripts.session_view(path).root.last_action


def test_last_action_prefers_the_file_path(tmp_path: Path) -> None:
    """У правки цель — файл, а не описание: `file_path` впереди в `ACTION_TARGET_KEYS`."""
    action = _one_call(
        tmp_path / "edit.jsonl",
        "Edit",
        {"file_path": "tools/transcripts.py", "description": "правка"},
    )
    assert action.target == "tools/transcripts.py"


# --- вход хука ------------------------------------------------------------------------


def test_for_hook_finds_the_subagent_by_convention(project: Path) -> None:
    """`agent_id` во входе события инструмента: стенограмма субагента собирается по пути."""
    usage = transcripts.for_hook(
        {
            "transcript_path": str(project / f"{SESSION}.jsonl"),
            "session_id": SESSION,
            "agent_id": B2,
            "agent_type": "critic",
        }
    )
    assert usage.total == 20_301


# --- перечень сессий ------------------------------------------------------------------


def test_sessions_are_sorted_by_activity(project: Path) -> None:
    views = transcripts.sessions(project)
    assert [view.session_id for view in views] == [OTHER_SESSION, SESSION]
    assert views[0].root.usage.total == 16_665


def test_sessions_skip_long_untouched_ones(project: Path) -> None:
    """Доске нужны живые: `active_within` считает по файлу сессии и её субагентов."""
    now = datetime(2026, 12, 3, 20, 0, 0, tzinfo=UTC)
    old = now.timestamp() - 7200
    fresh = now.timestamp() - 60
    os.utime(project / f"{OTHER_SESSION}.jsonl", (old, old))
    os.utime(project / f"{SESSION}.jsonl", (old, old))
    subagent = project / SESSION / "subagents" / f"agent-{A1}.jsonl"
    os.utime(subagent, (fresh, fresh))
    views = transcripts.sessions(project, active_within=3600, now=now)
    assert [view.session_id for view in views] == [SESSION], (
        "сессия жива, пока пишет её субагент: главная нить в это время молчит"
    )
