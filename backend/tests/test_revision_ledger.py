"""Revision delta ledger and ink-level carry (port of OpenTakeoff #677, revision_compare.py).

The PR's worked examples, in 1.0's model (one annotations document; a carried shape keeps its id or names the
original in origin.carried.from_shape):
- A-100: four moved bollards (1-vertex count marks) and a 2-point run on a moved wall are flagged; a slab inside the
  box of a long changed dashed line is NOT (it touches no changed ink); re-chunked text is no change; a retyped date is
  one text change; before the revised sheet is measured the bollards are 4 EA of exposure, not a delta.
- reconciliation: delta = attributed + unattributed to 0.01 SF; a quantity that moved where the drawing did not is
  named in an "unattributed" entry.
- the five-sheet benchmark keyed by hand: precision and recall 1.0.
"""
import pytest

import revision_compare as rc

W, H = 2400.0, 1800.0
PX = (W, H)


def n(x, y):
    return [x / W, y / H]


def _shape(sid, sheet, role, pts, computed, **kw):
    return {"id": sid, "sheet_id": sheet, "condition_id": kw.pop("cond", "c1"), "measure_role": role,
            "verts_norm": [n(*p) for p in pts], "computed": computed, **kw}


BASE_SEGS = [
    (100, 100, 2200, 100), (2200, 100, 2200, 1600), (2200, 1600, 100, 1600), (100, 1600, 100, 100),
    (495, 400, 505, 400), (500, 395, 500, 405), (575, 400, 585, 400), (580, 395, 580, 405),
    (495, 480, 505, 480), (500, 475, 500, 485), (575, 480, 585, 480), (580, 475, 580, 485),
    (300, 900, 600, 900),
    (150, 150, 1000, 150), (1100, 150, 2150, 150), (2150, 200, 2150, 900), (2150, 1000, 2150, 1630),
]
REV_SEGS = [
    (100, 100, 2200, 100), (2200, 100, 2200, 1600), (2200, 1600, 100, 1600), (100, 1600, 100, 100),
    (507, 400, 517, 400), (512, 395, 512, 405), (587, 400, 597, 400), (592, 395, 592, 405),
    (507, 480, 517, 480), (512, 475, 512, 485), (587, 480, 597, 480), (592, 475, 592, 485),
    (300, 903, 600, 903),
    (150, 155, 1000, 155), (1100, 155, 2150, 155), (2155, 200, 2155, 900), (2155, 1000, 2155, 1630),
]
SPANS_A = [{"str": "GENERAL NOTES — FLOOR PLAN", "x0": 200, "y0": 1650, "x1": 460, "y1": 1666},
           {"str": "11/15/24", "x0": 2000, "y0": 1700, "x1": 2080, "y1": 1714}]
SPANS_B = [{"str": "GENERAL", "x0": 200, "y0": 1650, "x1": 280, "y1": 1666},
           {"str": "NOTES", "x0": 286, "y0": 1650, "x1": 342, "y1": 1666},
           {"str": "—", "x0": 348, "y0": 1650, "x1": 360, "y1": 1666},
           {"str": "FLOOR PLAN", "x0": 366, "y0": 1650, "x1": 460, "y1": 1666},
           {"str": "07/", "x0": 2000, "y0": 1700, "x1": 2024, "y1": 1714},
           {"str": "16/2025", "x0": 2024, "y0": 1700, "x1": 2090, "y1": 1714}]
A100_SHAPES = [
    _shape("b1", "bid.pdf", "count", [(500, 400)], {"count": 1}, cond="c-bol"),
    _shape("b2", "bid.pdf", "count", [(580, 400)], {"count": 1}, cond="c-bol"),
    _shape("b3", "bid.pdf", "count", [(500, 480)], {"count": 1}, cond="c-bol"),
    _shape("b4", "bid.pdf", "count", [(580, 480)], {"count": 1}, cond="c-bol"),
    _shape("lin-1", "bid.pdf", "linear", [(300, 900), (600, 900)], {"perimeter_lf": 25}, cond="c-curb"),
    _shape("slab-1", "bid.pdf", "floor_area", [(700, 600), (1600, 600), (1600, 1300), (700, 1300)], {"area_sf": 2500},
           cond="c-slab"),
]
CONDS = [{"id": "c-bol", "name": "Bollard"}, {"id": "c-curb", "name": "Curb"}, {"id": "c-slab", "name": "Slab"},
         {"id": "c1", "name": "CPT-1"}, {"id": "c2", "name": "CPT-2"}]


def _regions(base, rev, spans_a=(), spans_b=(), al=None):
    d = rc.diff_vector(list(base), list(rev), al)
    t = rc.diff_text(list(spans_a), list(spans_b), al)
    return rc.attach_text_changes(d["regions"], t["items"]), t


def test_a100_counts_runs_flagged_slab_in_dashed_box_not():
    regions, t = _regions(BASE_SEGS, REV_SEGS, SPANS_A, SPANS_B)
    led = rc.build_ledger(regions, A100_SHAPES, CONDS, "bid.pdf", "add2.pdf", rc.identity(), PX, PX)
    touched = {ln["key"] for e in led["entries"] for ln in e["lines"]}
    assert {"b1", "b2", "b3", "b4", "lin-1"} <= touched
    assert "slab-1" not in touched
    # the carry flags the same shapes
    carried = rc.carry_shapes(A100_SHAPES, "bid.pdf", "add2.pdf", regions, rc.identity(), PX, PX)
    flagged = {c["shape"]["id"] for c in carried["carried"] if c["hits"]}
    assert flagged == {"b1", "b2", "b3", "b4", "lin-1"}
    # text: re-chunked notes are no change, the retyped date is one
    assert t["unchanged_count"] == 1
    text = [e for e in led["entries"] if e["kind"] == "text"]
    assert len(text) == 1 and text[0]["text_changes"] == [{"type": "modified", "before": "11/15/24", "after": "07/16/2025"}]
    # nothing measured on the revised sheet yet: exposure, not a delta
    assert led["measured"] is False
    bol = [e for e in led["entries"] if any(l["condition_id"] == "c-bol" for l in e["lines"])]
    assert bol and all(e["status"] == "exposure" for e in bol)
    assert all(q["delta"] is None for e in bol for q in e["quantities"])
    assert sum(q["exposure"] for e in bol for q in e["quantities"] if q["unit"] == "EA") == 4
    assert "count" in bol[0]["reasons"]


def test_reconciliation_attributed_plus_unattributed():
    base = [(100, 100, 500, 100), (500, 100, 500, 500), (500, 500, 100, 500), (100, 500, 100, 100)]
    rev = [(100, 100, 550, 100), (550, 100, 550, 500), (550, 500, 100, 500), (100, 500, 100, 100)]
    regions, _ = _regions(base, rev)
    trail = lambda q: {"carried": {"from_sheet": "a.pdf", "to_sheet": "b.pdf", "before": {"qty": q, "unit": "SF"}}}
    shapes = [
        _shape("room-1", "b.pdf", "floor_area", [(100, 100), (550, 100), (550, 500), (100, 500)], {"area_sf": 112.59},
               origin=trail(100.25)),
        _shape("room-2", "b.pdf", "floor_area", [(1200, 800), (1500, 800), (1500, 1100), (1200, 1100)], {"area_sf": 195.38},
               origin=trail(200.50)),
    ]
    led = rc.build_ledger(regions, shapes, CONDS, "a.pdf", "b.pdf", rc.identity(), PX, PX)
    rec = led["reconciliation"][0]
    # one row per condition in its priced unit (plan 2.5, B31: the row used to be per unit only)
    assert rec == {"condition_id": "c1", "condition": "CPT-1", "unit": "SF", "before": 300.75, "after": 307.97,
                   "delta": 7.22, "attributed": 12.34, "unattributed": -5.12, "reconciles": True, "exposure": 0.0}
    un = next(e for e in led["entries"] if e["kind"] == "unattributed")
    assert [l["key"] for l in un["lines"]] == ["room-2"]
    wall = next(e for e in led["entries"] if e["kind"] == "linework" and e["lines"])
    assert wall["status"] == "changed" and wall["quantities"][0]["delta"] == 12.34


BENCH = [  # (changed segs, shapes, expected flagged) — OpenTakeoff #677's five-sheet key
    ([(600, 500, 900, 500)],
     [("s1-hit", "linear", [(600, 500), (900, 500)], {"perimeter_lf": 30}),
      ("s1-miss", "floor_area", [(1400, 1000), (1700, 1000), (1700, 1300), (1400, 1300)], {"area_sf": 900})], {"s1-hit"}),
    ([(400, 300, 410, 300), (800, 300, 810, 300)],
     [("c1", "count", [(405, 300)], {}), ("c2", "count", [(805, 300)], {}), ("c3", "count", [(1500, 1200)], {})],
     {"c1", "c2"}),
    # an elevation face: in 1.0 a surface_area shape is a wall RUN (length x height, tested as a band), so the PR's
    # elevation polygons are area shapes here
    ([(1000, 400, 1200, 400), (1200, 400, 1200, 600)],
     [("wall", "floor_area", [(950, 350), (1250, 350), (1250, 650), (950, 650)], {"area_sf": 450}),
      ("other", "floor_area", [(200, 200), (400, 200), (400, 400), (200, 400)], {"area_sf": 200})], {"wall"}),
    ([(200, 200, 1900, 200), (1900, 200, 1900, 1400)],
     [("corr", "floor_area", [(500, 500), (1200, 500), (1200, 1000), (500, 1000)], {"area_sf": 3200}),
      ("edge", "linear", [(1900, 300), (1900, 700)], {"perimeter_lf": 40})], {"edge"}),
    ([(700, 700, 850, 700)],
     [("room", "floor_area", [(650, 650), (900, 650), (900, 900), (650, 900)], {"area_sf": 625}),
      ("far", "floor_area", [(100, 100), (300, 100), (300, 300), (100, 300)], {"area_sf": 400})], {"room"}),
]


def test_benchmark_precision_recall_one():
    tp = fp = fn = 0
    for segs, specs, expected in BENCH:
        regions = rc.cluster([(s, "added") for s in segs], keep="segments")
        shapes = [_shape(i, "a.pdf", role, pts, comp) for i, role, pts, comp in specs]
        led = rc.build_ledger(regions, shapes, CONDS, "a.pdf", "b.pdf", rc.identity(), PX, PX)
        got = {l["key"] for e in led["entries"] for l in e["lines"]}
        tp += len(got & expected)
        fp += len(got - expected)
        fn += len(expected - got)
        assert all(r["reconciles"] for r in led["reconciliation"])
    assert (tp, fp, fn) == (6, 0, 0)     # precision = recall = 1.0


def test_carry_review_state_and_still_counted():
    """After a slip-sheet: a moved shape (same id), a flagged original still on the earlier sheet with its suggestion
    waiting (the original keeps counting: after = before, status review), and a dismissed one (still counted on the
    earlier sheet)."""
    base = [(100, 100, 500, 100), (500, 100, 500, 500)]
    rev = [(100, 100, 500, 100), (520, 100, 520, 500)]
    regions, _ = _regions(base, rev)
    shapes = [
        _shape("orig", "a.pdf", "floor_area", [(100, 100), (500, 100), (500, 500), (100, 500)], {"area_sf": 160}),
        _shape("sug", "b.pdf", "floor_area", [(100, 100), (500, 100), (500, 500), (100, 500)], {"area_sf": 160},
               origin={"reviewed": False, "replaces_shape_id": "orig",
                       "carried": {"from_sheet": "a.pdf", "from_shape": "orig", "before": {"qty": 160, "unit": "SF"}}}),
        _shape("moved", "b.pdf", "count", [(1500, 1500)], {"count": 1},
               origin={"carried": {"from_sheet": "a.pdf", "before": {"qty": 1, "unit": "EA"}}}),
    ]
    led = rc.build_ledger(regions, shapes, CONDS, "a.pdf", "b.pdf", rc.identity(), PX, PX)
    e = next(x for x in led["entries"] if x["lines"])
    assert e["status"] == "review" and e["lines"][0]["pending_id"] == "sug" and e["lines"][0]["delta"] == 0
    assert led["pending"] == 1
    assert all(r["reconciles"] and r["delta"] == 0 for r in led["reconciliation"])
    # keeping the suggestion retires the original: the kept shape names it, its new area is the delta
    shapes[1]["origin"]["reviewed"] = True
    shapes[1]["computed"] = {"area_sf": 168}
    led = rc.build_ledger(regions, shapes[1:], CONDS, "a.pdf", "b.pdf", rc.identity(), PX, PX)
    e = next(x for x in led["entries"] if x["lines"])
    assert e["status"] == "changed" and e["lines"][0]["key"] == "orig" and e["lines"][0]["delta"] == 8


def test_empty_and_unmeasured_inputs():
    led = rc.build_ledger([], [], [], "a.pdf", "b.pdf", rc.identity(), PX, PX)
    assert led["entries"] == [] and led["reconciliation"] == [] and led["measured"] is False
    # a shape with no quantity (no scale) is listed as unmeasured, never priced as 0 silently
    shapes = [_shape("x", "a.pdf", "floor_area", [(10, 10), (20, 10), (20, 20)], {})]
    led = rc.build_ledger([], shapes, [], "a.pdf", "b.pdf", rc.identity(), PX, PX)
    assert led["unmeasured"] == ["x"]
    assert rc.diff_text([], [])["items"] == [] and rc.coalesce_text_lines([{"str": "  "}, {"bad": 1}]) == []


def test_metric_and_deduct_and_wall_quantities():
    assert rc.shape_quantity({"measure_role": "deduct", "computed": {"area_sf": 12.5}}) == (-12.5, "SF")
    assert rc.shape_quantity({"measure_role": "surface_area", "computed": {"wall_sf": 90, "wall_sf_net": 80}}) == (80.0, "SF")
    assert rc.shape_quantity({"measure_role": "linear", "computed": {"length_lf": 3.5}}) == (3.5, "LF")
    assert rc.shape_quantity({"measure_role": "count", "computed": {"count": 3}}) == (3.0, "EA")
    assert rc.shape_quantity({"measure_role": "floor_area", "computed": {"area_sf": float("nan")}}) == (None, "")


def test_rotated_and_offset_text_and_alignment():
    """Text compared through the alignment (incoming offset by 40 px); vertical text joins on its own axis."""
    al = {"dx": -40.0, "dy": 0.0, "scale": 1.0, "rotation": 0.0}
    a = [{"str": "ROOM 101", "x0": 100, "y0": 100, "x1": 180, "y1": 116},
         {"str": "NORTH", "x0": 300, "y0": 100, "x1": 316, "y1": 150, "rot": 90}]
    b = [{"str": "ROOM", "x0": 140, "y0": 100, "x1": 180, "y1": 116}, {"str": "101", "x0": 185, "y0": 100, "x1": 220, "y1": 116},
         {"str": "NOR", "x0": 340, "y0": 100, "x1": 356, "y1": 130, "rot": 90},
         {"str": "TH", "x0": 340, "y0": 130, "x1": 356, "y1": 150, "rot": 90}]
    t = rc.diff_text(a, b, al)
    assert t["items"] == [] and t["unchanged_count"] == 2


def test_revision_cloud_encloses_shape():
    import math
    cx, cy, r = 1000.0, 800.0, 120.0
    pts = [(cx + r * math.cos(k * math.pi / 16), cy + r * math.sin(k * math.pi / 16)) for k in range(33)]
    cloud = [(pts[k][0], pts[k][1], pts[k + 1][0], pts[k + 1][1]) for k in range(32)]
    regions = rc.cluster([(s, "added") for s in cloud], keep="segments")
    assert regions[0].get("cloud") is True
    inside = _shape("in", "a.pdf", "floor_area", [(980, 780), (1020, 780), (1020, 820), (980, 820)], {"area_sf": 10})
    assert rc.regions_hit(inside, regions, W, H)


def test_rescaled_reissue_aligns():
    base = [(100, 100, 1100, 100), (1100, 100, 1100, 800), (1100, 800, 100, 800), (100, 800, 100, 100),
            (300, 300, 700, 300), (700, 300, 700, 600), (400, 450, 900, 450)] + [(150 + 40 * k, 700, 170 + 40 * k, 700) for k in range(20)]
    inc = [tuple(v * 0.5 for v in s) for s in base]
    al = rc.auto_align(base, inc, W, H)
    assert al["scale"] == 1.0
    got = rc.auto_align_rescaled(base, inc, al)
    assert abs(got["scale"] - 2.0) < 1e-6
    d = rc.diff_vector(base, inc, got)
    assert d["stats"]["removed_count"] == 0 and d["stats"]["added_count"] == 0


def test_shape_inside_a_changed_lines_box_is_not_on_it():
    """One changed L of dashes (one region, its box 2000 x 1480 px) round a slab that touches none of it: the region's
    box test flagged the slab, the ink test does not; a room the L crosses is still flagged."""
    dashes = [(x, 150, x + 20, 150) for x in range(150, 2150, 40)] + [(2150, y, 2150, y + 20) for y in range(150, 1630, 40)]
    regions = rc.cluster([(s, "added") for s in dashes], keep="segments")
    assert len(regions) == 1
    slab = _shape("slab", "a.pdf", "floor_area", [(700, 600), (1600, 600), (1600, 1300), (700, 1300)], {"area_sf": 1})
    from shapely.geometry import Polygon
    assert rc.shape_geometry(slab, W, H).intersects(Polygon(regions[0]["hull"]))     # what the box test saw
    assert rc.regions_hit(slab, regions, W, H) == []
    crossed = _shape("room", "a.pdf", "floor_area", [(2000, 600), (2300, 600), (2300, 900), (2000, 900)], {"area_sf": 1})
    assert [h["id"] for h in rc.regions_hit(crossed, regions, W, H)] == [regions[0]["id"]]


def test_pixel_noise_on_unchanged_text_is_dropped_and_split_blobs_merge():
    t = rc.diff_text(SPANS_A, SPANS_B)
    ink = lambda i, b: {"id": f"crg-r-{i}", "type": "modified", "bounds": b, "hull": rc.bbox_polygon(b), "segment_count": 9,
                        "ink": True, "cells": [tuple(b)]}
    regions = [ink(1, [190, 1640, 300, 1680]),                # on "GENERAL NOTES …": re-split, reads the same (a coarse blob)
               ink(2, [2000, 1700, 2030, 1714]), ink(3, [2050, 1700, 2090, 1714]),   # the retyped date, two blobs
               {**ink(4, [900, 900, 960, 960]), "ink": True}]   # shading with no text
    kept, dropped = rc.drop_text_noise(regions, t["unchanged_boxes"])
    assert dropped == 1 and [r["id"] for r in kept] == ["crg-r-2", "crg-r-3", "crg-r-4"]
    out = rc.attach_text_changes(kept, t["items"])
    date = [r for r in out if r.get("text_changes")]
    assert len(date) == 1 and date[0]["bounds"] == [2000, 1700, 2090, 1714] and len(date[0]["cells"]) == 2
    assert [r["id"] for r in out] == ["crg-r-2", "crg-r-4"]
