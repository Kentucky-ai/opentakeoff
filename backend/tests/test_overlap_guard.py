"""Double-count guard geometry: partial / full / no overlap, holes and deducts, scales and calibrations, counts within
tolerance, coincident runs, repeated sheets, families, determinism and speed."""
import random
import time

import pytest

import overlap_guard as og

ASPECT = 1.5          # a 36x24 sheet: x fractions are 1.5x longer than y fractions
FPU = 100.0           # 100 ft per page height (so 1 ft = 0.01 page heights)
SHEETS = {"A201": {"group": "A-201", "label": "A-201", "aspect": ASPECT, "ft_per_unit": FPU}}
CPT = {"id": "c-cpt", "finish_tag": "CPT-1", "flooring_type": "carpet_tile", "work_package_id": "flooring"}
CPT2 = {"id": "c-cpt2", "finish_tag": "CPT-2", "flooring_type": "carpet_tile", "work_package_id": "flooring"}
UNDER = {"id": "c-ul", "finish_tag": "UL-1", "flooring_type": "underlayment", "work_package_id": "flooring"}
SLAB = {"id": "c-slab", "finish_tag": "Slab on grade", "trade": "concrete", "measure_kind": "area"}
BASE = {"id": "c-rb", "finish_tag": "RB-1", "flooring_type": "base", "work_package_id": "flooring"}
BASE2 = {"id": "c-rb2", "finish_tag": "RB-2", "flooring_type": "base", "work_package_id": "flooring"}
TRANS = {"id": "c-tr", "finish_tag": "TR-1", "flooring_type": "transition", "work_package_id": "flooring"}
RECEPT = {"id": "c-dup", "finish_tag": "Duplex receptacle", "trade": "electrical", "measure_kind": "count", "assembly_id": "list:a3"}
RECEPT_TWIN = {"id": "c-dup2", "finish_tag": "Receptacle (Dana)", "trade": "electrical", "measure_kind": "count", "assembly_id": "list:a3"}
SWITCH = {"id": "c-sw", "finish_tag": "Switch", "trade": "electrical", "measure_kind": "count"}
CONDS = [CPT, CPT2, UNDER, SLAB, BASE, BASE2, TRANS, RECEPT, RECEPT_TWIN, SWITCH]


def ft(x_ft, y_ft):
    """A point given in feet from the sheet's top-left corner, as page fractions."""
    return [x_ft / FPU / ASPECT, y_ft / FPU]


def rect(sid, cond, x0, y0, x1, y1, sheet="A201", holes=None, sf=None, role="floor_area", **extra):
    verts = [ft(x0, y0), ft(x1, y0), ft(x1, y1), ft(x0, y1)]
    area = (x1 - x0) * (y1 - y0) - sum((h[2] - h[0]) * (h[3] - h[1]) for h in holes or [])
    shape = {"id": sid, "sheet_id": sheet, "condition_id": cond["id"], "measure_role": role, "verts_norm": verts,
             "computed": {"area_sf": round(sf if sf is not None else area, 2)}, **extra}
    if holes:
        shape["verts_norm_holes"] = [[ft(h[0], h[1]), ft(h[2], h[1]), ft(h[2], h[3]), ft(h[0], h[3])] for h in holes]
    return shape


def run(sid, cond, pts, sheet="A201", role="linear", lf=None, wall_sf=None):
    import math
    length = sum(math.dist(p, q) for p, q in zip(pts, pts[1:]))
    comp = {"perimeter_lf": round(lf if lf is not None else length, 3)}
    if wall_sf is not None:
        comp["area_sf"] = wall_sf
    return {"id": sid, "sheet_id": sheet, "condition_id": cond["id"], "measure_role": role,
            "verts_norm": [ft(*p) for p in pts], "computed": comp}


def mark(sid, cond, x, y, sheet="A201"):
    return {"id": sid, "sheet_id": sheet, "condition_id": cond["id"], "measure_role": "count",
            "verts_norm": [ft(x, y)], "computed": {"count": 1}}


def find(shapes, sheets=SHEETS, **kw):
    return og.find_overlaps(shapes, CONDS, sheets, **kw)


# ── areas ────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_partial_overlap_reports_the_shared_square_feet_and_who_is_newer():
    pairs = find([rect("dana", CPT, 0, 0, 40, 20), rect("priya", CPT, 25, 0, 60, 20)],
                 authors={"dana": {"user_id": "dana@x", "name": "Dana"}})
    assert len(pairs) == 1
    p = pairs[0]
    assert p["kind"] == "area" and p["unit"] == "SF" and p["reason"] == "same_condition" and p["where"] == "same_sheet"
    assert p["quantity"] == pytest.approx(300, rel=1e-3)          # 15 ft x 20 ft
    assert p["older"]["shape_id"] == "dana" and p["older"]["author_name"] == "Dana" and p["newer"]["shape_id"] == "priya"
    assert not p["scale_mismatch"]
    # the highlight is the overlap itself, in page fractions
    xs = [x for ring in p["region"]["polygons"] for x, _ in ring]
    assert min(xs) == pytest.approx(25 / FPU / ASPECT, abs=1e-6) and max(xs) == pytest.approx(40 / FPU / ASPECT, abs=1e-6)
    assert p["trim"]["priya"] and p["trim"]["dana"]


def test_full_overlap_is_the_whole_smaller_shape():
    pairs = find([rect("big", CPT, 0, 0, 50, 50), rect("inside", CPT, 10, 10, 20, 30)])
    assert len(pairs) == 1 and pairs[0]["quantity"] == pytest.approx(200, rel=1e-3)


def test_identical_trace_twice_is_a_full_double_count():
    pairs = find([rect("a", CPT, 0, 0, 30, 20), rect("b", CPT, 0, 0, 30, 20)])
    assert pairs[0]["quantity"] == pytest.approx(600, rel=1e-3)


def test_no_overlap_and_touching_rooms_report_nothing():
    assert find([rect("a", CPT, 0, 0, 20, 20), rect("b", CPT, 30, 0, 50, 20)]) == []
    assert find([rect("a", CPT, 0, 0, 20, 20), rect("b", CPT, 20, 0, 40, 20)]) == []


def test_a_strip_along_a_shared_wall_line_is_a_tracing_seam_not_a_double_count():
    # 0.4 ft wide by 20 ft: two rooms traced to the wall centre line from either side
    assert find([rect("a", CPT, 0, 0, 20.2, 20), rect("b", CPT, 19.8, 0, 40, 20)]) == []
    # a real overlap a few feet wide is reported
    assert len(find([rect("a", CPT, 0, 0, 23, 20), rect("b", CPT, 20, 0, 40, 20)])) == 1


def test_holes_are_not_counted_twice():
    # the newer shape sits entirely in the older one's hole: nothing is counted twice
    assert find([rect("ring", CPT, 0, 0, 40, 40, holes=[(10, 10, 30, 30)]), rect("core", CPT, 12, 12, 28, 28)]) == []
    # half in the hole, half on the floor: only the floor half
    pairs = find([rect("ring", CPT, 0, 0, 40, 40, holes=[(10, 10, 30, 30)]), rect("cross", CPT, 20, 15, 40, 25)])
    assert pairs[0]["quantity"] == pytest.approx(100, rel=1e-3)    # x 30..40, y 15..25


def test_a_free_deduct_of_the_condition_cuts_the_older_shape():
    deduct = rect("cut", CPT, 0, 0, 20, 20, role="deduct")
    assert find([rect("a", CPT, 0, 0, 40, 20), deduct, rect("b", CPT, 0, 0, 20, 20)]) == []


def test_different_calibrations_are_measured_in_each_shapes_own_scale_and_flagged():
    # the newer shape was measured with a scale that reads 21% more area for the same outline
    pairs = find([rect("a", CPT, 0, 0, 40, 20), rect("b", CPT, 20, 0, 60, 20, sf=800 * 1.21)])
    p = pairs[0]
    assert p["quantities"]["a"] == pytest.approx(400, rel=1e-3)
    assert p["quantities"]["b"] == pytest.approx(484, rel=1e-3)
    assert p["quantity"] == pytest.approx(484, rel=1e-3) and p["scale_mismatch"] is True


def test_a_different_sheet_scale_changes_the_feet_not_the_finding():
    half = {"A201": {**SHEETS["A201"], "ft_per_unit": FPU / 2}}
    shapes = [rect("a", CPT, 0, 0, 40, 20), rect("b", CPT, 25, 0, 60, 20)]
    for s in shapes:
        s["computed"] = {}   # nothing stored: the sheet's scale measures it
    assert find(shapes, half)[0]["quantity"] == pytest.approx(300 / 4, rel=1e-3)


def test_no_scale_and_no_quantity_still_finds_a_real_overlap():
    shapes = [rect("a", CPT, 0, 0, 40, 20), rect("b", CPT, 25, 0, 60, 20)]
    for s in shapes:
        s["computed"] = {}
    pairs = find(shapes, {"A201": {"group": "A-201", "aspect": ASPECT}})
    assert len(pairs) == 1 and pairs[0]["quantity"] == 0


def test_families_same_trade_finishes_overlap_but_layers_and_other_trades_do_not():
    assert find([rect("a", CPT, 0, 0, 40, 20), rect("b", CPT2, 20, 0, 60, 20)])[0]["reason"] == "same_trade"
    assert find([rect("a", CPT, 0, 0, 40, 20), rect("b", UNDER, 0, 0, 40, 20)]) == []
    assert find([rect("a", SLAB, 0, 0, 40, 20), rect("b", CPT, 0, 0, 40, 20)]) == []


def test_a_condition_built_only_of_prep_under_a_finish_is_a_layer():
    # decision c (flooring trade check 2026-11-21): FP-1, a placeholder finish line and one self-leveler row, was
    # flagged as a double count of the tile it sits under; its name and type say nothing, its build-up does
    prep = {"id": "c-fp", "finish_tag": "FP-1", "flooring_type": "unknown", "work_package_id": "flooring",
            "buildup": [{"role": "finish", "item": "FP-1"}, {"role": "self_leveler", "item": "Self-leveling underlayment 50 lb bag"},
                        {"role": "labor", "item": "Install"}]}
    primer = {**prep, "id": "c-pr", "finish_tag": "PR-1", "buildup": [{"role": "material", "item": "Floor primer, 1 gal"}]}
    tile = {**prep, "id": "c-t2", "finish_tag": "T-2", "buildup": [{"role": "finish", "item": "Porcelain tile 12x24"},
                                                                     {"role": "adhesive", "item": "Thinset"}]}
    conds = CONDS + [prep, primer, tile]

    def pair(cond):
        return og.find_overlaps([rect("a", CPT, 0, 0, 40, 20), rect("b", cond, 0, 0, 40, 20)], conds, SHEETS)
    assert pair(prep) == [] and pair(primer) == []
    # a real finish with its own adhesive is still a finish: two finishes on one floor are a double count
    assert pair(tile)[0]["reason"] == "same_trade"


def test_two_conditions_with_the_same_tag_are_the_same_item():
    twin = {**CPT, "id": "c-cpt-dana"}
    pairs = og.find_overlaps([rect("a", CPT, 0, 0, 40, 20), rect("b", twin, 20, 0, 60, 20)], [CPT, twin], SHEETS)
    assert pairs[0]["reason"] == "same_item"


def test_repeated_and_superseded_sheets_are_compared_in_the_shared_frame():
    sheets = {"A201": SHEETS["A201"], "A201r1": {**SHEETS["A201"], "label": "A-201", "superseded": False},
              "old": {**SHEETS["A201"], "superseded": True}}
    pairs = find([rect("a", CPT, 0, 0, 40, 20), rect("b", CPT, 0, 0, 40, 20, sheet="A201r1")], sheets)
    assert pairs[0]["where"] == "repeated_sheet" and pairs[0]["quantity"] == pytest.approx(800, rel=1e-3)
    pairs = find([rect("a", CPT, 0, 0, 40, 20, sheet="old"), rect("b", CPT, 0, 0, 40, 20)], sheets)
    assert pairs[0]["where"] == "superseded_revision"
    # a page of other proportions is a different drawing: not compared
    other = {**sheets, "A201r1": {**SHEETS["A201"], "aspect": 1.29}}
    assert find([rect("a", CPT, 0, 0, 40, 20), rect("b", CPT, 0, 0, 40, 20, sheet="A201r1")], other) == []
    # different sheet numbers never meet
    apart = {**sheets, "A202": {**SHEETS["A201"], "group": "A-202"}}
    assert find([rect("a", CPT, 0, 0, 40, 20), rect("b", CPT, 0, 0, 40, 20, sheet="A202")], apart) == []


# ── runs ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_coincident_runs_report_the_shared_length():
    pairs = find([run("a", BASE, [(0, 10), (40, 10)]), run("b", BASE, [(25, 10.2), (60, 10.2)])])
    assert len(pairs) == 1 and pairs[0]["unit"] == "LF" and pairs[0]["quantity"] == pytest.approx(15, rel=0.02)
    assert pairs[0]["region"]["lines"] and pairs[0]["trim"]["b"]


def test_crossing_parallel_apart_and_short_touching_runs_are_not_coincident():
    assert find([run("a", BASE, [(0, 10), (40, 10)]), run("b", BASE, [(20, 0), (20, 30)])]) == []
    assert find([run("a", BASE, [(0, 10), (40, 10)]), run("b", BASE, [(0, 11), (40, 11)])]) == []
    assert find([run("a", BASE, [(0, 10), (40, 10)]), run("b", BASE, [(39, 10), (70, 10)])]) == []



def test_base_on_both_faces_of_a_partition_is_not_a_double_count():
    # flooring trade check 2026-11-21: two offices either side of a 4 7/8" partition, each with its own base run
    assert find([run("a", BASE, [(0, 10), (40, 10)]), run("b", BASE, [(0, 10.47), (40, 10.47)])]) == []
    # the same run traced twice, a hair off, still is
    assert len(find([run("a", BASE, [(0, 10), (40, 10)]), run("b", BASE, [(0, 10.1), (40, 10.1)])])) == 1

def test_base_booked_to_general_on_both_faces_is_not_a_double_count():
    # demo 2026-11-21: derive_base's WB-1 under General along shared edges flagged 7 "possible double counts"
    wb = {"id": "wb", "finish_tag": "WB-1", "trade": "general", "measure_kind": "linear"}
    assert find([run("a", wb, [(0, 10), (40, 10)]), run("b", wb, [(0, 10.47), (40, 10.47)])]) == []
    # derive_base runs from two rooms, under any tag, are the two faces too
    gen = {"id": "g", "finish_tag": "BASE TYPE A", "trade": "general", "measure_kind": "linear", "run_type": "base"}
    assert find([run("a", gen, [(0, 10), (40, 10)]), run("b", gen, [(0, 10.47), (40, 10.47)])]) == []


def test_base_over_base_coincides_but_base_and_transition_do_not():
    assert find([run("a", BASE, [(0, 10), (40, 10)]), run("b", BASE2, [(0, 10), (40, 10)])])[0]["reason"] == "same_trade"
    assert find([run("a", BASE, [(0, 10), (40, 10)]), run("b", TRANS, [(0, 10), (40, 10)])]) == []


def test_wall_runs_report_wall_square_feet():
    pairs = find([run("a", CPT, [(0, 0), (20, 0)], role="surface_area", wall_sf=160),
                  run("b", CPT, [(10, 0), (30, 0)], role="surface_area", wall_sf=160)])
    assert pairs[0]["kind"] == "wall" and pairs[0]["unit"] == "SF" and pairs[0]["quantity"] == pytest.approx(80, rel=0.02)


# ── counts ───────────────────────────────────────────────────────────────────────────────────────────────────────
def test_counts_within_tolerance_are_the_same_device():
    assert find([mark("a", RECEPT, 10, 10), mark("b", RECEPT, 10.6, 10.3)])[0]["quantity"] == 1
    assert find([mark("a", RECEPT, 10, 10), mark("b", RECEPT, 12, 10)]) == []
    assert find([mark("a", RECEPT, 10, 10), mark("b", RECEPT_TWIN, 10.2, 10)])[0]["reason"] == "same_item"
    assert find([mark("a", RECEPT, 10, 10), mark("b", SWITCH, 10, 10)]) == []


def test_count_tolerance_follows_the_sheet_scale():
    coarse = {"A201": {**SHEETS["A201"], "ft_per_unit": FPU * 4}}    # same page offset is 4x the feet
    # 2.4 ft apart at this scale: not the same device (no sure double count), but one condition's two marks within a
    # tag's radius on the page are a possible one, a warning (TAG_RADIUS_PAGE, coordinator decision 2026-11-21)
    got = find([mark("a", RECEPT, 10, 10), mark("b", RECEPT, 10.6, 10)], coarse)
    assert [p for p in got if not p.get("possible")] == []
    assert [p["possible"] for p in got] == ["tag_radius"]
    assert find([mark("a", RECEPT, 10, 10), mark("b", RECEPT, 12, 10)], coarse) == []   # 8 ft, beyond a tag's radius


# ── the moment of drawing, reviews and money ─────────────────────────────────────────────────────────────────────
def test_only_returns_the_pairs_of_what_was_just_drawn_with_it_as_the_newer():
    older = [rect("x", CPT, 0, 0, 40, 20), rect("y", CPT, 30, 0, 70, 20)]      # an existing pair, not asked about
    mine = rect("mine", CPT, 0, 0, 10, 20)
    pairs = find([mine, *older], only=["mine"])
    assert [(p["older"]["shape_id"], p["newer"]["shape_id"]) for p in pairs] == [("x", "mine")]


def test_reviews_mark_intentional_until_the_overlap_grows():
    pairs = find([rect("a", CPT, 0, 0, 40, 20), rect("b", CPT, 25, 0, 60, 20)])
    key = pairs[0]["key"]
    assert key == og.pair_key("b", "a")
    marked = og.apply_reviews(pairs, {key: {"status": "intentional", "quantity": 300, "note": "Two layers"}})
    assert marked[0]["status"] == "intentional" and og.summarize(marked)["open"] == 0
    grown = find([rect("a", CPT, 0, 0, 40, 20), rect("b", CPT, 10, 0, 60, 20)])
    again = og.apply_reviews(grown, {key: {"status": "intentional", "quantity": 300}})
    assert again[0]["status"] == "open" and again[0]["reopened"]


def test_money_at_risk_uses_real_prices_only():
    shapes = [rect("a", CPT, 0, 0, 40, 20), rect("b", CPT, 25, 0, 60, 20)]
    lines = [{"finish_tag": "CPT-1", "extended": 3000.0}, {"finish_tag": "CPT-1", "extended": 99, "matched_by": "stub"},
             {"finish_tag": "CPT-1", "extended": None}]
    rates = og.condition_rates(lines, shapes, CONDS)
    assert rates["c-cpt"] == pytest.approx(3000 / 1500)
    summary = og.summarize(og.apply_reviews(find(shapes), {}), rates)
    assert summary["open"] == 1 and summary["by_unit"] == {"SF": 300.0} and summary["usd_at_risk"] == pytest.approx(600)


def test_rates_follow_unit_prices_not_how_much_is_drawn():
    lines = [{"finish_tag": "CPT-1", "unit": "sf", "unit_price": 3.25, "extended": 1595.0},
             {"finish_tag": "CPT-1", "unit": "sy", "unit_price": 6.5, "extended": 354.0},
             {"finish_tag": "CPT-1", "unit": "gal", "unit_price": 30, "extended": 150.0},       # spread over the SF
             {"finish_tag": "RB-1", "unit": "lf", "unit_price": 1.5, "extended": 104.0},
             {"finish_tag": "RB-1", "unit": "sf", "unit_price": 9.0, "extended": 9.0}]           # not a run's unit
    base = run("rb", BASE, [(0, 0), (10, 0)])
    base["condition_id"] = "c-rb"
    one = og.condition_rates(lines, [rect("a", CPT, 0, 0, 30, 10), base], CONDS)
    more = og.condition_rates(lines, [rect("a", CPT, 0, 0, 30, 10), rect("b", CPT, 0, 20, 30, 30), base], CONDS)
    assert one["c-cpt"] == pytest.approx(3.25 + 6.5 / 9 + 150 / 300)
    assert more["c-cpt"] == pytest.approx(3.25 + 6.5 / 9 + 150 / 600)    # only the lump share moves with the drawing
    assert one["c-rb"] == pytest.approx(1.5) and "c-cpt2" not in one



def test_a_lump_line_is_spread_over_every_identical_unit():
    # flooring trade check 2026-11-21: a ×2 underlayment (two identical wet rooms, one traced) priced 19 bags for both
    # rooms; spread over ONE room's area, its cost at risk on a double count read twice the real figure
    under = {**UNDER, "multiplier": 2}
    lines = [{"finish_tag": "UL-1", "unit": "sf", "unit_price": 0.65, "extended": 262.5},
             {"finish_tag": "UL-1", "unit": "bag", "unit_price": 38, "extended": 722.0}]
    rates = og.condition_rates(lines, [rect("u", under, 0, 0, 20, 10)], [under])
    assert rates["c-ul"] == pytest.approx(0.65 + 722.0 / 400)

def test_bad_geometry_never_raises():
    bad = [{"id": "z1", "sheet_id": "A201", "condition_id": "c-cpt", "measure_role": "floor_area", "verts_norm": [[0, 0], ["x", 1]]},
           {"id": "z2", "sheet_id": "A201", "condition_id": "c-cpt", "measure_role": "floor_area",
            "verts_norm": [ft(0, 0), ft(20, 20), ft(20, 0), ft(0, 20)], "computed": {"area_sf": 200}},   # bow tie
           {"id": "z3", "sheet_id": "A201", "condition_id": "missing", "measure_role": "floor_area", "verts_norm": []},
           {"id": "z4", "sheet_id": "A201", "condition_id": "c-cpt", "measure_role": "linear", "verts_norm": [ft(1, 1)]},
           rect("z5", CPT, 0, 0, 20, 20)]
    pairs = find(bad)
    assert all(p["kind"] == "area" for p in pairs)


def _big_project(n, seed=7):
    rnd = random.Random(seed)
    shapes = []
    for i in range(n):
        x, y = rnd.uniform(0, 140), rnd.uniform(0, 95)
        kind = i % 3
        if kind == 0:
            shapes.append(rect(f"s{i}", rnd.choice([CPT, CPT2, SLAB]), x, y, x + rnd.uniform(5, 20), y + rnd.uniform(5, 20)))
        elif kind == 1:
            shapes.append(run(f"s{i}", rnd.choice([BASE, TRANS]), [(x, y), (x + rnd.uniform(5, 30), y)]))
        else:
            shapes.append(mark(f"s{i}", rnd.choice([RECEPT, SWITCH]), x, y))
    return shapes


def test_deterministic_regardless_of_dict_order():
    shapes = _big_project(300)
    first = find(shapes)
    assert first and find([dict(reversed(list(s.items()))) for s in shapes]) == first


def _real_project(sheets=25, per_sheet=200, dup_every=50):
    """A plan set as people trace it: rooms tiling each floor plan, base runs along their walls, devices on a grid,
    and every fiftieth measurement traced a second time by a teammate."""
    shapes, info = [], {}
    for k in range(sheets):
        sid = f"S{k}"
        info[sid] = {"group": f"A-{100 + k}", "label": f"A-{100 + k}", "aspect": ASPECT, "ft_per_unit": FPU}
        for i in range(per_sheet):
            row, col = divmod(i, 20)
            x, y = col * 7, row * 9
            kind = i % 3
            if kind == 0:
                s = rect(f"{sid}-{i}", CPT if col % 2 else CPT2, x, y, x + 7, y + 9, sheet=sid)
            elif kind == 1:
                s = run(f"{sid}-{i}", BASE, [(x, y), (x + 7, y)], sheet=sid)
            else:
                s = mark(f"{sid}-{i}", RECEPT, x + 3.5, y + 4.5, sheet=sid)
            shapes.append(s)
            if i % dup_every == 0:
                shapes.append({**s, "id": s["id"] + "-again"})
    return shapes, info


# Speed, robust to a loaded machine: each check times the guard against a baseline measured in the same process, run
# interleaved with it (guard, baseline, guard, baseline, ...), and asserts the median ratio. The baseline is the least
# any overlap check must do on the same shapes: build each one's geometry with shapely directly (never through the
# guard's helpers, so a slower guard cannot slow its own yardstick) and one spatial index over all of them. Load from
# other pytest workers slows both alike; a slower guard moves the ratio. Idle on a 4-vCPU box the ratios are about
# 4.2 (whole project), 2.5 (one new shape) and 31 (the pathological sheet); the limits below sit about 4-5x above
# them and fail a guard made 10x slower (sweeps 2026-11-20: the wall-clock budgets starved under -n 4/8).
def _baseline(shapes):
    from shapely.geometry import LineString, MultiPoint, Polygon
    from shapely.strtree import STRtree
    geoms = []
    for shape in shapes:
        pts = [(float(x), float(y)) for x, y in shape.get("verts_norm") or []]
        role = shape.get("measure_role")
        if role == "count":
            geoms.append(MultiPoint(pts))
        elif role in ("linear", "surface_area"):
            geoms.append(LineString(pts))
        elif len(pts) >= 3:
            geoms.append(Polygon(pts).buffer(0))
    STRtree([g.envelope for g in geoms])


def _median_ratio(guard, baseline, runs=3):
    """median over `runs` interleaved pairs of guard time / baseline time; the guard's last answer comes back too."""
    ratios, answer = [], None
    for _ in range(runs):
        started = time.perf_counter()
        answer = guard()
        g = time.perf_counter() - started
        started = time.perf_counter()
        baseline()
        b = time.perf_counter() - started
        ratios.append(g / max(b, 1e-6))
    return sorted(ratios)[len(ratios) // 2], answer


def test_thousands_of_shapes_stay_fast():
    shapes, info = _real_project()
    assert len(shapes) > 5000
    whole, pairs = _median_ratio(lambda: find(shapes, info), lambda: _baseline(shapes))
    assert len(pairs) == 25 * 4 and all(p["older"]["shape_id"] + "-again" == p["newer"]["shape_id"] for p in pairs)
    only = [next(s["id"] for s in reversed(shapes) if s["id"].endswith("-again"))]
    one, mine = _median_ratio(lambda: find(shapes, info, only=only), lambda: _baseline(shapes))
    assert len(mine) == 1
    assert whole < 20, whole        # the project list, every sheet (~4.2x the baseline idle)
    assert one < 12, one            # the warning at the moment of drawing (~2.5x idle)


def test_a_pathologically_dense_sheet_still_finishes():
    shapes = _big_project(2000)
    dense, pairs = _median_ratio(lambda: find(shapes), lambda: _baseline(shapes))
    assert pairs
    assert dense < 150, dense       # ~31x the baseline idle: every family overlaps everything on one sheet


def test_a_metric_project_reports_square_metres_with_metric_tolerances():
    # the same drawing read in metres: the 1 ft count tolerance becomes 0.3 m
    p = og.find_overlaps([rect("a", CPT, 0, 0, 40, 20), rect("b", CPT, 25, 0, 60, 20)], CONDS, SHEETS, metric=True)
    assert p[0]["unit"] == "m²"
    near = og.find_overlaps([mark("a", RECEPT, 10, 10), mark("b", RECEPT, 10.6, 10)], CONDS, SHEETS, metric=True)
    assert [p for p in near if not p.get("possible")] == []          # beyond 0.3 m: no sure double count
    sure = og.find_overlaps([mark("a", RECEPT, 10, 10), mark("b", RECEPT, 10.2, 10)], CONDS, SHEETS, metric=True)
    assert sure and not sure[0].get("possible")


def test_concrete_placements_under_a_slab_are_not_double_counts():
    """Concrete trade check 2026-11-21: a 4" slab, the 12" continuous footing under its edge and the F1 pads under it,
    all priced with the one ready-mix item, plus the slab's trowel finish, read as 11 double counts and held the client
    copy. A volume condition is a placement at its own depth, not a surface finish: another volume condition or an area
    condition under or over it is other work. The same volume condition drawn twice still is one."""
    slab = {"id": "c-sog", "finish_tag": "SOG-4", "trade": "concrete", "measure_kind": "volume", "params": {"depth_ft": 1 / 3}, "assembly_id": "list:mix"}
    footing = {"id": "c-ftg", "finish_tag": "FTG-24", "trade": "concrete", "measure_kind": "volume", "params": {"depth_ft": 1}, "assembly_id": "list:mix"}
    finish = {"id": "c-fin", "finish_tag": "Slab finish", "trade": "concrete", "measure_kind": "area"}
    conds = [slab, footing, finish]
    shapes = [rect("s", slab, 0, 0, 60, 40), rect("f", footing, -1, -1, 61, 41, holes=[(1, 1, 59, 39)]), rect("t", finish, 0, 0, 60, 40)]
    assert og.find_overlaps(shapes, conds, SHEETS) == []
    twice = og.find_overlaps([rect("s", slab, 0, 0, 60, 40), rect("s2", slab, 30, 0, 90, 40)], conds, SHEETS)
    assert [p["reason"] for p in twice] == ["same_condition"]
    # two area finishes of one trade still overlap (the rule is about placements, not concrete)
    finish2 = {**finish, "id": "c-fin2", "finish_tag": "Slab finish B"}
    assert og.find_overlaps([rect("t", finish, 0, 0, 60, 40), rect("u", finish2, 0, 0, 60, 40)], [finish, finish2], SHEETS)[0]["reason"] == "same_trade"



def test_a_slabs_trowel_finish_and_curing_compound_are_treatments_not_two_finishes():
    """Concrete trade check (real set) 2026-11-21: trowel finish and curing compound over the same slab read as 13 double
    counts and held the client copy. They treat the one slab; two real finishes of one trade still overlap."""
    trowel = {"id": "c-tr", "finish_tag": "GRC-040", "trade": "concrete", "measure_kind": "area", "assembly_name": "GRC-040 Slab finish - steel trowel"}
    cure = {"id": "c-cu", "finish_tag": "GRC-041", "trade": "concrete", "measure_kind": "area", "assembly_name": "GRC-041 Curing compound"}
    topping = {"id": "c-tp", "finish_tag": "TOP-1", "trade": "concrete", "measure_kind": "area", "assembly_name": "Bonded topping"}
    conds = [trowel, cure, topping]
    assert og.find_overlaps([rect("a", trowel, 0, 0, 40, 20), rect("b", cure, 0, 0, 40, 20)], conds, SHEETS) == []
    assert og.find_overlaps([rect("a", topping, 0, 0, 40, 20), rect("b", {**topping, "id": "c-tp2", "finish_tag": "TOP-2"}, 0, 0, 40, 20)],
                            [topping, {**topping, "id": "c-tp2", "finish_tag": "TOP-2"}], SHEETS)[0]["reason"] == "same_trade"
def test_a_layered_roof_assembly_is_not_a_double_count():
    """Roofing trade check 2026-11-21: a reroof measured layer by layer over one roof field was held with 6 "double
    counts" (~$157k). Names written the way price lists write them ("Polyiso rigid insulation, 4 in") are layers, and
    the tear-off / disposal of the old roof is demolition, not a second finish. Two finishes still overlap."""
    roof = lambda cid, tag, name: {"id": cid, "finish_tag": tag, "trade": "roofing", "assembly_name": f"{tag} {name}"}
    panel = roof("c-200", "MR-200", '1-1/2" standing seam metal panel, 24 ga')
    others = [roof("c-210", "MR-210", "Polyiso rigid insulation, 4 in"), roof("c-220", "MR-220", "HD polyiso cover board, 1/2 in"),
              roof("c-100", "MR-100", "Tear-off asphalt shingle roof incl. underlayment"), roof("c-110", "MR-110", "Disposal of tear-off debris")]
    conds = [panel, *others]
    shapes = [rect(f"s{i}", c, 0, 0, 40, 20) for i, c in enumerate(conds)]
    assert og.find_overlaps(shapes, conds, SHEETS) == []
    shingles = roof("c-300", "MR-300", "Architectural shingles")
    assert og.find_overlaps([rect("a", panel, 0, 0, 40, 20), rect("b", shingles, 0, 0, 40, 20)], [panel, shingles], SHEETS)
    near = og.find_overlaps([mark("a", RECEPT, 10, 10), mark("b", RECEPT, 10.6, 10)], CONDS, SHEETS, metric=True)
    assert [p for p in near if not p.get("possible")] == []          # beyond 0.3 m: no sure double count
    sure = og.find_overlaps([mark("a", RECEPT, 10, 10), mark("b", RECEPT, 10.2, 10)], CONDS, SHEETS, metric=True)
    assert sure and not sure[0].get("possible")


def test_two_marks_of_one_condition_a_tags_width_apart_or_at_one_tag_are_a_possible_double_count():
    """Doors trade check 2026-11-21: the Assistant's door-102 mark sat 2.5 ft (16 pt at 3/32") from the estimator's own
    HM-1 mark and nothing was flagged. Coordinator decision: two marks of the same condition within a tag's radius, or at
    the same schedule tag, are a possible double count (a warning); marks of different conditions keep the 1 ft rule."""
    DOOR = {"id": "c-hm", "finish_tag": "HM-1", "trade": "doors_windows", "measure_kind": "count"}
    HW = {"id": "c-hw", "finish_tag": "HW-05", "trade": "doors_windows", "measure_kind": "count"}
    conds = [*CONDS, DOOR, HW]
    # this fixture: 1 ft = 0.01 page heights, a tag's radius 0.012: 1.1 ft apart is past a device, within a tag
    near = og.find_overlaps([mark("m", DOOR, 10, 10), mark("ai", DOOR, 11.1, 10)], conds, SHEETS)
    assert len(near) == 1 and near[0]["possible"] == "tag_radius" and near[0]["reason"] == "same_condition"
    assert og.find_overlaps([mark("m", DOOR, 10, 10), mark("hw", HW, 11.1, 10)], conds, SHEETS) == []   # another condition
    assert og.find_overlaps([mark("m", DOOR, 10, 10), mark("far", DOOR, 13, 10)], conds, SHEETS) == []  # 3 ft: another door
    at = lambda sid, x, label: {**mark(sid, DOOR, x, 10), "label": label}                                 # noqa: E731
    tag = og.find_overlaps([at("a", 10, "102"), at("b", 40, "102"), at("c", 70, "103")], conds, SHEETS)
    assert [(p["possible"], p["tag"]) for p in tag] == [("same_tag", "102")]                            # 30 ft apart, one tag
    # a word every mark of a model carries is no schedule tag (Michael 2026-12-01: the door detector labels its marks
    # "check", and accepting 46 of them showed 1,033 possible double counts)
    model = og.find_overlaps([at(f"d{i}", 10 + 5 * i, "check") for i in range(8)], conds, SHEETS)
    assert model == []
    sure = og.find_overlaps([mark("a", DOOR, 10, 10), mark("b", DOOR, 10.3, 10)], conds, SHEETS)
    assert sure and "possible" not in sure[0]                                                           # within a foot: sure
    # only the sure pairs hold the bid: summarize names them apart
    both = og.apply_reviews(near + sure, {})
    assert og.summarize(both)["open"] == 2 and og.summarize(both)["sure"] == 1


def test_two_marks_of_one_condition_are_a_possible_double_count_only_within_one_symbol():
    """Live test 59: "Possible double counts" flagged count markers sitting on two different openings. The reach was a
    fixed page fraction (0.012 page heights: 31 pt on a 36x48 sheet). With the page size known it is the marker's own
    symbol on paper: the condition's count ring (count_diameter_pt), else a door tag's width (TAG_SYMBOL_PT)."""
    DOOR = {"id": "c-hm", "finish_tag": "HM-1", "trade": "doors_windows", "measure_kind": "count"}
    RINGED = {"id": "c-ring", "finish_tag": "HM-2", "trade": "doors_windows", "measure_kind": "count", "count_diameter_pt": 40}
    conds = [*CONDS, DOOR, RINGED]
    h = 2592.0                                                  # a 36x48 sheet, 2592 pt high; this fixture: 1 pt = FPU/h ft
    sheets = {"A201": {**SHEETS["A201"], "ft_per_unit": FPU * 4, "height_pt": h}}   # 1/16": a page height is 400 ft
    pt = lambda n: n * FPU / h                                  # noqa: E731 - n points on paper, as mark() offsets
    # two openings 25 pt apart (inside the old 31 pt page fraction): two symbols, no double count
    assert og.find_overlaps([mark("a", DOOR, 10, 10), mark("b", DOOR, 10 + pt(25), 10)], conds, sheets) == []
    unknown = {"A201": {**SHEETS["A201"], "ft_per_unit": FPU * 4}}
    assert og.find_overlaps([mark("a", DOOR, 10, 10), mark("b", DOOR, 10 + pt(25), 10)], conds, unknown)  # page size unknown: as before
    # one symbol marked twice, 12 pt apart (past a foot, within a tag): still a possible double count
    near = og.find_overlaps([mark("a", DOOR, 10, 10), mark("b", DOOR, 10 + pt(12), 10)], conds, sheets)
    assert [p["possible"] for p in near] == ["tag_radius"]
    # a condition with a 40 pt ring: 30 pt apart is within its symbol, 50 pt is the next one
    ringed = og.find_overlaps([mark("a", RINGED, 10, 10), mark("b", RINGED, 10 + pt(30), 10)], conds, sheets)
    assert [p["possible"] for p in ringed] == ["tag_radius"]
    assert og.find_overlaps([mark("a", RINGED, 10, 10), mark("b", RINGED, 10 + pt(50), 10)], conds, sheets) == []
    # within a foot is a sure double count, whatever the symbol
    sure = og.find_overlaps([mark("a", DOOR, 10, 10), mark("b", DOOR, 10.2, 10)], conds, sheets)   # 0.8 ft
    assert sure and "possible" not in sure[0]


def test_siding_openings_drawn_inside_the_wall_face_are_not_a_double_count():
    """Siding trade check (Pass 2): the siding suite's own workflow traces each window and door under SD-OPEN inside the
    SD-WALL face, and the guard read five "sure" double counts on one elevation. An openings condition is the hole in the
    face. Two SD-WALL traces of one face, or two openings conditions over one opening, are still a pair."""
    wall = {"id": "c-w", "finish_tag": "SD-WALL", "trade": "siding", "measure_kind": "area"}
    wall2 = {"id": "c-w2", "finish_tag": "SD-WALL-2", "trade": "siding", "measure_kind": "area"}
    opn = {"id": "c-o", "finish_tag": "SD-OPEN", "trade": "siding", "measure_kind": "area"}
    opn2 = {"id": "c-o2", "finish_tag": "Window openings", "trade": "siding", "measure_kind": "area"}
    conds = [wall, wall2, opn, opn2]
    face = rect("w", wall, 0, 0, 40, 11)
    window = rect("o1", opn, 5, 3, 9, 8)
    assert og.find_overlaps([face, window], conds, SHEETS) == []
    assert og.find_overlaps([face, rect("w2", wall2, 0, 0, 40, 11)], conds, SHEETS)          # the face traced twice
    assert og.find_overlaps([window, rect("o2", opn2, 5, 3, 9, 8)], conds, SHEETS)           # one opening traced twice


def test_a_type_mark_every_mark_repeats_is_not_a_double_count_at_any_distance():
    """Triage 2026-12-02, an EOC plan A101: the doors & windows takeoff labels each window with its type (W1) under
    WN-W1; the three W1 windows 12 ft apart came back as two possible double counts. A label naming the condition's own
    type is not one opening's mark; a door number still is."""
    WIN = {"id": "c-w1", "finish_tag": "WN-W1", "trade": "doors_windows", "measure_kind": "count"}
    DOOR = {"id": "c-df", "finish_tag": "DR-F 3-0x7-0", "trade": "doors_windows", "measure_kind": "count"}
    conds = [*CONDS, WIN, DOOR]
    at = lambda sid, cond, x, label: {**mark(sid, cond, x, 10), "label": label}                           # noqa: E731
    assert og.find_overlaps([at("a", WIN, 10, "W1"), at("b", WIN, 22, "W1"), at("c", WIN, 40, "W1")], conds, SHEETS) == []
    doors = og.find_overlaps([at("d", DOOR, 10, "102"), at("e", DOOR, 40, "102")], conds, SHEETS)
    assert [(p["possible"], p["tag"]) for p in doors] == [("same_tag", "102")]
    # two W1 marks on one spot are still caught by distance
    assert og.find_overlaps([at("f", WIN, 10, "W1"), at("g", WIN, 10.2, "W1")], conds, SHEETS)
    assert og._is_type_mark("W1", WIN) and og._is_type_mark("E-100", {"finish_tag": "E-100"})
    assert not og._is_type_mark("102", DOOR) and not og._is_type_mark("100A", {"finish_tag": "DR-FG 2 6-0x7-0"})
