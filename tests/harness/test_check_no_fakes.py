"""Правило слоёв для веб-каркаса: `interfaces/api` вправе, остальные — нет (H-030).

ADR-0034 разместил HTTP-сервис на FastAPI в подпакете `interfaces/api`.
Правило Н9 для слоя `interfaces` прежде было «только pydantic и stdlib», и
проверка `tools/check_no_fakes.py` не отличала подпакет от остального слоя.
Здесь закреплено: каркас разрешён ровно в `interfaces/api/**`; в ядре и в
остальном `interfaces` (`cli.py`, `web.py`) он — ошибка Н9, и ошибка называет,
где каркас разрешён и каким решением.

Подпакета `interfaces/api` в коде ещё нет (его создаёт T-098) — проверка
прогоняется на подложных путях под `src/interior/`, как у соседних тестов.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_ROOT = ROOT / "src" / "interior"


checker = tool("tools/check_no_fakes.py")

WEB_FRAMEWORK_MODULES = {"fastapi", "starlette", "uvicorn", "jinja2"}
"""Ожидаемый перечень из контракта карточки H-030 и пункта 2 ADR-0034."""

PENDING_IN_EXTRA: set[str] = set()
"""Модули перечня, которых в extra `service` ещё нет.

Было `{"jinja2"}` до карточки T-098: она добавила `jinja2` в extra вместе с
подпакетом `interfaces/api`, и расхождение закрыто. Новый модуль каркаса в
перечне без пакета в extra снова покрасит
`test_web_framework_modules_come_from_service_extra`."""


def _tree(source: str) -> ast.Module:
    return ast.parse(source)


def _n9(findings: list[Any]) -> list[Any]:
    return [finding for finding in findings if finding.rule == "Н9"]


def test_constant_matches_adr_0034() -> None:
    assert set(checker.WEB_FRAMEWORK_MODULES) == WEB_FRAMEWORK_MODULES


@pytest.mark.parametrize("module", sorted(WEB_FRAMEWORK_MODULES))
@pytest.mark.parametrize("relative", ["x.py"])
def test_interfaces_api_may_import_web_framework(module: str, relative: str) -> None:
    path = PACKAGE_ROOT / "interfaces" / "api" / relative
    assert checker.check_imports(path, _tree(f"import {module}\n")) == []


@pytest.mark.parametrize("layer", sorted(checker.CORE_LAYERS - {"interfaces"}))
def test_web_framework_in_core_caught_and_points_to_api(layer: str) -> None:
    path = PACKAGE_ROOT / layer / "x.py"
    found = _n9(checker.check_imports(path, _tree("import fastapi\n")))
    assert len(found) == 1, found
    assert "interfaces/api" in found[0].message
    assert "ADR-0034" in found[0].message


@pytest.mark.parametrize("relative", ["cli.py"])
def test_web_framework_outside_api_subpackage_caught(relative: str) -> None:
    """Остальной `interfaces` — по-прежнему pydantic и stdlib; похожее имя
    подпакета (`apix`) правом не наделяет."""
    path = PACKAGE_ROOT / "interfaces" / relative
    found = _n9(checker.check_imports(path, _tree("import fastapi\n")))
    assert len(found) == 1, found
    assert "interfaces/api" in found[0].message
    assert "ADR-0034" in found[0].message


# F-111: правило Н10 — «только stdlib и bpy» (CLAUDE.md, ENGINEERING_RULES), а
# проверка пропускала только stdlib: первый скрипт рендера с `import bpy` краснил
# verify. Разрешено ровно `bpy` — `mathutils` и прочее из Blender правило не называет.


@pytest.mark.parametrize("source", ["import bpy\n"])
def test_blender_scripts_may_import_bpy(source: str) -> None:
    path = PACKAGE_ROOT / "render" / "blender" / "x.py"
    assert checker.check_imports(path, _tree(source)) == []


def test_core_third_party_still_only_pydantic() -> None:
    """Разрешение каркаса не расширило перечень зависимостей ядра."""
    assert set(checker.CORE_THIRD_PARTY) == {"pydantic"}
    assert not (set(checker.WEB_FRAMEWORK_MODULES) & checker.CORE_THIRD_PARTY)
