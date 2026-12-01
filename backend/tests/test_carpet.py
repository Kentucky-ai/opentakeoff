"""Broadloom carpet assembly — roll goods in SY + tack strip / pad / seam tape.

Guards the broadloom `carpet` flooring type (distinct from modular `carpet_tile`):
field, labor, and pad price per SY off an SF measure; tack strip is perimeter LF and
routes as a sundry; seam tape rides the seams figured from the roll layout.

The shipped carpet recipe is the labor line only — materials come from the documents —
so the build-up here is the one a broadloom condition carries once its materials are in.
"""
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import (
    FlooringType, Measure, ScopeItem, ScopeStatus, WorksheetModel,
)


BROADLOOM = [
    {"item": "Broadloom Carpet Labor", "role": "labor", "unit": "sy", "basis": "area_sf"},
    {"item": "Broadloom carpet field material", "role": "finish", "unit": "sy", "basis": "area_sf",
     "waste_pct": 0.10},
    {"item": "Carpet cushion (rebond)", "role": "prep", "unit": "sy", "basis": "area_sf", "waste_pct": 0.05},
    {"item": "Tack strip", "role": "trim", "unit": "lf", "basis": "perimeter_lf", "waste_pct": 0.05,
     "sundry": True},
    {"item": "Carpet seam tape", "role": "weld_rod", "unit": "lf", "basis": "seam_lf"},
]


def _carpet_model(**measure):
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="CPT-B1", flooring_type=FlooringType.carpet,
                               status=ScopeStatus.present, measure=Measure(**measure),
                               buildup=[dict(r) for r in BROADLOOM])]
    takeoff_engine.run_takeoff(m)
    return m


def test_carpet_recipe_loads():
    r = takeoff_engine.load_recipes()["carpet"]
    assert [(c["item"], c["unit"]) for c in r["components"]] == [("Broadloom Carpet Labor", "sy")]


def test_broadloom_field_and_pad_in_square_yards():
    m = _carpet_model(area_sf=900.0, perimeter_lf=120.0)
    by_item = {ln.item: ln for ln in m.estimate_lines}

    field = by_item["Broadloom carpet field material"]
    assert field.unit == "sy" and field.base_qty == 100.0 and field.qty == 110.0   # 900 SF / 9, +10%

    labor = by_item["Broadloom Carpet Labor"]
    assert labor.unit == "sy" and labor.qty == 100.0 and labor.waste_pct == 0.0     # no 9x, waste-free

    pad = by_item["Carpet cushion (rebond)"]
    assert pad.unit == "sy" and pad.qty == 105.0                                     # 900 SF / 9, +5%


def test_tack_strip_is_perimeter_lf_sundry():
    m = _carpet_model(area_sf=900.0, perimeter_lf=120.0)
    tack = next(ln for ln in m.estimate_lines if ln.item == "Tack strip")
    assert tack.unit == "lf" and tack.basis == "perimeter_lf"
    assert tack.qty == 126.0 and tack.sundry is True                                 # 120 LF +5%


def test_seam_tape_comes_off_the_figured_roll_layout():
    """Was `basis: manual` — hand-entered. Broadloom seams are a property of the CUT LAYOUT (a
    14-ft room off a 12-ft roll seams once down its length; the same area as two 7-ft rooms seams
    not at all), so the tape rides `seam_lf`, which the canvas commit fills from the figured
    layout. Unfigured it FLAGS rather than guessing a fraction of the perimeter."""
    m = _carpet_model(area_sf=900.0, perimeter_lf=120.0)
    seam = next(ln for ln in m.estimate_lines if ln.item == "Carpet seam tape")
    assert seam.unit == "lf" and seam.basis == "seam_lf"
    assert seam.qty is None and seam.needs_qty, "no layout figured yet — say so, never guess"
    # with a layout figured, it prices off the real seam length
    m2 = _carpet_model(area_sf=900.0, perimeter_lf=120.0)
    m2.scope_items[0].measure.seam_lf = 64.0
    takeoff_engine.run_takeoff(m2)
    seam2 = next(ln for ln in m2.estimate_lines if ln.item == "Carpet seam tape")
    assert seam2.base_qty == 64.0 and seam2.qty == 64.0
    assert seam2.qty != 120.0 * 0.30, "not a fraction of the perimeter"


def test_broadloom_name_infers_carpet_not_tile():
    assert takeoff_engine._infer_flooring("Broadloom carpet — corridor") == "carpet"
    assert takeoff_engine._infer_flooring("CPT-1 field") == "carpet_tile"
