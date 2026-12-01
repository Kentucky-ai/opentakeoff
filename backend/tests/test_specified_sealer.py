"""A specified sealer is bought by the container and applied by the square foot.

A spec'd grout sealer once rode the tile area in sf and priced a gallon PER SQUARE
FOOT — a third of a small bid on one 46 sf toilet room — with nothing at all for
applying it. The rule these pin:
order a full container (never less than one), and charge to install it.
"""
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import FlooringType, Measure, ProductRef, ScopeItem, WorksheetModel


def _model(area_sf: float, **prod):
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="SPT-1", flooring_type=FlooringType.porcelain,
                               measure=Measure(area_sf=area_sf))]
    m.products = [ProductRef(id="x", **prod)]
    takeoff_engine.run_takeoff(m)
    return m


def _specified(m):
    return [l for l in m.estimate_lines if l.recipe == "_specified"]


def test_sealer_is_bought_by_the_gallon_never_less_than_one():
    # A real product record: role "primer", name off A-902, no manufacturer.
    m = _model(46.59, role="primer", name="Tile Floor Sealer (grout joint sealer)")
    mat = next(l for l in _specified(m) if l.role != "labor")
    assert mat.unit == "gal" and mat.qty == 1.0            # one whole container, not 46.59 "gallons"
    assert mat.base_qty == 46.59 and mat.coverage == takeoff_engine._SEALER_SF_PER_GAL
    assert mat.role == "primer"                              # the card's primer/sealer per-gallon rate
    assert "assumed" in mat.qty_note and "1 gal" in mat.qty_note


def test_sealer_rounds_up_to_whole_containers():
    # 1,276.76 sf of hex mosaic → 5.1 gal → 6.
    m = _model(1276.76, role="finish", name="Floor sealer (grout joint sealer)")
    mat = next(l for l in _specified(m) if l.role != "labor")
    assert mat.qty == 6.0 and mat.unit == "gal"


def test_sealer_brings_its_own_labor_line():
    m = _model(46.59, role="primer", name="Tile Floor Sealer (grout joint sealer)")
    labor = [l for l in _specified(m) if l.role == "labor"]
    assert len(labor) == 1
    assert labor[0].item == "Floor sealing labor"          # joins the card's "floor sealing labor"
    assert labor[0].unit == "sf" and labor[0].qty == 46.59
    assert labor[0].finish_tag == "SPT-1"


def test_other_specified_sundries_still_quote_the_area():
    # A membrane spreads over the floor and the card prices it per sf — untouched.
    m = _model(46.59, role="membrane", name="TEC Roll-On Crack Isolation Membrane",
               manufacturer="TEC", standard_refs=["ANSI A118.10"])
    (ln,) = _specified(m)
    assert ln.unit == "sf" and ln.qty == 46.59 and ln.coverage is None


def test_a_dismissed_product_quantifies_nothing():
    # The Owner/GC settled NO membrane; the parsed product stays on the record.
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="SPT-1", flooring_type=FlooringType.porcelain,
                               measure=Measure(area_sf=1276.76))]
    m.products = [ProductRef(id="mem", role="membrane", name="Waterproof / crack isolation membrane",
                             standard_refs=["ANSI A118.10"])]
    takeoff_engine.run_takeoff(m)
    assert len(_specified(m)) == 1
    assert pipeline._dispatch_decision(m, {"target": "product", "id": "mem", "fields": {"dismissed": True}})
    assert m.products[0].dismissed is True
    takeoff_engine.run_takeoff(m)
    assert _specified(m) == []
    # and it can be put back
    pipeline._dispatch_decision(m, {"target": "product", "id": "mem", "fields": {"dismissed": False}})
    takeoff_engine.run_takeoff(m)
    assert len(_specified(m)) == 1


def test_dismissing_an_unknown_product_is_a_noop():
    m = WorksheetModel(project_id="p")
    assert pipeline._dispatch_decision(m, {"target": "product", "id": "nope", "fields": {"dismissed": True}}) is False
