"""Заготовка подложного git-репозитория на прогон и копия на тест (H-052).

Тесты волн и хендоффа (`tests/harness/test_integrate_wave.py`,
`test_run_waves.py`, `test_waves.py`, `test_handoff.py`) строили подложный
репозиторий заново на каждый тест — `git init` и коммиты, десятки
подпроцессов `git`; на Windows под нагрузкой запуск `git` стоит до 0,5–0,7 с,
и сборка репозитория была заметной долей 2230 с модуля интеграции волны
(замер 4 ноября 2026). Теперь тот же код сборки исполняется один раз на
процесс pytest (фикстура с областью сессии; у каждого воркера xdist своя), а
тест получает копию каталога заготовки и дальше работает как раньше.

Заготовка живёт один прогон: она во временном каталоге прогона pytest, не
в рабочем дереве и не между прогонами, — правка кода сборки видна в
ближайшем прогоне, устаревать заготовке не на чем.

Почему только до worktree: git пишет абсолютный путь worktree в
`.git/worktrees/*/gitdir` и в файл `.git` самого worktree; копия с ними
указывала бы на чужой каталог. Заготовка с worktree и заготовка, сама
являющаяся worktree, отвергаются здесь — и при снятии, и при копировании.
Общая изменяемая заготовка запрещена: тесты идут параллельно и в любом
порядке, поэтому заготовку никто не правит, правят только копии.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

TEMPLATE_DIR_PREFIX = "repo-template-"
"""Префикс каталога заготовки во временном каталоге прогона pytest."""


def _refuse_worktrees(root: Path) -> None:
    git = root / ".git"
    if git.is_file():
        raise AssertionError(
            f"заготовка {root} — сама worktree (файл .git с абсолютным путём): "
            "копия указывала бы на чужой каталог (H-052)"
        )
    worktrees = git / "worktrees"
    if worktrees.exists() and any(worktrees.iterdir()):
        raise AssertionError(
            f"в заготовке {root} есть worktree ({worktrees}): git хранит их абсолютные "
            "пути, копия указывала бы на чужой каталог — заготовка снимается до "
            "первого `git worktree add`, worktree тест создаёт в своей копии (H-052)"
        )


def build_template(
    factory: pytest.TempPathFactory, name: str, build: Callable[[Path], None]
) -> Path:
    """Заготовка на прогон: `build(root)` над пустым каталогом во временном
    каталоге прогона pytest. Вызывается из фикстуры с `scope="session"`."""
    root = factory.mktemp(TEMPLATE_DIR_PREFIX + name, numbered=True)
    build(root)
    _refuse_worktrees(root)
    return root


def copy_template(template: Path, target: Path) -> Path:
    """Копия заготовки в `target` (каталог может уже существовать — например,
    `tmp_path` самого теста; совпадающих имён в нём быть не должно).

    Время файлов копия сохраняет (`copy2`), смену времени создания git видит
    и пересчитывает индекс при первом обращении — это дешевле сборки заново.
    """
    _refuse_worktrees(template)
    clashes = (
        sorted(entry.name for entry in template.iterdir() if (target / entry.name).exists())
        if target.exists()
        else []
    )
    if clashes:
        raise AssertionError(f"копия заготовки в {target} затёрла бы: {', '.join(clashes)}")
    shutil.copytree(template, target, symlinks=True, dirs_exist_ok=True)
    return target
