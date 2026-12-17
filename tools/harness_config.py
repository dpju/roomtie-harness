"""Настройки проекта для модулей харнесса: `.harness/config.toml` (H-104).

Харнесс выносится в публичный кроссплатформенный плагин (веха M-HarnessRepo,
`docs/harness-repo/architecture.md`), а инвентарь связности насчитал больше
сотни строк проекта в одном только `tasks.py`: каждое вшитое имя проекта —
строка работы переноса и место, где у коллеги харнесс молча работает не на тех
путях. Поэтому новый код вех M-Harness2 и M-Harness3 (доска, реестр решений,
бюджет контекста, роли и диспетчер 3.0) проектного не вшивает: пути, числа,
имена и модели он читает отсюда (решение владельца 9.12.2026, Р11). Имён и
моделей проекта в этом модуле нет — это сторожит тест.

Правила чтения:

* файл — `.harness/config.toml` в корне дерева, TOML (`tomllib`, stdlib);
* **нет файла — ошибка с подсказкой**, а не умолчания: умолчание на путях
  одного проекта тихо увело бы чужой харнесс не туда;
* неизвестный раздел или ключ — ошибка с именем и строкой: опечатка в ключе
  иначе выглядит как «настройка не действует»;
* путь — относительный, от корня дерева, через `/`; абсолютный путь, `..` и
  обратный слэш отвергаются;
* отсутствующий **необязательный** ключ — умолчание из схемы (`SCHEMA`), одно
  место на весь харнесс;
* перечень ключей — только схема: классы разделов строятся по ней, и тест
  `tests/harness/test_harness_config.py` сверяет поля, обязательные ключи файла
  проекта и этот справочник (правило Н16).

## Разделы и ключи

`[docs]` — документы проекта: `roadmap` (дорожная карта), `tasks` (каталог
карточек), `handoff` (каталог записей передачи), `findings` (журнал находок),
`ideas` (журнал идей харнесса), `backlogs` (бэклоги вех с таблицей «Волны»).

`[registry]` — реестр решений и вопросов владельцу (H-108): `dir` (каталог
записей `Q-NNN`), `stale_days` (возраст открытого вопроса, после которого он
выделяется), `state_limit` (сколько записей открытых вопросов печатает
`tasks.py state`, H-131), `migrated_source` (метка в «Источнике» записей,
перенесённых в реестр задним числом; ключа нет — перенесённых нет).

`[board]` — доска: `dir` (каталог доски), `theme_css` (файл слоя темы; ключа
нет — доска нейтральна, а не сломана), `theme_files` (файлы дизайн-системы,
которые тема подключает), `refresh_seconds` (период перечитывания снимка),
`serve_port` (порт локального сервера ввода, H-124; сервер слушает только
`127.0.0.1`).

`[context]` — `windows`: таблица «модель → окно контекста в токенах» (пишется
как `[context.windows]`). Имена моделей — как в `message.model` стенограммы.
Модели нет в таблице — `window_for` возвращает `None`, и доля окна
показывается «неизвестна»: окно не угадывается (Н3). Пороги 40 % / 50 % —
константы кода с основанием (решение владельца 3.12.2026, Р3), а не настройка.

`[briefs]` — бюджет вызовов в брифе субагента (H-111): `executor_calls`,
`harness_calls`, `critic_calls`. Ключа нет — бюджет не задан (`None`), и бриф
строки бюджета не пишет.

`[git]` — `main` (основная ветка) и `implementation_commit` — **ссылка** вида
`<путь модуля>:<ИМЯ>` на признак коммита реализации
(`tools/check_handoff.py:COMMIT_TASK_RE`). Ссылка, а не копия выражения:
признак сдачи у проекта один (Н16), и копия в настройках разошлась бы с ним
молча.

`[prd]` — PRD харнесса 3.0 (H-154): `dir` (каталог PRD с `ORDER`, `TEMPLATE.md`
и каталогами `PRD-NNN-<slug>/`; ключа нет — PRD у проекта не заведены, и
`tools/prd.py` отвечает ошибкой, а не каталогом наугад).

`[harness3]` — харнесс 3.0 (H-155, `docs/harness3/architecture.md`): PRD,
роли, диспетчер. **Раздел необязателен:** дерево без него читается (харнесс
2.0 и его тесты раздела не знают), но обращение к нему — `harness3_settings`,
`role`, `model_for` — ошибка с именем раздела, а не умолчание. Раздел задан —
обязателен каждый ключ, кроме `prevent_sleep` и `contract_files`:

* `max_teamleads` — сколько тимлидов работает одновременно; сверх предела PRD
  ждёт в R4D;
* `poll_seconds` — период опроса диспетчером статусов PRD и живости сессий,
  от 5 до 10 с;
* `verify_full_slots` — места полного `verify` на машину (очередь слияний);
* `verify_short_slots` — места короткого `verify` на машину, общие для всех PRD;
* `verify_full_workers` — процессов pytest полного `verify` (H-167); `0` — все
  логические процессоры (`-n auto`, проект);
* `verify_short_workers` — процессов pytest на одно место короткого `verify`;
  `0` — все логические процессоры;
* `verify_worker_ceiling` — потолок процессов pytest всех мест вместе на машину
  (H-167, замер H-166, вопрос Q-505); `0` — число логических процессоров.
  Шаг идёт, когда свободно место его вида и воркеры всех держателей с ним не
  выходят за потолок;
* `card_check_workers` — процессов pytest у проверки карточки программиста
  (мест не занимает);
* `prevent_sleep` — запрещать ли сон ОС, пока PRD в работе; ключа нет —
  `false` («не запрещать» — умолчание проекта 3.0);
* `leases_dir` — каталог аренд «PRD + роль» с номером процесса;
* `pause_file` — флаг паузы: есть файл — новых сессий нет, начатые доходят;
* `heartbeat_file` — метка живости диспетчера;
* `poke_file` — толчок диспетчера: файл трогает переход статуса PRD;
* `contract_files` — файлы и каталоги контракта проекта (каталог покрывает
  всё под ним): их правка в двух PRD сразу не идёт — второй ждёт слияния первого
  (`tools/prd_branches.py lock`, H-163); ключа нет — блокировки нет;
* `env_retry_minutes` — паузы повтора в минутах, когда сессия роли вышла по
  среде (отказ API, обрыв сети, лимит — H-194): первая, вторая, …; дальше —
  последняя из списка; ключа нет — `1, 5, 15, 30`;
* `roles` — таблица ролей, пишется как `[harness3.roles.<роль>]` на каждую
  из `product`, `teamlead`, `programmer`, `tester`, `scm` (перечень —
  `ROLE_NAMES`). Ключи роли (`ROLE_KEYS`): `model` — модель (непустая
  строка, как её принимает `claude --model`), `process` — вид процесса
  (`interactive` — сессия человека, `headless` — `claude -p` диспетчера,
  `subagent` — субагент другой роли), `permission_mode` — режим разрешений
  Claude Code (`bypassPermissions` не принимается: он отключает хуки).
  Неизвестная или пропущенная роль, пустая модель — ошибка при чтении; число
  мест меньше 1, число процессов меньше 0 — тоже. Таблицу моделей меняет
  только слово владельца (Р9): умолчаний у неё нет.

Запуск для человека: `python tools/harness_config.py [--root PATH]` печатает
значения и отмечает пути, которых в дереве нет.

Только stdlib: модуль импортируют хуки, запускаемые системным python.
"""

from __future__ import annotations

import argparse
import importlib.util
import re
import sys
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final, NoReturn

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent

CONFIG_RELATIVE: Final = ".harness/config.toml"
"""Путь файла настроек от корня дерева; им же называются ошибки."""


class ConfigError(Exception):
    """Настройки не читаются или неверны; в тексте — ключ и строка файла."""


class _Required:
    """Метка «умолчания нет»: ключ задаёт проект, иначе чтение — ошибка."""

    def __repr__(self) -> str:
        return "<обязателен>"


REQUIRED: Final = _Required()

PATH: Final = "path"
PATHS: Final = "paths"
INTEGER: Final = "int"
TEXT: Final = "text"
REFERENCE: Final = "reference"
WINDOWS: Final = "windows"
FLAG: Final = "flag"
CHOICE: Final = "choice"
ROLES: Final = "roles"
INTEGERS: Final = "ints"
"""Список целых не меньше `minimum` ключа; пустой список отвергается."""
"""Виды значений. Вид решает и проверку, и образец в тестах — один перечень."""


@dataclass(frozen=True)
class Key:
    """Ключ раздела: имя в файле, вид значения, назначение и умолчание."""

    name: str
    kind: str
    about: str
    default: Any = REQUIRED
    minimum: int = 1
    """Нижняя граница для `INTEGER` и `INTEGERS`; для прочих видов не применяется."""
    maximum: int | None = None
    choices: tuple[str, ...] = ()
    """Допустимые значения для `CHOICE`; для прочих видов не применяется."""

    @property
    def required(self) -> bool:
        return self.default is REQUIRED


@dataclass(frozen=True)
class Section:
    """Раздел настроек: имя таблицы TOML и её ключи."""

    name: str
    about: str
    keys: tuple[Key, ...]
    optional: bool = False
    """Раздела нет в файле — значение `None`, а не умолчания ключей: обращение к
    нему проверяет его наличие само (см. `HarnessConfig.harness3_settings`)."""


@dataclass(frozen=True)
class Reference:
    """Ссылка на имя в модуле дерева: `<путь>:<ИМЯ>`."""

    path: str
    attribute: str

    def __str__(self) -> str:
        return f"{self.path}:{self.attribute}"


@dataclass(frozen=True)
class DocsConfig:
    roadmap: str
    tasks: str
    handoff: str
    findings: str
    ideas: str
    backlogs: tuple[str, ...]


@dataclass(frozen=True)
class RegistryConfig:
    dir: str
    """Имя поля — имя ключа в файле настроек; `directory` разошлось бы с TOML."""
    stale_days: int
    state_limit: int
    migrated_source: str | None


@dataclass(frozen=True)
class BoardConfig:
    dir: str
    """Имя поля — имя ключа в файле настроек (см. `RegistryConfig.dir`)."""
    theme_css: str
    theme_files: tuple[str, ...]
    refresh_seconds: int
    serve_port: int


@dataclass(frozen=True)
class ContextConfig:
    windows: Mapping[str, int]


@dataclass(frozen=True)
class BriefsConfig:
    executor_calls: int | None
    harness_calls: int | None
    critic_calls: int | None


@dataclass(frozen=True)
class PrdConfig:
    dir: str
    """Имя поля — имя ключа в файле настроек (см. `RegistryConfig.dir`)."""


@dataclass(frozen=True)
class GitConfig:
    main: str
    implementation_commit: Reference


ROLE_NAMES: Final[tuple[str, ...]] = ("product", "teamlead", "programmer", "tester", "scm")
"""Роли харнесса 3.0 (`docs/harness3/architecture.md`, «Роли»): продакт,
тимлид, программист, тестировщик, SCM-инженер. Перечень — код, а не настройка:
на нём стоят переходы статусов PRD и права по роли; модели и процессы ролей —
настройка проекта."""

PROCESS_KINDS: Final[tuple[str, ...]] = ("interactive", "headless", "subagent")
"""Вид процесса роли: сессия человека, `claude -p` диспетчера, субагент."""

PERMISSION_MODES: Final[tuple[str, ...]] = ("default", "acceptEdits", "plan", "auto", "dontAsk")
"""Режимы разрешений Claude Code, допустимые для роли. `bypassPermissions` в
перечень не входит: он отключает и хуки-предохранители (H-033)."""

ROLE_KEYS: Final[tuple[Key, ...]] = (
    Key("model", TEXT, "модель роли — как её принимает `claude --model`"),
    Key("process", CHOICE, "вид процесса роли", choices=PROCESS_KINDS),
    Key("permission_mode", CHOICE, "режим разрешений сессии роли", choices=PERMISSION_MODES),
)
"""Ключи таблицы `[harness3.roles.<роль>]`; поля `RoleConfig` сверяет тест (Н16)."""


@dataclass(frozen=True)
class RoleConfig:
    model: str
    process: str
    permission_mode: str


@dataclass(frozen=True)
class Harness3Config:
    max_teamleads: int
    poll_seconds: int
    verify_full_slots: int
    verify_full_workers: int
    verify_short_slots: int
    verify_short_workers: int
    verify_worker_ceiling: int
    card_check_workers: int
    prevent_sleep: bool
    leases_dir: str
    pause_file: str
    heartbeat_file: str
    poke_file: str
    roles: Mapping[str, RoleConfig]
    contract_files: tuple[str, ...] = ()
    env_retry_minutes: tuple[int, ...] = (1, 5, 15, 30)


SCHEMA: Final[tuple[Section, ...]] = (
    Section(
        "docs",
        "документы проекта, которые читают модули харнесса",
        (
            Key("roadmap", PATH, "дорожная карта продукта"),
            Key("tasks", PATH, "каталог карточек задач"),
            Key("handoff", PATH, "каталог записей передачи"),
            Key("findings", PATH, "журнал находок"),
            Key("ideas", PATH, "журнал идей харнесса"),
            Key("backlogs", PATHS, "бэклоги вех с таблицей «Волны»"),
        ),
    ),
    Section(
        "registry",
        "реестр решений и вопросов владельцу (H-108)",
        (
            Key("dir", PATH, "каталог записей Q-NNN"),
            Key("stale_days", INTEGER, "возраст открытого вопроса, после которого он выделяется"),
            Key(
                "state_limit",
                INTEGER,
                "сколько записей открытых вопросов печатает `tasks.py state`",
                default=15,
            ),
            Key(
                "migrated_source",
                TEXT,
                "метка «Источника» у записей, перенесённых в реестр задним числом",
                default=None,
            ),
        ),
    ),
    Section(
        "board",
        "интерактивная доска харнесса (H-114) и её локальный сервер (H-124)",
        (
            Key("dir", PATH, "каталог доски: снимок данных, файлы сессий, ящики агентов"),
            Key(
                "theme_css",
                PATH,
                "файл слоя темы; ключа нет — доска нейтральна, а не сломана",
                default="",
            ),
            Key("theme_files", PATHS, "файлы дизайн-системы, которые подключает тема", default=()),
            Key("refresh_seconds", INTEGER, "период перечитывания снимка страницей", default=10),
            Key(
                "serve_port",
                INTEGER,
                "порт локального сервера ввода (слушает только 127.0.0.1)",
                minimum=1024,
                maximum=65535,
            ),
        ),
    ),
    Section(
        "context",
        "бюджет контекста (H-110): окна моделей данными, а не вшитым числом",
        (Key("windows", WINDOWS, "таблица «модель → окно контекста в токенах»", default=()),),
    ),
    Section(
        "briefs",
        "бюджет вызовов в брифе субагента (H-111); пусто — строки бюджета нет",
        (
            Key("executor_calls", INTEGER, "вызовов инструментов исполнителю", default=None),
            Key("harness_calls", INTEGER, "вызовов инструментов агенту харнесса", default=None),
            Key("critic_calls", INTEGER, "вызовов инструментов критику", default=None),
        ),
    ),
    Section(
        "prd",
        "PRD харнесса 3.0 (H-154): каталог беклога",
        (
            Key(
                "dir",
                PATH,
                "каталог PRD: ORDER, TEMPLATE.md, PRD-NNN-<slug>/; ключа нет — PRD не заведены",
                default="",
            ),
        ),
    ),
    Section(
        "git",
        "ветка и признак сдачи",
        (
            Key("main", TEXT, "основная ветка", default="main"),
            Key(
                "implementation_commit",
                REFERENCE,
                "ссылка `<путь модуля>:<ИМЯ>` на признак коммита реализации",
            ),
        ),
    ),
    Section(
        "harness3",
        "харнесс 3.0 (H-155): роли, модели, пределы, места проверок, файлы диспетчера",
        (
            Key("max_teamleads", INTEGER, "тимлидов одновременно; сверх предела PRD ждёт"),
            Key(
                "poll_seconds",
                INTEGER,
                "период опроса диспетчером статусов PRD и живости сессий",
                minimum=5,
                maximum=10,
            ),
            Key("verify_full_slots", INTEGER, "места полного verify на машину"),
            Key(
                "verify_full_workers",
                INTEGER,
                "процессов pytest полного verify; 0 — все логические процессоры",
                minimum=0,
            ),
            Key("verify_short_slots", INTEGER, "места короткого verify на машину"),
            Key(
                "verify_short_workers",
                INTEGER,
                "процессов pytest на место короткого verify; 0 — все логические процессоры",
                minimum=0,
            ),
            Key(
                "verify_worker_ceiling",
                INTEGER,
                "потолок процессов pytest всех мест на машину; 0 — число логических процессоров",
                minimum=0,
            ),
            Key("card_check_workers", INTEGER, "процессов pytest у проверки карточки"),
            Key("prevent_sleep", FLAG, "запрещать ли сон ОС, пока PRD в работе", default=False),
            Key("leases_dir", PATH, "каталог аренд «PRD + роль» с номером процесса"),
            Key("pause_file", PATH, "флаг паузы диспетчера: новых сессий нет"),
            Key("heartbeat_file", PATH, "метка живости диспетчера"),
            Key("poke_file", PATH, "толчок диспетчера: его трогает переход статуса PRD"),
            Key("roles", ROLES, "таблица ролей [harness3.roles.<роль>]: модель, процесс, режим"),
            Key(
                "contract_files",
                PATHS,
                "файлы и каталоги контракта: второй PRD ждёт слияния первого",
                default=(),
            ),
            Key(
                "env_retry_minutes",
                INTEGERS,
                "паузы повтора в минутах после выхода роли по среде (H-194)",
                default=(1, 5, 15, 30),
                minimum=1,
            ),
        ),
        optional=True,
    ),
)
"""Схема настроек: единственный перечень разделов, ключей и умолчаний.

Подмножество схемы H-088 вехи M-HarnessRepo (`tasks/H-088-harness-project-config.md`)
с теми же именами разделов `[docs]` и `[git]`: H-088 расширяет её разделами
`[zones]`, `[verify]`, `[levels]`, `[data]`, а не заводит вторую."""

SECTIONS: Final[Mapping[str, Section]] = MappingProxyType(
    {section.name: section for section in SCHEMA}
)

SECTION_TYPES: Final[Mapping[str, Any]] = MappingProxyType(
    {
        "docs": DocsConfig,
        "registry": RegistryConfig,
        "board": BoardConfig,
        "context": ContextConfig,
        "briefs": BriefsConfig,
        "prd": PrdConfig,
        "git": GitConfig,
        "harness3": Harness3Config,
    }
)
"""Класс значений раздела; поля класса сверяет с ключами схемы тест (Н16)."""


@dataclass(frozen=True)
class HarnessConfig:
    """Проверенные настройки проекта: пути — относительные, числа — в границах."""

    root: Path
    path: Path
    docs: DocsConfig
    registry: RegistryConfig
    board: BoardConfig
    context: ContextConfig
    briefs: BriefsConfig
    prd: PrdConfig
    git: GitConfig
    harness3: Harness3Config | None
    """`None` — раздела `[harness3]` в файле нет; читать через `harness3_settings`."""

    def harness3_settings(self) -> Harness3Config:
        """Настройки 3.0; раздела нет — ошибка с его именем, а не умолчания (Н3)."""
        if self.harness3 is None:
            raise ConfigError(
                f"{CONFIG_RELATIVE}: раздела [harness3] нет — роли, модели, пределы и места "
                f"проверок харнесса 3.0 задаёт проект, умолчаний у них нет: модель роли "
                f"меняется только словом владельца"
            )
        return self.harness3

    def role(self, name: str) -> RoleConfig:
        """Настройки роли; неизвестная роль — ошибка с её именем."""
        roles = self.harness3_settings().roles
        if name not in roles:
            raise ConfigError(
                f"{CONFIG_RELATIVE}: harness3.roles.{name} — неизвестная роль {name!r}; "
                f"известные: {', '.join(ROLE_NAMES)}"
            )
        return roles[name]

    def model_for(self, role: str) -> str:
        """Модель роли из таблицы `[harness3.roles.<роль>]`."""
        return self.role(role).model

    def resolve(self, relative: str) -> Path:
        """Абсолютный путь значения настроек от корня дерева."""
        if not relative:
            raise ConfigError(f"{CONFIG_RELATIVE}: пустое значение пути не разрешается в путь")
        return self.root.joinpath(*relative.split("/"))

    def window_for(self, model: str) -> int | None:
        """Окно контекста модели в токенах; `None` — модели нет в таблице.

        `None` — ответ, а не ноль: доля окна у такой модели показывается
        «неизвестна», запрета по бюджету нет (Н3 — окно не угадывается)."""
        return self.context.windows.get(model)

    def implementation_commit_re(self) -> re.Pattern[str]:
        """Признак коммита реализации — из модуля, названного ссылкой.

        Модуль читается с диска при каждом вызове: настройки ничего не кэшируют,
        как и прочие модули харнесса (H-021)."""
        reference = self.git.implementation_commit
        value = value_of(self.root, reference)
        if not isinstance(value, re.Pattern):
            raise ConfigError(
                f"{CONFIG_RELATIVE}: git.implementation_commit — {reference} даёт "
                f"{type(value).__name__}, ожидалось скомпилированное регулярное выражение"
            )
        return value


# --- чтение ------------------------------------------------------------------------


def missing_file_message(path: Path) -> str:
    """Подсказка вместо тихих умолчаний: что заводить и почему это обязательно."""
    return (
        f"нет файла настроек {CONFIG_RELATIVE} (искали {path}): модули харнесса — доска, "
        f"реестр решений, бюджет контекста — читают пути и числа проекта только из него. "
        f"Заведите его по образцу дерева, где харнесс уже настроен; справочник ключей — docstring "
        f"tools/harness_config.py. Умолчаний на пути одного проекта здесь нет: они увели бы "
        f"чужой харнесс не туда молча"
    )


def load(root: Path | str | None = None) -> HarnessConfig:
    """Настройки дерева `root` (по умолчанию — дерево этого файла).

    Файла нет, он не читается, не разбирается как TOML или содержит неизвестный
    ключ — `ConfigError`."""
    base = Path(root) if root is not None else ROOT
    path = base / CONFIG_RELATIVE
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError(missing_file_message(path)) from None
    except OSError as exc:
        raise ConfigError(f"{CONFIG_RELATIVE}: файл настроек не читается — {exc}") from exc
    return parse(text, base)


def parse(text: str, root: Path) -> HarnessConfig:
    """Разбор текста настроек дерева `root` — отдельно от чтения ради тестов."""
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{CONFIG_RELATIVE}: файл не разбирается как TOML — {exc}") from exc
    lines = locations(text)

    def fail_at(address: str, message: str) -> NoReturn:
        line = lines.get(address, 0)
        place = f"{CONFIG_RELATIVE}:{line}" if line else CONFIG_RELATIVE
        raise ConfigError(f"{place}: {message}")

    values: dict[str, Any] = {}
    for name, raw in document.items():
        section = SECTIONS.get(name)
        if section is None:
            known = ", ".join(SECTIONS)
            kind = "раздел" if isinstance(raw, dict) else "ключ вне раздела"
            fail_at(name, f"неизвестный {kind} {name!r}; известные разделы: {known}")
        if not isinstance(raw, dict):
            fail_at(name, f"раздел [{name}] — не таблица TOML: {raw!r}")
        values[name] = _section_values(section, raw, fail_at)
    for name, section in SECTIONS.items():
        if name not in values:
            values[name] = None if section.optional else _section_values(section, {}, fail_at)
    return HarnessConfig(root=root, path=root / CONFIG_RELATIVE, **values)


def _section_values(
    section: Section, table: Mapping[str, Any], fail_at: Callable[[str, str], NoReturn]
) -> Any:
    """Значения раздела по схеме."""
    return _table_values(section.keys, SECTION_TYPES[section.name], table, section.name, fail_at)


def _table_values(
    keys: tuple[Key, ...],
    build: Callable[..., Any],
    table: Mapping[str, Any],
    prefix: str,
    fail_at: Callable[[str, str], NoReturn],
) -> Any:
    """Значения таблицы TOML по ключам схемы: неизвестный ключ — ошибка,
    пропущенный — умолчание либо ошибка, если умолчания нет. `prefix` — адрес
    таблицы (`board`, `harness3.roles.tester`), им называются ошибки."""
    known = {key.name: key for key in keys}
    values: dict[str, Any] = {}
    for name, raw in table.items():
        key = known.get(name)
        if key is None:
            fail_at(
                f"{prefix}.{name}",
                f"неизвестный ключ {name!r} в разделе [{prefix}]; известные: {', '.join(known)}",
            )
        values[name] = _value(key, raw, f"{prefix}.{name}", fail_at)
    for key in keys:
        if key.name in values:
            continue
        if key.required:
            fail_at(
                f"{prefix}.{key.name}",
                f"{prefix}.{key.name} — ключ {key.name!r} раздела [{prefix}] обязателен — "
                f"{key.about}",
            )
        values[key.name] = key.default
    return build(**values)


def _value(key: Key, raw: Any, address: str, fail_at: Callable[[str, str], NoReturn]) -> Any:
    """Проверенное значение ключа; вид решает проверку."""

    def fail(message: str) -> NoReturn:
        fail_at(address, f"{address} — {message}")

    if key.kind == PATH:
        return _as_path(raw, fail)
    if key.kind == PATHS:
        if not isinstance(raw, list):
            fail(f"ожидался список путей, получено {raw!r}")
        return tuple(_as_path(item, fail) for item in raw)
    if key.kind == INTEGER:
        return _as_int(raw, key, fail)
    if key.kind == TEXT:
        if not isinstance(raw, str) or not raw.strip():
            fail(f"ожидалась непустая строка, получено {raw!r}")
        return raw.strip()
    if key.kind == REFERENCE:
        return _as_reference(raw, fail)
    if key.kind == WINDOWS:
        return _as_windows(raw, fail)
    if key.kind == FLAG:
        if not isinstance(raw, bool):
            fail(f"ожидалось true или false, получено {raw!r}")
        return raw
    if key.kind == CHOICE:
        if not isinstance(raw, str) or raw not in key.choices:
            fail(f"{raw!r} не из допустимых значений: {', '.join(key.choices)}")
        return raw
    if key.kind == ROLES:
        return _as_roles(raw, address, fail_at)
    if key.kind == INTEGERS:
        if not isinstance(raw, list) or not raw:
            fail(f"ожидался непустой список целых, получено {raw!r}")
        return tuple(_as_int(item, key, fail) for item in raw)
    raise ConfigError(f"{CONFIG_RELATIVE}: вид ключа {key.kind!r} не предусмотрен схемой")


_DRIVE = re.compile(r"^[A-Za-z]:")
_ATTRIBUTE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _as_path(raw: Any, fail: Callable[[str], NoReturn]) -> str:
    """Относительный путь от корня дерева, нормализованный к `/`."""
    if not isinstance(raw, str) or not raw.strip():
        fail(f"ожидался путь непустой строкой, получено {raw!r}")
    text = raw.strip()
    if "\\" in text:
        fail(f"путь {text!r} с обратным слэшем: разделитель настроек — `/` на всех системах")
    if text.startswith("/") or _DRIVE.match(text):
        fail(f"абсолютный путь {text!r}: пути настроек считаются от корня дерева")
    parts = [part for part in text.split("/") if part not in ("", ".")]
    if ".." in parts:
        fail(f"путь {text!r} выходит из дерева (`..`)")
    if not parts:
        fail(f"пустой путь {raw!r}")
    return "/".join(parts)


def _as_int(raw: Any, key: Key, fail: Callable[[str], NoReturn]) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int):
        fail(f"ожидалось целое число, получено {raw!r}")
    if raw < key.minimum or (key.maximum is not None and raw > key.maximum):
        bound = f"от {key.minimum}" + (f" до {key.maximum}" if key.maximum is not None else "")
        fail(f"число {raw} вне границ ({bound})")
    return raw


def _as_reference(raw: Any, fail: Callable[[str], NoReturn]) -> Reference:
    if not isinstance(raw, str):
        fail(f"ожидалась ссылка строкой `<путь модуля>:<ИМЯ>`, получено {raw!r}")
    path, separator, attribute = raw.strip().partition(":")
    if not separator or not _ATTRIBUTE.match(attribute):
        fail(
            f"ссылка {raw!r} не вида `<путь модуля>:<ИМЯ>` — значение берётся из модуля дерева, "
            f"копия в настройках разошлась бы с ним молча (Н16)"
        )
    return Reference(_as_path(path, fail), attribute)


def _as_windows(raw: Any, fail: Callable[[str], NoReturn]) -> Mapping[str, int]:
    """Открытая таблица «модель → окно»: имена ключей проверке не подчиняются,
    значения — целые больше нуля."""
    if not isinstance(raw, dict):
        fail(f"ожидалась таблица «модель = окно в токенах», получено {raw!r}")
    table: dict[str, int] = {}
    for model, window in raw.items():
        if not isinstance(model, str) or not model.strip():
            fail(f"имя модели — непустая строка, получено {model!r}")
        if isinstance(window, bool) or not isinstance(window, int) or window <= 0:
            fail(f"окно модели {model!r}: ожидалось целое число токенов больше нуля, {window!r}")
        table[model.strip()] = window
    return MappingProxyType(dict(sorted(table.items())))


def _as_roles(
    raw: Any, address: str, fail_at: Callable[[str, str], NoReturn]
) -> Mapping[str, RoleConfig]:
    """Таблица ролей: ровно роли `ROLE_NAMES`, у каждой — ключи `ROLE_KEYS`.

    Пропущенная роль — ошибка, а не модель по умолчанию: модель роли задаёт
    владелец (Р9), и роль без строки в таблице запустилась бы на чём попало."""
    if not isinstance(raw, dict):
        fail_at(address, f"{address} — ожидалась таблица [{address}.<роль>], получено {raw!r}")
    roles: dict[str, RoleConfig] = {}
    for name, table in raw.items():
        where = f"{address}.{name}"
        if name not in ROLE_NAMES:
            fail_at(
                where, f"{where} — неизвестная роль {name!r}; известные: {', '.join(ROLE_NAMES)}"
            )
        if not isinstance(table, dict):
            fail_at(where, f"{where} — роль задаётся таблицей [{where}], получено {table!r}")
        roles[name] = _table_values(ROLE_KEYS, RoleConfig, table, where, fail_at)
    for name in ROLE_NAMES:
        if name not in roles:
            fail_at(
                address,
                f"{address}.{name} — роль {name!r} не задана; нужна таблица [{address}.{name}] "
                f"с ключами {', '.join(key.name for key in ROLE_KEYS)}",
            )
    return MappingProxyType({name: roles[name] for name in ROLE_NAMES})


_HEADER = re.compile(r"^\s*\[\[?\s*(?P<name>[^\]]+?)\s*\]\]?\s*(?:#.*)?$")
_ASSIGNMENT = re.compile(r"""^\s*(?P<key>[A-Za-z0-9_-]+|"[^"]*"|'[^']*')\s*=""")


def locations(text: str) -> dict[str, int]:
    """Номера строк по адресам `раздел.ключ` — для сообщений об ошибках.

    `tomllib` разбирает документ, но позиций не возвращает, а ошибка без строки
    заставляет искать ключ глазами. Разбор грубый и этого не скрывает: имя в
    кавычках с точкой внутри заголовка считается составным, продолжения
    многострочных значений не учитываются. Адреса не нашлось — ошибка называет
    только файл и ключ."""
    found: dict[str, int] = {}
    section = ""
    for number, line in enumerate(text.splitlines(), start=1):
        header = _HEADER.match(line)
        if header:
            section = ".".join(
                part.strip().strip("\"'") for part in header.group("name").split(".")
            )
            found.setdefault(section, number)
            continue
        assignment = _ASSIGNMENT.match(line)
        if assignment:
            key = assignment.group("key").strip("\"'")
            found.setdefault(f"{section}.{key}" if section else key, number)
    return found


def value_of(root: Path, reference: Reference) -> Any:
    """Значение имени, названного ссылкой, из модуля дерева.

    Модуль читается по пути (`importlib`), а не импортируется по имени пакета:
    настройки читают и хуки системным python, где пакетов проекта нет."""
    target = root.joinpath(*reference.path.split("/"))
    name = f"_harness_config_ref_{target.stem}"
    spec = importlib.util.spec_from_file_location(name, target)
    if spec is None or spec.loader is None:
        raise ConfigError(
            f"{CONFIG_RELATIVE}: ссылка {reference} — модуль {reference.path} не читается"
        )
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except FileNotFoundError as exc:
        raise ConfigError(
            f"{CONFIG_RELATIVE}: ссылка {reference} — файла {reference.path} нет в дереве"
        ) from exc
    if not hasattr(module, reference.attribute):
        raise ConfigError(
            f"{CONFIG_RELATIVE}: ссылка {reference} — в модуле {reference.path} нет имени "
            f"{reference.attribute}"
        )
    return getattr(module, reference.attribute)


# --- показ для человека --------------------------------------------------------------


def render(config: HarnessConfig) -> str:
    """Значения настроек строками; у путей — отметка «нет в дереве»."""
    lines = [f"настройки: {config.path}"]
    for section in SCHEMA:
        lines.append(f"[{section.name}] — {section.about}")
        values = getattr(config, section.name)
        if values is None:
            lines.append("  # раздела нет в файле настроек")
            continue
        for key in section.keys:
            value = getattr(values, key.name)
            shown = ", ".join(str(item) for item in value) if isinstance(value, tuple) else value
            if key.kind == WINDOWS:
                shown = ", ".join(f"{model} = {window}" for model, window in value.items())
            if key.kind == FLAG:
                shown = "true" if value else "false"
            if key.kind == ROLES:
                for name, role in value.items():
                    described = ", ".join(
                        f"{item.name} = {getattr(role, item.name)}" for item in ROLE_KEYS
                    )
                    lines.append(f"  {key.name}.{name}: {described}")
                continue
            note = ""
            if key.kind in (PATH, PATHS):
                absent = [
                    item
                    for item in ((value,) if key.kind == PATH else value)
                    if item and not (config.root / item).exists()
                ]
                note = "   # нет в дереве: " + ", ".join(absent) if absent else ""
            lines.append(f"  {key.name} = {shown}{note}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Настройки проекта для модулей харнесса")
    parser.add_argument("--root", default=str(ROOT), help="корень дерева проекта")
    args = parser.parse_args(argv)
    try:
        config = load(Path(args.root))
    except ConfigError as exc:
        print(str(exc))
        return 1
    print(render(config))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
