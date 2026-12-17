"""Пересчёт эталонов разбора в соглашение «`y` растёт вверх» (ADR-0027, T-070).

Эталоны `fixtures/plans/expected/plan-01*.json` и спецификация пиктограмм
были сняты в координатах pdfplumber: начало — левый верхний угол рамки, `y`
вниз по листу. Соглашение сцены — `y` вверх (ADR-0027). Пересчёт одной
формулой `y' = H − y`, где `H` — высота рамки листа в целых сантиметрах,
та же, что считает разбор (`_frame_height_cm`): высоту скрипт берёт из
разбора плана, поэтому нужен `INTERIOR_DATA_DIR`.

Что меняется в документе эталона оболочки:

* `walls[].a/b.y`, `rooms[].polygon[].y`, `rooms[].label_anchor.y`,
  `utilities[].center_cm.y` — `H − y`; `utilities[].box_cm.y` — `H − y − h`
  (левый нижний угол габарита в новой системе);
* концы стены переставляются так, чтобы `a` остался лексикографически
  меньшим по `(y, x)` — соглашение разбора, по которому тесты прикладывают
  `offset` эталона к распарсенной стене; у вертикальных стен это меняет `a`
  и `b` местами, и `offset` их проёмов пересчитывается: `length − offset −
  width`. Середина проёма на осевой при этом зеркалится вместе со стеной;
* раздел `coordinates` переписывается на новое соглашение с номером ADR и
  `frame_height_cm`.

Эталон мест: `slots[].pos.y` → `H − y`; спецификация пиктограмм:
`pictograms[].center[1]` → `H − y`. Числа руками не правятся (F-052):
преобразование обратимо (`mirror(mirror(doc)) == doc`), что проверяет
`tests/harness/test_mirror_expected.py`.

Запуск:

    python tools/mirror_expected.py --plan plan-01            # пересчитать файлы
    python tools/mirror_expected.py --plan plan-01 --height 728   # H руками, без PDF
    python tools/mirror_expected.py --plan plan-01 --dry-run  # только таблица замен

Таблица замен центров печатается всегда — по ней правятся литералы центров в
тестах (`tests/adapters/test_plan_parser_slots.py`).
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures"
EXPECTED = FIXTURES / "plans" / "expected"
MANIFEST = FIXTURES / "plans" / "manifest.json"

sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))
from _write import write_text_lf  # noqa: E402

COORDINATES_UP: dict[str, str] = {
    "origin": "внешний нижний левый угол контура наружных стен на листе (ADR-0027)",
    "x": "вправо по листу",
    "y": "вверх по листу",
}


def mirror_shell(doc: dict[str, Any], height: int) -> dict[str, Any]:
    """Эталон оболочки в зеркале по `y`; `coordinates` — новое соглашение."""
    out = copy.deepcopy(doc)
    swapped: dict[str, int] = {}
    for wall in out.get("walls", []):
        for end in ("a", "b"):
            wall[end]["y"] = height - int(wall[end]["y"])
        a, b = wall["a"], wall["b"]
        if (int(a["y"]), int(a["x"])) > (int(b["y"]), int(b["x"])):
            wall["a"], wall["b"] = b, a
            swapped[str(wall["id"])] = abs(int(b["y"]) - int(a["y"])) + abs(
                int(b["x"]) - int(a["x"])
            )
    for opening in out.get("openings", []):
        length = swapped.get(str(opening["wall"]))
        if length is not None:
            opening["offset"] = length - int(opening["offset"]) - int(opening["width"])
    for room in out.get("rooms", []):
        for point in room.get("polygon", []):
            point["y"] = height - int(point["y"])
        anchor = room.get("label_anchor")
        if isinstance(anchor, dict) and "y" in anchor:
            anchor["y"] = height - int(anchor["y"])
    for utility in out.get("utilities", []):
        box = utility.get("box_cm")
        if isinstance(box, dict):
            box["y"] = height - int(box["y"]) - int(box["h"])
        center = utility.get("center_cm")
        if isinstance(center, dict):
            center["y"] = height - int(center["y"])
    coordinates = dict(out.get("coordinates", {}))
    note = coordinates.get("note")
    coordinates = {**COORDINATES_UP, "frame_height_cm": height}
    if note:
        coordinates["note"] = note
    out["coordinates"] = coordinates
    return out


def mirror_slots(doc: dict[str, Any], height: int) -> dict[str, Any]:
    out = copy.deepcopy(doc)
    for slot in out.get("slots", []):
        slot["pos"]["y"] = height - int(slot["pos"]["y"])
    out["coordinates"] = {**COORDINATES_UP, "frame_height_cm": height}
    return out


def mirror_pictograms(doc: dict[str, Any], height: int) -> dict[str, Any]:
    out = copy.deepcopy(doc)
    for row in out.get("pictograms", []):
        x, y = row["center"]
        row["center"] = [x, height - int(y)]
    out["coordinates"] = {**COORDINATES_UP, "frame_height_cm": height}
    return out


def center_table(slots_doc: dict[str, Any], height: int) -> list[tuple[str, int, int, int]]:
    """Таблица замен для литералов тестов: (место, x, y_старый, y_новый)."""
    return [
        (
            str(slot["id"]),
            int(slot["pos"]["x"]),
            int(slot["pos"]["y"]),
            height - int(slot["pos"]["y"]),
        )
        for slot in slots_doc.get("slots", [])
    ]


def frame_height_from_plan(plan_id: str, base_sheet: int) -> int:
    """Высота рамки базового листа из разбора — та же, что пишет разбор в сцену."""
    raw = os.environ.get("INTERIOR_DATA_DIR", "").strip()
    if not raw:
        raise SystemExit(
            "INTERIOR_DATA_DIR не задан: высоту рамки взять неоткуда, укажите --height"
        )
    path = Path(raw) / "plans" / f"{plan_id}.pdf"
    if not path.is_file():
        raise SystemExit(f"плана {path} нет: укажите --height")
    from interior.adapters.plan_parser_pdfplumber import PdfPlumberPlanParser
    from interior.domain.plan_source import PlanFormat, PlanSource

    source = PlanSource(path=path, declared_format=PlanFormat.REMPLANNER_PDF, origin_id=plan_id)
    parser = PdfPlumberPlanParser()
    base = parser.sheets(source)[base_sheet - 1]
    index = parser._set_index(source, base)  # служебный индекс разбора: та же высота, что в сцене
    return int(index.height_cm)


def _manifest_record(plan_id: str) -> dict[str, Any]:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for plan in data["plans"]:
        if plan["id"] == plan_id:
            record: dict[str, Any] = plan
            return record
    raise SystemExit(f"план {plan_id} не объявлен в манифесте")


def _write(path: Path, doc: dict[str, Any]) -> None:
    write_text_lf(path, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--plan", required=True, help="идентификатор плана из манифеста")
    parser.add_argument(
        "--height", type=int, default=None, help="высота рамки в см; без неё — из разбора"
    )
    parser.add_argument("--dry-run", action="store_true", help="не писать файлы, только таблицу")
    args = parser.parse_args(argv)

    record = _manifest_record(args.plan)
    height = (
        args.height
        if args.height is not None
        else frame_height_from_plan(args.plan, int(record["base_sheet"]))
    )
    touched: list[Path] = []
    for entry in record.get("expected", []):
        path = FIXTURES / str(entry["file"])
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("coordinates", {}).get("y") == COORDINATES_UP["y"]:
            print(f"{path.name}: уже в соглашении «y вверх», пропущен")
            continue
        if not args.dry_run:
            _write(path, mirror_shell(doc, height))
        touched.append(path)
    slots_entry = record.get("expected_slots")
    table: list[tuple[str, int, int, int]] = []
    if slots_entry:
        path = FIXTURES / str(slots_entry["file"])
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("coordinates", {}).get("y") == COORDINATES_UP["y"]:
            print(f"{path.name}: уже в соглашении «y вверх», пропущен")
        else:
            table = center_table(doc, height)
            if not args.dry_run:
                _write(path, mirror_slots(doc, height))
            touched.append(path)
    for spec in sorted(EXPECTED.glob("pictograms-*.json")):
        doc = json.loads(spec.read_text(encoding="utf-8"))
        rows = [row for row in doc.get("pictograms", []) if row.get("plan") == args.plan]
        if not rows:
            continue
        if doc.get("coordinates", {}).get("y") == COORDINATES_UP["y"]:
            print(f"{spec.name}: уже в соглашении «y вверх», пропущен")
            continue
        if not args.dry_run:
            _write(spec, mirror_pictograms(doc, height))
        touched.append(spec)

    print(f"высота рамки H = {height} см; y' = {height} − y")
    for path in touched:
        print(("[dry-run] " if args.dry_run else "записан ") + str(path.relative_to(ROOT)))
    if table:
        print("замены центров мест (id, x, y было → стало):")
        for slot_id, x, old, new in table:
            print(f"  {slot_id}: ({x}, {old}) → ({x}, {new})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
