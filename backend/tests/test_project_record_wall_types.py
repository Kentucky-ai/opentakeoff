"""wall_type entities (2026-10-30): the set's wall legend, default partition note and wall height read once at index
time into the project record, and handed to framing_any.takeoff so it reads only the plan's own text. Fictional
fixtures only."""
import pdf_fixtures as fitz
import pytest

from project_record import plans, wall_types
from project_record.schema import new_entity


def _page(lines):
    """A plan_index page: lines are (text, [x0, y0, x1, y1]) in page fractions."""
    items = [[t, *box] for t, box in lines]
    return {"page": 1, "w": 1000, "h": 1000, "rotation": 0, "has_text": True, "items": items,
            "lines": [[t, [[i, 0, len(t)]], -1] for i, (t, _) in enumerate(lines)]}


def _ln(text, x0, y0, x1=None, y1=None):
    return (text, [x0, y0, x1 if x1 is not None else x0 + 0.02, y1 if y1 is not None else y0 + 0.004])


LEGEND_PAGE = _page([_ln("WALL LEGEND", 0.15, 0.09, 0.19, 0.098),
                     _ln("SS-358", 0.06, 0.30), _ln('20 GA 3 5/8" METAL STUDS AT 16" O.C.', 0.18, 0.32, 0.25),
                     _ln("GYPSUM BOARD BOTH SIDES", 0.18, 0.34, 0.24),
                     _ln("SS-6", 0.06, 0.37), _ln('20 GA 6" METAL STUDS AT 16" O.C.', 0.18, 0.39, 0.25),
                     _ln("EX-1", 0.06, 0.45), _ln("EXISTING CMU WALL TO REMAIN", 0.18, 0.46, 0.25),
                     _ln("TOP OF STUD 12'-0\"", 0.6, 0.7, 0.66),
                     _ln("ALL INTERIOR PARTITIONS TO BE TYPE SS-358 U.N.O.", 0.6, 0.8, 0.75)])
PLAN_PAGE = _page([_ln("SS-358", 0.39, 0.16), _ln("SS-6", 0.39, 0.73), _ln("SS-358", 0.57, 0.38), _ln("D101", 0.5, 0.5)])


def _part():
    part = plans.Part()
    for key, number in (("a.pdf#4", "A-601"), ("a.pdf#2", "A-101")):
        part.entities[f"sheet:{key}"] = new_entity("sheet", key, number, facts={"number": number})
    part.entities["legend:a.pdf#4:SS-358"] = new_entity("legend", "a.pdf#4:SS-358", "SS-358 walltype legend",
                                                        sheet_ids=["a.pdf#4"], facts={"kind": "walltype", "code": "SS-358"})
    part.entities["opening:D101"] = new_entity("opening", "D101", "D101", facts={"mark": "D101", "type": "door"})
    return part


def test_wall_types_are_record_entities_with_the_default_note_and_the_height():
    part = _part()
    info = {"number": {"a.pdf#4": "A-601", "a.pdf#2": "A-101"}}
    block = wall_types.build(part, {"a.pdf#4": LEGEND_PAGE, "a.pdf#2": PLAN_PAGE}, info)
    assert block["types"] == 3 and block["default"] == "SS-358" and block["height_ft"] == 12.0 and block["height_status"] == "declared"
    wt = part.entities["wall_type:SS-358"]
    assert wt["facts"]["stud_in"] == 3.625 and wt["facts"]["board_sides"] == 2 and wt["facts"]["legend_sheet"] == "a.pdf#4"
    assert wt["facts"]["default_for"] == "interior" and "U.N.O" in wt["facts"]["default_note"]
    assert wt["facts"]["height_ft"] == 12.0 and wt["facts"]["height_status"] == "declared"
    assert wt["sources"][0]["sheet_id"] == "a.pdf#4" and wt["sources"][0]["bbox_norm"]
    assert part.entities["wall_type:EX-1"]["facts"]["existing"] is True
    rels = {(part.entities[l["to"]]["kind"] if l["to"] in part.entities else l["to"], l["rel"]) for l in part.links.values() if l["from"] == wt["id"]}
    assert ("sheet", "shown_on") in rels and ("legend", "defined_by") in rels


def test_framing_inputs_hand_the_tool_the_legend_default_height_and_the_opening_marks():
    part = _part()
    wall_types.build(part, {"a.pdf#4": LEGEND_PAGE, "a.pdf#2": PLAN_PAGE}, {"number": {}})
    rec = wall_types.framing_inputs({"entities": part.entities})
    assert {t["label"] for t in rec["legend"]["types"]} == {"SS-358", "SS-6", "EX-1"} and rec["legend"]["sheet"] == "a.pdf#4"
    assert rec["default"]["label"] == "SS-358" and rec["height_ft"] == 12.0 and rec["height_decision"] is None
    assert "D101" in rec["marks"]
    assert wall_types.framing_inputs({"entities": {}}) is None and wall_types.framing_inputs(None) is None


def test_a_carried_height_comes_back_as_a_decision():
    part = _part()
    page = _page([_ln("WALL LEGEND", 0.15, 0.09, 0.19, 0.098), _ln("SS-358", 0.06, 0.30),
                  _ln('20 GA 3 5/8" METAL STUDS AT 16" O.C.', 0.18, 0.32, 0.25)])
    block = wall_types.build(part, {"a.pdf#4": page}, {"number": {}})
    assert block["height_status"] == "carried"
    rec = wall_types.framing_inputs({"entities": part.entities})
    assert rec["height_decision"]["carried"] == rec["height_ft"] and rec["height_decision"]["options"][0].startswith("A:")


def test_takeoff_reads_the_plans_own_text_only_when_the_record_gives_the_types(tmp_path):
    """The rotated-wing fixture of test_framing_any, with the legend, default and height from the record: the K1 tag on
    the wing types its wall from the record's legend (no legend text on the plan), the height is the record's."""
    from test_framing_any import _rotated_wing_pdf
    import framing_any as fa
    import sheet_image
    _rotated_wing_pdf(tmp_path / "plan.pdf")
    text = [{"text": ln["text"], "bbox": ln["bbox"]} for ln in sheet_image.extract_sheet_text(tmp_path, "plan.pdf#1").get("lines") or []]
    record = {"legend": {"sheet": "a.pdf#9", "title": "WALL TYPES",
                         "types": [{"label": "K1", "text": '3 5/8" METAL STUDS GYPSUM BOARD EACH SIDE', "stud_in": 3.625,
                                    "spacing_in": 16.0, "board_sides": 2}]},
              "default": {"label": "K1", "text": "ALL INTERIOR PARTITIONS TO BE TYPE K1 U.N.O.", "sheet": "a.pdf#9"},
              "height_ft": 11.0, "height_source": "the set's TOP OF STUD heights (most printed: 11 ft)", "height_decision": None,
              "marks": frozenset({"D101"})}
    res = fa.takeoff(tmp_path, "plan.pdf#1", 0.1, {"plan.pdf#1": text}, None, [], record)
    assert res["ok"] and res["legend"]["sheet"] == "a.pdf#9"
    assert res["height_ft"] == 11.0 and "TOP OF STUD" in res["height_source"]
    assert {r["type"] for r in res["runs"]} <= {"K1", fa.DEFAULT_EXTERIOR["label"]}
    assert not [d for d in res["decisions"] if d["title"].startswith("Wall height")]
