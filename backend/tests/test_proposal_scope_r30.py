"""The proposal's scope comes from the current estimate (live test 2026-12-15, items 19 and 20). Fictional data only."""
import pricing as pricing_mod
import proposal_export as px
from modules.estimator_guide.model import EstimateLine, Measure, ScopeItem, WorksheetModel
from test_proposal_reconciliation import PRICING

RECORD = {"name": "Fictional clinic", "gc": "Example Builders GC", "work_packages": [
    {"id": "flooring", "trade": "flooring", "label": "Flooring"}, {"id": "doors", "trade": "doors", "label": "Doors"}]}


def _model():
    m = WorksheetModel(project_id="scope-from-lines")
    m.scope_items = [
        ScopeItem(id="lvt", finish_tag="LVT-1", flooring_type="lvt", work_package_id="flooring", measure=Measure(area_sf=500.0)),
        ScopeItem(id="cpt", finish_tag="CPT-1", flooring_type="carpet_tile", work_package_id="flooring", measure=Measure(area_sf=300.0)),
        # deleted on the canvas: the commit cleared its measure, its scope item stayed
        ScopeItem(id="ct", finish_tag="CT-1", flooring_type="ceramic", work_package_id="flooring", measure=Measure()),
        ScopeItem(id="d1", finish_tag="D-1", trade="doors", work_package_id="doors", measure=Measure(count=4)),
    ]
    m.estimate_lines = [
        EstimateLine(id="lvt-m", item="Luxury vinyl tile, fictional plank", role="finish", unit="sf", qty=500, finish_tag="LVT-1", scope_item_ref="lvt"),
        EstimateLine(id="cpt-m", item="Carpet tile, fictional", role="finish", unit="sf", qty=300, finish_tag="CPT-1", scope_item_ref="cpt"),
        EstimateLine(id="ct-m", item="Ceramic tile, fictional", role="finish", unit="sf", qty=0, finish_tag="CT-1", scope_item_ref="ct"),
        EstimateLine(id="d1-m", item="Solid core wood door", role="finish", unit="ea", qty=4, finish_tag="D-1", scope_item_ref="d1"),
    ]
    m.finish_price_overrides = {"luxury vinyl tile, fictional plank": 4.0, "carpet tile, fictional": 3.0,
                                "ceramic tile, fictional": 6.0, "solid core wood door": 400.0}
    return m


def _ctx(model=None):
    model = model or _model()
    return px.build_context(model, RECORD, {}, pricing_mod.price_model(model, PRICING))


def test_a_condition_no_longer_on_the_estimate_prints_in_no_scope_and_no_quantities_table():
    """Item 19: a deleted "ceramic" condition still printed in Scope and in Materials & Quantities."""
    ctx = _ctx()
    assert "CT-1" not in {c["tag"] for c in ctx["conditions"]}
    assert not any("eramic" in x for x in ctx["scope_by_tag"] + [ctx["scope_line"]] + ctx["inclusions"])
    html = px.render_html(ctx)
    quantities = html.split('blk-materials_table')[1].split("</table>")[0]
    scope = html.split("Trades bidding / scope of work")[1].split("<h2>")[0]
    assert "eramic" not in quantities and "eramic" not in scope
    # the Internal draft's table names each condition by its tag (the client copy by its item: round 30, item 3)
    internal = px.render_html(px.as_internal(ctx)).split('blk-materials_table')[1].split("</table>")[0]
    assert "LVT-1" in internal and "CT-1" not in internal


def test_each_trade_heads_its_own_lines():
    """Item 19: the flooring job's scope header read "Doors — luxury vinyl tile, carpet tile, ceramic, Doors"."""
    ctx = _ctx()
    assert ctx["trade_label"] == "Division 9 flooring, Doors"
    assert ctx["scope_line"] == "Division 9 flooring: luxury vinyl tile, carpet tile; Doors: Solid core wood door"
    assert not ctx["scope_line"].startswith("Doors")


def test_a_left_out_labor_line_excludes_the_installation_not_the_door():
    """Item 20: with the door's labor left out (leave out unpriced), Exclusions read "Solid core wood door … by others, not
    included", as if the door were excluded though its material was in the bid."""
    from estimating_edits import apply, validate
    m = _model()
    m.estimate_lines.append(EstimateLine(id="d1-l", item="Solid core wood door", role="labor", unit="ea", qty=4, finish_tag="D-1",
                                         scope_item_ref="d1"))
    priced = pricing_mod.price_model(m, PRICING)
    key = next(ln["line_key"] for ln in priced["lines"] if ln["id"] == "d1-l" or (ln.get("role") == "labor" and ln.get("finish_tag") == "D-1"))
    validate("lines_by_others", None, {"keys": {key: True}}, m)
    apply(m, "lines_by_others", None, {"keys": {key: True}})
    ctx = _ctx(m)
    assert "Installation of solid core wood doors — by others" in ctx["exclusions"]
    assert not any("not included" in x and "door" in x.lower() for x in ctx["exclusions"]), ctx["exclusions"]
    # an item left out whole is still excluded as before
    assert px.left_out_exclusions([{"item": "Gypsum board", "finish_tag": "GWB", "left_out": True, "role": "finish",
                                    "scope_item_ref": "g"}]) == ["Gypsum board — by others, not included"]   # by its plain name (item 3)


def test_unassigned_floor_is_in_neither_the_total_nor_the_proposal_and_blocks_the_bid():
    """Item 33: the bid total carried the UNASSIGNED FLOOR lines (about half the bid) while readiness said those
    quantities never print on a client proposal. One rule: floor with no finish is in no total and no proposal, and it
    blocks the client copy until it is assigned; its lines are flagged unassigned (not "unpriced")."""
    from test_proposal_parity import _model as parity_model
    with_un, without = parity_model(unassigned=True), parity_model(unassigned=False)
    p_with, p_without = pricing_mod.price_model(with_un, PRICING), pricing_mod.price_model(without, PRICING)
    assert p_with["totals"]["bid_total"] == p_without["totals"]["bid_total"] > 0
    held = [ln for ln in p_with["lines"] if ln["finish_tag"] == "UNASSIGNED FLOOR"]
    assert held and all(ln["unassigned"] and ln["extended"] is None and ln["matched_by"] == "unassigned" for ln in held)
    ctx = px.build_context(with_un, {"name": "T", "work_packages": [{"id": "flooring", "trade": "flooring", "label": "Flooring"}]}, {}, p_with)
    issues = {i["key"]: i for i in ctx["issues"]}
    assert issues["unassigned_quantities"]["severity"] == "block" and "not in the total" in issues["unassigned_quantities"]["detail"]
    assert "unpriced" not in issues, "held floor is unassigned, never also an unpriced line"
    assert "UNASSIGNED" not in px.render_html(ctx).split("blk-materials_table")[1].split("</table>")[0]
