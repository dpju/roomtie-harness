"""Раздел «Harness runtime» (H-172) в настоящем браузере: блоки PRD и ответ кнопкой.

Стенд — дерево `test_board_harness_browser.make_repo` (настройки и тема проекта)
плюс три PRD с названиями длины настоящих (65–80 знаков): PRD-901 с живой
арендой тимлида (процесс — этот тест) и его стенограммой, PRD-902 на этапе
«вопросы» с вопросом владельцу с вариантами, PRD-903 в работе с блокером
тимлида и остановленной арендой диспетчера. Сервер ввода — в потоке на
свободном порту петли. Кнопка варианта пишет ответ в `prd.md`, блок показывает
«Ответ записан» сразу, без нового снимка.

Данные длиной как настоящие (критик H-172): вопрос в несколько строк с
вариантами-фразами; действие владельцу пишет сам диспетчер
(`Dispatcher._owner_action` — его текст и путь журнала запуска); 14 строк
журнала доски; последнее сообщение тимлида длиннее двух строк — свёрнуто и
раскрывается кликом.

`shoot(out)` — снимки раздела в светлой и тёмной теме для критика (H-172,
визуальный пункт); тест ниже проверяет, что снимки снимаются.
"""

from __future__ import annotations

import importlib
import json
import os
import sys
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import pytest

pytest.importorskip("playwright.sync_api", reason="dev-группа: playwright не установлен (uv sync)")

from playwright.sync_api import Page
from tools_import import tool

pytestmark = [pytest.mark.browser]

ROOT = Path(__file__).resolve().parents[2]
for _path in (ROOT / "tools", Path(__file__).resolve().parent):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

harness_stand = importlib.import_module("test_board_harness_browser")
server_mod = tool("tools/board_server.py")
dispatcher: Any = tool("tools/harness_dispatcher.py")
model: Any = tool("tools/prd_model.py")
board: Any = tool("tools/board.py")
transcripts: Any = importlib.import_module("transcripts")
board_page = harness_stand.board_page
bench = harness_stand.bench

SESSION = "bbbbbbbb-1111-2222-3333-444444444444"
SUBAGENT = "c0ffee0123456789a"
PROMPT = "PRD-901: дизайн — PRD в IDEA на этапе проверки; скилл /teamlead-design"
QUESTION = (
    "Распознавать эскизы платным сервисом поставщика или оставить свой чтец на Claude? "
    "Платный точнее читает стены и проёмы, но каждый эскиз стоит денег, а снимок заказчика "
    "уходит третьей стороне; свой чтец бесплатен, но ошибается на рукописных размерах. "
    "варианты: подключить платный сервис для всех эскизов / оставить свой чтец и доучить "
    "его на рукописных размерах / решить после пилота на десяти эскизах заказчиков"
)
OPTION = "решить после пилота на десяти эскизах заказчиков"
BLOCKER = (
    "блокер — нужен ключ API поставщика фидов в переменной окружения пользователя Windows "
    "FEED_API_KEY: без него шаг 2 (проверка фида на живой выгрузке магазина) не проверяется"
)
SAY = (
    "Пишу design.md: решение — чтец эскиза остаётся своим, платный распознаватель — за флагом "
    "функции sketch_vendor и выключен по умолчанию. Разложил на четыре карточки T-301…T-304: "
    "порт SketchReader без изменений, доучивание на рукописных размерах, замер на десяти "
    "эскизах заказчиков, отчёт о расхождениях стен с подложкой. Два вопроса продакту — "
    "о бюджете пилота и о том, можно ли отправлять снимки эскизов внешнему сервису; без "
    "ответа на второй шаг 3 не начинаю, остальное идёт."
)
TITLES = {
    "PRD-901": "Эскиз владельца читается своим чтецом без ручной правки стен и проёмов",
    "PRD-902": "Платный распознаватель эскизов подключается только по слову владельца",
    "PRD-903": "Магазин загружает ассортимент YML-фидом и видит, какие карточки отклонены",
}
# Журнал доски: длина и разнобой строк как у живых сессий (критик H-172).
JOURNAL = [
    ("a1b2c3d4", "взял T-301: порт SketchReader, файлы src/adapters/sketch/reader.py"),
    ("a1b2c3d4", "verify: OK (уровень: по затронутому), вершина 5f3e2a1"),
    ("e5f6a7b8", "очередь слияний: PRD-903 шаг 1 из 3 влит в main 9c0d4e2"),
    ("e5f6a7b8", "предупреждение: tools/board_data.py правит и сессия 77aa11bb"),
    ("c9d0e1f2", "занял F-301: чтец эскиза путает дверь и окно на рукописном плане"),
    ("c9d0e1f2", "жду ответа владельца по PRD-902 — вопрос о платном распознавателе"),
    ("77aa11bb", "раздел Harness runtime: блок на PRD, ответ кнопкой"),
    ("77aa11bb", "verify: FAIL — tests/harness/test_board_data.py::test_snapshot_shape"),
    ("77aa11bb", "исправил ожидание порядка разделов, verify зелёный"),
    ("a1b2c3d4", "сдал T-301, ветка t/301-sketch-reader-port 3b4c5d6"),
    ("e5f6a7b8", "диспетчер: PRD-903.teamlead сессия умерла, статус не сдвинулся — сбой 2"),
    ("f0e1d2c3", "старт сессии: последняя запись хендоффа 2026-12-09-H-170"),
    ("f0e1d2c3", "читаю docs/harness3/architecture.md → «Уровни проверки»"),
    ("c9d0e1f2", "снимки стенда для критика: светлая и тёмная тема"),
]
SECTION = "[data-section='runtime']"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _prd(number: str, title: str, *, status: str = "", stage: str = "", questions: str = "") -> str:
    text = str(model.render_prd(number, title, "продукт", "2026-12-05"))
    if stage:
        text = model.set_line(text, model.F_STAGE, stage)
    if status:
        text = model.set_line(text, model.F_STATUS, status)
    return text.rstrip("\n") + "\n" + questions


def _jsonl(records: list[dict[str, Any]]) -> str:
    return "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records)


def _transcripts(projects: Path, started: datetime) -> None:
    stamp = started.isoformat().replace("+00:00", "Z")
    usage = {
        "input_tokens": 2000,
        "cache_read_input_tokens": 88000,
        "cache_creation_input_tokens": 0,
        "output_tokens": 50,
    }
    main = [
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
                "usage": usage,
                "content": [
                    {
                        "type": "text",
                        "text": SAY,
                    }
                ],
            },
        },
    ]
    _write(projects / f"{SESSION}.jsonl", _jsonl(main))
    sub = projects / SESSION / "subagents"
    _write(
        sub / f"agent-{SUBAGENT}.jsonl",
        _jsonl(
            [
                {
                    "type": "user",
                    "isSidechain": True,
                    "timestamp": stamp,
                    "message": {"role": "user", "content": "Прочитай модуль чтеца эскиза"},
                },
                {
                    "type": "assistant",
                    "isSidechain": True,
                    "timestamp": stamp,
                    "message": {
                        "model": "claude-sonnet-5-5",
                        "usage": {**usage, "cache_read_input_tokens": 20000},
                        "content": [
                            {"type": "text", "text": "Чтец — adapters/sketch, порт SketchReader."}
                        ],
                    },
                },
            ]
        ),
    )
    _write(
        sub / f"agent-{SUBAGENT}.meta.json",
        json.dumps(
            {"agentType": "Explore", "description": "чтец эскиза: где порт", "spawnDepth": 1}
        ),
    )


def _owner_action(repo: Path, config: Any, lease: Any) -> None:
    """Действие владельцу пишет сам диспетчер — текст и путь журнала в его формате."""

    def refuse(*_args: Any) -> Any:
        raise AssertionError("стенд: диспетчеру нужна только запись действия владельца")

    deps = dispatcher.Deps(
        snapshot=refuse,
        plan=refuse,
        launch=refuse,
        alive=refuse,
        start_build=refuse,
        notify=lambda _text: None,
        cli=refuse,
        now=lambda: datetime(2026, 12, 5, 11, 40).timestamp(),
    )
    worker = dispatcher.Dispatcher(repo, config.harness3_settings(), deps)
    worker._owner_action(lease)


def make_repo(tmp: Path) -> tuple[Path, Any, Path]:
    """Дерево стенда и каталог стенограмм (его подставляет `project_dir`)."""
    repo, config = harness_stand.make_repo(tmp)
    prd_dir = repo / "prd"
    _write(prd_dir / "ORDER", "# порядок\nPRD-902\nPRD-901\nPRD-903\n")
    prds = {
        "PRD-901-sketch-reader": _prd("PRD-901", TITLES["PRD-901"], stage=dispatcher.REVIEW_STAGE),
        "PRD-902-sketch-vendor": _prd(
            "PRD-902",
            TITLES["PRD-902"],
            stage="вопросы",
            questions=(
                f"| {QUESTION} | владелец | | |\n| Формат выгрузки | тимлид | csv | 2026-12-05 |\n"
            ),
        ),
        "PRD-903-yml-feed": _prd("PRD-903", TITLES["PRD-903"], status="IN PROGRESS (2026-12-05)"),
    }
    for folder, text in prds.items():
        _write(prd_dir / folder / "prd.md", text)
        journal = model.render_journal(folder[:7], "стенд")
        if folder.startswith("PRD-903"):
            journal += (
                "\n## 2026-12-05 — teamlead\n\n**Сделано:** шаг 1 из 3 влит\n"
                f"**Действия владельца:** {BLOCKER}\n"
            )
        _write(prd_dir / folder / "journal.md", journal)
    paths = dispatcher.Paths.of(repo, config.harness3_settings())
    started = time.time() - 47 * 60
    live, stuck = "PRD-901", "PRD-903"
    dispatcher.write_lease(
        paths.leases,
        dispatcher.Lease(
            key=f"{live}.teamlead",
            role="teamlead",
            kind="дизайн",
            prds=["PRD-901"],
            prompt=PROMPT,
            pid=os.getpid(),
            started=started,
            states={"PRD-901": "IDEA (проверка)"},
        ),
    )
    stopped = dispatcher.Lease(
        key=f"{stuck}.teamlead",
        role="teamlead",
        kind="реализация",
        prds=["PRD-903"],
        prompt="PRD-903: реализация",
        pid=0,
        started=started,
        states={"PRD-903": "IN PROGRESS"},
        failures=3,
        stopped=True,
    )
    dispatcher.write_lease(paths.leases, stopped)
    _owner_action(repo, config, stopped)
    _write(paths.heartbeat, "")
    desk = board.Board(base=repo / config.board.dir, root=repo)
    for session, line in JOURNAL:
        desk.say(f"{session}-0000-0000-0000-000000000000", line)
    projects = tmp / "projects"
    _transcripts(projects, datetime.fromtimestamp(started + 3, UTC))
    return repo, config, projects


@pytest.fixture(scope="module")
def browser_path() -> Path:
    path: Path = bench.require_browser()
    return path


@pytest.fixture
def stand(
    tmp_path: Path, browser_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Any, Path, Path]]:
    repo, config, projects = make_repo(tmp_path)
    monkeypatch.setattr(transcripts, "project_dir", lambda _root, home=None: projects)
    board_page.refresh(repo, config)
    server = server_mod.BoardServer(repo, 0, projects_dir=projects)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server, repo, browser_path
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)


def _open(context: Any, url: str, scheme: Literal["light", "dark"] = "light") -> Page:
    tab: Page = context.new_page()
    tab.emulate_media(color_scheme=scheme)
    tab.goto(url + "#tab=runtime")
    tab.wait_for_selector(f"{SECTION} [data-prd='PRD-901'] [data-agent]")
    return tab


def test_blocks_agents_and_answer_by_button(stand: tuple[Any, Path, Path], tmp_path: Path) -> None:
    server, repo, browser = stand
    with (
        bench.bench_playwright() as playwright,
        bench.launched(playwright, browser, tmp_path / "profile") as context,
    ):
        tab = _open(context, server.url)
        order = tab.eval_on_selector_all(
            f"{SECTION} [data-prd]", "els => els.map(e => e.dataset.prd)"
        )
        assert order == ["PRD-902", "PRD-901", "PRD-903"]
        live = tab.locator(f"{SECTION} [data-prd='PRD-901']")
        assert live.locator("[data-agent]").count() == 2, "сессия тимлида и её субагент"
        assert "claude-opus-5-5" in live.inner_text()
        link = live.locator("a.board-runtime-number")
        assert link.get_attribute("target") == "_blank"
        assert (link.get_attribute("href") or "").endswith("prd/PRD-901-sketch-reader/prd.md")
        blocked = tab.locator(f"{SECTION} [data-prd='PRD-903']")
        assert blocked.locator(".board-runtime-blocker", has_text="блокер").count() == 1
        say = live.locator(".board-runtime-say").first
        assert say.get_attribute("open") is None
        folded = say.locator("summary").bounding_box()
        say.locator("summary").click()
        assert say.get_attribute("open") is not None
        unfolded = say.locator("summary").bounding_box()
        assert folded and unfolded and unfolded["height"] > folded["height"] * 1.5, "обрезка снята"
        journal = tab.locator(f"{SECTION} .board-runtime-journal .board-runtime-journal-entry")
        assert journal.count() == len(JOURNAL)
        stuck = tab.locator(f"{SECTION} [data-prd='PRD-903'] .board-runtime-dispatcher")
        assert "перезапусков больше нет; журнал запуска" in stuck.inner_text()
        assert stuck.locator("wbr").count() > 0, "путь журнала переносится по разделителю"
        asked = tab.locator(
            f"{SECTION} [data-prd='PRD-902'] .board-runtime-question .board-runtime-action-text"
        )
        assert "варианты:" not in asked.inner_text(), "варианты — кнопками, не текстом (F-262)"
        assert asked.inner_text().endswith("рукописных размерах.")
        tab.click(f"{SECTION} [data-prd='PRD-902'] [data-option='{OPTION}']")
        tab.wait_for_selector(f"{SECTION} [data-prd='PRD-902'] .board-runtime-answered")
        text = (repo / "prd" / "PRD-902-sketch-vendor" / "prd.md").read_text(encoding="utf-8")
        assert f"| {QUESTION} | владелец | {OPTION} | " in text


def shoot(out: Path, tmp: Path) -> list[Path]:
    """Снимки раздела в светлой и тёмной теме — для критика: свёрнутое и раскрытое сообщение."""
    repo, config, projects = make_repo(tmp)
    original = transcripts.project_dir
    transcripts.project_dir = lambda _root, home=None: projects
    try:
        board_page.refresh(repo, config)
    finally:
        transcripts.project_dir = original
    server = server_mod.BoardServer(repo, 0, projects_dir=projects)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    shots: list[Path] = []
    try:
        with (
            bench.bench_playwright() as playwright,
            bench.launched(playwright, bench.require_browser(), tmp / "profile") as context,
        ):
            schemes: tuple[Literal["light", "dark"], ...] = ("light", "dark")
            for scheme in schemes:
                tab = _open(context, server.url, scheme)
                tab.set_viewport_size({"width": 1440, "height": 1100})
                path = out / f"runtime-{scheme}.png"
                tab.screenshot(path=str(path), full_page=True)
                shots.append(path)
                # Отдельный снимок: последнее сообщение тимлида раскрыто кликом.
                tab.click(f"{SECTION} [data-prd='PRD-901'] .board-runtime-say summary")
                tab.wait_for_selector(f"{SECTION} [data-prd='PRD-901'] .board-runtime-say[open]")
                path = out / f"runtime-{scheme}-say-open.png"
                tab.screenshot(path=str(path), full_page=True)
                shots.append(path)
                tab.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)
    return shots
