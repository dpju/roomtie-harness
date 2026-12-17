"""PRD харнесса 3.0: заведение, перечень, проверка (H-154), переходы, журнал, порядок (H-158),
удаление (H-173).

Формат каталога, поля и журнал — `tools/prd_model.py`; здесь команды.

    python tools/prd.py new --type продукт|харнесс|исправление [--slug S] "Название"
        номер — `tools/board.py reserve PRD` доски основного дерева; ветка
        `p/PRD-NNN` от вершины основной ветки и её worktree
        (`prd_branches.ensure_worktree`); в ветке — каталог `PRD-NNN-<slug>/` с
        `prd.md`, `design.md`, `journal.md`, статус IDEA (этап «черновик»),
        коммит заготовки. `ORDER` ветка не трогает. Печатает путь worktree и
        каталога; общее дерево после команды без изменений (H-198, F-276).
    python tools/prd.py list [--status S] [--type T]
        строки «номер — название — статус — дата [— ветка]» в порядке `ORDER`;
        PRD вне `ORDER` — следом, по номеру. PRD из несли́тых веток `p/PRD-*`
        видны со статусом с вершины ветки (`effective_docs`), ветка — пятым полем.
    python tools/prd.py check
        ошибки формата, по строке на ошибку, код 1; всё верно — ничего, код 0.
        Шаг `verify` (`tasks.py`, H-154), в уровне «документы» тоже. `prd.md`
        из несли́тых веток проверяется с их вершины.
    python tools/prd.py template
        перегенерировать `TEMPLATE.md` из перечня полей.
    python tools/prd.py attach PRD-NNN
        перенести незакоммиченный каталог PRD из общего дерева в его ветку
        `p/PRD-NNN` (ветка и worktree создаются от основной) коммитом и убрать
        копию и её незакоммиченную строку `ORDER` из общего дерева (H-198, п. 7).

Где живёт PRD (H-198). С заведения до слияния — в ветке `p/PRD-NNN` и её
worktree `../<дерево>-wt-PRD-NNN`: команды `move`, `reject`, `journal` находят
worktree по номеру (`place_of`), правят там и коммитят каталог PRD одним
коммитом на команду; правки руками (`prd.md`, `design.md`) делаются в том же
worktree и входят в ближайший коммит команды. PRD, чья ветка слита (READY и
дальше), правится в основном дереве и коммитится в основную ветку той же
командой — только пока роль держит замок `main` (`tools/main_lock.py`): замок
исключает гонку со слиянием; замка нет — отказ до правки файлов. Общее дерево
после любой команды чистое. Дерево не под git — правка на месте без коммита.

Статусы с поправкой на ветки — `effective_docs` (H-180): статус PRD в работе
живёт в его несли́той ветке `p/PRD-NNN` (F-253), поэтому `move`, диспетчер и
очередь слияний читают статусы через одну функцию, своих копий не держат.
    python tools/prd.py move PRD-NNN <статус | этап IDEA> [--comment C]
        переход по таблице `prd_model.TRANSITIONS` (H-158): роль из
        `HARNESS_ROLE` (нет переменной — продакт), запись журнала от этой роли
        после предыдущего перехода, условие перехода и проверка формата нового
        `prd.md`. Отказ — причины, код 1, файлы не меняются. Успех — статус с
        датой (этап IDEA — полем этапа), «Комментарий к статусу» — `--comment`
        или пусто, отметка `**Переход:**` в конец журнала, касание толчка
        диспетчера (`[harness3] poke_file` основного дерева), коммит.
    python tools/prd.py reject PRD-NNN --comment C
        то же, что `move PRD-NNN REJECTED`: комментарий обязателен.
    python tools/prd.py journal PRD-NNN [--role R] [--done …] [--notes …]
            [--overlaps …] [--owner-actions …] [--lessons …]
        дописать запись журнала `## ГГГГ-ММ-ДД — роль`; поле без значения
        пишется «нет». Роль — `--role`, иначе `HARNESS_ROLE`, иначе продакт;
        `--role`, расходящийся с `HARNESS_ROLE`, — отказ.
    python tools/prd.py order PRD-NNN --before PRD-MMM | --after PRD-MMM | --top
        переставить номер в `ORDER`; прочие строки файла не меняются. PRD из
        ветки встаёт в `ORDER` основного дерева этой командой.
    python tools/prd.py delete PRD-NNN --yes
        удалить каталог PRD, его строку в `ORDER`, несли́тую ветку `p/PRD-NNN` и
        её worktree (H-173: действие доски); без `--yes` — отказ. Печатает новый
        порядок.

Каталог — `[prd] dir` в `.harness/config.toml`. Права ролей на запись файлов
мимо команд — H-159.

Только stdlib.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import harness_config  # noqa: E402 — после пути `tools/`, как у прочих модулей
import main_lock  # noqa: E402
import prd_branches  # noqa: E402
import prd_model as model  # noqa: E402
from _write import write_text_lf as _write  # noqa: E402 — файлы под git: UTF-8 и LF (H-039)

ROOT = TOOLS.parent

PRD_FILES: tuple[str, ...] = (model.PRD_FILE, model.DESIGN_FILE, model.JOURNAL_FILE)
"""Файлы каталога PRD, по которым считается отпечаток рабочих файлов (H-185)."""

STEP_TITLE = "PRD в порядке"
"""Имя шага `verify` в `tasks.py` (`HARNESS`)."""

Reserve = Callable[[], str]
"""Выдача номера `PRD-NNN`; по умолчанию — доска (`board.Board.reserve`)."""


class PrdError(Exception):
    """Команда не исполнима: нет настроек, неверный аргумент, занятый каталог."""


def prd_dir(root: Path) -> tuple[Path, str]:
    """Каталог PRD дерева `root` и его путь из настроек."""
    relative = harness_config.load(root).prd.dir
    if not relative:
        raise PrdError(
            f"в {harness_config.CONFIG_RELATIVE} не задан [prd] dir — каталог PRD проекта"
        )
    return root.joinpath(*relative.split("/")), relative


def board_reserve(root: Path) -> Reserve:
    def reserve() -> str:
        import board  # по требованию: доска тянет git и файлы сессий

        return str(board.Board(root=root).reserve("PRD"))

    return reserve


def new(
    root: Path,
    title: str,
    kind: str,
    *,
    slug: str | None = None,
    today: date | None = None,
    reserve: Reserve | None = None,
    role: str | None = None,
    in_order: bool = True,
) -> Path:
    """Завести PRD: номер из резерва, три файла, строка в конце `ORDER`.

    `role` задан — строка «→ IDEA (черновик)» таблицы переходов: заводит только
    продакт. Роль из окружения разрешает командная строка, а не функция: тесты
    и вызовы из кода не зависят от `HARNESS_ROLE` сессии, в которой идут.
    `in_order=False` — `ORDER` не трогать: так заводит PRD в своей ветке
    `new_in_branch` (H-198, п. 4)."""
    title = _checked_title(title, kind, role)
    base, _ = prd_dir(root)
    order = base / model.ORDER_FILE
    if not order.is_file():
        raise PrdError(f"нет {order}: каталог PRD не заведён")
    import decisions  # одна транслитерация имён на харнесс (Н16)

    name = slug or decisions.slugify(title)
    number = (reserve or board_reserve(root))()
    if model.NUMBER_RE.match(number) is None:
        raise PrdError(f"резерв выдал «{number}», ждётся PRD-NNN")
    target = base / f"{number}-{name}"
    if model.DIR_RE.match(target.name) is None:
        raise PrdError(f"имя каталога «{target.name}» не PRD-NNN-<латиница-через-дефис>")
    day = (today or date.today()).isoformat()
    target.mkdir()
    _write(target / model.PRD_FILE, model.render_prd(number, title, kind, day))
    _write(target / model.DESIGN_FILE, model.render_design(number, title))
    _write(target / model.JOURNAL_FILE, model.render_journal(number, title))
    if in_order:
        text = order.read_text(encoding="utf-8")
        if text and not text.endswith("\n"):
            text += "\n"
        _write(order, f"{text}{number}\n")
    return target


def _checked_title(title: str, kind: str, role: str | None) -> str:
    """Аргументы `new` до резерва номера: отказ не занимает номер и ветку."""
    if role is not None and role != model.CREATE_ROLE:
        raise PrdError(f"PRD заводит роль {model.CREATE_ROLE}, а не {role}")
    title = " ".join(title.split())
    if kind not in model.TYPES:
        raise PrdError(f"неизвестный тип «{kind}»; известные: {', '.join(model.TYPES)}")
    if not title:
        raise PrdError("пустое название")
    spec = model.spec_of(model.F_TITLE)
    limit = spec.limit if spec is not None else None
    if limit is not None and len(title) > limit:
        raise PrdError(f"название {len(title)} символов, предел {limit}")
    return title


# --- где живёт PRD: ветка `p/PRD-NNN`, worktree, основное дерево (H-198) --------------


@dataclass(frozen=True)
class Place:
    """Где команда правит и коммитит файлы PRD.

    `in_branch` — worktree несли́той ветки `p/PRD-NNN` (`root` — он); иначе
    `root` — основное дерево, `branch` — основная ветка, коммит только под
    замком `main`."""

    root: Path
    branch: str
    in_branch: bool


def main_tree(root: Path) -> Path | None:
    """Корень основного дерева репозитория `root`; `None` — не git."""
    common = _git_out(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(common).parent if common else None


def place_of(root: Path, number: str) -> Place | None:
    """Место PRD `number`: worktree его несли́той ветки (нет worktree — открыть),
    иначе основное дерево. `None` — `root` не под git (тесты без git)."""
    main_root = main_tree(root)
    if main_root is None:
        return None
    main = harness_config.load(root).git.main
    branch = prd_branches.prd_branch(number)
    tip = _git_out(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}^{{commit}}")
    if tip and _git_text(root, "merge-base", "--is-ancestor", tip, main) is None:
        try:
            wt = prd_branches.ensure_worktree(main_root, number, main, None)
        except prd_branches.PrdBranchError as error:
            raise PrdError(str(error)) from error
        return Place(wt, branch, True)
    return Place(main_root, main, False)


def require_main_lock(root: Path, number: str) -> main_lock.Holder:
    """Живой держатель замка `main` — условие правки PRD в основном дереве
    (H-198, п. 8): без него команда отказывает до записи файлов."""
    holder = main_lock.read(main_lock.lock_path(root))
    if holder is None or not main_lock.pid_alive(holder.pid):
        raise PrdError(
            f"{number}: ветка PRD слита — правка идёт в основное дерево и коммитится в его "
            "ветку только под замком main (python tools/main_lock.py acquire --owner <роль> "
            f"--prd {number} --pid session); замок не взят — файлы не изменены"
        )
    return holder


def folder_of(root: Path, number: str) -> Path:
    base, shown = prd_dir(root)
    dirs = _catalog(base)
    if number not in dirs:
        raise PrdError(f"{number}: нет каталога PRD в {shown}")
    return dirs[number]


def _git_run(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if done.returncode != 0:
        raise PrdError(f"git {args[0]} в {root}: {(done.stderr or done.stdout).strip()}")
    return done.stdout.strip()


def commit_prd(place: Place, number: str, message: str) -> str:
    """Закоммитить каталог PRD в `place` одним коммитом; вернуть вершину.
    В основном дереве — только на основной ветке и под замком `main`."""
    if not place.in_branch:
        require_main_lock(place.root, number)
        current = _git_out(place.root, "branch", "--show-current")
        if current != place.branch:
            raise PrdError(
                f"{number}: основное дерево на ветке «{current}», а не {place.branch} — "
                "коммит перехода не сделан"
            )
    folder = folder_of(place.root, number)
    _git_run(place.root, "add", "--", str(folder))
    if not _git_out(place.root, "status", "--porcelain", "--", str(folder)):
        return _git_run(place.root, "rev-parse", "HEAD")
    _git_run(place.root, "commit", "-q", "-m", message, "--", str(folder))
    return _git_run(place.root, "rev-parse", "HEAD")


def new_in_branch(
    root: Path,
    title: str,
    kind: str,
    *,
    slug: str | None = None,
    today: date | None = None,
    reserve: Reserve | None = None,
    role: str | None = None,
) -> tuple[Path, Path]:
    """Завести PRD в своей ветке (H-198, п. 1): номер — с доски основного
    дерева, ветка `p/PRD-NNN` от основной и worktree, заготовка коммитом в
    ветке, `ORDER` не тронут. Вернуть (worktree, каталог PRD в нём)."""
    title = _checked_title(title, kind, role)
    main_root = main_tree(root)
    if main_root is None:
        raise PrdError(f"{root} не под git: PRD в ветке заводится в дереве репозитория")
    main = harness_config.load(root).git.main
    number = (reserve or board_reserve(main_root))()
    if model.NUMBER_RE.match(number) is None:
        raise PrdError(f"резерв выдал «{number}», ждётся PRD-NNN")
    branch = prd_branches.prd_branch(number)
    if _git_out(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}") is not None:
        raise PrdError(f"ветка {branch} уже есть — номер {number} занят")
    try:
        wt = prd_branches.ensure_worktree(main_root, number, main, None)
    except prd_branches.PrdBranchError as error:
        raise PrdError(str(error)) from error
    folder = new(wt, title, kind, slug=slug, today=today, reserve=lambda: number, in_order=False)
    commit_prd(Place(wt, branch, True), number, f"{number}: заведён — {model.IDEA} (черновик)")
    return wt, folder


def attach(root: Path, number: str) -> tuple[Path, Path]:
    """Перенести незакоммиченный каталог PRD из общего дерева в ветку `p/PRD-NNN`
    (H-198, п. 7): копия в worktree ветки и коммит, затем каталог и его
    незакоммиченная строка `ORDER` убираются из общего дерева. Каталог, хоть
    частью лежащий в коммите, — отказ: переносится только черновик."""
    main_root = main_tree(root)
    if main_root is None:
        raise PrdError(f"{root} не под git: переносить некуда")
    base, shown = prd_dir(main_root)
    folder = folder_of(main_root, number)
    relative = folder.relative_to(main_root).as_posix()
    if _git_out(main_root, "ls-files", "--", relative):
        raise PrdError(
            f"{number}: {shown}/{folder.name} уже в коммите — переносится только черновик"
        )
    main = harness_config.load(root).git.main
    try:
        wt = prd_branches.ensure_worktree(main_root, number, main, None)
    except prd_branches.PrdBranchError as error:
        raise PrdError(str(error)) from error
    target = wt / relative
    if target.exists():
        raise PrdError(f"{number}: в worktree {wt} каталог {relative} уже есть")
    shutil.copytree(folder, target)
    branch = prd_branches.prd_branch(number)
    commit_prd(Place(wt, branch, True), number, f"{number}: черновик перенесён из общего дерева")
    shutil.rmtree(folder, onexc=_writable_and_retry)
    order = base / model.ORDER_FILE
    committed = _git_text(main_root, "show", f"HEAD:{shown}/{model.ORDER_FILE}") or ""
    if order.is_file() and number not in model.read_order(committed)[0]:
        lines = [line for line in _read(order).splitlines() if line.strip() != number]
        _write(order, "\n".join(lines) + "\n")
    return wt, target


@dataclass(frozen=True)
class Row:
    """PRD в порядке беклога (H-173: доска; `list` печатает те же строки).

    `doc` — разобранный `prd.md` со статусом с поправкой на ветки
    (`effective_docs`), `None` — файла нет; `in_order` — номер стоит в `ORDER`
    (иначе строка идёт следом, по номеру); `branch` — несли́тая ветка `p/PRD-NNN`
    PRD (H-198), пусто — PRD только в дереве; `path` у PRD только в ветке —
    каталог, каким он лёг бы в дерево."""

    number: str
    path: Path
    doc: model.Document | None
    in_order: bool
    branch: str = ""

    @property
    def title(self) -> str:
        return self.doc.lines.get(model.F_TITLE, "") if self.doc is not None else ""

    @property
    def status(self) -> str:
        return self.doc.status if self.doc is not None else ""

    @property
    def shown_status(self) -> str:
        """Статус с этапом IDEA в скобках — как его печатает `list`."""
        if self.doc is None:
            return ""
        stage = self.doc.lines.get(model.F_STAGE, "")
        if self.doc.status == model.IDEA and stage:
            return f"{self.doc.status} ({stage})"
        return self.doc.status

    @property
    def kind(self) -> str:
        return self.doc.kind if self.doc is not None else ""

    @property
    def date(self) -> str:
        return self.doc.status_date if self.doc is not None else ""


def rows(root: Path) -> list[Row]:
    """PRD дерева и несли́тых веток `p/PRD-*` в порядке `ORDER`; PRD вне `ORDER`
    — следом, по номеру. Статус — с поправкой на ветки (H-198, п. 5)."""
    base, _ = prd_dir(root)
    found = _catalog(base)
    branches = branch_docs(root)
    docs = effective_docs(root, tree=tree_docs(base), branches=branches)
    numbers = set(found) | set(docs)
    in_order = set(order_numbers(root)) & numbers
    result: list[Row] = []
    for number in ordered(order_numbers(root), numbers):
        head = branches.get(number)
        path = found.get(number) or base / Path(head.path if head else number).parent.name
        branch = head.branch if head is not None else ""
        result.append(Row(number, path, docs.get(number), number in in_order, branch))
    return result


def listing(root: Path, status: str | None = None, kind: str | None = None) -> list[str]:
    """Строки «номер — название — статус — дата» в порядке `ORDER`; у PRD с
    несли́той веткой — пятое поле, ветка."""
    lines: list[str] = []
    for row in rows(root):
        if row.doc is None:
            lines.append(f"{row.number} — (нет {model.PRD_FILE}) — ? — ?")
            continue
        if status is not None and row.status != status:
            continue
        if kind is not None and row.kind != kind:
            continue
        lines.append(
            f"{row.number} — {row.title or '?'} — {row.shown_status or '?'} — {row.date or '?'}"
            + (f" — {row.branch}" if row.branch else "")
        )
    return lines


def check(root: Path) -> list[model.Problem]:
    """Ошибки каталога дерева и `prd.md` с вершин несли́тых веток `p/PRD-*`."""
    base, relative = prd_dir(root)
    branches = branch_docs(root)
    problems = model.check_tree(base, relative, branches)
    for number, head in sorted(branches.items()):
        problems += model.check_document(f"{head.branch}:{head.path}", number, head.doc)
    return problems


def write_template(root: Path) -> Path:
    base, _ = prd_dir(root)
    path = base / model.TEMPLATE_FILE
    _write(path, model.render_template())
    return path


# --- роли, переходы, журнал, порядок (H-158) ------------------------------------------

JOURNAL_OPTIONS: dict[str, str] = {
    "Сделано": "done",
    "Заметки для следующей роли": "notes",
    "Пересечения с другими PRD": "overlaps",
    "Действия владельца": "owner_actions",
    "Оценки уроков": "lessons",
}
"""Поле записи журнала → ключ `--…` команды `journal`. Полноту по
`prd_model.JOURNAL_FIELDS` сверяет тест (Н16)."""

EMPTY_VALUE = "нет"
"""Значение поля журнала, которое не задано: «нет» — ответ, пропуск — нет."""


def session_role(explicit: str | None = None) -> str:
    """Роль команды: явная, иначе `HARNESS_ROLE`, иначе продакт (интерактивная
    сессия владельца). Явная, расходящаяся с `HARNESS_ROLE`, — отказ: роль
    сессии не пишет от чужого имени."""
    env = os.environ.get(model.ROLE_ENV, "").strip()
    if explicit and env and explicit != env:
        raise PrdError(f"роль {explicit} расходится с {model.ROLE_ENV}={env}")
    role = explicit or env or model.ROLE_PRODUCT
    if role not in harness_config.ROLE_NAMES:
        known = ", ".join(harness_config.ROLE_NAMES)
        raise PrdError(f"неизвестная роль «{role}»; известные: {known}")
    return role


@dataclass(frozen=True)
class GitView:
    """Что `move` спрашивает у git: вершину ветки, слита ли вершина в основную,
    уровень записи раннера о зелёном `verify` на ней (H-178) и `prd.md` несли́тых
    веток PRD (H-180; `None` — веток нет: тесты без git)."""

    tip: Callable[[str], str | None]
    merged: Callable[[str], bool]
    verified: Callable[[str], str | None]
    branches: Callable[[], Mapping[str, BranchDoc]] | None = None
    prd_only_since: Callable[[str, str], bool] | None = None
    """`(sha, ветка)` — коммит предок вершины ветки, и после него менялись только
    файлы `prd/` (коммиты самой `prd.py`, H-198); `None` — считать, что нет."""


def _git_text(root: Path, *args: str) -> str | None:
    """Вывод git как есть; отказ — `None`. UTF-8 явно: `prd.md` на кириллице,
    кодировка консоли Windows его бы исказила."""
    done = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return done.stdout if done.returncode == 0 else None


def _git_out(root: Path, *args: str) -> str | None:
    text = _git_text(root, *args)
    return text.strip() if text is not None else None


def verified_level(root: Path, rev: str) -> str | None:
    """Ключ уровня записи раннера о зелёном `verify` на коммите `rev` — там же, где
    её читает `python tasks.py verified` (H-054, H-145): `interior-verified.json`
    общего каталога git, ключ — id дерева коммита, прежние записи — по sha.
    Нет коммита, файла или записи — `None`; нечитаемый файл — тоже `None`:
    переход откажет «нет записи», а прогон перепишет файл."""
    sha = _git_out(root, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
    common = _git_out(root, "rev-parse", "--git-common-dir")
    if sha is None or common is None:
        return None
    path = Path(common) if Path(common).is_absolute() else root / common
    try:
        data = json.loads((path / model.VERIFIED_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    tips = data.get("tips") if isinstance(data, dict) else None
    if not isinstance(tips, dict):
        return None
    tree = _git_out(root, "rev-parse", f"{sha}^{{tree}}")
    entry = tips.get(tree) if tree else None
    if not isinstance(entry, dict):
        entry = tips.get(sha)
    level = entry.get("level") if isinstance(entry, dict) else None
    return level if isinstance(level, str) else None


def repo_git(root: Path) -> GitView:
    """Git дерева `root`; основная ветка — `[git] main` настроек."""
    main = harness_config.load(root).git.main

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, text=True, check=False
        )

    def tip(branch: str) -> str | None:
        done = run("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}^{{commit}}")
        return (done.stdout.strip() or None) if done.returncode == 0 else None

    def merged(sha: str) -> bool:
        return run("merge-base", "--is-ancestor", sha, main).returncode == 0

    def prd_only_since(sha: str, branch: str) -> bool:
        head = tip(branch)
        if head is None or run("merge-base", "--is-ancestor", sha, head).returncode != 0:
            return False
        done = run("diff", "--name-only", sha, head)
        paths = [line.strip() for line in done.stdout.splitlines() if line.strip()]
        return done.returncode == 0 and all(path.startswith("prd/") for path in paths)

    return GitView(
        tip,
        merged,
        lambda sha: verified_level(root, sha),
        lambda: branch_docs(root),
        prd_only_since,
    )


# --- статусы с поправкой на ветки (H-180) --------------------------------------------

PROGRESS: tuple[str, ...] = tuple(s for s in model.STATUSES if s != model.REJECTED)
"""Ход статусов: из дерева и ветки берётся дальний."""


@dataclass(frozen=True)
class BranchDoc:
    """`prd.md` несли́той ветки `p/PRD-NNN`: ветка, её вершина, путь файла в ней."""

    branch: str
    tip: str
    path: str
    doc: model.Document


def branch_docs(root: Path) -> dict[str, BranchDoc]:
    """`prd.md` несли́тых веток `p/PRD-NNN` по номеру; ветка без каталога PRD или
    уже в основной — мимо. Не git — пусто."""
    main = harness_config.load(root).git.main
    _, prd_rel = prd_dir(root)
    refs = _git_out(
        root, "for-each-ref", "--format=%(refname:short)", f"refs/heads/{model.BRANCH_PREFIX}"
    )
    found: dict[str, BranchDoc] = {}
    for branch in (refs or "").split():
        number = branch[len(model.BRANCH_PREFIX) :]
        if model.NUMBER_RE.match(number) is None:
            continue
        tip = _git_out(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}^{{commit}}")
        if not tip or _git_text(root, "merge-base", "--is-ancestor", tip, main) is not None:
            continue
        listed = _git_out(root, "ls-tree", "--name-only", tip, f"{prd_rel}/") or ""
        folders = [
            line
            for line in listed.splitlines()
            if (m := model.DIR_RE.match(line.rsplit("/", 1)[-1])) and m.group(1) == number
        ]
        if not folders:
            continue
        path = f"{folders[0]}/{model.PRD_FILE}"
        shown = _git_text(root, "show", f"{tip}:{path}")
        if shown is not None:
            found[number] = BranchDoc(branch, tip, path, model.parse_prd(shown))
    return found


def tree_docs(base: Path) -> dict[str, model.Document]:
    """`prd.md` каталога `base` по номеру; каталог без файла — мимо."""
    return {
        number: model.parse_prd(_read(path / model.PRD_FILE))
        for number, path in _catalog(base).items()
        if (path / model.PRD_FILE).is_file()
    }


def _rank(status: str) -> int:
    if status == model.REJECTED:
        return len(PROGRESS)
    return PROGRESS.index(status) if status in PROGRESS else -1


def effective_docs(
    root: Path,
    *,
    tree: Mapping[str, model.Document] | None = None,
    branches: Mapping[str, BranchDoc] | None = None,
) -> dict[str, model.Document]:
    """Статус каждого PRD с поправкой на ветки — правило H-169, одно место (H-180).

    Из `prd.md` дерева и несли́той ветки `p/PRD-NNN` берётся тот, чей статус
    дальше по ходу `PROGRESS`; REJECTED дерева побеждает: отклонение — слово
    владельца в основной ветке. PRD только в ветке — из ветки. `tree` и
    `branches` заданы — `root` не читается (тесты и `move`, где дерево уже
    прочитано)."""
    docs = dict(tree if tree is not None else tree_docs(prd_dir(root)[0]))
    for number, found in (branches if branches is not None else branch_docs(root)).items():
        here = docs.get(number)
        if here is None or (
            here.status != model.REJECTED and _rank(found.doc.status) > _rank(here.status)
        ):
            docs[number] = found.doc
    return docs


def order_numbers(root: Path) -> list[str]:
    """Номера из `ORDER` по порядку; файла нет — пусто."""
    path = prd_dir(root)[0] / model.ORDER_FILE
    return model.read_order(path.read_text(encoding="utf-8"))[0] if path.is_file() else []


def ordered(order: Sequence[str], numbers: Iterable[str]) -> list[str]:
    """`numbers` в порядке `order`; не названные там — следом, по номеру."""
    known = set(numbers)
    first = [n for n in dict.fromkeys(order) if n in known]
    return first + sorted(known - set(first))


def _catalog(base: Path) -> dict[str, Path]:
    """Каталоги PRD по номеру; повтор номера называет `check`, здесь — первый."""
    found: dict[str, Path] = {}
    if base.is_dir():
        for entry in sorted(base.iterdir(), key=lambda path: path.name):
            match = model.DIR_RE.match(entry.name)
            if match and entry.is_dir():
                found.setdefault(match.group(1), entry)
    return found


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def _with_newline(text: str) -> str:
    return text if not text or text.endswith("\n") else text + "\n"


def move(
    root: Path,
    number: str,
    target: str,
    *,
    role: str,
    comment: str = "",
    today: date | None = None,
    git: GitView | None = None,
) -> str:
    """Перевести PRD по таблице переходов; вернуть строку «номер: откуда → куда».

    Порядок: переход есть в таблице → роль его → запись журнала роли после
    предыдущего перехода → условие и формат нового `prd.md`. Любой отказ —
    `PrdError` с причинами до записи: файлы не меняются."""
    base, shown = prd_dir(root)
    dirs = _catalog(base)
    if number not in dirs:
        raise PrdError(f"{number}: нет каталога PRD в {shown}")
    path = dirs[number]
    prd_path = path / model.PRD_FILE
    if not prd_path.is_file():
        raise PrdError(f"{number}: нет {model.PRD_FILE}")
    text = prd_path.read_text(encoding="utf-8")
    before = model.parse_prd(text)
    source = model.state_of(before)
    try:
        goal = model.parse_target(target)
    except ValueError as error:
        raise PrdError(str(error)) from error
    if goal == model.State(model.IDEA):
        raise PrdError(
            f"в {model.IDEA} PRD приходит командой new; этап IDEA — целью move: "
            + ", ".join(model.STAGES)
        )
    head = f"{number}: {source.render()} → {goal.render()}"
    transition = model.find_transition(source, goal)
    if transition is None:
        allowed = [t.target.render() for t in model.TRANSITIONS if t.matches(source, t.target)]
        raise PrdError(
            f"{head} — такого перехода нет в таблице; из {source.render()}: "
            + (", ".join(allowed) or "переходов нет")
        )
    if role != transition.role:
        raise PrdError(f"{head} — переход роли {transition.role}, а не {role}")
    journal_path = path / model.JOURNAL_FILE
    journal_text = _read(journal_path)
    broken = model.check_journal(f"{shown}/{path.name}/{model.JOURNAL_FILE}", journal_text)
    if broken:
        raise PrdError(f"{head} — журнал не в порядке:\n{model.render_problems(broken)}")
    entries, _ = model.parse_journal(journal_text)
    entry = model.entry_after_last_transition(entries, role)
    if entry is None:
        raise PrdError(
            f"{head} — нет записи журнала роли {role} после предыдущего перехода: "
            f"python tools/prd.py journal {number} --role {role} --done …"
        )
    day = (today or date.today()).isoformat()
    new_text = text
    if goal.status != source.status:
        new_text = model.set_line(new_text, model.F_STATUS, f"{goal.status} ({day})")
    if goal.stage:
        new_text = model.set_line(new_text, model.F_STAGE, goal.stage)
    new_text = model.set_line(new_text, model.F_COMMENT, " ".join(comment.split()))
    after = model.parse_prd(new_text)
    settings = harness_config.load(root).harness3_settings()
    view = git or repo_git(root)
    # Места тимлидов и автодеплой считаются по статусам с поправкой на ветки:
    # IN PROGRESS чужих PRD лежит в их ветках, в дереве его нет (F-259, H-180).
    seen = effective_docs(
        root, tree=tree_docs(base), branches=view.branches() if view.branches else {}
    )
    others = {other: doc for other, doc in seen.items() if other != number}
    context = model.MoveContext(
        number=number,
        before=before,
        after=after,
        design=_read(path / model.DESIGN_FILE),
        entry=entry,
        others=others,
        max_teamleads=settings.max_teamleads,
        tip=lambda: view.tip(f"{model.BRANCH_PREFIX}{number}"),
        merged=view.merged,
        verified=view.verified,
        prd_only_since=lambda sha: bool(
            view.prd_only_since and view.prd_only_since(sha, f"{model.BRANCH_PREFIX}{number}")
        ),
    )
    reasons = transition.check(context)
    reasons += [
        problem.render()
        for problem in model.check_document(f"{shown}/{path.name}/{model.PRD_FILE}", number, after)
    ]
    if reasons:
        listed = "\n".join(f"  {reason}" for reason in reasons)
        raise PrdError(f"{head} — условие «{transition.when}» не выполнено:\n{listed}")
    # Толчок — диспетчеру основного дерева: `move` идёт в worktree ветки PRD (H-198).
    poke = (main_tree(root) or root).joinpath(*settings.poke_file.split("/"))
    _write(prd_path, new_text)
    marker = f"**{model.JOURNAL_TRANSITION}:** {source.render()} → {goal.render()} — {role}, {day}"
    _write(journal_path, f"{_with_newline(journal_text)}{marker}\n")
    poke.parent.mkdir(parents=True, exist_ok=True)
    poke.touch()
    os.utime(poke)
    return head


def reject(
    root: Path,
    number: str,
    comment: str,
    *,
    role: str,
    today: date | None = None,
    git: GitView | None = None,
) -> str:
    """`move PRD-NNN REJECTED` с обязательным комментарием."""
    if not comment.strip():
        raise PrdError(f"{number}: отклонение без комментария к статусу")
    return move(root, number, model.REJECTED, role=role, comment=comment, today=today, git=git)


def _value_lines(name: str, value: str) -> list[str]:
    parts = [line.strip() for line in value.splitlines() if line.strip()] or [EMPTY_VALUE]
    for line in parts[1:]:
        if line.startswith("## ") or model.FIELD_RE.match(line):
            raise PrdError(f"строка «{line}» поля «{name}» читалась бы заголовком или полем")
    return [f"**{name}:** {parts[0]}", *parts[1:]]


def journal(
    root: Path,
    number: str,
    role: str,
    values: Mapping[str, str],
    *,
    today: date | None = None,
) -> Path:
    """Дописать запись журнала роли; поле без значения — «нет». Прежнее не правится."""
    unknown = [name for name in values if name not in model.JOURNAL_FIELDS]
    if unknown:
        raise PrdError(f"неизвестные поля записи журнала: {', '.join(unknown)}")
    if role not in harness_config.ROLE_NAMES:
        raise PrdError(
            f"неизвестная роль «{role}»; известные: {', '.join(harness_config.ROLE_NAMES)}"
        )
    base, shown = prd_dir(root)
    dirs = _catalog(base)
    if number not in dirs:
        raise PrdError(f"{number}: нет каталога PRD в {shown}")
    day = (today or date.today()).isoformat()
    lines = [f"## {day} — {role}", ""]
    for name in model.JOURNAL_FIELDS:
        lines += _value_lines(name, values.get(name, ""))
    chunk = "\n".join(lines) + "\n"
    entries, errors = model.parse_journal(chunk)
    if errors or len(entries) != 1 or set(entries[0].fields) != set(model.JOURNAL_FIELDS):
        raise PrdError(f"запись журнала не разбирается обратно: {errors or entries}")
    path = dirs[number] / model.JOURNAL_FILE
    _write(path, f"{_with_newline(_read(path))}\n{chunk}")
    return path


def order(
    root: Path,
    number: str,
    *,
    before: str | None = None,
    after: str | None = None,
    top: bool = False,
) -> list[str]:
    """Переставить номер в `ORDER`: перед, после другого или наверх. Номер
    вне `ORDER` встаёт на место; комментарии и прочие строки не меняются."""
    if sum((before is not None, after is not None, top)) != 1:
        raise PrdError("ровно одно из --before, --after, --top")
    base, shown = prd_dir(root)
    if number not in _catalog(base) and number not in branch_docs(root):
        raise PrdError(f"{number}: нет каталога PRD в {shown} и в ветках p/PRD-*")
    anchor = before or after
    if anchor == number:
        raise PrdError(f"{number} не ставится относительно себя")
    path = base / model.ORDER_FILE
    lines = [line for line in _read(path).splitlines() if line.strip() != number]
    numbered = [i for i, line in enumerate(lines) if model.NUMBER_RE.match(line.strip())]
    if top:
        at = numbered[0] if numbered else len(lines)
    else:
        found = next((i for i in numbered if lines[i].strip() == anchor), None)
        if found is None:
            raise PrdError(f"{anchor} нет в {model.ORDER_FILE}")
        at = found if before is not None else found + 1
    lines.insert(at, number)
    _write(path, "\n".join(lines) + "\n")
    return model.read_order(_read(path))[0]


def delete(root: Path, number: str) -> list[str]:
    """Удалить PRD: каталог `PRD-NNN-<slug>/` целиком и строку номера в `ORDER`
    (H-173, действие доски «удалить» после подтверждения). Прочие строки `ORDER`
    не меняются; вернуть удалённое — только из git. Возвращает новый порядок.

    Сначала каталог, потом `ORDER`: каталог не удалился (файл занят) — отказ, и
    `ORDER` цел; не записался `ORDER` — висячий номер назовёт `check`. PRD с
    несли́той веткой `p/PRD-NNN` (H-198): её worktree и ветка удаляются тоже —
    отклонённый на IDEA PRD живёт только в ветке, иначе его не убрать."""
    if model.NUMBER_RE.match(number) is None:
        raise PrdError(f"«{number}» не номер PRD-NNN")
    base, shown = prd_dir(root)
    dirs = _catalog(base)
    head = branch_docs(root).get(number)
    if number not in dirs and head is None:
        raise PrdError(f"{number}: нет каталога PRD в {shown} и в ветках p/PRD-*")
    if number in dirs:
        try:
            shutil.rmtree(dirs[number], onexc=_writable_and_retry)
        except OSError as error:
            raise PrdError(f"{number}: каталог не удалён ({error})") from error
    if head is not None:
        _drop_branch(root, head.branch)
    path = base / model.ORDER_FILE
    if path.is_file():
        lines = [line for line in _read(path).splitlines() if line.strip() != number]
        _write(path, "\n".join(lines) + "\n")
    return model.read_order(_read(path))[0]


def _drop_branch(root: Path, branch: str) -> None:
    """Снять worktree ветки PRD (с незакоммиченным — тоже: удаление подтверждено)
    и саму ветку."""
    for line in (_git_out(root, "worktree", "list", "--porcelain") or "").splitlines():
        if line.startswith("worktree "):
            path = line[len("worktree ") :]
        elif line == f"branch refs/heads/{branch}":
            _git_run(root, "worktree", "remove", "--force", path)
    _git_run(root, "branch", "-D", branch)


def _writable_and_retry(function: Callable[..., object], path: str, _exc: BaseException) -> None:
    """Файл только для чтения (git на Windows) — снять признак и повторить."""
    Path(path).chmod(stat.S_IWRITE)
    function(path)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--root", type=Path, default=ROOT, help="корень дерева")
    commands = parser.add_subparsers(dest="command", required=True)
    new_cmd = commands.add_parser("new", help="завести PRD; печатает путь каталога")
    new_cmd.add_argument("--type", dest="kind", required=True, choices=model.TYPES)
    new_cmd.add_argument("--slug", help="имя каталога после номера вместо транслитерации")
    new_cmd.add_argument("title", nargs="+", help="название — ценность для пользователя")
    list_cmd = commands.add_parser("list", help="PRD в порядке беклога")
    list_cmd.add_argument("--status", choices=model.STATUSES)
    list_cmd.add_argument("--type", dest="kind", choices=model.TYPES)
    commands.add_parser("check", help="ошибки формата; всё верно — ничего")
    commands.add_parser("template", help="перегенерировать TEMPLATE.md")
    attach_cmd = commands.add_parser("attach", help="перенести черновик PRD из дерева в ветку")
    attach_cmd.add_argument("number", help="PRD-NNN")
    move_cmd = commands.add_parser("move", help="перевести статус по таблице переходов")
    move_cmd.add_argument("number", help="PRD-NNN")
    move_cmd.add_argument("target", nargs="+", help="статус или этап IDEA")
    move_cmd.add_argument("--comment", default="", help="комментарий к статусу")
    reject_cmd = commands.add_parser("reject", help="перевести в REJECTED с комментарием")
    reject_cmd.add_argument("number", help="PRD-NNN")
    reject_cmd.add_argument("--comment", required=True, help="почему отклонён")
    journal_cmd = commands.add_parser("journal", help="дописать запись журнала")
    journal_cmd.add_argument("number", help="PRD-NNN")
    journal_cmd.add_argument("--role", choices=harness_config.ROLE_NAMES)
    for name, option in JOURNAL_OPTIONS.items():
        journal_cmd.add_argument(
            f"--{option.replace('_', '-')}", dest=option, default="", help=f"«{name}»"
        )
    order_cmd = commands.add_parser("order", help="переставить номер в ORDER")
    order_cmd.add_argument("number", help="PRD-NNN")
    place = order_cmd.add_mutually_exclusive_group(required=True)
    place.add_argument("--before", metavar="PRD-MMM")
    place.add_argument("--after", metavar="PRD-MMM")
    place.add_argument("--top", action="store_true")
    delete_cmd = commands.add_parser("delete", help="удалить каталог PRD и строку ORDER")
    delete_cmd.add_argument("number", help="PRD-NNN")
    delete_cmd.add_argument(
        "--yes", action="store_true", required=True, help="подтверждение: удаление не отменить"
    )
    return parser


def _run_placed(args: argparse.Namespace, root: Path) -> int:
    """`move`, `reject`, `journal`: правка в месте PRD и коммит (H-198, п. 2, 8)."""
    number: str = args.number
    place = place_of(root, number)
    work = place.root if place is not None else root
    if place is not None and not place.in_branch:
        require_main_lock(place.root, number)
    role = session_role(args.role if args.command == "journal" else None)
    if args.command == "move":
        result = move(work, number, " ".join(args.target), role=role, comment=args.comment)
        message = f"{result} — {role}"
    elif args.command == "reject":
        result = reject(work, number, args.comment, role=role)
        message = f"{result} — {role}"
    else:
        values = {name: getattr(args, option) for name, option in JOURNAL_OPTIONS.items()}
        result = journal(work, number, role, values).relative_to(work).as_posix()
        message = f"{number}: запись журнала — {role}"
    print(result)
    if place is not None:
        sha = commit_prd(place, number, message)
        print(f"коммит {sha[:12]} в {place.branch}: {place.root}")
    return 0


def _run(args: argparse.Namespace) -> int:
    root: Path = args.root
    if args.command == "new":
        title = " ".join(args.title)
        if main_tree(root) is None:
            print(new(root, title, args.kind, slug=args.slug, role=session_role()).as_posix())
            return 0
        wt, made = new_in_branch(root, title, args.kind, slug=args.slug, role=session_role())
        number = made.name.split("-", 2)[0] + "-" + made.name.split("-", 2)[1]
        print(f"ветка {prd_branches.prd_branch(number)}: {wt}")
        print(made.relative_to(wt).as_posix())
        return 0
    if args.command in ("move", "reject", "journal"):
        return _run_placed(args, root)
    if args.command == "attach":
        wt, made = attach(root, args.number)
        print(f"ветка {prd_branches.prd_branch(args.number)}: {wt}")
        print(made.relative_to(wt).as_posix())
        return 0
    if args.command == "order":
        for number in order(root, args.number, before=args.before, after=args.after, top=args.top):
            print(number)
        return 0
    if args.command == "delete":
        for number in delete(root, args.number):
            print(number)
        return 0
    if args.command == "list":
        for line in listing(root, args.status, args.kind):
            print(line)
        return 0
    if args.command == "template":
        print(write_template(root).relative_to(root).as_posix())
        return 0
    problems = check(root)
    if problems:
        print(model.render_problems(problems))
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = _parser().parse_args(argv)
    try:
        return _run(args)
    except (PrdError, harness_config.ConfigError) as error:
        print(f"PRD: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
