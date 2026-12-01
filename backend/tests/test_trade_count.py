"""trade_takeoff / count_takeoff read each fixture once: header, legend and TOTAL rows are never marks, an unindexed
schedule's mark column is not fixtures, a floor drawn twice on one sheet is read once, split tags pair correctly, and a
disagreement with the schedule says which number is carried. Fixtures are small drawn pages; the job-shaped tests mirror
the live counts of 2026-10-18 (Restaurant Multi-Trade, Set R, the fitness club set)."""
import pdf_fixtures as fitz
import pytest

import plan_views
import trade_count
from test_agent_shapes import HDR, ws  # noqa: F401 — ws is a fixture


@pytest.fixture(autouse=True)
def _tool_markers_on(monkeypatch):
    """These tests pin the marker-placement path, which is off by default since 2026-10-18 (owner: counts on the canvas come
    from the symbol sweep only; main.TOOL_COUNT_MARKERS). The default is pinned in test_count_takeoff
    test_by_default_the_count_tools_place_no_markers_of_their_own."""
    import main
    monkeypatch.setattr(main, "TOOL_COUNT_MARKERS", True)


SHEET = "plan.pdf#2"
COUNT = "/api/projects/p1/canvas/count-takeoff"
TRADE = "/api/projects/p1/canvas/trade-takeoff"


def _cells(**kw):
    return {k.replace("_", " "): {"text": v} for k, v in kw.items()}


def _save(root, draw, size=(1224, 792)):
    source = root / "p1" / "source"
    source.mkdir(exist_ok=True)
    doc = fitz.open()
    doc.new_page(width=600, height=400)              # page 1: the schedule's sheet (the index says so)
    draw(doc.new_page(width=size[0], height=size[1]))
    doc.save(source / "plan.pdf")
    doc.close()


# ── schedule rows ─────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("mark,cells,why", [
    # Multi-Trade P3.0 WATER FIXTURE LOAD CALCULATIONS: the TOTALS row was counted as a fixture
    ("TOTALS", {"MARK": "TOTALS", "FIXTURE/EQUIPMENT": "TOTALS", "QUANTITY": "TOTALS", "WATER TOTAL F.U. PER FIXT.": "20.25"},
     "a total row"),
    ("ST", {"MARK": "ST", "FIXTURE": "SUBTOTAL", "QTY": "14"}, "a total row"),
    ("GT", {"MARK": "GT", "DESCRIPTION": "GRAND TOTAL"}, "a total row"),
    # Multi-Trade E1.0 symbol legend: "A | LIGHT FIXTURE & FIXTURE LETTER | CEILING"
    ("A", {"SYMBOL": "A", "DESCRIPTION": "LIGHT FIXTURE & FIXTURE LETTER", "MOUNTING": "CEILING"}, "a legend row"),
    # Multi-Trade A-sheet finish legend: the header repeated as a row
    ("SYM", {"SYM": "SYM", "DESCRIPTION": "DESCRIPTION", "ALTERNATE/NOTES": "ALTERNATE/NOTES"}, "a heading row"),
    ("MARK", {"MARK": "MARK", "DESCRIPTION": "FIXTURE"}, "a heading row"),
    ("X1", {"MARK": "X1", "DESCRIPTION": "DESCRIPTION"}, "a heading row"),
    ("QTY", {"TYPE": "QTY"}, "a heading row"),
])
def test_header_legend_and_total_rows_are_never_marks(mark, cells, why):
    assert trade_count.row_reason(mark, cells) == why


@pytest.mark.parametrize("mark,cells", [
    ("A", {"NO.": "A", "LOCATION": "KITCHEN", "DESCRIPTION": "2x4 T-GRID LED TROFFER", "#": "-", "LAMP TYPE": "LED"}),
    ("S-1", {"MARK": "S-1", "FIXTURE/EQUIPMENT": "HAND SINK", "QUANTITY": "2", "WATER CW F.U. PER FIXT.": "1.0"}),
    ("GR", {"TYPE": "GR", "DESCRIPTION": "6\" RETROFIT REFLECTOR - WHITE", "QTY": "49"}),
    ("P-6A", {"MARK": "P-6A", "FIXTURE": "ADA SHOWER"}),
    ("EM4", {"COL1": "EM4", "COL4": "EMERGENCY LIGHT FROG EYE", "MOUNTING TYPE": "WALL"}),
])
def test_real_fixture_rows_stay_marks(mark, cells):
    assert trade_count.row_reason(mark, cells) is None


SET_F = {"rooms": [], "tables": [
    {"sheet": "plan.pdf#8", "kind": "equipment", "title": None, "region": [0.24, 0.03, 0.39, 0.56], "rows": [
        {"key": "A", "cells": _cells(SYMBOL="A", DESCRIPTION="LIGHT FIXTURE & FIXTURE LETTER", MOUNTING="CEILING")},
        {"key": "J", "cells": _cells(SYMBOL="J", DESCRIPTION="JUNCTION BOX", MOUNTING="WALL")}]},
    {"sheet": "plan.pdf", "kind": "equipment", "title": {"text": "WATER FIXTURE LOAD CALCULATIONS"},
     "region": [0.5, 0.5, 0.66, 0.72], "rows": [
        {"key": "S-1", "cells": _cells(MARK="S-1", **{"FIXTURE/EQUIPMENT": "HAND SINK", "QUANTITY": "2",
                                                      "WATER CW F.U. PER FIXT.": "1.0"})},
        {"key": "L-1", "cells": _cells(MARK="L-1", **{"FIXTURE/EQUIPMENT": "LAVATORY", "QUANTITY": "1",
                                                      "WATER CW F.U. PER FIXT.": "1.0"})},
        {"key": "TOTALS", "cells": _cells(MARK="TOTALS", **{"FIXTURE/EQUIPMENT": "TOTALS", "QUANTITY": "TOTALS",
                                                            "WATER TOTAL F.U. PER FIXT.": "20.25"})}]},
    {"sheet": "plan.pdf", "kind": "equipment", "title": None, "region": [0.07, 0.54, 0.42, 0.77], "rows": [
        {"key": "A", "cells": _cells(**{"NO.": "A", "DESCRIPTION": "2x4 T-GRID LED TROFFER", "#": "-", "LAMP TYPE": "LED"})},
        {"key": "AE", "cells": _cells(**{"NO.": "AE", "DESCRIPTION": "2x4 T-GRID LED TROFFER", "#": "-", "LAMP TYPE": "LED"})}]}]}


def test_set_f_plumbing_marks_leave_out_the_totals_row(monkeypatch):
    """Live 2026-10-18, Multi-Trade: "TOTALS" from the load-calculation table became a plumbing mark."""
    import main
    monkeypatch.setattr(main.plan_index, "graph", lambda d: SET_F)
    marks, schedules = main._trade_marks("p1", "plumbing")
    assert [m["mark"] for m in marks] == ["S-1", "L-1"] and marks[0]["description"] == "HAND SINK"
    assert schedules[0]["table"] == 1


def test_set_f_lighting_a_is_the_troffer_never_the_symbol_legend(monkeypatch):
    """Live 2026-10-18, Multi-Trade: "A" (16 troffers, a real type) was described from E1.0's symbol legend row "LIGHT FIXTURE
    & FIXTURE LETTER", the first table in the index with an A row. The legend is never a schedule."""
    import main
    monkeypatch.setattr(main.plan_index, "graph", lambda d: SET_F)
    marks, schedules = main._trade_marks("p1", "lighting")
    assert [m["mark"] for m in marks] == ["A", "AE"] and [s["table"] for s in schedules] == [2]
    assert main._schedule_rows_by_mark("p1", ["A"])["A"]["description"] == "2x4 T-GRID LED TROFFER"
    assert main._schedule_rows_by_mark("p1", ["A"], [2])["A"]["description"] == "2x4 T-GRID LED TROFFER"
    assert trade_count.is_legend_table(SET_F["tables"][0]) and not trade_count.is_legend_table(SET_F["tables"][2])


def test_a_mark_column_is_never_read_as_its_own_quantity(monkeypatch):
    """A NO. column holding the marks themselves is not a quantity."""
    import main
    graph = {"tables": [{"sheet": "p", "kind": "equipment", "title": {"text": "LIGHT FIXTURE SCHEDULE"}, "rows": [
        {"key": "3", "cells": _cells(**{"NO.": "3", "DESCRIPTION": "DOWNLIGHT"})}]}]}
    monkeypatch.setattr(main.plan_index, "graph", lambda d: graph)
    assert main._schedule_rows_by_mark("p1", ["3"])["3"]["qty"] is None


# ── tags on a sheet ───────────────────────────────────────────────────────────────────────────────────────────────

def _hit(x, y, worded=False):
    return {"center_norm": [x, y], "bbox_norm": [x - 0.004, y - 0.003, x + 0.004, y + 0.003], "row_text": worded}


def test_an_unindexed_schedule_column_is_not_fixtures_but_tags_down_one_wall_are():
    """Live 2026-10-18, Multi-Trade P2.0: the SANITARY SEWER LOAD CALC. table (not in the plan index) counted one of each
    fixture: HWC-1, L-1, S-1 | HD-1, FS-1 (not marks) | S-2, S-3, DF-1 down one column at one row pitch. Set G
    P101's showers P-6, P-6, P-6A are tagged down one wall at a pitch too, and are fixtures."""
    y = [0.361, 0.3739, 0.3866, 0.4249, 0.4378, 0.4514]
    table = {m: [_hit(0.5975, yy, worded=True)] for m, yy in zip(("HWC-1", "L-1", "S-1", "S-2", "S-3", "DF-1"), y)}
    table["S-1"].append(_hit(0.404, 0.2326))                              # the real hand sink on the plan
    out = trade_count.listing_columns(table)
    assert out == {(m, 0) for m in table}
    showers = {"P-6": [_hit(0.103, 0.602), _hit(0.103, 0.618)], "P-6A": [_hit(0.103, 0.634)],
               "P-3": [_hit(0.13, 0.44), _hit(0.13, 0.456), _hit(0.13, 0.472)]}
    assert trade_count.listing_columns(showers) == set()
    wall = {m: [_hit(0.1, yy)] for m, yy in zip(("P-3A", "P-1A", "P-1", "P-2A", "P-2"), (0.409, 0.431, 0.445, 0.461, 0.478))}
    assert trade_count.listing_columns(wall) == set(), "hand-placed tags at no one pitch"
    # P101's stalls: evenly spaced, tags right-aligned down the wall at one pitch, drawing (not words) beside them
    y = [0.4085 + 0.015 * k for k in range(6)]
    stalls = {"P-1": [_hit(0.1024, y[0]), _hit(0.1028, y[3]), _hit(0.1028, y[4]), _hit(0.1030, y[5])],
              "P-2A": [_hit(0.1018, y[1])], "P-2": [_hit(0.1019, y[2])]}
    assert trade_count.listing_columns(stalls) == set()
    assert trade_count.listing_columns({m: [{**h, "row_text": True} for h in hs] for m, hs in stalls.items()}), \
        "the same run with a description beside each mark is a schedule column"


def _views(*specs):
    return [{"title": t, "kind": k, "scale": sc, "enlarged": "ENLARGED" in t, "area": a, "y": y, "lo": lo, "hi": hi}
            for t, k, sc, a, y, lo, hi in specs]


def test_a_floor_drawn_twice_for_two_systems_is_counted_once():
    """Live 2026-10-18, Multi-Trade P2.0: WASTE AND VENT PLAN above WATER AND GAS PLAN, both tagging the two hand sinks."""
    views = _views(("PLUMBING WASTE AND VENT PLAN", "plan", 0.25, "", 0.50, 0.0, 0.9),
                   ("PLUMBING WATER AND GAS PLAN", "plan", 0.25, "", 0.97, 0.0, 0.9))
    marks = {"S-1": [_hit(0.40, 0.23), _hit(0.33, 0.40), _hit(0.32, 0.81), _hit(0.40, 0.69)],
             "S-3": [_hit(0.28, 0.35)], "DM-1": [_hit(0.24, 0.40)]}
    out = trade_count.plan_tags(marks, views, lambda pt: False)
    assert {m: len(v) for m, v in out["tags"].items()} == {"S-1": 2, "S-3": 1, "DM-1": 1}
    assert out["repeated"] == {"S-1": 2} and len(out["repeat_views"]) == 2


def test_plans_of_two_floors_add_up_and_an_enlarged_plan_counts_only_what_the_main_plan_lacks():
    floors = _views(("FIRST FLOOR PLUMBING PLAN", "plan", 0.125, "FIRST", 0.48, 0.0, 0.9),
                    ("SECOND FLOOR PLUMBING PLAN", "plan", 0.125, "SECOND", 0.97, 0.0, 0.9))
    marks = {"P-1": [_hit(0.2, 0.2), _hit(0.3, 0.2), _hit(0.2, 0.7)]}
    assert len(trade_count.plan_tags(marks, floors, lambda pt: False)["tags"]["P-1"]) == 3
    # Set G E201: ELECTRICAL POWER PLAN (1/8") beside BLACK CARD SPA POWER PLAN (1/4"), the same rooms again
    spa = _views(("ELECTRICAL POWER PLAN", "plan", 0.125, "", 0.98, 0.03, 0.42),
                 ("BLACK CARD SPA POWER PLAN", "plan", 0.25, "BLACK CARD SPA", 0.98, 0.42, 1.0))
    marks = {"M01": [_hit(0.15, 0.8)], "M02": [_hit(0.55, 0.5), _hit(0.6, 0.5)]}
    marks["M01"].append(_hit(0.5, 0.7))                                   # the same sconce, enlarged
    out = trade_count.plan_tags(marks, spa, lambda pt: False)
    assert {m: len(v) for m, v in out["tags"].items()} == {"M01": 1, "M02": 2}


def test_a_titled_schedule_beside_a_titled_plan_is_not_fixtures():
    """Live 2026-10-18, Multi-Trade P4.0: the PLUMBING ROUGH-IN SCHEDULE's S-1 / S-2 / S-2 rows read as tags."""
    views = _views(("PLUMBING ROUGH-IN PLAN", "plan", 0.25, "", 0.63, 0.0, 0.9),
                   ("PLUMBING ROUGH-IN SCHEDULE", "table", None, "SCHEDULE", 0.97, 0.26, 0.54))
    marks = {"S-1": [_hit(0.52, 0.25), _hit(0.45, 0.37), _hit(0.288, 0.838)], "S-2": [_hit(0.31, 0.36), _hit(0.288, 0.85)]}
    out = trade_count.plan_tags(marks, views, lambda pt: False)
    assert {m: len(v) for m, v in out["tags"].items()} == {"S-1": 2, "S-2": 1} and out["in_schedule"] == {"S-1": 1, "S-2": 1}
    assert len(trade_count.plan_tags(marks, views[1:], lambda pt: False)["tags"]["S-1"]) == 3, \
        "without a plan title read, no tag is dropped for a schedule title"


# ── drawn sheets: views, split tags, count_takeoff ─────────────────────────────────────────────────────────────────

def _two_plans(page):
    """Restaurant style: two plan bands, title + scale + drawing id at each band's bottom right, a load-calc table column
    in the top band."""
    for y, title, drawing in ((380, "PLUMBING WASTE AND VENT PLAN", "A"), (770, "PLUMBING WATER AND GAS PLAN", "B")):
        page.insert_text((700, y), title, fontsize=14)
        page.insert_text((960, y), "1/4\"=1'-0\"", fontsize=7)
        page.insert_text((1050, y), drawing, fontsize=12)
    for x, y in ((300, 120), (420, 300), (300, 520), (420, 690)):
        page.insert_text((x, y), "S-1", fontsize=8)
    page.insert_text((150, 250), "HWC-1", fontsize=8)
    page.insert_text((150, 640), "HWC-1", fontsize=8)
    for i, (mark, what) in enumerate((("HWC-1", "ADA WATER CLOSET"), ("L-1", "LAVATORY"), ("S-1", "HAND SINK"),
                                      ("S-2", "MOP SINK"))):          # SANITARY SEWER LOAD CALC., not indexed
        page.insert_text((900, 100 + 13 * i), mark, fontsize=8)
        page.insert_text((935, 100 + 13 * i), what, fontsize=8)
    page.insert_text((180, 90), "PROVIDE S-1 WITH FOOT PEDAL CONTROL PER NOTE", fontsize=7)


def test_plan_views_reads_both_title_styles(tmp_path):
    """Restaurant: TITLE  1/4"=1'-0"  [A] at the drawing's bottom right. Set G: [1] TITLE over SCALE: 1/8" = 1'-0"
    at its bottom left (E201: the power plan beside the 1/4" spa plan)."""
    import sheet_image
    doc = fitz.open()
    _two_plans(doc.new_page(width=1224, height=792))
    pf = doc.new_page(width=1224, height=792)
    for i in range(40):
        pf.insert_text((60 + 25 * i, 300), "P-3", fontsize=6)
    for x, n, title, scale in ((40, "1", "ELECTRICAL POWER PLAN", "1/8"), (560, "2", "BLACK CARD SPA POWER PLAN", "1/4")):
        pf.insert_text((x, 760), f"{n} {title}", fontsize=14)
        pf.insert_text((x + 18, 774), f"SCALE: {scale}\" = 1'-0\"", fontsize=6)
    doc.save(tmp_path / "v.pdf")
    doc.close()
    hz = sheet_image.find_tags(tmp_path, "v.pdf", ["S-1"])["views"]
    pf = sheet_image.find_tags(tmp_path, "v.pdf#2", ["P-3"])["views"]
    assert [(v["title"], v["kind"], v["scale"]) for v in hz] == [
        ("PLUMBING WASTE AND VENT PLAN", "plan", 0.25), ("PLUMBING WATER AND GAS PLAN", "plan", 0.25)]
    assert [(v["title"], v["scale"], v["area"]) for v in pf] == [
        ("ELECTRICAL POWER PLAN", 0.125, ""), ("BLACK CARD SPA POWER PLAN", 0.25, "BLACK CARD SPA")]
    assert plan_views.view_of((0.3, 0.2), hz) == 0 and plan_views.view_of((0.3, 0.7), hz) == 1
    assert plan_views.view_of((0.7, 0.5), pf) == 1 and plan_views.view_of((0.1, 0.5), pf) == 0


def test_lighting_tags_with_a_switch_leg_read_as_their_mark(tmp_path):
    """Live 2026-10-19, Restaurant Chili Georgetown E2: every fixture tagged "C1/ c" (mark, slash, switch leg) and the
    lighting count read 0 for all 12 marks. A pipe size "1/2" never reads as a mark "1"."""
    import sheet_image
    doc = fitz.open()
    pg = doc.new_page(width=1224, height=792)
    for i in range(5):
        pg.insert_text((60 + 80 * i, 200), "C1/", fontsize=6)
        pg.insert_text((75 + 80 * i, 200), "c", fontsize=6)
    for i in range(3):
        pg.insert_text((60 + 80 * i, 300), "A2/b", fontsize=6)
    pg.insert_text((60, 400), "1/2", fontsize=6)
    doc.save(tmp_path / "e.pdf")
    doc.close()
    got = sheet_image.find_tags(tmp_path, "e.pdf", ["C1", "A2", "1"])["marks"]
    assert {k: len(v) for k, v in got.items()} == {"C1": 5, "A2": 3, "1": 0}


@pytest.fixture
def two_plans(ws):  # noqa: F811
    client, root = ws
    _save(root, _two_plans)
    return client, root


def test_count_takeoff_reads_a_floor_drawn_twice_once_and_skips_the_unindexed_table(two_plans):
    """Live 2026-10-18, Multi-Trade P2.0: 18 markers (S-1 5, HWC-1 3, ...) where the plan shows 8."""
    client, _ = two_plans
    out = client.post(COUNT, json={"sheet_id": SHEET, "trade": "plumbing",
                                   "marks": [{"mark": m} for m in ("S-1", "HWC-1", "L-1", "S-2")]}, headers=HDR).json()
    by_mark = {r["mark"]: r for r in out["counts"]}
    assert {m: r["tags"] for m, r in by_mark.items()} == {"S-1": 2, "HWC-1": 1, "L-1": 0, "S-2": 0}
    assert by_mark["S-1"]["in_schedule"] == 1 and by_mark["S-1"]["repeated_on_another_plan"] == 2
    assert by_mark["S-1"]["in_notes"] == 1 and out["proposed_count"] == 3 and "plans_repeated" in out


@pytest.fixture
def split_tags(ws):  # noqa: F811
    client, root = ws

    def draw(page):
        page.insert_text((100, 100), "L", fontsize=8)          # the lavatory: "L | 1", one-letter word …
        page.insert_text((115, 100), "1", fontsize=8)          # … its "1" 18 pt to the right (Multi-Trade / Set R P2.0)
        page.insert_text((300, 100), "DF", fontsize=8)         # the fountain: "DF" over "1" …
        page.insert_text((302, 109), "1", fontsize=8)
        page.insert_text((305, 118), "2\"", fontsize=8)        # … with a pipe size '2"' beside the "1"
        page.insert_text((500, 100), "S", fontsize=8)          # a hand sink "S | 1" with a pipe size '2"' after it
        page.insert_text((512, 100), "1", fontsize=8)
        page.insert_text((540, 100), "2\"", fontsize=8)
        page.insert_text((700, 100), "A", fontsize=8)          # a light "A" over circuit "2": never "A-2" as well
        page.insert_text((700, 109), "2", fontsize=8)
    _save(root, draw, size=(900, 300))
    return client, root


def test_split_tags_pair_one_letter_marks_and_ignore_pipe_sizes(split_tags):
    """Live 2026-10-18: L-1 was missed on both Restaurant P2.0 sheets (Set R flagged "L-1 0 vs 1"; the lavatory is
    tagged) and the upper DF-1 on Multi-Trade was dropped beside a '2"' label."""
    client, _ = split_tags
    out = client.post(COUNT, json={"sheet_id": SHEET, "trade": "plumbing",
                                   "marks": [{"mark": m} for m in ("L-1", "DF-1", "S-1", "S-2", "A", "A-2")]},
                      headers=HDR).json()
    assert {r["mark"]: r["tags"] for r in out["counts"]} == {"L-1": 1, "DF-1": 1, "S-1": 1, "S-2": 0, "A": 1, "A-2": 0}


# ── job-shaped trade_takeoff regressions ──────────────────────────────────────────────────────────────────────────

def _grid(page, counts, x0=40, y0=60, step=40, per_row=28):
    i = 0
    for mark, n in counts.items():
        for _ in range(n):
            page.insert_text((x0 + step * (i % per_row), y0 + 30 * (i // per_row)), mark, fontsize=7)
            i += 1


def _schedule(title, rows, kind="equipment", heads=("TYPE", "DESCRIPTION", "QTY")):
    return {"sheet": "plan.pdf", "kind": kind, "title": {"text": title} if title else None, "region": [0, 0, 1, 1],
            "rows": [{"key": r[0], "cells": {h: {"text": v} for h, v in zip(heads, r) if v is not None}} for r in rows]}


PF_LIGHTS = {"A10": 2, "DECRGB": 3, "FBR": 26, "GR": 48, "HR": 8, "M01": 2, "M02": 4, "MM4": 2, "SR": 1}


def test_planet_fitness_plumbing_23_counts_the_showers_tagged_down_one_wall(ws, monkeypatch):  # noqa: F811
    """Live 2026-10-17, Set G P101: 23 fixtures. The shower tags P-6, P-6, P-6A sit down one wall at one pitch
    and are fixtures, not a schedule column."""
    import main
    client, root = ws
    counts = {"P-1": 4, "P-1A": 2, "P-2": 1, "P-2A": 1, "P-3": 6, "P-3A": 2, "P-5": 1}

    def draw(page):
        _grid(page, counts)
        for x in (100, 400):                                  # men's and women's showers
            for i, m in enumerate(("P-6", "P-6", "P-6A")):
                page.insert_text((x, 400 + 13 * i), m, fontsize=7)
    _save(root, draw)
    rows = [(m, m, None) for m in [*counts, "P-6", "P-6A"]]
    monkeypatch.setattr(main.plan_index, "graph", lambda d: {"rooms": [], "tables": [
        _schedule("PLUMBING FIXTURE SCHEDULE", rows, heads=("MARK", "FIXTURE", "QTY"))]})
    out = client.post(TRADE, json={"trade": "plumbing"}, headers=HDR).json()
    assert out["totals"] == {**counts, "P-6": 4, "P-6A": 2} and sum(out["totals"].values()) == 23


def test_restaurant_set_r_plumbing_reads_the_lavatory_and_matches_the_schedule(ws, monkeypatch):  # noqa: F811
    """Live 2026-10-18, Set R P2.0: 7 counted and "L-1 0 vs 1" flagged, but the lavatory IS tagged
    ("L | 1", checked by eye at 150 dpi): 8, every mark matching the load-calc QUANTITY, and TOTALS is no mark."""
    import main
    client, root = ws

    def draw(page):
        for x, (top, num) in zip(range(80, 900, 110), (("DM", "1"), ("S", "1"), ("S", "1"), ("S", "2"), ("S", "3"),
                                                        ("HWC", "1"), ("DF", "1"))):
            page.insert_text((x, 100), top, fontsize=8)
            page.insert_text((x, 109), num, fontsize=8)
        page.insert_text((100, 300), "L", fontsize=8)
        page.insert_text((115, 300), "1", fontsize=8)
    _save(root, draw)
    q = {"DM-1": "1", "S-1": "2", "S-2": "1", "S-3": "1", "L-1": "1", "HWC-1": "1", "DF-1": "1"}
    rows = [(m, m.split("-")[0], n, "1.0") for m, n in q.items()] + [("TOTALS", "TOTALS", "TOTALS", "TOTALS")]
    monkeypatch.setattr(main.plan_index, "graph", lambda d: {"rooms": [], "tables": [_schedule(
        "WATER FIXTURE LOAD CALCULATIONS", rows, heads=("MARK", "FIXTURE/EQUIPMENT", "QUANTITY", "WATER CW F.U. PER FIXT."))]})
    out = client.post(TRADE, json={"trade": "plumbing"}, headers=HDR).json()
    assert out["totals"] == {m: int(n) for m, n in q.items()} and sum(out["totals"].values()) == 8
    assert "TOTALS" not in out["marks"] and "schedule_differences" not in out and out["marks_not_tagged"] == []


def test_restaurant_set_r_lighting_counts_hold_and_descriptions_come_from_the_schedule(ws, monkeypatch):  # noqa: F811
    """Live 2026-10-18, Set R E3.0: A10 C8 AE5 EM4 2 D2 B2 H1 from an untitled schedule (COL1..COL4
    headings), with a symbol legend elsewhere in the set that also has an "A" row."""
    import main
    client, root = ws
    counts = {"A": 10, "C": 8, "AE": 5, "EM4": 2, "D": 2, "B": 2, "H": 1}
    _save(root, lambda page: _grid(page, counts))
    sched = _schedule(None, [(m, f"{m} LUMINAIRE", "LED") for m in counts] + [("ERB", "REMOTE BATTERY PACK", None)],
                      heads=("COL1", "COL4", "LAMP TYPE"))
    legend = {"sheet": "plan.pdf#9", "kind": "equipment", "title": None, "region": [0, 0, 1, 1], "rows": [
        {"key": "A", "cells": _cells(SYMBOL="A", DESCRIPTION="LIGHT FIXTURE & FIXTURE LETTER", MOUNTING="CEILING")}]}
    monkeypatch.setattr(main.plan_index, "graph", lambda d: {"rooms": [], "tables": [legend, sched]})
    out = client.post(TRADE, json={"trade": "lighting"}, headers=HDR).json()
    assert out["totals"] == counts and out["marks_not_tagged"] == ["ERB"]
    assert "LIGHT FIXTURE" not in str(out["descriptions"])


def test_a_mark_the_plans_never_tag_carries_the_schedule_qty_and_says_so():
    import main
    checks = main._trade_checks({"S-1": 2}, {"S-1": {"qty": 2}, "L-1": {"qty": 1}, "X": {"qty": None}}, {"S-1": "p#5"})
    assert [(c["mark"], c["carried"], c["trusted"]) for c in checks] == [("L-1", 1, "schedule")]
    assert "not tagged on the plans" in checks[0]["says"] and "carried 1, the schedule QTY" in checks[0]["says"]


# ── mo004 (2026-10-18 suite evaluation, 51-sheet set + 826-page spec book) ─────────────────────────────────────────

def test_two_enlarged_plans_of_the_same_restrooms_count_once_and_of_two_rooms_add_up():
    """mo004 P-201: DOMESTIC WATER PLAN ENLARGED beside SANITARY PLAN ENLARGED, the same restrooms tagged twice: SH-1
    came out 22 for 11 showers."""
    same = _views(("DOMESTIC WATER PLAN ENLARGED", "plan", 0.25, "", 0.96, 0.13, 0.58),
                  ("SANITARY PLAN ENLARGED", "plan", 0.25, "", 0.96, 0.58, 1.0))
    marks = {"SH-1": [_hit(0.2, 0.5), _hit(0.3, 0.5), _hit(0.65, 0.5), _hit(0.75, 0.5)], "UR-1": [_hit(0.25, 0.6), _hit(0.7, 0.6)]}
    out = trade_count.plan_tags(marks, same, lambda pt: False)
    assert {m: len(v) for m, v in out["tags"].items()} == {"SH-1": 2, "UR-1": 1}
    rooms = _views(("ENLARGED RESTROOM PLAN", "plan", 0.25, "RESTROOM", 0.96, 0.13, 0.58),
                   ("ENLARGED KITCHEN PLAN", "plan", 0.25, "KITCHEN", 0.96, 0.58, 1.0))
    assert len(trade_count.plan_tags(marks, rooms, lambda pt: False)["tags"]["SH-1"]) == 4


def test_plan_views_reads_a_title_whose_scale_line_touches_it():
    """mo004 P-201: the SCALE: 1/4" = 1'-0" line's box starts 0.2 pt inside the title's descent, and neither view was read."""
    W, H = 2592.0, 1728.0
    words = [(1508.0, 1630.5, 1608.2, 1664.6, "SANITARY", 1, 1, 0), (1612.0, 1630.5, 1660.0, 1664.6, "PLAN", 1, 1, 1),
             (1664.0, 1630.5, 1790.0, 1664.6, "ENLARGED", 1, 1, 2),
             (1508.0, 1664.3, 1535.1, 1677.2, "SCALE:", 2, 0, 0), (1538.0, 1664.3, 1548.0, 1677.2, "1/4\"", 2, 0, 1),
             (1550.0, 1664.3, 1555.0, 1677.2, "=", 2, 0, 2), (1557.0, 1664.3, 1575.0, 1677.2, "1'-0\"", 2, 0, 3)]
    words += [(100.0 + 30 * i, 400.0, 120.0 + 30 * i, 412.0, "SH-1", 3, i, 0) for i in range(20)]
    views = plan_views.views_from_words(words, lambda r: {"bbox_norm": [r[0] / W, r[1] / H, r[2] / W, r[3] / H]})
    assert [(v["title"], v["kind"], v["enlarged"], v["scale"]) for v in views] == [
        ("SANITARY PLAN ENLARGED", "plan", True, 0.25)]


def test_a_schedule_row_naming_two_marks_gives_both(monkeypatch):
    """mo004 P-601: "WC-1, 2" and "UR-1, 2" are one row each; WC-1/WC-2/UR-1/UR-2 were dropped as no mark."""
    import main
    graph = {"tables": [{"sheet": "p", "kind": "equipment", "title": {"text": "PLUMBING FIXTURE SCHEDULE"}, "rows": [
        {"key": "WC-1, 2", "cells": _cells(MARK="WC-1, 2", DESCRIPTION="WATER CLOSET")},
        {"key": "UR-1,UR-2", "cells": _cells(MARK="UR-1,UR-2", DESCRIPTION="URINAL")},
        {"key": "SP - 1", "cells": _cells(MARK="SP - 1", DESCRIPTION="SUMP PUMP")},
        {"key": "L-1", "cells": _cells(MARK="L-1", DESCRIPTION="LAVATORY")}]}]}
    monkeypatch.setattr(main.plan_index, "graph", lambda d: graph)
    marks, _ = main._trade_marks("p1", "plumbing")
    assert [m["mark"] for m in marks] == ["WC-1", "WC-2", "UR-1", "UR-2", "SP-1", "L-1"]
    assert marks[1]["description"] == "WATER CLOSET"


@pytest.mark.parametrize("number,general", [("P-001", True), ("P0.0", True), ("E001", True), ("P0.1", True),
                                            ("P-101", False), ("P1.0", False), ("P-601", False), ("E-104", False)])
def test_a_disciplines_zero_series_sheet_is_its_legend(number, general):
    """mo004 P-001 PLUMBING SYMBOLS LEGEND: GCO and CO were counted from the legend."""
    import main
    assert bool(main._GENERAL_SHEET.match(number)) is general


def test_an_isometric_titled_beside_its_id_bubble_is_a_drawing_and_its_tags_are_not_fixtures_again():
    """Live 2026-10-27, Office Building P202A: "2  AOB - SECOND FLOOR ISOMETRIC" (the id in its own bubble, no scale) beside
    "1  AOB - SECOND FLOOR PLAN - PLUMBING"; the isometric re-tags S-1 and OB-1, which were counted 2 each for 1."""
    W, H = 3024.0, 2160.0
    words = [(125.0, 1281.0, 137.0, 1304.0, "1", 176, 5, 0)]
    words += [(x0, 1281.0, x1, 1304.0, t, 176, 6, i) for i, (x0, x1, t) in enumerate(
        ((199, 243, "AOB"), (248, 255, "-"), (261, 348, "SECOND"), (354, 425, "FLOOR"), (430, 484, "PLAN"), (489, 496, "-"),
         (502, 613, "PLUMBING")))]
    words += [(113.0, 1314.0, 130.0, 1326.0, "1/8\"", 176, 4, 0), (132.0, 1314.0, 138.0, 1326.0, "=", 176, 4, 1),
              (140.0, 1314.0, 159.0, 1326.0, "1'-0\"", 176, 4, 2)]
    words += [(1853.0, 1281.0, 1864.0, 1304.0, "2", 179, 0, 0)]
    words += [(x0, 1281.0, x1, 1304.0, t, 179, 1, i) for i, (x0, x1, t) in enumerate(
        ((1927, 1970, "AOB"), (1976, 1983, "-"), (1988, 2076, "SECOND"), (2082, 2152, "FLOOR"), (2158, 2272, "ISOMETRIC")))]
    words += [(100.0 + 30 * i, 400.0, 120.0 + 30 * i, 410.0, "S-1", 3, i, 0) for i in range(30)]     # the sheet's body text
    views = plan_views.views_from_words(words, lambda r: {"bbox_norm": [r[0] / W, r[1] / H, r[2] / W, r[3] / H]})
    assert [(v["title"], v["kind"], v["schematic"], v["area"]) for v in views] == [
        ("AOB - SECOND FLOOR PLAN - PLUMBING", "plan", False, "AOB SECOND"),
        ("AOB - SECOND FLOOR ISOMETRIC", "other", True, "AOB SECOND ISOMETRIC")]
    marks = {"S-1": [_hit(1234 / W, 480 / H), _hit(2221 / W, 1007 / H)], "OB-1": [_hit(1234 / W, 421 / H), _hit(2298 / W, 954 / H)],
             "WC-1": [_hit(1052 / W, 476 / H), _hit(1144 / W, 488 / H)]}
    out = trade_count.plan_tags(marks, views, lambda pt: False)
    assert {m: len(v) for m, v in out["tags"].items()} == {"S-1": 1, "OB-1": 1, "WC-1": 2}
    # an isometric sheet with no plan on it keeps its tags (nothing else on that sheet draws them)
    alone = [v for v in views if v["schematic"]]
    assert len(trade_count.plan_tags(marks, alone, lambda pt: False)["tags"]["S-1"]) == 2


def test_a_keyed_notes_legend_beside_the_plan_is_not_fixtures():
    """Plumbing trade check 2026-11-21: a P-sheet's SHEET KEYED NOTES list (tags 1, 2, 3, [4], 5, 6 in boxes, each with its
    note wrapping to a different number of lines, and note 4 not asked for) was counted as one more fixture per mark:
    the rows have no one pitch, so the schedule-column rule missed it."""
    y = [0.2402, 0.2841, 0.3096, 0.3976, 0.4421]          # note 4 (0.353) is not a mark of this count
    legend = {m: [_hit(0.770, yy, worded=True)] for m, yy in zip(("1", "2", "3", "5", "6"), y)}
    plan = {"1": [_hit(0.55, 0.18), _hit(0.43, 0.18)], "2": [_hit(0.56, 0.18)], "3": [_hit(0.44, 0.17)],
            "5": [_hit(0.47, 0.10)], "6": [_hit(0.48, 0.10)]}
    marks = {m: plan[m] + legend[m] for m in plan}
    read = trade_count.plan_tags(marks, [], lambda pt: False)
    assert {m: len(v) for m, v in read["tags"].items()} == {"1": 2, "2": 1, "3": 1, "5": 1, "6": 1}
    # tags with drawing (not words) beside them, or the same mark down one wall, stay fixtures
    assert not trade_count.listing_columns({m: [_hit(0.770, yy)] for m, yy in zip(("1", "2", "3"), y)})
    assert not trade_count.listing_columns({"1": [_hit(0.77, yy, worded=True) for yy in y[:4]]})


def test_a_title_numeral_twice_the_tag_size_is_not_a_fixture():
    """Plumbing trade check 2026-11-21: 'PLUMBING - LEVEL 1 - AREA A' under each plan put a marker on keynote 1."""
    def hit(x, y, h):
        return {"center_norm": [x, y], "bbox_norm": [x - 0.003, y - h / 2, x + 0.003, y + h / 2], "row_text": False}
    tags = [hit(0.3 + 0.03 * k, 0.4, 0.0055) for k in range(6)]
    marks = {"1": tags + [hit(0.29, 0.96, 0.011)]}
    assert len(trade_count.plan_tags(marks, [], lambda pt: False)["tags"]["1"]) == 6
    # too few tags to say what size a tag is: nothing is dropped
    assert len(trade_count.plan_tags({"1": tags[:2] + [hit(0.29, 0.96, 0.011)]}, [], lambda pt: False)["tags"]["1"]) == 3
