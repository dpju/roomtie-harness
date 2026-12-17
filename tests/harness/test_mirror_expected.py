"""Пересчёт эталонов в соглашение «`y` вверх» (`tools/mirror_expected.py`, ADR-0027, T-070).

Без данных заказчика: синтетический документ. Проверяется, что преобразование
обратимо, что проёмы не теряют положения на стене, а коммуникации — габарита.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]


H = 300

SHELL_DOC: dict[str, Any] = {
    "coordinates": {
        "origin": "верх",
        "x": "вправо",
        "y": "вниз по листу",
        "note": "север не указан",
    },
    "walls": [
        {"id": "W01", "a": {"x": 0, "y": 20}, "b": {"x": 0, "y": 280}, "thickness": 15},
        {"id": "W02", "a": {"x": 0, "y": 20}, "b": {"x": 400, "y": 20}, "thickness": 40},
    ],
    "openings": [{"id": "O1", "wall": "W01", "kind": "door", "offset": 60, "width": 90}],
    "rooms": [
        {
            "id": "R1",
            "polygon": [
                {"x": 8, "y": 40},
                {"x": 392, "y": 40},
                {"x": 392, "y": 272},
                {"x": 8, "y": 272},
            ],
            "label_anchor": {"x": 200, "y": 150},
        }
    ],
    "utilities": [
        {
            "id": "U01",
            "box_cm": {"x": 97, "y": 200, "w": 15, "h": 15},
            "center_cm": {"x": 104, "y": 207},
        }
    ],
}


def _midpoint(wall: dict[str, Any], offset: float, width: float) -> tuple[float, float]:
    ax, ay, bx, by = wall["a"]["x"], wall["a"]["y"], wall["b"]["x"], wall["b"]["y"]
    length = ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5
    along = (offset + width / 2) / length
    return (ax + (bx - ax) * along, ay + (by - ay) * along)


def test_mirror_is_an_involution_up_to_coordinates_note() -> None:
    mirror = tool("tools/mirror_expected.py")
    once = mirror.mirror_shell(SHELL_DOC, H)
    twice = mirror.mirror_shell(once, H)
    for key in ("walls", "openings", "rooms", "utilities"):
        assert twice[key] == SHELL_DOC[key], key
    assert once["coordinates"]["y"] == "вверх по листу"
    assert once["coordinates"]["frame_height_cm"] == H
    assert once["coordinates"]["note"] == "север не указан", "примечание эталона сохраняется"


def test_opening_midpoint_is_mirrored_with_its_wall() -> None:
    """Вертикальная стена: концы переставлены (`a` — меньший по `(y, x)`, как у разбора),
    `offset` пересчитан, середина проёма на осевой — в зеркале исходной."""
    mirror = tool("tools/mirror_expected.py")
    once = mirror.mirror_shell(SHELL_DOC, H)
    wall_before = SHELL_DOC["walls"][0]
    wall_after = once["walls"][0]
    assert (wall_after["a"]["y"], wall_after["a"]["x"]) <= (
        wall_after["b"]["y"],
        wall_after["b"]["x"],
    )
    assert wall_after["a"] == {"x": 0, "y": H - 280} and wall_after["b"] == {"x": 0, "y": H - 20}
    opening = once["openings"][0]
    assert opening["offset"] == 260 - 60 - 90 and opening["width"] == 90
    x_before, y_before = _midpoint(wall_before, 60, 90)
    x_after, y_after = _midpoint(wall_after, opening["offset"], opening["width"])
    assert (x_after, y_after) == (x_before, H - y_before)
    horizontal = once["walls"][1]
    assert horizontal["a"] == {"x": 0, "y": H - 20} and horizontal["b"] == {"x": 400, "y": H - 20}


def test_utility_box_keeps_its_size_and_mirrors_its_center() -> None:
    mirror = tool("tools/mirror_expected.py")
    once = mirror.mirror_shell(SHELL_DOC, H)
    box = once["utilities"][0]["box_cm"]
    center = once["utilities"][0]["center_cm"]
    assert (box["w"], box["h"]) == (15, 15)
    assert box["y"] == H - 200 - 15 and center["y"] == H - 207
    assert box["y"] <= center["y"] <= box["y"] + box["h"], "центр внутри габарита после зеркала"


def test_slots_and_pictograms_mirror_their_centers() -> None:
    mirror = tool("tools/mirror_expected.py")
    slots = {
        "slots": [{"id": "S04_01", "pos": {"x": 194, "y": 48}, "size": {"width": 250, "depth": 13}}]
    }
    mirrored = mirror.mirror_slots(slots, H)
    assert mirrored["slots"][0]["pos"] == {"x": 194, "y": H - 48}
    assert mirror.mirror_slots(mirrored, H)["slots"] == slots["slots"]
    spec = {"pictograms": [{"key": "bed", "plan": "plan-01", "center": [530, 303]}]}
    assert mirror.mirror_pictograms(spec, H)["pictograms"][0]["center"] == [530, H - 303]
    assert mirror.center_table(slots, H) == [("S04_01", 194, 48, H - 48)]


def test_rewritten_references_are_lf_on_any_platform(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Эталоны лежат под git с `eol=lf`; `write_text` без `newline` на Windows
    писал CRLF (F-083, H-039) — здесь подложное дерево фикстур и `--height`,
    чтобы не нужен был разбор плана."""
    mirror = tool("tools/mirror_expected.py")
    fixtures = tmp_path / "fixtures"
    expected = fixtures / "plans" / "expected"
    expected.mkdir(parents=True)
    manifest = {
        "plans": [
            {
                "id": "plan-x",
                "base_sheet": 1,
                "expected": [{"file": "plans/expected/plan-x.json"}],
                "expected_slots": {"file": "plans/expected/plan-x-slots.json"},
            }
        ]
    }
    (fixtures / "plans" / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (expected / "plan-x.json").write_text(json.dumps(SHELL_DOC), encoding="utf-8")
    slots = {"slots": [{"id": "S01", "pos": {"x": 1, "y": 2}, "size": {"width": 3, "depth": 4}}]}
    (expected / "plan-x-slots.json").write_text(json.dumps(slots), encoding="utf-8")
    spec = {"pictograms": [{"key": "bed", "plan": "plan-x", "center": [5, 6]}]}
    (expected / "pictograms-x.json").write_text(json.dumps(spec), encoding="utf-8")
    monkeypatch.setattr(mirror, "ROOT", tmp_path)
    monkeypatch.setattr(mirror, "FIXTURES", fixtures)
    monkeypatch.setattr(mirror, "EXPECTED", expected)
    monkeypatch.setattr(mirror, "MANIFEST", fixtures / "plans" / "manifest.json")
    assert mirror.main(["--plan", "plan-x", "--height", str(H)]) == 0
    for name in ("plan-x.json", "plan-x-slots.json", "pictograms-x.json"):
        data = (expected / name).read_bytes()
        assert b"\r\n" not in data, f"{name}: CRLF в эталоне"
        assert data.endswith(b"\n") and b"\n" in data[:-1], f"{name}: не переформатирован"
        assert json.loads(data)["coordinates"]["frame_height_cm"] == H
