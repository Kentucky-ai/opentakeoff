"""Attic stock — the maintenance material the spec makes the flooring contractor furnish
to the owner.

The rule these pin: attic stock is figured on the amount INSTALLED, never on the
wasted order quantity, and it is a separate visible line — not a bump to a waste
factor — because it's product the owner receives and someone has to buy it.
"""
from modules.estimator_guide import attic_stock as A
from modules.estimator_guide.engines import rfq as rfq_engine
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import (
    AtticStockReq, EstimateLine, FlooringType, Measure, ProductRef, ScopeItem, WorksheetModel,
)

# A real tile spec clause (09 30 13 §1.6), as pypdf reads it off the sheet:
# no spaces between the numbering and the label, none after the sentence period.
SPEC = (
    "1.6MAINTENANCE MATERIAL SUBMITTALSA.Furnish extra materials that match and are from same "
    "production runs as products installed and that are packaged withprotective covering for "
    "storage and identified with labels describing contents.1.Tile and Trim Units: Furnish "
    "quantity of full-size units equal to 3 percent of amount installed for each type, "
    "composition,color, pattern, and size indicated.2.Grout: Furnish quantity of grout equal to "
    "3 percent of amount installed for each type, composition, and color indicated.1.7QUALITY "
    "ASSURANCE 09 30 13"
)


def test_detects_both_clauses_and_routes_them():
    reqs = A.detect_in_text([SPEC], "planset.pdf")
    assert len(reqs) == 2
    tile, grout = reqs
    assert tile.pct == 3.0 and tile.label == "Tile and Trim Units"
    assert tile.roles == ["finish", "base"] and tile.match == ""
    assert grout.pct == 3.0 and grout.label == "Grout"
    assert grout.roles == ["sundry"] and grout.match == "grout"
    assert "page 1" in tile.source


def test_stray_percentages_are_not_attic_stock():
    # A spec is full of percentages. Only the ones measured against what's INSTALLED
    # are a furnish-extra quantity.
    noise = ("PLUS 25 PERCENT AND MINUS 25 PERCENT MOVEMENT CAPABILITY. KILN-DRY MATERIAL TO A "
             "MAXIMUM MOISTURE CONTENT OF 15 PERCENT. PROVIDE 95 PERCENT MORTAR COVERAGE.")
    assert A.detect_in_text([noise]) == []


def _tile_model():
    m = WorksheetModel(project_id="p", project_name="Proj")
    m.scope_items = [
        ScopeItem(id="s1", finish_tag="SPT-1", flooring_type=FlooringType.porcelain,
                  measure=Measure(area_sf=100.0)),
        ScopeItem(id="s2", finish_tag="PTB-1", flooring_type=FlooringType.base,
                  measure=Measure(perimeter_lf=50.0)),
    ]
    m.scope_items[0].buildup = [
        {"item": "Porcelain tile", "role": "finish", "unit": "sf", "basis": "area_sf", "waste_pct": 0.10},
        {"item": "Mapei Ultracolor Plus FA (grout)", "role": "sundry", "unit": "bag",
         "basis": "area_sf", "coverage": 150.0, "sundry": True},
    ]
    m.scope_items[1].buildup = [
        {"item": "Tile base", "role": "base", "unit": "lf", "basis": "perimeter_lf", "waste_pct": 0.10},
        {"item": "Mapei Ultracolor Plus FA (grout)", "role": "sundry", "unit": "bag",
         "basis": "perimeter_lf", "coverage": 200.0, "sundry": True},
    ]
    m.attic_stock = A.detect_in_text([SPEC], "planset.pdf")
    return m


def test_attic_is_figured_on_installed_not_on_the_wasted_order_qty():
    m = takeoff_engine.run_takeoff(_tile_model())
    tile = next(l for l in m.estimate_lines if l.role == "finish" and not l.attic_stock)
    attic = next(l for l in m.estimate_lines if l.role == "finish" and l.attic_stock)
    assert tile.qty == 110.0                      # 100 installed + 10% waste
    assert attic.qty == 3.0                       # 3% of 100 INSTALLED — not 3% of 110
    assert attic.waste_pct == 0.0
    assert attic.parent_item == "Porcelain tile"  # prices + orders under the parent product


def test_one_attic_line_per_product_rounds_once():
    # Both scopes need a sliver of the same grout. Ceiling per scope would buy two bags
    # of attic grout on a job that installs two.
    m = takeoff_engine.run_takeoff(_tile_model())
    grout = [l for l in m.estimate_lines if l.attic_stock and "grout" in l.item.lower()]
    assert len(grout) == 1
    assert grout[0].qty == 1.0
    assert grout[0].finish_tag == ""              # spans two conditions — no single tag to claim


def test_a_clause_only_touches_the_rows_it_names():
    m = takeoff_engine.run_takeoff(_tile_model())
    m2 = WorksheetModel(**m.model_dump())
    m2.attic_stock = [AtticStockReq(pct=3.0, roles=["sundry"], match="grout", label="Grout")]
    takeoff_engine.run_takeoff(m2)
    attic = [l for l in m2.estimate_lines if l.attic_stock]
    assert len(attic) == 1 and "grout" in attic[0].item.lower()


def test_unmeasured_scope_sprouts_no_attic_stock():
    m = _tile_model()
    m.scope_items[0].measure = Measure()          # nothing taken off yet
    takeoff_engine.run_takeoff(m)
    assert not [l for l in m.estimate_lines if l.attic_stock and l.finish_tag == "SPT-1"]


def test_labor_only_bid_furnishes_nothing():
    m = _tile_model()
    m.labor_only = True
    takeoff_engine.run_takeoff(m)
    assert not [l for l in m.estimate_lines if l.attic_stock]


def test_rfq_shows_attic_stock_beside_the_install_quantity():
    m = _tile_model()
    m.products = [ProductRef(id="1", role="finish", finish_tag="SPT-1", name="Porcelain tile",
                             manufacturer="Concord Atlas")]
    takeoff_engine.run_takeoff(m)
    rfq_engine.build_rfq(m)
    body = next(d for d in m.vendor_rfq.drafts if d["vendor_key"].startswith(("rep:", "mfr:")))["body"]
    assert "— 110 sf\n    net: 100 sf\n    waste: 10 sf (10%)\n    rounding: 0 sf\n    attic stock: 3 sf on top" in body
    assert "maintenance material submittal" in body


def test_attic_stock_prices_under_the_parent_product():
    import pricing as pricing_mod
    ln = EstimateLine(id="EL-1", item="Porcelain tile — attic stock (3%)", role="finish",
                      unit="sf", qty=3.0, attic_stock=True, parent_item="Porcelain tile")
    price, matched = pricing_mod.unit_price_for(ln, {"items": {"porcelain tile": 4.25}})
    assert (price, matched) == (4.25, "item")


# ── specified setting materials the assembly never carried ─────────────────
# A rep can't quote "some". These spread over the surface they serve, so the takeoff
# figures them off that surface — but only when the product says which TRADE it's for.

def _spec_sundry_model(**prod):
    from modules.estimator_guide.model import ScopeStatus
    m = WorksheetModel(project_id="p")
    m.scope_items = [
        ScopeItem(id="s1", finish_tag="SPT-1", flooring_type=FlooringType.porcelain,
                  measure=Measure(area_sf=46.59)),
        ScopeItem(id="s2", finish_tag="CPT-1", flooring_type=FlooringType.carpet_tile,
                  measure=Measure(area_sf=20000.0)),
    ]
    m.products = [ProductRef(id="x", role="membrane", **prod)]
    takeoff_engine.run_takeoff(m)
    return m


def test_specified_membrane_takes_the_area_of_ITS_trade():
    m = _spec_sundry_model(name="TEC Roll-On Crack Isolation Membrane",
                           manufacturer="TEC", standard_refs=["ANSI A118.10"])
    ln = next(l for l in m.estimate_lines if l.recipe == "_specified")
    assert ln.qty == 46.59 and ln.unit == "sf"      # the TILE, not the 20,000 sf of carpet
    assert ln.finish_tag == "SPT-1" and ln.sundry


def test_a_product_that_names_no_trade_borrows_no_area():
    m = _spec_sundry_model(name="Bonding primer", manufacturer="Acme")
    assert not [l for l in m.estimate_lines if l.recipe == "_specified"]


def test_linear_specified_items_are_not_given_a_floor_area():
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="SPT-1", flooring_type=FlooringType.porcelain,
                               measure=Measure(area_sf=46.59))]
    m.products = [ProductRef(id="x", role="transition", name="Metal Edge Strips - Tile",
                             standard_refs=["ASTM A666"])]
    takeoff_engine.run_takeoff(m)
    assert not [l for l in m.estimate_lines if l.recipe == "_specified"]


def test_a_function_the_buildup_already_buys_is_not_doubled():
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="SPT-1", flooring_type=FlooringType.porcelain,
                               measure=Measure(area_sf=100.0))]
    m.scope_items[0].buildup = [
        {"item": "Mapei Mapelastic CI (membrane)", "role": "sundry", "unit": "sf",
         "basis": "area_sf", "sundry": True},
    ]
    m.products = [ProductRef(id="x", role="membrane", name="TEC Crack Isolation Membrane",
                             manufacturer="TEC", standard_refs=["ANSI A118.10"])]
    takeoff_engine.run_takeoff(m)
    assert not [l for l in m.estimate_lines if l.recipe == "_specified"]


def test_rfq_quotes_the_specified_sundry_once_with_its_quantity():
    # A manufacturer with no rep of its own: the spec'd consumable lands on the sundries
    # vendor's draft, quoted once, with its quantity.
    m = _spec_sundry_model(name="Mapelastic Crack Isolation Membrane",
                           manufacturer="Mapei", standard_refs=["ANSI A118.10"])
    rfq_engine.build_rfq(m)
    body = next(d for d in m.vendor_rfq.drafts if d["vendor_key"] == "sundries")["body"]
    assert body.count("Crack Isolation Membrane") == 1        # product line, not doubled
    line = next(l for l in body.splitlines() if "Crack Isolation Membrane" in l)
    assert "46.59 sf" in line and "quantity to follow" not in line


def test_an_unquantifiable_line_asks_for_a_unit_price():
    m = WorksheetModel(project_id="p")
    m.products = [ProductRef(id="x", role="transition", name="Metal Edge Strips")]
    rfq_engine.build_rfq(m)
    body = next(d for d in m.vendor_rfq.drafts if d["vendor_key"] == "sundries")["body"]
    assert "please quote a unit price" in body
