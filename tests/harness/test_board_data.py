"""Снимок доски 2.0 (H-114): разделы, неполнота, ошибка раздела, след провала.

Снимок — то, что читает страница вместо данных в HTML, поэтому проверяется
содержание: живая сессия в нём есть, мёртвой нет, карточка — в группе своего
статуса, ошибка одного раздела остаётся в его поле и не роняет прочие, провал
сборки оставляет прежние данные и текст ошибки.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"


board = tool("tools/board.py")
harness_config = tool("tools/harness_config.py")
board_data = tool("tools/board_data.py")
board_page = tool("tools/board_page.py")


def write_config(
    repo: Path, *, theme_css: str | None = None, theme_files: str | None = None
) -> Any:
    """Настройки проекта во временном дереве — с настоящего файла, тема по выбору."""
    text = (ROOT / ".harness" / "config.toml").read_text(encoding="utf-8")
    lines = []
    skipping = False
    for line in text.splitlines():
        if skipping:
            skipping = not line.rstrip().endswith("]")
            continue
        if theme_css is not None and line.startswith("theme_css ="):
            line = f'theme_css = "{theme_css}"' if theme_css else ""
        if theme_files is not None and line.startswith("theme_files ="):
            skipping = not line.rstrip().endswith("]")
            line = theme_files
        lines.append(line)
    (repo / ".harness").mkdir(exist_ok=True)
    (repo / ".harness" / "config.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return harness_config.load(repo)


def card(repo: Path, name: str, title: str, status: str) -> None:
    (repo / "tasks" / f"{name}-slug.md").write_text(
        f"# {name}. {title}\n\n**Статус:** {status}\n", encoding="utf-8"
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "tasks").mkdir()
    card(tmp_path, "H-010", "Очередная", "в очереди")
    card(tmp_path, "H-011", "Рабочая", "в работе")
    card(tmp_path, "H-012", "Предложенная", "предложение (ждёт решения человека)")
    card(tmp_path, "H-013", "Готовая", "готово")
    (tmp_path / "tasks" / "H-TEMPLATE.md").write_text(
        "# H-XXX. Шаблон\n\n**Статус:** в очереди | в работе\n", encoding="utf-8"
    )
    outbox = tmp_path / ".claude" / "outbox"
    outbox.mkdir(parents=True)
    (outbox / "H-013.md").write_text("# отчёт\n", encoding="utf-8")
    # Раздел «Роадмап харнесса» (H-120) строится на модели H-109: ей нужны
    # дорожная карта и файл выражения коммита реализации из настроек.
    (tmp_path / "product").mkdir()
    (tmp_path / "product" / "roadmap.md").write_text("# Дорожная карта\n", encoding="utf-8")
    (tmp_path / "tools").mkdir()
    shutil.copy(TOOLS / "check_handoff.py", tmp_path / "tools" / "check_handoff.py")
    return tmp_path


@pytest.fixture
def config(repo: Path) -> Any:
    return write_config(repo, theme_css="", theme_files="theme_files = []")


@pytest.fixture
def desk(repo: Path, config: Any) -> Any:
    return board.Board(base=repo / config.board.dir, root=repo)


def section(snapshot: dict[str, Any], name: str) -> dict[str, Any]:
    return next(item for item in snapshot["sections"] if item["name"] == name)


def age(desk: Any, session_id: str, seconds: float) -> None:
    path = desk._session_path(session_id)
    record = json.loads(path.read_text(encoding="utf-8"))
    record["heartbeat"] -= seconds
    path.write_text(json.dumps(record), encoding="utf-8")


def test_snapshot_shape(repo: Path, config: Any) -> None:
    snapshot = board_data.build(repo, config, now=1_700_000_000.5, template="abc")
    assert snapshot["format"] == board_data.FORMAT
    assert snapshot["generated"] == 1_700_000_000_500
    assert snapshot["refresh_seconds"] == config.board.refresh_seconds
    assert snapshot["template"] == "abc"
    assert snapshot["failure"] is None
    names = [item["name"] for item in snapshot["sections"]]
    assert names[0] == "sessions"
    for item in snapshot["sections"]:
        assert set(item) >= {"name", "title", "order", "data", "incomplete", "error"}
        assert item["error"] is None, item


def test_live_session_in_snapshot_dead_absent(repo: Path, config: Any, desk: Any) -> None:
    desk.register("aaaa1111")
    desk.note_task("aaaa1111", "T-034")
    desk.touch("aaaa1111", "docs/FINDINGS.md")
    desk.register("stale111")
    age(desk, "stale111", board.STALE_SECONDS + 60)
    desk.register("closed11")
    desk.close("closed11")
    data = section(board_data.build(repo, config), "sessions")["data"]
    assert [row["id"] for row in data["sessions"]] == ["aaaa1111"]
    row = data["sessions"][0]
    assert row["task"] == "T-034"
    assert row["files"][0] == {
        "path": "docs/FINDINGS.md",
        "outside": False,
        "tail": "docs/FINDINGS.md",
        "ts": row["files"][0]["ts"],
    }
    assert data["count"] == 1


def test_harness_cards_grouped_by_status_template_excluded(repo: Path, config: Any) -> None:
    data = section(board_data.build(repo, config), "harness")["data"]
    groups = {group["key"]: group["cards"] for group in data["groups"]}
    assert [c["title"] for c in groups["queue"]] == ["Рабочая", "Очередная"]
    assert [c["title"] for c in groups["proposal"]] == ["Предложенная"]
    assert groups["done"][0]["report"] == "../outbox/H-013.md"
    assert groups["queue"][0]["report"] is None
    assert "Шаблон" not in json.dumps(data, ensure_ascii=False)
    assert data["count"] == 3


SECTION_GOOD = """
NAME = "good"
TITLE = "Хороший"
ORDER = 1
def collect(root, config):
    return {"data": {"count": 2}, "incomplete": ["видит половину"]}
"""
SECTION_BAD = """
NAME = "bad"
TITLE = "Плохой"
ORDER = 2
def collect(root, config):
    raise RuntimeError("bad-marker")
"""
SECTION_BROKEN = "import module_that_does_not_exist_h114\n"
SECTION_INCOMPLETE = 'NAME = "half"\nTITLE = "Без collect"\nORDER = 3\n'


def test_section_error_stays_in_its_field(tmp_path: Path, repo: Path, config: Any) -> None:
    sections = tmp_path / "sections"
    sections.mkdir()
    (sections / "good.py").write_text(SECTION_GOOD, encoding="utf-8")
    (sections / "bad.py").write_text(SECTION_BAD, encoding="utf-8")
    (sections / "broken.py").write_text(SECTION_BROKEN, encoding="utf-8")
    (sections / "half.py").write_text(SECTION_INCOMPLETE, encoding="utf-8")
    (sections / "_private.py").write_text("raise SystemExit", encoding="utf-8")
    snapshot = board_data.build(repo, config, sections_dir=sections)
    good = section(snapshot, "good")
    assert good["data"] == {"count": 2}
    assert good["incomplete"] == ["видит половину"]
    assert good["error"] is None
    bad = section(snapshot, "bad")
    assert bad["data"] is None
    assert "bad-marker" in bad["error"]
    assert "module_that_does_not_exist_h114" in section(snapshot, "broken")["error"]
    assert "collect" in section(snapshot, "half")["error"]
    assert [item["name"] for item in snapshot["sections"]][:2] == ["good", "bad"]
    assert "_private" not in [item["name"] for item in snapshot["sections"]]


def test_js_round_trip_and_angle_brackets_escaped(repo: Path, config: Any, desk: Any) -> None:
    desk.say("aaaa1111", "<script>alert(1)</script>")
    snapshot = board_data.build(repo, config)
    text = board_data.to_js(snapshot)
    assert text.startswith("window.__BOARD__ = ")
    assert "<script>" not in text
    assert board_data.parse_js(text) == snapshot
    journal = section(board_data.parse_js(text), "sessions")["data"]["journal"]
    assert journal[0]["text"] == "<script>alert(1)</script>"


def test_write_is_atomic_file_in_board_dir(repo: Path, config: Any) -> None:
    path = board_data.write(repo, board_data.build(repo, config), config)
    assert path == repo / config.board.dir / "board-data.js"
    assert board_data.read(path) is not None
    assert [p.name for p in path.parent.iterdir() if p.name.endswith(".tmp")] == []


def test_failure_keeps_previous_data(repo: Path, config: Any, desk: Any) -> None:
    desk.register("aaaa1111")
    first = board_data.build(repo, config, now=1_700_000_000)
    board_data.write(repo, first, config)
    board_data.mark_failure(repo, config, RuntimeError("boom-marker"), now=1_700_000_100)
    after = board_data.read(board_data.data_path(repo, config))
    assert after is not None
    assert after["failure"] == {"at": 1_700_000_100_000, "text": "RuntimeError: boom-marker"}
    assert after["generated"] == first["generated"], "возраст данных не обнуляется"
    assert after["sections"] == first["sections"]


def test_refresh_failure_marks_snapshot_and_raises(
    repo: Path, config: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    board_page.refresh(repo, config)

    def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("boom-marker")

    monkeypatch.setattr(board_page.board_data, "build", broken)
    with pytest.raises(RuntimeError, match="boom-marker"):
        board_page.refresh(repo, config)
    after = board_data.read(board_data.data_path(repo, config))
    assert after is not None
    assert "boom-marker" in after["failure"]["text"]
    assert after["sections"], "прежние данные остаются"
