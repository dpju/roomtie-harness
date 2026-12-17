"""Раздел «Harness runtime» доски 3.0 (H-172): блоки PRD по арендам, агенты, действия владельца.

Эпизод: разделы «Сессии» и «Агенты» 2.0 показывали сессии, а не задачи —
владелец не видел, какие PRD в работе и что от него ждут. Критерии карточки:
блок появляется на аренду диспетчера и исчезает без неё (данные раздела);
ответ кнопкой пишется в PRD (сервер ввода, `/api/prd-answer`).

Дерево — временное, настройки — копия проекта (`[prd]`, `[harness3]`, `[board]`);
стенограммы — синтетические, в подменённом домашнем каталоге.
"""

from __future__ import annotations

import importlib
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
for _path in (ROOT / "tools", Path(__file__).resolve().parent):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

harness_config: Any = tool("tools/harness_config.py")
dispatcher: Any = tool("tools/harness_dispatcher.py")
model: Any = tool("tools/prd_model.py")
transcripts: Any = tool("tools/transcripts.py")
prd_answer: Any = tool("tools/prd_answer.py")
runtime: Any = importlib.import_module("board_sections.runtime")

NUMBER = "PRD-901"
FOLDER = f"{NUMBER}-runtime-stand"
PROMPT = f"{NUMBER}: дизайн — PRD в IDEA на этапе проверки; скилл /teamlead-design"
SESSION = "aaaaaaaa-1111-2222-3333-444444444444"
OWNER_Q = "Брать платный сервис распознавания? варианты: да / нет / позже"
TEAMLEAD_Q = "Какой формат файла выгрузки"


def prd_text(stage: str = "черновик", questions: str = "") -> str:
    text = model.render_prd(NUMBER, "Учебный PRD раздела runtime", "харнесс", "2026-12-05")
    text = model.set_line(text, model.F_STAGE, stage)
    return str(text).rstrip("\n") + "\n" + questions


QUESTIONS = (
    f"| {OWNER_Q} | владелец | | |\n"
    f"| {TEAMLEAD_Q} | тимлид | | |\n"
    "| Уже отвеченный | владелец | да | 2026-12-04 |\n"
)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def repo(tmp_path: Path) -> tuple[Path, Any]:
    root = tmp_path / "repo"
    _write(
        root / ".harness" / "config.toml", (ROOT / ".harness" / "config.toml").read_text("utf-8")
    )
    config = harness_config.load(root)
    _write(root / "prd" / "ORDER", f"# порядок\n{NUMBER}\n")
    _write(root / "prd" / FOLDER / "prd.md", prd_text())
    _write(root / "prd" / FOLDER / "journal.md", model.render_journal(NUMBER, "Учебный"))
    return root, config


def _lease(
    root: Path, config: Any, *, pid: int = 4242, stopped: bool = False, cwd: str = ""
) -> Any:
    lease = dispatcher.Lease(
        key=f"{NUMBER}.teamlead",
        role="teamlead",
        kind="дизайн",
        prds=[NUMBER],
        prompt=PROMPT,
        pid=pid,
        started=time.time() - 600,
        states={NUMBER: "IDEA (проверка)"},
        stopped=stopped,
        failures=3 if stopped else 0,
        cwd=cwd,
    )
    paths = dispatcher.Paths.of(root, config.harness3_settings())
    dispatcher.write_lease(paths.leases, lease)
    return lease


def _build(
    root: Path,
    config: Any,
    *,
    alive: bool = True,
    home: Path | None = None,
    now: float | None = None,
) -> Any:
    return runtime.build(
        root,
        config,
        alive=lambda _pid: alive,
        home=home or root.parent / "home",
        worktrees=lambda _root: {},
        now=now,
    )["data"]


def test_block_appears_with_live_lease_and_disappears_without(repo: tuple[Path, Any]) -> None:
    root, config = repo
    assert _build(root, config)["blocks"] == []
    _lease(root, config)
    data = _build(root, config)
    [block] = data["blocks"]
    assert block["number"] == NUMBER and block["title"] == "Учебный PRD раздела runtime"
    assert block["status"] == "IDEA (черновик)"
    assert block["why"] == ["lease"]
    assert block["link"].endswith(f"prd/{FOLDER}/prd.md")
    [agent] = block["agents"]
    assert agent["role"] == "teamlead" and agent["kind"] == "дизайн" and agent["pid"] == 4242
    assert agent["model"]["known"] is False, "стенограммы нет — модель с причиной"
    # Процесс аренды умер — блока нет; аренды нет — тоже нет.
    assert _build(root, config, alive=False)["blocks"] == []
    paths = dispatcher.Paths.of(root, config.harness3_settings())
    dispatcher.drop_lease(paths.leases, f"{NUMBER}.teamlead")
    assert _build(root, config)["blocks"] == []


def test_stopped_lease_action_names_the_restart_command(repo: tuple[Path, Any]) -> None:
    # H-195, п. 2: ждущая запись диспетчера несёт команду снятия дословно;
    # запись о снятой остановке ждущей не считается.
    root, config = repo
    lease = _lease(root, config, pid=0, stopped=True)
    paths = dispatcher.Paths.of(root, config.harness3_settings())
    actions = paths.home / dispatcher.OWNER_ACTIONS_NAME
    dispatcher.append_owner_action(actions, lease, "завершилась 3 раза", now=time.time())
    data = _build(root, config, alive=False)
    [block] = data["blocks"]
    [row] = block["dispatcher"]
    command = f"python tools/harness_dispatcher.py restart {NUMBER}.teamlead"
    assert row["waiting"] and row["restart"] == command
    assert data["dispatcher"]["actions"][0]["restart"] == command

    dispatcher.append_owner_action(
        actions, lease, "остановка снята: t", now=time.time(), kind=dispatcher.ACTION_RESTART
    )
    data = _build(root, config, alive=False)
    assert [a["waiting"] for a in data["dispatcher"]["actions"]] == [False, True]
    assert data["dispatcher"]["actions"][0]["restart"] is None


def _transcript(root: Path, home: Path, started: datetime, *, programmer: bool = False) -> None:
    directory = home / ".claude" / "projects" / transcripts.encoded_name(root)
    stamp = started.isoformat().replace("+00:00", "Z")
    records = [
        {
            "type": "user",
            "entrypoint": "sdk-cli",
            "sessionId": SESSION,
            "timestamp": stamp,
            "message": {"role": "user", "content": PROMPT},
        },
        {
            "type": "assistant",
            "entrypoint": "sdk-cli",
            "sessionId": SESSION,
            "timestamp": stamp,
            "message": {
                "model": "claude-opus-5-5",
                "content": [{"type": "text", "text": "Пишу design.md: решение и карточки"}],
                "usage": {
                    "input_tokens": 1000,
                    "cache_read_input_tokens": 60000,
                    "cache_creation_input_tokens": 0,
                    "output_tokens": 10,
                },
            },
        },
    ]
    _write(directory / f"{SESSION}.jsonl", "".join(json.dumps(r) + "\n" for r in records))
    if programmer:
        subagents = directory / SESSION / "subagents"
        _write(subagents / "agent-a1b2c3d4.jsonl", json.dumps(records[0]) + "\n")
        _write(subagents / "agent-a1b2c3d4.meta.json", json.dumps({"agentType": "executor"}))


def test_agent_reads_model_context_and_last_message(repo: tuple[Path, Any]) -> None:
    root, config = repo
    lease = _lease(root, config)
    home = root.parent / "home"
    _transcript(root, home, datetime.fromtimestamp(lease.started + 5, UTC))
    [agent] = _build(root, config, home=home)["blocks"][0]["agents"]
    assert agent["model"] == {"known": True, "text": "claude-opus-5-5"}
    assert "61 тыс." in agent["context"]["text"]
    assert agent["say"] == "Пишу design.md: решение и карточки"
    assert agent["started"] == round(lease.started * 1000)


def test_lease_in_a_worktree_is_read_from_the_worktree_transcripts(
    repo: tuple[Path, Any],
) -> None:
    root, config = repo
    worktree = root.parent / f"{root.name}-wt-{NUMBER}"
    lease = _lease(root, config, cwd=str(worktree))
    home = root.parent / "home"
    _transcript(worktree, home, datetime.fromtimestamp(lease.started + 5, UTC), programmer=True)
    agents = _build(root, config, home=home)["blocks"][0]["agents"]
    assert [agent["role"] for agent in agents] == ["teamlead", "executor"]
    assert agents[0]["model"] == {"known": True, "text": "claude-opus-5-5"}
    assert "61 тыс." in agents[0]["context"]["text"]
    assert agents[0]["say"] == "Пишу design.md: решение и карточки"


def test_dispatcher_mark_age_is_taken_at_snapshot_time(repo: tuple[Path, Any]) -> None:
    root, config = repo
    _lease(root, config)
    paths = dispatcher.Paths.of(root, config.harness3_settings())
    now = time.time()
    _write(paths.heartbeat, f"{now - 3:.0f} 4242\n")
    info = _build(root, config, now=now)["dispatcher"]
    assert info["heartbeat_age"] == 3
    assert info["alive"] is True
    assert info["snapshot_at"] == round(now * 1000)
    assert info["refresh_seconds"] == config.board.refresh_seconds


def test_owner_questions_on_questions_stage_hold_block(repo: tuple[Path, Any]) -> None:
    root, config = repo
    _write(root / "prd" / FOLDER / "prd.md", prd_text("черновик", QUESTIONS))
    assert _build(root, config)["blocks"] == [], "в черновике вопросы блок не держат"
    _write(root / "prd" / FOLDER / "prd.md", prd_text("вопросы", QUESTIONS))
    data = _build(root, config)
    [block] = data["blocks"]
    assert block["why"] == ["questions"]
    assert block["questions"] == [
        {
            "text": OWNER_Q,
            "shown": "Брать платный сервис распознавания?",
            "to": "владелец",
            "variants": ["да", "нет", "позже"],
        }
    ]
    assert data["count"] == 1


# --- сервер ввода: ответ кнопкой пишется в PRD -----------------------------------------

stand = importlib.import_module("test_board_server")
tree = stand.tree
projects = stand.projects
served = stand.served


@pytest.fixture
def prd_tree(tree: Path) -> Path:
    config = tree / ".harness" / "config.toml"
    config.write_text(
        config.read_text(encoding="utf-8") + '\n[prd]\ndir = "prd"\n', encoding="utf-8"
    )
    _write(tree / "prd" / FOLDER / "prd.md", prd_text("вопросы", QUESTIONS))
    return tree


def _post(server: Any, **body: Any) -> tuple[int, dict[str, Any]]:
    status, _headers, data = stand._request(server, "POST", "/api/prd-answer", body)
    return status, json.loads(data)


def _product_box(root: Path) -> list[dict[str, Any]]:
    path = root / "var" / "desk" / "mailbox" / "product.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_button_answer_writes_prd_and_product_box(served: Any, prd_tree: Path) -> None:
    status, data = _post(
        served,
        prd=NUMBER.lower(),
        kind="question",
        question=OWNER_Q,
        option="позже",
        words="после пилота",
    )
    assert status == 200, data
    assert data["answer"] == "позже — после пилота"
    doc = model.parse_prd((prd_tree / "prd" / FOLDER / "prd.md").read_text(encoding="utf-8"))
    rows = model.table_rows(doc.value(model.F_QUESTIONS))
    assert rows[0] == [OWNER_Q, "владелец", "позже — после пилота", stand.TODAY.isoformat()]
    assert prd_answer.owner_questions(doc) == []
    [message] = _product_box(prd_tree)
    assert NUMBER in message["text"] and "позже — после пилота" in message["text"]
    # Повтор — отказ, файл не тронут.
    before = (prd_tree / "prd" / FOLDER / "prd.md").read_bytes()
    status, data = _post(served, prd=NUMBER, kind="question", question=OWNER_Q, option="да")
    assert status == 409 and "уже ответили" in data["error"]
    assert (prd_tree / "prd" / FOLDER / "prd.md").read_bytes() == before


def test_refusals_leave_prd_untouched(served: Any, prd_tree: Path) -> None:
    path = prd_tree / "prd" / FOLDER / "prd.md"
    before = path.read_bytes()
    for body, code in (
        ({"kind": "question", "question": TEAMLEAD_Q, "words": "csv"}, 409),
        ({"kind": "question", "question": "нет такого", "words": "x"}, 409),
        ({"kind": "question", "question": OWNER_Q, "words": "  "}, 409),
        ({"kind": "другое", "question": OWNER_Q, "words": "x"}, 400),
    ):
        status, data = _post(served, prd=NUMBER, **body)
        assert status == code, (body, data)
    assert path.read_bytes() == before
    assert not (prd_tree / "var" / "desk" / "mailbox" / "product.jsonl").exists()


def test_variants_and_compose() -> None:
    assert prd_answer.variants("Порог? Варианты: 0,5 / 1 / оставить.") == ("0,5", "1", "оставить")
    assert prd_answer.variants("Без вариантов") == ()
