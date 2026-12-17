"""Предохранитель прав по роли в каталоге PRD харнесса 3.0 (H-159).

Хук `PreToolUse`. Решение Р3 проекта 3.0 (`docs/harness3/architecture.md`,
ADR-0059): PRD — каталог, у каждого файла которого свой хозяин, и права по
роли держит предохранитель, а не проза. В 2.0 права держались прозой —
`product/` зона владельца, запись хендоффа неизменяема — и правка записи
хендоффа в коммите красила `verify` владельца (F-240): правило, которое
соблюдается памятью, ломается в первый раз, когда о нём забыли.

Роль — переменная окружения `HARNESS_ROLE` процесса Claude Code; диспетчер
ставит её сессии роли (`claude -p`). Перечень ролей — `harness_config.ROLE_NAMES`,
второго здесь нет. Переменной нет (или она пуста) — интерактивная сессия
владельца, у неё права продакта.

Права на запись (`Write`, `Edit`, `NotebookEdit`) в каталог PRD из раздела
`[prd] dir` настроек того дерева, куда идёт запись:

* `prd.md` любого PRD и `ORDER` — продакт и интерактивная сессия;
* `design.md` — тимлид;
* `journal.md` — никто напрямую: запись дописывается только
  `python tools/prd.py journal` (журнал только растёт, правка задним числом
  ломала бы след ролей);
* прочие файлы каталога (`TEMPLATE.md`, вложения PRD) — как `prd.md`: это
  каталог продакта;
* программист, тестировщик и SCM-инженер в каталоге PRD не пишут ничего;
* неизвестное значение `HARNESS_ROLE` (опечатка, роль не из перечня) не пишет
  ничего: прав по догадке нет (Н3).

**Субагент сессии с ролью пишет как программист.** Программист — субагент
тимлида (`docs/harness3/architecture.md`, «Роли») и наследует окружение
тимлида вместе с `HARNESS_ROLE=teamlead`; признак субагента — `agent_id` во
входе хука (проба H-123, `tools/hooks/mailbox_deliver.py`). Прочие субагенты
ролей (`Explore`, `critic`) в каталог PRD не пишут вовсе, им запрет не мешает.
Субагенты интерактивной сессии без `HARNESS_ROLE` — исполнители 2.0 — остаются
с правами сессии: хук не мешает 2.0.

**Удаление в каталоге PRD** — каталога PRD, его файла или всего каталога
беклога — выносится на подтверждение владельца (`ask`) любой роли. Узнаётся
команда оболочки (`Bash`, `PowerShell`) в позиции команды, разбором
`guard.py` (`rm`, `rmdir`, `unlink`, `Remove-Item` и его псевдонимы, `git rm`,
`git clean`, с `cd` и `git -C` той же команды); слово `rm` в тексте `echo`
или сообщения коммита — данные. В автономной сессии вопрос равен отказу —
так и задумано: удалить PRD без владельца нельзя.

Чего хук не ловит: запись в каталог PRD командой оболочки (`>`, `sed -i`,
`write_text`) — контракт H-159 о `Write`/`Edit`; удаление кодом
(`shutil.rmtree`) и `find -delete`.

Дерево — ближайший вверх от пути каталог с `.harness/config.toml`, поэтому
хук из основного дерева видит и каталог PRD worktree. Дерева нет, в нём нет
`[prd] dir` или настройки не читаются — хук молчит.

**Открывается при отказе**, как `guard.py`: внутренняя ошибка хука —
разрешение, а не запрет. Только stdlib: хук запускается системным python.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any, NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
HOOKS_DIR = str(Path(__file__).resolve().parent)
if HOOKS_DIR not in sys.path:
    sys.path.append(HOOKS_DIR)

import hook_io  # noqa: E402 — вход и вывод хука в UTF-8 (H-147)

import harness_config  # noqa: E402 — каталог PRD и перечень ролей (H-154, H-155)
import prd_model  # noqa: E402 — имена файлов PRD (H-154)

ROLE_ENV = "HARNESS_ROLE"
"""Переменная окружения с ролью сессии; ставит диспетчер (`docs/harness3/architecture.md`)."""

PRODUCT, TEAMLEAD, PROGRAMMER = "product", "teamlead", "programmer"
"""Роли, которые правило называет по имени; все три — из `ROLE_NAMES` (тест)."""

ROLE_TITLES: dict[str, str] = {
    "product": "продакт",
    "teamlead": "тимлид",
    "programmer": "программист",
    "tester": "тестировщик",
    "scm": "SCM-инженер",
}
"""Название роли в отказе; ключи сверяет с `ROLE_NAMES` тест (Н16)."""

SUBAGENT_ROLE = PROGRAMMER
"""Роль субагента сессии с ролью: программист — субагент тимлида."""

OWNERS: dict[str, str | None] = {
    prd_model.PRD_FILE: PRODUCT,
    prd_model.ORDER_FILE: PRODUCT,
    prd_model.DESIGN_FILE: TEAMLEAD,
    prd_model.JOURNAL_FILE: None,
}
"""Хозяин файла каталога PRD по имени; `None` — журнал, напрямую никто.
Прочие файлы каталога — `DEFAULT_OWNER`."""

DEFAULT_OWNER = PRODUCT

WRITE_TOOLS = ("Write", "Edit", "NotebookEdit")
"""Инструменты записи файла; тот же перечень у `guard.py`."""

SHELL_TOOLS = ("Bash", "PowerShell")
"""Инструменты оболочки; у обоих команда — в `tool_input.command`."""

PRD_ENV = "HARNESS_PRD"
"""Номер PRD сессии роли (ставит диспетчер); в отказе коммита называет ветку `p/<PRD>`."""

MAIN_BRANCH = "main"
COMMIT_ROLES = (TEAMLEAD, PROGRAMMER)
"""Роли, которым коммит в `main` запрещён: их работа идёт в ветке PRD (F-261, H-183)."""

DELETE_COMMANDS = frozenset({"rm", "rmdir", "unlink", "remove-item", "ri", "del", "erase", "rd"})
"""Команды удаления: POSIX, `Remove-Item` PowerShell и его псевдонимы, `cmd`."""

GIT_DELETE_SUBCOMMANDS = frozenset({"rm", "clean"})

DELETE_HINT_RE = re.compile(
    r"(?<![\w-])(?:rm|rmdir|unlink|remove-item|ri|del|erase|rd|clean)(?![\w-])", re.IGNORECASE
)
"""Быстрый отсев: команда без слова удаления не разбирается вовсе — хук стоит
на каждом вызове оболочки."""

RULE = "H-159, ADR-0059 Р3"


class Verdict(NamedTuple):
    """Решение хука: `deny` — отказ, `ask` — вопрос владельцу; причина — текст."""

    action: str
    reason: str


class PrdPlace(NamedTuple):
    """Путь внутри каталога PRD: части от каталога и путь для человека."""

    parts: tuple[str, ...]
    shown: str


# --- где каталог PRD -----------------------------------------------------------------


def _norm(path: Path) -> str:
    return os.path.normcase(os.path.abspath(path))  # noqa: PTH100 — без обращения к диску


def _tree_of(path: Path) -> Path | None:
    for candidate in (path, *path.parents):
        if (candidate / harness_config.CONFIG_RELATIVE).is_file():
            return candidate
    return None


def _prd_dir(tree: Path) -> str | None:
    try:
        relative = harness_config.load(tree).prd.dir
    except harness_config.ConfigError:
        return None
    return relative or None


def prd_place(path: Path) -> PrdPlace | None:
    """Место пути в каталоге PRD его дерева; путь вне каталога — `None`."""
    absolute = Path(os.path.abspath(path))  # noqa: PTH100 — цель может не существовать
    tree = _tree_of(absolute)
    if tree is None:
        return None
    relative = _prd_dir(tree)
    if relative is None:
        return None
    root = tree.joinpath(*relative.split("/"))
    root_parts = Path(_norm(root)).parts
    target_parts = Path(_norm(absolute)).parts
    if target_parts[: len(root_parts)] != root_parts:
        return None
    inner = absolute.parts[len(root_parts) :]
    shown = "/".join((relative, *inner))
    return PrdPlace(tuple(inner), shown)


# --- кто пишет -----------------------------------------------------------------------


def _is_subagent(payload: dict[str, Any]) -> bool:
    agent_id = payload.get("agent_id")
    return isinstance(agent_id, str) and bool(agent_id)


def _who(role: str | None, session_role: str | None) -> str:
    if role is None:
        return f"интерактивная сессия ({ROLE_ENV} не задан — продакт и владелец)"
    if role not in ROLE_TITLES:
        known = ", ".join(harness_config.ROLE_NAMES)
        return f"роль {role!r} из {ROLE_ENV} неизвестна (известные: {known})"
    if session_role is not None and session_role != role:
        return (
            f"субагент сессии роли {session_role} пишет как роль {role} "
            f"({ROLE_TITLES[role]}: программист — субагент тимлида)"
        )
    return f"роль {role} ({ROLE_TITLES[role]})"


def _whose(owner: str | None) -> str:
    if owner is None:
        return (
            "журнал PRD напрямую не правит никто: запись дописывается только "
            "`python tools/prd.py journal`"
        )
    if owner == PRODUCT:
        return (
            "файл принадлежит продакту (роль product) и владельцу — интерактивной "
            f"сессии без {ROLE_ENV}"
        )
    return f"файл принадлежит тимлиду (роль {owner}); прочим ролям — вопрос в PRD"


def _owner(name: str) -> str | None:
    by_name = {os.path.normcase(key): value for key, value in OWNERS.items()}
    return by_name.get(os.path.normcase(name), DEFAULT_OWNER)


def write_verdict(place: PrdPlace, role: str | None, session_role: str | None) -> Verdict | None:
    """Запись в каталог PRD: `None` — разрешена, иначе отказ с причиной."""
    owner = _owner(place.parts[-1]) if place.parts else DEFAULT_OWNER
    writer = PRODUCT if role is None else role
    if owner is not None and writer == owner:
        return None
    reason = (
        f"{_who(role, session_role)}: правка {place.shown} запрещена ({RULE}) — {_whose(owner)}"
    )
    if role in ROLE_TITLES and role not in (PRODUCT, TEAMLEAD):
        reason += "; программист, тестировщик и SCM-инженер в каталоге PRD не пишут"
    return Verdict("deny", reason)


# --- удаление ------------------------------------------------------------------------


def _local(text: str, base: Path) -> Path:
    import guard  # по требованию: разбор оболочки нужен только командам удаления

    return base / guard._local_path(text.replace("\\", "/"))


def _operands(args: list[str]) -> list[str]:
    return [arg for arg in args if arg and not arg.startswith("-")]


def removal_targets(command: str, cwd: Path) -> list[Path]:
    """Пути, которые команда оболочки удаляет (в позиции команды, `guard.py`)."""
    import guard

    try:
        calls = guard._command_calls(command)
    except guard._UnparsedError:
        # Неразборная команда со словом удаления: каждое слово — возможная цель.
        # Ложный вопрос дешевле молчаливого удаления PRD.
        return [_local(token.strip("\"'"), cwd) for token in _operands(command.split())]
    here = cwd
    targets: list[Path] = []
    for call in calls:
        if call.name in guard.CD_COMMANDS:
            operands = _operands(call.args)
            if operands:
                here = _local(operands[-1], here)
        elif call.name == "git":
            base = here
            for index, arg in enumerate(call.args[:-1]):
                if arg == "-C":
                    base = _local(call.args[index + 1], base)
            subcommand, rest = guard._git_split(call.args)
            if subcommand in GIT_DELETE_SUBCOMMANDS:
                targets += [_local(arg, base) for arg in _operands(rest)]
        elif call.name in DELETE_COMMANDS:
            targets += [_local(arg, here) for arg in _operands(call.args)]
    return targets


def removal_verdict(command: str, cwd: Path, who: str) -> Verdict | None:
    if not DELETE_HINT_RE.search(command):
        return None
    for target in removal_targets(command, cwd):
        place = prd_place(target)
        if place is not None:
            return Verdict(
                "ask",
                f"удаление в каталоге PRD ({place.shown}) — только с подтверждением "
                f"владельца ({RULE}); удаляет {who}",
            )
    return None


# --- коммит в main (H-183) -------------------------------------------------------------


def checked_out_branch(cwd: Path) -> str | None:
    """Ветка, выписанная в дереве `cwd`: по файлу `HEAD` git (и у worktree через
    `gitdir:`), без подпроцесса. `None` — не репозиторий или отсоединённая голова."""
    for base in (cwd, *cwd.parents):
        dot_git = base / ".git"
        if dot_git.is_dir():
            git_dir = dot_git
        elif dot_git.is_file():
            text = dot_git.read_text(encoding="utf-8").strip()
            if not text.startswith("gitdir:"):
                return None
            git_dir = Path(text[len("gitdir:") :].strip())
            if not git_dir.is_absolute():
                git_dir = base / git_dir
        else:
            continue
        try:
            head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
        except OSError:
            return None
        prefix = "ref: refs/heads/"
        return head[len(prefix) :] if head.startswith(prefix) else None
    return None


def is_git_commit(command: str) -> bool:
    """`git commit` в позиции команды (разбор `guard.py`); неразборная команда со
    словами `git … commit` считается коммитом — ложный отказ дешевле коммита в `main`."""
    import guard

    try:
        calls = guard._command_calls(command)
    except guard._UnparsedError:
        return re.search(r"\bgit\b.*\bcommit\b", command) is not None
    return any(call.name == "git" and guard._git_split(call.args)[0] == "commit" for call in calls)


def main_commit_verdict(
    command: str, cwd: Path, role: str | None, prd: str | None
) -> Verdict | None:
    """Отказ коммиту в `main` роли из `COMMIT_ROLES` (F-261): сообщение называет
    ветку PRD — `p/<номер>` из `HARNESS_PRD`, без номера — образец имени."""
    if role not in COMMIT_ROLES or not is_git_commit(command):
        return None
    if checked_out_branch(cwd) != MAIN_BRANCH:
        return None
    branch = f"p/{prd.split(',')[0].strip()}" if prd and prd.strip() else "p/PRD-NNN"
    return Verdict(
        "deny",
        f"коммит в `{MAIN_BRANCH}` запрещён роли «{ROLE_TITLES[role]}»: работа идёт в "
        f"ветке PRD `{branch}`, сюда сливает очередь слияний (F-261, H-183)",
    )


# --- решение по событию --------------------------------------------------------------


def decide(
    payload: dict[str, Any], session_role: str | None, prd: str | None = None
) -> Verdict | None:
    """Решение по событию `PreToolUse` сессии роли `session_role` (`None` — без роли);
    `prd` — номер PRD сессии для отказа коммиту в `main` (H-183)."""
    session_role = (session_role or "").strip() or None
    role = SUBAGENT_ROLE if session_role is not None and _is_subagent(payload) else session_role
    tool = payload.get("tool_name", "")
    args = payload.get("tool_input") or {}
    cwd_value = payload.get("cwd")
    cwd = Path(cwd_value) if isinstance(cwd_value, str) and cwd_value else Path.cwd()
    if tool in WRITE_TOOLS:
        target = args.get("file_path") or args.get("notebook_path") or ""
        if not isinstance(target, str) or not target:
            return None
        place = prd_place(cwd / target)
        return write_verdict(place, role, session_role) if place is not None else None
    if tool in SHELL_TOOLS:
        command = args.get("command", "")
        if isinstance(command, str) and command:
            commit = main_commit_verdict(command, cwd, role, prd)
            return commit or removal_verdict(command, cwd, _who(role, session_role))
    return None


def main() -> int:
    raw = hook_io.read_text()
    if not raw.strip():
        return 0
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        return 0
    verdict = decide(payload, os.environ.get(ROLE_ENV), os.environ.get(PRD_ENV))
    if verdict is None:
        return 0
    if verdict.action == "deny":
        print(verdict.reason, file=sys.stderr)
        return 2
    decision = {
        "hookEventName": "PreToolUse",
        "permissionDecision": "ask",
        "permissionDecisionReason": verdict.reason,
    }
    print(json.dumps({"hookSpecificOutput": decision}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    # Отказ предохранителя — разрешение, а не запрет (как у guard.py).
    try:
        exit_code = main()
    except Exception:  # noqa: BLE001
        exit_code = 0
    raise SystemExit(exit_code)
