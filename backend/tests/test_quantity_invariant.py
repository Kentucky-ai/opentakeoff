"""Track 1c — lock the Stack-quantity invariant.

The bug we are guarding against: labor priced as if it carried material waste (so an
8% waste factor silently inflated labor hours). The contract is:
  * a LABOR line's qty == the MEASURED quantity, no waste;
  * a MATERIAL (finish) line gets exactly its build-up row's waste factor;
  * importing a Stack takeoff reads the MEASURED column and never waste-loads the
    measure it stores on the scope item.
VCT and porcelain are labor-only recipes (`role: labor`, no `waste:` key), so they
exercise the labor path directly; the finish row comes from the condition's own build-up,
the way the documents supply it.
"""
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import (
    FlooringType, Measure, ScopeItem, ScopeStatus, WorksheetModel,
)


# a VCT condition once its finish is in: the labor reference + the scheduled tile at 10%
VCT_BUILDUP = [
    {"item": "VCT Labor", "role": "labor", "unit": "sf", "basis": "area_sf"},
    {"item": "VCT field tile", "role": "finish", "unit": "sf", "basis": "area_sf", "waste_pct": 0.10},
]


def _model(ft: FlooringType, area_sf: float, buildup=None) -> WorksheetModel:
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="X-1", flooring_type=ft,
                               status=ScopeStatus.present, measure=Measure(area_sf=area_sf),
                               buildup=[dict(r) for r in buildup] if buildup else None)]
    takeoff_engine.run_takeoff(m)
    return m


def test_labor_qty_equals_measured_no_waste():
    m = _model(FlooringType.vct, 1000.0)
    labor = [ln for ln in m.estimate_lines if ln.role == "labor"]
    assert labor, "VCT recipe should emit a labor line"
    for ln in labor:
        assert ln.qty == 1000.0          # measured area, NOT waste-loaded
        assert ln.waste_pct == 0.0


def test_material_finish_gets_its_waste():
    m = _model(FlooringType.vct, 1000.0, VCT_BUILDUP)
    labor = next(ln for ln in m.estimate_lines if ln.role == "labor")
    assert labor.qty == 1000.0 and labor.waste_pct == 0.0     # the labor beside it stays measured
    finish = next(ln for ln in m.estimate_lines if ln.role == "finish")
    assert finish.waste_pct == 0.10
    assert round(finish.qty, 2) == 1100.0    # 1000 × 1.10


def test_tile_labor_no_waste_even_with_surface_label():
    # porcelain labor is surface-labelled (Tile Labor / Wall Tile Labor) — still no waste
    m = _model(FlooringType.porcelain, 800.0)
    labor = next(ln for ln in m.estimate_lines if ln.role == "labor")
    assert labor.qty == 800.0 and labor.waste_pct == 0.0
    assert labor.item == "Tile Labor"        # floor surface default


def test_import_reads_measured_column_without_waste():
    """join_takeoff_quantities must store the MEASURED quantity on the scope measure
    (no waste). Waste is applied later, only to material lines, by run_takeoff."""
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="VCT-1", flooring_type=FlooringType.vct,
                               status=ScopeStatus.present, buildup=[dict(r) for r in VCT_BUILDUP])]
    takeoff = {"pages": [{"items": [
        # a measured column distinct from a (waste-loaded) takeoff/purchase qty
        {"takeoff": "VCT-1 field", "item": "VCT", "assembly": "Floors",
         "meas_qty": "1000", "meas_unit": "SF", "qty": "1080", "unit": "SF"},
    ]}]}
    assert takeoff_engine.join_takeoff_quantities(m, takeoff) == 1
    si = m.scope_items[0]
    assert si.measure.area_sf == 1000.0          # measured, not the 1080 purchase qty
    takeoff_engine.run_takeoff(m)
    labor = next(ln for ln in m.estimate_lines if ln.role == "labor")
    finish = next(ln for ln in m.estimate_lines if ln.role == "finish")
    assert labor.qty == 1000.0                   # labor off the measured area
    assert round(finish.qty, 2) == 1100.0        # material waste applied to 1000, not 1080
