"""Журнал находок: архив частей (H-153, находка F-242) и запись на файл (H-190, F-272).

`docs/FINDINGS.md` дорос до 999 002 байт при пределе гигиены 1 000 000, и
каждая новая запись краснила `verify`. Журнал разделён (H-153): закрытые
части `docs/FINDINGS-<n>.md` — архив. Затем две ветки, дописавшие по записи в
конец общего файла, сливались с конфликтом всегда (F-272): запись — файл
`docs/findings/F-NNN.md`, шапка `docs/FINDINGS.md` записей не держит.

Тесты держат то, что оба перехода могли сломать молча: номер не выдаётся
повторно (в том числе занятый на другой ветке), ссылка на запись разрешается
в её файл, открытая запись архива видна в `state`, часть архива не дорастает
до предела незамеченной, форма «одна запись — один файл» проверяется, а две
ветки с новыми записями сливаются без конфликта.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]


journal = tool("tools/findings.py")
board = tool("tools/board.py")
refs = tool("tools/check_references.py")
tree_state = tool("tools/tree_state.py")


# --- временные деревья ---------------------------------------------------------


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _record(number: str, status: str = "исправлено") -> str:
    head = f"## F-{number}. Запись {number}\n\n**Найдено:** тест.\n\n"
    return head + f"**Статус:** {status}.\n\n---\n\n"


def _record_file(root: Path, number: str, status: str = "исправлено") -> Path:
    return _write(
        root / "docs" / "findings" / f"F-{number}.md", journal.record_body(_record(number, status))
    )


PREAMBLE = "# Журнал находок\n\n## Форма записи\n\n```\n## F-NNN. Утверждение\n```\n\n---\n\n"


@pytest.fixture
def split_tree(tmp_path: Path) -> Path:
    """Наибольший номер архива (F-050) и открытая запись — в архиве; F-010 — файлом."""
    _write(tmp_path / "docs" / "FINDINGS-1.md", _record("050", "открыто — ждёт владельца"))
    _write(tmp_path / "docs" / "FINDINGS.md", PREAMBLE)
    _record_file(tmp_path, "010")
    (tmp_path / "tasks").mkdir()
    return tmp_path


def _git(root: Path, *args: str) -> str:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(
        {
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
        }
    )
    done = subprocess.run(
        ["git", *args], cwd=root, env=env, check=False, capture_output=True, text=True
    )
    assert done.returncode == 0, f"git {' '.join(args)}: {done.stdout}{done.stderr}"
    return done.stdout


def _repo(root: Path) -> None:
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "core.autocrlf", "false")
    _git(root, "config", "commit.gpgsign", "false")
    _git(root, "config", "core.hooksPath", ".no-hooks")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")


# --- чтение журнала и выдача номера ---------------------------------------------


def test_files_are_read_in_order_archive_header_records(split_tree: Path) -> None:
    _write(split_tree / "docs" / "FINDINGS-10.md", _record("060"))
    _write(split_tree / "docs" / "FINDINGS-2.md", _record("055"))
    _write(split_tree / "docs" / "FINDINGS-old.md", _record("070"))
    _record_file(split_tree, "002")
    names = [path.name for path in journal.journal_files(split_tree)]
    assert names == [
        "FINDINGS-1.md",
        "FINDINGS-2.md",
        "FINDINGS-10.md",
        "FINDINGS.md",
        "F-002.md",
        "F-010.md",
    ]
    assert journal.numbers(split_tree) == {2, 10, 50, 55, 60}
    assert journal.places(split_tree)["010"] == "docs/findings/F-010.md"


def test_reserve_counts_the_archive_and_record_files(split_tree: Path) -> None:
    desk = board.Board(base=split_tree / "board", root=split_tree)
    assert desk.reserve("F") == "F-051"
    # Файл под номер доски занимает номер и без дописанной записи.
    _write(split_tree / "docs" / "findings" / "F-070.md", "")
    assert desk.reserve("F") == "F-071"


def test_reserve_counts_a_record_file_only_on_another_branch(tmp_path: Path) -> None:
    """Запись на ветке в дереве `main` не видна — номер берётся из дерева ветки."""
    root = tmp_path / "repo"
    _write(root / "docs" / "FINDINGS.md", PREAMBLE)
    _record_file(root, "013")
    _repo(root)
    _git(root, "switch", "-q", "-c", "t/other")
    _record_file(root, "120")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "запись")
    _git(root, "switch", "-q", "main")
    desk = board.Board(base=tmp_path / "board", root=root)
    assert desk.reserve("F") == "F-121"


def test_two_branches_add_a_record_each_and_merge_without_conflict(tmp_path: Path) -> None:
    """Регрессия F-272: ветки от одной базы пишут по записи, `git merge` — без
    конфликта, обе записи на месте, форма журнала цела."""
    root = tmp_path / "repo"
    _write(root / "docs" / "FINDINGS.md", PREAMBLE)
    _record_file(root, "270")
    _repo(root)
    _git(root, "switch", "-q", "-c", "p/PRD-015")
    _record_file(root, "271", "открыто")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "F-271 в ветке PRD")
    _git(root, "switch", "-q", "main")
    _record_file(root, "272", "открыто")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "F-272 в main")
    _git(root, "switch", "-q", "p/PRD-015")
    _git(root, "merge", "--no-ff", "--no-edit", "main")
    assert {"270", "271", "272"} <= set(journal.records(root))
    assert journal.form_problems(root) == []


# --- ссылки на записи -----------------------------------------------------------


def test_reference_to_archive_and_record_file_resolves(
    split_tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(refs, "ROOT", split_tree)
    known = refs.findings()
    assert {"010", "050"} <= known
    assert refs.finding_problems("doc.md:1", "см. F-050 и F-010", known) == []
    (wrong,) = refs.finding_problems("doc.md:1", "см. F-050 и F-099", known)
    assert "F-099" in wrong.message and "docs/findings/" in wrong.message


def test_link_must_lead_to_the_file_holding_the_record(split_tree: Path) -> None:
    places = journal.places(split_tree)
    assert (
        refs.link_problems("t.md:1", "[F-050](../docs/FINDINGS-1.md)", places, "tasks/t.md") == []
    )
    assert (
        refs.link_problems("t.md:1", "[F-010](../docs/findings/F-010.md)", places, "tasks/t.md")
        == []
    )
    assert refs.link_problems("x.md:1", "[F-010](F-010.md)", places, "docs/findings/F-011.md") == []
    (problem,) = refs.link_problems("t.md:1", "[F-010](../docs/FINDINGS.md)", places, "tasks/t.md")
    assert "docs/findings/F-010.md" in problem.message and "relink" in problem.message
    # Имя верное, каталог нет: цель считается от файла со ссылкой.
    (problem,) = refs.link_problems("t.md:1", "[F-050](FINDINGS-1.md)", places, "tasks/t.md")
    assert "docs/FINDINGS-1.md" in problem.message


def test_open_record_of_archive_and_of_record_file_is_in_state(split_tree: Path) -> None:
    _record_file(split_tree, "011", "открыто — карточка H-999")
    lines = tree_state.section_findings(split_tree)
    assert any(line.startswith("F-050.") for line in lines), lines
    assert any(line.startswith("F-011.") for line in lines), lines
    assert not any(line.startswith("F-010.") for line in lines), lines


# --- проверка `check`: запас архива и форма «одна запись — один файл» -------------


def test_archive_file_near_the_limit_asks_to_split_it(split_tree: Path) -> None:
    _write(split_tree / "docs" / "FINDINGS-1.md", _record("050") + "x" * 950_000 + "\n")
    (problem,) = journal.headroom_problems(split_tree)
    assert problem.startswith("docs/FINDINGS-1.md: ")
    assert journal.main(["--root", str(split_tree), "check"]) == 1


def test_journal_with_headroom_and_form_passes(split_tree: Path) -> None:
    _write(split_tree / "docs" / "FINDINGS-1.md", _record("050") + "x" * 850_000 + "\n")
    assert journal.headroom_problems(split_tree) == []
    assert journal.main(["--root", str(split_tree), "check"]) == 0


def test_record_in_two_files_is_a_problem(split_tree: Path) -> None:
    _write(split_tree / "docs" / "FINDINGS-2.md", _record("010"))
    (problem,) = journal.headroom_problems(split_tree)
    assert "F-010" in problem


def test_record_appended_to_header_or_archive_is_a_form_problem(split_tree: Path) -> None:
    _write(split_tree / "docs" / "FINDINGS.md", PREAMBLE + _record("200"))
    _write(split_tree / "docs" / "FINDINGS-1.md", _record("050") + _record("201"))
    header, archive = journal.form_problems(split_tree)
    assert "F-200" in header and "split" in header
    assert "F-201" in archive and "docs/findings/F-NNN.md" in archive


@pytest.mark.parametrize(
    ("name", "text", "needle"),
    [
        ("F-020.md", _record("020") + _record("021"), "заголовки: F-020, F-021"),
        ("F-022.md", _record("023"), "заголовки: F-023"),
        ("F-024.md", "## F-024. Без статуса\n", "полей «Статус» 0"),
        ("F-025.md", _record("025") + "**Статус:** исправлено.\n", "полей «Статус» 2"),
        ("notes.md", "заметка\n", "только записи F-NNN.md"),
    ],
)
def test_record_file_holds_exactly_one_record_with_one_status(
    split_tree: Path, name: str, text: str, needle: str
) -> None:
    """Склейка двух записей или двух правок статуса в одном файле — ошибка."""
    _write(split_tree / "docs" / "findings" / name, text)
    found = journal.form_problems(split_tree)
    assert found and all(problem.startswith(f"docs/findings/{name}: ") for problem in found)
    assert any(needle in problem for problem in found), found


# --- перенос записей из шапки в файлы ------------------------------------------


def test_split_moves_records_to_files_shifts_links_and_relinks(split_tree: Path) -> None:
    active = split_tree / "docs" / "FINDINGS.md"
    linked = (
        "## F-012. Запись 12\n\nСм. [ADR](adr/0001-x.md), [код](../tools/x.py),"
        " [F-011](FINDINGS.md).\n\n**Статус:** открыто.\n\n---\n\n"
    )
    _write(active, PREAMBLE + _record("011") + linked)
    card = _write(split_tree / "tasks" / "T-001-x.md", "Источник: [F-011](../docs/FINDINGS.md).\n")
    handoff = _write(
        split_tree / "docs" / "handoff" / "2026-12-08-T-001.md", "[F-011](../FINDINGS.md)\n"
    )

    assert journal.main(["--root", str(split_tree), "split"]) == 0

    assert active.read_text(encoding="utf-8") == PREAMBLE.rstrip() + "\n"
    folder = split_tree / "docs" / "findings"
    assert (folder / "F-011.md").read_text(encoding="utf-8") == journal.record_body(_record("011"))
    moved = (folder / "F-012.md").read_text(encoding="utf-8")
    assert "[ADR](../adr/0001-x.md)" in moved and "[код](../../tools/x.py)" in moved
    assert "[F-011](F-011.md)" in moved
    assert card.read_text(encoding="utf-8") == "Источник: [F-011](../docs/findings/F-011.md).\n"
    # Запись хендоффа неизменяема (H-021): её ссылка описывает журнал на свой день.
    assert handoff.read_text(encoding="utf-8") == "[F-011](../FINDINGS.md)\n"
    assert journal.form_problems(split_tree) == []


def test_split_refuses_when_a_record_file_exists(split_tree: Path) -> None:
    active = split_tree / "docs" / "FINDINGS.md"
    _write(active, PREAMBLE + _record("010"))
    with pytest.raises(journal.JournalError, match=r"F-010\.md"):
        journal.split(split_tree)
    assert journal.numbers_in_text(active.read_text(encoding="utf-8")) == {10}


def test_list_prints_every_record_with_its_status(
    split_tree: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert journal.main(["--root", str(split_tree), "list"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == [
        "F-010. Запись 010 — исправлено. (docs/findings/F-010.md)",
        "F-050. Запись 050 — открыто — ждёт владельца. (docs/FINDINGS-1.md)",
    ]
