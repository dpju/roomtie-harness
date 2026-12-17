"""Шаг mypy в `verify` проверяет и платформу CI (H-061, находка F-148).

`verify` исполняется на Windows машины владельца, CI — на Linux
(`.github/workflows/ci.yml`), а mypy проверяет только платформу машины, где
запущен: код после раннего `return` по `sys.platform == "win32"` на Windows
достижим, а на Linux mypy со `warn_unreachable` называет его недостижимым.
Так T-134 была зелёной у владельца и красной в CI. Тест
`tests/contracts/test_platform_branches.py` закрывает модули, где есть
`sys.platform`; шаг шире — ловит и прочие платформенные развилки типов
(`os.killpg`, `signal.SIGKILL`, typeshed с `sys.platform` внутри), поэтому
`verify` вне Linux прогоняет mypy второй раз — за Linux, отдельным шагом с
платформой в имени и со своим каталогом кэша.

Здесь — подложное дерево с одним модулем-образцом: шаг за Linux краснеет на
нём с платформой в итоговой строке, основной проход на Windows — нет.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from tools_import import load_file, tool

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, relative: str) -> Any:
    return load_file(ROOT / relative, name)


tasks = _load("tasks_platform_types_test", "tasks.py")
secrets = tool("tools/check_secrets.py")

EARLY_RETURN = (
    "import sys\n"
    "\n\n"
    "def windows_only() -> int:\n"
    '    if sys.platform != "win32":\n'
    "        return 0\n"
    "    value = 1\n"
    "    return value\n"
)
"""Ровно случай F-148: ранний `return` вне Windows — на Linux строки после него
недостижимы, на Windows достижимы обе ветки. Развилка `if/return` + `return`
с условием `== "win32"` не годится: её хвост недостижим на самой Windows, и
основной проход краснел бы тоже."""

CONFIG = (
    "[tool.mypy]\n"
    'python_version = "3.12"\n'
    "strict = true\n"
    "warn_unreachable = true\n"
    'files = ["probe.py"]\n'
)
"""Флаги, от которых зависит класс: `strict` и `warn_unreachable`, как в
`pyproject.toml` дерева, без плагинов — подложному дереву они не нужны."""


@pytest.fixture
def probe_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Подложный корень `run`: модуль-образец и конфигурация mypy."""
    root = tmp_path / "tree"
    (root / "src").mkdir(parents=True)
    (root / "probe.py").write_text(EARLY_RETURN, encoding="utf-8")
    (root / "pyproject.toml").write_text(CONFIG, encoding="utf-8")
    monkeypatch.setattr(tasks, "ROOT", root)
    return root


def _linux_step(platform: str) -> tuple[str, list[str]]:
    steps = tasks.types_steps(platform)
    linux = [(title, cmd) for title, cmd in steps if tasks.CI_PLATFORM in title]
    assert len(linux) == 1, f"шагов mypy за {tasks.CI_PLATFORM}: {len(linux)} — {steps}"
    title, cmd = linux[0]
    assert isinstance(cmd, list)
    return title, cmd


def _flag(cmd: list[str], name: str) -> str:
    assert name in cmd, f"у команды {cmd} нет {name}"
    return cmd[cmd.index(name) + 1]


def test_types_on_windows_add_a_linux_pass() -> None:
    title, cmd = _linux_step("win32")
    assert cmd[0] == "mypy"
    assert _flag(cmd, "--platform") == "linux"
    assert title == "mypy за платформу linux"


def test_types_on_linux_is_the_main_pass_only() -> None:
    # На Linux основной проход и есть проход за платформу CI: второй — дубль.
    assert tasks.types_steps("linux") == [("mypy", ["mypy"])]
