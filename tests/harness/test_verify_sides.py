"""Уровень `verify` по стороне каталога и засчёт слиянием (H-206).

Решение владельца 17.12.2026: «харнесс и продукт должны быть независимы», механика
групп и маркеров уровня (H-054) упразднена. Эпизод: за 9–17.12.2026 полный `verify`
(11 мин без соседей, 20–30 мин с ними) шёл на каждой карточке харнесса, а тесты
самой механики уровней стоили 388 с тестового времени. Закреплено:

* сторона пути — по каталогу, перечни — плоские константы `tasks.py`; уровень —
  по изменённым путям от `merge-base` с `main`: документы / харнесс / продукт /
  полный (стык, обе стороны, `--full`, пустой перечень);
* `verified` засчитывает запись своей стороны, только пересчитав по git, что
  изменения вершины — по-прежнему пути этой стороны; на `main` — слияние от
  первого родителя;
* граница тестов: модуль `tests/harness/` не импортирует `interior`;
* перечни полны (Н16): `PRODUCT_TOOLS` — каждый модуль `tools/`, который
  называет тест продукта или `tests/conftest.py`; `DOCS_READ_BY_CODE` — каждый
  документ, который читает код продукта;
* `MERGE_LEVELS_TEXT` и его копии в `MERGE_LEVELS_DOCS` называют четыре уровня.

Прогонов `verify` внутри нет: достаточно `select_level`/`verified` на одноразовом
репозитории с подложенными коммитами.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
from tools_import import load_file

ROOT = Path(__file__).resolve().parents[2]
HARNESS_TESTS = Path(__file__).resolve().parent

tasks: Any = load_file(ROOT / "tasks.py", "tasks_verify_sides")


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return result.stdout.strip()


def _write(root: Path, relative: str, text: str = "x\n") -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _commit(root: Path, message: str, *relatives: str) -> str:
    for relative in relatives:
        _write(root, relative, f"{message}\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)
    return _git(root, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Одноразовый репозиторий: `main` с файлом каждой стороны, ветка задачи `h/1`."""
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    _commit(root, "base", "docs/a.md", "tools/x.py", "src/interior/a.py", "tasks.py")
    _git(root, "switch", "-q", "-c", "h/1")
    return root


DOC, HARNESS, PRODUCT, SEAM = "docs/a.md", "tools/x.py", "src/interior/a.py", "tasks.py"
SIDE_FILES = {
    tasks.DOCS_LEVEL: DOC,
    tasks.HARNESS_LEVEL: HARNESS,
    tasks.PRODUCT_LEVEL: PRODUCT,
}
FOREIGN = {tasks.DOCS_LEVEL: HARNESS, tasks.HARNESS_LEVEL: PRODUCT, tasks.PRODUCT_LEVEL: HARNESS}


# --- выбор уровня ---------------------------------------------------------------------


def test_level_follows_the_side_of_the_changed_paths() -> None:
    for paths, expected in [
        (["docs/a.md", "tasks/H-1.md", "CLAUDE.md"], tasks.DOCS_LEVEL),
        (
            ["tools/x.py", ".claude/agents/a.md", "tests/harness/test_x.py", "docs/a.md"],
            tasks.HARNESS_LEVEL,
        ),
        (
            ["src/interior/a.py", "tests/domain/test_a.py", "docs/RUNBOOK.md", "docs/a.md"],
            tasks.PRODUCT_LEVEL,
        ),
        (["tools/x.py", "src/interior/a.py"], tasks.FULL_LEVEL),
        (["tests/conftest.py"], tasks.FULL_LEVEL),
        ([f"tools/{tasks.PRODUCT_TOOLS[0]}"], tasks.FULL_LEVEL),
        ([], tasks.FULL_LEVEL),
    ]:
        level = tasks.level_of_paths(paths, "тест")
        assert level.name() == expected
        assert level.key() == tasks.LEVEL_KEYS[expected]
        if not level.full:
            assert level.changed == tuple(sorted(paths))
            assert expected in level.describe() and level.suffix() == tasks.LEVEL_SUFFIX[expected]
        assert tasks.side_of("product/norms.yaml") == tasks.PRODUCT_LEVEL, "данные кода — продукт"
        assert tasks.side_of("tests/tools/test_norms.py") == tasks.PRODUCT_LEVEL


def test_branch_level_counts_commits_the_index_and_untracked_files(repo: Path) -> None:
    _commit(repo, "docs", DOC)
    assert tasks.select_level(repo, full=False).docs
    _write(repo, HARNESS, "changed\n")  # незакоммиченное
    level = tasks.select_level(repo, full=False)
    assert level.harness and level.changed == (DOC, HARNESS)
    _write(repo, "src/interior/new.py")  # неотслеживаемый файл продукта
    full = tasks.select_level(repo, full=False)
    assert full.full and "и харнесс" in full.reason and "src/interior/new.py" in full.reason
    assert tasks.verify_level([tasks.FULL_FLAG], repo).full
    with pytest.raises(ValueError, match="принимает один флаг"):
        tasks.verify_level(["--changed"], repo)


def test_steps_of_each_level(repo: Path) -> None:
    def titles(level: Any) -> list[str]:
        return [title for title, _ in tasks.verify_steps(level)]

    def pytest_cmd(level: Any) -> list[str]:
        found = [cmd for title, cmd in tasks.verify_steps(level) if title.startswith("pytest")]
        assert len(found) == 1, titles(level)
        return list(found[0])

    docs = tasks.docs_level([DOC], "x")
    assert "ruff lint" not in titles(docs) and "mypy" not in titles(docs)
    assert tasks.HARNESS_TESTS in pytest_cmd(docs) and "шлюзы не пропущены" not in titles(docs)
    assert not set(tasks.DOCS_SKIPPED_STEPS) & set(titles(docs))

    harness = tasks.harness_level([HARNESS], "x")
    assert {"ruff lint", "mypy"} <= set(titles(harness)) and "шлюзы не пропущены" not in titles(
        harness
    )
    assert tasks.HARNESS_TESTS in pytest_cmd(harness)
    assert not any(arg.startswith("--cov") for arg in pytest_cmd(harness))

    product = tasks.product_level([PRODUCT], "x")
    cmd = pytest_cmd(product)
    assert f"--ignore={tasks.HARNESS_TESTS}" in cmd and set(tasks.COVERAGE) <= set(cmd)
    assert "шлюзы не пропущены" in titles(product) and "mypy" in titles(product)
    assert set(titles(product)) >= {title for title, _ in tasks.HARNESS}

    full = tasks.full_level("x")
    assert titles(full) == [title for title, _ in tasks.GROUPS["verify"]]
    assert f"--ignore={tasks.HARNESS_TESTS}" not in pytest_cmd(full)
    for level in (docs, harness, product, full):
        step = next(cmd for title, cmd in tasks.verify_steps(level) if title.startswith("pytest"))
        assert step.level is level and step.saves_durations == level.full


def test_main_is_full_except_a_merge_of_one_side(repo: Path) -> None:
    _commit(repo, "harness", HARNESS)
    _git(repo, "switch", "-q", "main")
    assert tasks.select_level(repo, full=False).full, "обычный коммит на main — полный"
    _git(repo, "merge", "-q", "--no-ff", "-m", "merge h/1", "h/1")
    level = tasks.select_level(repo, full=False)
    assert level.harness and "первого родителя" in level.reason
    _commit(repo, "product on main", PRODUCT)
    assert tasks.select_level(repo, full=False).full


# --- засчёт слиянием ------------------------------------------------------------------


def _journal(root: Path) -> Path:
    return root / ".git" / str(tasks.VERIFIED_FILE)


def _record(root: Path, sha: str, level: str) -> None:
    """Запись журнала об уровне `level` на содержимом `sha` — как её пишет `verify`."""
    tree = _git(root, "rev-parse", f"{sha}^{{tree}}")
    data = {"format": 1, "tips": {tree: {"level": level, "at": "t", "tree": "wt", "head": sha}}}
    _journal(root).write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize("kind", [tasks.DOCS_LEVEL, tasks.HARNESS_LEVEL, tasks.PRODUCT_LEVEL])
def test_record_of_the_own_side_counts_until_a_foreign_commit(repo: Path, kind: str) -> None:
    own = _commit(repo, kind, SIDE_FILES[kind], DOC)
    assert tasks.select_level(repo, full=False).name() == kind
    _record(repo, own, tasks.LEVEL_KEYS[kind])
    ok, line = tasks.verified(repo, own)
    assert ok and f"«{kind}»" in line and tasks.LEVEL_ONLY[kind] in line, line
    foreign = _commit(repo, "foreign", FOREIGN[kind])
    _record(repo, foreign, tasks.LEVEL_KEYS[kind])
    ok, line = tasks.verified(repo, foreign)
    assert not ok and FOREIGN[kind] in line and "нужен полный" in line, line


def test_full_record_counts_and_a_merge_on_main_is_recounted_from_its_first_parent(
    repo: Path,
) -> None:
    tip = _commit(repo, "harness", HARNESS)
    assert tasks.verified(repo, tip) == (False, tasks.VERIFIED_NONE.format(sha=tip[:7]))
    _record(repo, tip, "x")
    assert not tasks.verified(repo, tip)[0], "неизвестный уровень не засчитан"
    _record(repo, tip, tasks.FULL_LEVEL)
    assert tasks.verified(repo, tip)[0]
    _git(repo, "switch", "-q", "main")
    _git(repo, "merge", "-q", "--no-ff", "-m", "merge h/1", "h/1")
    merge = _git(repo, "rev-parse", "HEAD")
    _record(repo, merge, tasks.HARNESS_LEVEL_KEY)
    ok, line = tasks.verified(repo, merge)
    assert ok and "первого родителя" in line, line
    _record(repo, merge, tasks.DOCS_LEVEL_KEY)
    ok, line = tasks.verified(repo, merge)
    assert not ok and HARNESS in line, line
    _record(repo, tip, tasks.HARNESS_LEVEL_KEY)
    assert not tasks.verified(repo, tip)[0], "вершина в main и не слияние — не засчитана"


def test_full_verify_is_needless_only_on_a_clean_docs_branch_or_a_verified_tip(
    repo: Path,
) -> None:
    docs = _commit(repo, "docs", DOC)
    assert tasks.full_verify_needless(repo).startswith("Заблокировано")
    assert "только документы" in tasks.full_verify_needless(repo)
    _write(repo, DOC, "dirty\n")
    assert tasks.full_verify_needless(repo) == "", "грязное дерево проверяется заново"
    _git(repo, "checkout", "-q", "--", DOC)
    harness = _commit(repo, "harness", HARNESS)
    assert tasks.full_verify_needless(repo) == ""
    _record(repo, harness, tasks.FULL_LEVEL)
    assert "уже проверено полным" in tasks.full_verify_needless(repo)
    _record(repo, docs, tasks.FULL_LEVEL)
    assert tasks.full_verify_needless(repo) == "", "запись о другом содержимом не считается"


def test_record_and_final_line_name_the_level(repo: Path) -> None:
    tip = _commit(repo, "harness", HARNESS)
    level = tasks.select_level(repo, full=False)
    note = tasks.record_verified(repo, level)
    assert note.startswith(f"вершина {tip[:7]} ") and "(уровень: харнесс)" in note
    assert tasks.MERGE_LEVELS_TEXT in note and tasks.verified(repo, tip)[0]
    assert tasks.final_line(None, level) == "OK (уровень: харнесс; не исполнялись: тесты продукта)"
    assert tasks.final_line(None, tasks.product_level([PRODUCT], "x")) == (
        "OK (уровень: продукт; не исполнялись: тесты харнесса)"
    )
    assert tasks.final_line(None, tasks.docs_level([DOC], "x")) == "OK (уровень: документы)"
    assert tasks.final_line(None, tasks.full_level("x")) == tasks.FULL_OK


def test_the_instructions_carry_the_phrase_and_it_names_the_four_levels() -> None:
    phrase = tasks.MERGE_LEVELS_TEXT
    for name in (tasks.DOCS_LEVEL, tasks.HARNESS_LEVEL, tasks.PRODUCT_LEVEL):
        assert f"«{name}»" in phrase
    assert re.search(r"полн\w* уровн", phrase)
    assert set(tasks.LEVEL_KEYS) == {
        tasks.FULL_LEVEL,
        tasks.DOCS_LEVEL,
        tasks.HARNESS_LEVEL,
        tasks.PRODUCT_LEVEL,
    }
    for relative in tasks.MERGE_LEVELS_DOCS:
        text = " ".join((ROOT / relative).read_text(encoding="utf-8").split())
        assert phrase in text, f"{relative}: нет формулировки MERGE_LEVELS_TEXT"
        assert "только по полному" not in text, relative


# --- граница тестов -------------------------------------------------------------------


def interior_imports(source: str) -> list[str]:
    """Импорты пакета `interior` в тексте модуля — любой глубины, включая
    `importlib.import_module("interior…")` с литералом."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names if a.name.split(".")[0] == "interior"]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            if node.module.split(".")[0] == "interior":
                found.append(node.module)
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "import_module"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and str(node.args[0].value).startswith("interior")
        ):
            found.append(str(node.args[0].value))
    return found


def test_harness_tests_do_not_import_the_product() -> None:
    offenders = {
        path.name: found
        for path in sorted(HARNESS_TESTS.glob("*.py"))
        if (found := interior_imports(path.read_text(encoding="utf-8")))
    }
    assert offenders == {}, f"тесты продукта лежат в tests/tools/: {offenders}"
    planted = "def test_x():\n    from interior.domain import a\n    import interior\n"
    assert interior_imports(planted) == ["interior.domain", "interior"]
    assert interior_imports('m = importlib.import_module("interior.adapters.x")') == [
        "interior.adapters.x"
    ]
    assert interior_imports("from interior_tests_conftest import *\nimport interiors") == []


# --- перечни полны (Н16) --------------------------------------------------------------

TOOL_LITERAL = re.compile(r"(?:^|[\s`'\"(/])tools/([a-z0-9_]+\.py)\b")


def _product_sources() -> list[Path]:
    """Тесты продукта — `tests/` без `tests/harness/` — и `tests/conftest.py`."""
    return [
        path
        for path in sorted((ROOT / "tests").rglob("*.py"))
        if "harness" not in path.relative_to(ROOT / "tests").parts
    ]


def _literals(path: Path) -> list[str]:
    return [
        str(node.value)
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]


def tools_named(sources: list[Path], tools: set[str]) -> dict[str, list[str]]:
    """Модуль `tools/<имя>.py` → кто его называет: литерал `tools/<имя>.py` в
    любом месте строки или литерал ровно `<имя>.py` (путь собран из частей)."""
    named: dict[str, list[str]] = {}
    for path in sources:
        for literal in _literals(path):
            hits = {name for name in TOOL_LITERAL.findall(literal) if name in tools}
            if literal in tools:
                hits.add(literal)
            for name in sorted(hits):
                named.setdefault(name, []).append(path.relative_to(ROOT).as_posix())
    return named


def test_product_tools_are_exactly_the_tools_the_product_tests_name() -> None:
    tools = {path.name for path in (ROOT / "tools").glob("*.py")}
    named = tools_named(_product_sources(), tools)
    assert set(tasks.PRODUCT_TOOLS) <= tools, "перечень называет модуль, которого нет"
    missing = {name: who[:3] for name, who in named.items() if name not in tasks.PRODUCT_TOOLS}
    assert missing == {}, (
        f"тест продукта называет модуль tools/, а в PRODUCT_TOOLS его нет: {missing}"
    )
    extra = sorted(set(tasks.PRODUCT_TOOLS) - set(named))
    assert extra == [], (
        f"в PRODUCT_TOOLS модули, которых ни один тест продукта не называет: {extra}"
    )


DOC_PATH = re.compile(r"\.(?:md|ya?ml|json|txt|csv)$")


GENERATED_DOCS: dict[str, str] = {
    "STATUS.md": "tools/gen_status.py",
    "product/ergonomics.md": "tools/gen_norms.py",
}
"""Документы, которые генераторы пишут и сверяют (`--check`): не чтение данных
кодом — шаг генератора исполняется на каждом уровне, и в `DOCS_READ_BY_CODE`
им не место."""


def _joined_paths(tree: ast.AST) -> set[str]:
    """Строковые литералы модуля и пути, собранные из частей оператором `/`
    (`ROOT / "product" / "norms.yaml"`). Докстринги не считаются; литерал,
    стоящий единственной частью за именем каталога (`FIXTURES / "README.md"`),
    — путь от того каталога, не от корня, и тоже не считается."""
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    found: set[str] = set()
    chained: set[int] = set()
    for node in ast.walk(tree):
        if not (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)):
            continue
        parts: list[str] = []
        current: ast.expr = node
        while isinstance(current, ast.BinOp) and isinstance(current.op, ast.Div):
            if not isinstance(current.right, ast.Constant):
                break
            chained.add(id(current.right))
            parts.insert(0, str(current.right.value))
            current = current.left
        else:
            if isinstance(current, ast.Constant):
                chained.add(id(current))
                parts.insert(0, str(current.value))
        if len(parts) > 1:
            found.add("/".join(parts))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and not (id(node) in docstrings or id(node) in chained)
        ):
            found.add(node.value)
    return found


def documents_read(sources: list[Path]) -> dict[str, list[str]]:
    """Документ (`DOCS_PATHS`, существующий файл) → модули кода, которые его называют."""
    read: dict[str, list[str]] = {}
    for path in sources:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for literal in _joined_paths(tree):
            if not DOC_PATH.search(literal) or not any(
                tasks._matches(literal, pattern) for pattern in tasks.DOCS_PATHS
            ):
                continue
            if (ROOT / literal).is_file():
                read.setdefault(literal, []).append(path.relative_to(ROOT).as_posix())
    return read


def test_docs_read_by_code_are_exactly_the_documents_the_product_code_names() -> None:
    sources = [
        *sorted((ROOT / "src").rglob("*.py")),
        *_product_sources(),
        *(ROOT / "tools" / name for name in tasks.PRODUCT_TOOLS),
    ]
    read = documents_read(sources)
    for doc in GENERATED_DOCS:
        read.pop(doc, None)
    missing = {doc: who[:3] for doc, who in read.items() if doc not in tasks.DOCS_READ_BY_CODE}
    assert missing == {}, (
        f"код продукта читает документ, которого нет в DOCS_READ_BY_CODE: {missing}"
    )
    stale = sorted(set(tasks.DOCS_READ_BY_CODE) - set(read))
    assert stale == [], f"в DOCS_READ_BY_CODE документы, которых код больше не читает: {stale}"
    planted = ast.parse(
        '"""docs/a.md"""\nP = ROOT / "product" / "norms.yaml"\nQ = "docs/RUNBOOK.md"\n'
    )
    assert _joined_paths(planted) >= {"product/norms.yaml", "docs/RUNBOOK.md"}
    assert "docs/a.md" not in _joined_paths(planted), "докстринг — не чтение"
    assert "README.md" not in _joined_paths(ast.parse('R = FIXTURES / "README.md"'))


# --- H-208: сдвиг main после прогона ---------------------------------------------------


def test_verified_merged_skips_only_when_main_moved_by_documents_or_the_other_side(
    repo: Path,
) -> None:
    """`verified --merged`: вершина засчитана, и `main` ушёл только тем, чего
    уровень записи не проверяет, — повтор не нужен; иначе — нужен."""
    tip = _commit(repo, "harness", HARNESS)
    _record(repo, tip, tasks.LEVEL_KEYS[tasks.HARNESS_LEVEL])
    ok, line = tasks.verified_after_main_move(repo, tip)
    assert ok and tasks.MAIN_MOVED_NONE.format(sha=tip[:7]) in line, line
    _git(repo, "switch", "-q", "main")
    _commit(repo, "main-docs-and-product", DOC, PRODUCT)
    ok, line = tasks.verified_after_main_move(repo, tip)
    assert ok and "путей 2" in line and "повтор verify" in line, line
    _commit(repo, "main-harness", HARNESS)
    ok, line = tasks.verified_after_main_move(repo, tip)
    assert not ok and HARNESS in line and "нужен verify" in line, line
    _commit(repo, "main-seam", SEAM)
    _git(repo, "switch", "-q", "-c", "h/2")
    full = _commit(repo, "product-after", PRODUCT)
    _record(repo, full, tasks.FULL_LEVEL)
    _git(repo, "switch", "-q", "main")
    _commit(repo, "main-docs", DOC)
    assert tasks.verified_after_main_move(repo, full)[0], "полный: документы — не повод"
    _commit(repo, "main-product", PRODUCT)
    ok, line = tasks.verified_after_main_move(repo, full)
    assert not ok and PRODUCT in line, line
