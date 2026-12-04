"""Wall runs carry their body (both faces), the keynote list is never the wall legend, an untagged swatch legend still
types the set, and the 'no type' questions collapse to one per condition (2026-12-03)."""
from types import SimpleNamespace

import framing_any as fa
from procedures import engine
from project_record import model_suites
from project_record import wall_types as rec_wall_types
from project_record.plans import Part


def _ln(text, x0, y0, x1=None, h=0.006):
    return {"text": text, "bbox": [x0, y0, x1 if x1 is not None else x0 + 0.005 * max(1, len(text)) * 0.4, y0 + h]}


def _sheet_with_keynotes():
    # an untagged hatch legend titled WALL TYPES (captions only), with a numbered KEY NOTES list beside it and the same
    # numbers' bubbles out on the plan
    lines = [_ln("WALL TYPES", 0.43, 0.732, 0.475, h=0.01),
             _ln("EXISTING DEMISED WALL", 0.414, 0.668, 0.458),
             _ln('NEW 3-5/8" OR 6" 1-HOUR FIRE RATED WALL W/ 20 GA.', 0.414, 0.686, 0.509),
             _ln("NEW COOLER/ FREEZER WALL BY C/F MFG.", 0.414, 0.708, 0.49),
             _ln("KEY NOTES", 0.83, 0.963, 0.87, h=0.01)]
    notes = ["EXISTING FIRE RATED DEMISING WALL TO REMAIN.", "INSTALL BACKER ROD AND SEALANT AT WALL SURFACES.",
             "HOOD AT THIS WALL REFERENCE MECHANICAL.", "EXISTING ELECTRICAL WIRE-WAY TO REMAIN.",
             "FRAMED FUR DOWN, SEE DETAIL 1 / A8.0.", "NEW ELECTRIC PANELS. REF. ELEC."]
    for i, n in enumerate(notes):
        y = 0.675 + i * 0.0143
        lines.append(_ln(str(i + 1), 0.5365, y, 0.5386))
        lines.append(_ln(n, 0.5443, y, 0.70))
    lines.append(_ln("3", 0.30, 0.40, 0.302))     # a keynote bubble on the plan
    return lines


def test_a_numbered_keynote_list_is_not_read_as_the_wall_types():
    got = fa.legend_types({"s7": _sheet_with_keynotes()})
    labels = [t["label"] for t in (got or {}).get("types", [])]
    assert not any(lab.isdigit() for lab in labels), labels


def test_keynote_number_needs_a_run_of_four():
    lines = [_ln("1", 0.5, 0.1, 0.502), _ln("A LONG SENTENCE OF A NOTE HERE.", 0.507, 0.1, 0.7),
             _ln("2", 0.5, 0.115, 0.502), _ln("ANOTHER LONG SENTENCE OF A NOTE.", 0.507, 0.115, 0.7)]
    assert not fa._keynote_number(lines[0], lines)


def test_an_untagged_swatch_legend_still_gives_the_record_its_wall_types():
    part = Part()
    lg = part.entity("legend", "s7:~NEW-STUD", "x", sheet_ids=["s7"],
                     facts={"kind": "walltype", "code": None, "legend_title": "WALL TYPES",
                            "description": 'NEW 3-5/8" METAL STUD @ 16" O.C. WALL WITH 5/8" GYP. BD. EA. SIDE',
                            "swatch": {"bbox_norm": [0.1, 0.1, 0.2, 0.12]}})
    part.entity("legend", "s7:~EXIST", "x", sheet_ids=["s7"],
                facts={"kind": "walltype", "code": None, "legend_title": "WALL TYPES", "description": "EXISTING WALLS TO REMAIN"})
    block = rec_wall_types.build(part, {"s7": {"items": []}}, {"number": {"s7": "A1.0"}})
    assert block["types"] == 2
    wts = [e for e in part.entities.values() if e["kind"] == "wall_type"]
    by = {e["facts"]["label"]: e["facts"] for e in wts}
    stud = next(f for k, f in by.items() if k.startswith("NEW 3-5/8"))
    assert stud["swatch_only"] and stud["read_from"] == "swatch" and not stud["existing"]
    assert by["EXISTING WALLS TO REMAIN"]["existing"]
    assert any(lk["to"] == lg["id"] for lk in part.links.values())


def test_a_wall_carries_its_drawn_width_as_a_fraction_of_the_page():
    read = {"fpp": 1 / 18, "page_pt": [2448.0, 1584.0]}
    # 6 in at 1/4" = 1'-0" (18 pt per ft): 9 pt of a 2448 pt page
    assert abs(model_suites._width_norm(read, 6.0) - 9 / 2448) < 1e-6
    assert model_suites._width_norm(read, None) is None
    assert model_suites._width_norm(read, 60) is None
    assert model_suites._width_norm({"fpp": 0, "page_pt": [1, 1]}, 6) is None


def test_main_keeps_only_a_sane_wall_band():
    import main
    assert main._wall_band({"kind": "exterior", "width_norm": 0.004, "thickness_in": 8.4}) == \
        {"kind": "exterior", "width_norm": 0.004, "thickness_in": 8.4}
    assert main._wall_band({"kind": "weird", "width_norm": 0.004})["kind"] == "interior"
    assert main._wall_band({"width_norm": 0.5}) is None
    assert main._wall_band("x") is None


def test_no_type_questions_collapse_to_one_per_condition():
    items = [{"id": f"w{i}", "kind": "linear", "qty": {"lf": 10.0}, "held_as": "EXTERIOR WALL - NO TYPE" if i < 3 else "INTERIOR WALL - NO TYPE"}
             for i in range(5)] + [{"id": "other", "kind": "linear", "qty": {"lf": 1.0}}]
    decisions = [{"item": it["id"], "sheet_id": "s", "title": "Which?", "why": "no type", "options": [], "shape_id": f"shp{it['id']}"}
                 for it in items]
    run = SimpleNamespace(items=items, decisions=decisions, read_by_model="walls")
    engine._collapse_held(run)
    assert len(run.decisions) == 3
    ext = run.decisions[0]
    assert ext["items"] == ["w0", "w1", "w2"] and ext["shape_ids"] == ["shpw0", "shpw1", "shpw2"]
    assert "3 runs" in ext["title"] and "30 LF" in ext["title"]
    assert run.decisions[2]["item"] == "other"
