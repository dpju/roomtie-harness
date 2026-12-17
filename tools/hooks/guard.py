"""Предохранитель: блокирует операции, запрещённые правилами проекта.

Хук `PreToolUse`. Правила, которые он держит, записаны в `CLAUDE.md` и
`docs/ENGINEERING_RULES.md`; хук нужен потому, что записанное правило
соблюдается ровно до первого раза, когда его забыли, а цена этих конкретных
ошибок несимметрична:

* `git push` и `reset --hard` — необратимая порча общей истории;
* голый `git merge` — слияние в `main` идёт только скриптом
  `.claude/outbox/merge-branch.ps1 -Branch <ветка> -NoPush` после зелёного
  `verify --full` (находка F-032, карточки H-015, H-083, H-136);
  `git merge --abort` — откат, проходит; `git merge [--no-ff] main` в дереве,
  где выписана не `main`, — влив `main` в ветку (шаг 3 скилла `/prd-test`),
  проходит: направление различает выписанная ветка дерева, куда вливают
  (находка F-253, H-178);
* запуск `merge-branch*.ps1` без `-NoPush` — скрипт отправил бы `main`, а
  отправку делает человек (H-083);
* запуск `merge-branch*.ps1` без `-Branch` — скрипт сам выбрал бы вершину
  цепочки `t/*`, а слияние называет проверенную ветку (решение владельца
  3.12.2026, H-083);
* `git add -A` — подхватывает чужие незакоммиченные правки в свой коммит;
* убийство процессов по имени (`Stop-Process -Name`, `taskkill /IM`, `pkill`,
  `killall`) — рабочее дерево делят параллельные сессии, и по имени вместе со
  своим процессом гибнут их хуки, `verify` и исполнители (H-106; у delamain по
  тому же эпизоду свой `kill_guard.py`); свой процесс по номеру проходит;
* форматер по всему дереву (`ruff format src`, `black .`) при живых соседях по
  доске — переписывает недописанные файлы другой сессии (находка F-029,
  карточка H-013); тот же вызов с перечисленными файлами проходит;
* файл заказчика внутри репозитория — из истории он потом не удаляется;
* `tasks.py verify --full`, который для слияния ничего не добавит (H-145, F-231):
  чистое дерево ветки одних документов — скрипт слияния засчитает быстрый
  `verify` уровня «документы», — и вершина, содержимое которой уже проверено
  полным. Признак — `tasks.full_verify_needless` того дерева, где пойдёт
  прогон, не копия в хуке (Н16); сбой git или журнала — не отказ, а строка с
  причиной (`NOTES`). Полный прогон занимает общую очередь pytest на 10–15
  минут: 3.12, 5.12 и 7.12 его гоняли на ветках одних документов.

Запуск скрипта слияния `merge-branch*.ps1` с `-Branch` и `-NoPush` проходит
без вопроса (H-136, решение владельца 6.12.2026, Q-492): агент и автономные
волны сливают сами после зелёного `verify --full` на вершине. До H-136 запуск
выносился на подтверждение (H-083), и каждое слияние ждало человека у консоли,
а в автономной волне вопрос был отказом. Защита после снятия вопроса — сам
скрипт: он останавливается на грязном дереве и откатывает `main` при красном
`verify`. Отказы рядом в той же команде (голый `git merge`, `push`, запуск без
`-NoPush` или без `-Branch`) действуют как прежде.

Плюс одно не-запрещение — действие, которое **выносится на подтверждение**.

Правка в `product/` не блокируется, а спрашивается. Это зона решений
владельца продукта — замысел, определения, открытые вопросы. Агент вправе
предложить правку, но не внести её молча. Дорожная карта `product/roadmap.md`
из вопроса выведена (`AGENT_EDITABLE_IN_PRODUCT_ZONE`, H-083): её агент ведёт
сам, а запись, которая сама есть решение владельца, — его предложение. Вопрос
задаётся и инструментам записи (`Write`/`Edit`), и команде оболочки, у которой
путь в `product/` стоит рядом с признаком записи — `sed -i`, перенаправление,
`mv`/`cp`/`rm`, `Set-Content`, `write_text` в теле heredoc (H-024: правка
`product/roadmap.md` через `python - <<'EOF'` прошла молча, пока правило было
привязано к инструменту, а не к действию; с H-083 сам этот файл вопроса не
требует, а правило держит остальные). Полного разбора оболочки нет:
чтение (`cat`, `grep`, `sed -n`) не спрашивается, а ложный вопрос дешевле
молчаливого пропуска. Дешевле — пока у консоли есть человек: в автономной
сессии (`claude -p`, цикл волн H-033) вопрос равен отказу, поэтому возврат
файла к индексу/HEAD (`git checkout -- …`, `git restore …`) и генерируемые
файлы зоны (`GENERATED_IN_PRODUCT_ZONE`) вопросом не останавливаются (H-035,
F-083), а в теле кода «рядом» значит **в одной инструкции** с признаком записи
либо через имя, которому путь присвоен (H-040: фраза «со строкой в
`product/roadmap.md`» в тройной строке дополнения к ADR остановила heredoc,
писавший только в `docs/`).

**Открывается при отказе.** Любая внутренняя ошибка хука — это разрешение, а не
запрет: сломанный предохранитель не должен останавливать работу. Поэтому весь
разбор обёрнут, и при неожиданном вводе код выхода 0. Доска сессий для правила
о форматере — тоже: нет модуля, нет каталога, битый файл сессии — правило
молчит, остальные правила работают.

Правило проверяется на **всех** путях, которыми команда достигает оболочки:
инструменты `Bash` и `PowerShell` перечислены в `SHELL_TOOLS`, и `matcher` хука
в `.claude/settings.json` сверяется с этим перечнем тестом (F-032: `git push`
прошёл через `PowerShell`, пока хук разбирал только `Bash`). Глобальные опции
git (`git -C ../wt push`, `git -c k=v merge`) под те же правила: обход формой
вызова — тот же класс, что обход другим инструментом.

Запреты git узнают `git` **в позиции команды** сегмента, а не в тексте (F-190,
H-084): слово `git merge` аргументом `printf`, в сообщении коммита или в теле
heredoc — данные, а `checkout -- .claude/…` — список своих файлов, не откат
целиком. Код хоста (`bash -c`, `powershell -Command`), подстановка `$(…)` и
heredoc на вход оболочке разбираются как команды — это тот же запуск. Тут
сторона отказа обратная: команда, которую разбор не осилил, проверяется
прежним правилом по сырому тексту — лучше ложный отказ, чем пропуск `push`.

Только stdlib: хук запускается системным python, без окружения проекта.
Модуль доски `tools/board.py` — тоже stdlib, импортируется по соседству.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shlex
import sys
from pathlib import Path
from typing import Any, NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
HOOKS_DIR = str(Path(__file__).resolve().parent)
if HOOKS_DIR not in sys.path:
    sys.path.append(HOOKS_DIR)

import hook_io  # noqa: E402 — вход и вывод хука в UTF-8 (H-147)

try:
    import board as _board
except Exception:  # noqa: BLE001 — доски нет: правило о форматере молчит, остальные живут
    _board = None  # type: ignore[assignment]

board: Any = _board
"""Модуль доски либо None, когда его не удалось импортировать. `Any` — чтобы
ветка «доски нет» оставалась достижимой и для mypy: у хука она настоящая."""

SHELL_TOOLS = ("Bash", "PowerShell")
"""Инструменты, через которые команда достигает оболочки. У обоих команда лежит в
`tool_input.command`; правила `FORBIDDEN_COMMANDS` применяются к каждому. Новый
инструмент дописывается сюда **и** в `matcher` `.claude/settings.json` — тест
`tests/harness/test_hooks.py` сверяет одно с другим (F-032, H-015)."""

WRITE_TOOLS = ("Write", "Edit", "NotebookEdit")
"""Инструменты записи файла; тот же перечень держит `board_hook.py`, совпадение
закрыто тестом."""

GIT = r"\bgit(?:\s+(?:-[Cc]\s+\S+|--?[\w-]+(?:=\S+)?))*\s+"
"""Начало команды git с любыми глобальными опциями между `git` и подкомандой:
`git -C ../wt push`, `git -c user.name=x merge`, `git --no-pager push`. Опция
сама подкомандой быть не может (начинается с `-`), поэтому `git commit -m push`
под правило не попадает."""

PUSH_DENIED = "push запрещён правилами проекта: отправку делает человек (CLAUDE.md → Git)"
MERGE_DENIED = (
    "merge запрещён правилами проекта: слияние в `main` — только скриптом "
    "`.claude\\outbox\\merge-branch.ps1 -Branch <ветка> -VerifiedTip <вершина> -NoPush` "
    "после зелёного `verify` на вершине, который засчитывает `tasks.py verified`: полный "
    "уровень либо уровень своей стороны — «документы», «харнесс», «продукт» — у ветки "
    "одной стороны (CLAUDE.md → Git, H-083, H-136, H-145, H-206, F-032). Проходит только "
    "влив `git merge [--no-ff] main` в дереве, где выписана не `main` (H-178)"
)
MAIN_BRANCH = "main"
"""Основная ветка — та же, что у `role_guard.MAIN_BRANCH`."""
MERGE_INWARD_OPTIONS = frozenset(
    {"--no-ff", "--ff", "--no-edit", "--edit", "-q", "--quiet", "--log"}
)
"""Опции `git merge main`, с которыми влив проходит; любая другая (`--squash`,
`-s ours`, `--no-commit`) — не та форма слияния, что в скилле `/prd-test`, — отказ."""
MERGE_MESSAGE_OPTIONS = frozenset({"-m", "--message"})
RESET_HARD_DENIED = "reset --hard уничтожает незакоммиченное; откат — git restore или git revert"
REBASE_DENIED = "rebase перезаписывает историю; в этом проекте запрещён"
AMEND_DENIED = "амменд переписывает существующий коммит; сделайте новый"
ADD_ALL_DENIED = "коммитить только свои файлы списком: git add -A подхватит чужие правки"
CHECKOUT_ALL_DENIED = "откат целиком затрагивает чужие правки; перечислите свои файлы"

FORBIDDEN_COMMANDS: tuple[tuple[str, str], ...] = (
    (GIT + r"push\b", PUSH_DENIED),
    # `merge(?![\w-])` — не `merge-base`/`merge-tree`; `--abort` в том же
    # сегменте команды — откат начатого слияния, не слияние.
    (GIT + r"merge(?![\w-])(?![^|;&\n]*--abort\b)", MERGE_DENIED),
    (GIT + r"reset\s+--hard\b", RESET_HARD_DENIED),
    (GIT + r"rebase\b", REBASE_DENIED),
    (GIT + r"commit\b[^|;&]*--amend", AMEND_DENIED),
    (GIT + r"add\s+(-A|--all|\.)(\s|$)", ADD_ALL_DENIED),
    (GIT + r"checkout\s+--\s+\.", CHECKOUT_ALL_DENIED),
)
"""Запреты git по **сырому тексту** команды — запасное правило: им проверяется
команда, которую разбор (`git_violations`, H-084) не осилил. Основное узнавание
— по позиции команды; состав и тексты запретов у обоих общие."""

CLIENT_DATA_SUFFIXES = (".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".glb", ".gltf", ".fbx")
DATA_FREE_DIRS = ("fixtures/",)
"""Каталоги репозитория, куда данные заказчика и поставщика не кладутся.

В `fixtures/` живут только описания, манифесты и эталоны — числа без имён и
адресов. Сами чертежи и фото лежат вне репозитория, см. docs/REPOSITORY_LAYOUT.md.
"""


PRODUCT_ZONE = "product/"
"""Зона решений человека: замысел, глоссарий, открытые вопросы, истории.

Правка здесь не запрещена, но требует подтверждения владельца — см. раздел
«Зоны репозитория» в CLAUDE.md. Исключения — `GENERATED_IN_PRODUCT_ZONE` и
`AGENT_EDITABLE_IN_PRODUCT_ZONE`.
"""

AGENT_EDITABLE_IN_PRODUCT_ZONE = ("product/roadmap.md",)
"""Файлы зоны, которые агент ведёт сам, без вопроса: решение владельца
2 декабря 2026, карточка H-083 — «разрешаю вносить изменения в роадмап без
согласования со мной». Статусы, порядок, состав волн и вех, уточнение
критериев, строки задач — работа агента; запись, которая сама есть решение
владельца (новое направление, отказ от возможности, цена, смена технологии), —
предложение, но это граница правила в CLAUDE.md, а не хука: по тексту правки
её не отличить. Перечень отдельный от `GENERATED_IN_PRODUCT_ZONE`: тот
сверяется с целями генераторов, а этот файл пишет не генератор."""

GENERATED_IN_PRODUCT_ZONE = ("product/ergonomics.md", "product/norms.yaml")
"""Файлы зоны, которые пишет `python tasks.py gen` (`tools/gen_norms.py`), а не
человек: вопрос не нужен. Перечень сверяется с целями генераторов тестом
`tests/harness/test_generators.py` (H-035, F-083): новая цель `tools/gen_*.py`
внутри `product/` без записи здесь — красный `verify`; запись без генератора —
тоже (файл владельца перестали бы спрашивать)."""


# --- запись в product/ из оболочки (H-024) ------------------------------------

PRODUCT_PATH_RE = re.compile(r"(?<![\w.-])(?:[\w.~:-]+/)*product/[^\s\"'`;|&<>()\[\]{},]+")
"""Путь внутри зоны в тексте команды: `product/roadmap.md`, `./product/x.md`,
`C:/repo/product/x.md`. Обратные слэши нормализованы заранее."""

PRODUCT_LITERAL_RE = re.compile(r"[\"']product[\"']\s*/\s*(?:[\"'](?P<name>[^\"']+)[\"'])?")
"""Путь, собранный из литералов: `ROOT / "product" / "roadmap.md"`. Без имени
файла (`"product" / name`) путь неизвестен — считается правкой зоны."""

REDIRECT_RE = re.compile(r"(?<![<>-])>{1,2}\s*[\"']?(?P<target>[^\s\"'`;|&<>]+)")
"""Перенаправление вывода в файл: `> product/x.md`, `>> product/x.md`,
`>product/x.md`. `2>&1` даёт цель `&1`; `->` отсекает просмотр назад."""

# fmt: off
WRITING_COMMANDS = frozenset(
    {
        # POSIX
        "mv", "cp", "rm", "tee", "truncate", "touch", "ln", "rsync", "install", "dd",
        "patch", "mkdir", "rmdir", "unlink", "shred", "sponge",
        # PowerShell: командлеты и их алиасы, в нижнем регистре
        "set-content", "add-content", "out-file", "clear-content", "move-item",
        "copy-item", "remove-item", "rename-item", "new-item",
        "sc", "ac", "clc", "mi", "ci", "ri", "rni", "ni", "del", "erase", "rd",
        "move", "copy", "ren", "rename",
    }
)
# fmt: on
"""Команды, у которых путь в аргументах — цель записи. Перечень неполный
сознательно: полный разбор оболочки не нужен, нужно поймать типичную правку."""

SOURCE_THEN_DESTINATION = frozenset({"cp", "mv", "rsync", "install"})
"""Команды вида `<откуда> <куда>`: копирование *из* `product/` — чтение,
смотрится только последний позиционный аргумент."""

IN_PLACE_EDITORS = frozenset({"sed", "gsed", "perl"})
"""Пишут файл только с флагом `-i`/`--in-place`; `sed -n 1,5p` — чтение."""

GIT_WRITING_SUBCOMMANDS = frozenset({"mv", "rm", "restore", "checkout"})
"""Подкоманды git, меняющие файл в рабочем дереве; `git add`/`commit`/`diff`
содержимое файла не трогают. `checkout -- <пути>` и `restore <пути>` без иного
источника возвращают файл к индексу/HEAD — к тому, что владелец уже
закоммитил, — и правкой зоны не считаются (`_git_restores_from_index`, H-035)."""

GIT_RESTORE_SOURCE_OPTIONS = frozenset({"--source", "-s", "--staged", "-S", "--worktree", "-W"})
"""Опции `git restore`, при которых возврат идёт не «из индекса в рабочее
дерево» или источник назван явно (`--source=<ref>`): это правка, вопрос
остаётся. Значение через `=` и слитное `-s<ref>` — тоже (см.
`_is_restore_source_option`)."""

INTERPRETERS = frozenset({"perl", "ruby", "node", "pwsh", "powershell", "sh", "bash", "zsh"})
"""Команды, аргумент которых — код (`python -c`, `bash -c`): признак записи
ищется по тексту кода, а не по имени команды. `python*` узнаёт `PYTHON_RE`."""

CODE_FLAGS = frozenset({"-c", "-e", "-command"})
"""Флаг, после которого интерпретатор получает код аргументом; без него
(`python tools/x.py product/…`) сегмент — обычная команда с путями."""

GIT_VALUE_OPTIONS = frozenset(
    {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"}
)
"""Глобальные опции git со значением отдельным токеном — значение не подкоманда."""

CODE_WRITE_RE = re.compile(
    r"\.write_text\(|\.write_bytes\(|\.write\(|\.writelines\("
    r"|\bopen\([^)]*[\"'](?:[wax]|r\+)[bt]?\+?[\"']"
    r"|\bshutil\.(?:copy\w*|move)\(|\bos\.(?:rename|replace|remove|unlink)\("
    r"|\.(?:rename|unlink|touch|rmdir|mkdir)\("
    r"|\bwriteFile(?:Sync)?\(|\bWriteAll(?:Text|Lines|Bytes)\("
    r"|\b(?:Set|Add|Clear)-Content\b|\bOut-File\b|\b(?:Move|Copy|Remove|Rename|New)-Item\b",
    re.IGNORECASE,
)
"""Признаки записи в коде — python, node, PowerShell. `str.replace(` сюда не
входит: он встречается в любом коде чтения."""

ASSIGNMENT_RE = re.compile(
    r"^\s*(?:(?:let|const|var)\s+|\$)?(?P<name>[A-Za-z_]\w*)\s*(?::\s*[^=]+?)?\s*=(?!=)"
)
"""Инструкция присваивает имени: `p = …`, `p: Path = …`, `$p = …` (PowerShell),
`const p = …` (node). Сравнение `p == …` и `p += …` не присваивания."""

STATEMENT_SHOWN = 100
"""Сколько знаков инструкции попадает в текст причины `ask`: инструкция целиком
может быть тройной строкой на страницу, а человеку нужно узнать место."""

HERE_STRING_RE = re.compile(r"@([\"'])\r?\n(?P<body>.*?)\r?\n\1@", re.DOTALL)
"""Here-string PowerShell: `@' … '@`, `@" … "@` — тело-код, как heredoc в Bash."""


# --- форматер по всему дереву (F-029, H-013) ----------------------------------

TREE_WIDE_FORMATTERS = ("ruff", "black", "isort")
"""Ровно четыре команды из карточки H-013: `ruff format`, `ruff check --fix`,
`black`, `isort`. Расширение перечня — по находке, не впрок."""

RUFF_FIX_FLAGS = ("--fix", "--fix-only")
READ_ONLY_FLAGS = ("--check", "--diff", "--check-only")
"""С этими флагами форматер ничего не переписывает — гонки нет, команда проходит."""

SOURCE_SUFFIXES = (".py", ".pyi", ".ipynb")
"""Позиционный аргумент с таким суффиксом — явно названный файл. Всё остальное
(`src`, `tests`, `.`, `src/interior/domain/`) — каталог, то есть всё дерево."""

VALUE_OPTIONS = frozenset(
    {"--exclude", "--extend-exclude", "--config", "--skip", "--extend-skip", "--skip-glob"}
)
"""Опции со значением, которое похоже на файл, но списком файлов не является:
`--exclude foo.py src` форматирует каталог `src`."""

SEGMENT_SPLIT_RE = re.compile(r"&&|\|\||[;|\n]")
SHELL_SUBSTITUTION_RE = re.compile(r"[$`]")

HEREDOC_START_RE = re.compile(
    r"(?<!<)<<-?\s*\\?(?P<quote>['\"]?)(?P<word>[A-Za-z_][\w-]*)(?P=quote)"
)
"""Открытие heredoc: `<<EOF`, `<<'EOF'`, `<<"EOF"`, `<<-EOF`, `<<\\EOF`.
`(?<!<)` отсекает here-string `<<<`, у которого тела нет."""

ENV_ASSIGNMENT_RE = re.compile(r"^[A-Za-z_]\w*=")
"""Присваивание перед командой: в `FORCE_COLOR=1 black .` команда — всё ещё black."""

PYTHON_RE = re.compile(r"^(?:python|py)[\d.]*$")

RUN_WRAPPERS = ("uv", "poetry")
"""Обёртки вида `<обёртка> run <команда>`: `uv run black .`, `poetry run isort .`."""

BARE_WRAPPERS = ("uvx",)
"""Обёртки, после которых команда идёт сразу: `uvx black .`."""


def deny(reason: str) -> None:
    print(reason, file=sys.stderr)
    raise SystemExit(2)


def ask(reason: str) -> None:
    """Вынести действие на подтверждение вместо запрета."""
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "ask",
                    "permissionDecisionReason": "\n".join([reason, *NOTES]),
                }
            },
            ensure_ascii=False,
        )
    )
    raise SystemExit(0)


def check_bash(
    command: str, session_id: str | None = None, desk: Any = None, cwd: Path | None = None
) -> None:
    """Правила команды оболочки: сначала все отказы, потом вопросы.

    `ask` завершает хук, поэтому правило-вопрос, вставшее раньше отказа,
    пропустило бы запрещённое в той же команде (`<скрипт слияния>; git push`).
    Отказ на `verify` переднего плана зовёт `main()` до этой функции. `cwd` —
    дерево команды из события хука (направление слияния, H-178)."""
    check_forbidden_git(command, cwd)
    check_kill_by_name(command)
    check_verify_under_timeout(command)
    check_tree_wide_format(command, session_id, desk)
    calls = merge_script_calls(command)
    check_merge_script_push(calls)
    check_merge_script_branch(calls)
    # Вопросы — после всех отказов. Скрипт слияния с -Branch и -NoPush вопроса
    # не задаёт (H-136, Q-492).
    check_shell_product_write(command)


# --- запреты git по позиции команды (F-190, H-084) -----------------------------

WHOLE_TREE_PATHS = frozenset({".", "./", "*", ":/"})
"""Путь, означающий всё дерево: `checkout -- .`, `add ./`. Путь, лишь
начинающийся с точки (`.claude/…`, `./src/x.py`), — свой файл (F-190)."""

ADD_ALL_OPTIONS = frozenset({"-A", "--all"})

SHELL_HOSTS = frozenset({"bash", "sh", "zsh", "dash", "ksh", "powershell", "pwsh", "cmd"})
"""Оболочки: их код в аргументе (`bash -c "…"`, `powershell -Command "…"`,
`cmd /c …`) или на входе heredoc (`bash <<'EOF'`, `cat <<'EOF' | sh`) — команды,
тот же запуск другой формой. Код других интерпретаторов (`python -c`) — не
оболочка и командой не разбирается."""

EVAL_COMMANDS = frozenset({"eval", "iex", "invoke-expression"})
"""Команды, исполняющие свои аргументы как код оболочки."""

# fmt: off
COMMAND_RUNNERS = frozenset(
    {
        "sudo", "doas", "env", "command", "builtin", "exec", "nohup", "nice", "ionice",
        "time", "timeout", "gtimeout", "xargs", "watch", "stdbuf", "chronic",
    }
)
# fmt: on
"""Команды, запускающие другую команду из своих аргументов. Их опции у всех
разные, поэтому за таким именем запуск — первый токен, который сам узнаваемая
команда (`git`, оболочка, `eval`): `sudo -u build git push`, `timeout 60 git
push`. `sudo echo git push` даст ложный отказ — дешевле пропуска."""

SHELL_KEYWORDS = frozenset({"if", "then", "else", "elif", "do", "while", "until", "!"})
"""Слова перед командой в одном сегменте: `if git push; then …`."""

ASSIGNMENT_OPERATORS = frozenset({"=", "+=", "-=", "*=", "/="})
"""Присваивание PowerShell перед командой: `$r = git push`."""

BY_NAME_KILLERS = frozenset({"pkill", "killall", "killall5"})
"""Команды, которые выбирают процесс по имени или образцу и другой формы не
имеют: разрешать нечего (H-106)."""

STOP_PROCESS_COMMANDS = frozenset({"stop-process", "spps", "kill"})
"""`Stop-Process` и его псевдонимы PowerShell (`kill`, `spps`); `kill` в POSIX —
builtin с тем же разбором: номер можно, имя нельзя."""

TASKKILL = "taskkill"

PROCESS_NAME_LOOKUPS = frozenset({"pgrep", "pidof"})
"""Поиск процесса по имени: что бы он ни отдал дальше — это чужие номера."""

GET_PROCESS_COMMANDS = frozenset({"get-process", "gps"})
"""PowerShell: ищет и по имени (`Get-Process python`), и по номеру
(`-Id 1234`) — отличает их `_kills_by_pid`."""

KILL_COMMANDS = BY_NAME_KILLERS | STOP_PROCESS_COMMANDS | {TASKKILL}

INSPECTED_COMMANDS = (
    frozenset({"git"})
    | SHELL_HOSTS
    | EVAL_COMMANDS
    | KILL_COMMANDS
    | PROCESS_NAME_LOOKUPS
    | GET_PROCESS_COMMANDS
)
"""Команды, которые разбирают правила: за запускающей командой (`sudo`,
`timeout`, `xargs`) ищется первая из них — `xargs kill`, `sudo pkill` (H-106)."""

SHELL_ESCAPABLE = frozenset("\"'\\$`;&|()<>{}# \t")
"""Знаки, которые `\\` экранирует вне кавычек. Прочие `\\` — разделитель пути
Windows (`C:\\Users\\x`, `.\\script.ps1`) и остаются как есть."""

DOUBLE_QUOTE_ESCAPABLE = frozenset('"\\$`')

SUBSTITUTION = "$()"
"""Слово-заместитель подстановки `$(…)`/`` `…` ``: её команды разобраны отдельно."""

NESTING_LIMIT = 8
"""Глубина кода в коде (`bash -c "sh -c '…'"`); глубже — разбора нет."""


class _UnparsedError(ValueError):
    """Команда не разбирается: запреты проверяются по сырому тексту."""


def _lex_shell(text: str, start: int, closer: str | None, out: list[list[str]]) -> int:
    """Токены сегментов команды от `start` до `closer` — в `out`; индекс за ним.

    Лексер общий для Bash и PowerShell и сознательно грубый: ему нужны только
    границы сегментов и слова, а не смысл. Сегмент кончается на `;`, `&`, `|`,
    перевод строки и на скобках: `(…)`, `{…}` (группа, блок PowerShell) и
    подстановки `$(…)`, `` `…` `` — тоже в двойных кавычках — разбираются как
    отдельные сегменты, а в слове остаётся заместитель. Кавычки снимаются,
    `${…}` — слово. Комментарий `#` в начале слова — до конца строки.
    Незакрытая кавычка или скобка, лишняя `)` — `_UnparsedError`.
    """
    tokens: list[str] = []
    word: list[str] = []
    in_word = False
    index = start

    def end_word() -> None:
        nonlocal in_word
        if in_word:
            tokens.append("".join(word))
            word.clear()
            in_word = False

    def end_segment() -> None:
        end_word()
        if tokens:
            out.append(list(tokens))
            tokens.clear()

    while index < len(text):
        char = text[index]
        if closer is not None and char == closer:
            end_segment()
            return index + 1
        if char in " \t\r":
            end_word()
            index += 1
        elif char in "\n;&|":
            end_segment()
            index += 1
        elif char == "#" and not in_word:
            newline = text.find("\n", index)
            index = len(text) if newline < 0 else newline
        elif char == "\\" and text.startswith("\n", index + 1):
            index += 2  # продолжение строки
        elif char == "\\" and index + 1 < len(text) and text[index + 1] in SHELL_ESCAPABLE:
            word.append(text[index + 1])
            in_word = True
            index += 2
        elif char == "'":
            closing = text.find("'", index + 1)
            if closing < 0:
                raise _UnparsedError("незакрытая одинарная кавычка")
            word.append(text[index + 1 : closing])
            in_word = True
            index = closing + 1
        elif char == '"':
            index = _lex_double_quoted(text, index + 1, word, out)
            in_word = True
        elif char == "`":
            index = _lex_shell(text, index + 1, "`", out)
            word.append(SUBSTITUTION)
            in_word = True
        elif text.startswith("$(", index):
            index = _lex_shell(text, index + 2, ")", out)
            word.append(SUBSTITUTION)
            in_word = True
        elif text.startswith("${", index):
            closing = text.find("}", index)
            if closing < 0:
                raise _UnparsedError("незакрытая ${")
            word.append(text[index : closing + 1])
            in_word = True
            index = closing + 1
        elif char == "(" or (char == "{" and not in_word):
            end_segment()
            index = _lex_shell(text, index + 1, ")" if char == "(" else "}", out)
        elif char == ")":
            raise _UnparsedError("лишняя )")
        else:
            word.append(char)
            in_word = True
            index += 1
    if closer is not None:
        raise _UnparsedError(f"незакрытая {closer}")
    end_segment()
    return index


def _lex_double_quoted(text: str, start: int, word: list[str], out: list[list[str]]) -> int:
    """Тело двойных кавычек: текст в слово, подстановки — в сегменты `out`."""
    index = start
    while index < len(text):
        char = text[index]
        if char == '"':
            return index + 1
        if char == "\\" and index + 1 < len(text) and text[index + 1] in DOUBLE_QUOTE_ESCAPABLE:
            word.append(text[index + 1])
            index += 2
        elif text.startswith("$(", index):
            index = _lex_shell(text, index + 2, ")", out)
            word.append(SUBSTITUTION)
        elif char == "`":
            index = _lex_shell(text, index + 1, "`", out)
            word.append(SUBSTITUTION)
        else:
            word.append(char)
            index += 1
    raise _UnparsedError("незакрытая двойная кавычка")


def _shell_segments(code: str) -> list[list[str]]:
    segments: list[list[str]] = []
    _lex_shell(code, 0, None, segments)
    return segments


def _command_name(token: str) -> str:
    return _tool_name(token.replace("\\", "/"))


def _command_index(tokens: list[str]) -> int | None:
    """Индекс команды сегмента за префиксами, либо None — команды нет.

    Префиксы: присваивания окружения (`FOO=1`), присваивание PowerShell
    (`$r =`), ключевые слова (`if`, `do`), обёртки `uv run`/`poetry run`.
    За запускающей командой (`sudo`, `env`, `timeout 60`, `xargs`) — первый
    узнаваемый токен (`COMMAND_RUNNERS`)."""
    index = 0
    while index < len(tokens):
        token = tokens[index]
        following = tokens[index + 1] if index + 1 < len(tokens) else ""
        if ENV_ASSIGNMENT_RE.match(token) or _command_name(token) in SHELL_KEYWORDS:
            index += 1
        elif token.startswith("$") and following in ASSIGNMENT_OPERATORS:
            index += 2
        elif token.startswith("$") and token.endswith("=") and len(token) > 2:
            index += 1
        else:
            break
    if index >= len(tokens):
        return None
    name = _command_name(tokens[index])
    following = tokens[index + 1] if index + 1 < len(tokens) else ""
    if name in COMMAND_RUNNERS or (name in RUN_WRAPPERS and following == "run"):
        for position in range(index + 1, len(tokens)):
            if _command_name(tokens[position]) in INSPECTED_COMMANDS:
                return position
        return None
    return index


def _is_code_flag(host: str, flag: str) -> bool:
    lowered = flag.lower()
    if lowered in ("-c", "/c", "/k"):
        return True
    if host in POWERSHELL_HOSTS:
        # `-Command` и его сокращения до `-com`: PowerShell их принимает.
        return len(lowered) >= 4 and "-command".startswith(lowered)
    # `bash -lc`, `sh -ec`: `c` в связке коротких флагов.
    return (
        host != "cmd"
        and lowered.startswith("-")
        and not lowered.startswith("--")
        and ("c" in lowered[1:])
    )


def _host_code(name: str, args: list[str]) -> str | None:
    """Код оболочки из аргументов хоста или `eval`, либо None."""
    if name in EVAL_COMMANDS:
        if args and args[0].lower() == "-command":
            args = args[1:]
        return " ".join(args)
    for position, arg in enumerate(args):
        if _is_code_flag(name, arg):
            return " ".join(args[position + 1 :])
    return None


def _feeds_shell(opener: str) -> bool:
    """Строка, открывшая heredoc, отдаёт его тело оболочке: `bash <<'EOF'`,
    `cat <<'EOF' | sh`. Хост с кодом аргументом (`bash -c …`) тело не
    исполняет; неразборная строка — не оболочка (тело остаётся данными)."""
    try:
        segments = _shell_segments(opener)
    except _UnparsedError:
        return False
    for tokens in segments:
        index = _command_index(tokens)
        if index is None or _command_name(tokens[index]) not in SHELL_HOSTS:
            continue
        name = _command_name(tokens[index])
        if _host_code(name, tokens[index + 1 :]) is None:
            return True
    return False


def _git_tree(args: list[str], cwd: Path | None) -> Path:
    """Дерево, в котором работает вызов `git`: `cwd` хука и `-C <путь>` по порядку."""
    tree = cwd or Path.cwd()
    for index, arg in enumerate(args[:-1]):
        if arg == "-C":
            tree = tree / args[index + 1]
    return tree


def _merges_main_inward(rest: list[str], tree: Path) -> bool:
    """Влив `main` в ветку: `git merge [опции] main` в дереве, где выписана не
    `main` (H-178, F-253). Ветка — по файлу `HEAD` дерева, без подпроцесса
    (`role_guard.checked_out_branch`, H-183); отсоединённая голова или не
    репозиторий — направление не различить, отказ как прежде."""
    skip_value = False
    targets: list[str] = []
    for arg in rest:
        if skip_value:
            skip_value = False
            continue
        if arg in MERGE_MESSAGE_OPTIONS:
            skip_value = True
            continue
        if arg.startswith("-"):
            if arg not in MERGE_INWARD_OPTIONS:
                return False
            continue
        targets.append(arg)
    if targets != [MAIN_BRANCH]:
        return False
    # Модуль роли тянет настройки и модель PRD — только на этой редкой команде.
    from role_guard import checked_out_branch

    branch = checked_out_branch(tree)
    return branch is not None and branch != MAIN_BRANCH


def _git_violation(args: list[str], cwd: Path | None = None) -> str | None:
    """Запрет, который нарушает вызов `git` с этими аргументами, либо None;
    `cwd` — дерево вызова (направление слияния, H-178)."""
    subcommand, rest = _git_split(args)
    paths = [arg.replace("\\", "/") for arg in rest]
    if subcommand == "push":
        return PUSH_DENIED
    if (
        subcommand == "merge"
        and "--abort" not in rest
        and not _merges_main_inward(rest, _git_tree(args, cwd))
    ):
        return MERGE_DENIED
    if subcommand == "reset" and "--hard" in rest:
        return RESET_HARD_DENIED
    if subcommand == "rebase":
        return REBASE_DENIED
    if subcommand == "commit" and "--amend" in rest:
        return AMEND_DENIED
    if subcommand == "add" and any(
        arg in ADD_ALL_OPTIONS or path in WHOLE_TREE_PATHS
        for arg, path in zip(rest, paths, strict=True)
    ):
        return ADD_ALL_DENIED
    if subcommand == "checkout" and "--" in rest:
        after = paths[rest.index("--") + 1 :]
        if any(path in WHOLE_TREE_PATHS for path in after):
            return CHECKOUT_ALL_DENIED
    return None


class _Call(NamedTuple):
    """Команда в позиции команды сегмента: имя (нижний регистр, без пути и
    `.exe`) и её аргументы."""

    name: str
    args: list[str]


def _command_calls(command: str, depth: int = 0) -> list[_Call]:
    """Команды, которые команда оболочки **запускает** (H-084, H-106).

    Команда узнаётся **в позиции команды** сегмента — после отсечения тел
    heredoc и here-string (`_heredocs`, `HERE_STRING_RE`) — за префиксами и
    обёртками (`FOO=1`, `sudo`, `timeout 60`, `xargs`, `$r =`). Слово
    `git merge` или `pkill` аргументом `echo`/`printf`, в сообщении коммита, в
    теле heredoc — данные, не запуск (F-190). Код хоста (`bash -c`,
    `powershell -Command`, `eval`), подстановка `$(…)` и heredoc на вход
    оболочке разбираются как команды — это тот же запуск другой формой.
    Неразборная команда — `_UnparsedError`.
    """
    if depth > NESTING_LIMIT:
        raise _UnparsedError("слишком глубокая вложенность кода")
    stripped, heredocs = _heredocs(command)
    stripped = HERE_STRING_RE.sub("''", stripped)
    calls: list[_Call] = []
    for heredoc in heredocs:
        if _feeds_shell(heredoc.opener):
            calls.extend(_command_calls(heredoc.body, depth + 1))
    for tokens in _shell_segments(stripped):
        index = _command_index(tokens)
        if index is None:
            continue
        name = _command_name(tokens[index])
        args = tokens[index + 1 :]
        calls.append(_Call(name, args))
        if name in SHELL_HOSTS or name in EVAL_COMMANDS:
            code = _host_code(name, args)
            if code:
                calls.extend(_command_calls(code, depth + 1))
    return calls


def git_violations(command: str, depth: int = 0, cwd: Path | None = None) -> list[str]:
    """Запреты, которые нарушают вызовы `git` в команде (H-084).

    `git` берётся из `_command_calls` — только в позиции команды, с
    глобальными опциями (`git -C ../wt push`, F-032). `cwd` — дерево команды:
    по нему различается направление слияния (H-178).
    """
    found: list[str] = []
    for call in _command_calls(command, depth):
        if call.name != "git":
            continue
        violation = _git_violation(call.args, cwd)
        if violation:
            found.append(violation)
    return found


def _raw_git_violations(command: str) -> list[str]:
    """Прежнее правило по сырому тексту — для команды, которую разбор не осилил."""
    return [reason for pattern, reason in FORBIDDEN_COMMANDS if re.search(pattern, command)]


def check_forbidden_git(command: str, cwd: Path | None = None) -> None:
    """Отказ на запрещённую операцию git (`FORBIDDEN_COMMANDS`).

    Открывается при отказе разбора, как весь хук, но в сторону запрета: ошибка
    разбора — прежнее правило по сырому тексту (там `git merge main` — отказ:
    направление без разбора не различить). Ложный отказ стоит повтора
    команды, пропущенный `push` — общей истории (F-190, H-084)."""
    try:
        found = git_violations(command, cwd=cwd)
    except Exception:  # noqa: BLE001 — неразборное: правило по сырому тексту
        found = _raw_git_violations(command)
    if found:
        deny(f"Заблокировано: {found[0]}")


# --- убийство процессов по имени (H-106) ---------------------------------------

TASKKILL_BY_NAME_OPTIONS = frozenset({"/im", "/fi", "-im", "-fi"})
"""`taskkill /IM <имя>` — образ, `/FI "IMAGENAME eq …"` — фильтр по имени.
`/PID <номер>` — свой процесс, он проходит."""

KILL_SIGNAL_OPTIONS = frozenset({"-s", "-n", "--signal", "--kill-after"})
"""Опции сигнала POSIX `kill`: их значение — сигнал, а не процесс."""

KILL_BY_NAME_DENIED = (
    "убийство процессов по имени запрещено (`Stop-Process -Name`, `taskkill /IM`, "
    "`pkill`, `killall`): рабочее дерево делят параллельные сессии (доска "
    "`.claude/board/`), и по имени вместе со своим процессом гибнут их хуки, `verify` "
    "и исполнители. Убивайте только свой процесс и только по номеру — номер берётся "
    "из вывода своей же команды: `Stop-Process -Id <номер>`, `taskkill /PID <номер>`, "
    "`kill <номер>` (H-106)"
)

RAW_KILL_COMMANDS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:pkill|killall5?)\b", re.IGNORECASE), KILL_BY_NAME_DENIED),
    (re.compile(r"\btaskkill\b[^|;&\n]*\s/(?:im|fi)\b", re.IGNORECASE), KILL_BY_NAME_DENIED),
    (
        re.compile(r"\b(?:stop-process|spps)\b(?![^|;&\n]*-i\w*[\s:]*\d)", re.IGNORECASE),
        KILL_BY_NAME_DENIED,
    ),
    (re.compile(r"\bkill\s+(?:-\w+\s+)*(?![-\d])", re.IGNORECASE), KILL_BY_NAME_DENIED),
)
"""Запреты по **сырому тексту** — запасное правило для команды, которую разбор
не осилил. Ложный отказ стоит повтора команды, пропущенный `pkill` — соседних
сессий, поэтому сторона та же, что у запретов git."""


def _abbreviates(parameter: str, token: str) -> bool:
    """Токен — параметр PowerShell или его сокращение: `-Name`, `-Na`, `-N`.

    Регистр параметров PowerShell не различает, значение бывает через `:`
    (`-Name:python`). Длинные опции POSIX (`--signal`) сокращением параметра не
    считаются.
    """
    lowered = token.split(":", 1)[0].lower()
    return len(lowered) >= 2 and not lowered.startswith("--") and parameter.startswith(lowered)


def _kills_by_pid(args: list[str]) -> bool:
    """Выбор процесса у `Stop-Process`/`kill`/`Get-Process` — номер, а не имя.

    Номер — это `-Id <значение>` (PowerShell) либо позиционные аргументы, все до
    одного числовые (`kill 1234`, `kill -9 1234`, `kill -s TERM 1234`). Имя
    (`-Name python`, `Stop-Process python`), подстановка (`kill $(pgrep python)`)
    и пустой список (конвейер `Get-Process python | Stop-Process`, `xargs kill`)
    номером не являются: по ним хук не знает, чей это процесс, а значит это не
    «свой по номеру». `-n 9` у POSIX `kill` — сигнал, а не сокращение `-Name`:
    числовое значение отличает их друг от друга.
    """
    positional: list[str] = []
    by_id = False
    index = 0
    while index < len(args):
        token = args[index]
        if not token.startswith("-"):
            positional.append(token)
            index += 1
            continue
        attached = token.split(":", 1)[1] if ":" in token else ""
        value = attached or (args[index + 1] if index + 1 < len(args) else "")
        width = 1 if attached else 2
        if _abbreviates("-name", token) or _abbreviates("-processname", token):
            if not value.isdigit():
                return False
            index += width
        elif _abbreviates("-id", token):
            by_id = True
            index += width
        elif token.lower() in KILL_SIGNAL_OPTIONS:
            index += width
        else:
            index += 1
    return by_id or (bool(positional) and all(token.isdigit() for token in positional))


def _kill_violation(call: _Call) -> str | None:
    """Запрет, который нарушает этот вызов, либо None."""
    if call.name in BY_NAME_KILLERS:
        return KILL_BY_NAME_DENIED
    if call.name == TASKKILL and any(
        arg.split(":", 1)[0].lower() in TASKKILL_BY_NAME_OPTIONS for arg in call.args
    ):
        return KILL_BY_NAME_DENIED
    if call.name in STOP_PROCESS_COMMANDS and not _kills_by_pid(call.args):
        return KILL_BY_NAME_DENIED
    return None


def _names_processes(call: _Call) -> bool:
    """Вызов ищет процессы по имени: `pgrep`, `pidof`, `Get-Process python`."""
    if call.name in PROCESS_NAME_LOOKUPS:
        return True
    return call.name in GET_PROCESS_COMMANDS and not _kills_by_pid(call.args)


def kill_violations(command: str, depth: int = 0) -> list[str]:
    """Запреты, которые нарушает убийство процессов в команде (H-106).

    Команда узнаётся в позиции команды (`_command_calls`): `pkill` в сообщении
    коммита, аргументом `grep` или в теле heredoc — данные. Две стороны правила:
    сам вызов выбирает процесс не по номеру (`_kill_violation`) — или номер
    получен поиском по имени в той же команде (`kill $(pgrep …)`,
    `Stop-Process -Id (Get-Process python).Id`), что то же самое убийство по
    имени, только в два шага.
    """
    calls = _command_calls(command, depth)
    found = [violation for call in calls if (violation := _kill_violation(call))]
    if found:
        return found
    kills = any(call.name in KILL_COMMANDS for call in calls)
    if kills and any(_names_processes(call) for call in calls):
        return [KILL_BY_NAME_DENIED]
    return []


def check_kill_by_name(command: str) -> None:
    """Отказ на убийство процессов по имени.

    Эпизод: в одном дереве живут параллельные сессии, и `Stop-Process -Name
    python` из одной гасит хуки, `verify` и исполнителей соседних; у delamain по
    той же причине свой `kill_guard.py` (14 октября 2026: `pkill` с образцом
    убил четыре фоновых агента). Обходного маркера нет сознательно — это
    ослабление предохранителя, и его вводит владелец, а не агент.
    """
    try:
        found = kill_violations(command)
    except Exception:  # noqa: BLE001 — неразборное: правило по сырому тексту
        found = [reason for pattern, reason in RAW_KILL_COMMANDS if pattern.search(command)]
    if found:
        deny(f"Заблокировано: {found[0]}")


# --- слияние в main скриптом: -Branch и -NoPush обязательны (H-083, H-136) ----

MERGE_SCRIPT_RE = re.compile(r"merge-branch(?:\.[\w-]+)*\.ps1")
"""Имя скрипта слияния и его вариантов рядом: `merge-branch.ps1`,
`merge-branch.wave-1.ps1`, `merge-branch.H-073.ps1`. Разовые скрипты слияния
прошлых сессий (`merge-harness-….ps1`) под правило не входят: путь слияния
теперь один (CLAUDE.md → Git)."""

POWERSHELL_HOSTS = frozenset({"powershell", "pwsh"})
"""Запуск скрипта через хост: `powershell -File <скрипт>`, `pwsh -Command "& …"`."""

NO_PUSH_SWITCHES = frozenset({"-nopush", "-nopush:$true"})
"""`-NoPush` в любом регистре (параметры PowerShell регистр не различают) и
`-NoPush:$true`. Сокращение (`-NoP`) и `-NoPush:$false` не узнаются — для
правила об отправке это отказ, а не догадка."""


class MergeScriptCall(NamedTuple):
    """Запуск скрипта слияния: ветка из `-Branch` (None — не названа) и `-NoPush`."""

    branch: str | None
    no_push: bool


def _merge_script_args(tokens: list[str]) -> list[str] | None:
    """Аргументы скрипта слияния, если сегмент его запускает, иначе None.

    Запуск — скрипт в позиции команды (`.\\…\\merge-branch.ps1`, `& '…ps1'`) или
    аргументом хоста `powershell`/`pwsh` (`-File <скрипт>`). Скрипт в аргументах
    чужой команды (`cat`, `grep`, `Get-Content`, `echo`, `git commit -m`) —
    упоминание, а не запуск."""
    index = 0
    while index < len(tokens) and (tokens[index] == "&" or ENV_ASSIGNMENT_RE.match(tokens[index])):
        index += 1
    if index >= len(tokens):
        return None
    if MERGE_SCRIPT_RE.fullmatch(_tool_name(tokens[index])):
        return tokens[index + 1 :]
    if _tool_name(tokens[index]) not in POWERSHELL_HOSTS:
        return None
    for position, token in enumerate(tokens[index + 1 :], start=index + 1):
        if MERGE_SCRIPT_RE.fullmatch(_tool_name(token)):
            return tokens[position + 1 :]
    return None


def _merge_script_call(args: list[str]) -> MergeScriptCall:
    branch: str | None = None
    no_push = False
    for position, arg in enumerate(args):
        lowered = arg.lower()
        if lowered in NO_PUSH_SWITCHES:
            no_push = True
        elif lowered == "-branch" and position + 1 < len(args):
            branch = args[position + 1]
        elif lowered.startswith("-branch:"):
            branch = arg.split(":", 1)[1]
    return MergeScriptCall(branch or None, no_push)


def merge_script_calls(command: str) -> list[MergeScriptCall]:
    """Запуски скрипта слияния в команде, по сегментам; тела heredoc — данные.

    Код в аргументе хоста (`powershell -Command "& .\\…\\merge-branch.ps1 …"`)
    разбирается как команда — это тот же запуск другой формой."""
    found: list[MergeScriptCall] = []
    for segment in SEGMENT_SPLIT_RE.split(_strip_heredocs(command)):
        tokens = _tokens(segment)
        args = _merge_script_args(tokens)
        if args is not None:
            found.append(_merge_script_call(args))
            continue
        if tokens and _tool_name(tokens[0]) in POWERSHELL_HOSTS:
            for token in tokens[1:]:
                if " " in token and MERGE_SCRIPT_RE.search(token):
                    found.extend(merge_script_calls(token))
    return found


MERGE_SCRIPT_PUSH = (
    "Заблокировано: скрипт слияния без -NoPush — после слияния он отправляет `main` в "
    "origin, а отправку делает человек (CLAUDE.md → Git). Добавьте -NoPush (H-083)"
)


def check_merge_script_push(calls: list[MergeScriptCall]) -> None:
    """Отказ: запуск скрипта слияния без `-NoPush` — это и слияние, и отправка."""
    if any(not call.no_push for call in calls):
        deny(MERGE_SCRIPT_PUSH)


MERGE_SCRIPT_UNNAMED = (
    "Заблокировано: скрипт слияния без -Branch — он сам выберет вершину цепочки "
    "несли́тых `t/*`, а слияние называет ветку, проверенную `verify --full` "
    "(CLAUDE.md → Git). Добавьте -Branch <ветка> (H-083, решение владельца 3.12.2026)"
)


def check_merge_script_branch(calls: list[MergeScriptCall]) -> None:
    """Отказ: запуск скрипта слияния без `-Branch`.

    Без ветки скрипт выбирает её сам, и сливается не та вершина, на которой
    прошёл `verify --full` (решение владельца 3.12.2026; после H-136 отказ
    остаётся — вопроса, который назвал бы ветку человеку, больше нет)."""
    if any(call.branch is None for call in calls):
        deny(MERGE_SCRIPT_UNNAMED)


# --- verify в фоне и без внешнего timeout (H-067) ------------------------------

RUNNER_FILE = "tasks.py"
RUNNER_QUEUED_COMMANDS = frozenset({"verify", "test"})
"""Команды раннера, чей шаг pytest встаёт в очередь машины (H-050)."""
TIMEOUT_WRAPPERS = frozenset({"timeout", "gtimeout"})
TIMEOUT_VALUE_OPTIONS = frozenset({"-k", "-s", "--kill-after", "--signal"})
PYTHON_VALUE_OPTIONS = frozenset({"-X", "-W"})
"""Опции интерпретатора со значением следующим токеном (`python -X utf8 tasks.py`)."""

QUEUE_LIMITS = (
    "ожидание в очереди pytest машины (H-050) засчитывается во внешний предел, и тот "
    "снимает verify посреди очереди — перезапуск встаёт в её конец (H-067). Внутренние "
    "пределы tasks.py уже стоят: 30 мин на прогон, 60 мин на очередь"
)
VERIFY_UNDER_TIMEOUT = (
    "Заблокировано: `tasks.py verify|test` под внешним `timeout`: "
    + QUEUE_LIMITS
    + ". Запустите без timeout, в фоне (run_in_background: true)"
)
VERIFY_IN_FOREGROUND = (
    "Заблокировано: `tasks.py verify` на переднем плане — предел инструмента (10 мин) "
    "тоже внешний: "
    + QUEUE_LIMITS
    + ". Запустите тот же вызов с run_in_background: true и без timeout — уведомление о "
    "завершении придёт само"
)


def _runner_call(tokens: list[str]) -> tuple[str | None, bool]:
    """Команда `tasks.py` в позиции команды сегмента и признак внешнего `timeout`.

    Позиция — как у `_command_position`, плюс обёртка `timeout`/`gtimeout` со
    своими опциями и сроком, оператор вызова PowerShell `&` и интерпретатор
    (`python`, `py -3`, `.venv/Scripts/python.exe` — любое написание пути) с
    опциями. `tasks.py verify` в тексте коммита или аргументом `echo` — не
    вызов; `python -m …`/`python -c …` — не запуск файла."""
    index, timed = 0, False
    while index < len(tokens):
        token = tokens[index]
        name = _tool_name(token)
        following = tokens[index + 1] if index + 1 < len(tokens) else ""
        if token == "&" or ENV_ASSIGNMENT_RE.match(token) or name in BARE_WRAPPERS:
            index += 1
        elif name == "sudo":
            index += 1
            while index < len(tokens) and tokens[index].startswith("-"):
                index += 1
        elif name in TIMEOUT_WRAPPERS:
            timed = True
            index += 1
            while index < len(tokens) and tokens[index].startswith("-"):
                index += 2 if tokens[index] in TIMEOUT_VALUE_OPTIONS else 1
            index += 1  # срок
        elif name in RUN_WRAPPERS and following == "run":
            index += 2
        elif PYTHON_RE.match(name):
            index += 1
            while index < len(tokens) and tokens[index].startswith("-"):
                if tokens[index] in ("-m", "-c"):
                    return None, timed
                index += 2 if tokens[index] in PYTHON_VALUE_OPTIONS else 1
            break
        else:
            break
    rest = tokens[index:]
    if len(rest) >= 2 and _tool_name(rest[0]) == RUNNER_FILE and rest[1] in RUNNER_QUEUED_COMMANDS:
        return rest[1], timed
    return None, timed


def _runner_calls(command: str) -> list[tuple[str, bool]]:
    found: list[tuple[str, bool]] = []
    for segment in SEGMENT_SPLIT_RE.split(_strip_heredocs(command)):
        name, timed = _runner_call(_tokens(segment))
        if name:
            found.append((name, timed))
    return found


def check_verify_under_timeout(command: str) -> None:
    """Отказ на `tasks.py verify|test` под внешним `timeout` — и в фоне тоже."""
    if any(timed for _, timed in _runner_calls(command)):
        deny(VERIFY_UNDER_TIMEOUT)


def check_foreground_verify(command: str, background: bool) -> None:
    """Отказ на `tasks.py verify` вызовом переднего плана (`run_in_background` не
    true). Фон у субагентов проверен 29 ноября 2026: исполнители харнесса
    (субагенты Agent в worktree) запускали `verify` с `run_in_background: true` и
    получали уведомление о завершении — отказ не закрывает им `verify`."""
    if background:
        return
    if any(name == "verify" for name, _ in _runner_calls(command)):
        deny(VERIFY_IN_FOREGROUND)


# --- verify --full, который для слияния ничего не добавит (H-145) ---------------

FULL_FLAG = "--full"
CD_COMMANDS = frozenset({"cd", "chdir", "pushd", "set-location", "sl", "push-location"})
"""Смена каталога перед вызовом в той же команде: `cd ../wt && python tasks.py …`."""
GIT_BASH_DRIVE_RE = re.compile(r"^/([a-zA-Z])(?=/|$)")
"""Путь Git Bash `/c/Users/…` — тот же, что `C:/Users/…` для Python на Windows."""
FULL_CHECK_SKIPPED = (
    "предохранитель не проверил, нужен ли `verify --full` в {root} — команда пропущена"
    " без проверки (H-145): {reason}"
)
NOTES: list[str] = []
"""Строки к пропущенной команде: причина, по которой правило не сработало
(сбой git, нечитаемый журнал). Отказом не становятся — хук открывается при
сбое, — но и не глотаются (Н3): `main()` выводит их `additionalContext`, а
`ask()` добавляет к вопросу."""


def _local_path(text: str) -> Path:
    if os.name == "nt":
        text = GIT_BASH_DRIVE_RE.sub(lambda found: f"{found.group(1)}:", text)
    return Path(text)


def full_verify_roots(command: str, cwd: Path) -> list[Path]:
    """Деревья, в которых команда запускает `tasks.py verify --full`.

    Дерево — каталог `tasks.py` из вызова (`python ../wt/tasks.py`), иначе
    каталог после `cd`/`Set-Location` той же команды, иначе `cwd` хука."""
    roots: list[Path] = []
    here = cwd
    for segment in SEGMENT_SPLIT_RE.split(_strip_heredocs(command)):
        tokens = _tokens(segment)
        if not tokens:
            continue
        if _tool_name(tokens[0]) in CD_COMMANDS:
            if len(tokens) >= 2 and not tokens[-1].startswith("-"):
                here = here / _local_path(tokens[-1])
            continue
        name, _ = _runner_call(tokens)
        if name != "verify":
            continue
        at = next(i for i, token in enumerate(tokens) if _tool_name(token) == RUNNER_FILE)
        if FULL_FLAG in tokens[at + 2 :]:
            roots.append((here / _local_path(tokens[at])).parent)
    return roots


def _runner_module(root: Path) -> Any:
    """`tasks.py` дерева `root`: признак «одни документы» и журнал проверенных
    вершин — его, а не копия в хуке (Н16). Модуль только на stdlib — импорт
    дешёвый, и делается лишь при `verify --full` в команде."""
    path = root / RUNNER_FILE
    name = f"guard_runner_{abs(hash(str(path.resolve())))}"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{path} не загружается")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    # Без `__pycache__/` рядом: хук не пишет в дерево, о чистоте которого судит.
    writes, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = writes
    return module


def check_useless_full_verify(command: str, cwd: Path) -> None:
    """Отказ на `tasks.py verify --full`, который для слияния ничего не добавит
    (H-145): ветка одних документов на чистом дереве — хватит `verify`; содержимое
    `HEAD` уже проверено полным. Решает `tasks.full_verify_needless` того дерева,
    где пойдёт прогон. Сбой импорта, git или журнала — команда проходит, причина
    строкой в `NOTES`."""
    for root in full_verify_roots(command, cwd):
        try:
            reason = _runner_module(root).full_verify_needless(root)
        except Exception as exc:  # noqa: BLE001 — хук открывается при сбое, причина в NOTES
            NOTES.append(
                FULL_CHECK_SKIPPED.format(root=root, reason=f"{type(exc).__name__}: {exc}")
            )
            continue
        if reason:
            deny(reason)


def _tokens(segment: str) -> list[str]:
    # Обратные слэши путей Windows shlex в posix-режиме съедает; для разбора
    # важны только имена команд и суффиксы файлов, так что заменить безопасно.
    prepared = segment.replace("\\", "/")
    try:
        return shlex.split(prepared, posix=True)
    except ValueError:
        return prepared.split()


def _tool_name(token: str) -> str:
    name = token.rsplit("/", 1)[-1].lower()
    return name[:-4] if name.endswith(".exe") else name


def _split_heredocs(command: str) -> tuple[str, list[str]]:
    """Команда без тел heredoc и сами тела: `<<EOF … EOF`, `<<'EOF'`, `<<-EOF`.

    Тело heredoc — данные для команды, а не команды оболочки: строка
    `# fill black` внутри python-скрипта на stdin форматер не вызывает
    (находка F-039). Отсечь надо до разбиения на сегменты, потому что перевод
    строки внутри тела для `SEGMENT_SPLIT_RE` неотличим от разделителя команд.
    Тела возвращаются отдельно: для правила о зоне `product/` они — код, в
    котором путь стоит рядом с записью (H-024).

    Незакрытый heredoc съедает остаток команды — это сторона «открыться»:
    предохранитель пропускает больше, а не запрещает лишнее.
    """
    kept, heredocs = _heredocs(command)
    return kept, [heredoc.body for heredoc in heredocs]


class _Heredoc(NamedTuple):
    opener: str
    """Строка команды, открывшая heredoc: по ней видно, кому тело идёт на вход."""
    body: str


def _heredocs(command: str) -> tuple[str, list[_Heredoc]]:
    """Команда без тел heredoc и сами heredoc с открывшей строкой — см.
    `_split_heredocs`."""
    if "<<" not in command:
        return command, []
    kept: list[str] = []
    bodies: list[tuple[str, list[str]]] = []
    pending: list[str] = []  # делимитеры открытых heredoc, в порядке объявления
    for line in command.splitlines():
        if pending:
            if line.strip() == pending[0]:
                pending.pop(0)
            else:
                bodies[-1][1].append(line)
            continue
        kept.append(line)
        for match in HEREDOC_START_RE.finditer(line):
            pending.append(match.group("word"))
            bodies.append((line, []))
    return "\n".join(kept), [_Heredoc(opener, "\n".join(body)) for opener, body in bodies]


def _strip_heredocs(command: str) -> str:
    """Команда без тел heredoc — см. `_split_heredocs`."""
    return _split_heredocs(command)[0]


def _wrapper_width(token: str, following: str) -> int:
    """Сколько токенов занимает обёртка в начале сегмента; 0 — это уже команда."""
    if ENV_ASSIGNMENT_RE.match(token):
        return 1
    name = _tool_name(token)
    if name in BARE_WRAPPERS:
        return 1
    if name in RUN_WRAPPERS and following == "run":
        return 2
    if PYTHON_RE.match(name) and following == "-m":
        return 2
    return 0


def _command_position(tokens: list[str]) -> list[str]:
    """Токены сегмента начиная с настоящей команды.

    Отбрасываются присваивания окружения и обёртки, за которыми команда
    остаётся командой: `sudo`, `uv run`, `uvx`, `poetry run`, `python -m`.
    Всё, что за пределами этой позиции, — аргумент чужой команды, а не вызов
    (F-039, H-018). Неизвестная форма обёртки прерывает разбор: хук
    открывается, а не гадает.
    """
    index = 0
    while index < len(tokens):
        # sudo разбирается отдельно: у него между именем и командой бывает
        # сколько угодно собственных опций (`sudo -u build black .`).
        if _tool_name(tokens[index]) == "sudo":
            index += 1
            while index < len(tokens) and tokens[index].startswith("-"):
                index += 1
            continue
        following = tokens[index + 1] if index + 1 < len(tokens) else ""
        width = _wrapper_width(tokens[index], following)
        if not width:
            break
        index += width
    return tokens[index:]


def tree_wide_formatter(command: str) -> str | None:
    """Имя форматера, переписывающего каталог, либо None.

    `ruff format src tests`, `ruff check --fix .`, `black .`, `isort` — имя вида
    `ruff format`, `ruff check --fix`, `black`, `isort`. Тот же вызов с явными
    файлами (`ruff format a.py b.py`), с флагами только чтения (`--check`,
    `--diff`) или с подстановкой оболочки (`$(git diff --name-only)`) — None:
    хук не гадает, что в списке, и открывается.

    Форматер узнаётся только **в позиции команды** — первым токеном сегмента
    или первым после обёртки. Слово `black` в теле heredoc, в кавычках или
    аргументом `echo` командой не является (F-039, H-018).
    """
    for segment in SEGMENT_SPLIT_RE.split(_strip_heredocs(command)):
        tokens = _command_position(_tokens(segment))
        if not tokens:
            continue
        tool = _tool_name(tokens[0])
        if tool not in TREE_WIDE_FORMATTERS:
            continue
        found = _classify(tool, tokens[1:])
        if found:
            return found
    return None


def _classify(tool: str, args: list[str]) -> str | None:
    shown = tool
    if tool == "ruff":
        subcommand = next((arg for arg in args if not arg.startswith("-")), None)
        if subcommand not in ("format", "check"):
            return None
        args = args[args.index(subcommand) + 1 :]
        if subcommand == "check":
            if not any(arg in RUFF_FIX_FLAGS for arg in args):
                return None
            shown = "ruff check --fix"
        else:
            shown = "ruff format"
    if any(arg in READ_ONLY_FLAGS for arg in args):
        return None

    positional: list[str] = []
    skip_value = False
    for arg in args:
        if skip_value:
            skip_value = False
            continue
        if arg.startswith("-"):
            skip_value = arg in VALUE_OPTIONS
            continue
        positional.append(arg)

    if any(SHELL_SUBSTITUTION_RE.search(arg) for arg in positional):
        return None
    if any(arg.lower().endswith(SOURCE_SUFFIXES) for arg in positional):
        return None
    return shown


def _live_neighbours(session_id: str, desk: Any) -> list[Any]:
    """Живые чужие сессии по доске; при любом отказе доски — пусто (fail-open)."""
    try:
        if desk is None:
            if board is None:
                return []
            desk = board.Board()
        return list(desk.others(session_id))
    except Exception:  # noqa: BLE001 — сломанная доска не запрет
        return []


def check_tree_wide_format(command: str, session_id: str | None, desk: Any = None) -> None:
    shown = tree_wide_formatter(command)
    if shown is None or not session_id:
        return
    neighbours = _live_neighbours(session_id, desk)
    if not neighbours:
        return
    who = ", ".join(
        f"[{getattr(info, 'short_id', '?')}] {getattr(info, 'task', None) or 'задача не объявлена'}"
        for info in neighbours
    )
    deny(
        f"Заблокировано: `{shown}` без списка файлов переписывает всё дерево, а в нём "
        f"работают другие живые сессии: {who}. Форматер и автофикс при соседях — только "
        f"по своим файлам; перечислите свои файлы: `{shown} src/interior/domain/scene.py …` "
        f"(F-029, H-013)"
    )


def _product_paths(text: str) -> list[str]:
    """Пути зоны `product/` в тексте, кроме генерируемых и ведомых агентом файлов."""
    normalized = text.replace("\\", "/")
    found = [match.group(0) for match in PRODUCT_PATH_RE.finditer(normalized)]
    for match in PRODUCT_LITERAL_RE.finditer(normalized):
        found.append(PRODUCT_ZONE + (match.group("name") or "?"))
    return _zone_only(found)


def _zone_only(paths: list[str]) -> list[str]:
    return [path for path in paths if _asks_owner(path)]


def _first_product_path(text: str) -> str | None:
    paths = _product_paths(text)
    return paths[0] if paths else None


def _positional(args: list[str]) -> list[str]:
    return [arg for arg in args if not arg.startswith("-")]


def _in_place_flag(args: list[str]) -> bool:
    """`-i`, `-i.bak`, `-pi`, `-ni`, `--in-place[=SUF]` у sed/perl."""
    for arg in args:
        if arg == "--in-place" or arg.startswith("--in-place="):
            return True
        if arg.startswith("-") and not arg.startswith("--") and "i" in arg[1:]:
            return True
    return False


def _segment_writes_product(segment: str) -> str | None:
    """Путь в `product/`, который этот сегмент команды пишет, либо None."""
    for match in REDIRECT_RE.finditer(segment):
        found = _first_product_path(match.group("target"))
        if found:
            return found

    tokens = _command_position(_tokens(segment))
    if not tokens:
        return None
    tool = _tool_name(tokens[0])
    args = tokens[1:]

    if tool in SOURCE_THEN_DESTINATION:
        return _first_product_path(" ".join(_positional(args)[-1:]))
    if tool in WRITING_COMMANDS:
        return _first_product_path(" ".join(args))
    if tool in IN_PLACE_EDITORS and _in_place_flag(args):
        return _first_product_path(" ".join(args))
    if tool == "git":
        subcommand, rest = _git_split(args)
        if subcommand in GIT_WRITING_SUBCOMMANDS and not _git_restores_from_index(subcommand, rest):
            return _first_product_path(" ".join(args))
    return None


def _git_split(args: list[str]) -> tuple[str | None, list[str]]:
    """Подкоманда git за глобальными опциями и её аргументы:
    `-C ../wt mv a b` → (`mv`, [`a`, `b`]); подкоманды нет — (None, [])."""
    skip_value = False
    for index, arg in enumerate(args):
        if skip_value:
            skip_value = False
            continue
        if arg in GIT_VALUE_OPTIONS:
            skip_value = True
            continue
        if not arg.startswith("-"):
            return arg, args[index + 1 :]
    return None, []


def _is_restore_source_option(arg: str) -> bool:
    if not arg.startswith("-") or arg == "--":
        return False
    if arg in GIT_RESTORE_SOURCE_OPTIONS or arg.startswith("--source="):
        return True
    # Слитное значение короткой опции: `-sHEAD~1`, `-SW`.
    return not arg.startswith("--") and any(letter in arg[1:] for letter in "sSW")


def _git_restores_from_index(subcommand: str, args: list[str]) -> bool:
    """`git checkout -- <пути>` или `git restore <пути>` без иного источника.

    Такой вызов возвращает файл к индексу/HEAD — к тому, что владелец уже
    закоммитил, — и его решения не требует (H-035, F-083: в автономной сессии
    вопрос равен отказу, а возврат генерируемых файлов после `tasks.py gen`
    — штатный шаг). Правкой остаются: `checkout <ref> -- <пути>` (позиционный
    аргумент до `--`), `checkout <путь>` без `--` (ветка или путь — хук не
    гадает), `restore --source=…`/`-s`/`--staged`/`--worktree`. Разбор — только
    просмотр списка токенов: исключений на экзотических аргументах
    (`-- --`, пути с пробелами) не бросает.
    """
    before = args[: args.index("--")] if "--" in args else args
    if subcommand == "checkout":
        return "--" in args and all(arg.startswith("-") for arg in before)
    if subcommand == "restore":
        return not any(_is_restore_source_option(arg) for arg in before)
    return False


def _segment_is_code(segment: str) -> bool:
    """Сегмент несёт код, а не команду с путями: интерпретатор с `-c`/`-e`
    (`python -c "…"`, `bash -c "…"`) или вызов метода .NET (`[IO.File]::…`)."""
    if segment.lstrip().startswith("["):
        return True
    tokens = _command_position(_tokens(segment))
    if not tokens:
        return False
    tool = _tool_name(tokens[0])
    if tool not in INTERPRETERS and not PYTHON_RE.match(tool):
        return False
    return any(arg.lower() in CODE_FLAGS for arg in tokens[1:])


class ProductWrite(NamedTuple):
    """Что команда пишет в зоне и по какой инструкции это решено."""

    path: str
    statement: str
    """Инструкция кода или сегмент команды оболочки, где путь признан целью —
    для текста причины: человек видит место, а не весь heredoc."""


class _Statement(NamedTuple):
    text: str
    """Инструкция целиком, со строковыми литералами."""
    literals: list[str]
    """Содержимое строковых литералов без кавычек, в порядке появления."""
    bare: str
    """Код вне литералов: здесь путь без кавычек — `Set-Content product/x.md`."""


TRIPLE_QUOTES = ('"""', "'''")


def _string_end(code: str, start: int, quote: str) -> int:
    """Индекс за закрывающей кавычкой литерала, открытого перед `start`.

    Тройная строка тянется до своей тройки (или до конца кода); обычная — до
    парной кавычки, `\\` экранирует следующий знак, перевод строки закрывает
    литерал принудительно: незакрытая кавычка в комментарии (`# don't`) не
    должна склеить остаток кода в одну инструкцию.
    """
    if quote in TRIPLE_QUOTES:
        closing = code.find(quote, start)
        return len(code) if closing < 0 else closing + len(quote)
    index = start
    while index < len(code):
        char = code[index]
        if char == "\n":
            return index
        if char == "\\":
            index += 2
            continue
        if char == quote:
            return index + 1
        index += 1
    return len(code)


def _lex(code: str) -> list[tuple[str, str]]:
    """Код как чередование кусков: `("code", …)`, `("string", …)` — литерал с
    кавычками, `("end", …)` — граница инструкции.

    Граница — перевод строки или `;` вне скобок и вне строки; строка,
    оканчивающаяся `\\` или `` ` `` (PowerShell), продолжается. Комментарий `#`
    до конца строки выбрасывается (python, PowerShell): путь в нём — не цель.
    Полного разбора языка нет — тело heredoc может быть python, node или
    PowerShell, а правилу нужны только литералы и границы инструкций.
    """
    tokens: list[tuple[str, str]] = []
    buffer: list[str] = []
    depth = 0
    index = 0

    def flush() -> None:
        if buffer:
            tokens.append(("code", "".join(buffer)))
            buffer.clear()

    while index < len(code):
        char = code[index]
        if char in "\"'":
            flush()
            quote = code[index : index + 3] if code[index : index + 3] in TRIPLE_QUOTES else char
            end = _string_end(code, index + len(quote), quote)
            tokens.append(("string", code[index:end]))
            index = end
            continue
        if char == "#":
            newline = code.find("\n", index)
            index = len(code) if newline < 0 else newline
            continue
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(depth - 1, 0)
        continued = char == "\n" and "".join(buffer).rstrip().endswith(("\\", "`"))
        if depth == 0 and (char == ";" or (char == "\n" and not continued)):
            flush()
            tokens.append(("end", char))
        else:
            buffer.append(char)
        index += 1
    flush()
    return tokens


def _statements(code: str) -> list[_Statement]:
    """Инструкции кода — логические строки: продолжение в скобках, после `\\`
    и внутри тройной строки — та же инструкция; `;` разделяет."""
    statements: list[_Statement] = []
    text: list[str] = []
    literals: list[str] = []
    bare: list[str] = []

    def close() -> None:
        if "".join(text).strip():
            statements.append(_Statement("".join(text), list(literals), "".join(bare)))
        text.clear()
        literals.clear()
        bare.clear()

    for kind, value in _lex(code):
        if kind == "end":
            close()
            continue
        text.append(value)
        if kind == "string":
            width = 3 if value[:3] in TRIPLE_QUOTES else 1
            closed = len(value) >= 2 * width and value.endswith(value[:width])
            literals.append(value[width:-width] if closed else value[width:])
            bare.append(" ")
        else:
            bare.append(value)
    close()
    return statements


def _statement_paths(statement: _Statement) -> list[str]:
    """Пути зоны, которые инструкция называет как путь, а не упоминает в тексте.

    Путь — это литерал целиком (`"product/roadmap.md"`, `'./product/x.md'`),
    слово вне кавычек (`Set-Content product/x.md`) или цепочка литералов
    `"product" / "x.md"` (без имени — `product/?`, H-024). Литерал «со строкой в
    product/roadmap.md» — текст: он не аргумент `Path(`/`open(` и не путь.
    """
    found: list[str] = []
    for literal in statement.literals:
        normalized = literal.replace("\\", "/")
        if PRODUCT_PATH_RE.fullmatch(normalized):
            found.append(normalized)
    found.extend(
        match.group(0) for match in PRODUCT_PATH_RE.finditer(statement.bare.replace("\\", "/"))
    )
    for match in PRODUCT_LITERAL_RE.finditer(statement.text.replace("\\", "/")):
        found.append(PRODUCT_ZONE + (match.group("name") or "?"))
    return _zone_only(found)


def _call_arguments(text: str, start: int) -> str:
    """Текст в скобках вызова, начатого в `text[start:]`; без скобок (командлет
    `Set-Content $p …`) — остаток инструкции."""
    opening = text.find("(", start)
    if opening < 0:
        return text[start:]
    depth = 0
    for index in range(opening, len(text)):
        if text[index] == "(":
            depth += 1
        elif text[index] == ")":
            depth -= 1
            if depth == 0:
                return text[opening + 1 : index]
    return text[opening + 1 :]


def _writes_name(statement: _Statement, name: str) -> bool:
    """Имя — цель записи в инструкции: приёмник метода (`p.write_text(`) или
    аргумент вызова-записи (`open(p, "w")`, `shutil.copy(x, p)`,
    `Set-Content $p`). Имя в аргументах записи в другой файл
    (`Path("docs/x.md").write_text(p.read_text())`) — чтение."""
    text = statement.text
    pattern = re.compile(rf"(?<![\w.]){re.escape(name)}(?!\w)")
    for match in CODE_WRITE_RE.finditer(text):
        if match.group(0).startswith("."):
            scope = text[: match.start()]
        else:
            scope = _call_arguments(text, match.start())
        if pattern.search(scope):
            return True
    return False


def _code_writes_product(code: str) -> ProductWrite | None:
    """Путь в `product/`, который код пишет, либо None (H-024, H-040).

    Цель — путь в **одной инструкции** с признаком записи
    (`Path("product/x.md").write_text(`, `open("product/x.md", "w")`,
    `shutil.copy(src, "product/x.md")`) либо имя, которому путь присвоен
    (`p = Path("product/x.md")`), с записью у этого имени дальше по телу
    (`p.write_text(`, `open(p, "w")`). Переназначение имени без пути зоны
    снимает слежение. Путь в тексте литерала рядом с записью в `docs/` — не
    цель: именно так heredoc координатора получил `ask` 31 октября 2026.
    """
    named: dict[str, str] = {}
    for statement in _statements(code):
        paths = _statement_paths(statement)
        writes = CODE_WRITE_RE.search(statement.text) is not None
        if paths and writes:
            return ProductWrite(paths[0], _shown(statement.text))
        if writes:
            for name, path in named.items():
                if _writes_name(statement, name):
                    return ProductWrite(path, _shown(statement.text))
        assignment = ASSIGNMENT_RE.match(statement.text)
        if assignment:
            name = assignment.group("name")
            if paths:
                named[name] = paths[0]
            else:
                named.pop(name, None)
    return None


def _shown(statement: str) -> str:
    """Инструкция одной строкой для текста причины."""
    collapsed = " ".join(statement.split())
    if len(collapsed) <= STATEMENT_SHOWN:
        return collapsed
    return collapsed[: STATEMENT_SHOWN - 1] + "…"


def _code_arguments(command: str) -> list[str]:
    """Код из аргументов интерпретатора: `python -c "…"`, `pwsh -Command "…"`.

    `;` внутри кавычек для `SEGMENT_SPLIT_RE` неотличим от разделителя
    сегментов, поэтому аргумент берётся из команды целиком через shlex. Без
    флага кода (метод .NET `[IO.File]::WriteAllText(…)`) или при неразборной
    команде код — сама команда.
    """
    try:
        tokens = shlex.split(command.replace("\\", "/"), posix=True)
    except ValueError:
        return [command]
    codes = [
        tokens[index + 1] for index, token in enumerate(tokens[:-1]) if token.lower() in CODE_FLAGS
    ]
    return codes or [command]


def shell_product_write(command: str) -> ProductWrite | None:
    """Путь в `product/`, который команда оболочки пишет, и инструкция, по
    которой это решено, либо None.

    Признак записи рядом с путём: команда записи в позиции команды (`mv`, `cp`,
    `rm`, `tee`, `Set-Content`…), `sed -i`/`perl -i`, `git mv`/`rm`, `git
    checkout <ref> -- …`/`restore --source=…`, перенаправление `>`/`>>` на путь,
    а для кода — интерпретатора с `-c`, тела heredoc или here-string — вызовы
    вроде `write_text(`, `open(…, "w")`, `shutil.copy(` в одной инструкции с
    путём или у имени, которому путь присвоен (`_code_writes_product`, H-040).
    Чтение (`cat`, `grep`, `sed -n`, `cp product/x.md /tmp/`) и возврат к
    индексу/HEAD (`git checkout -- …`, `git restore …`, H-035) признаком не
    считаются; генерируемые файлы `GENERATED_IN_PRODUCT_ZONE` и ведомые агентом
    `AGENT_EDITABLE_IN_PRODUCT_ZONE` (дорожная карта, H-083) исключены.
    """
    if "product" not in command:
        return None
    stripped, bodies = _split_heredocs(command)
    for body in bodies:
        found = _code_writes_product(body)
        if found:
            return found
    for match in HERE_STRING_RE.finditer(stripped):
        found = _code_writes_product(match.group("body"))
        if found:
            return found
    code_like = False
    for segment in SEGMENT_SPLIT_RE.split(stripped):
        path = _segment_writes_product(segment)
        if path:
            return ProductWrite(path, _shown(segment))
        code_like = code_like or _segment_is_code(segment)
    if not code_like:
        return None
    for code in _code_arguments(stripped):
        found = _code_writes_product(code)
        if found:
            return found
    return None


def check_shell_product_write(command: str) -> None:
    found = shell_product_write(command)
    if found is None:
        return
    ask(
        f"Команда оболочки пишет в product/ — зону решений владельца продукта "
        f"({Path(found.path).name}); инструкция: `{found.statement}`. Замысел и "
        f"определения меняет человек; агент предлагает (дорожную карту ведёт сам, H-083). "
        f"Подтвердите, если правка согласована (H-024, H-040)."
    )


def check_write(path_value: str) -> None:
    path = path_value.replace("\\", "/")

    in_data_free_dir = any(marker in path for marker in DATA_FREE_DIRS)
    if in_data_free_dir and Path(path).suffix.lower() in CLIENT_DATA_SUFFIXES:
        deny(
            "Заблокировано: данные заказчика и поставщика не кладутся в репозиторий "
            "(правило Н15). Каталог из INTERIOR_DATA_DIR, в fixtures/ — только "
            "манифест и эталоны. См. docs/REPOSITORY_LAYOUT.md"
        )

    if _asks_owner(path):
        ask(
            f"Правка в product/ — зоне решений владельца продукта ({Path(path).name}). "
            f"Замысел и определения меняет человек; агент предлагает (дорожную карту "
            f"ведёт сам, H-083). Подтвердите, если правка согласована."
        )


def _in_product_zone(path: str) -> bool:
    return path.startswith(PRODUCT_ZONE) or f"/{PRODUCT_ZONE}" in path


def _asks_owner(path: str) -> bool:
    """Путь (со слэшами `/`) в зоне `product/`, правка которого — вопрос
    владельцу: всё, кроме генерируемых файлов и того, что агент ведёт сам."""
    exempt = GENERATED_IN_PRODUCT_ZONE + AGENT_EDITABLE_IN_PRODUCT_ZONE
    return _in_product_zone(path) and not any(
        path == name or path.endswith("/" + name) for name in exempt
    )


def main() -> int:
    raw = hook_io.read_text()
    if not raw.strip():
        return 0
    payload = json.loads(raw)
    tool = payload.get("tool_name", "")
    args = payload.get("tool_input", {}) or {}
    session_id = payload.get("session_id")

    if tool in SHELL_TOOLS:
        command = args.get("command", "")
        if isinstance(command, str):
            # Отказ — до любого вопроса из check_bash: `ask` завершает хук (H-083).
            check_foreground_verify(command, background=args.get("run_in_background") is True)
            # Отказ на внешний timeout — раньше: его причина точнее, а дерево
            # для H-145 тогда не читается зря.
            check_verify_under_timeout(command)
            cwd = payload.get("cwd")
            tree = Path(cwd) if isinstance(cwd, str) else Path.cwd()
            check_useless_full_verify(command, tree)
            check_bash(command, session_id if isinstance(session_id, str) else None, cwd=tree)
    elif tool in WRITE_TOOLS:
        target = args.get("file_path") or args.get("notebook_path") or ""
        if isinstance(target, str) and target:
            check_write(target)
    if NOTES:
        context = {"hookEventName": "PreToolUse", "additionalContext": "\n".join(NOTES)}
        print(json.dumps({"hookSpecificOutput": context}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    # Отказ предохранителя — разрешение, а не запрет. SystemExit из main()
    # (сознательная блокировка) сюда не попадает: он не наследник Exception.
    try:
        exit_code = main()
    except Exception:  # noqa: BLE001
        exit_code = 0
    raise SystemExit(exit_code)
