"""A typed $0.00 is a price (owner-furnished, no charge); blank stays "Needs price" (pass 2, specialties lane).

Typing 0 in a material, labor or unit price box used to clear the price back to "Needs price", and a 0 in a price list
was flagged as a placeholder. Now the grid sends zero_ok with a typed 0 (a clear still sends 0 without it, as the
assistant's approvals and the undo do), the pricing engine prices a stored 0 as a 0, and an imported 0 is a real 0."""
import costbook
import pricing
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines import takeoff
from modules.estimator_guide.model import Measure, ScopeItem, WorksheetModel

FLAT = {"source": "fictional", "items": {}}


def _model():
    m = WorksheetModel(project_id="zero", labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0, freight_rate_pct=0,
                       scope_items=[ScopeItem(id="s", trade="general", finish_tag="TC-ADA", measure=Measure(count=2))])
    takeoff.run_takeoff(m)
    return m


def _line(m):
    return next(l for l in pricing.price_model(m, FLAT)["lines"] if l["item"] == "TC-ADA")


def _edit(m, target, **fields):
    assert pipeline._dispatch_decision(m, {"target": target, "fields": {"label": "TC-ADA", **fields}})


def test_an_explicit_zero_material_price_is_priced_and_blank_or_legacy_zero_clears():
    m = _model()
    assert _line(m)["unit_price"] is None                                   # nothing typed: Needs price
    _edit(m, "finish_price", price=0, zero_ok=True)
    row = _line(m)
    assert (row["unit_price"], row["extended"], row["matched_by"]) == (0.0, 0.0, "override")
    _edit(m, "finish_price", price=685)
    assert _line(m)["extended"] == 1370.0
    _edit(m, "finish_price", price=0, zero_ok=True)                        # back to a typed $0.00
    assert _line(m)["extended"] == 0.0
    _edit(m, "finish_price", price=0)                                       # a clear (undo, assistant): no zero_ok
    assert _line(m)["unit_price"] is None
    _edit(m, "finish_price", price=0, zero_ok=True)
    _edit(m, "finish_price", price="")                                      # blank clears, even with a stale flag
    assert _line(m)["unit_price"] is None


def test_an_explicit_zero_labor_rate_is_a_priced_labor_rate():
    m = _model()
    labor = next(l for l in m.estimate_lines if l.role == "labor") if any(l.role == "labor" for l in m.estimate_lines) else None
    if labor is None:                                                        # a count with no build-up has no labor row: add one
        from modules.estimator_guide.model import EstimateLine
        m.estimate_lines.append(EstimateLine(id="L-lab", item="Install TC-ADA", role="labor", unit="ea", qty=2, finish_tag="TC-ADA",
                                             scope_item_ref="s"))
    _edit(m, "labor_override", label="Install TC-ADA", rate=0, zero_ok=True)
    assert m.labor_rate_overrides.get("install tc-ada") == 0
    row = next(l for l in pricing.price_model(m, FLAT)["lines"] if l["item"] == "Install TC-ADA")
    assert (row["unit_price"], row["extended"]) == (0.0, 0.0)
    _edit(m, "labor_override", label="Install TC-ADA", rate=0)
    assert "install tc-ada" not in m.labor_rate_overrides


def test_a_zero_in_a_price_list_imports_as_a_real_zero_and_tbd_stays_needs_price():
    data = b'Name,Unit,Price\nFictional owner-supplied locker,EA,0\nFictional pending item,EA,TBD\nFictional board,SF,0.62\n'
    preview = costbook.preview('items', data, 'list.csv')
    assert [g['type'] for g in preview['issues']] == ['placeholder']         # only the TBD
    fixed = costbook.preview('items', data, 'list.csv', resolutions={'placeholder': 'unpriced'})
    costbook.commit(fixed['preview_id'])
    prices = {r['name']: r['unit_cost'] for r in costbook.load()['items'].values()}
    assert prices['Fictional owner-supplied locker'] == 0 and prices['Fictional pending item'] is None
    assert prices['Fictional board'] == 0.62
