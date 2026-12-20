"""Owner decision on W10 d: a priced condition no item names BLOCKS the client copy, as unassigned quantities do; it
is never printed by its tag. The block names the condition, links to where its item is named (the estimate line's
"Description on the proposal"), the Internal draft still renders, and the block clears once the name is set.
Fictional data only."""
import bid_gate
import pricing as pricing_mod
import proposal_export as px
from modules.estimator_guide.model import EstimateLine, Measure, ScopeItem, WorksheetModel
from test_proposal_reconciliation import PRICING

RECORD = {"name": "Fictional clinic", "work_packages": [
    {"id": "general", "trade": "general", "label": "General"}, {"id": "flooring", "trade": "flooring", "label": "Flooring"}]}


def _model(price_g1=True):
    m = WorksheetModel(project_id="unnamed-block")
    m.scope_items = [
        ScopeItem(id="cpt", finish_tag="CPT-1", flooring_type="carpet_tile", work_package_id="flooring", measure=Measure(area_sf=300.0)),
        ScopeItem(id="g1", finish_tag="G-1", trade="general", work_package_id="general", measure=Measure(count=4)),
    ]
    m.estimate_lines = [
        EstimateLine(id="cpt-m", item="Carpet tile", role="finish", unit="sf", qty=300, finish_tag="CPT-1", scope_item_ref="cpt"),
        EstimateLine(id="g1-m", item="G-1", role="finish", unit="ea", qty=4, finish_tag="G-1", scope_item_ref="g1"),
    ]
    m.finish_price_overrides = {"carpet tile": 3.0, **({"g-1": 25.0} if price_g1 else {})}
    return m


def _ctx(m):
    return px.build_context(m, RECORD, {}, pricing_mod.price_model(m, PRICING))


def test_a_priced_condition_no_item_names_blocks_the_client_copy():
    ctx = _ctx(_model())
    issue = next(i for i in ctx["issues"] if i["key"] == "unnamed_scope")
    assert issue["severity"] == "block" and issue["items"] == ["G-1"], issue
    assert "G-1" in issue["detail"]
    # one click to where its item is named: its estimate line
    assert issue["lines"] == [{"id": "g1-m", "tag": "G-1"}] and issue["fix"]["tab"] == "estimate"
    assert ctx["mode"] == "internal"
    gate = bid_gate.evaluate(readiness=None, ctx=ctx)
    assert not gate["client_ready"] and "unnamed_scope" in [b["key"] for b in gate["blockers"]]
    # the Internal draft still renders, the condition by its tag for the estimator, never on a client copy
    html = px.render_html(px.as_internal(ctx))
    assert "INTERNAL DRAFT" in html and "G-1" in html


def test_the_block_clears_once_the_item_is_named():
    m = _model()
    key = next(ln["line_key"] for ln in pricing_mod.price_model(m, PRICING)["lines"] if ln["id"] == "g1-m")
    m.line_overrides = {key: {"description": "Corner guards, stainless"}}
    ctx = _ctx(m)
    assert not [i for i in ctx["issues"] if i["key"] == "unnamed_scope"], ctx["issues"]
    assert ctx["mode"] == "client" and bid_gate.evaluate(readiness=None, ctx=ctx)["client_ready"]
    assert "Corner guards, stainless" in ctx["scope_by_tag"]
    html = px.render_html(ctx)
    assert "Corner guards, stainless" in html.split("blk-materials_table")[1].split("</table>")[0]
    assert ">G-1<" not in html
    # one name across the client copy: the amounts table names the line the same way
    assert "Corner guards, stainless" in [ln["item"] for ln in ctx["material_lines"]]


def test_an_unpriced_condition_no_item_names_stays_a_warning():
    """It is in no line of the bid: the unpriced-line check blocks it on its own; the naming note only warns."""
    ctx = _ctx(_model(price_g1=False))
    issue = next(i for i in ctx["issues"] if i["key"] == "unnamed_scope")
    assert issue["severity"] == "warn" and issue["items"] == ["G-1"] and "lines" not in issue


def test_the_block_names_only_priced_conditions():
    """Live check of c95e4050c: with D-2 still unpriced the block read "D-2: priced in the bid". An unpriced condition
    nothing names is in the warning only."""
    m = _model()
    m.scope_items.append(ScopeItem(id="d2", finish_tag="D-2", trade="general", work_package_id="general", measure=Measure(count=2)))
    m.estimate_lines.append(EstimateLine(id="d2-m", item="D-2", role="finish", unit="ea", qty=2, finish_tag="D-2", scope_item_ref="d2"))
    ctx = _ctx(m)
    block = [i for i in ctx["issues"] if i.get("severity") == "block" and i["key"].startswith("unnamed_scope")]
    assert len(block) == 1 and block[0]["key"] == "unnamed_scope", block
    assert block[0]["items"] == ["G-1"] and "D-2" not in block[0]["detail"], block[0]
    assert block[0]["lines"] == [{"id": "g1-m", "tag": "G-1"}]
    warn = [i for i in ctx["issues"] if i.get("severity") == "warn" and i["key"].startswith("unnamed_scope")]
    assert len(warn) == 1 and warn[0]["items"] == ["D-2"] and "G-1" not in warn[0]["detail"], warn
    assert warn[0]["key"] != "unnamed_scope", "one item per key on the readiness list"


def _twin_model(item):
    m = _model()
    m.scope_items[1] = ScopeItem(id="g1", finish_tag="A-1 — Verify6 Twin", trade="general", work_package_id="general",
                                 measure=Measure(count=4))
    m.estimate_lines[1] = EstimateLine(id="g1-m", item=item, role="finish", unit="ea", qty=4, finish_tag="A-1 — Verify6 Twin",
                                       scope_item_ref="g1")
    m.finish_price_overrides = {"carpet tile": 3.0, item.lower(): 25.0}
    return m


def test_a_tag_with_a_duplicate_label_is_no_item_name():
    """Live check of c95e4050c: a duplicated condition, "A-1 — Verify6 Twin", printed as a scope bullet: its line, named
    by the condition's tag, read as words (the tag has lower-case letters). A code plus a duplicate or floor label names
    no item: it blocks like any condition nothing names."""
    ctx = _ctx(_twin_model("A-1 — Verify6 Twin"))
    assert not any("A-1" in x for x in ctx["scope_by_tag"] + ctx["inclusions"]), ctx["scope_by_tag"]
    block = next(i for i in ctx["issues"] if i["key"] == "unnamed_scope")
    assert block["severity"] == "block" and block["items"] == ["A-1 — Verify6 Twin"]
    assert "A-1" not in px.render_html({**ctx, "mode": "client"}).split("blk-materials_table")[1].split("</table>")[0]


def test_a_real_item_name_on_a_duplicated_condition_still_names_it():
    for item in ("Corner guards, stainless", "A-1 corner guards, stainless"):
        ctx = _ctx(_twin_model(item))
        assert not [i for i in ctx["issues"] if i["key"].startswith("unnamed_scope")], (item, ctx["issues"])
        assert any(x.lower().startswith(item.lower()) for x in ctx["scope_by_tag"]), (item, ctx["scope_by_tag"])
