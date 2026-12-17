"""Снимок доски без хуков: `board_server.SnapshotKeeper` (H-187, F-271).

Хуки интерактивных сессий собирают снимок; роли 3.0 в worktree хуков не дают,
и при молчащей сессии снимок стоял — «метка 15 мин назад» при живом
диспетчере. Часы и сон подложные: 60 с без хуков проходят мгновенно.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]

board_data: Any = tool("tools/board_data.py")
board_server: Any = tool("tools/board_server.py")
dispatcher: Any = tool("tools/harness_dispatcher.py")
harness_config: Any = tool("tools/harness_config.py")

START = 1_797_000_000.0
WITHOUT_HOOKS = 60.0


@pytest.fixture
def repo(tmp_path: Path) -> tuple[Path, Any]:
    root = tmp_path / "repo"
    (root / ".harness").mkdir(parents=True)
    (root / ".harness" / "config.toml").write_text(
        (ROOT / ".harness" / "config.toml").read_text("utf-8"), encoding="utf-8", newline="\n"
    )
    return root, harness_config.load(root)


class Clock:
    """Часы хранителя и его сон: сон двигает часы и считает возраст снимка."""

    def __init__(self, keeper: Any, stop: threading.Event) -> None:
        self.now = START
        self.keeper = keeper
        self.stop = stop
        self.ages: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        age = self.keeper.age(self.now)
        self.ages.append(float("inf") if age is None else age)
        if self.now - START >= WITHOUT_HOOKS:
            self.stop.set()


def _run(root: Path, config: Any) -> tuple[list[float], Clock]:
    paths = dispatcher.Paths.of(root, config.harness3_settings())
    built: list[float] = []

    def refresh(now: float) -> None:
        built.append(now)
        board_data.write(root, {"generated": round(now * 1000)}, config)

    stop = threading.Event()
    holder: dict[str, Clock] = {}
    keeper = board_server.SnapshotKeeper(
        root,
        config,
        busy=lambda: dispatcher.any_live_lease(paths.leases),
        refresh=refresh,
        clock=lambda: holder["clock"].now,
    )
    holder["clock"] = Clock(keeper, stop)
    keeper.run(stop, sleep=holder["clock"].sleep)
    return built, holder["clock"]


def _lease(root: Path, config: Any, pid: int) -> None:
    paths = dispatcher.Paths.of(root, config.harness3_settings())
    dispatcher.write_lease(
        paths.leases,
        dispatcher.Lease(
            "PRD-001.teamlead", "teamlead", "реализация", ["PRD-001"], "", pid, START, {}
        ),
    )


def test_snapshot_stays_younger_than_the_period_with_a_lease_and_no_hooks(
    repo: tuple[Path, Any],
) -> None:
    root, config = repo
    _lease(root, config, pid=4242)
    built, clock = _run(root, config)
    period = config.board.refresh_seconds
    assert max(clock.ages) <= period, clock.ages
    assert len(built) >= WITHOUT_HOOKS / period


def test_without_a_live_lease_nothing_is_built(repo: tuple[Path, Any]) -> None:
    root, config = repo
    _lease(root, config, pid=0)  # ждёт перезапуска — процесса нет
    built, _ = _run(root, config)
    assert built == []
