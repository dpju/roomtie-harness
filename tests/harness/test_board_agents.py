"""Раздел «Агенты» доски 2.0 и флаги «нужен владелец» (H-117).

Эпизод 3.12.2026: пять живых сессий в дереве, и какая ждёт ответа или
разрешения, владелец узнавал, переключая вкладки. Здесь проверяется то, чем
раздел может молча соврать:

* дерево теряет уровень (вложенный субагент не под своим родителем);
* у карточки пустое поле модели — решение владельца Р4 делает модель
  обязательной: имя или «модель не читается: причина»;
* флаг «нужен владелец» не ставится по `PermissionRequest`/`Notification` или
  не снимается следующим `PostToolUse`/`UserPromptSubmit` — доска либо молчит,
  либо кричит о давно отвеченном;
* хук не подключён к событию в настройках — проверка «работает», но молчит
  (F-002).

Стенограммы — синтетические образцы `bad_samples/transcripts/` (H-105), доска и
реестр — во временном дереве.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
SAMPLES = Path(__file__).parent / "bad_samples" / "transcripts"
SETTINGS = ROOT / ".claude" / "settings.json"

SESSION = "11111111-2222-3333-4444-555555555555"
LOOP_SESSION = "77777777-6666-5555-4444-333333333333"
LOST_SESSION = "00000000-dead-beef-0000-000000000000"
A1 = "a1000000000000001"
B2 = "b2000000000000002"
C3 = "c3000000000000003"
D4 = "d4000000000000004"

if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


board = tool("tools/board.py")
harness_config = tool("tools/harness_config.py")
transcripts = tool("tools/transcripts.py")
context_budget = tool("tools/context_budget.py")


_AGENTS: list[Any] = []


def agents() -> Any:
    """Модуль раздела, загружаемый при первом вызове, а не при сборе тестов.

    Ленивая загрузка — обход F-208 до H-129: тогда соседние модули тестов
    подменяли `harness_config` в `sys.modules`. Теперь копия модуля одна
    (`tools_import.tool`), и обход лишь не мешает.
    """
    if not _AGENTS:
        _AGENTS.append(tool("tools/board_sections/agents.py"))
    return _AGENTS[0]


board_hook = tool("tools/hooks/board_hook.py")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    (path / ".harness").mkdir(parents=True)
    shutil.copy(ROOT / ".harness" / "config.toml", path / ".harness" / "config.toml")
    return path


@pytest.fixture
def config(repo: Path) -> Any:
    return harness_config.load(repo)


@pytest.fixture
def desk(repo: Path, config: Any) -> Any:
    return board.Board(base=repo / config.board.dir, root=repo)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Каталог стенограмм: сессия с тремя уровнями агентов (H-105)."""
    directory = tmp_path / "transcripts"
    directory.mkdir()
    shutil.copyfile(SAMPLES / "main-thread.jsonl", directory / f"{SESSION}.jsonl")
    shutil.copytree(SAMPLES / "subagents", directory / SESSION / "subagents")
    return directory


def _live(desk: Any, session: str, transcript: Path | None, task: str | None = None) -> None:
    desk.register(session)
    if task:
        desk.note_task(session, task)
    if transcript is not None:
        desk.note_transcript(session, str(transcript))


def _build(repo: Path, config: Any, tmp_path: Path) -> dict[str, Any]:
    result: dict[str, Any] = agents().build(repo, config, home=tmp_path / "home")
    return result


def _walk(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for node in nodes:
        found.append(node)
        found.extend(_walk([*node["children"], *node["finished_children"]]))
    return found


def _find(data: dict[str, Any], key_tail: str) -> dict[str, Any]:
    nodes = _walk([*data["sessions"], *data["loop"]])
    found = [node for node in nodes if node["key"].endswith(key_tail)]
    assert found, f"узел {key_tail} не найден среди {[node['key'] for node in nodes]}"
    return found[0]


def _write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.write_text(
        "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
        encoding="utf-8",
    )


def _assistant(session: str, model: str, *, entrypoint: str = "claude-vscode") -> dict[str, Any]:
    return {
        "type": "assistant",
        "timestamp": "2026-12-03T16:00:00.000Z",
        "isSidechain": False,
        "entrypoint": entrypoint,
        "sessionId": session,
        "message": {
            "role": "assistant",
            "model": model,
            "content": [{"type": "text", "text": "ответ"}],
            "usage": {"input_tokens": 1, "cache_read_input_tokens": 450_000},
        },
    }


# --- дерево ---------------------------------------------------------------------------


def test_tree_has_three_levels(
    repo: Path, config: Any, desk: Any, project: Path, tmp_path: Path
) -> None:
    _live(desk, SESSION, project / f"{SESSION}.jsonl", task="H-117")
    data = _build(repo, config, tmp_path)["data"]
    [session] = data["sessions"]
    assert (session["role"], session["task"]) == (agents().ROLE_COORDINATOR, "H-117")
    level_one = {node["key"].rsplit("/", 1)[1] for node in session["children"]}
    assert level_one == {A1, D4}, "незавершённые субагенты первого уровня"
    a1 = _find(data, A1)
    assert a1["task"] == "Замерить расход контекста по стенограммам"
    nested = {node["key"].rsplit("/", 1)[1] for node in a1["finished_children"]}
    assert B2 in nested, "вложенный по parentAgentId — под родителем"
    assert all(node["finished"] for node in a1["finished_children"])
    assert a1["children"] == [], "завершённые свёрнуты отдельным списком, число — на родителе"


def test_every_card_has_model_or_reason(
    repo: Path, config: Any, desk: Any, project: Path, tmp_path: Path
) -> None:
    synthetic_only = project / "22222222-0000-0000-0000-000000000000.jsonl"
    _write_jsonl(synthetic_only, [_assistant(synthetic_only.stem, transcripts.SYNTHETIC_MODEL)])
    _live(desk, SESSION, project / f"{SESSION}.jsonl")
    _live(desk, synthetic_only.stem, synthetic_only)
    data = _build(repo, config, tmp_path)["data"]
    nodes = _walk(data["sessions"])
    assert len(nodes) >= 6
    for node in nodes:
        text = node["model"]["text"]
        assert text.strip(), node["key"]
        assert node["model"]["known"] or text.startswith(agents().MODEL_UNKNOWN_PREFIX), text
    # Последняя запись главной нити — `<synthetic>`: моделью считается предыдущая.
    assert _find(data, SESSION)["model"]["text"] == "claude-opus-5-5"
    only = _find(data, synthetic_only.stem)["model"]
    assert not only["known"] and only["text"].startswith(agents().MODEL_UNKNOWN_PREFIX)
    lost = _find(data, D4)["model"]
    assert not lost["known"] and len(lost["text"]) > len(agents().MODEL_UNKNOWN_PREFIX)


def test_context_level_follows_budget_thresholds(
    repo: Path, config: Any, desk: Any, tmp_path: Path, project: Path
) -> None:
    heavy = project / "33333333-0000-0000-0000-000000000000.jsonl"
    _write_jsonl(heavy, [_assistant(heavy.stem, "claude-opus-5-5")])
    _live(desk, heavy.stem, heavy)
    context = _find(_build(repo, config, tmp_path)["data"], heavy.stem)["context"]
    assert (context["level"], context["percent"]) == (context_budget.WARN, 45)


def test_pending_mail_counted_per_recipient(
    repo: Path, config: Any, desk: Any, project: Path, tmp_path: Path
) -> None:
    mailbox = agents().agent_mailbox
    directory = mailbox.mailbox_dir(repo)
    directory.mkdir(parents=True)
    _write_jsonl(
        mailbox.box_path(directory, SESSION),
        [
            {"id": "m1", "at": "x", "to_session": SESSION, "to_agent": A1, "text": "раз"},
            {"id": "m2", "at": "x", "to_session": SESSION, "to_agent": None, "text": "два"},
            {"id": "m3", "at": "x", "to_session": SESSION, "to_agent": None, "text": "три"},
        ],
    )
    _write_jsonl(mailbox.delivered_path(directory, SESSION), [{"id": "m3", "at": "x"}])
    _live(desk, SESSION, project / f"{SESSION}.jsonl")
    data = _build(repo, config, tmp_path)["data"]
    assert _find(data, SESSION)["mailbox"] == 1
    assert _find(data, A1)["mailbox"] == 1


# --- флаги «нужен владелец» -------------------------------------------------------------


def _event(name: str, **extra: Any) -> dict[str, Any]:
    return {"hook_event_name": name, "session_id": SESSION, **extra}


def test_permission_request_flags_and_post_tool_use_clears(
    repo: Path, config: Any, desk: Any, project: Path, tmp_path: Path
) -> None:
    _live(desk, SESSION, project / f"{SESSION}.jsonl")
    refreshed: list[int] = []
    board_hook.handle(
        _event("PermissionRequest", tool_name="Bash", tool_input={"command": "git status"}),
        desk,
        refresh=lambda: refreshed.append(1),
    )
    assert refreshed == [1], "флаг поставлен — снимок собирается сразу, без ожидания события"
    data = _build(repo, config, tmp_path)["data"]
    [flag] = _find(data, SESSION)["flags"]
    assert flag["label"] == "ждёт подтверждения"
    assert "git status" in flag["detail"]
    assert data["count"] == 1 and data["sessions"][0]["key"] == SESSION
    board_hook.handle(_event("PostToolUse", tool_name="Bash", tool_input={}), desk)
    after = _build(repo, config, tmp_path)["data"]
    assert _find(after, SESSION)["flags"] == []
    assert after["count"] is None, "нет флагов — нет счётчика на вкладке"


def test_idle_prompt_says_waiting_for_answer(
    repo: Path, config: Any, desk: Any, project: Path, tmp_path: Path
) -> None:
    _live(desk, SESSION, project / f"{SESSION}.jsonl")
    board_hook.handle(
        _event("Notification", notification_type="idle_prompt", message="Claude is waiting"),
        desk,
    )
    [flag] = _find(_build(repo, config, tmp_path)["data"], SESSION)["flags"]
    assert flag["label"] == "ждёт ответа"
    board_hook.handle(_event("UserPromptSubmit", prompt="продолжай"), desk)
    assert _find(_build(repo, config, tmp_path)["data"], SESSION)["flags"] == []


def test_registry_question_flags_session_by_task(
    repo: Path, config: Any, desk: Any, project: Path, tmp_path: Path
) -> None:
    records = repo / config.registry.dir
    records.mkdir(parents=True)
    for number, asked, status in (
        ("Q-007", "2026-12-04, H-117 (сессия 11111111)", "открыт"),
        ("Q-008", "2026-12-04, H-118", "открыт"),
        ("Q-009", "2026-12-04, H-117", "отвечен (2026-12-04)"),
    ):
        (records / f"{number}-vopros.md").write_text(
            f"# {number}. Вопрос\n\n**Вид:** вопрос\n**Статус:** {status}\n**Задан:** {asked}\n"
            "**Блокирует:** ничего\n**Умолчание:** нет — ждём\n**Источник:** тест\n"
            "**Ответ владельца:** нет\n**Реализация:** нет\n\n## Суть\n\nВопрос.\n",
            encoding="utf-8",
        )
    _live(desk, SESSION, project / f"{SESSION}.jsonl", task="H-117")
    data = _build(repo, config, tmp_path)["data"]
    labels = [flag["label"] for flag in _find(data, SESSION)["flags"]]
    # Ожидания сессия не объявила — спросила и работает дальше (H-142).
    assert labels == ["спросил Q-007"]


def test_subagent_flag_lands_on_its_node(
    repo: Path, config: Any, desk: Any, project: Path, tmp_path: Path
) -> None:
    _live(desk, SESSION, project / f"{SESSION}.jsonl")
    board_hook.handle(_event("PermissionRequest", agent_id=B2, tool_name="Write"), desk)
    data = _build(repo, config, tmp_path)["data"]
    assert [flag["label"] for flag in _find(data, B2)["flags"]] == ["ждёт подтверждения"]
    assert _find(data, SESSION)["flags"] == []
    assert data["sessions"][0]["children"][0]["key"].endswith(A1), "ветка с флагом — первой"
    # Чужой субагент работает — флаг B2 стоит; свой PostToolUse — снят.
    board_hook.handle(_event("PostToolUse", agent_id=C3, tool_name="Read"), desk)
    assert _find(_build(repo, config, tmp_path)["data"], B2)["flags"]
    board_hook.handle(_event("PostToolUse", agent_id=B2, tool_name="Write"), desk)
    assert _find(_build(repo, config, tmp_path)["data"], B2)["flags"] == []


# --- подключение и общий код ----------------------------------------------------------


# --- смена координатора (H-121) -------------------------------------------------------


# --- H-142: «заблокирован — ждёт тебя» отдельно от «спросил, работает дальше» ---------


QUESTION_TEXT = (
    "# {number}. Шаг оси\n\n**Вид:** вопрос\n**Статус:** открыт\n"
    "**Задан:** 2026-12-06, H-117 (сессия {session})\n**Блокирует:** ничего\n"
    "**Умолчание:** недели\n**Источник:** тест\n**Ответ владельца:** нет\n"
    "**Реализация:** нет\n\n## Суть\n\nКакой шаг у оси? Пояснение целиком.\n\n"
    "## Варианты\n\n- А. Недели — цена: дёшево\n- Б. Дни — цена: вдвое дольше\n"
)


def _hook_wait(desk: Any, question: str | None, *, unblock: bool = True) -> None:
    """Флаг ждущего хука `Stop` (H-143): как его пишет `board_unblock.stop_wait`."""
    desk.set_waiting(SESSION, None, board.WAITING_INPUT, event="Stop", detail="на вопрос")
    desk.annotate_waiting(
        SESSION,
        board.SESSION_FLAG_KEY,
        {
            "wait_id": "w1",
            "question": question,
            "until": 4_102_444_800.0,
            "unblock": unblock,
            "unblock_note": "ответ с доски продолжит ход",
        },
    )


def test_hook_flag_is_blocked_and_counted(
    repo: Path, config: Any, desk: Any, project: Path, tmp_path: Path
) -> None:
    _live(desk, SESSION, project / f"{SESSION}.jsonl", task="H-117")
    board_hook.handle(_event("Notification", notification_type="idle_prompt"), desk)
    data = _build(repo, config, tmp_path)["data"]
    [flag] = _find(data, SESSION)["flags"]
    assert flag["state"] == agents().STATE_BLOCKED
    assert flag["state_label"] == "заблокирован — ждёт тебя"
    assert data["count"] == 1 and data["flagged"] == 1 and data["asked"] == 0


def test_removable_blocks_get_text_or_permission_answer(
    repo: Path, config: Any, desk: Any, project: Path, tmp_path: Path
) -> None:
    _live(desk, SESSION, project / f"{SESSION}.jsonl")
    _hook_wait(desk, None)
    [flag] = _find(_build(repo, config, tmp_path)["data"], SESSION)["flags"]
    assert flag["answer"] == agents().ANSWER_TEXT and flag["window"] is None
    assert flag["wait_id"] == "w1" and flag["record"] is None
    desk.clear_waiting(SESSION, everything=True)
    desk.set_waiting(SESSION, B2, board.WAITING_PERMISSION, event="PermissionRequest", detail="x")
    desk.annotate_waiting(SESSION, B2, {"unblock": True, "wait_id": "w2", "unblock_note": "да"})
    [flag] = _find(_build(repo, config, tmp_path)["data"], B2)["flags"]
    assert flag["answer"] == agents().ANSWER_PERMISSION and flag["wait_id"] == "w2"
