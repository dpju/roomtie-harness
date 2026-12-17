"""Генераторы `tools/gen_*.py`: цели в зоне `product/` известны предохранителю, запись — LF.

Два класса ошибок из эпизода F-083 (H-035):

* перечень `GENERATED_IN_PRODUCT_ZONE` в `tools/hooks/guard.py` вёлся руками и
  отстал от генераторов — `product/norms.yaml` (ADR-0020) спрашивал разрешение
  как файл владельца (правило Н16: перечень выводится или закрыт тестом
  полноты). Здесь цели читаются из исходников генераторов: приёмник
  `write_text`/`write_bytes` разрешается по цепочке `ROOT / "product" / "x"`;
* `write_text` без `newline="\\n"` на Windows пишет CRLF — при `eol=lf` в
  `.gitattributes` дерево после `python tasks.py gen` показывало шесть
  «изменённых» файлов без содержательного диффа, и агенту понадобился тот
  самый `git checkout --`.

С H-039 второй класс закрыт шире: один помощник `tools/_write.py::write_text_lf`
для всех `tools/*.py`, пишущих под git (генераторы, `mirror_expected.py` —
эталоны `fixtures/plans/expected/*.json`, `plan_questions_reference.py`), и
обход всех `tools/*.py` и `tools/hooks/*.py`: `write_text(` или `open(…, "w")`
без `newline="\\n"` — красный, кроме файлов из `WRITES_OUTSIDE_GIT`, чьи цели
под git не лежат (обоснование — у каждого исключения).
"""

from __future__ import annotations

import ast
from pathlib import Path

from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
GENERATORS = sorted(TOOLS.glob("gen_*.py"))
TOOL_SOURCES = sorted([*TOOLS.glob("*.py"), *(TOOLS / "hooks").glob("*.py")])
WRITE_METHODS = ("write_text", "write_bytes")
LF_HELPER = "write_text_lf"
"""Помощник `tools/_write.py`: первый аргумент — путь приёмника."""
DYNAMIC = "*"
UNKNOWN = "?"

WRITES_OUTSIDE_GIT: dict[str, str] = {
    "board.py": "доска сессий `.claude/board/` — эфемерное состояние машины, в .gitignore",
    "board_page.py": "HTML-панель доски в `.claude/board/` — там же",
    "check_gates.py": "сводка пропусков `.pytest_cache/skips.json` — каталог кеша, в .gitignore",
    "integrate_wave.py": "состояние волны в `.git/integrate-wave/`, отчёт в `.claude/outbox/`",
    "run_waves.py": "журналы `var/waves/` и отчёт остановки в `.claude/outbox/` — оба вне git",
}
"""Файлы `tools/`, чьи записи под git не лежат: им помощник LF не нужен.
Перечень — здесь, с обоснованием, а не в коде: новый писатель под git обязан
либо взять помощник, либо попасть сюда осознанно."""


guard = tool("tools/hooks/guard.py")


def _assignments(tree: ast.Module) -> dict[str, ast.expr]:
    """Последнее присваивание имени в модуле — на любом уровне вложенности:
    `target = LIBRARIES / f"…"` внутри `main()` тоже цель записи. Функция
    с одним `return <выражение>` (`library_path(spec)`) — тоже «присваивание»:
    вызов разрешается в её возвращаемое выражение."""
    found: dict[str, ast.expr] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name):
                found[target.id] = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value:
            found[node.target.id] = node.value
        elif isinstance(node, ast.FunctionDef):
            returns = [
                child.value
                for child in ast.walk(node)
                if isinstance(child, ast.Return) and child.value is not None
            ]
            if len(returns) == 1:
                found[node.name] = returns[0]
    return found


def _mentions_file(node: ast.AST) -> bool:
    return any(isinstance(child, ast.Name) and child.id == "__file__" for child in ast.walk(node))


def _path_of(node: ast.AST, assignments: dict[str, ast.expr], depth: int = 0) -> str | None:
    """Путь относительно корня дерева из выражения вида `ROOT / "a" / "b"`.

    Корень — имя, присвоенное из `__file__` (`ROOT = Path(__file__)…`);
    нестроковое звено (`f"…"`, переменная) — `*`; выражение, не сводимое к
    цепочке от корня, — None."""
    if depth > 20:
        return None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left = _path_of(node.left, assignments, depth + 1)
        if left is None:
            return None
        right = node.right
        piece = (
            right.value
            if isinstance(right, ast.Constant) and isinstance(right.value, str)
            else DYNAMIC
        )
        return f"{left}/{piece}" if left else piece
    if isinstance(node, ast.Name):
        value = assignments.get(node.id)
        if value is None:
            return None
        if _mentions_file(value):
            return ""
        return _path_of(value, assignments, depth + 1)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return _path_of(node.func, assignments, depth + 1)
    return None


def written_targets(source: str) -> list[str]:
    """Пути, которые модуль пишет методами `write_text`/`write_bytes`.

    Неразрешимый приёмник — `?`: тест обязан упасть, а не промолчать."""
    tree = ast.parse(source)
    assignments = _assignments(tree)
    targets: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Attribute) and node.func.attr in WRITE_METHODS:
            receiver: ast.AST = node.func.value
        elif isinstance(node.func, ast.Name) and node.func.id == LF_HELPER and node.args:
            receiver = node.args[0]
        else:
            continue
        targets.append(_path_of(receiver, assignments) or UNKNOWN)
    return targets


def product_targets(sources: dict[str, str]) -> dict[str, str]:
    """Цели генераторов внутри `product/`: путь → имя файла генератора."""
    found: dict[str, str] = {}
    for name, source in sources.items():
        for target in written_targets(source):
            if target == UNKNOWN:
                raise AssertionError(f"{name}: приёмник write_text не разрешается в путь от ROOT")
            if target.startswith(guard.PRODUCT_ZONE):
                found[target] = name
    return found


def missing_in_guard(targets: dict[str, str], excluded: tuple[str, ...]) -> dict[str, str]:
    """Цели в зоне, которых предохранитель не знает (новая цель — вопрос владельцу
    на каждый `gen`, в автономной сессии — отказ)."""
    return {path: name for path, name in targets.items() if DYNAMIC in path or path not in excluded}


def stale_in_guard(targets: dict[str, str], excluded: tuple[str, ...]) -> set[str]:
    """Исключения предохранителя, которых не пишет ни один генератор: файл
    владельца, который перестали бы спрашивать."""
    return set(excluded) - set(targets)


def _sources() -> dict[str, str]:
    return {path.name: path.read_text(encoding="utf-8") for path in GENERATORS}


# --- полнота перечня генерируемых файлов зоны ---------------------------------


def test_generator_targets_in_product_zone_are_known() -> None:
    assert product_targets(_sources()) == {
        "product/ergonomics.md": "gen_norms.py",
        "product/norms.yaml": "gen_norms.py",
    }


def test_guard_exclusions_match_generator_targets() -> None:
    targets = product_targets(_sources())
    assert missing_in_guard(targets, guard.GENERATED_IN_PRODUCT_ZONE) == {}
    assert stale_in_guard(targets, guard.GENERATED_IN_PRODUCT_ZONE) == set()


FAKE_GENERATOR = """
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRODUCT = ROOT / "product"
TARGET = PRODUCT / "extra.md"
SOURCE = ROOT / "product" / "item-support.md"
OUT = ROOT / "schemas" / "x.json"


def main() -> int:
    text = SOURCE.read_text(encoding="utf-8")
    TARGET.write_text(text, encoding="utf-8", newline="\\n")
    OUT.write_text(text, encoding="utf-8", newline="\\n")
    return 0
"""


def test_new_product_target_without_guard_entry_is_red() -> None:
    sources = {**_sources(), "gen_fake.py": FAKE_GENERATOR}
    targets = product_targets(sources)
    assert targets["product/extra.md"] == "gen_fake.py"
    assert "schemas/x.json" not in targets
    assert missing_in_guard(targets, guard.GENERATED_IN_PRODUCT_ZONE) == {
        "product/extra.md": "gen_fake.py"
    }


# --- генераторы пишут LF --------------------------------------------------------


WRITING_MODES = ("w", "a", "x")


def _open_mode(node: ast.Call) -> str | None:
    """Режим вызова `open(…)`/`path.open(…)`: второй позиционный или `mode=`;
    без режима — чтение."""
    if isinstance(node.func, ast.Name) and node.func.id == "open":
        mode = node.args[1] if len(node.args) > 1 else None
    elif isinstance(node.func, ast.Attribute) and node.func.attr == "open":
        mode = node.args[0] if node.args else None
        if mode is not None and not isinstance(mode, ast.Constant):
            # `pdfplumber.open(path)`, `zipfile.open(name)` — первый аргумент не
            # режим; у `Path.open` режим без константы в tools/ не встречается.
            return "r"
    else:
        return None
    keyword = next((kw.value for kw in node.keywords if kw.arg == "mode"), None)
    mode = keyword if keyword is not None else mode
    if mode is None:
        return "r"
    return mode.value if isinstance(mode, ast.Constant) and isinstance(mode.value, str) else "?"


def writes_without_lf(source: str) -> list[int]:
    """Строки с `write_text(` или `open(…, "w"|"a"|"x")`, у которых нет
    `newline="\\n"`; `write_text_lf(` помощника записью без LF не считается."""
    tree = ast.parse(source)
    lines: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        is_write_text = isinstance(node.func, ast.Attribute) and node.func.attr == "write_text"
        mode = _open_mode(node)
        writes = mode is not None and (mode == "?" or any(m in mode for m in WRITING_MODES))
        if not is_write_text and not writes:
            continue
        newline = next((kw.value for kw in node.keywords if kw.arg == "newline"), None)
        if not (isinstance(newline, ast.Constant) and newline.value == "\n"):
            lines.append(node.lineno)
    return lines


def _checked_sources() -> list[Path]:
    return [path for path in TOOL_SOURCES if path.name not in WRITES_OUTSIDE_GIT]


def test_tool_writing_under_git_passes_lf() -> None:
    for path in _checked_sources():
        assert writes_without_lf(path.read_text(encoding="utf-8")) == []


def test_writers_under_git_use_the_helper() -> None:
    # Помощник один на всех: генераторы, эталоны разбора, эталон вопросов.
    for name in (
        *(p.name for p in GENERATORS),
        "mirror_expected.py",
        "plan_questions_reference.py",
    ):
        source = (TOOLS / name).read_text(encoding="utf-8")
        assert f"from _write import {LF_HELPER}" in source, name
        assert f"{LF_HELPER}(" in source, name


def test_write_text_without_newline_is_caught() -> None:
    assert writes_without_lf('p.write_text(s, encoding="utf-8")\n') == [1]
    assert writes_without_lf('p.write_text(s, newline="\\r\\n")\n') == [1]
    assert writes_without_lf('p.write_text(s, encoding="utf-8", newline="\\n")\n') == []
    assert writes_without_lf(f"{LF_HELPER}(p, s)\n") == []


def test_helper_writes_lf_and_creates_the_directory(tmp_path: Path) -> None:
    helper = tool("tools/_write.py")
    target = tmp_path / "deep" / "file.txt"
    helper.write_text_lf(target, "первая\nвторая\n")
    assert target.read_bytes() == "первая\nвторая\n".encode()


def test_generated_files_in_tree_are_lf() -> None:
    # Файлы, которые пишет `python tasks.py gen`, в дереве хранятся с LF
    # (`.gitattributes`: `eol=lf`); CRLF в них — след генератора без `newline`.
    for relative in (
        "STATUS.md",
        "product/ergonomics.md",
        "product/norms.yaml",
        "schemas/scene.schema.json",
        "schemas/agent_tools.schema.json",
        "src/interior/domain/item_support.json",
    ):
        assert b"\r\n" not in (ROOT / relative).read_bytes(), f"{relative}: CRLF в дереве"
