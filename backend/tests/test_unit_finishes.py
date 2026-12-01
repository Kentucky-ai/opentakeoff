"""Unit finish plans (unit_finishes.py): a floor plan that prints only unit TYPES in each unit, whose floors are given on
each type's own finish plan sheet. Fictional fixture: an apartment set with GARDEN ONE BED (GOB) and TWO BED LOFT (TBL)
units, floor LV 07X over base VB 03X, the accessible unit's bath TL 02X over VB 04X."""
import json

from shapely.geometry import Polygon

import floor_auto
import main
import plan_index
import unit_finishes
from test_floor_model import env, ws, SHEET, HDR, fc  # noqa: F401  (fixtures)

H = 0.0116          # title lettering height (page fraction)
h = 0.0044          # code lettering height


def word(text, x0, y0, hh=h, w=None):
    w = w if w is not None else 0.006 * max(1, len(text)) * hh / 0.0116 * 2.6
    return {"text": text, "bbox": [x0, y0, x0 + w, y0 + hh]}


def code(prefix, num, x, y):
    """A code printed as two words, "LV" "07X", the way CAD exports a code with a space."""
    return [word(prefix, x, y, w=0.004), word(num, x + 0.0045, y, w=0.005)]


def plan_page(title_above: list[str], stacks: list[tuple], same_line: list[str] = ()):
    """A unit finish plan page: its view title (the words above FINISH PLAN), the floor / base stacks on it, and an
    elevation title that is not a finish plan."""
    out = []
    x = 0.50
    for t in title_above:
        out.append(word(t, x, 0.450, H, w=0.008 * len(t)))
        x += 0.008 * len(t) + 0.003
    out += [word("FINISH", 0.50, 0.462, H, w=0.027), word("PLAN", 0.53, 0.462, H, w=0.022)]
    x = 0.556
    for t in same_line:
        out.append(word(t, x, 0.462, H, w=0.008 * len(t)))
        x += 0.008 * len(t) + 0.003
    out += [word("BED", 0.10, 0.675, H, w=0.017), word("WALL", 0.12, 0.675, H, w=0.023), word("ELEVATION", 0.15, 0.675, H, w=0.047)]
    for (fp, fn), (bp, bn), (x, y) in stacks:
        out += code(fp, fn, x, y) + code(bp, bn, x, y + 0.0068)
    out += code("PT", "01X", 0.08, 0.54)       # wall paint on an elevation: never a floor
    return out


PAGES = {
    "set.pdf#31": plan_page(["GARDEN", "ONE", "BED"], [(("LV", "07X"), ("VB", "03X"), (0.55, 0.13)),
                                                      (("LV", "07X"), ("VB", "03X"), (0.52, 0.26))]),
    "set.pdf#32": plan_page(["TBL"], [(("LV", "07X"), ("VB", "03X"), (0.55, 0.15))]),
    "set.pdf#33": plan_page(["GOB", "ACC"], [(("LV", "07X"), ("VB", "03X"), (0.42, 0.24)),
                                             (("TL", "02X"), ("VB", "04X"), (0.47, 0.12))]),
    # a whole-floor finish plan: it keys rooms, not a unit type
    "set.pdf#34": plan_page(["SECOND"], [(("CP", "01X"), ("VB", "03X"), (0.3, 0.3))], same_line=["FLOOR"]),
}


def test_unit_plans_read_each_type_its_floor_and_base():
    plans = {p["key"]: p for p in unit_finishes.unit_plans(PAGES)}
    assert set(plans) == {"set.pdf#31", "set.pdf#32", "set.pdf#33"}
    gob = plans["set.pdf#31"]
    assert gob["floor"] == "LV07X" and gob["base"] == "VB03X" and gob["abbrevs"] >= {"GOB"} and not gob["mods"]
    acc = plans["set.pdf#33"]
    # the accessible bath's tile ties the unit's floor 1-1: the code most unit plans carry wins, the tile is listed
    assert acc["mods"] == {"acc"} and acc["floor"] == "LV07X" and acc["others"] == ["TL02X"]
    assert plans["set.pdf#32"]["abbrevs"] == {"TBL"}


def test_unit_labels_and_their_modifiers_match_the_right_plan():
    plans = unit_finishes.unit_plans(PAGES)
    plan_words = [word("GOB", 0.20, 0.47, 0.0058, w=0.009),
                  word("H.C.", 0.30, 0.464, 0.0058, w=0.008), word("GOB", 0.30, 0.47, 0.0058, w=0.009),
                  word("TBLS", 0.40, 0.47, 0.0058, w=0.012),          # one letter more than the plan's own abbreviation
                  word("TBL-C", 0.50, 0.47, 0.0058, w=0.014),
                  word("CORR.", 0.60, 0.47, 0.0058, w=0.013), word("HSK", 0.70, 0.47, 0.0058, w=0.009),
                  word("101", 0.80, 0.47, 0.0058, w=0.009)]
    labels = unit_finishes.unit_labels(plan_words, plans)
    assert [(lab["text"], sorted(lab["mods"])) for lab in labels] == [
        ("GOB", []), ("GOB", ["acc"]), ("TBLS", []), ("TBL-C", ["conn"])]
    keys = [unit_finishes.match(lab, plans)["key"] for lab in labels]
    assert keys == ["set.pdf#31", "set.pdf#33", "set.pdf#32", "set.pdf#32"]


def test_room_units_books_rooms_by_their_label_and_flags_two_types_in_one_outline():
    plans = unit_finishes.unit_plans(PAGES)
    # a fourth type with another floor, so one outline holding two types is a conflict
    plans.append({"key": "set.pdf#35", "title": "STUDIO", "core": ["STUDIO"], "abbrevs": {"STU"}, "mods": set(),
                  "floor": "CP09X", "base": "VB03X", "others": []})
    words = [word("GOB", 0.20, 0.20, 0.0058, w=0.009), word("TBL", 0.60, 0.20, 0.0058, w=0.009),
             word("GOB", 0.20, 0.60, 0.0058, w=0.009), word("STU", 0.25, 0.60, 0.0058, w=0.009)]
    rooms = {"a": Polygon([(0.1, 0.1), (0.3, 0.1), (0.3, 0.3), (0.1, 0.3)]),
             "b": Polygon([(0.5, 0.1), (0.7, 0.1), (0.7, 0.3), (0.5, 0.3)]),
             "c": Polygon([(0.1, 0.5), (0.4, 0.5), (0.4, 0.7), (0.1, 0.7)]),
             "bath": Polygon([(0.3, 0.1), (0.4, 0.1), (0.4, 0.2), (0.3, 0.2)])}
    got = unit_finishes.room_units(rooms, words, plans)
    assert got["a"]["code"] == "LV07X" and got["a"]["base"] == "VB03X" and got["a"]["unit"] == "GOB"
    assert got["b"]["code"] == "LV07X"
    assert "conflict" in got["c"] and "bath" not in got


SQ = [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3], [0.1, 0.3], [0.1, 0.1]]           # the unit, its label inside
BATH = [[0.4, 0.1], [0.5, 0.1], [0.5, 0.2], [0.4, 0.2], [0.4, 0.1]]         # opens off the unit, no label
CORR = [[0.1, 0.3], [0.9, 0.3], [0.9, 0.5], [0.1, 0.5], [0.1, 0.3]]         # the corridor every unit opens onto


def test_floor_takeoff_books_unit_rooms_from_their_finish_plan_and_never_carries_them_into_the_corridor(env, monkeypatch):
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {"tables": [], "rooms": []})
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQ], [BATH], [CORR])}

    def units(pid, sheet, cids):
        geo = main._floor_takeoff_geometry(pid, cids)
        unit = next(c for c in cids if abs(geo[c].bounds[0] - 0.1) < 1e-6 and abs(geo[c].bounds[3] - 0.3) < 1e-6)
        return {unit: {"code": "LV07X", "base": "VB03X", "unit": "H.C. GOB", "plan": "set.pdf#33", "title": "GOB ACC",
                       "others": ["TL02X"]}}
    monkeypatch.setattr(main, "_unit_finish_rooms", units)
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR).json()
    by = {p["finish"]: p["rooms"] for p in out["proposed"]}
    assert "LV07X" in out["conditions_created"]
    assert by["LV07X"][0] == "H.C. GOB (LV07X, GOB ACC finish plan)" and len(by["LV07X"]) == 2    # the unit and its bath
    assert by.get("UNASSIGNED FLOOR") == ["untagged"]                                         # the corridor: not carried
    assert any("TL02X" in n.get("why", "") for n in out["needs_you"])
    doc = json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    stamped = [s for s in doc["shapes"] if ((s.get("origin") or {}).get("read") or {}).get("method") == "unit_finish_plan"]
    assert len(stamped) == 1 and stamped[0]["origin"]["read"]["base"] == "VB03X"

    # base follows the plan's stack: the stamped unit and the bath that carried its floor both get VB03X
    codes = floor_auto.room_base_codes(root / "p1", {"tables": [], "rooms": []}, doc, SHEET)
    codes.pop("_skipped")
    lv = {c["id"] for c in doc["conditions"] if c.get("finish_tag") == "LV07X"}
    lv_shapes = [s["id"] for s in doc["shapes"] if s.get("condition_id") in lv]
    assert len(lv_shapes) == 2 and all(codes[i]["code"] == "VB03X" for i in lv_shapes)


def test_the_one_base_the_legend_lists_is_carried_into_rooms_nothing_else_gives_a_base(env):
    """No schedule, no callout, no note, no unit plan: the set's only base (RB-1 in its finish legend) runs round every
    floor room, flagged carried so the reply asks to confirm it; two base codes in the legend carry nothing."""
    client, root, calls = env
    legend = {"kind": "reference", "title": {"text": "FINISH LEGEND"}, "rows": [
        {"key": "RB-1", "cells": {"DESCRIPTION": {"text": "4\" RUBBER COVE BASE"}}},
        {"key": "LVT-1", "cells": {"DESCRIPTION": {"text": "LUXURY VINYL TILE"}}}]}
    ann = {"conditions": [{"id": "c1", "finish_tag": "LVT-1"}],
           "shapes": [{"id": "s1", "sheet_id": SHEET, "condition_id": "c1", "measure_role": "floor_area",
                       "verts_norm": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3], [0.1, 0.3]]}]}
    codes = floor_auto.room_base_codes(root / "p1", {"tables": [legend], "rooms": []}, ann, SHEET)
    assert codes["s1"]["code"] == "RB-1" and codes["s1"]["carried"] is True
    two = {**legend, "rows": legend["rows"] + [{"key": "WB-1", "cells": {"DESCRIPTION": {"text": "WOOD BASE"}}}]}
    codes = floor_auto.room_base_codes(root / "p1", {"tables": [two], "rooms": []}, ann, SHEET)
    assert "s1" not in codes
