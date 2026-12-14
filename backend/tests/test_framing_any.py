"""framing_any: framing on any vector plan, never an empty answer (live 2026-10-19, owner: "make sure were not refusing to
do takeoffs on this stuff across unseen projects"). Bank types its walls with tags and a WALL LEGEND in
outlined lettering; Restaurant keeps its types on another sheet; USDA Mt Sterling has no legend at all."""
import math
import pdf_fixtures as fitz
import pytest

import framing_any as fa
from test_agent_shapes import HDR, _read_doc, ws  # noqa: F401 — ws is a fixture


def L(text, x0, y0, x1=None, y1=None):
    return {"text": text, "bbox": [x0, y0, x1 if x1 is not None else x0 + 0.02, y1 if y1 is not None else y0 + 0.004]}


LEGEND = [L("WALL LEGEND", 0.15, 0.09, 0.19, 0.098),
          L("SS-358", 0.06, 0.30), L('20 GA 3 5/8" METAL STUDS AT 16" O.C.', 0.18, 0.32, 0.25),
          L("GYPSUM BOARD BOTH SIDES", 0.18, 0.34, 0.24),
          L("SS-6-BR", 0.06, 0.45), L("FACE BRICK WITH COLORED MORTAR", 0.18, 0.46, 0.25),
          L('6" 20 GA METAL STUDS AT 16" O.C.', 0.18, 0.50, 0.25), L("GYPSUM BOARD", 0.18, 0.53, 0.21),
          L("SS-6", 0.06, 0.37), L('20 GA 6" METAL STUDS AT 16" O.C.', 0.18, 0.39, 0.25),
          L("OUTSIDE", 0.08, 0.47), L("4", 0.07, 0.60), L("OPEN", 0.10, 0.62)]
PLAN = [L("SS-6-BR", 0.39, 0.16), L("SS-6-BR", 0.39, 0.73), L("SS-6-ST", 0.39, 0.32), L("SS-358", 0.50, 0.14),
        L("OFFICE SS-358", 0.50, 0.38, 0.53), L("SS-358", 0.57, 0.38)]


def test_the_legend_is_read_from_its_own_column_with_each_types_build_up():
    pc = {"SS-6-BR": 2, "SS-358": 3, "SS-6-ST": 1, "SS-6": 1}
    leg = fa.legend_types({"a.pdf#4": LEGEND + PLAN}, pc)
    by = {t["label"]: t for t in leg["types"]}
    assert set(by) == {"SS-358", "SS-6-BR", "SS-6"}           # "4" and "OPEN" are a grid bubble and a room word
    assert by["SS-6-BR"]["stud_in"] == 6.0 and "FACE BRICK" in by["SS-6-BR"]["text"]   # its own lines, not a plan tag's
    assert by["SS-358"]["board_sides"] == 2 and "FACE BRICK" not in by["SS-6"]["text"]


def test_a_door_or_room_number_near_the_legend_is_never_a_wall_type():
    """Live 2026-10-19, Coffee Shop Georgetown A-1.0: door tag "100A" sat near the legend title and on the plan, and framing
    booked a wall type "100A"."""
    pc = {"SS-6-BR": 2, "SS-358": 3, "SS-6": 1, "100A": 1}
    leg = fa.legend_types({"a.pdf#4": LEGEND + [L("100A", 0.10, 0.20)] + PLAN + [L("100A", 0.45, 0.50)]}, pc)
    assert "100A" not in {t["label"] for t in leg["types"]}


@pytest.mark.parametrize("title,ok", [("WALL LEGEND", True), ("WALL TYPES", True), ("EXTERIOR WALL TYPES", True),
                                      ("WALL & PARTITION TYPES", True), ("PARTITION TYPES:", True),
                                      ("WALL TYPE TAG. REFER TO WALL TYPE SHEET A001", False), ("SHEAR WALL SCHEDULE", False),
                                      ("INTERIOR WALL ASSEMBLIES", True), ("WALL ASSEMBLY NOTES:", False)])
def test_a_legend_title_is_the_whole_line_never_a_note_that_mentions_one(title, ok):
    assert bool(fa.LEGEND_TITLE.match(title)) is ok


# Joplin G-111 (real page fractions): each type a circled letter with its title beside it, grid bubbles at the margin
BUBBLE_LEGEND = [L("PARTITION TYPE", 0.056, 0.561, 0.081, 0.566),
                 L("A", 0.070, 0.290, 0.073, 0.297), L("GYPSUM BOARD BOTH SIDES", 0.078, 0.283, 0.123, 0.288),
                 L("NON-RATED - TYPICAL", 0.078, 0.288, 0.105, 0.292), L("METAL STUDS", 0.118, 0.155, 0.14, 0.16),
                 L("B", 0.191, 0.290, 0.195, 0.298), L("CMU WALL TO STRUCTURE ABOVE", 0.199, 0.284, 0.252, 0.288),
                 L("K", 0.321, 0.290, 0.324, 0.297), L("GYPSUM BOARD ONE SIDE ONLY, CEILING", 0.33, 0.282, 0.395, 0.287),
                 L("C", 0.038, 0.372, 0.041, 0.379), L("D", 0.038, 0.131, 0.041, 0.138),       # grid bubbles
                 L("NON-FIRE", 0.583, 0.824, 0.598, 0.829),
                 L("UNLESS NOTED OTHERWISE ON THE FLOOR PLAN, ALL INTERIOR DRYWALL PARTITIONS", 0.74, 0.180, 0.876, 0.185),
                 L("INDICATED ON THE FLOOR PLAN DRAWING ARE TYPE 'A' PARTITIONS. WHERE OCCURS,", 0.74, 0.185, 0.874, 0.19),
                 L("UNLESS NOTED OTHERWISE, ALL INTERIOR MASONRY PARTITIONS", 0.74, 0.302, 0.843, 0.307),
                 L("INDICATED ON THE FLOOR PLAN DRAWING ARE TYPE 'B' PARTITIONS. WHERE OCCURS,", 0.74, 0.307, 0.874, 0.312)]


def test_a_legend_of_circled_letters_its_suffixed_tags_and_its_unless_noted_type():
    """Joplin A-101 (types on G-111): the legend names its types by a circled letter with the title beside it, so the
    reader found only a bogus 'NON-FIRE' type; the plan tags A3 (type A on 6" studs) and leaves the rest to note 3. A
    bare letter is a grid bubble unless a wall title sits beside it, and a tag only in the plan's tag lettering."""
    pc = {"A": 5, "B": 6, "K": 2, "C": 7, "D": 4, "A3": 24}
    leg = fa.legend_types({"g.pdf#5": BUBBLE_LEGEND}, pc)
    by = {t["label"]: t for t in leg["types"]}
    assert set(by) == {"A", "B", "K"} and "GYPSUM BOARD BOTH SIDES" in by["A"]["text"]
    plan = [L("A3", 0.6, 0.6, 0.6045, 0.6056), L("B", 0.55, 0.64, 0.5525, 0.6456),      # 9.6 pt tags
            L("A", 0.038, 0.852, 0.041, 0.8584),                                         # an 11.1 pt grid bubble
            L("K", 0.157, 0.309, 0.159, 0.3142), L("B2/ A-621", 0.5, 0.5, 0.52, 0.5056)]  # a window mark, a section mark
    labels = set(by) | fa.suffixed_labels(set(by), plan)
    assert labels == {"A", "B", "K", "A3"}
    assert sorted(t["label"] for t in fa.plan_tags(plan, labels, 100.0, 100.0)) == ["A3", "B"]
    assert fa.note_default({"g.pdf#5": BUBBLE_LEGEND}, labels)["label"] == "A"     # drywall's note, not masonry's B


def test_a_numbered_note_is_never_a_build_up_line():
    assert fa._buildup_line('6" 20 GA METAL STUDS AT 16" O.C.')
    assert not fa._buildup_line("5. REFER TO A110 AND A120 FOR LOCATIONS OF PLYWOOD BLOCKING AND CEMENT BOARD")


class _M:
    def __init__(self, c, lo, hi, faces):
        self.c, self.lo, self.hi = c, lo, hi
        self.faces = [type("F", (), {"c": f})() for f in faces]


def test_a_merged_line_holding_both_faces_of_a_partition_is_a_wall():
    # page fractions on a 100 ft x 100 ft sheet: faces 0.41 ft apart (3-5/8" + board) merged into one line
    walls, rest = fa.merged_walls([_M(0.5, 0.1, 0.3, [0.5, 0.5041]), _M(0.7, 0.1, 0.3, [0.7, 0.7005])], "h", 100.0, 100.0)
    assert len(walls) == 1 and abs(walls[0]["t"] - 0.41) < 0.01 and abs(walls[0]["a1"] - walls[0]["a0"] - 20) < 1e-6
    assert len(rest) == 1                                       # 0.05 ft apart: a door frame or a casework line


def test_thin_double_lines_are_walls_and_a_repeating_pattern_is_not():
    wall = [(10.0, 0.0, 20.0), (10.4, 0.0, 20.0)]
    assert len(fa.double_line_walls(wall, "h")) == 1
    hatch = [(10.0 + 0.4 * k, 0.0, 20.0) for k in range(6)]     # evenly spaced: tile, treads, a title block's rows
    assert fa.double_line_walls(hatch, "h") == []


def test_the_layers_of_one_assembly_are_one_wall():
    walls = [{"axis": "h", "c": 10.0, "a0": 0, "a1": 20, "t": 0.4}, {"axis": "h", "c": 10.8, "a0": 0, "a1": 20, "t": 0.33}]
    (w,) = fa.merge_assemblies(walls)
    assert w["layers"] == 2 and abs(w["t"] - 1.165) < 0.01


def _box(x0, y0, x1, y1, t=0.4, double=False):
    return [{"axis": "h", "c": y0, "a0": x0, "a1": x1, "t": t, "double": double},
            {"axis": "h", "c": y1, "a0": x0, "a1": x1, "t": t, "double": double},
            {"axis": "v", "c": x0, "a0": y0, "a1": y1, "t": t, "double": double},
            {"axis": "v", "c": x1, "a0": y0, "a1": y1, "t": t, "double": double}]


def test_tag_boxes_and_free_running_double_lines_are_not_walls():
    walls = _box(0, 0, 40, 30, double=True) + [
        {"axis": "h", "c": 15, "a0": 10, "a1": 12.5, "t": 0.6},                         # a tag's box around its text
        {"axis": "h", "c": 50, "a0": -30, "a1": 90, "t": 0.5, "double": True}]          # a grid line drawn double
    kept = fa.drop_false_walls(walls, text_at=[(11.0, 15.0)])
    assert len(kept) == 4


def test_the_outside_walls_of_a_drawing_and_its_partitions():
    walls = _box(0, 0, 40, 30) + [{"axis": "v", "c": 20, "a0": 0, "a1": 30, "t": 0.4}]
    for w in walls:
        w["group"] = 1
    fa.mark_exterior(walls)
    assert [w["side"] for w in walls] == ["exterior"] * 4 + ["interior"]


def test_tags_type_their_walls_and_untagged_walls_are_carried_as_option_a():
    walls = _box(0, 0, 40, 30) + [{"axis": "v", "c": 20, "a0": 0, "a1": 12, "t": 0.4},
                                  {"axis": "v", "c": 20, "a0": 15, "a1": 30, "t": 0.4},     # same line past a 3 ft door
                                  {"axis": "v", "c": 30, "a0": 0, "a1": 30, "t": 0.4}]
    for w in walls:
        w["group"] = 1
    fa.mark_exterior(walls)
    tags = [{"label": "SS-358", "at": (20.8, 5.0)}, {"label": "SS-6-BR", "at": (10.0, -3.5)}]
    assert fa.assign_types(walls, tags) == 2
    assert walls[4]["type"] == walls[5]["type"] == "SS-358" and walls[5]["type_from"] == "same wall line as a tag"
    legend = {"types": [{"label": "SS-358", "text": "3 5/8 STUDS GYPSUM BOARD BOTH SIDES"},
                        {"label": "SS-6-BR", "text": "FACE BRICK 6 STUDS", "side": None}]}
    decisions = fa.carry_untyped(walls, legend)
    assert walls[6]["type"] == "SS-358" and walls[6]["type_from"] == "drawn at the thickness of the walls tagged SS-358"
    assert all(w["type"] == "SS-6-BR" for w in walls[:4])        # an outside wall carries the outside type
    assert {d["carried"] for d in decisions} == {"SS-358", "SS-6-BR"} and all(d["options"][0].startswith("A:") for d in decisions)


def test_with_no_legend_untyped_walls_carry_stated_defaults():
    walls = _box(0, 0, 40, 30)
    for w in walls:
        w["group"] = 1
    fa.mark_exterior(walls)
    (d,) = fa.carry_untyped(walls, None)
    assert all(w["type"] == fa.DEFAULT_EXTERIOR["label"] for w in walls) and "no legend" in d["why"]


@pytest.mark.parametrize("lines,height,decision", [
    ([L("TOP OF STUD 12'-0\"", 0, 0)], 12.0, False),
    ([L("CLG. HT. 9'-0\"", 0, 0), L("CLG. HT. 9'-0\"", 0, 0), L("CEILING HEIGHT 10'-0\"", 0, 0)], 9.5, True),
    ([L("NOTES", 0, 0)], 10.0, True)])
def test_the_wall_height_is_the_sets_own_else_carried(lines, height, decision):
    h, src, dec = fa.wall_height({"a.pdf": lines})
    assert h == height and (dec is not None) is decision


def _plan_pdf(path):
    """A 40 x 30 ft building at 1 pt = 0.1 ft drawn in thin double lines, one partition, a tag, the legend on the sheet."""
    doc = fitz.open()
    for _ in range(15):
        doc.new_page(width=1200, height=800)
    p = doc.new_page(width=1200, height=800)

    def wall(x0, y0, x1, y1, t=4.0):
        if y0 == y1:
            p.draw_line((x0, y0 - t / 2), (x1, y1 - t / 2), width=0.3)
            p.draw_line((x0, y0 + t / 2), (x1, y1 + t / 2), width=0.3)
        else:
            p.draw_line((x0 - t / 2, y0), (x1 - t / 2, y1), width=0.3)
            p.draw_line((x0 + t / 2, y0), (x1 + t / 2, y1), width=0.3)
    wall(200, 200, 600, 200), wall(200, 500, 600, 500), wall(200, 200, 200, 500), wall(600, 200, 600, 500)
    wall(400, 200, 400, 500)
    p.insert_text((406, 300), "P1", fontsize=6)
    p.insert_text((900, 100), "WALL TYPES", fontsize=9)
    p.insert_text((860, 130), "P1", fontsize=8)
    p.insert_text((900, 140), '3-5/8" METAL STUDS @ 16" O.C. GYP. BD. EA. SIDE', fontsize=6)
    doc.save(path)


def test_the_route_frames_a_plan_with_no_hatch_legend_and_raises_its_decisions(ws):
    client, root = ws
    (root / "p1" / "source").mkdir()
    _plan_pdf(root / "p1" / "source" / "plan.pdf")
    out = client.post("/api/projects/p1/canvas/framing-takeoff", json={"sheet_id": "plan.pdf#16"}, headers=HDR).json()
    assert out["status"] == "done" and out["method"] == "wall linework + wall tags" and out["proposed_count"] >= 5
    assert abs(out["total_lf"] - 170) < 12 and abs(out["exterior_lf"] - 140) < 12
    by = {t["label"]: t for t in out["types"]}
    assert by["P1"]["lf_tagged"] > 25 and by["P1"]["board_sides"] == 2
    assert out["decisions_raised"] and any("height" in d.lower() for d in out["decisions_raised"])
    conds = [c for c in _read_doc(root)["conditions"] if c.get("trade") == "framing"]
    assert conds and "never ask" in out["next"]


def test_a_propose_false_framing_run_raises_no_decision_and_writes_nothing(ws):
    # review 2026-12-03: framing_takeoff propose:false left 2 open Decisions; it lists them instead
    client, root = ws
    (root / "p1" / "source").mkdir()
    _plan_pdf(root / "p1" / "source" / "plan.pdf")
    before = _read_doc(root)
    out = client.post("/api/projects/p1/canvas/framing-takeoff", json={"sheet_id": "plan.pdf#16", "propose": False},
                      headers=HDR).json()
    assert out["proposed_count"] == 0 and out["decisions_raised"] == []
    assert any("height" in d.lower() for d in out["decisions_not_raised"])
    assert client.get("/api/projects/p1/questions", headers=HDR).json().get("questions", []) == []
    after = _read_doc(root)
    assert after.get("shapes", []) == before.get("shapes", []) and after.get("conditions", []) == before.get("conditions", [])


def test_framing_run_twice_never_lands_its_runs_twice(ws):
    """Live 2026-10-19, Bank v2: framing ran on A-1.0 (framed on A-1.1) and on A-1.1 again in one turn: every
    run landed twice, 3,841 LF on the canvas for 1,920 LF of wall."""
    client, root = ws
    (root / "p1" / "source").mkdir()
    _plan_pdf(root / "p1" / "source" / "plan.pdf")
    first = client.post("/api/projects/p1/canvas/framing-takeoff", json={"sheet_id": "plan.pdf#16"}, headers=HDR).json()
    n = len(_read_doc(root)["shapes"])
    again = client.post("/api/projects/p1/canvas/framing-takeoff", json={"sheet_id": "plan.pdf#16"}, headers=HDR).json()
    assert first["proposed_count"] >= 5 and len(_read_doc(root)["shapes"]) == n
    assert again["proposed_count"] == 0 and again["already_on_canvas"] == first["proposed_count"]


# ── a wall is its two faces (owner 2026-10-20) ─────────────────────────────────────────────────────────────────────
def _strokes(h=(), v=()):
    return {"h": sorted(h), "v": sorted(v)}


def test_a_single_line_with_no_parallel_face_is_not_a_wall():
    """Live 2026-10-19, AU Associates A2.0: a full-height line down the corridor was framed as wall; Bank A-1.1 the
    same on its grid and section lines. A run is wall only where a second face runs beside it at wall spacing."""
    lone = {"axis": "v", "c": 50.0, "a0": 0.0, "a1": 90.0, "t": 0.4}
    strokes = _strokes(v=[(50.0, 0.0, 90.0), (51.6, 10.0, 30.0)])      # the nearest parallel line is 19" away
    assert fa.two_faced([lone], strokes) == []


def test_a_two_faced_wall_is_kept_only_where_both_faces_run():
    wall = {"axis": "h", "c": 10.2, "a0": 0.0, "a1": 60.0, "t": 0.4, "double": True}
    # the second face breaks for a 3 ft door (25..28) and stops at 40: past 40 the first line runs on alone
    strokes = _strokes(h=[(10.0, 0.0, 60.0), (10.4, 0.0, 25.0), (10.4, 28.0, 40.0)])
    (kept,) = fa.two_faced([wall], strokes)
    assert (kept["a0"], kept["a1"]) == (0.0, 40.0) and abs(kept["c"] - 10.2) < 1e-9 and abs(kept["t"] - 0.4) < 1e-9
    assert kept["double"] is True                                       # the reader's own facts ride along


def test_a_floor_pattern_is_not_a_walls_two_faces_but_a_layered_wall_is():
    """Live 2026-10-19, AU A2.0: the Reception's floor pattern (lines 6" apart) chained onto the wall beside it and a
    39" "assembly" ran W02 across the room."""
    pattern = [(10.0 + 0.5 * k, 0.0, 20.0) for k in range(7)]
    assert fa.face_pairs(pattern, 9.0, 14.0, 0.0, 20.0) == []
    layered = [(10.0, 0.0, 20.0), (10.2, 0.0, 20.0), (10.4, 0.0, 20.0)]  # stud, board and a layer line between
    assert (0.0, 20.0, 10.0, 10.4) in fa.face_pairs(layered, 9.9, 10.5, 0.0, 20.0)


def test_an_open_door_leaf_is_not_a_walls_face():
    """Lansing A101 (1/8" = 1'-0"): each classroom door's open leaf, a 3 ft box 1-3/4" thick, stands 3-4" off the grey
    existing toilet wall's edge; edge and leaf were read as a 4" wall, and joined across the corridor to the next door's
    leaf, framed 13 ft of M60 at each end of the corridor."""
    strokes = _strokes(v=[(191.1, 125.33, 131.33), (191.44, 128.38, 131.38), (191.58, 128.38, 131.38),
                          (197.0, 128.38, 131.38), (197.6, 128.38, 131.38)])     # ...and a 3 ft wall, 7" thick
    edge = {"axis": "v", "c": 191.34, "a0": 128.38, "a1": 131.33, "t": 0.48}
    assert fa.face_pairs(strokes["v"], 191.0, 191.7, 125.33, 131.38) == []
    assert fa.two_faced([edge], strokes) == []
    assert [w["c"] for w in fa.double_line_walls(strokes["v"], "v")] == [197.3]   # the leaf proposes no wall either
    wall = {"axis": "v", "c": 197.3, "a0": 128.38, "a1": 131.38, "t": 0.6}
    assert [(w["a0"], w["a1"]) for w in fa.two_faced([wall], strokes)] == [(128.38, 131.38)]
    # a 3 ft wall piece between two doors, a board layer line 1-1/2" inside one face: its faces end together, no leaf
    layered = [(300.0, 10.0, 13.0), (300.12, 10.0, 13.0), (300.5, 10.0, 13.0)]
    assert (10.0, 13.0, 300.0, 300.5) in fa.face_pairs(layered, 299.9, 300.6, 10.0, 13.0)


def _dimension_pdf(path):
    """A wall (two lines 0.4 ft apart at 1 pt = 0.1 ft) and, beside it, a 4" dimension: its two extension lines 0.4 ft
    apart cross the dimension line, a 45-degree tick on each crossing; and brick hatch slashes between the wall's faces."""
    doc = fitz.open()
    p = doc.new_page(width=1200, height=800)
    p.draw_line((200, 200), (600, 200), width=0.5), p.draw_line((200, 204), (600, 204), width=0.5)
    for x in range(204, 596, 4):
        p.draw_line((x, 204), (x + 4, 200), width=0.2)                 # hatch clipped to the wall's band
    p.draw_line((700, 100), (700, 180), width=0.2), p.draw_line((704, 100), (704, 180), width=0.2)
    p.draw_line((650, 110), (760, 110), width=0.2)
    for x in (700, 704):
        p.draw_line((x - 2.1, 112.1), (x + 2.1, 107.9), width=0.6)
    doc.save(path)


def test_a_dimensions_extension_lines_are_never_a_walls_faces(tmp_path):
    """Live 2026-10-19, Restaurant A110: the extension lines of every 8" wall dimension (two strokes 8" apart, out to the
    dimension strings) were framed as the A1 exterior wall, above and right of the building."""
    _dimension_pdf(tmp_path / "plan.pdf")
    plain = fa.page_lines(tmp_path, "plan.pdf#1", 120.0, 80.0)
    read = fa.page_lines(tmp_path, "plan.pdf#1", 120.0, 80.0, 0.1)
    assert {round(c, 1) for c, _, _ in plain["v"]} >= {70.0, 70.4}
    assert not any(69.9 < c < 70.5 for c, _, _ in read["v"])           # both extension lines carry a tick at an end
    assert {round(c, 1) for c, _, _ in read["h"]} >= {20.0, 20.4}       # the wall's faces stay, hatch and all
    ext = {"axis": "v", "c": 70.2, "a0": 10.0, "a1": 18.0, "t": 0.4}
    wall = {"axis": "h", "c": 20.2, "a0": 20.0, "a1": 60.0, "t": 0.4}
    assert [w["axis"] for w in fa.two_faced([ext, wall], read)] == ["h"]


def _ticked_face_pdf(path, poche=False):
    """A wall (faces 0.4 ft apart at 1 pt = 0.1 ft) with a dimension line running down to its lower face 5 pt from the
    wall's end, a 45-degree tick on the face; with ``poche``, the wall is an existing one, filled grey."""
    doc = fitz.open()
    p = doc.new_page(width=1200, height=800)
    if poche:
        p.draw_rect(fitz.Rect(200, 200, 600, 204), color=None, fill=(0.75, 0.75, 0.75))
    p.draw_line((200, 200), (600, 200), width=0.5), p.draw_line((200, 204), (600, 204), width=0.5)
    p.draw_line((595, 202.5), (595, 300), width=0.2)
    p.draw_line((593, 206), (597, 202), width=0.6)
    doc.save(path)


@pytest.mark.parametrize("poche", [False, True])
def test_a_wall_face_a_dimension_ticks_near_its_end_stays_a_face(tmp_path, poche):
    """Yorktown A1: the P8 wall's north face carries a dimension's tick 5 pt from its corner and read as a dimension
    line, so the wall was never found; an existing wall's face (Jefferson Barracks A-401's grey east wall) still goes."""
    _ticked_face_pdf(tmp_path / "plan.pdf", poche)
    read = fa.page_lines(tmp_path, "plan.pdf#1", 120.0, 80.0, 0.1)
    faces = {round(c, 1) for c, lo, hi in read["h"] if hi - lo > 30}
    assert faces == ({20.0} if poche else {20.0, 20.4})


def test_a_grid_line_drawn_double_through_the_building_is_not_a_wall():
    """Live 2026-10-19, Bank A-1.1: grid line 4 is two lines 13" apart from its bubble past the east wall, through
    both exterior walls and the stair, to past the west wall."""
    walls = [{"axis": "v", "c": 0.0, "a0": 0.0, "a1": 30.0, "t": 0.4}, {"axis": "v", "c": 40.0, "a0": 0.0, "a1": 30.0, "t": 0.4},
             {"axis": "h", "c": 0.0, "a0": 0.0, "a1": 40.0, "t": 0.4}, {"axis": "h", "c": 30.0, "a0": 0.0, "a1": 40.0, "t": 0.4}]
    grid = {"axis": "h", "c": 15.55, "a0": -5.0, "a1": 45.0, "t": 1.1}
    strokes = _strokes(h=[(-0.2, -0.2, 40.2), (0.2, 0.2, 39.8), (15.0, -5.0, 45.0), (16.1, -5.0, 45.0), (29.8, 0.2, 39.8),
                          (30.2, -0.2, 40.2)],
                       v=[(-0.2, -0.2, 30.2), (0.2, 0.2, 29.8), (39.8, 0.2, 29.8), (40.2, -0.2, 30.2)])
    kept = fa.drop_crossing_lines(walls + [grid], strokes)
    assert grid not in kept and all(w in kept for w in walls)


def test_a_wall_at_an_angle_is_its_two_faces_on_their_shared_centreline():
    """Owner 2026-10-21: "handle walls that aren't square to the sheet". A 45 degree wall, two faces 6" apart drawn in the
    sheet's wall pen and broken by a 3 ft door, is one wall line on its centreline; a lone diagonal (a dimension, a
    leader) and a diagonal in another pen are not walls. Page 100 x 100 pt = 100 x 100 ft."""
    import math
    pen = {"width_pt": 1.2, "colour": "#000000", "dash": "", "layer": ""}
    thin = {"width_pt": 0.2, "colour": "#808080", "dash": "", "layer": ""}
    u, n = (math.sqrt(0.5), math.sqrt(0.5)), (-math.sqrt(0.5), math.sqrt(0.5))
    segs = []

    def face(off, s0, s1, p=0):
        ox, oy = 20 + n[0] * off, 20 + n[1] * off
        segs.append((ox + u[0] * s0, oy + u[1] * s0, ox + u[0] * s1, oy + u[1] * s1, p))
    for off in (-0.25, 0.25):
        face(off, 0, 20)
        face(off, 23, 40)                    # a 3 ft door in both faces
    face(10, 0, 30)                          # a lone diagonal: no partner
    face(-10, 0, 30, 1)
    face(-10.5, 0, 30, 1)                    # a pair, but in a pen no wall is drawn in
    page = {"W": 100.0, "H": 100.0, "pens": [pen, thin], "segs": segs}
    walls = fa.angled_walls(page, {(1.2, "#000000")}, 100.0, 100.0)
    assert len(walls) == 1
    (w,) = walls
    assert w["axis"] == "a" and abs(w["ang"] - 45) < 0.5 and abs(w["t"] - 0.5) < 0.01
    assert abs(math.dist(w["p0"], w["p1"]) - 40.0) < 0.1
    assert abs(fa._line_off({"p0": (20, 20), "p1": (40, 40)}, w["p0"])) < 0.05     # on the centreline
    fa._type_slanted(walls, [{"label": "P1", "at": (31.0, 29.0)}], [], None)
    assert w["type"] == "P1" and w["type_from"] == "tag"


def test_a_dashed_line_in_a_rotated_drawing_is_no_wall_face():
    """Garrett A-1.1: an addition drawn rotated -6 deg. Two dashed overhead lines (1 ft and 4 ft dashes, 1 ft gaps, each
    dash's own angle a few tenths of a degree off from rounding) 0.9 ft apart in a wall pen are no wall; the partition
    beside them, two solid faces 5" apart, is. Page 100 x 100 pt = 100 x 100 ft."""
    import math
    pen = {"width_pt": 0.24, "colour": "#000000", "dash": "", "layer": ""}
    a = math.radians(-6.0)
    u, n = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))
    segs = []

    def face(off, s0, s1, tilt=0.0):
        ox, oy = 10 + n[0] * off, 50 + n[1] * off
        e = (s1 - s0) * math.radians(tilt)            # the dash's far end off its line by its own rounding
        segs.append((ox + u[0] * s0, oy + u[1] * s0, ox + u[0] * s1 + n[0] * e, oy + u[1] * s1 + n[1] * e, 0))
    for off in (-0.45, 0.45):
        s, k = 0.0, 0
        while s < 30:
            d = 1.0 if k % 2 == 0 else 4.0
            face(off, s, s + d, 0.6 if d == 1.0 else -0.1)
            s, k = s + d + 1.0, k + 1
    face(5.0, 0, 30)
    face(5.4, 0, 30)
    page = {"W": 100.0, "H": 100.0, "pens": [pen], "segs": segs}
    walls = fa.angled_walls(page, {(0.24, "#000000")}, 100.0, 100.0)
    assert len(walls) == 1
    assert abs(walls[0]["t"] - 0.4) < 0.01 and abs(walls[0]["a1"] - 30.0) < 0.1


def _page(segs, pens):
    """a page in feet (1 pt = 1 ft): segs (x0, y0, x1, y1, pen), pens [(width_pt, colour)]"""
    return {"W": 200.0, "H": 200.0, "segs": segs,
            "pens": [{"width_pt": w, "colour": c} for w, c in pens]}


def test_a_window_drawn_in_the_wall_line_is_a_break_in_its_faces():
    """Set E A101 W4: the wall's heavy faces stop and the glass and frame run on in a lighter pen. That stretch is an
    opening; a break where only the heavy faces run is wall."""
    heavy, light = 0, 1
    segs = [(0, 10, 20, 10, heavy), (0, 10.5, 20, 10.5, heavy),        # wall faces 0..20
            (20, 10.1, 27, 10.1, light), (20, 10.4, 27, 10.4, light),  # glazing 20..27
            (27, 10, 40, 10, heavy), (27, 10.5, 40, 10.5, heavy)]      # wall again 27..40
    w = {"axis": "h", "c": 10.25, "t": 0.5, "a0": 0.0, "a1": 40.0, "gaps": []}
    assert fa.glazing_gaps([w], _page(segs, [(1.2, "#000"), (0.48, "#000")]), 200.0, 200.0) == 1
    fa.openings_of([w])
    assert w["openings_ft"] == [7.0]


def test_an_untagged_wall_paired_with_a_line_beside_it_is_read_on_its_own_faces():
    """Set E A101 100-N: a 5.5 in partition read 16.8 in thick with a counter line beside it; its two heavy faces at the
    typical spacing are the wall."""
    heavy, light = 0, 1
    typical = [{"axis": "h", "side": "interior", "c": 50.0 + k, "t": 0.45, "a0": 0, "a1": 10} for k in range(5)]
    w = {"axis": "h", "side": "interior", "c": 10.7, "t": 1.4, "a0": 0.0, "a1": 20.0}
    segs = [(0, 10.0, 20, 10.0, heavy), (0, 10.45, 20, 10.45, heavy), (0, 11.4, 20, 11.4, light)]
    assert fa.refine_thick(typical + [w], _page(segs, [(1.2, "#000"), (0.48, "#000")]),
                           {(1.2, "#000"), (0.48, "#000")}, 200.0, 200.0) == 1
    assert abs(w["t"] - 0.45) < 0.02 and abs(w["c"] - 10.225) < 0.02


def test_a_door_schedule_beside_the_wall_legend_is_not_wall_types():
    """Office AE-100: the door schedule's marks (D02..D18, 'WOOD / FROSTED GLASS') and a sheet reference ('AE-301') sit
    beside the partition legend; only the partition types are types."""
    types = [{"label": "C1", "text": "INSULATED 5/8 GYPSUM BOARD EACH SIDE OF 3 5/8 METAL STUDS"},
             {"label": "B1", "text": "5/8 GYPSUM BOARD ONE SIDE OF 7/8 HAT CHANNEL"},
             {"label": "AE-301", "text": ""}, {"label": "SS-358", "text": "3 5/8 METAL STUDS"}]
    types += [{"label": f"D{n:02d}", "text": "WOOD / FROSTED GLASS"} for n in range(2, 8)]
    assert [t["label"] for t in fa._not_door_marks(types)] == ["C1", "B1", "SS-358"]


def test_a_wall_broken_by_its_doors_is_kept_piece_by_piece():
    """Office AE-100's corridor wall: thin double-line pieces 1.5 to 6 ft long between nine doors. Each piece's ends face
    the next piece across a door's width: not furniture, not free ends."""
    pieces = [{"axis": "h", "c": 10.0, "t": 0.4, "a0": a0, "a1": a0 + 4.0, "double": True}
              for a0 in (0.0, 7.6, 15.2, 22.8)]
    kept = fa.drop_false_walls(pieces, [])
    assert len(kept) >= 2                         # the middle pieces, a door's width from a piece at each end


def test_a_walls_last_door_out_to_a_wall_line_across_is_no_free_end():
    """Yorktown A-1's P6 east wall: a piece between its 10 ft overhead door D8 and its door D7, which opens onto the
    existing south wall 4.6 ft on. The far end faces a wall line across, not open floor; a lone piece does not."""
    pieces = [{"axis": "v", "c": 50.0, "t": 1.0, "a0": a0, "a1": a1, "double": True} for a0, a1 in ((33.3, 36.0), (46.0, 53.3))]
    across = {"h": [(57.9, 40.0, 110.0)], "v": [], "slant": []}
    assert pieces[1] in fa.drop_false_walls(pieces, [], across)
    assert pieces[1] not in fa.drop_false_walls(pieces[1:], [], across)    # nothing holds its other end: still free
    corner = {"axis": "h", "c": 46.0, "t": 1.0, "a0": 50.0, "a1": 70.0, "double": False}  # Office' C2 wall: a corner at one
    assert pieces[1] in fa.drop_false_walls([pieces[1], corner], [], across)           # end, D16.2 at the other
    short = {"axis": "v", "c": 50.0, "t": 0.5, "a0": 61.0, "a1": 65.8, "double": True}   # Office' 200.03 west wall: under 5 ft
    beyond = {"axis": "v", "c": 50.0, "t": 0.5, "a0": 70.4, "a1": 75.0, "double": True}  # between D03 (onto the corridor
    hold = {"h": [(57.0, 40.0, 110.0)], "v": [], "slant": []}                            # wall) and D02
    assert short in fa.drop_false_walls([short, beyond], [], hold)
    at_face = {"h": [(57.0, 50.3, 110.0)], "v": [], "slant": []}     # the corridor wall stops at this wall's face
    assert short in fa.drop_false_walls([short, beyond], [], at_face)


def test_a_sink_against_a_wall_is_neither_a_layer_nor_a_wall():
    """Jefferson Barracks A-401: the trough sink (two outlines, 1.2 ft deep, stopping short of both ends) along the Mens
    lavatory wall merged with it into one 2 ft wall, which was then dropped; the wall alone is the wall."""
    wall = {"axis": "v", "c": 60.33, "t": 0.3, "a0": 65.5, "a1": 74.25, "double": True}
    sink = [{"axis": "v", "c": c, "t": t, "a0": 66.5, "a1": 73.3, "double": True} for c, t in ((61.49, 1.18), (61.72, 1.2))]
    out = fa.merge_assemblies([wall] + sink)
    assert [(round(w["c"], 2), round(w["t"], 2)) for w in out] == [(60.33, 0.3)]


def test_a_wall_turning_into_a_short_return_is_not_free_ended():
    """Jefferson Barracks A-401: the lavatory wall's faces turn at both ends into 0.8 ft returns back to the existing
    wall, too short to read as walls; a stroke leaving a face at the end holds it. A box's cap across both faces does not."""
    wall = {"axis": "v", "c": 60.33, "t": 0.3, "a0": 65.51, "a1": 74.25, "double": True}
    returns = {"h": [], "v": [], "slant": [], "every": {"h": [(65.51, 59.52, 60.18), (74.25, 59.52, 60.18)], "v": []}}
    caps = {"h": [], "v": [], "slant": [], "every": {"h": [(65.51, 60.18, 60.48), (74.25, 60.18, 60.48)], "v": []}}
    assert wall in fa.drop_false_walls([wall], [], returns)
    assert wall not in fa.drop_false_walls([wall], [], caps)


def test_an_existing_walls_grey_core_inside_its_drawn_faces_marks_it_existing(tmp_path):
    """Jefferson Barracks A-401: the existing shower wall is a grey poche with tile lines 1.5" outside it; its faces
    were those lines, the grey's edges inside them, so it read as a new 22 ft P1 wall."""
    doc = fitz.open()
    p = doc.new_page(width=1200, height=800)
    p.draw_rect(fitz.Rect(200, 201.5, 420, 206.5), color=None, fill=(0.75, 0.75, 0.75))
    p.draw_line((200, 200), (420, 200), width=0.5), p.draw_line((200, 208), (420, 208), width=0.5)
    doc.save(tmp_path / "plan.pdf")
    old = {"axis": "h", "c": 20.4, "t": 0.8, "a0": 20.0, "a1": 42.0}
    new = [{"axis": "h", "c": 50.2, "t": 0.4, "a0": 20.0, "a1": 60.0}, {"axis": "v", "c": 70.2, "t": 0.4, "a0": 10.0, "a1": 40.0}]
    assert fa.drop_existing([old] + new, tmp_path, "plan.pdf#1", 120.0, 80.0) == new


def test_a_legend_filling_new_walls_leaves_the_unfilled_existing_walls_out(tmp_path):
    """Worcester A-101: the legend draws NEW WALL as a grey-filled swatch and EXISTING WALL as an empty outline; the
    existing walls (and the old wall a new infill sits in) were framed as new, gross +24%."""
    doc = fitz.open()
    p = doc.new_page(width=1200, height=800)
    p.draw_rect(fitz.Rect(100, 700, 140, 704), color=(0, 0, 0), fill=(0.73, 0.73, 0.73), width=0.72)  # NEW WALL swatch
    p.draw_rect(fitz.Rect(100, 720, 140, 724), color=(0, 0, 0), width=0.72)                          # EXISTING WALL
    # one wall line at y 200-205: existing outline 200..300, a new grey infill 300..400 (feet = points / 10)
    p.draw_line((200, 200), (400, 200), width=0.48), p.draw_line((200, 205), (400, 205), width=0.48)
    p.draw_rect(fitz.Rect(300, 200, 400, 205), color=(0.6, 0.6, 0.6), fill=(0.6, 0.6, 0.6), width=0)
    doc.save(tmp_path / "plan.pdf")
    lines = [{"text": "NEW WALL", "bbox": [150 / 1200, 697 / 800, 200 / 1200, 707 / 800]},
             {"text": "EXISTING WALL", "bbox": [150 / 1200, 717 / 800, 215 / 1200, 727 / 800]}]
    assert fa.new_walls_filled(tmp_path, "plan.pdf#1", lines)
    assert not fa.new_walls_filled(tmp_path, "plan.pdf#1", lines[::-1][:1])      # no NEW WALL label: no such legend
    wall = {"axis": "h", "c": 20.25, "t": 0.5, "a0": 20.0, "a1": 40.0}
    out = fa.new_parts([wall], tmp_path, "plan.pdf#1", 120.0, 80.0)
    assert [(round(w["a0"], 2), round(w["a1"], 2)) for w in out] == [(30.0, 40.0)]


def test_a_grey_existing_face_paired_with_a_new_walls_black_face_is_no_wall(tmp_path):
    """Milwaukee A102: existing walls are unfilled grey (#7f7f7f) outlines, the new S3B furring a black pair laid against
    the existing north wall, its back face also the existing wall's face. The grey face + black back face read as a wall,
    survived drop_existing (it knew only grey fills) and merge_assemblies fused the furring into it: a 29 pt wall whose
    centreline missed the furring. A wall grey on both faces, or a grey + black pair with no wall laid against its black
    face, is left alone (Yorktown A1 and Set E A101 draw new walls and hatch beside grey lines)."""
    doc = fitz.open()
    p = doc.new_page(width=1200, height=800)
    p.draw_line((200, 200), (420, 200), width=0.72, color=(0.5, 0.5, 0.5))          # the existing wall's far face
    p.draw_line((200, 210), (420, 210), width=1.56), p.draw_line((200, 214), (420, 214), width=1.56)   # the furring
    p.draw_line((600, 100), (600, 300), width=0.72, color=(0.5, 0.5, 0.5))          # a wall drawn grey on both faces
    p.draw_line((608, 100), (608, 300), width=0.72, color=(0.5, 0.5, 0.5))
    p.draw_line((200, 500), (420, 500), width=0.72, color=(0.5, 0.5, 0.5)), p.draw_line((200, 508), (420, 508), width=0.72)
    doc.save(tmp_path / "plan.pdf")
    mixed = {"axis": "h", "c": 20.5, "t": 1.0, "a0": 20.0, "a1": 42.0}
    furring = {"axis": "h", "c": 21.2, "t": 0.4, "a0": 20.0, "a1": 42.0}
    grey = {"axis": "v", "c": 60.4, "t": 0.8, "a0": 10.0, "a1": 30.0}
    lone = {"axis": "h", "c": 50.4, "t": 0.8, "a0": 20.0, "a1": 42.0}
    new = fa.drop_existing([mixed, furring, grey, lone], tmp_path, "plan.pdf#1", 120.0, 80.0)
    assert new == [furring, grey, lone]
    assert [(round(w["c"], 2), round(w["t"], 2)) for w in fa.merge_assemblies(new) if w["axis"] == "h"] == [(21.2, 0.4), (50.4, 0.8)]


def test_a_tag_in_a_walls_corner_takes_its_leader_not_the_walls_faces(tmp_path):
    """Office AE-100: the C2 tag sits in the corner where its wall meets the C1 wall, both walls' faces starting inside
    the tag box's margin; the longest line leaving the box was a face, and the C2 wall took B1 by thickness."""
    doc = fitz.open()
    p = doc.new_page(width=1200, height=800)
    p.draw_line((460, 397), (497, 397), width=0.5), p.draw_line((460, 401), (497, 401), width=0.5)    # the C2 wall
    p.draw_line((497, 397), (497, 440), width=0.5), p.draw_line((501, 397), (501, 440), width=0.5)    # the C1 wall
    p.draw_line((499, 394), (475, 399), width=0.3)                                                    # the leader
    doc.save(tmp_path / "plan.pdf")
    walls = [{"axis": "h", "c": 39.9, "t": 0.4, "a0": 46.0, "a1": 49.9}, {"axis": "v", "c": 49.9, "t": 0.4, "a0": 39.7, "a1": 44.0}]
    for given, end in ((None, (49.7, 44.0)), (walls, (47.5, 39.9))):
        tag = {"label": "C2", "at": (50.4, 39.2), "bbox": [500 / 1200, 390 / 800, 508 / 1200, 394 / 800]}
        fa.leader_targets(tmp_path, "plan.pdf#1", [tag], 120.0, 80.0, given)
        assert tag["target"] == pytest.approx(end, abs=0.15)          # a face, until the walls are known


def test_an_untagged_wall_turning_a_corner_off_a_tagged_one_takes_its_type():
    """Yorktown A-1: the P6 east wall, continuous with the tagged (skewed) P6 north wall at the NE corner, was carried
    as option A. A wall teeing into the middle of a tagged wall is no corner of it."""
    north = {"axis": "a", "p0": (0.0, 10.0), "p1": (30.0, 15.0), "t": 0.5, "type": "P6", "type_from": "tag", "side": "interior"}
    other = {"axis": "h", "c": 50.0, "t": 0.4, "a0": 0.0, "a1": 30.0, "type": "P1", "type_from": "tag", "side": "interior"}
    east = {"axis": "v", "c": 30.0, "t": 1.0, "a0": 15.2, "a1": 40.0, "side": "interior"}
    tee = {"axis": "v", "c": 15.0, "t": 0.4, "a0": 12.8, "a1": 30.0, "side": "interior"}
    fa.carry_untyped([other, east, tee], None, None, [dict(north, type_from="the tagged wall it turns off")])
    assert (east["type"], east["type_from"]) == ("P6", "the tagged wall it turns off at a corner")
    assert tee["type_from"] != "the tagged wall it turns off at a corner"


def test_a_wall_line_whose_thickness_steps_at_a_wall_teeing_in_is_two_walls():
    """Set E A101: Conference 105's S8B wall (0.8 ft) and Hallway 101's S6B wall (0.6 ft) meet in one line where the
    wall between the rooms tees in; joined, both took the S8B tag. A door or a hair break keeps one wall."""
    west = {"axis": "h", "c": 124.2, "t": 0.8, "a0": 96.3, "a1": 114.9}
    east = {"axis": "h", "c": 124.1, "t": 0.62, "a0": 115.5, "a1": 128.3}
    tee = {"axis": "v", "c": 115.2, "t": 0.6, "a0": 110.0, "a1": 124.2}
    got = [w for w in fa.join_wall_lines([dict(west), dict(east), dict(tee)]) if w["axis"] == "h"]
    assert len(got) == 2
    same = [w for w in fa.join_wall_lines([dict(west), dict(east, t=0.78), dict(tee)]) if w["axis"] == "h"]
    assert len(same) == 1


def test_two_walls_meeting_at_a_door_in_their_corner_run_on_to_each_others_line():
    """Office AE-100: the 200.03 west wall stops at door D03, and the corridor wall's faces start 1.8 ft short of the
    west wall's line; neither saw the other, so the west wall lost the 4.4 ft to the corridor wall's centreline."""
    west = {"axis": "v", "c": 197.66, "t": 0.48, "a0": 135.43, "a1": 149.8}
    corridor = {"axis": "h", "c": 130.98, "t": 0.4, "a0": 199.43, "a1": 211.0}
    got = {w["axis"]: w for w in fa.join_wall_lines([dict(west), dict(corridor)])}
    assert got["v"]["a0"] == pytest.approx(130.98)


def _evidence(chords=(), lines=()):
    ev = fa.OpeningEvidence.__new__(fa.OpeningEvidence)
    ev.curves, ev.chords, ev.lines = [], list(chords), list(lines)
    return ev


def test_swings_of_doors_in_walls_at_either_end_of_a_break_are_no_door_in_it():
    """Lansing A101: the returns at the classroom entries face each other across the 7.1 ft corridor; the ends of the
    entry doors' swings (drawn as chords) lie just inside either end of the break, so the returns were joined across
    the corridor as one wall with an opening (21 LF false). One swing spread across the break is a door."""
    import math
    lo, hi, c = 131.0, 138.6, 197.4                   # a vertical break, x = 197.4 ft
    ends = []
    for hinge in (lo - 3.3, hi + 3.3):                # swings hinged 3.3 ft beyond each end, in the crossing walls
        s = 1 if hinge < lo else -1
        for k in range(4):
            a = math.radians(70 + 5 * k)
            ends.append((c - 2.0 + 3.3 * math.cos(a) * 0.3, hinge + s * 3.3 * math.sin(a)))
    assert all(lo - 0.3 <= y <= hi + 0.3 for _, y in ends)
    assert not _evidence(ends)("v", c, 0.6, lo, hi)
    arc = [(c + 3.0 * math.sin(math.radians(a)), lo + 3.0 * math.cos(math.radians(a))) for a in range(5, 90, 10)]
    assert _evidence(arc)("v", c, 0.6, lo, lo + 3.2)


def test_one_line_stroked_twice_is_no_glazing():
    """Lansing A101: a pier's centre line, stroked twice, read as 'two lines along the break' (glass) and the demising
    wall ran on through the existing pier to the exterior wall. A window's glass is two lines apart."""
    line = (197.4, 168.8, 197.4, 170.6)
    assert not _evidence(lines=[line, line[2:] + line[:2]])("v", 197.4, 0.6, 168.8, 170.6)
    assert _evidence(lines=[line, (197.5, 168.8, 197.5, 170.6)])("v", 197.4, 0.6, 168.8, 170.6)


def test_a_wall_end_runs_on_across_a_door_to_the_existing_wall_it_butts():
    """Lansing A101: the classroom entry walls stopped at the door jamb, 3.5 ft short of the grey existing toilet wall
    the frame is set against (dropped as existing, so no wall was there to meet). The end runs on to that wall's face,
    the door its opening; with no door drawn it stays, and an end already at an existing wall goes no further."""
    entry = {"axis": "h", "c": 128.06, "t": 0.6, "a0": 194.6, "a1": 197.4}
    toilet = {"axis": "v", "c": 190.77, "t": 0.66, "a0": 125.3, "a1": 130.3}
    got = fa.join_wall_lines([dict(entry)], lambda *a, **k: True, [toilet])[0]
    assert got["a0"] == pytest.approx(191.1) and got["gaps"] == [(pytest.approx(191.1), 194.6)]
    assert fa.join_wall_lines([dict(entry)], lambda *a, **k: False, [toilet])[0]["a0"] == 194.6
    butted = dict(entry, a0=191.1)
    beyond = dict(toilet, c=187.0)
    assert fa.join_wall_lines([butted], lambda *a, **k: True, [toilet, beyond])[0]["a0"] == 191.1


def test_a_dashed_line_is_no_wall_face():
    """Office AE-100: a centre line (1 ft and 4 ft dashes, even 1 ft gaps) 3 pt inside a partition's face paired with it
    as a second, thinner wall. Its dashes are dropped; a wall face broken by doors (long pieces) is not."""
    dashed = [(10.0, 0.0, 1.0), (10.0, 2.0, 6.0), (10.0, 7.0, 8.0), (10.0, 9.0, 13.0)]
    doors = [(20.0, 0.0, 12.0), (20.0, 15.0, 30.0), (20.0, 33.0, 50.0)]
    got = fa._dash_pieces(sorted(dashed + doors))
    assert got == set(dashed)


def test_a_free_ended_partition_with_a_framed_twin_is_kept():
    """Office AE-100's offices: thin partitions whose north end meets an existing wall drawn as grey fill (no line to
    butt). One read by the heavy-stroke reader keeps its double-line twin of the same span and thickness."""
    framed = {"axis": "v", "c": 101.6, "t": 0.4, "a0": 111.9, "a1": 124.8, "double": False}
    twin = {"axis": "v", "c": 111.0, "t": 0.42, "a0": 111.9, "a1": 124.8, "double": True}
    lone = {"axis": "v", "c": 160.0, "t": 0.42, "a0": 40.0, "a1": 60.0, "double": True}
    kept = fa.drop_false_walls([framed, twin, lone], [])
    assert twin in kept and lone not in kept


def test_a_wall_ending_on_a_skewed_wall_is_not_free_ended():
    """Yorktown A-1: the P13 leg's north end butts the skewed P13 wall, which only the angled reader frames; the free-
    end check saw no wall there and dropped the leg. A skewed wall's two faces (a parallel pair a wall apart, never
    45-degree hatch) count as a wall to end on."""
    import math
    ang = math.radians(10)
    face = lambda off: (0.0, off, 30 * math.cos(ang), off + 30 * math.sin(ang))
    faces = fa._slant_faces([face(0.0), face(0.7), (0.0, 0.0, 10.0, 10.0), (0.0, 0.3, 10.0, 10.3)])
    assert len(faces) == 2                       # the skewed pair, not the 45-degree hatch pair
    leg = {"axis": "v", "c": 15.0, "t": 0.7, "a0": 15 * math.tan(ang) + 0.35, "a1": 20.0, "double": True}
    other = {"axis": "h", "c": 20.0, "t": 0.7, "a0": 10.0, "a1": 30.0, "double": False}
    kept = fa.drop_false_walls([leg, other], [], {"h": [], "v": [], "slant": faces})
    assert leg in kept


def test_new_furring_against_an_existing_wall_is_read_and_the_existing_wall_left_out(tmp_path):
    """Cherry Hill A2.1: the existing shell outlined in 0.72 pt, the new P2 furring in 0.96 pt against it, their shared
    face stroked in both pens. The shared line paired only once (the shell took it), so the furring was never read and
    the shell framed in its place, a foot off the furring's line."""
    # page fractions on a 100 ft sheet: the shell's faces 1 ft apart, the furring's 0.35 ft, the middle line shared
    faces = [_M(0.20, 0.1, 0.4, []), _M(0.21, 0.1, 0.4, []), _M(0.2135, 0.1, 0.4, [])]
    read = sorted((round(w["c"], 3), round(w["t"], 2)) for w in fa.pair_walls(faces, "h", 100.0, 100.0))
    assert read == [(20.5, 1.0), (21.175, 0.35)]
    doc = fitz.open()
    p = doc.new_page(width=1200, height=800)
    p.draw_line((100, 200), (400, 200), width=0.72), p.draw_line((100, 210), (400, 210), width=0.72)    # existing
    p.draw_line((100, 210), (400, 210), width=0.96), p.draw_line((100, 213.5), (400, 213.5), width=0.96)  # furring
    p.draw_line((500, 300), (700, 300), width=0.72), p.draw_line((500, 310), (700, 310), width=0.72)    # a wall in the
    p.draw_line((500, 310), (700, 310), width=0.72), p.draw_line((500, 313.5), (700, 313.5), width=0.72)  # pen of its layer
    doc.save(tmp_path / "plan.pdf")
    shell = {"axis": "h", "c": 20.5, "t": 1.0, "a0": 10.0, "a1": 40.0}
    furring = {"axis": "h", "c": 21.175, "t": 0.35, "a0": 10.0, "a1": 40.0}
    layers = [{"axis": "h", "c": 30.5, "t": 1.0, "a0": 50.0, "a1": 70.0}, {"axis": "h", "c": 31.175, "t": 0.35, "a0": 50.0, "a1": 70.0}]
    assert fa.drop_lined([shell, furring] + layers, tmp_path, "plan.pdf#1", 120.0, 80.0) == [furring] + layers


def test_a_numbered_wall_type_is_read_where_the_legend_names_it_a_wall_type():
    """Buncombe A1.1: the legend 'WALL TYPES-' lists 'WALL TYPE- TYP. 1' .. 'TYP. 3' and the plan tags its walls with bare
    1/2/3 flags; framing read no legend and typed nothing. 'A1.1' on an elevation marker is no tag 1."""
    legend = [L("WALL TYPES-", 0.73, 0.27, 0.80, 0.28),
              L('3 5/8" 20 GA. METAL FRAMING @ 16" O.C.', 0.80, 0.33, 0.87), L("WALL TYPE- TYP. 1", 0.73, 0.42, 0.80, 0.43),
              L('6" 20 GA. METAL FRAMING @ 16" O.C.', 0.80, 0.48, 0.87), L("WALL TYPE- TYP. 2", 0.73, 0.57, 0.80, 0.58)]
    plan = [L("1", 0.20, 0.65, 0.202, 0.655), L("1", 0.30, 0.65, 0.302, 0.655), L("2", 0.25, 0.70, 0.252, 0.705),
            L("2", 0.35, 0.70, 0.352, 0.705), L("A1.1", 0.26, 0.74)]
    pc = {"1": 2, "2": 2, "A1": 1}
    leg = fa.legend_types({"a.pdf#2": legend + plan}, pc)
    assert {"1", "2"} <= {t["label"] for t in leg["types"]}
    tags = fa.plan_tags(plan, {"1", "2"}, 100.0, 100.0)
    assert sorted(t["label"] for t in tags) == ["1", "1", "2", "2"]          # never the "1" of "A1.1"


def test_a_flag_tags_leader_drawn_across_its_wall_beats_a_longer_line_leaving_the_tag(tmp_path):
    """Buncombe A1.1: the "2" in Lab 009 has a casework line leaving its box, longer than the flag's leader drawn across
    the Lab's south wall; the casework line butting the outside wall typed that (existing) wall 2."""
    doc = fitz.open()
    p = doc.new_page(width=1200, height=800)
    p.draw_line((300, 400), (600, 400), width=0.72), p.draw_line((300, 404.6), (600, 404.6), width=0.72)   # the wall
    p.draw_line((507, 300), (507, 450), width=0.54), p.draw_line((511, 300), (511, 450), width=0.54)       # outside wall
    p.draw_line((441, 389), (441, 415), width=0.84)                                                         # the leader
    p.draw_line((447, 383), (507, 383), width=0.54)                                                         # a counter
    doc.save(tmp_path / "plan.pdf")
    walls = [{"axis": "h", "c": 40.23, "t": 0.46, "a0": 30.0, "a1": 60.0},
             {"axis": "v", "c": 50.9, "t": 0.4, "a0": 30.0, "a1": 45.0}]
    tag = {"label": "2", "at": (44.25, 38.4), "bbox": [440 / 1200, 380 / 800, 445 / 1200, 388 / 800]}
    fa.leader_targets(tmp_path, "plan.pdf#1", [tag], 120.0, 80.0, walls)
    assert tag["target"] == pytest.approx((44.1, 40.23), abs=0.1)


def test_a_wall_drawn_in_no_wall_pen_is_left_out_whatever_thin_line_of_another_layer_runs_along_it(monkeypatch):
    """Buncombe A1.1: the new walls are 0.72 pt faces with 0.12 pt stud lines (A-Wall-Stud); the existing modular's
    walls, 0.54 pt, carry a 0.12 pt outer edge and window lines on A-Wind, which made them 'half on a wall pen'."""
    import linear_networks
    pens = [{"width_pt": 0.72, "colour": "#000000", "layer": "A-Wall-Prop"},
            {"width_pt": 0.12, "colour": "#000000", "layer": "A-Wall-Stud"},
            {"width_pt": 0.54, "colour": "#000000", "layer": "A-Wall"},
            {"width_pt": 0.12, "colour": "#000000", "layer": "A-Wind"}]
    segs, tagged = [], []
    for k in range(3):                                      # three tagged new walls
        y = 20.0 + 10 * k
        segs += [(10, y - 0.2, 40, y - 0.2, 0), (10, y + 0.2, 40, y + 0.2, 0), (10, y - 0.15, 40, y - 0.15, 1),
                 (10, y + 0.15, 40, y + 0.15, 1)]
        tagged.append({"axis": "h", "c": y, "t": 0.4, "a0": 10.0, "a1": 40.0, "type": "2", "type_from": "tag"})
    segs += [(10, 59.8, 40, 59.8, 2), (10, 60.2, 40, 60.2, 2), (10, 60.15, 40, 60.15, 3)]   # the existing wall
    old = {"axis": "h", "c": 60.0, "t": 0.4, "a0": 10.0, "a1": 40.0}
    monkeypatch.setattr(linear_networks, "read_page", lambda *a: {"W": 200.0, "H": 200.0, "segs": segs, "pens": pens})
    kept, dropped, wall_pens, _ = fa.keep_wall_pens("/nowhere", "plan.pdf#1", tagged + [old], 200.0, 200.0)
    assert old not in kept and dropped == 1 and kept == tagged
    assert (0.12, "#000000") in wall_pens                   # the readers after it still tell pens by width and colour


def test_a_slanted_pair_inside_a_square_walls_band_is_its_fill_not_an_angled_wall():
    """Buncombe A1.1: the grey poche of the 007/006 wall is painted as two triangles with hairline edges; their
    diagonals, 3 degrees off plumb, read as a 9.5 ft angled wall on top of the square one."""
    pen = {"width_pt": 0.0, "colour": "#b3b3b3", "dash": "", "layer": ""}
    segs = [(49.6, 10.0, 50.0, 15.0, 0), (49.8, 10.0, 50.2, 15.0, 0)]
    page = {"W": 100.0, "H": 100.0, "pens": [pen], "segs": segs}
    square = {"axis": "v", "c": 49.9, "t": 0.6, "a0": 10.0, "a1": 40.0}
    assert len(fa.angled_walls(page, {(0.0, "#b3b3b3")}, 100.0, 100.0)) == 1
    assert fa.angled_walls(page, {(0.0, "#b3b3b3")}, 100.0, 100.0, [square]) == []


def test_a_wall_assemblies_legend_and_its_five_character_types_are_read():
    """Challis A101: the types sheet titles its legend EXTERIOR / INTERIOR WALL ASSEMBLIES and tags the fire wall EW6BB;
    no title matched and EW6BB was no label, so every wall was carried as a default type."""
    sheet = [L("INTERIOR WALL ASSEMBLIES", 0.58, 0.02, 0.69, 0.037),
             L("W4B", 0.60, 0.23), L('2X4 WOOD STUDS AT 16" O.C.', 0.62, 0.25, 0.70), L('5/8" GYP. BD. BOTH SIDES', 0.62, 0.26, 0.70),
             L("EW6BB", 0.72, 0.46), L('EXIST. 2X6 + NEW 2X6 WOOD STUDS', 0.74, 0.48, 0.82),
             L('2 LAYERS OF 5/8" GYP. BD. EACH SIDE', 0.74, 0.49, 0.82)]
    leg = fa.legend_types({"a.pdf#7": sheet}, {"W4B": 3, "EW6BB": 2})
    assert {t["label"] for t in leg["types"]} == {"W4B", "EW6BB"}


def test_a_thin_pair_half_over_a_heavy_wall_is_no_wall():
    """Challis A101: the 2-hour line down the vestibule wall's middle (x 631.8 pt) paired with a long slab line 9 pt
    outside the wall (616.6); merged with the real 12 pt wall (625.6-637.6) it made a 33 pt wall centred 11 pt off it.
    A thin pair inside the wall, or one lying beside it face to face (a layer), is kept."""
    pt = 1 / 18.0
    heavy = {"axis": "v", "c": 631.6 * pt, "t": 12.0 * pt, "a0": 1220.0 * pt, "a1": 1401.7 * pt}
    ghost = {"axis": "v", "c": 624.2 * pt, "t": 15.2 * pt, "a0": 1220.0 * pt, "a1": 1298.5 * pt, "double": True}
    inner = {"axis": "v", "c": 631.6 * pt, "t": 8.2 * pt, "a0": 1289.0 * pt, "a1": 1392.5 * pt, "double": True}
    layer = {"axis": "v", "c": 619.6 * pt, "t": 12.0 * pt, "a0": 1220.0 * pt, "a1": 1401.7 * pt, "double": True}
    assert fa.half_over(ghost, [heavy])
    assert not fa.half_over(inner, [heavy]) and not fa.half_over(layer, [heavy])


def test_a_title_block_box_is_left_out_against_the_whole_plan_not_its_larger_half():
    """Set E A101: the plan read as two touching groups (each ~150 LF, footprints overlapping) let the 50 LF of the
    architect's logo box in the title block pass a fifth of the larger group; against the whole drawing it is left out."""
    def box(x0, y0, x1, y1):
        return [{"axis": "h", "c": y0, "t": 0.4, "a0": x0, "a1": x1}, {"axis": "h", "c": y1, "t": 0.4, "a0": x0, "a1": x1},
                {"axis": "v", "c": x0, "t": 0.4, "a0": y0, "a1": y1}, {"axis": "v", "c": x1, "t": 0.4, "a0": y0, "a1": y1}]
    west, east = box(0, 0, 40, 35), box(45, 0, 85, 35)            # 150 LF each, 5 ft apart: two groups, one drawing
    logo = box(260, 5, 272.5, 17.5)                                # 50 LF, far off in the title block
    kept, left_out = fa.plan_walls(west + east + logo)
    assert len(kept) == 8 and left_out == 1


def test_a_legend_naming_its_types_in_captions_wins_over_a_finish_legend_and_its_note_sets_the_default():
    """Highline A7.01: the partition types are named in the caption under each section ("R1 1 Hour Rated Fire
    Partition", "A1, A2 Sound Retardant Partition", "A1 = 3 5/8\" MTL STUDS @ 16\" OC"), never on a line of their own,
    so the finish legend's bare codes (RF-2, PT-S1) beside the same title were read as the wall types. A3.01 note 1,
    "Interior partitions are" / "type A1 UON.", makes A1 the default."""
    sheet = [L("Interior Partition Types", 0.08, 0.944, 0.145, 0.956), L("Interior Partition Types", 0.906, 0.749, 0.969, 0.758),
             L("RF-2", 0.736, 0.277), L("PT-S1", 0.736, 0.435), L("Treated Plywood", 0.76, 0.28),
             L('5/8" TYPE \'X\' GWB EA', 0.555, 0.80, 0.588), L('A1 = 3 5/8" MTL STUDS @ 16" OC', 0.555, 0.832, 0.605),
             L('A2 = 6" MTL STUDS @ 16" OC', 0.555, 0.843, 0.60), L("A1, A2 Sound Retardant Partition", 0.504, 0.92, 0.58),
             L('3 5/8" MTL STUDS @ 16"', 0.676, 0.834, 0.713), L("R1 1 Hour Rated Fire Partition", 0.626, 0.92, 0.694),
             L("F4 Exterior Furring Partition", 0.186, 0.92, 0.249), L("CPT-1 Carpet - Color 1", 0.736, 0.255, 0.79)]
    plan = [L("R1", 0.3, 0.5), L("R1", 0.4, 0.6), L("F4", 0.25, 0.77), L("A1", 0.5, 0.71),
            L("1. See Sheet A7.01 for wall and partition types. Interior partitions are", 0.738, 0.046, 0.896, 0.054),
            L("type A1 UON. All interior partitions extend to structure/underside", 0.745, 0.055, 0.891, 0.063)]
    by_sheet = {"p.pdf#10": plan, "p.pdf#15": sheet}
    pc = {"R1": 2, "F4": 1, "A1": 1}
    leg = fa.legend_types(by_sheet, pc)
    by = {t["label"]: t for t in leg["types"]}
    assert set(by) == {"A1", "R1", "F4"} and by["A1"]["stud_in"] == 3.625
    assert fa.note_default(by_sheet, set(by))["label"] == "A1"


def _rotated_wing_pdf(path, deg=-6.0):
    """A 40 x 30 ft square building and, beside it, a 30 x 20 ft wing drawn turned ``deg`` degrees, both in thin double
    lines 0.4 ft apart at 1 pt = 0.1 ft; the wing's south wall has a 3 ft door (a break in both faces, its swing drawn)
    and a K1 tag with a leader to its west wall."""
    import math
    doc = fitz.open()
    p = doc.new_page(width=1200, height=800)
    for x0, y0, x1, y1 in ((100, 200, 500, 200), (100, 500, 500, 500), (100, 200, 100, 500), (500, 200, 500, 500),
                           (300, 200, 300, 500)):
        nx, ny = (0, 2) if y0 == y1 else (2, 0)
        p.draw_line((x0 - nx, y0 - ny), (x1 - nx, y1 - ny), width=0.3)
        p.draw_line((x0 + nx, y0 + ny), (x1 + nx, y1 + ny), width=0.3)
    a = math.radians(deg)
    c0 = (850.0, 400.0)
    turn = lambda x, y: (c0[0] + x * math.cos(a) - y * math.sin(a), c0[1] + x * math.sin(a) + y * math.cos(a))

    def wall(x0, y0, x1, y1, breaks=()):
        """centreline (x0, y0)-(x1, y1) in the wing's own frame, square; faces 2 pt each side, run 2 pt past the ends"""
        L = math.hypot(x1 - x0, y1 - y0)
        ux, uy = (x1 - x0) / L, (y1 - y0) / L
        cuts = [-2.0] + [v for b in breaks for v in b] + [L + 2.0]
        for off in (-2.0, 2.0):
            for s0, s1 in zip(cuts[::2], cuts[1::2]):
                p.draw_line(turn(x0 + ux * s0 - uy * off, y0 + uy * s0 + ux * off),
                            turn(x0 + ux * s1 - uy * off, y0 + uy * s1 + ux * off), width=0.3)
    wall(-150, -100, 150, -100)
    wall(-150, 100, 150, 100, breaks=[(140.0, 170.0)])           # the door: 3 ft in both faces
    wall(-150, -100, -150, 100)
    wall(150, -100, 150, 100)
    hinge = turn(-10.0, 98.0)
    leaf = turn(-10.0, 68.0)
    p.draw_line(hinge, leaf, width=0.2)
    p.draw_bezier(leaf, turn(6.0, 70.0), turn(18.0, 84.0), turn(20.0, 98.0), width=0.2)   # the swing
    p.insert_text(turn(-120.0, 0.0), "K1", fontsize=6)
    p.draw_line(turn(-123.0, -2.0), turn(-148.0, -2.0), width=0.2)  # its leader to the west wall
    doc.save(path)


def test_a_drawing_set_at_an_angle_is_read_in_its_own_square_frame(tmp_path):
    """Garrett A-1.1: the north addition is drawn turned -6 deg. Read by angled_walls alone it had no openings (net =
    gross) and no join, assembly or false-wall rules; read in its own square frame it takes the whole square pipeline,
    its runs turned back onto the sheet: on the sheet's -6 deg lines, centreline to centreline, the door out of net."""
    import math
    _rotated_wing_pdf(tmp_path / "plan.pdf")
    import sheet_image
    text = [{"text": ln["text"], "bbox": ln["bbox"]} for ln in sheet_image.extract_sheet_text(tmp_path, "plan.pdf#1").get("lines") or []]
    res = fa.takeoff(tmp_path, "plan.pdf#1", 0.1, {"plan.pdf#1": text}, 10.0, [])
    wing = [r for r in res["runs"] if r["line_norm"][0][0] > 600 / 1200]
    assert wing and all(r["axis"] == "a" for r in wing)
    for r in wing:
        (x0, y0), (x1, y1) = ((x * 1200, y * 800) for x, y in r["line_norm"])
        ang = math.degrees(math.atan2(y1 - y0, x1 - x0)) % 90
        assert min(abs(ang - 84), abs(ang - 84 + 90), abs(ang - 84 - 90)) < 0.5      # -6 deg and square to it
    assert sum(r["length_ft"] for r in wing) == pytest.approx(100.0, abs=3.0)
    (south,) = [r for r in wing if r["openings_ft"]]
    assert south["openings_ft"] == [pytest.approx(3.0, abs=0.3)] and len(south["openings_along"]) == 1
    assert south["net_ft"] == pytest.approx(south["length_ft"] - 3.0, abs=0.3)
    assert sum(r["length_ft"] for r in res["runs"]) == pytest.approx(170.0 + 100.0, abs=8.0)   # the square plan as before


def test_scattered_angled_walls_are_no_rotated_drawing():
    """A frame is turned only for a drawing: angled walls at one angle, enough of them, running both ways. One skewed
    wall (Yorktown's P6), a few at one angle all one way, or 45-degree hatch stay angled_walls' own."""
    import math

    def w(ang, L, x=0.0, y=0.0):
        u = (math.cos(math.radians(ang)), math.sin(math.radians(ang)))
        return {"axis": "a", "ang": ang % 180, "a0": 0.0, "a1": L, "p0": (x, y), "p1": (x + u[0] * L, y + u[1] * L)}
    wing = [w(174, 30), w(174, 30, 0, 20), w(84, 20), w(84, 20, 30, 0)]
    deg, cx, cy = fa.drawing_frame(wing, 0.1)
    assert deg == pytest.approx(6.0) and (cx, cy) != (0, 0)
    assert fa.drawing_frame([w(170, 60)], 0.1) is None                              # one wall
    assert fa.drawing_frame([w(174, 30, 0, k * 10) for k in range(4)], 0.1) is None  # all one way
    assert fa.drawing_frame([w(45, 30), w(135, 30), w(45, 30, 5), w(135, 30, 5)], 0.1) is None   # hatch's angle


def test_a_leader_runs_straight_never_round_a_door_swing(tmp_path):
    """Garrett A-1.1: the K2 tag's box margin reaches the end of door 227's swing (drawn as straight chords); followed
    chord by chord the swing ran down to the south wall, longer than the true leader across to the 229B wall."""
    import math
    doc = fitz.open()
    p = doc.new_page(width=1200, height=800)
    p.draw_line((509, 401), (545, 397), width=0.3)                                   # the leader
    hinge = (520.0, 440.0)
    r, a0 = math.hypot(16, 34), math.degrees(math.atan2(34, -16))                     # the swing's end in the box margin
    pts = [(hinge[0] + r * math.cos(math.radians(a)), hinge[1] - r * math.sin(math.radians(a)))
           for a in [a0 + 15 * k for k in range(5)] + [180.0]]
    for a, b in reversed(list(zip(pts, pts[1:]))):
        p.draw_line(a, b, width=0.2)                                                 # the swing, as chords
    doc.save(tmp_path / "plan.pdf")
    tag = {"label": "K2", "at": (50.4, 40.2), "bbox": [500 / 1200, 398 / 800, 508 / 1200, 404 / 800]}
    fa.leader_targets(tmp_path, "plan.pdf#1", [tag], 120.0, 80.0)
    assert tag["target"] == pytest.approx((54.5, 39.7), abs=0.15)


def test_a_wall_that_is_only_a_door_between_two_short_jambs_is_read():
    """Challis A101 (1/4" = 1'-0", 18 pt/ft): I.T. 105's west wall is door 105 between two 11 pt stubs, faces 7.13 pt
    apart with an insulation line inside each, each stub closed at the door by its jamb line (drawn in 0.9 / 5.3 / 0.9 pt
    pieces); both stubs under the readers' minimum stroke and run, the wall was never read."""
    f = lambda *p: tuple(round(x / 18, 4) for x in p)
    v = sorted([f(491.18, 636.5, 647.36), f(492.12, 636.5, 647.36), f(497.37, 636.5, 647.36), f(498.31, 636.5, 647.36),
                f(491.18, 704.36, 953.4),                                    # the west face runs on down the stair wall
                f(492.12, 704.36, 715.81), f(497.37, 704.36, 715.81), f(498.31, 704.36, 715.81),
                f(470.0, 704.36, 760.0)])                                    # a line farther off: no jamb reaches it
    h = sorted([f(647.36, 491.18, 498.31), f(704.36, 491.18, 498.31), f(636.5, 345.49, 616.61)])
    strokes = {"fine": {"h": h, "v": v}}
    door = lambda axis, c, t, lo, hi: True
    across = [{"axis": "h", "c": 630.0 / 18, "t": 13.0 / 18, "a0": 345.49 / 18, "a1": 616.61 / 18},     # the walls it
              {"axis": "h", "c": 722.0 / 18, "t": 12.0 / 18, "a0": 492.12 / 18, "a1": 550.43 / 18}]     # spans between
    walls = fa.door_stub_walls(strokes, door, across)
    assert [(w["axis"], round(w["c"] * 18, 1), round(w["t"] * 18, 1), round(w["a0"] * 18, 1), round(w["a1"] * 18, 1))
            for w in walls] == [("v", 494.7, 7.1, 636.5, 715.8)]
    assert fa.door_stub_walls(strokes, lambda *a: False, across) == []      # no door drawn in the break: no wall
    assert fa.door_stub_walls(strokes, door, across[:1]) == []              # one end free: a box, a partition's end
    read = {"axis": "v", "c": 494.745 / 18, "t": 7.13 / 18, "a0": 636.5 / 18, "a1": 715.81 / 18}
    assert fa.door_stub_walls(strokes, door, across + [read]) == []         # a door in a wall already read
    merged = fa.merge_assemblies(across + walls)                             # the door stays the wall's break
    assert [[(round(a * 18, 1), round(b * 18, 1)) for a, b in w["gaps"]] for w in merged if w["axis"] == "v"] == \
        [[(647.4, 704.4)]]


def test_a_thin_pair_of_a_heavy_walls_face_and_a_lighter_line_beside_it_is_no_wall(tmp_path):
    """Milwaukee A102: the thin-line reader paired 116-N's 1.56 pt south face with a 0.48 pt leader line 20 pt below, and
    117-W's face with the 0.72 pt door frame beside it; merge_assemblies fused each with its heavy wall (26.6 pt, 36 pt)
    and the centrelines missed the walls. Its own thin read of the wall stays, and so does a thin pair whose far line is
    as heavy as the wall (Set E A101: the heavy reader read a 0.24 pt layer of the C8B wall, the thin reader the wall)."""
    doc = fitz.open()
    p = doc.new_page(width=1200, height=800)
    p.draw_line((100, 200), (400, 200), width=1.56), p.draw_line((100, 206.5), (400, 206.5), width=1.56)
    p.draw_line((100, 218.5), (450, 218.5), width=0.48)                                    # the leader line
    p.draw_line((100, 500), (400, 500), width=0.24), p.draw_line((100, 503), (400, 503), width=0.24)
    p.draw_line((100, 510), (400, 510), width=1.2)
    doc.save(tmp_path / "plan.pdf")
    heavy = {"axis": "h", "c": 20.325, "t": 0.65, "a0": 10.0, "a1": 40.0}
    beside = {"axis": "h", "c": 21.25, "t": 1.2, "a0": 10.0, "a1": 40.0, "double": True}
    same = dict(heavy, double=True)
    layer = {"axis": "h", "c": 50.15, "t": 0.3, "a0": 10.0, "a1": 40.0}
    wall = {"axis": "h", "c": 50.65, "t": 0.7, "a0": 10.0, "a1": 40.0, "double": True}
    walls = [heavy, beside, same, layer, wall]
    assert fa.drop_beside(walls, tmp_path, "plan.pdf#1", 120.0, 80.0) == [heavy, same, layer, wall]
    assert [(round(w["c"], 3), round(w["t"], 2)) for w in fa.merge_assemblies(fa.drop_beside(
        walls, tmp_path, "plan.pdf#1", 120.0, 80.0))] == [(20.325, 0.65), (50.5, 1.0)]


def test_an_end_inside_the_wall_it_meets_never_runs_on_to_the_next():
    """Set E A101: 111-E's end lay inside the 100-N wall (past its centreline) and ran on 4.5 ft to a short piece beyond."""
    v = {"axis": "v", "c": 10.0, "t": 0.6, "a0": 0.0, "a1": 20.2}
    met = {"axis": "h", "c": 20.0, "t": 0.6, "a0": 0.0, "a1": 10.3}
    beyond = {"axis": "h", "c": 24.5, "t": 0.5, "a0": 9.5, "a1": 12.0}
    out = fa.join_wall_lines([v, met, beyond])
    assert [w["a1"] for w in out if w["axis"] == "v"] == [20.2]


def test_a_title_ending_a_notes_sentence_is_no_legend_and_a_schedules_type_column_is():
    """Milwaukee A102: "SEE FLOOR PLAN FOR" / "PARTITION TYPE" in a wall detail read as a legend title and outranked the
    set's real legend, a G001 schedule whose type column is headed "WALL TYPE #": every short token on the plan near the
    note (detail bubbles D3, A5; finish tags POR-1, PT-3) became a wall type."""
    plan = [L("SEE FLOOR PLAN FOR", 0.384, 0.357, 0.413, 0.361), L("PARTITION TYPE", 0.384, 0.362, 0.405, 0.366),
            L("D3", 0.318, 0.404, 0.329, 0.418), L("METAL STUD FRAMING", 0.33, 0.43, 0.36),
            L("S3A", 0.64, 0.82), L("S3B", 0.57, 0.86), L("S3A", 0.61, 0.86), L("D3", 0.66, 0.87)]
    g001 = [L("WALL TYPE #", 0.757, 0.498, 0.774, 0.502), L("S3A", 0.762, 0.505, 0.768, 0.511),
            L('3-5/8" MTL STUDS', 0.778, 0.506, 0.80, 0.51), L("WALL TYPE #", 0.763, 0.688, 0.78, 0.693),
            L("S3B", 0.768, 0.696, 0.775, 0.702), L('3-5/8" MTL STUDS', 0.785, 0.697, 0.807, 0.701)]
    pc = {"S3A": 2, "S3B": 1, "D3": 2}
    leg = fa.legend_types({"a.pdf#3": plan, "a.pdf#1": g001}, pc)
    assert leg["sheet"] == "a.pdf#1" and {t["label"] for t in leg["types"]} == {"S3A", "S3B"}


def test_tags_read_past_a_walls_end_never_cut_it_backwards():
    """Milwaukee A102: two tags of different types read 3 ft past a wall's end cut it there, and the last part ran from
    the cut back to the wall's end, a negative length."""
    w = {"axis": "v", "c": 95.0, "a0": 65.3, "a1": 77.1, "t": 1.6,
         "tag_along": [(80.0, "P1"), (80.5, "P2"), (81.0, "P2")]}
    parts = fa._split_at_tags([w])
    assert all(p["a1"] > p["a0"] for p in parts) and sum(p["a1"] - p["a0"] for p in parts) == pytest.approx(11.8)


def test_a_wall_cut_between_two_tags_keeps_its_door_whole():
    """Milwaukee A102: one wall line tagged S3B on its west part and S3A on its east was cut halfway between the tags,
    inside door 116.1's 6'-4" pair: neither part held the whole gap and the door was never deducted."""
    w = {"axis": "h", "c": 50.0, "t": 0.4, "a0": 0.0, "a1": 30.0, "gaps": [(12.0, 18.4)],
         "tag_along": [(5.0, "S3B"), (25.0, "S3A")]}
    parts = fa._split_at_tags([w])
    assert len(parts) == 2 and not any(p_["a0"] < 15.0 < p_["a1"] and p_["a0"] > 12.0 for p_ in parts)
    fa.openings_of(parts)
    assert sum(sum(p_["openings_ft"]) for p_ in parts) == pytest.approx(6.4)


def test_a_sidelight_glazed_down_the_wall_middle_is_an_opening_a_wet_wall_is_not():
    """Highline A3.01's door pairs have sidelights whose glass is two heavy strokes down the wall's centreline between
    the frames: read as faces, the sidelights were wall. Heavy strokes that lie off the centreline are the faces; a
    stretch freed only by setting the middle aside is a sidelight up to SIDELIGHT_FT (a whole wall with fixtures near
    its middle is not: Worcester A-101's wet wall)."""
    fx = fy = 100.0
    page = {"W": 1000.0, "H": 1000.0, "pens": [{"width_pt": 1.2}, {"width_pt": 0.3}], "segs": [
        (100, 500, 300, 500, 0), (100, 504, 300, 504, 0),          # wall faces 10 .. 30 ft (0.4 ft thick)
        (335, 500, 500, 500, 0), (335, 504, 500, 504, 0),          # ...and 33.5 .. 50 ft
        (300, 501.9, 335, 501.9, 0), (300, 502.1, 335, 502.1, 0),  # sidelight glass, heavy, down the middle
        (300, 500, 335, 500, 1), (300, 504, 335, 504, 1)]}         # its frame lines, light, on the faces
    w = {"axis": "h", "c": 50.2, "t": 0.4, "a0": 10.0, "a1": 50.0, "gaps": []}
    fa.glazing_gaps([w], page, fx, fy)
    assert [(round(a, 1), round(b, 1)) for a, b in w["gaps"]] == [(30.0, 33.5)]


def test_a_sidelight_beside_a_door_is_an_opening_though_its_frame_lines_run_on_the_faces():
    """Lansing A101's classroom entries: a short wall that is mostly door and sidelight, its heavy faces only at the two
    ends. The door's break stops where the sidelight's light frame lines run on along the face lines: the rest of the
    stretch between the heavy faces, glazed, is the sidelight."""
    fx = fy = 100.0
    page = {"W": 1000.0, "H": 1000.0, "pens": [{"width_pt": 1.2}, {"width_pt": 0.24}], "segs": [
        (100, 500, 102, 500, 0), (100, 504, 102, 504, 0),          # heavy faces at the west end (10 .. 10.2 ft)
        (150, 500, 158, 500, 0), (150, 504, 158, 504, 0),          # ...and the east end (15 .. 15.8 ft)
        (129, 500, 150, 500, 1), (129, 504, 150, 504, 1),          # sidelight frame, light, on the face lines
        (129, 501, 150, 501, 1), (129, 503, 150, 503, 1)]}         # ...and its glass
    w = {"axis": "h", "c": 50.2, "t": 0.4, "a0": 10.0, "a1": 15.6, "gaps": [(10.2, 12.9)]}    # the door's break
    fa.glazing_gaps([w], page, fx, fy)
    assert [(round(a, 1), round(b, 1)) for a, b in w["gaps"]] == [(10.2, 12.9), (12.9, 15.0)]


def test_a_wall_runs_on_through_a_door_to_its_short_pier_at_the_corner():
    """Office AE100's corridor 200C: a 1.1 ft pier at the corner, then door D15, then the read wall. The pier is too
    short to be read, so the wall stopped at the door; it runs on through the door and the pier to the wall across."""
    strokes = {"fine": {"h": [(10.0, 0.0, 1.1), (10.0, 4.7, 30.0), (10.4, 0.0, 1.1), (10.4, 4.7, 30.0)], "v": []}}  # by c
    across = {"axis": "v", "c": -0.2, "t": 0.4, "a0": 0.0, "a1": 20.0}
    w = {"axis": "h", "c": 10.2, "t": 0.4, "a0": 4.7, "a1": 30.0, "gaps": []}
    door = lambda axis, c, t, lo, hi: True
    assert fa.door_pier_ends(strokes, door, [w, across]) == 1
    assert w["a0"] == 0.0 and w["gaps"] == [(1.1, 4.7)]
    w2 = {"axis": "h", "c": 10.2, "t": 0.4, "a0": 4.7, "a1": 30.0, "gaps": []}
    assert fa.door_pier_ends(strokes, door, [w2]) == 0              # a pier butting nothing is a scrap


def test_a_door_beside_a_tee_is_only_as_wide_as_both_faces_leave_open():
    """Office AE100's corridor 200C: a demising wall tees in beside each door, breaking the corridor's north face
    there, while the south face runs on to the door frame. The opening is where neither face is drawn: the door,
    not the door plus the stretch to the tee. A leaf drawn inside the opening (a slider) is no face."""
    strokes = {"h": sorted([(10.0, 0.0, 1.0), (10.4, 0.0, 2.0),          # north face stops at the tee, south runs on
                            (10.0, 5.6, 9.0), (10.4, 5.6, 9.0),          # both resume past the 3.6 ft door
                            (10.44, 2.0, 5.6)]), "v": []}               # the slider's leaf, inside the band
    w = {"axis": "h", "c": 10.2, "t": 0.4, "a0": 0.0, "a1": 9.0, "gaps": [(1.0, 5.6)]}
    tee = {"axis": "v", "c": 0.8, "t": 0.4, "a0": 0.0, "a1": 10.2}
    fa.narrow_gaps([w, tee], strokes)
    assert w["gaps"] == [(2.0, 5.6)]
    w2 = dict(w, gaps=[(1.0, 5.6)])
    fa.narrow_gaps([w2], strokes)                                           # no wall tees in: the break stands
    assert w2["gaps"] == [(1.0, 5.6)]


class _NoDoor:
    """OpeningEvidence with nothing drawn in any break"""
    arc_strokes, lines = [], []

    def in_break(self, *a, **k):
        return False


def test_a_break_both_faces_are_drawn_across_is_wall_unless_a_door_or_window_is_drawn_in_it():
    """JB A-401's Jan Cl 112: its north face stops for a moment where the toilet stalls' two lines meet it and its
    south face runs on unbroken, so the run was bridged across a 2 ft 'break' read as an opening. Both faces drawn
    over most of a break is wall; a leaf's swing or glazing drawn in it (Set E A101's slider W3) keeps it."""
    strokes = {"h": sorted([(10.0, 0.0, 4.0), (10.0, 4.3, 5.7), (10.0, 6.0, 9.0),     # north: broken twice
                            (10.4, 0.0, 9.0)]), "v": []}                                # south: unbroken
    w = {"axis": "h", "c": 10.2, "t": 0.4, "a0": 0.0, "a1": 9.0, "gaps": [(4.0, 6.0)]}
    fa.narrow_gaps([w], strokes, _NoDoor())
    assert w["gaps"] == []
    w2 = dict(w, gaps=[(4.0, 6.0)])
    fa.narrow_gaps([w2], strokes)                                   # no evidence read: left as it was
    assert w2["gaps"] == [(4.0, 6.0)]
    ev = fa.OpeningEvidence.__new__(fa.OpeningEvidence)
    ev.curves, ev.chords, ev.arc_strokes = [], [], []
    ev.lines = [(4.0, 10.15, 5.1, 10.15), (4.9, 10.25, 6.0, 10.25)]      # a slider's two panels inside the band
    assert ev.in_break("h", 10.2, 0.4, 4.0, 6.0)
    ev.arc_strokes = [(4.0, 10.2 - 2.0, 6.0, 10.2, True)]                # a leaf's arc: hinge at 4.0, radius 2
    ev.lines = []
    assert ev.in_break("h", 10.2, 0.4, 4.0, 6.0)
    ev.arc_strokes = [(4.5, 9.0, 5.5, 9.0, True)]                        # a fixture's curve beside it
    assert not ev.in_break("h", 10.2, 0.4, 4.0, 6.0)


def test_a_narrow_break_one_face_runs_across_is_wall_unless_a_leaf_closes_on_its_far_jamb():
    """JB A-401's Jan Cl 112 again, as the wall reader sees it: the north face's short pieces between the stalls are
    gone, the south face runs right across the 2 ft break. A break narrower than any doorway with one face drawn
    across it is wall unless a leaf's arc in it reaches the far jamb (a urinal's curve beside it never does); an
    overhead door drawn shut across a wide opening stays an opening."""
    strokes = {"h": sorted([(10.0, 0.0, 4.0), (10.0, 6.0, 9.0), (10.4, 0.0, 9.0)]), "v": []}
    w = {"axis": "h", "c": 10.2, "t": 0.4, "a0": 0.0, "a1": 9.0, "gaps": [(4.0, 6.0)]}
    assert fa._faces_drawn_across(strokes["h"], [l[0] for l in strokes["h"]], (10.0, 10.4), (4.0, 6.0)) == "one"
    fa.narrow_gaps([w], strokes, _NoDoor())
    assert w["gaps"] == []
    wide = {"h": sorted([(10.0, 0.0, 4.0), (10.0, 14.0, 20.0), (10.4, 0.0, 20.0)]), "v": []}
    assert fa._faces_drawn_across(wide["h"], [l[0] for l in wide["h"]], (10.0, 10.4), (4.0, 14.0)) is False
    ev = fa.OpeningEvidence.__new__(fa.OpeningEvidence)
    ev.curves, ev.chords, ev.lines = [], [], []
    ev.arc_strokes = [(4.0, 10.2 - 2.0, 6.0, 10.2, True)]                # hinge 4.0, closes at the far jamb 6.0
    assert ev.in_break("h", 10.2, 0.4, 4.0, 6.0, closing=True)
    ev.arc_strokes = [(4.0 + 2.0 * math.cos(1.2), 10.2 - 2.0 * math.sin(1.2), 4.0, 10.2 - 2.0, True)]   # never closes
    assert ev.in_break("h", 10.2, 0.4, 4.0, 6.0) and not ev.in_break("h", 10.2, 0.4, 4.0, 6.0, closing=True)


# LongHorn A1.2 (real page fractions, a real restaurant set): a WALL TYPE SCHEDULE that builds each tag from a circled stud
# type, a boxed sheathing letter per side and a modifier; keynotes are bare numbers in hexagons on the same plan
STUD_SCHEDULE = [L("WALL TYPE SCHEDULE", 0.7695, 0.3097, 0.81, 0.315), L("STUD TYPES", 0.7689, 0.3662, 0.79, 0.3700),
                 L("3", 0.7722, 0.3755, 0.7745, 0.3795), L('2 X 3 WOOD STUDS 2 16" O.C.', 0.7798, 0.3745, 0.83, 0.3785),
                 L("4", 0.7722, 0.3833, 0.7745, 0.3873), L('2 X 4 WOOD STUDS @ 16" O.C.', 0.7798, 0.3824, 0.83, 0.3864),
                 L("1", 0.95, 0.3824, 0.952, 0.3864),                                     # the NOTE column
                 L("6", 0.7722, 0.3995, 0.7745, 0.4035), L('2 X 6 WOOD STUDS @ 16" O.C.', 0.7798, 0.3991, 0.83, 0.4031),
                 L("EX", 0.7712, 0.4241, 0.7755, 0.4281), L("EXISTING WALL TO REMAIN", 0.7798, 0.4241, 0.83, 0.4281),
                 L("INTERIOR SHEATHING TYPES", 0.7685, 0.4319, 0.82, 0.4357),
                 L("a", 0.7722, 0.4407, 0.7740, 0.4447), L('1/2" PLY-BEAD PLYWOOD TO 4\'-0" A.F.F.', 0.7795, 0.4398, 0.84, 0.4438),
                 L("f", 0.7722, 0.4819, 0.7740, 0.4859), L('5/8" DENSSHIELD TO 6\'-6" A.F.F.', 0.7798, 0.4810, 0.84, 0.4850),
                 L("MODIFIERS", 0.7685, 0.5653, 0.79, 0.5690),
                 L("48", 0.7705, 0.5981, 0.7755, 0.6021), L("PARTIAL HEIGHT WALL - NUMBER INDICATES HEIGHT", 0.7798, 0.5977, 0.84, 0.6017),
                 L("a", 0.8207, 0.3505, 0.8225, 0.3545), L("6", 0.8257, 0.3509, 0.8275, 0.3549)]   # the schedule's diagram


def test_a_stud_type_schedule_reads_its_stud_rows_and_their_parts():
    leg = fa.stud_schedule({"lh.pdf#7": STUD_SCHEDULE})
    by = {t["label"]: t for t in leg["types"]}
    assert set(by) == {"3", "4", "6", "EX"}                       # sheathing letters and modifiers are no framing type
    assert by["4"]["stud_in"] == 3.5 and by["6"]["stud_in"] == 5.5 and by["4"]["spacing_in"] == 16.0
    assert by["EX"]["existing"] and not by["4"]["existing"]
    assert {"A", "F", "48"} <= leg["parts"]


def test_a_bare_stud_code_is_a_tag_only_beside_its_parts_and_never_in_the_schedule():
    """A keynote hexagon "4" or a grid bubble "E" has no sheathing letter beside it; the "a 6" of the schedule's own
    diagram is no tag on a wall."""
    leg = fa.stud_schedule({"lh.pdf#7": STUD_SCHEDULE})
    plan = [L("4", 0.40, 0.30, 0.4018, 0.304), L("a", 0.4035, 0.30, 0.4053, 0.304),           # a wall tag "4 a"
            L("6", 0.50, 0.40, 0.5018, 0.404), L("f", 0.4965, 0.40, 0.4983, 0.404),             # "f 6"
            L("4", 0.60, 0.50, 0.6018, 0.504),                                                  # keynote 4, alone
            L("4", 0.45, 0.20, 0.4518, 0.204), L("48", 0.45, 0.194, 0.4525, 0.198)]             # partial-height "48 / 4"
    labels = {t["label"] for t in leg["types"]}
    tags = fa.composite_tags(fa.plan_tags(STUD_SCHEDULE + plan, labels, 100.0, 100.0), STUD_SCHEDULE + plan, leg, 100.0, 100.0)
    got = sorted((t["label"], round(t["at"][0]), t["parts"][0]) for t in tags)
    assert got == [("4", 40, "A"), ("4", 45, "48"), ("6", 50, "F")]


def test_a_legend_without_stud_rows_is_no_stud_schedule():
    assert fa.stud_schedule({"a.pdf#4": LEGEND + PLAN}) is None


@pytest.mark.parametrize("layer,kind", [("x01plan_LH9.1R.dwg|A-Wall-Intr", "wall"), ("A-WALL", "wall"),
                                        ("x01plan_LH9.1R.dwg|A-Eqpm-Ktch", "other"), ("A-Furn", "other"),
                                        ("P-Sanr-Fixt", "other"), ("A-Glaz", None), ("", None), ("0", None)])
def test_a_layer_name_says_wall_or_not(layer, kind):
    assert fa._layer_kind(layer) == kind


def test_a_wall_drawn_on_the_equipment_layer_is_left_out_where_the_sheet_layers_its_walls():
    """LongHorn A1.2: the screened kitchen equipment rows (A-Eqpm-Ktch, #cccccc) read as 120 LF of 2x4 wall."""
    pens = [{"width_pt": 1.44, "colour": "#000000", "layer": "A-Wall-Intr"},
            {"width_pt": 0.84, "colour": "#cccccc", "layer": "A-Eqpm-Ktch"}]
    # 72 pt per foot both ways: a 10 ft wall at y = 5 ft, faces 0.25 ft apart, and a 10 ft "wall" of equipment at y = 20 ft
    segs = [(0, 5 * 72 - 9, 720, 5 * 72 - 9, 0), (0, 5 * 72 + 9, 720, 5 * 72 + 9, 0),
            (0, 20 * 72 - 9, 720, 20 * 72 - 9, 1), (0, 20 * 72 + 9, 720, 20 * 72 + 9, 1)]
    page = {"W": 72 * 40, "H": 72 * 40, "segs": segs, "pens": pens}
    walls = [{"axis": "h", "c": 5.0, "t": 0.25, "a0": 0.0, "a1": 10.0}, {"axis": "h", "c": 20.0, "t": 0.25, "a0": 0.0, "a1": 10.0}]
    kept, dropped = fa.drop_off_layer(walls, page, 40.0, 40.0)
    assert [w["c"] for w in kept] == [5.0] and dropped == 1
    unlayered = dict(page, pens=[dict(p, layer="") for p in pens])
    assert len(fa.drop_off_layer(walls, unlayered, 40.0, 40.0)[0]) == 2       # no layer names: every wall stays


def test_an_existing_or_by_others_type_is_never_carried_onto_an_untagged_wall():
    """Yorktown A-1 (10-30 key run): 488 LF of untagged new partitions were typed P9, "existing CMU & brick w/ existing
    furring", because the P9 tags' walls were drawn at the same thickness. A legend type that is not ours (EXISTING, BY
    OTHERS, TO REMAIN) types only the walls its own tags sit on; an untagged wall falls to a type of ours."""
    walls = _box(0, 0, 40, 30) + [{"axis": "v", "c": 20, "a0": 0, "a1": 30, "t": 0.4},     # tagged P9 (existing)
                                  {"axis": "v", "c": 30, "a0": 0, "a1": 30, "t": 0.4},     # tagged P1 (ours)
                                  {"axis": "v", "c": 10, "a0": 0, "a1": 30, "t": 0.4}]     # untagged, same thickness
    for w in walls:
        w["group"] = 1
    fa.mark_exterior(walls)
    tags = [{"label": "P9", "at": (20.0, 5.0)}, {"label": "P9", "at": (20.0, 25.0)}, {"label": "P1", "at": (30.0, 15.0)},
            {"label": "P6", "at": (10.0, -3.5)}]
    assert fa.assign_types(walls, tags) == 4
    legend = {"types": [{"label": "P9", "text": "EXISTING CMU & BRICK WALL W/ EXISTING FURRING", "existing": True},
                        {"label": "P1", "text": 'NEW 3-5/8" METAL STUD PARTITION W/ 5/8" GYP. BD. BOTH SIDES', "existing": False},
                        {"label": "P6", "text": "CMU & BRICK VENEER WALL", "existing": False, "side": "exterior"}]}
    decisions = fa.carry_untyped(walls, legend)
    assert walls[4]["type"] == "P9" and walls[4]["type_from"] == "tag"            # its own tags still type it
    assert walls[6]["type"] == "P1" and walls[6]["type_from"] == "drawn at the thickness of the walls tagged P1"
    assert "P9" not in {d["carried"] for d in decisions}


def test_a_legend_label_with_no_build_up_and_no_wall_word_beside_it_is_a_mark_not_a_type():
    """Yorktown A-1: door marks D19 and D27 print twice or more on the plan beside the WALL LEGEND's P1..P13 (which are all
    described), so they passed as types and 30 LF was framed as "D19". Highline's "R1 1 Hour Rated Fire Partition" caption
    (a label beside a wall word, no build-up read) stays a type."""
    legend = [L("WALL LEGEND", 0.15, 0.09, 0.19, 0.098),
              L("P1", 0.06, 0.30), L('P1 - NEW 3-5/8" METAL STUD PARTITION W/ 5/8" GYP. BD. BOTH SIDES', 0.06, 0.30, 0.3),
              L("P2", 0.06, 0.34), L('P2 - NEW 3-5/8" METAL STUD PARTITION W/ INSULATION', 0.06, 0.34, 0.3),
              L("R1 1 Hour Rated Fire Partition", 0.5, 0.9, 0.6)]
    plan = [L("P1", 0.4, 0.5), L("P2", 0.45, 0.5), L("D19", 0.5, 0.6), L("D19", 0.52, 0.7), L("R1", 0.6, 0.6), L("R1", 0.62, 0.7)]
    pc = {"P1": 1, "P2": 1, "D19": 2, "R1": 2}
    leg = fa.legend_types({"a.pdf#4": legend + plan}, pc)
    assert "D19" not in {t["label"] for t in leg["types"]}
    assert "R1" in {t["label"] for t in leg["types"]}


# ── existing vs new walls on a renovation set ────────────────────────────────────────────────────────────────────────
def _renovation_pdf(path, notes=("EXISTING WALL TO REMAIN",) * 3, grey_wing=False, hatch=False, thick_south=False):
    """A fictional 40 x 30 ft plan in thin double lines (1 pt = 0.1 ft), a partition across it, the given notes, and
    optionally a second building whose walls are a light-grey poche (existing walls drawn as fill)."""
    doc = fitz.open()
    p = doc.new_page(width=1200, height=800)
    for x0, y0, x1, y1 in ((100, 200, 500, 200), (100, 500, 500, 500), (100, 200, 100, 500), (500, 200, 500, 500),
                           (300, 200, 300, 500)):
        if thick_south and y0 == y1 == 500:
            continue
        nx, ny = (0, 2) if y0 == y1 else (2, 0)
        p.draw_line((x0 - nx, y0 - ny), (x1 - nx, y1 - ny), width=0.3)
        p.draw_line((x0 + nx, y0 + ny), (x1 + nx, y1 + ny), width=0.3)
    if thick_south:                      # the south wall again as a 12 in (6 pt each side of centre) pair, the others 4.8 in
        p.draw_line((100, 500 - 6), (500, 500 - 6), width=0.3)
        p.draw_line((100, 500 + 6), (500, 500 + 6), width=0.3)
    if grey_wing:
        for x0, y0, x1, y1 in ((600, 200, 1000, 204), (600, 500, 1000, 504), (600, 200, 604, 504), (996, 200, 1000, 504)):
            p.draw_rect(fitz.Rect(x0, y0, x1, y1), color=None, fill=(0.75, 0.75, 0.75))
    for i, t in enumerate(notes):
        p.insert_text((120, 560 + 14 * i), t, fontsize=7)
    for i in range(14 if hatch else 0):      # a 45-degree hatch fill, 28 pt (2.8 ft) apart, strokes 10 ft long
        x = 620 + i * 28
        for dx in (0, 3):                    # each stroke a face pair 0.3 ft apart, as a wall reads
            p.draw_line((x + dx, 220), (x + 100 + dx, 320), width=0.3)
    doc.save(path)


def _lines(tmp_path):
    import sheet_image
    return {"plan.pdf#1": [{"text": ln["text"], "bbox": ln["bbox"]}
                           for ln in sheet_image.extract_sheet_text(tmp_path, "plan.pdf#1").get("lines") or []]}


def test_a_renovation_sheet_with_no_existing_mark_to_read_warns_that_the_walls_may_be_existing(tmp_path):
    """USDA Building 63 AE101: every wall is 'existing to remain' and the tool listed 962 LF of it as framing with nothing
    said. The walls are still listed (nothing is guessed away), under a warning that names the evidence."""
    _renovation_pdf(tmp_path / "plan.pdf")
    res = fa.takeoff(tmp_path, "plan.pdf#1", 0.1, _lines(tmp_path), 10.0, [])
    chk = res["existing_check"]
    assert res["total_lf"] > 100 and chk["status"] == "warn"
    assert chk["message"].startswith("Renovation set: these may be existing walls")
    assert chk["evidence"]["existing_notes_on_sheet"] == 3 and chk["evidence"]["existing_lf_left_out"] == 0


def test_a_new_work_sheet_gets_no_existing_warning(tmp_path):
    _renovation_pdf(tmp_path / "plan.pdf", notes=("TYPICAL PARTITION", "VERIFY IN FIELD"))
    res = fa.takeoff(tmp_path, "plan.pdf#1", 0.1, _lines(tmp_path), 10.0, [])
    assert res["existing_check"]["status"] == "new_work" and res["existing_check"]["message"] == ""


def test_the_existing_check_reads_the_plans_own_marks_before_it_warns():
    by = {"s#1": [{"text": "EXISTING WALL TO REMAIN", "bbox": [0, 0, .1, .1]}] * 4}
    assert fa.existing_check(by, "s#1", 0.0, True, 300.0)["status"] == "legend_honoured"     # filled NEW / outlined EXISTING
    # grey fill alone is never the legend (Office AD-100: grey = "area not in contract"): 851 of 2,435 LF left out, the rest
    # still existing walls, and the old rule called that "honoured"
    grey = fa.existing_check(by, "s#1", 851.4, False, 1583.4)
    assert grey["status"] == "warn" and "851.4 LF" in grey["message"] and "35%" in grey["message"]


def test_a_sheet_with_a_demolition_title_and_an_existing_note_is_a_renovation():
    by = {"s#1": [{"text": "EXISTING CORRIDOR", "bbox": [0, 0, .1, .1]}],
          "s#2": [{"text": "FIRST FLOOR DEMOLITION PLAN", "bbox": [0, 0, .1, .1]}]}
    assert fa.existing_check(by, "s#1", 0.0, False, 500.0)["status"] == "warn"


def test_a_demolition_sheet_has_no_new_walls_whatever_the_fill_says():
    """Office AD-100 (demolition floor plan) and a St. Louis renovation's demolition elevations listed 1,583 / 1,121 LF as
    framing. Everything drawn on a demolition sheet is existing (to remain or to be removed)."""
    by = {"s#1": [{"text": "LEVEL 2 - DEMOLITION FLOOR PLAN", "bbox": [0, 0, .1, .1]}]}
    chk = fa.existing_check(by, "s#1", 851.4, False, 1583.4)
    assert chk["status"] == "warn" and "demolition sheet" in chk["message"] and chk["evidence"]["demolition_sheet"] is True
    by = {"s#1": [{"text": "GENERAL DEMOLITION NOTES:", "bbox": [0, 0, .1, .1]}]}
    assert fa.existing_check(by, "s#1", 0.0, False, 1121.5)["evidence"]["demolition_sheet"] is True


def test_a_hatch_fill_is_not_read_as_angled_walls(tmp_path):
    """Office AE-100: the legend's 'area is not in contract' hatch read as 56 angled walls, 1,052 LF, 38% of the sheet's
    list. A fill of parallel lines at an even pitch is left out and counted; a real plan beside it is unchanged."""
    _renovation_pdf(tmp_path / "plan.pdf", notes=("TYPICAL PARTITION",), hatch=True)
    res = fa.takeoff(tmp_path, "plan.pdf#1", 0.1, _lines(tmp_path), 10.0, [])
    assert res["hatch_left_out"]["runs"] >= 8 and res["hatch_left_out"]["lf"] > 100
    assert all(r["axis"] != "a" for r in res["runs"])
    assert res["total_lf"] == pytest.approx(170.0, abs=8.0)      # the square plan as before


def test_two_perpendicular_families_of_angled_walls_are_not_a_hatch():
    walls = []
    for k in range(4):
        walls.append({"axis": "a", "t": .3, "p0": (k * 12.0, 0.0), "p1": (k * 12.0 + 21.2, 21.2)})
        walls.append({"axis": "a", "t": .3, "p0": (k * 12.0, 40.0), "p1": (k * 12.0 + 21.2, 18.8)})
    kept, hatch = fa.drop_hatch(walls)
    assert not hatch and len(kept) == 8
    one = [{"axis": "a", "t": .3, "p0": (k * 2.8, 0.0), "p1": (k * 2.8 + 10, 10.0)} for k in range(14)]
    kept, hatch = fa.drop_hatch(one)
    assert len(hatch) == 14 and not kept


def test_a_sawtooth_wall_is_not_a_hatch():
    """MSU Reid A131: 14 runs at 45 and 14 at 135 degrees, evenly pitched, are a zigzag wall the graded plan counts."""
    saw = []
    for k in range(14):
        saw.append({"axis": "a", "t": .5, "p0": (k * 6.0, 0.0), "p1": (k * 6.0 + 4.0, 4.0)})
        saw.append({"axis": "a", "t": .5, "p0": (k * 6.0 + 4.0, 4.0), "p1": (k * 6.0 + 8.0, 0.0)})
    kept, hatch = fa.drop_hatch(saw)
    assert not hatch and len(kept) == 28


def test_a_run_as_thick_as_an_existing_wall_is_likely_existing_on_a_renovation_sheet(tmp_path):
    """Office AE-100: the existing walls are 12 in bands, the new partitions 4.8 in. On a renovation sheet a thick run says
    so (a second signal, never an auto-dismiss); on a new-work sheet nothing is said."""
    _renovation_pdf(tmp_path / "plan.pdf", thick_south=True)
    res = fa.takeoff(tmp_path, "plan.pdf#1", 0.1, _lines(tmp_path), 10.0, [])
    thick = [r for r in res["runs"] if r.get("likely_existing")]
    assert res["existing_check"]["status"] == "warn" and thick
    assert all(r["thickness_in"] >= fa.EXISTING_THICK_IN for r in thick)
    assert all("likely_existing" not in r for r in res["runs"] if r["thickness_in"] < fa.EXISTING_THICK_IN)
    assert res["existing_check"]["evidence"]["thick_runs"] == len(thick)
    _renovation_pdf(tmp_path / "plan.pdf", notes=("TYPICAL PARTITION",), thick_south=True)
    res = fa.takeoff(tmp_path, "plan.pdf#1", 0.1, _lines(tmp_path), 10.0, [])
    assert res["existing_check"]["status"] == "new_work" and not any(r.get("likely_existing") for r in res["runs"])
