"""count_takeoff: one call places a pencil count marker on every schedule mark tagged on a plan sheet."""
import json

import pdf_fixtures as fitz
import pytest

import agent_tools
from agent_runtime import tool_catalog
from test_agent_shapes import HDR, _read_doc, ws  # noqa: F401 — ws is a fixture


@pytest.fixture(autouse=True)
def _tool_markers_on(monkeypatch):
    """These tests pin the marker-placement path, which is off by default since 2026-10-18 (owner: counts on the canvas come
    from the symbol sweep only; main.TOOL_COUNT_MARKERS). The default is pinned in test_count_takeoff
    test_by_default_the_count_tools_place_no_markers_of_their_own."""
    import main
    monkeypatch.setattr(main, "TOOL_COUNT_MARKERS", True)


SHEET = "plan.pdf#16"
URL = "/api/projects/p1/canvas/count-takeoff"
MARKS = [{"mark": "P-1", "description": "Water closet"}, {"mark": "P-1A", "description": "Water closet, ADA"},
         {"mark": "P-2", "description": "Urinal"}]


@pytest.fixture
def plan(ws):  # noqa: F811
    client, root = ws
    source = root / "p1" / "source"
    source.mkdir()
    doc = fitz.open()
    for _ in range(15):
        doc.new_page(width=600, height=400)
    page = doc.new_page(width=600, height=400)
    for x in (50, 150):
        page.insert_text((x, 100), "P-1", fontsize=9)                    # two water closets
    page.insert_text((250, 100), "P-1A", fontsize=9)                     # the ADA one: never a P-1
    page.insert_text((50, 300), "PROVIDE P-1 CARRIER AT EVERY WALL HUNG CLOSET", fontsize=7)    # a note, not a tag
    doc.save(source / "plan.pdf")
    doc.close()
    return client, root


def test_count_takeoff_places_a_marker_on_every_tag_and_nothing_else(plan):
    client, root = plan
    out = client.post(URL, json={"sheet_id": SHEET, "trade": "plumbing", "marks": MARKS}, headers=HDR)
    assert out.status_code == 200, out.text
    out = out.json()
    by_mark = {r["mark"]: r for r in out["counts"]}
    assert (by_mark["P-1"]["tags"], by_mark["P-1"]["in_notes"], by_mark["P-1A"]["tags"]) == (2, 1, 1)
    assert out["proposed_count"] == 3 and out["marks_not_on_sheet"] == ["P-2"]
    assert sorted(out["conditions_created"]) == ["P-1", "P-1A"]
    doc = _read_doc(root)
    conds = {c["id"]: c for c in doc["conditions"]}
    counts = [s for s in doc["shapes"] if s["measure_role"] == "count"]
    assert len(counts) == 3 and all(s["origin"]["reviewed"] is False and s["sheet_id"] == SHEET for s in counts)
    assert sorted(conds[s["condition_id"]]["finish_tag"] for s in counts) == ["P-1", "P-1", "P-1A"]
    assert all(conds[s["condition_id"]].get("measure_kind") == "count" for s in counts)
    # a re-run finds every tag already marked and adds nothing
    again = client.post(URL, json={"sheet_id": SHEET, "trade": "plumbing", "marks": MARKS}, headers=HDR).json()
    assert again["proposed_count"] == 0 and {r["mark"]: r.get("already_on_canvas") for r in again["counts"]}["P-1"] == 2


def test_count_conditions_carry_their_schedule_row_and_the_count_is_checked_against_its_qty(plan, monkeypatch):
    """Live 2026-10-18: the plumbing conditions carried only their marks; the lighting schedule lists QTY per type."""
    import plan_index
    client, root = plan
    monkeypatch.setattr(plan_index, "graph", lambda d: {"rooms": [], "tables": [{"sheet": "plan.pdf#3", "kind": "equipment",
        "title": {"text": "PLUMBING FIXTURE SCHEDULE"}, "region": [0, 0, 1, 1], "rows": [
            {"key": "P-1", "cells": {"MARK": {"text": "P-1"}, "FIXTURE": {"text": "WATER CLOSET (FLOOR MOUNT)"},
                                     "QTY": {"text": "3"}, "CATALOG NUMBER": {"text": "WC-100"}}},
            {"key": "P-1A", "cells": {"MARK": {"text": "P-1A"}, "FIXTURE": {"text": "WATER CLOSET - ADA"}, "QTY": {"text": "1"}}}]}]})
    out = client.post(URL, json={"sheet_id": SHEET, "trade": "plumbing", "marks": [{"mark": "P-1"}, {"mark": "P-1A"}]},
                      headers=HDR).json()
    by_mark = {r["mark"]: r for r in out["counts"]}
    assert (by_mark["P-1"]["schedule_qty"], by_mark["P-1"]["matches_schedule"]) == (3, False)
    assert by_mark["P-1A"]["matches_schedule"] is True
    assert out["schedule_differences"] == ["P-1 2 on the plan vs 3 in the schedule"]
    conds = {c["finish_tag"]: c for c in _read_doc(root)["conditions"]}
    assert "WATER CLOSET (FLOOR MOUNT)" in json.dumps(conds["P-1"]) and "WC-100" in json.dumps(conds["P-1"])


def test_count_takeoff_opens_a_sheet_not_yet_on_the_canvas(plan):
    """Live 2026-10-18: each 'open_sheet it first' refusal cost the chat a round; the tool opens it."""
    client, root = plan
    out = client.post(URL, json={"sheet_id": "plan.pdf#3", "trade": "plumbing", "marks": MARKS}, headers=HDR)
    assert out.status_code == 200, out.text
    assert "plan.pdf#3" in {s["sheet_id"] for s in _read_doc(root)["sheets"]}


def test_count_tools_are_offered_on_a_takeoff_turn():
    """Live 2026-10-17: propose_symbol_count sat in no bundle, so a takeoff turn could look for symbols but place none."""
    assert {"count_takeoff", "propose_symbol_count"} <= tool_catalog.TAKEOFF_CORE
    assert agent_tools.BY_NAME["count_takeoff"]["kind"] == "pencil"


SCHEDULE = {"rooms": [], "tables": [{"sheet": "plan.pdf#3", "kind": "equipment", "title": {"text": "PLUMBING FIXTURE SCHEDULE"},
            "region": [0, 0, 1, 1], "rows": [
                {"key": "P-1", "cells": {"MARK": {"text": "P-1"}, "FIXTURE": {"text": "WATER CLOSET"}, "QTY": {"text": "2"}}},
                {"key": "P-1A", "cells": {"MARK": {"text": "P-1A"}, "FIXTURE": {"text": "WATER CLOSET - ADA"}}},
                {"key": "3 W", "cells": {"LOAD": {"text": "3 W"}, "TYPE": {"text": ""}}}]}]}     # a mis-keyed row: no mark


def test_trade_takeoff_finds_the_schedule_and_the_plan_sheet_and_counts_it_in_one_call(plan, monkeypatch):
    """owner 2026-10-18: automatic, fast and inexpensive. One call: schedule marks -> the sheet that tags them -> markers."""
    import plan_index
    client, root = plan
    monkeypatch.setattr(plan_index, "graph", lambda d: SCHEDULE)
    out = client.post("/api/projects/p1/canvas/trade-takeoff", json={"trade": "plumbing"}, headers=HDR)
    assert out.status_code == 200, out.text
    out = out.json()
    assert out["marks"] == ["P-1", "P-1A"] and [s["sheet_id"] for s in out["sheets"]] == [SHEET]
    assert out["totals"] == {"P-1": 2, "P-1A": 1} and out["proposed_count"] == 3
    assert "schedule_differences" not in out                                  # P-1: 2 tagged, QTY 2
    counts = [s for s in _read_doc(root)["shapes"] if s["measure_role"] == "count"]
    assert len(counts) == 3
    again = client.post("/api/projects/p1/canvas/trade-takeoff", json={"trade": "plumbing"}, headers=HDR).json()
    assert again["proposed_count"] == 0, "a re-run adds nothing"


def test_a_schedule_region_read_past_the_page_edge_still_excludes_its_marks(plan, monkeypatch):
    """Live 2026-10-18, Set G P001: the schedule's region ended at y 1.059, was dropped as invalid, and its mark
    column was counted as 9 fixtures."""
    import plan_index
    client, _ = plan
    graph = {"rooms": [], "tables": [{**SCHEDULE["tables"][0], "sheet": SHEET, "region": [0.0, 0.0, 1.0, 1.06]}]}
    monkeypatch.setattr(plan_index, "graph", lambda d: graph)
    out = client.post(URL, json={"sheet_id": SHEET, "trade": "plumbing", "marks": MARKS}, headers=HDR).json()
    assert out["proposed_count"] == 0 and {r["mark"]: r["in_schedule"] for r in out["counts"]}["P-1"] == 2


def test_trade_takeoff_without_a_schedule_says_what_to_do(plan, monkeypatch):
    import plan_index
    client, _ = plan
    monkeypatch.setattr(plan_index, "graph", lambda d: {"rooms": [], "tables": []})
    out = client.post("/api/projects/p1/canvas/trade-takeoff", json={"trade": "plumbing"}, headers=HDR).json()
    assert out["status"] == "no_schedule" and "count_takeoff" in out["next"]
    assert client.post("/api/projects/p1/canvas/trade-takeoff", json={"trade": "roofing"}, headers=HDR).status_code == 422


@pytest.fixture
def schedule_sheet(ws):  # noqa: F811
    """A plumbing schedule with no index behind it: each mark written once, down one column."""
    client, root = ws
    source = root / "p1" / "source"
    source.mkdir()
    doc = fitz.open()
    for _ in range(15):
        doc.new_page(width=600, height=400)
    page = doc.new_page(width=600, height=400)
    for i, mark in enumerate(("P-1", "P-1A", "P-2", "P-3", "P-6")):
        page.insert_text((420, 120 + 14 * i), mark, fontsize=8)
    doc.save(source / "plan.pdf")
    doc.close()
    return client, root


def test_a_schedule_the_index_has_not_mapped_is_not_counted_as_fixtures(schedule_sheet):
    """Live 2026-10-18, Set G P001: right after a deploy the index was re-reading, the schedule had no region,
    and its mark column was counted as 9 fixtures."""
    client, root = schedule_sheet
    marks = [{"mark": m} for m in ("P-1", "P-1A", "P-2", "P-3", "P-6")]
    out = client.post(URL, json={"sheet_id": SHEET, "trade": "plumbing", "marks": marks}, headers=HDR).json()
    assert out["proposed_count"] == 0 and "schedule_listing" in out
    assert all(r["tags"] == 0 and r["in_schedule"] == 1 for r in out["counts"])


def test_trade_takeoff_never_replays_another_run(plan, monkeypatch):
    """Live 2026-10-18 (run 2bea44): the server-side call had no operation id, the receipt key was "None:<sheet>", and
    the second run returned the first run's stored result without writing."""
    import plan_index
    client, root = plan
    monkeypatch.setattr(plan_index, "graph", lambda d: SCHEDULE)
    first = client.post("/api/projects/p1/canvas/trade-takeoff", json={"trade": "plumbing"}, headers=HDR).json()
    doc = _read_doc(root)
    doc["shapes"] = [s for s in doc["shapes"] if s["measure_role"] != "count"]      # the person rejected them
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    again = client.post("/api/projects/p1/canvas/trade-takeoff", json={"trade": "plumbing"}, headers=HDR).json()
    assert first["proposed_count"] == again["proposed_count"] == 3
    assert len([s for s in _read_doc(root)["shapes"] if s["measure_role"] == "count"]) == 3, "really written again"


@pytest.fixture
def split_tags(ws):  # noqa: F811
    client, root = ws
    source = root / "p1" / "source"
    source.mkdir()
    doc = fitz.open()
    for _ in range(15):
        doc.new_page(width=600, height=400)
    page = doc.new_page(width=600, height=400)
    for x, (top, num) in zip((80, 200, 320), (("S", "1"), ("S", "1"), ("HWC", "1"))):
        page.insert_text((x, 100), top, fontsize=8)          # the letters …
        page.insert_text((x, 109), num, fontsize=8)          # … with the number stacked below
    doc.save(source / "plan.pdf")
    doc.close()
    return client, root


def test_split_circle_tags_are_read_as_their_mark(split_tags):
    """Live 2026-10-18, Set R P2.0: every fixture tag was "HWC" over "1"; none matched."""
    client, _ = split_tags
    out = client.post(URL, json={"sheet_id": SHEET, "trade": "plumbing",
                                 "marks": [{"mark": "S-1"}, {"mark": "HWC-1"}, {"mark": "S-2"}]}, headers=HDR).json()
    by_mark = {r["mark"]: r["tags"] for r in out["counts"]}
    assert by_mark == {"S-1": 2, "HWC-1": 1, "S-2": 0} and out["proposed_count"] == 3


def test_a_fixture_tagged_on_two_plans_is_counted_once_from_the_plan_that_shows_most():
    """Live 2026-10-18, Set R: the sanitary, water and rough-in plans each tag the same fixtures."""
    import main
    sheets = [{"sheet_id": "p#31", "tags": 9, "by_mark": {"S-1": 1, "FD-1": 1, "HWC-1": 1}},
              {"sheet_id": "p#33", "tags": 13, "by_mark": {"S-1": 2, "FD-1": 3, "HWC-1": 1}}]
    assert main._sheet_per_mark(sheets) == {"S-1": ["p#33"], "FD-1": ["p#33"], "HWC-1": ["p#33"]}
    sheets.append({"sheet_id": "p#40", "tags": 2, "by_mark": {"GT-1": 1, "HD-1": 1}})
    assert main._sheet_per_mark(sheets)["GT-1"] == ["p#40"], "a mark only one plan shows still counts"


def test_each_floor_plan_counts_its_own_fixtures():
    """Live 2026-10-27, Office Building: P201A (FIRST FLOOR PLAN - PLUMBING) and P202A (SECOND FLOOR PLAN - PLUMBING) each
    tag their own restrooms; every mark was counted from one of them, 17 fixtures where the plans tag 24."""
    import main
    first = {"sheet_id": "p#3", "tags": 13, "by_mark": {"WC-1": 3, "L-1": 4, "UR-1": 1}, "areas": ["AOB FIRST"]}
    second = {"sheet_id": "p#4", "tags": 11, "by_mark": {"WC-1": 2, "L-1": 2, "S-1": 1}, "areas": ["AOB SECOND"]}
    assert main._sheet_per_mark([first, second]) == {"WC-1": ["p#3", "p#4"], "L-1": ["p#3", "p#4"], "UR-1": ["p#3"],
                                                     "S-1": ["p#4"]}
    # the same floor drawn for two systems (WASTE AND VENT, WATER AND GAS): one area, counted once
    water = {**second, "sheet_id": "p#5", "areas": ["AOB SECOND"]}
    assert main._sheet_per_mark([second, water])["WC-1"] == ["p#4"]
    # a sheet whose plan title was not read: no floor is assumed, every mark counted once as before
    untitled = {**second, "sheet_id": "p#6", "areas": []}
    assert main._sheet_per_mark([first, untitled])["WC-1"] == ["p#3"]


def test_an_untitled_schedule_is_recognised_by_its_columns(monkeypatch):
    """Live 2026-10-18, Set R: the light fixture schedule had no title and the plumbing fixtures sat in
    'WATER FIXTURE LOAD CALCULATIONS'; trade_takeoff found neither by title. The gas demand table stays out."""
    import main
    graph = {"tables": [
        {"sheet": "p#39", "kind": "equipment", "title": None, "rows": [{"key": "A", "cells": {"#": {"text": "A"}, "LAMP TYPE": {"text": "LED"}}},
                                                   {"key": "AE", "cells": {"#": {"text": "AE"}, "LAMP TYPE": {"text": "LED"}}}]},
        {"sheet": "p#34", "kind": "equipment", "title": {"text": "WATER FIXTURE LOAD CALCULATIONS"},
         "rows": [{"key": "S-1", "cells": {"MARK": {"text": "S-1"}, "FIXTURE/EQUIPMENT": {"text": "HAND SINK"},
                                           "WATER CW F.U. PER FIXT.": {"text": "1"}}}]},
        {"sheet": "p#31", "kind": "reference", "title": {"text": "CONNECT TO EXISTING"},
         "rows": [{"key": "OFD", "cells": {"MARK": {"text": "OFD"}, "WASTE": {"text": "overflow drain"}}}]},
        {"sheet": "p#34", "kind": "equipment", "title": {"text": "GAS DEMAND LOAD CALCULATIONS"},
         "rows": [{"key": "WH-1", "cells": {"MARK": {"text": "WH-1"}, "UNIT DEMAND BTUH": {"text": "199000"}}}]}]}
    monkeypatch.setattr(main.plan_index, "graph", lambda d: graph)
    lighting, _ = main._trade_marks("p1", "lighting")
    plumbing, _ = main._trade_marks("p1", "plumbing")
    assert [m["mark"] for m in lighting] == ["A", "AE"]
    assert [m["mark"] for m in plumbing] == ["S-1"], "an abbreviation legend (OFD) and the gas table stay out"


def test_a_trade_counts_only_on_its_own_discipline_sheets(plan, monkeypatch):
    """Live 2026-10-18, Set R: S-1 is a hand sink on the P-sheets and a supply diffuser on an M-sheet."""
    import main
    import plan_index
    client, root = plan
    monkeypatch.setattr(plan_index, "graph", lambda d: SCHEDULE)
    monkeypatch.setattr(main, "_sheet_numbers_by_key", lambda pid: {SHEET: "M1.0"})
    assert main._tagged_sheets("p1", ["P-1", "P-1A"], "plumbing") == []
    monkeypatch.setattr(main, "_sheet_numbers_by_key", lambda pid: {SHEET: "P2.0"})
    assert [s["sheet_id"] for s in main._tagged_sheets("p1", ["P-1", "P-1A"], "plumbing")] == [SHEET]


def test_by_default_the_count_tools_place_no_markers_of_their_own(plan, monkeypatch):
    """owner 2026-10-18 (a tester's symbol sweep counted a symbol and this tool added a labelled marker beside it): the
    schedule/tag count tools read, report and make the conditions; counts on the canvas come from the symbol sweep only."""
    import main
    monkeypatch.setattr(main, "TOOL_COUNT_MARKERS", False)
    client, root = plan
    out = client.post(URL, json={"sheet_id": SHEET, "trade": "plumbing", "marks": MARKS}, headers=HDR).json()
    by_mark = {r["mark"]: r for r in out["counts"]}
    assert (by_mark["P-1"]["tags"], by_mark["P-1A"]["tags"]) == (2, 1)                 # still read and reported
    assert sorted(out["conditions_created"]) == ["P-1", "P-1A"]                         # conditions the sweep counts into
    assert out["proposed_count"] == 0 and out["shape_ids"] == []
    assert not [s for s in _read_doc(root)["shapes"] if s["measure_role"] == "count"]
    assert "propose_symbol_count" in out["next"] and "placed no markers" in out["next"]


def test_a_code_sheet_fixture_count_is_not_a_fixture_schedule():
    import main
    for title in ("PLUMBING FIXTURE COUNT", "REQUIRED PLUMBING FIXTURES", "PLUMBING FIXTURE CALCULATION"):
        assert main._CODE_TABLE.search(title)
    assert not main._CODE_TABLE.search("PLUMBING FIXTURE SCHEDULE")


def test_a_tag_over_typ_n_counts_n():
    import main
    typicals = [([0.19, 0.58, 0.20, 0.586], 8)]
    assert main._typical_for((0.195, 0.575), typicals) == 8          # "CD-1 160" over "TYP 8"
    assert main._typical_for((0.195, 0.50), typicals) == 1           # far above: its own tag
    assert main._typical_for((0.40, 0.575), typicals) == 1           # another column
    assert main._TYPICAL.match("TYP 8") and main._TYPICAL.match("TYP. (6)") and not main._TYPICAL.match("TYP")


def test_demolition_plans_are_told_apart_from_new_work():
    import main
    assert main._DEMOLITION.search("AOB - SECOND FLOOR DEMOLTION PLAN - PLUMBING")      # Office Building P101A's own spelling
    assert main._DEMOLITION.search("FIRST FLOOR DEMOLITION PLAN") and main._DEMOLITION.search("PLUMBING REMOVALS PLAN")
    assert not main._DEMOLITION.search("AOB - FIRST FLOOR PLAN - PLUMBING")
    assert not main._DEMOLITION.search("DEMONSTRATION KITCHEN PLAN")


def test_count_takeoff_books_a_mark_to_the_condition_named_and_counts_only_inside_a_region(plan):
    """Plumbing trade check 2026-11-21: keyed-note 1 is 'remove FD' on the demolition sheets and 'new FD' on the new-work
    ones; booked to a condition named after the mark, the two merged. A mark can name its condition (id or tag), and a
    region limits the count to one part of the sheet."""
    client, root = plan
    first = client.post(URL, json={"sheet_id": SHEET, "trade": "plumbing", "marks": [{"mark": "P-1"}]}, headers=HDR).json()
    cond_p1 = next(r["condition_id"] for r in first["counts"] if r["mark"] == "P-1")
    out = client.post(URL, json={"sheet_id": SHEET, "trade": "plumbing",
                                 "marks": [{"mark": "P-1A", "condition": "p-1"}]}, headers=HDR).json()
    assert out["conditions_created"] == [] and out["counts"][0]["condition_id"] == cond_p1
    doc = _read_doc(root)
    assert "P-1A" not in {c["finish_tag"] for c in doc["conditions"]}, "no P-1A condition was made"
    assert len([s for s in doc["shapes"] if s["condition_id"] == cond_p1]) == 3
    # a name no condition has makes that count condition (full stack 2026-11-21: the Assistant named five new
    # conditions and all 40 markers were refused), and a second run books to it instead of making another
    named = client.post(URL, json={"sheet_id": SHEET, "trade": "plumbing",
                                   "marks": [{"mark": "P-1A", "condition": "New floor drain (Alt 1)"}]}, headers=HDR).json()
    assert named["conditions_created"] == ["New floor drain (Alt 1)"] and not named.get("refused")
    doc = _read_doc(root)
    made = [c for c in doc["conditions"] if c["finish_tag"] == "New floor drain (Alt 1)"]
    assert len(made) == 1 and made[0].get("measure_kind") == "count"
    assert named["proposed_count"] == 1 and named["counts"][0]["condition_id"] == made[0]["id"]
    again = client.post(URL, json={"sheet_id": SHEET, "trade": "plumbing",
                                   "marks": [{"mark": "P-1A", "condition": "new floor drain (alt 1)"}]}, headers=HDR).json()
    assert again["conditions_created"] == [] and again["counts"][0]["condition_id"] == made[0]["id"]
    # a condition that measures something else is still refused, nothing placed under it
    area = next(c for c in doc["conditions"] if c["id"] == cond_p1)
    area["measure_kind"] = "area"
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    bad = client.post(URL, json={"sheet_id": SHEET, "trade": "plumbing",
                                 "marks": [{"mark": "P-1A", "condition": "P-1"}]}, headers=HDR).json()
    assert bad["proposed_count"] == 0 and "not a count" in json.dumps(bad.get("refused"))
    area["measure_kind"] = "count"
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    # a region: only the P-1 tag left of x 0.15 (the tags sit at x 50 and 150 of 600)
    doc["shapes"] = []
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    part = client.post(URL, json={"sheet_id": SHEET, "trade": "plumbing", "marks": [{"mark": "P-1"}],
                                  "region": [0.0, 0.0, 0.15, 1.0]}, headers=HDR).json()
    assert part["proposed_count"] == 1 and part["counts"][0]["outside_region"] == 1
