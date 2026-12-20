"""Two proposal holds from the Major branch review (Michael, 2026-12-18). Fictional projects and items only.

1. An item priced on one condition and left out as work by others on another printed as a blanket exclusion, was dropped
   from Inclusions, and was still charged. The client copy now names the scope of each side.
2. An in-scope line with no quantity was only a warning, so a "client-ready" proposal silently omitted it with no
   exclusion line. It now blocks the client copy until it has a quantity or is left out as by others (then listed under
   Exclusions); the Internal draft stays available."""
import bid_gate
import pricing as pricing_mod
import proposal_export as px
from estimating_edits import apply, validate
from modules.estimator_guide.model import EstimateLine, FlooringType, Measure, ScopeItem, WorksheetModel

PRICING = {"source": "test-feed", "stub": False, "currency": "USD", "flat": None, "items": {}, "by_role": {}, "note": ""}
RECORD = {"name": "Fictional Clinic", "gc": "Fictional Builders"}


def _priced(model):
    return pricing_mod.price_model(model, PRICING)


def _ctx(model):
    return px.build_context(model, dict(RECORD), {}, _priced(model))


def _leave_out(model, keys):
    fields = {"keys": {k: True for k in keys}}
    validate("lines_by_others", None, fields, model)
    apply(model, "lines_by_others", None, fields)


def _split_model():
    """Carpet tile priced at CPT-1, the same carpet tile at CPT-2 left out as by others."""
    m = WorksheetModel(project_id="split")
    m.scope_items = [
        ScopeItem(id="s1", finish_tag="CPT-1", flooring_type=FlooringType.carpet, measure=Measure(area_sf=400.0)),
        ScopeItem(id="s2", finish_tag="CPT-2", flooring_type=FlooringType.carpet, measure=Measure(area_sf=150.0)),
    ]
    m.estimate_lines = [
        EstimateLine(id="E1", item="Carpet tile", role="finish", unit="sq ft", qty=400.0, finish_tag="CPT-1", scope_item_ref="s1"),
        EstimateLine(id="E2", item="Carpet tile", role="finish", unit="sq ft", qty=150.0, finish_tag="CPT-2", scope_item_ref="s2"),
    ]
    m.finish_price_overrides = {"carpet tile": 3.0}
    _leave_out(m, [ln["line_key"] for ln in _priced(m)["lines"] if ln.get("scope_item_ref") == "s2"])
    return m


def test_an_item_priced_on_one_condition_and_by_others_on_another_names_each_scope():
    m = _split_model()
    priced = _priced(m)
    assert priced["totals"]["bid_total"] > 0          # the CPT-1 carpet is still charged
    ctx = _ctx(m)
    carpet_in = [x for x in ctx["inclusions"] if "carpet tile" in x.lower()]
    carpet_out = [x for x in ctx["exclusions"] if "carpet tile" in x.lower()]
    assert carpet_in, "what the bid charges for must stay under Inclusions"
    assert carpet_out == ["Carpet tile at CPT-2 — by others, not included"]
    assert all("CPT-2" not in x for x in carpet_in) and any("CPT-1" in x for x in carpet_in)
    # never a blanket exclusion of an item the bid prices
    assert "Carpet tile — by others, not included" not in ctx["exclusions"]


def test_an_item_left_out_everywhere_keeps_its_plain_exclusion():
    m = _split_model()
    _leave_out(m, [ln["line_key"] for ln in _priced(m)["lines"] if ln.get("scope_item_ref") == "s1"])
    ctx = _ctx(m)
    assert "Carpet tile — by others, not included" in ctx["exclusions"]
    assert not [x for x in ctx["inclusions"] if "carpet tile" in x.lower()]


def _no_qty_model():
    """SV-1 priced and measured; a fictional transition strip in scope with a price but no quantity anywhere."""
    m = WorksheetModel(project_id="noqty")
    m.scope_items = [
        ScopeItem(id="s1", finish_tag="SV-1", flooring_type=FlooringType.sheet_vinyl, measure=Measure(area_sf=500.0)),
        ScopeItem(id="s2", finish_tag="TR-1", flooring_type=FlooringType.other, measure=Measure()),
    ]
    m.estimate_lines = [
        EstimateLine(id="E1", item="SV-1 Field Material", role="finish", unit="sq ft", qty=500.0, finish_tag="SV-1", scope_item_ref="s1"),
        EstimateLine(id="E2", item="Fictional transition strip", role="finish", unit="lf", qty=None, needs_qty=True,
                     finish_tag="TR-1", scope_item_ref="s2"),
    ]
    m.finish_price_overrides = {"sv-1 field material": 2.5, "fictional transition strip": 4.0}
    return m


def test_an_in_scope_line_with_no_quantity_blocks_the_client_copy_and_offers_to_leave_it_out():
    m = _no_qty_model()
    priced = _priced(m)
    assert any(ln.get("needs_qty") for ln in priced["lines"])
    ctx = _ctx(m)
    issue = next(i for i in ctx["issues"] if i["key"] in ("unmeasured", "no_buildup"))
    assert issue["severity"] == "block"
    assert ctx["mode"] == "internal"                    # the Internal draft is still available
    gate = bid_gate.evaluate(readiness=None, ctx=ctx)
    assert not gate["client_ready"] and any(b["key"] == issue["key"] for b in gate["blockers"])
    action = issue["action"]
    assert action["kind"] == "leave_out_no_quantity" and action["count"] == len(action["keys"]) == 1
    assert not m.line_overrides                         # offered, never applied by itself


def test_leaving_the_no_quantity_line_out_clears_the_block_and_lists_it_under_exclusions():
    m = _no_qty_model()
    keys = next(i for i in _ctx(m)["issues"] if i["key"] in ("unmeasured", "no_buildup"))["action"]["keys"]
    _leave_out(m, keys)
    ctx = _ctx(m)
    assert not [i for i in ctx["issues"] if i["key"] in ("unmeasured", "no_buildup")]
    assert any("transition strip" in x.lower() and "by others" in x for x in ctx["exclusions"])
    assert bid_gate.evaluate(readiness=None, ctx=ctx)["client_ready"]
