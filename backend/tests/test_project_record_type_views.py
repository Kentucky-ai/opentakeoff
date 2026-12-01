"""Codes defined by a drawn "<ITEM> TYPES" view (2026-10-28, c13.14). Window, louver, storefront and partition types
are often defined by a titled view ("6 WINDOW TYPES": each type drawn with its tag W1 / W2 under it), not a schedule;
the elevations then print the tags. The view's tags become codes of the item's family defined_by the view (with the
text printed in each type's column), the tags drawn elsewhere are their occurrences, the view's own labels never are,
and a count of the item reads them per sheet and view. Fictional fixtures only; no customer data."""
import pytest

from agent_v2 import record as front
from project_record import answers, details, facts as F
from project_record.plans import Part
from project_record.schema import add_source, new_entity, source as make_source

H = 0.006
SHEET = "elev#1"            # A-301: elevations and the window types view
SF_SHEET = "elev#2"         # A-302: a storefront types view whose tag a schedule already defines


def _line(text, x, y, w=None):
    return (text, x, y, x + (w or 0.006 * len(text)), y + H)


def _page(items, number):
    page = {"page": 1, "w": 1000, "h": 1000, "rotation": 0, "has_text": True, "sheet_no": number,
            "items": [[t, x0, y0, x1, y1] for t, x0, y0, x1, y1 in items],
            "lines": [[t, [[i, 0, len(t)]], -1] for i, (t, *_b) in enumerate(items)]}
    page["spans"] = [[t, b[0], b[1], b[2] - b[0], b[3] - b[1], 0] for t, *b in page["items"]]
    return page


def _a301():
    """Top row (titles at y 0.45): 1 NORTH ELEVATION (left) and 2 WINDOW TYPES (right). Bottom row (titles at y 0.92):
    3 SOUTH ELEVATION, 4 WALL SECTION and 5 TYP. BAY ELEVATION."""
    return _page([
        # the window types view: W1 and W2 under their drawings, the glazing and size printed above each tag
        _line("CLEAR INSULATED", 0.575, 0.36), _line("3' - 0\"", 0.59, 0.30, 0.03), _line("W1", 0.60, 0.42, 0.012),
        _line("TEMPERED", 0.695, 0.36), _line("W2", 0.72, 0.42, 0.012),
        _line("2", 0.53, 0.45, 0.006), _line("WINDOW TYPES", 0.55, 0.45), _line("SCALE: 1/4\" = 1'-0\"", 0.55, 0.465),
        # the north elevation: two W1 and one W2
        _line("W1", 0.10, 0.20, 0.012), _line("W1", 0.20, 0.20, 0.012), _line("W2", 0.30, 0.20, 0.012),
        _line("1", 0.03, 0.45, 0.006), _line("NORTH ELEVATION", 0.05, 0.45), _line("SCALE: 1/8\" = 1'-0\"", 0.05, 0.465),
        # the south elevation: one W1; a note naming W2 is a sentence, never a tag
        _line("W1", 0.10, 0.70, 0.012),
        _line("SEE TYPE W2 FOR ALL STAIR WINDOWS AT THIS LEVEL", 0.05, 0.80),
        _line("3", 0.03, 0.92, 0.006), _line("SOUTH ELEVATION", 0.05, 0.92), _line("SCALE: 1/8\" = 1'-0\"", 0.05, 0.935),
        # a wall section printing its own tags: no types view, so they define nothing
        _line("W5", 0.42, 0.70, 0.012), _line("W5", 0.46, 0.75, 0.012),
        _line("4", 0.38, 0.92, 0.006), _line("WALL SECTION", 0.40, 0.92), _line("SCALE: 3/4\" = 1'-0\"", 0.40, 0.935),
        # a typical bay elevation repeating one W1 of the north elevation
        _line("W1", 0.75, 0.70, 0.012),
        _line("5", 0.68, 0.92, 0.006), _line("TYP. BAY ELEVATION", 0.70, 0.92), _line("SCALE: 1/4\" = 1'-0\"", 0.70, 0.935),
    ], "A-301")


def _a302():
    return _page([
        _line("SF1", 0.60, 0.42, 0.018),
        _line("1", 0.53, 0.45, 0.006), _line("STOREFRONT TYPES", 0.55, 0.45), _line("SCALE: 1/4\" = 1'-0\"", 0.55, 0.465),
        _line("SF1", 0.10, 0.40, 0.018),
        _line("2", 0.03, 0.45, 0.006), _line("EAST ELEVATION", 0.05, 0.45), _line("SCALE: 1/8\" = 1'-0\"", 0.05, 0.465),
    ], "A-302")


def _part():
    part = Part()
    part.entity("sheet", SHEET, "A-301 — EXTERIOR ELEVATIONS", sheet_ids=[SHEET],
                facts={"number": "A-301", "discipline": "architectural", "sheet_type": "elevations"})
    part.entity("sheet", SF_SHEET, "A-302 — STOREFRONT", sheet_ids=[SF_SHEET],
                facts={"number": "A-302", "discipline": "architectural", "sheet_type": "elevations"})
    # SF1 is defined by a storefront schedule row elsewhere, with one tag the plan index already linked
    row = part.entity("row", "ts:SF1", "SF1 — STOREFRONT SCHEDULE", sheet_ids=["sched#1"],
                      facts={"key": "SF1", "cells": {"MARK": "SF1", "DESCRIPTION": "ALUMINUM STOREFRONT"}},
                      sources=[make_source("sched#1", [0.5, 0.1, 0.9, 0.12], "SF1", "schedule_row")])
    sf = part.entity("code", "SF1", "SF1", facts={"family": "glazing", "aliases": [], "plan_sheets": []})
    part.link(sf["id"], row["id"], "defined_by", "exact_key", 1.0)
    add_source(sf, make_source(SF_SHEET, [0.10, 0.40, 0.118, 0.406], "SF1", "drawn_tag"))
    info = {"pages": {SHEET: _a301(), SF_SHEET: _a302()}, "number": {SHEET: "A-301", SF_SHEET: "A-302"},
            "by_number": {"A301": [SHEET], "A302": [SF_SHEET]},
            "discipline": {SHEET: "architectural", SF_SHEET: "architectural"}}
    tables = {"regions": {}}
    details.build_part(part, info, {}, tables)
    details.type_views(part, info, tables)
    details.tags_to_views(part, info, tables)
    return part, info


def _views(e):
    return {x["view"]: x["tags"] for x in e["facts"].get("drawn_in_views") or []}


# ── the record ──────────────────────────────────────────────────────────────

def test_a_types_view_names_its_item_and_family_and_other_views_name_none():
    assert details.type_view_item("WINDOW TYPES") == ("window", "glazing")
    assert details.type_view_item("LOUVER TYPES") == ("louver", "other")
    assert details.type_view_item("STOREFRONT TYPES") == ("storefront", "glazing")
    assert details.type_view_item("FRAME TYPES") == ("frame", "door_hw")
    assert details.type_view_item("PARTITION/WALL TYPES") == ("partition", "wall")
    assert details.type_view_item("TYPICAL WINDOW TYPES - NEW") == ("window", "glazing")
    for title in ("WALL SECTION", "WINDOW DETAILS", "TYPICAL MOUNTING HEIGHTS", "WINDOW TYPE W1 HEAD", "EAST ELEVATION"):
        assert details.type_view_item(title) is None, title


def test_a_types_view_defines_codes_of_its_family_with_the_text_printed_by_each_type():
    part, _ = _part()
    E = part.entities
    w1, w2 = E["code:W1"], E["code:W2"]
    assert w1["facts"]["family"] == "glazing" and w1["facts"]["type_item"] == "window"
    assert w1["facts"]["type_view"]["view"] == "2/A-301 WINDOW TYPES"
    assert w1["facts"]["type_description"] == "CLEAR INSULATED"
    assert w1["facts"]["type_dimensions"] == ["3' - 0\""]
    assert w2["facts"]["type_description"] == "TEMPERED"
    view = E[f"detail:{SHEET}:2"]
    assert any(lk["from"] == "code:W1" and lk["to"] == view["id"] and lk["rel"] == "defined_by" for lk in part.links.values())
    labels = [s for s in w1["sources"] if s["via"] == "type_view_label"]
    assert len(labels) == 1 and labels[0]["sheet_id"] == SHEET


def test_drawn_tags_are_counted_outside_the_types_view_only_and_kept_per_view():
    part, _ = _part()
    w1, w2 = part.entities["code:W1"], part.entities["code:W2"]
    assert w1["facts"]["drawn_tags_total"] == 4        # 2 north, 1 south, 1 typical bay; never the types view's label
    assert _views(w1) == {"1/A-301 NORTH ELEVATION": 2, "3/A-301 SOUTH ELEVATION": 1, "5/A-301 TYP. BAY ELEVATION": 1}
    assert w2["facts"]["drawn_tags_total"] == 1        # the note naming W2 is a sentence, not a tag
    assert _views(w2) == {"1/A-301 NORTH ELEVATION": 1}
    assert [0.60, 0.42] not in [s["bbox_norm"][:2] for s in w1["sources"] if s["via"] == "drawn_tag"]


def test_a_view_that_is_no_types_view_defines_nothing():
    part, _ = _part()
    assert "code:W5" not in part.entities


def test_a_code_a_schedule_already_defines_is_never_duplicated():
    part, _ = _part()
    codes = [e for e in part.entities.values() if e["kind"] == "code" and e["key"].split("@")[0] == "SF1"]
    assert [e["id"] for e in codes] == ["code:SF1"]
    sf = codes[0]
    assert sf["facts"]["family"] == "glazing" and sf["facts"]["type_view"]["view"] == "1/A-302 STOREFRONT TYPES"
    # its occurrences stay the plan index's: the view adds no tag and its label is never one
    assert [s["bbox_norm"] for s in sf["sources"] if s["via"] == "drawn_tag"] == [[0.10, 0.40, 0.118, 0.406]]
    assert sf["facts"]["drawn_tags_total"] == 1


# ── the count ───────────────────────────────────────────────────────────────

@pytest.fixture
def rec(monkeypatch):
    part, info = _part()
    marks = {sid: F.printed_marks(F.page_lines(page, sid)) for sid, page in info["pages"].items()}
    r = {"entities": part.entities, "links": part.links, "conflicts": [], "unresolved": [], "state": "ready",
         "parts": {"plans": {"facts": {"facts": [], "conflicts": [], "coverage": {}, "printed_marks": marks}}}}
    monkeypatch.setattr(answers, "_record", lambda project_id, project_dir=None: r)
    monkeypatch.setattr(front, "_record_doc", lambda project_id: r, raising=False)
    return r


def _by_mark(got):
    return {m["mark"]: m for m in got["printed_count"]}


def test_a_count_of_the_item_by_type_counts_each_type_on_the_elevations_apart_from_its_definition(rec):
    got = answers.count_facts("p", "count the new windows by type on the elevations")
    assert got["marks"] == ["W1", "W2"]
    assert got["sheets"] == ["A-301"] and "WINDOW TYPES" in got["sheets_why"]
    m = _by_mark(got)
    assert m["W1"]["total"] == 3 and m["W2"]["total"] == 1
    on = m["W1"]["on_sheets"][0]
    assert {x["view"]: x["tags"] for x in on["in_views"]} == {"1/A-301 NORTH ELEVATION": 2, "3/A-301 SOUTH ELEVATION": 1}
    assert on["typical_views"][0]["view"] == "5/A-301 TYP. BAY ELEVATION"       # listed, not added
    assert on["not_counted"]["type_view_label"] == 1
    assert m["W1"]["type_view"] == "2/A-301 WINDOW TYPES" and m["W1"]["type_description"] == "CLEAR INSULATED"
    text = front._count(got)
    assert "W1 (type defined by 2/A-301 WINDOW TYPES: CLEAR INSULATED, as printed): 3 on A-301" in text
    assert "not counted" in text


def test_a_count_naming_one_type_and_one_elevation_keeps_to_that_view(rec):
    got = answers.count_facts("p", "how many W1 windows on the south elevation", marks=["W1"])
    assert _by_mark(got)["W1"]["total"] == 1
    none = answers.count_facts("p", "how many W2 windows on the south elevation", marks=["W2"])
    assert _by_mark(none)["W2"]["total"] == 0 and "W2" not in (none.get("untagged") or [])
    assert none["only_in_other_views"]


def test_count_questions_about_types_route_to_the_count(rec):
    c = front.classify("how many W2 windows", project_id="p")
    assert c["op"] == "count_facts" and c["args"]["marks"] == ["W2"]
    c = front.classify("count the new windows by type on the elevations", project_id="p")
    assert c["op"] == "count_facts"
    assert front.classify("how many window types are there", project_id="p")["op"] == "schedule_facts"
