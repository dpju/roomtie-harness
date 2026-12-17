"""Пропуск браузерного стенда назван в итоге `verify` (H-058).

T-130 ввела стенд `tests/browser/`: тесты исполняются в установленном
Chromium, а без браузера (сервер, CI) пропускаются с причиной, которая
начинается с `браузерный стенд: ` (`tests/browser/browser_paths.py`,
`SKIP_PREFIX`). Пропуск был виден только строкой `прочее: …` шага «шлюзы не
пропущены», а итог `verify` — `OK: все проверки пройдены`, как у прогона, где
стенд исполнился. Для кода расширения каталога это разница между проверенным в
браузере и не проверенным вовсе.

Закреплено:

* `tools/check_gates.py` различает пропуск стенда отдельным видом, не
  «прочее»; сводка для раннера несёт число таких тестов и причины;
* итоговая строка `tasks.py` называет число и причину (по образцу строки без
  реальных данных, H-028); код возврата — 0: браузера на сервере нет законно;
* прогон, где стенд исполнился, сохраняет прежний итог.

Тесты быстрого уровня: читают `tests/browser/browser_paths.py`, а он в путях
группы `plan01`, не `runner` (`tests/harness/test_levels.py` это сверяет).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from tools_import import load_file, tool

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, relative: str) -> Any:
    return load_file(ROOT / relative, name)


tasks = _load("tasks_browser_skips_test", "tasks.py")
gates = tool("tools/check_gates.py")
paths = _load("browser_paths_browser_skips_test", "tests/browser/browser_paths.py")

_, DISABLED = paths.find_browser({paths.BROWSER_ENV: ""})
_, MISSING = paths.find_browser({paths.BROWSER_ENV: "D:/нет/msedge.exe"})
PLAYWRIGHT = "dev-группа: playwright не установлен"
NO_VAR = "INTERIOR_DATA_DIR не задан: реальные данные недоступны"


def _junit(cases: list[tuple[str, str | None]]) -> str:
    """JUnit-отчёт: (имя теста, причина пропуска или None — пройден)."""
    body = []
    for name, reason in cases:
        if reason is None:
            body.append(f'<testcase classname="tests.browser.test_x" name="{name}" time="0.1"/>')
        else:
            body.append(
                f'<testcase classname="tests.browser.test_x" name="{name}" time="0">'
                f'<skipped type="pytest.skip" message="{reason}">x</skipped></testcase>'
            )
    return (
        '<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="pytest">'
        + "".join(body)
        + "</testsuite></testsuites>"
    )


def _cases(tmp_path: Path, cases: list[tuple[str, str | None]]) -> list[Any]:
    report = tmp_path / "junit.xml"
    report.write_text(_junit(cases), encoding="utf-8")
    return list(gates.parse_report(report, ROOT))


# --- вид пропуска --------------------------------------------------------------------


@pytest.mark.parametrize("reason", [DISABLED], ids=["disabled"])
def test_bench_skip_is_its_own_kind_not_other(reason: str) -> None:
    assert gates.classify(reason) == gates.BROWSER
    assert gates.BROWSER in gates.KINDS
    assert gates.BROWSER != gates.OTHER


def test_summary_counts_bench_skips_with_reasons(tmp_path: Path) -> None:
    cases = _cases(
        tmp_path,
        [
            ("test_a", None),
            ("test_b", DISABLED),
            ("test_c", DISABLED),
            ("test_d", MISSING),
            ("test_e", PLAYWRIGHT),
            ("test_f", NO_VAR),
        ],
    )
    summary = gates.summary(cases)
    assert summary["skipped"] == 5
    assert summary["by_kind"][gates.BROWSER] == 3
    assert summary["by_kind"][gates.OTHER] == 0
    assert summary["by_kind"][gates.EXTRAS] == 1
    bench = summary["browser_bench_absent"]
    assert sum(bench.values()) == 3
    assert bench[DISABLED.removeprefix(paths.SKIP_PREFIX)] == 2
    assert bench[MISSING.removeprefix(paths.SKIP_PREFIX)] == 1


def test_checker_writes_bench_skips_into_the_summary_file(tmp_path: Path, capsys: Any) -> None:
    report = tmp_path / "junit.xml"
    report.write_text(_junit([("test_a", None), ("test_b", MISSING)]), encoding="utf-8")
    summary_path = tmp_path / "skips.json"
    code = gates.main(
        [
            "--report",
            str(report),
            "--summary",
            str(summary_path),
            "--root",
            str(tmp_path),
            "--gates",
            "gates",
        ]
    )
    assert code == 0, capsys.readouterr().out
    written = json.loads(summary_path.read_text(encoding="utf-8"))
    assert written["browser_bench_absent"] == {MISSING.removeprefix(paths.SKIP_PREFIX): 1}


# --- итоговая строка -----------------------------------------------------------------


def _bench(count: int, reason: str = DISABLED) -> dict[str, Any]:
    return {
        "skipped": count,
        "real_data_absent": {},
        "browser_bench_absent": {reason.removeprefix(paths.SKIP_PREFIX): count},
    }


def test_final_line_names_both_real_data_and_bench() -> None:
    summary = _bench(3, MISSING)
    summary["real_data_absent"] = {gates.NO_DATA_DIR: 77}
    line = tasks.final_line(summary)
    assert "без реальных данных: 77 тестов пропущено" in line
    assert "без браузерного стенда: 3 теста пропущено" in line
    assert MISSING.removeprefix(paths.SKIP_PREFIX) in line


@pytest.mark.parametrize(
    "summary",
    [None],
    ids=["no-summary"],
)
def test_bench_that_ran_keeps_the_full_line(summary: dict[str, Any] | None) -> None:
    assert tasks.final_line(summary) == tasks.FULL_OK == "OK: все проверки пройдены"


@pytest.fixture
def runner_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "runner"
    (root / "src").mkdir(parents=True)
    monkeypatch.setattr(tasks, "ROOT", root)
    yield root
