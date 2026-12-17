"""Настройки проекта `.harness/config.toml` читаются схемой, а не догадками (H-104).

Модули вехи M-Harness2 (доска, реестр решений, бюджет контекста) не вшивают
путей и имён Roomtie: харнесс выносится в публичный плагин (веха M-HarnessRepo,
`docs/harness-repo/architecture.md`), и каждое вшитое значение — строка работы
переноса. Проверяется три вещи:

* настройки Roomtie читаются, и названные в них пути — настоящие пути дерева
  (путь, которого ещё нет, назван карточкой, которая его заведёт);
* перечень ключей — один источник (`harness_config.SCHEMA`): поля классов
  разделов выводятся из схемы, обязательные ключи файл проекта задаёт, схема
  названа в docstring модуля (правило Н16);
* ошибки не глотаются (Н3): неизвестный раздел или ключ, абсолютный путь, `..`,
  не то число, отсутствующий файл — исключение с именем ключа и строкой, а не
  тихое умолчание на путях чужого проекта.

Образцы испорченных настроек собираются во временном каталоге из самой схемы:
минимальный годный файл не переписывается руками при каждом новом ключе
(урок Н16 — перечень полей не дублируется).
"""

from __future__ import annotations

import ast
import re
import sys
import tomllib
from dataclasses import fields, is_dataclass
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]


harness_config = tool("tools/harness_config.py")
check_handoff = tool("tools/check_handoff.py")

CONFIG = ROOT / harness_config.CONFIG_RELATIVE

PROJECT_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5")
"""Модели, встречавшиеся в `message.model` стенограмм проекта (сверено 3.12.2026,
`docs/harness2/architecture.md`, «Иерархия агентов»): без них таблица окон не
отвечает на вопрос о расходе контекста ни одной живой сессии."""

PATHS_NOT_IN_THE_TREE_YET = {
    ".harness/board-theme.css": "слой темы доски заводит H-114 (волна 3)",
    ".claude/board": "каталог доски под git не лежит: его создаёт хук при работе; "
    "внутри него — и файлы диспетчера 3.0 (аренды, пауза, живость, толчок — H-169)",
}
"""Пути настроек, которых в свежем дереве нет: у каждого названа причина.

Ключ — путь либо каталог: путь внутри него тоже не обязан существовать.
Проверка «путь существует» без этого списка либо краснела бы на волне 1, либо
не ловила бы опечатку вовсе."""


def _sample(key: Any) -> str:
    """Годное значение ключа для образца настроек — по виду из схемы."""
    if key.kind == harness_config.PATH:
        return '"docs/sample.md"'
    if key.kind == harness_config.PATHS:
        return '["docs/sample.md"]'
    if key.kind == harness_config.INTEGER:
        return str(key.minimum)
    if key.kind == harness_config.TEXT:
        return '"sample"'
    if key.kind == harness_config.REFERENCE:
        return '"tools/check_handoff.py:COMMIT_TASK_RE"'
    if key.kind == harness_config.WINDOWS:
        return '{ "model-x" = 1000 }'
    if key.kind == harness_config.FLAG:
        return "false"
    if key.kind == harness_config.CHOICE:
        return f'"{key.choices[0]}"'
    if key.kind == harness_config.ROLES:
        return _roles_inline()
    if key.kind == harness_config.INTEGERS:
        return f"[{key.minimum}]"
    raise AssertionError(f"вид ключа {key.kind!r} не покрыт образцом")


def _roles_inline(
    changes: dict[str, dict[str, str]] | None = None, drop: tuple[str, ...] = ()
) -> str:
    """Таблица ролей одной строкой TOML: каждая роль схемы с годными значениями.

    `changes` — роль и сырые значения ключей поверх годных (роль не из схемы
    добавляется), `drop` снимает роль. Перечень ролей и ключей — из схемы."""
    roles: dict[str, dict[str, str]] = {
        name: {key.name: _sample(key) for key in harness_config.ROLE_KEYS}
        for name in harness_config.ROLE_NAMES
        if name not in drop
    }
    for name, values in (changes or {}).items():
        roles.setdefault(name, {}).update(values)
    parts = [
        f"{name} = {{ " + ", ".join(f"{key} = {raw}" for key, raw in values.items()) + " }"
        for name, values in roles.items()
    ]
    return "{ " + ", ".join(parts) + " }"


def _minimal(extra: dict[str, str] | None = None, drop: tuple[str, ...] = ()) -> str:
    """Файл настроек с обязательными ключами схемы и правками сверх них.

    `extra` — адрес `раздел.ключ` (ключ пишется как в файле, с кавычками, если
    они нужны) и сырое значение TOML: им тесты и подменяют годное значение, и
    добавляют неизвестный ключ или раздел. `drop` снимает обязательный ключ.
    Перечень ключей не повторяется руками: он берётся из схемы (Н16)."""
    blocks: dict[str, dict[str, str]] = {}
    for section in harness_config.SCHEMA:
        values = {
            key.name: _sample(key)
            for key in section.keys
            if key.required and f"{section.name}.{key.name}" not in drop
        }
        if values:
            blocks[section.name] = values
    for address, raw in (extra or {}).items():
        name, _, key = address.rpartition(".")
        blocks.setdefault(name, {})[key] = raw
    body: list[str] = []
    for name, values in blocks.items():
        body.append(f"[{name}]")
        body.extend(f"{key} = {raw}" for key, raw in values.items())
        body.append("")
    return "\n".join(body)


def _write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / harness_config.CONFIG_RELATIVE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8", newline="\n")
    return tmp_path


# --- настройки Roomtie (критерий приёмки, строка 1) ----------------------------------


def test_project_config_loads_with_every_section() -> None:
    config = harness_config.load(ROOT)
    for section in harness_config.SCHEMA:
        assert getattr(config, section.name) is not None, section.name
    assert config.root == ROOT
    assert config.path == CONFIG


# --- один источник перечня ключей (контракт, п. 3; правило Н16) ----------------------


def test_project_config_sets_every_required_key() -> None:
    # По разобранному документу, а не по тексту: таблица ролей [harness3.roles.*]
    # пишется заголовками, строки `roles = ` в файле нет.
    document = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
    missing = [
        f"[{section.name}] {key.name}"
        for section in harness_config.SCHEMA
        for key in section.keys
        if key.required and key.name not in document.get(section.name, {})
    ]
    assert missing == [], f"обязательные ключи не заданы в настройках проекта: {missing}"


def test_section_classes_are_built_from_the_schema() -> None:
    config = harness_config.load(ROOT)
    assert [field.name for field in fields(config) if field.name not in ("root", "path")] == [
        section.name for section in harness_config.SCHEMA
    ]
    for section in harness_config.SCHEMA:
        values = getattr(config, section.name)
        assert is_dataclass(values), section.name
        assert [field.name for field in fields(values)] == [key.name for key in section.keys]


def test_docstring_names_every_key() -> None:
    # Справочник ключей и схема не разъезжаются: ключ, забытый в docstring,
    # следующий исполнитель ищет чтением кода (контракт H-104, п. 3).
    text = harness_config.__doc__ or ""
    for section in harness_config.SCHEMA:
        assert section.name in text, section.name
        for key in section.keys:
            assert key.name in text, f"{section.name}.{key.name}"


# --- таблица окон моделей (критерий приёмки, строка 4) -------------------------------


def test_unknown_model_has_no_window_instead_of_a_guess() -> None:
    config = harness_config.load(ROOT)
    assert config.window_for("claude-unknown-9-9") is None


SOURCE_RE = re.compile(r"docs\.claude\.com|документаци", re.IGNORECASE)
DATE_RE = re.compile(r"\d{1,2}\.\d{1,2}\.\d{4}|\d{4}-\d{2}-\d{2}")


# --- ошибки вместо тихих умолчаний (критерий приёмки, строки 2 и 3) ------------------


def test_unknown_section_names_itself_and_the_line(tmp_path: Path) -> None:
    root = _write(tmp_path, _minimal({"zones.product": '"ask"'}))
    with pytest.raises(harness_config.ConfigError) as info:
        harness_config.load(root)
    message = str(info.value)
    assert "zones" in message
    assert re.search(r"config\.toml:\d+", message), message


def test_path_out_of_the_tree_is_refused(tmp_path: Path) -> None:
    root = _write(tmp_path, _minimal({"docs.roadmap": '"../other/roadmap.md"'}))
    with pytest.raises(harness_config.ConfigError) as info:
        harness_config.load(root)
    assert "docs.roadmap" in str(info.value)


def test_missing_required_key_names_the_key(tmp_path: Path) -> None:
    root = _write(tmp_path, _minimal(drop=("git.implementation_commit",)))
    with pytest.raises(harness_config.ConfigError) as info:
        harness_config.load(root)
    assert "implementation_commit" in str(info.value)


# --- ссылка вместо копии признака коммита реализации (контракт, п. 1; Н16) -----------


# --- модуль импортируют хуки системным python (контракт, п. 4) -----------------------


def test_module_imports_only_stdlib() -> None:
    source = (ROOT / "tools" / "harness_config.py").read_text(encoding="utf-8")
    roots: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    outside = sorted(roots - set(sys.stdlib_module_names))
    assert outside == [], f"модуль читают хуки системным python: {outside} вне stdlib"


# --- настройки 3.0: роли, модели, пределы, места проверок (H-155) -------------------

CURRENT_EXECUTOR_MODEL = "claude-opus-5-5"
"""Модель нынешнего исполнителя — программиста 3.0 (решение владельца 9.12.2026,
Р9: «программист — как сейчас», без слова владельца не меняется). Исполнители
`/wave` и агент `harness` модели не задают и наследуют её у сессии координатора;
в 40 последних стенограммах субагентов проекта на 9.12.2026 (`message.model`)
нет другой модели, кроме `claude-opus-5-5`."""

ROLE_EXPECTATIONS = {
    # роль: (семейство модели, вид процесса, режим разрешений)
    "product": ("opus", "interactive", "acceptEdits"),
    "teamlead": ("opus", "headless", "auto"),
    "programmer": ("opus", "subagent", "auto"),
    "tester": ("sonnet", "headless", "auto"),
    "scm": ("sonnet", "headless", "auto"),
}
"""Таблица ролей проекта `docs/harness3/architecture.md` («Роли», Р9).

Продакт — интерактивная сессия владельца, её режим — `defaultMode` сессий
владельца (`.claude/settings.json`, ответ на Q-500); прочие роли запускает
диспетчер `claude -p --permission-mode auto` (ADR-0059), программист —
субагент с `permissionMode: auto` роли (H-127)."""

SLOT_KEYS = ("max_teamleads",)
WORKER_KEYS = ("verify_full_workers", "verify_short_workers", "verify_worker_ceiling")
"""Числа процессов мест проверок (H-167): `0` — все логические процессоры."""


def _harness3_error(tmp_path: Path, extra: dict[str, str]) -> str:
    root = _write(tmp_path, _minimal(extra))
    with pytest.raises(harness_config.ConfigError) as info:
        harness_config.load(root)
    return str(info.value)


def test_role_table_matches_the_owner_decision() -> None:
    config = harness_config.load(ROOT)
    assert tuple(config.harness3_settings().roles) == harness_config.ROLE_NAMES
    assert set(ROLE_EXPECTATIONS) == set(harness_config.ROLE_NAMES)
    for name, (family, process, mode) in ROLE_EXPECTATIONS.items():
        role = config.role(name)
        assert family in role.model, f"{name}: {role.model}"
        assert role.process == process, name
        assert role.permission_mode == mode, name
    assert config.model_for("programmer") == CURRENT_EXECUTOR_MODEL


@pytest.mark.parametrize("key", SLOT_KEYS)
@pytest.mark.parametrize("value", ["0"])
def test_slots_below_one_are_an_error_with_the_key(tmp_path: Path, key: str, value: str) -> None:
    message = _harness3_error(tmp_path, {f"harness3.{key}": value})
    assert f"harness3.{key}" in message


def test_env_retry_minutes_is_a_non_empty_list_of_minutes(tmp_path: Path) -> None:
    # Паузы повтора по среде (H-194): список целых от 1; пустой или с нулём — ошибка с ключом.
    root = _write(tmp_path, _minimal({"harness3.env_retry_minutes": "[2, 7]"}))
    assert harness_config.load(root).harness3_settings().env_retry_minutes == (2, 7)
    assert harness_config.load(ROOT).harness3_settings().env_retry_minutes == (1, 5, 15, 30)
    for raw in ("[]", "[0]", "5"):
        assert "harness3.env_retry_minutes" in _harness3_error(
            tmp_path, {"harness3.env_retry_minutes": raw}
        )


def test_tree_without_harness3_loads_but_refuses_role_access(tmp_path: Path) -> None:
    # Деревья и тесты 2.0 раздела не знают и читаются; роль без раздела —
    # ошибка с его именем, а не модель по умолчанию (Н3, Р9).
    section = harness_config.SECTIONS["harness3"]
    body = _minimal(drop=tuple(f"harness3.{key.name}" for key in section.keys))
    assert "[harness3]" not in body
    config = harness_config.load(_write(tmp_path, body))
    assert config.harness3 is None
    with pytest.raises(harness_config.ConfigError) as info:
        config.model_for("product")
    assert "[harness3]" in str(info.value)


PROJECT_NAMES = ("roomtie", "interiordesign", "interior", "claude-opus", "claude-sonnet")
"""Имена проекта и его модели: код настроек — для плагина (Р11), значения
проекта живут только в `.harness/config.toml`."""

PROJECT_PATHS = ("product/", "docs/", "src/", "schemas/")
