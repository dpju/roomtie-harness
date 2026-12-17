"""Проверка карточки — уровень программиста без `verify` (H-156, Р13).

Выбор тестов проверяется на временном репозитории git: изменённый модуль
выбирает ссылающиеся на него модули тестов, карточка — названные ею; база —
ветка PRD, а без неё `main`. Команды не исполняются: исполнитель подменён и
только записывает их (и пишет отчёт JUnit там, где его ждёт проверка).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from tools_import import tool

card_check = tool("tools/card_check.py")
tasks = card_check.runner
"""Раннер `tasks.py` — тот модуль, который проверка карточки и импортирует."""

CARD = "tasks/T-901-sample.md"
JUNIT_OK = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" tests="{count}">{cases}</testsuite></testsuites>
"""


def git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8", check=True
    )
    return result.stdout.strip()


def write(root: Path, path: str, text: str) -> None:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def commit(root: Path, message: str) -> None:
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Дерево на `main`: модули `interior.domain.foo/bar`, инструмент `tools/x.py`,
    тесты на каждый и карточка, называющая один тест харнесса."""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "t@example.invalid")
    git(root, "config", "user.name", "t")
    git(root, "config", "core.autocrlf", "false")
    write(root, "src/interior/domain/__init__.py", "")
    write(root, "src/interior/domain/foo.py", "A = 1\n")
    write(root, "src/interior/domain/bar.py", "B = 1\n")
    write(root, "tools/x.py", "X = 1\n")
    write(root, "tests/domain/test_foo.py", "from interior.domain.foo import A\n")
    write(root, "tests/domain/test_foo_from.py", "from interior.domain import (\n    foo,\n)\n")
    write(root, "tests/domain/test_bar.py", "import interior.domain.bar\n")
    write(root, "tests/harness/test_x.py", 'X = tool("tools/x.py")\n')
    write(root, "tests/harness/test_named.py", "def test_ok() -> None: ...\n")
    write(
        root,
        CARD,
        "# T-901\n\n**Артефакт:** `tests/harness/test_named.py`\n",
    )
    commit(root, "base")
    return root


def card(root: Path) -> Path:
    return root / CARD


def test_changed_module_selects_its_tests_and_card_named(repo: Path) -> None:
    git(repo, "checkout", "-q", "-b", "t/901")
    write(repo, "src/interior/domain/foo.py", "A = 2\n")
    commit(repo, "foo")

    selection = card_check.select(repo, card(repo))

    assert selection.base == "main"
    assert selection.tests == (
        "tests/domain/test_foo.py",
        "tests/domain/test_foo_from.py",
        "tests/harness/test_named.py",
    )
    assert selection.missing == ()


def test_prd_branch_is_base_when_card_branch_forks_from_it(repo: Path) -> None:
    git(repo, "checkout", "-q", "-b", "p/PRD-001")
    write(repo, "src/interior/domain/bar.py", "B = 2\n")
    commit(repo, "prd: bar")
    git(repo, "checkout", "-q", "-b", "t/901")
    write(repo, "src/interior/domain/foo.py", "A = 2\n")
    commit(repo, "card: foo")

    selection = card_check.select(repo, card(repo))

    assert selection.base == "p/PRD-001"
    assert "tests/domain/test_bar.py" not in selection.tests
    assert "tests/domain/test_foo.py" in selection.tests


def test_card_names_test_by_module_name_and_node(repo: Path) -> None:
    write(
        repo,
        CARD,
        "Критерий: test_bar.py и tests/harness/test_x.py::test_one; tests/harness/test_gone.py\n",
    )

    found, missing = card_check.named_tests(repo, card(repo).read_text(encoding="utf-8"))

    assert found == ["tests/harness/test_x.py::test_one", "tests/domain/test_bar.py"]
    assert missing == ["tests/harness/test_gone.py"]


class Recorder:
    """Исполнитель команд: записывает их, pytest отдаёт отчёт JUnit."""

    def __init__(self, *, failed: str | None = None, code: int = 0) -> None:
        self.commands: list[list[str]] = []
        self.failed = failed
        self.code = code

    def __call__(self, cmd: list[str], root: Path) -> int:
        self.commands.append(cmd)
        if "pytest" not in cmd:
            return 0
        junit = Path(next(arg for arg in cmd if arg.startswith("--junit-xml=")).split("=", 1)[1])
        cases = '<testcase classname="tests.harness.test_named" name="test_ok"/>'
        if self.failed:
            cases += (
                f'<testcase classname="tests.domain.test_foo" name="{self.failed}">'
                "<failure message='x'/></testcase>"
            )
        junit.write_text(JUNIT_OK.format(count=1, cases=cases), encoding="utf-8")
        return 1 if self.failed else self.code


def test_failed_tests_are_listed(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    git(repo, "checkout", "-q", "-b", "t/901")
    write(repo, "src/interior/domain/foo.py", "A = 2\n")

    code = card_check.main([CARD], root=repo, run=Recorder(failed="test_broken"))

    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert code == 1
    assert last == ("проверка карточки: ПРОВАЛ — pytest: упали tests.domain.test_foo::test_broken")


def test_empty_selection_is_error_with_hint(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(repo, CARD, "# T-901\n\nтестов не названо\n")
    commit(repo, "card without tests")
    git(repo, "checkout", "-q", "-b", "t/901")
    write(repo, "docs/note.md", "текст\n")
    recorder = Recorder()

    code = card_check.main(["T-901"], root=repo, run=recorder)

    out = capsys.readouterr().out
    assert code == 1
    assert recorder.commands == []
    assert "тесты не выбраны" in out
    assert "Назовите тесты в карточке" in out


def test_mypy_of_a_changed_test_module_sees_the_root_conftest() -> None:
    """Модуль тестов импортирует `conftest` корня `tests/`; `verify` гоняет mypy по
    всей области `[tool.mypy] files`, и `conftest` там есть. Проверка карточки обязана
    видеть то же: либо назвать `tests/conftest.py`, либо проверять всю область."""
    steps = dict(card_check.lint_commands(["tests/interfaces/test_web.py"]))
    mypy = steps["mypy"]
    named = [arg for arg in mypy[3:] if not arg.startswith("-")]
    assert not named or "tests/conftest.py" in named, mypy
