"""The double-count guard is trade-neutral: the same rules for roofing, electrical, HVAC, plumbing, flooring, drywall
and ceilings (owner: "Roofing electric HVAC plumbing flooring"). Trades resolve through the trade catalog."""
import pytest

import overlap_guard as og
from test_overlap_guard import CONDS, CPT, RECEPT, SHEETS, UNDER, mark, rect, run

TPO = {"id": "c-tpo", "finish_tag": "Roof membrane", "trade": "roofing", "measure_kind": "area", "assembly_id": "list:tpo"}
TPO_B = {"id": "c-tpo-b", "finish_tag": "TPO field (Sam)", "trade": "roof", "measure_kind": "area"}      # an alias
ROOF_INS = {"id": "c-ins", "finish_tag": "Polyiso roof insulation", "trade": "roofing", "measure_kind": "area"}
COPING = {"id": "c-cop", "finish_tag": "Roof edge", "trade": "roofing", "measure_kind": "linear"}
DRAIN = {"id": "c-drn", "finish_tag": "Roof drain", "trade": "roofing", "measure_kind": "count"}
EMT = {"id": "c-emt", "finish_tag": '3/4" EMT conduit', "trade": "electrical", "measure_kind": "linear"}
EMT1 = {"id": "c-emt1", "finish_tag": '1" EMT conduit', "trade": "electrical", "measure_kind": "linear"}
DUCT = {"id": "c-duct", "finish_tag": "12x10 supply duct", "trade": "mechanical", "measure_kind": "linear"}
DIFF = {"id": "c-diff", "finish_tag": "SD-1 supply diffuser", "trade": "hvac", "measure_kind": "count"}
GRILLE = {"id": "c-rg", "finish_tag": "RG-1 return grille", "trade": "mechanical", "measure_kind": "count"}
WC = {"id": "c-wc", "finish_tag": "P-1 water closet", "trade": "plumbing", "measure_kind": "count"}
CW = {"id": "c-cw", "finish_tag": '1" CW pipe', "trade": "plumbing", "measure_kind": "linear"}
GWB = {"id": "c-gwb", "finish_tag": "Type X GWB wall", "trade": "drywall", "measure_kind": "area"}
ACT = {"id": "c-act", "finish_tag": "ACT-1", "trade": "acoustical ceiling", "measure_kind": "area"}
GWB_CLG = {"id": "c-gclg", "finish_tag": "GWB ceiling", "trade": "ceilings", "measure_kind": "area"}       # an alias
SLAB = {"id": "c-slab2", "finish_tag": "4in slab", "trade": "concrete", "measure_kind": "area"}
BASE_CRS = {"id": "c-agg", "finish_tag": "Aggregate base course", "trade": "concrete", "measure_kind": "area"}
ALL = [*CONDS, TPO, TPO_B, ROOF_INS, COPING, DRAIN, EMT, EMT1, DUCT, DIFF, GRILLE, WC, CW, GWB, ACT, GWB_CLG, SLAB, BASE_CRS]


def every(shapes, sheets=SHEETS):
    return og.find_overlaps(shapes, ALL, sheets)


def test_roofing_membrane_over_membrane_but_never_over_its_insulation():
    p = every([rect("a", TPO, 0, 0, 60, 40), rect("b", TPO_B, 40, 0, 100, 40)])
    assert p[0]["reason"] == "same_trade" and p[0]["newer"]["trade"] == "Roofing" and p[0]["quantity"] == pytest.approx(800, rel=1e-3)
    assert every([rect("a", TPO, 0, 0, 60, 40), rect("b", ROOF_INS, 0, 0, 60, 40)]) == []
    reissued = {**SHEETS, "R2": {**SHEETS["A201"]}}          # the roof plan reissued on another page, same number
    assert every([rect("a", TPO, 0, 0, 60, 40), rect("b", TPO, 0, 0, 60, 40, sheet="R2")], reissued)[0]["where"] == "repeated_sheet"


def test_roofing_edge_runs_and_drain_counts():
    edge = every([run("a", COPING, [(0, 0), (80, 0)]), run("b", COPING, [(50, 0.2), (120, 0.2)])])
    assert edge[0]["unit"] == "LF" and edge[0]["quantity"] == pytest.approx(30, rel=0.03)
    assert every([mark("a", DRAIN, 30, 20), mark("b", DRAIN, 30.4, 20.3)])[0]["unit"] == "EA"


def test_electrical_device_counts_and_conduit_runs():
    assert every([mark("a", RECEPT, 10, 10), mark("b", RECEPT, 10.5, 10)])[0]["reason"] == "same_condition"
    conduit = every([run("a", EMT, [(0, 5), (60, 5)]), run("b", EMT, [(20, 5.1), (60, 5.1)])])
    assert conduit[0]["quantity"] == pytest.approx(40, rel=0.03) and conduit[0]["newer"]["trade"] == "Electrical"
    # two different conduits along one route are two items, not a double count
    assert every([run("a", EMT, [(0, 5), (60, 5)]), run("b", EMT1, [(0, 5), (60, 5)])]) == []


def test_hvac_duct_runs_and_air_device_counts():
    assert every([run("a", DUCT, [(0, 30), (40, 30)]), run("b", DUCT, [(0, 30.3), (40, 30.3)])])[0]["unit"] == "LF"
    p = every([mark("a", DIFF, 20, 20), mark("b", DIFF, 20.3, 19.8)])
    assert p[0]["newer"]["trade"] == "Mechanical / HVAC"     # "hvac" is the catalog's Mechanical
    assert every([mark("a", DIFF, 20, 20), mark("b", GRILLE, 20, 20)]) == []


def test_plumbing_fixture_counts_and_pipe_runs():
    assert every([mark("a", WC, 5, 5), mark("b", WC, 5.2, 5.1)])[0]["quantity"] == 1
    pipe = every([run("a", CW, [(0, 0), (0, 50)]), run("b", CW, [(0.2, 10), (0.2, 50)])])
    assert pipe[0]["quantity"] == pytest.approx(40, rel=0.03) and pipe[0]["newer"]["trade"] == "Plumbing"


def test_drywall_wall_runs_ceilings_and_concrete():
    walls = every([run("a", GWB, [(0, 0), (30, 0)], role="surface_area", wall_sf=270),
                   run("b", GWB, [(10, 0), (30, 0)], role="surface_area", wall_sf=180)])
    assert walls[0]["kind"] == "wall" and walls[0]["quantity"] == pytest.approx(180, rel=0.03)
    # ACT and a GWB ceiling over one room: two ceiling systems of one trade
    assert every([rect("a", ACT, 0, 0, 20, 20), rect("b", GWB_CLG, 0, 0, 20, 20)])[0]["reason"] == "same_trade"
    # a slab over its aggregate base is a layer; a slab under a floor finish is two trades
    assert every([rect("a", SLAB, 0, 0, 20, 20), rect("b", BASE_CRS, 0, 0, 20, 20)]) == []
    assert every([rect("a", SLAB, 0, 0, 20, 20), rect("b", CPT, 0, 0, 20, 20)]) == []


def test_trade_names_resolve_through_the_catalog():
    assert og.trade_of({"trade": "roof"}) == og.trade_of({"trade": "Roofing"}) == "roofing"
    assert og.trade_of({"trade": "hvac"}) == "mechanical" and og.trade_of({"work_package_id": "flooring"}) == "flooring"
    assert og.trade_of({"work_package_id": "pkg-ba3c"}) == "custom:pkg-ba3c" and og.trade_of({}) == "flooring"
    assert og.is_layer(ROOF_INS) and og.is_layer(UNDER) and not og.is_layer(TPO) and not og.is_layer(CPT)


def test_removing_the_existing_ceiling_is_not_a_double_count_of_the_new_one():
    # drywall trade check 2026-11-21: the demo of each room's old ceiling was flagged against its new ceiling
    import overlap_guard as og
    new = {"id": "a", "finish_tag": "GWB-C", "trade": "drywall", "assembly_name": "Fictional suspended GWB ceiling"}
    demo = {"id": "b", "finish_tag": "DEMO-C", "trade": "drywall", "assembly_name": "Fictional remove existing ceiling"}
    demo2 = {"id": "c", "finish_tag": "CLG-REMOVAL", "trade": "drywall"}
    assert og.family_reason(new, demo, "area") is None
    assert og.family_reason(demo, new, "area") is None
    assert og.family_reason(demo, demo2, "area") == "same_trade"      # two removals of the same ceiling still are
    assert og.family_reason(new, {**new, "id": "d", "finish_tag": "ACT-1", "assembly_id": ""}, "area") == "same_trade"
GL_FRAME = {"id": "c-glsf", "finish_tag": "GL-SF-01", "assembly_name": "Fictional aluminum storefront framing", "trade": "glazing", "measure_kind": "area"}
GL_GLASS = {"id": "c-glg", "finish_tag": "GL-IGU-01", "assembly_name": "Fictional 1 in insulated glass unit", "trade": "glazing", "measure_kind": "area"}
GL_GLASS_B = {"id": "c-glg2", "finish_tag": "GL-2", "name": "Tempered glass", "trade": "glazing", "measure_kind": "area"}


def test_glazing_framing_and_its_glass_over_one_opening_are_one_assembly():
    """Doors trade check 2026-11-21: storefront framing SF and its glass SF over the same opening held the bid as a double
    count. They are parts of one assembly (like a roof's insulation under its membrane); two glass conditions over one
    frame still are a double count."""
    og_conds = [GL_FRAME, GL_GLASS, GL_GLASS_B]
    assert og.find_overlaps([rect("a", GL_FRAME, 0, 0, 24, 10), rect("b", GL_GLASS, 0, 0, 24, 10)], og_conds, SHEETS) == []
    twice = og.find_overlaps([rect("a", GL_GLASS, 0, 0, 24, 10), rect("b", GL_GLASS_B, 0, 0, 24, 10)], og_conds, SHEETS)
    assert twice and twice[0]["reason"] == "same_trade"


def test_an_intentional_mark_follows_a_takeoff_carried_to_a_revised_sheet():
    """A revision's slip-sheet gives a takeoff that crossed changed linework a new id (origin.carried.from_shape): the
    pair's intentional mark made on the earlier sheet still covers it on the re-issued sheet."""
    first = og.find_overlaps([rect("a", GL_GLASS, 0, 0, 24, 10), rect("b", GL_GLASS_B, 0, 0, 24, 10)], [GL_GLASS, GL_GLASS_B], SHEETS)
    reviews = {first[0]["key"]: {"status": "intentional", "quantity": first[0]["quantity"]}}
    carried = lambda sid, cond, src: {**rect(sid, cond, 0, 0, 24, 10), "origin": {"carried": {"from_shape": src}}}
    again = og.find_overlaps([carried("a2", GL_GLASS, "a"), carried("b2", GL_GLASS_B, "b")], [GL_GLASS, GL_GLASS_B], SHEETS)
    assert again[0]["key"] != first[0]["key"] and og.apply_reviews(again, reviews)[0]["status"] == "intentional"
