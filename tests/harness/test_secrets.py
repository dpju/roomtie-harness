"""Проверка гигиены репозитория работает на подложных данных.

Урок находки F-002: непроверенная проверка однажды замолчит. Здесь ей
подсовываются заведомо плохие пути, а прогон на настоящем индексе идёт отдельно.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]


hygiene = tool("tools/check_secrets.py")


def test_repository_is_clean() -> None:
    assert hygiene.check(hygiene.tracked_files()) == []
    assert hygiene.check_working_tree() == []


@pytest.mark.parametrize(
    "path",
    [".env"],
)
def test_secret_is_caught(path: str) -> None:
    problems = hygiene.check([path])
    assert [p.path for p in problems] == [path]


def test_example_env_allowed() -> None:
    assert hygiene.check([".env.example"]) == []


def test_client_plan_in_fixtures_caught() -> None:
    # Чужой чертёж в истории не удаляется git rm — поймать обязательно до коммита.
    problems = hygiene.check(["fixtures/plans/zhk-parus-kv-142.pdf"])
    assert len(problems) == 1
    assert "заказчиков" in problems[0].message


def test_working_tree_catches_untracked_client_data(tmp_path: Path) -> None:
    # Главное отличие от индекса: файл, скрытый .gitignore, всё равно лежит в
    # каталоге проекта и уезжает с каждой его копией (правило Н15).
    (tmp_path / "fixtures" / "plans").mkdir(parents=True)
    (tmp_path / "fixtures" / "plans" / "kv-142.pdf").write_bytes(b"%PDF-1.7")
    (tmp_path / "fixtures" / "plans" / "manifest.json").write_text("{}", encoding="utf-8")
    problems = hygiene.check_working_tree(tmp_path)
    assert [p.path for p in problems] == ["fixtures/plans/kv-142.pdf"]


def test_working_tree_allows_documentation(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "scheme.png").write_bytes(b"PNG")
    (tmp_path / "docs" / "ARCHITECTURE.md").write_text("текст", encoding="utf-8")
    assert hygiene.check_working_tree(tmp_path) == []


def test_large_tracked_file_caught(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hygiene, "ROOT", tmp_path)
    heavy = tmp_path / "docs" / "renders" / "final.png"
    heavy.parent.mkdir(parents=True)
    heavy.write_bytes(b"0" * (hygiene.MAX_TRACKED_BYTES + 1))
    problems = hygiene.check(["docs/renders/final.png"])
    assert len(problems) == 1
    assert "КБ" in problems[0].message


# --- H-007: синтетический YAML рукописных планов (находка F-019) ------------


@pytest.mark.parametrize("path", ["fixtures/plans/manual/room-01.yaml"])
def test_manual_plan_yaml_in_fixtures_allowed(path: str) -> None:
    # Рукописный план (PlanFormat.MANUAL_YAML) пишет человек по чертежу — это
    # синтетика без имён и адресов, единственные настоящие входы формата.
    # Карточка T-030 отправляет их в fixtures/plans/, проверка обязана пускать.
    assert hygiene.check([path]) == []


# --- H-009: файлы баз данных — чужие данные (находка F-020) -----------------

DATABASE_SUFFIXES = (".sqlite3",)


def test_database_file_in_index_caught() -> None:
    problems = hygiene.check(["data/catalog.sqlite3"])
    assert [p.path for p in problems] == ["data/catalog.sqlite3"]
    assert "INTERIOR_DATA_DIR" in problems[0].message


@pytest.mark.parametrize("suffix", DATABASE_SUFFIXES)
def test_database_suffixes_listed_and_message_names_location(suffix: str) -> None:
    # Сообщение обязано называть место файла и решение, по которому оно выбрано:
    # исполнитель, увидевший ошибку, должен понять, куда файл переложить.
    assert suffix in hygiene.DATA_SUFFIXES
    problems = hygiene.check([f"catalog{suffix}"])
    assert len(problems) == 1
    assert "INTERIOR_DATA_DIR/catalog.sqlite3" in problems[0].message
    assert "ADR-0015" in problems[0].message


# --- H-016: файлы выгрузки — данные заказчика (находка F-033) ---------------

EXPORT_SUFFIXES = (".xlsx",)


@pytest.mark.parametrize("suffix", EXPORT_SUFFIXES)
def test_export_file_in_index_caught(suffix: str) -> None:
    # `XlsxExporter.export(..., Path("out"))` из корня дерева — ровно этот путь;
    # `out/` в `.gitignore`, но `git add -f` и прошлый коммит от этого не спасают.
    path = f"out/bill{suffix}"
    problems = hygiene.check([path])
    assert [p.path for p in problems] == [path]
    assert "INTERIOR_DATA_DIR" in problems[0].message


# --- F-153: логотип дизайн-системы — не план заказчика (ADR-0042) ------------

LOGO = "src/interior/interfaces/api/static/img/logo/roomtie-a-lockup-medium.svg"


@pytest.mark.parametrize(
    "path",
    ["src/interior/interfaces/api/static/img/logo/plan.svg"],
)
def test_svg_outside_design_system_logos_still_caught(path: str, tmp_path: Path) -> None:
    # Допуск точечный: каталог логотипов и имя знака системы. План заказчика,
    # положенный рядом или названный похоже в другом месте, ловится по-прежнему.
    assert [p.path for p in hygiene.check([path])] == [path]
    (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / path).write_bytes(b"<svg/>")
    assert [p.path for p in hygiene.check_working_tree(tmp_path)] == [path]


# --- H-034: вложенный репозиторий — граница проверки (находка F-082) --------

NESTED_FORMS = ("каталог .git",)
"""Две формы корня репозитория: клон с каталогом `.git` и worktree или подмодуль,
у которых `.git` — файл со строкой `gitdir: …`."""

NESTED_DATA = ("docs/a.svg", "docs/table.xlsx", "docs/guide.pdf")
"""Схемы, таблицы и руководства документации другого проекта: суффиксы — те же,
что у выгрузки и чертежа заказчика, принадлежность — нет."""


def _mark_repository(directory: Path, form: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    if form == "каталог .git":
        (directory / ".git").mkdir()
    else:
        (directory / ".git").write_text(
            "gitdir: C:/elsewhere/.git/worktrees/plugin\n", encoding="utf-8"
        )


def _put(base: Path, relatives: tuple[str, ...]) -> None:
    for relative in relatives:
        path = base / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"PK\x03\x04")


@pytest.mark.parametrize("form", NESTED_FORMS)
def test_working_tree_skips_nested_repository(form: str, tmp_path: Path) -> None:
    # F-082: плагин TokenEconomizer/ лежал в корне дерева отдельным репозиторием,
    # и SVG его документации хук остановки называл планом заказчика. Граница
    # другого репозитория — его гигиена, не наша.
    plugin = tmp_path / "plugin"
    _mark_repository(plugin, form)
    _put(plugin, NESTED_DATA)
    assert hygiene.check_working_tree(tmp_path) == []


def test_skip_dirs_apply_inside_tree_not_to_its_location(tmp_path: Path) -> None:
    for ancestor in sorted(hygiene.SKIP_DIRS):
        base = tmp_path / ancestor / "InteriorDesign"
        _put(base, ("bill.xlsx",))
        assert [p.path for p in hygiene.check_working_tree(base)] == ["bill.xlsx"]


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


# --- H-063: история ветки, а не только дерево (решение владельца, T-143) -----
#
# Образцы секретов собираются из частей прямо в тесте: целиком в исходнике они
# сами стали бы находкой проверки истории на ветке, которая этот файл меняет.

PRIVATE_KEY_HEADER = "-----BEGIN " + "RSA PRIVATE KEY-----"
GITHUB_TOKEN = "gh" + "p_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
FINE_GRAINED_TOKEN = "github" + "_pat_" + "11ABCDEFG0123456789_abcdefghijklmnopqrstuvwxyz"
PROVIDER_KEY = "s" + "k-" + "proj-Qw3rTy8uIo1pAs5dFg7hJk9lZx"
ASSIGNED_LITERAL = "API_" + "TOKEN" + ' = "Zq7Wm2Xv9Bn4Lk8Jh3Gf"'


def _repo(root: Path) -> Path:
    """Временный репозиторий с `main` из одного коммита — точкой отсчёта ветки."""
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "harness@example.invalid")
    _git(root, "config", "user.name", "harness")
    _git(root, "config", "core.autocrlf", "false")
    _commit(root, "основа", {"README.md": "проект\n"})
    return root


def _commit(root: Path, message: str, files: dict[str, str | None]) -> str:
    """Коммит: путь со строкой — записать и добавить, с `None` — удалить."""
    for relative, text in files.items():
        if text is None:
            _git(root, "rm", "-q", relative)
            continue
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        _git(root, "add", relative)
    _git(root, "commit", "-q", "-m", message)
    return _head(root)


def _head(root: Path) -> str:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def _tracked(root: Path) -> list[str]:
    result = subprocess.run(
        ["git", "ls-files"], cwd=root, check=True, capture_output=True, text=True
    )
    return result.stdout.split()


def test_history_catches_env_added_and_removed_inside_branch(tmp_path: Path) -> None:
    # Главный случай карточки: в дереве `.env` уже нет, а с отправкой он уходит,
    # и из истории GitHub не удаляется. Ошибка называет коммит, где он появился.
    root = _repo(tmp_path / "repo")
    _git(root, "checkout", "-q", "-b", "h/feature")
    added = _commit(root, "настройки", {".env": "X=1\n"})
    _commit(root, "убрал настройки", {".env": None})
    assert hygiene.check(_tracked(root)) == []

    scope, problems = hygiene.check_history(root)
    assert scope.determined
    assert [(p.commit, p.path) for p in problems] == [(added, ".env")]


@pytest.mark.parametrize(
    "line",
    [PRIVATE_KEY_HEADER, GITHUB_TOKEN, FINE_GRAINED_TOKEN, PROVIDER_KEY, ASSIGNED_LITERAL],
)
def test_each_content_pattern_catches_its_sample(line: str, tmp_path: Path) -> None:
    root = _repo(tmp_path / "repo")
    _git(root, "checkout", "-q", "-b", "h/feature")
    _commit(root, "образец", {"tools/script.py": f"# начало\n{line}\n"})
    _, problems = hygiene.check_history(root)
    assert [p.path for p in problems] == ["tools/script.py"]


def test_finding_does_not_repeat_the_secret(tmp_path: Path) -> None:
    # Вывод verify уходит в отчёты и хендоффы: секрет, напечатанный проверкой,
    # утёк бы второй раз — уже в файлы, которые точно отправятся.
    root = _repo(tmp_path / "repo")
    _git(root, "checkout", "-q", "-b", "h/feature")
    _commit(root, "токен", {"fetch.sh": f'curl -H "Authorization: token {GITHUB_TOKEN}"\n'})
    _, problems = hygiene.check_history(root)
    assert len(problems) == 1
    assert GITHUB_TOKEN not in problems[0].render()


@pytest.mark.parametrize(
    "line",
    ["-----BEGIN " + "PUBLIC KEY-----"],
)
def test_public_material_and_placeholders_are_not_secrets(line: str, tmp_path: Path) -> None:
    root = _repo(tmp_path / "repo")
    _git(root, "checkout", "-q", "-b", "h/feature")
    _commit(root, "образец", {"docs/x.md": f"{line}\n"})
    assert hygiene.check_history(root)[1] == []


def test_branch_range_starts_at_merge_base_with_main(tmp_path: Path) -> None:
    # Коммиты `main` после ответвления — не история этой ветки: их проверяла
    # своя ветка, и чужая находка здесь была бы шумом.
    root = _repo(tmp_path / "repo")
    _git(root, "checkout", "-q", "-b", "h/feature")
    _commit(root, "код", {"a.py": "x = 1\n"})
    _git(root, "checkout", "-q", "main")
    _commit(root, "чужое на main", {"b.pem": "x\n"})
    _git(root, "checkout", "-q", "h/feature")
    scope, problems = hygiene.check_history(root)
    assert scope.commits == 1
    assert problems == []


def test_pure_rename_does_not_report_old_content(tmp_path: Path) -> None:
    # Переименование не добавляет строк: содержимое уже было в истории до ветки.
    root = _repo(tmp_path / "repo")
    _commit(root, "старое", {"old.py": f"{ASSIGNED_LITERAL}\n"})
    _git(root, "checkout", "-q", "-b", "h/feature")
    _git(root, "mv", "old.py", "new.py")
    _git(root, "commit", "-q", "-m", "переименование")
    assert hygiene.check_history(root)[1] == []


# --- H-085: шаблоны содержимого по индексу, до коммита (F-191) ---------------
#
# `verify` до коммита был зелёным, после — красным по истории ветки, и ветку
# пришлось собирать заново: проверка содержимого видела только коммиты. Ключ в
# образцах собран конкатенацией — по той же F-191 целиком он покрасил бы
# историю ветки, которая этот файл добавляет.

INDEX_KEY = "s" + "k-" + "x" * 40
INDEX_LINE = 'KEY = "' + INDEX_KEY + '"'


def _stage(root: Path, files: dict[str, str]) -> None:
    """Записать файлы и добавить в индекс, не коммитя."""
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        _git(root, "add", relative)


def test_index_catches_content_pattern_before_commit(tmp_path: Path) -> None:
    root = _repo(tmp_path / "repo")
    _git(root, "checkout", "-q", "-b", "h/feature")
    _stage(root, {"tools/probe.py": f"# зонд шлюза\n{INDEX_LINE}\n"})
    problems = hygiene.check_index(root)
    assert [(p.path, p.line, p.commit) for p in problems] == [("tools/probe.py", 2, "")]
    rendered = problems[0].render()
    assert "ключ API вида sk-" in rendered
    assert "до коммита" in rendered
    assert INDEX_KEY not in rendered
    # История ветки ещё пуста: находка — только по индексу.
    assert hygiene.check_history(root)[1] == []


def test_index_reports_only_lines_new_against_head(tmp_path: Path) -> None:
    # Строка, уже лежащая в коммите, — дело проверки истории, а не индекса:
    # одна находка не печатается дважды.
    root = _repo(tmp_path / "repo")
    _git(root, "checkout", "-q", "-b", "h/feature")
    _commit(root, "ключ", {"run.sh": f"{INDEX_LINE}\n"})
    _stage(root, {"run.sh": f"{INDEX_LINE}\necho ok\n"})
    assert hygiene.check_index(root) == []
    assert [p.path for p in hygiene.check_history(root)[1]] == ["run.sh"]


def test_finish_guard_blocks_on_secret_line_in_index(tmp_path: Path) -> None:
    # Хук остановки запускает ту же гигиену: строка-секрет в индексе не даёт
    # закончить работу, а не только имя `.env` (H-085). Хук и проверка копируются
    # во временный репозиторий — свой `ROOT` хук берёт по месту файла.
    root = _repo(tmp_path / "repo")
    for relative in (
        "tools/check_secrets.py",
        "tools/hooks/finish_guard.py",
        "tools/hooks/hook_io.py",
    ):
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / relative).read_bytes())
        _git(root, "add", relative)
    _git(root, "commit", "-q", "-m", "харнесс")
    _git(root, "checkout", "-q", "-b", "h/feature")
    _stage(root, {"tools/probe.py": f"{INDEX_LINE}\n"})
    result = subprocess.run(
        [sys.executable, str(root / "tools" / "hooks" / "finish_guard.py")],
        cwd=root,
        input="{}",
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 2, result.stdout + result.stderr
    assert "tools/probe.py:1" in result.stderr
    assert "до коммита" in result.stderr
    assert INDEX_KEY not in result.stderr + result.stdout
