"""Proposal export — the client-facing Bid Submittal Form (2026-08-05).

The two contracts worth pinning hard:
  1. Totals come VERBATIM from pricing.price_model — the proposal never re-derives a dollar.
  2. Every printed line is SELL-level. price_model's line `extended` is COST; printing
     cost lines next to a marked-up section total hands the GC our margin. Lines scale
     by the section's bid/cost ratio and must sum EXACTLY to the printed section totals.
"""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import config
import main
import proposal_export as px
import settings as settings_mod
import store
from modules.estimator_guide.model import (
    EstimateLine, FlooringType, Measure, ProductRef, ScopeItem, WorksheetModel,
)

PRICING = {"source": "test-feed", "stub": False, "currency": "USD", "flat": None,
           "items": {}, "by_role": {"labor": 2.0, "finish": 3.0, "adhesive": 10.0}, "note": ""}


def _model():
    m = WorksheetModel(project_id="p")
    m.scope_items = [
        ScopeItem(id="s1", finish_tag="LVT-1", flooring_type=FlooringType.lvt, product_ref="pr1",
                  measure=Measure(area_sf=1000.0, perimeter_lf=300.0)),
        ScopeItem(id="s2", finish_tag="SV-1", flooring_type=FlooringType.sheet_vinyl,
                  measure=Measure(area_sf=500.0)),
        ScopeItem(id="s3", finish_tag="CPT-1", flooring_type=FlooringType.carpet,
                  measure=Measure(area_sf=400.0)),
    ]
    m.products = [ProductRef(id="pr1", role="finish", finish_tag="LVT-1",
                             name="Timberline Pro", manufacturer="Shaw")]
    m.estimate_lines = [
        EstimateLine(id="EL1", item="Luxury Vinyl Tile Labor", role="labor", unit="sq ft",
                     qty=1000.0, finish_tag="LVT-1", scope_item_ref="s1"),
        EstimateLine(id="EL2", item="LVT-1 Field Material", role="finish", unit="sq ft",
                     qty=1050.0, finish_tag="LVT-1", scope_item_ref="s1"),
        EstimateLine(id="EL3", item="SV-1 Field Material", role="finish", unit="sq ft",
                     qty=500.0, finish_tag="SV-1", scope_item_ref="s2", price_tbd=True),
        EstimateLine(id="EL4", item="CPT-1 Field Material", role="finish", unit="sy",
                     qty=45.0, finish_tag="CPT-1", scope_item_ref="s3", price_tbd=True),
        EstimateLine(id="EL5", item="Adhesive", role="adhesive", unit="pail",
                     qty=5.0, finish_tag="LVT-1", scope_item_ref="s1"),
        EstimateLine(id="EL6", item="Heat-weld rod", role="seam", unit="lf",
                     qty=None, needs_qty=True, finish_tag="SV-1", scope_item_ref="s2"),
        EstimateLine(id="EL7", item="Field material", role="finish", unit="sf",
                     qty=None, needs_qty=True, finish_tag="", scope_item_ref="s4"),
    ]
    # an untagged spec shell — must never reach a client document
    m.scope_items.append(ScopeItem(id="s4", finish_tag="", flooring_type=FlooringType.unknown))
    # a typed rep quote for SV-1 (a price); CPT-1 stays TBD.
    # pricing._norm keeps punctuation (lower + collapsed whitespace only) — the key
    # carries the hyphen, unlike bidsheet_export._norm which strips it.
    m.finish_price_overrides = {"sv-1 field material": 2.5}
    return m


def _ctx(settings=None):
    import pricing as pricing_mod
    priced = pricing_mod.price_model(_model(), PRICING)
    return px.build_context(_model(), {"name": "T", "gc": "GC Co"}, settings or {}, priced), priced


def test_totals_come_verbatim_from_price_model():
    ctx, priced = _ctx()
    assert ctx["totals"] == priced["totals"]


def test_client_document_hygiene():
    """What the GC must never see: untagged shell items, quantity-less dash rows, and
    extraction annotations in item names."""
    ctx, _ = _ctx()
    # the untagged shell is not a condition, not an inclusion, not a note
    assert all(c["tag"] for c in ctx["conditions"])
    assert not any(x.strip().startswith("—") for x in ctx["inclusions"])
    # needs-qty lines are OFF the tables, ON the notes — once, deduped
    assert not any(l.get("needs_qty") for l in ctx["labor_lines"] + ctx["material_lines"])
    assert sum("no measured quantity" in w for w in ctx["warnings"]) == 1
    assert any("Heat-weld rod" in w for w in ctx["warnings"])
    # the shell's own line never reaches the notes either
    assert not any("Field material" in w for w in ctx["warnings"])
    # annotation scrubbing
    assert px._client_item("LVT (Luxury Vinyl Tile) - product not scheduled") == "LVT (Luxury Vinyl Tile)"
    assert px._client_item("Carpet - product not scheduled ('CARPET AS SPECIFIED' but no spec found)") == "Carpet"
    assert px._client_item("6' roll (implied by transition detail label 'LVT/SHEET VINYL')") == "6' roll"
    assert px._client_item("Mapei ECO 373 sheet adhesive") == "Mapei ECO 373 sheet adhesive"


def test_lines_are_sell_level_and_sum_exactly():
    ctx, priced = _ctx()
    t = priced["totals"]
    labor_ext = [l["extended"] for l in ctx["labor_lines"] if l["extended"] is not None]
    mat_ext = [l["extended"] for l in ctx["material_lines"] if l["extended"] is not None]
    assert round(sum(labor_ext), 2) == t["labor_bid"]
    assert round(sum(mat_ext), 2) == t["hard_material_bid"]
    # 30% gross margin → every printed line sits ABOVE its cost twin (no cost leak)
    cost_by_id = {l["id"]: l["extended"] for l in priced["lines"]}
    for l in ctx["labor_lines"] + ctx["material_lines"]:
        if l["extended"] is not None and cost_by_id.get(l["id"]):
            assert l["extended"] > cost_by_id[l["id"]]


def test_no_allowance_label_on_a_price_and_tbd_warning():
    """owner 2026-10-20: "allowance is a format of pricing and it can vary ... not utilizing allowance next to it".
    A typed rep quote is a price (it prints in the itemized tables), never "Allowance: $x/sf" beside the product."""
    ctx, priced = _ctx()
    by_tag = {c["tag"]: c for c in ctx["conditions"]}
    assert by_tag["SV-1"]["allowance"] is None
    assert not any("allowance" in str(c.get("allowance") or "").lower() for c in ctx["conditions"])
    # no quote at all → stated as pending, and flagged in the notes
    assert by_tag["CPT-1"]["allowance"] == "Selection pending — not in the total"
    assert any("CPT-1" in w for w in ctx["warnings"])
    # the scheduled product prints as the product, not an allowance
    assert by_tag["LVT-1"]["product"] == "Shaw Timberline Pro"
    assert by_tag["LVT-1"]["allowance"] is None
    assert "1,000 SF" in by_tag["LVT-1"]["quantities"]


def test_exclusions_fall_back_to_company_standards_and_expiration_defaults():
    ctx, _ = _ctx(settings={"standard_exclusions": ["Hazmat — by others"],
                            "proposal_valid_days": 10, "warranty_text": "One year."})
    assert ctx["exclusions"] == ["Hazmat — by others"]
    assert ctx["warranty"] == "One year."
    assert ctx["expiration"] == (date.today() + timedelta(days=10)).isoformat()
    # inclusions with no model list seed from the live scope — only what the price carries (audit #5): SV-1 is priced,
    # LVT-1 has no price on file and CPT-1's selection is pending, so neither reads as included work
    text = {c["tag"]: c["scope_text"] for c in ctx["conditions"]}
    assert text["SV-1"] in ctx["inclusions"]
    assert text["LVT-1"] not in ctx["inclusions"] and text["CPT-1"] not in ctx["inclusions"]


def test_render_html_holds_the_form_and_the_total():
    ctx, priced = _ctx(settings=settings_mod.DEFAULTS)
    html = px.render_html(ctx)
    assert "BID SUBMITTAL FORM" in html
    assert f'{priced["totals"]["bid_total"]:,.2f}' in html
    assert "Materials &amp; Quantities" in html
    assert "Expiration date of bid proposal" in html
    # a new tenant has no warranty language of its own yet — no empty Warranty heading
    assert "Warranty" not in html
    ctx, _ = _ctx(settings={**settings_mod.DEFAULTS, "warranty_text": "One year, labor and material."})
    html = px.render_html(ctx)
    assert "<h2>Warranty</h2>" in html and "One year, labor and material." in html


def test_settings_new_keys_survive_update():
    # _NUMERIC derives by exclusion — a new string/list key missing from _NON_NUMERIC
    # is float()-coerced and SILENTLY DROPPED. Pin every proposal key's round-trip.
    s = settings_mod.update_settings(company_name="Acme Flooring",
                                     company_contact="Pat Manager",
                                     warranty_text="W.",
                                     standard_exclusions=["A", " ", "B"],
                                     standard_inclusions=["I1"],
                                     proposal_valid_days=45)
    assert s["company_name"] == "Acme Flooring"
    assert s["company_contact"] == "Pat Manager"
    assert s["warranty_text"] == "W."
    assert s["standard_exclusions"] == ["A", "B"]
    assert s["standard_inclusions"] == ["I1"]
    assert s["proposal_valid_days"] == 45.0
    assert settings_mod.get_settings()["standard_exclusions"] == ["A", "B"]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    (tmp_path / "projects").mkdir()
    return TestClient(main.app)


def test_proposal_endpoint_html(client):
    from modules.estimator_guide import pipeline
    rec = store.create_project("Sample Office Building", gc="Northside Builders")
    pipeline.save_model(rec["id"], _model())
    r = client.get(f"/api/projects/{rec['id']}/proposal?format=html")
    assert r.status_code == 200
    assert "BID SUBMITTAL FORM" in r.text
    assert "Northside Builders" in r.text
    assert client.get("/api/projects/nope/proposal?format=html").status_code == 404


# ── the "To:" block and the signature ────────────────────────────────────────
# A Bid Submittal Form addresses a PERSON at a company, and it is signed by the
# estimator who sent it. A bare company name and a generic "Representative" line
# leave the GC's office chasing both.

def _addressed_ctx(record_extra, settings=None):
    import pricing as pricing_mod
    rec = {"name": "T", "gc": "GC Co", **record_extra}
    priced = pricing_mod.price_model(_model(), PRICING)
    return px.build_context(_model(), rec, settings or {}, priced)


def test_the_gc_block_carries_the_whole_contact():
    ctx = _addressed_ctx({"gc_attn": "Jordan Example", "gc_address": "100 Main St",
                          "gc_email": "jordan@gc.example", "gc_phone": "(555) 010-2222"})
    assert ctx["gc"] == {"name": "GC Co", "attn": "Jordan Example",
                         "address": "100 Main St", "email": "jordan@gc.example",
                         "phone": "(555) 010-2222"}
    html = px.render_html(ctx)
    for want in ("GC Co", "Attn: Jordan Example", "100 Main St",
                 "(555) 010-2222 · jordan@gc.example"):
        assert want in html, want


def test_a_blank_contact_line_is_left_out_not_printed_empty():
    """An "Attn:" with nothing after it reads as a field somebody forgot, on the one
    page the GC actually reads."""
    html = px.render_html(_addressed_ctx({}))
    assert "Attn:" not in html


def test_the_estimator_who_sends_it_signs_it():
    ctx = _addressed_ctx({"estimator": "Sam Estimator"},
                         {"company_name": "Acme Flooring", "company_contact": "Pat Manager"})
    assert ctx["submitter"] == "Sam Estimator"
    html = px.render_html(ctx)
    assert "Sam Estimator · Acme Flooring · Date" in html        # signature line
    assert "Prepared by Sam Estimator, Acme Flooring" in html    # footer
    assert "Pat Manager" not in html                             # not the company default


def test_no_estimator_falls_back_to_the_company_representative():
    """Never to nobody — every proposal before this printed the settings value, and a
    signature block with no name on it is worse than a generic one."""
    ctx = _addressed_ctx({}, {"company_name": "Acme", "company_contact": "Pat Manager"})
    assert ctx["submitter"] == "Pat Manager"
    assert "Pat Manager · Acme · Date" in px.render_html(ctx)


def test_placeholder_banner_names_the_exact_unpriced_lines_and_clears_when_priced():
    import copy
    ctx,priced=_ctx()
    priced=copy.deepcopy(priced)
    priced['lines'][0].update(matched_by='stub',item='Fictional <quoted> line')
    priced['stub_lines']=1
    ctx=px.build_context(_model(),{}, {},priced)
    assert ctx['placeholder_lines']==['LVT-1: Fictional <quoted> line']
    banner=px.template_fields(ctx)['draft_banner']
    assert 'Fictional &lt;quoted&gt; line' in banner.html
    assert any('Placeholder-priced lines: LVT-1' in row for row in ctx['warnings'])
    priced['lines'][0]['matched_by']='override';priced['stub_lines']=0
    ctx=px.build_context(_model(),{}, {},priced)
    assert not ctx['stub'] and not ctx['placeholder_lines']
    assert 'placeholder pricing' not in px.template_fields(ctx)['draft_banner'].html


@pytest.mark.parametrize('needs_qty', [True, False])
def test_proposal_names_holds_beyond_the_first_four(needs_qty):
    import pricing
    model = _model()
    names = [f'Fictional unresolved component {i}' for i in range(7)]
    model.estimate_lines.extend(EstimateLine(id=f'hold-{i}', item=name, role='trim', unit='lf',
        qty=None if needs_qty else 1, needs_qty=needs_qty, finish_tag='LVT-1', scope_item_ref='s1')
        for i, name in enumerate(names))
    priced = pricing.price_model(model, PRICING)
    context = px.build_context(model, {'name':'Fictional'}, {}, priced)
    warnings = ' '.join(context['warnings'])
    for name in names:
        assert name in warnings
    assert 'Additional unmeasured items' in warnings if needs_qty else 'Additional unpriced items' in warnings
    html = px.render_html(context)
    assert names[-1] in html


def test_quantities_round_half_up_not_half_even():
    """A measured 100.5 SF printed as "100" (format() rounds half to even): the page rounds half up everywhere else. A
    quantity prints to the hundredth a line is priced on (W10 e: "558" beside an amount priced on 558.35), so the half-up
    rounding is at the hundredth; a whole quantity prints whole."""
    assert px._qty(100.5, unit="sf") == "100.50"
    assert px._qty(100.125, unit="sf") == "100.13"
    assert px._qty(100.135, unit="sf") == "100.14"
    assert px._qty(0.005, unit="sf") == "0.01"
    assert px._qty(1234.565, unit="sf") == "1,234.57"
    assert px._qty(1235.0, unit="sf") == "1,235"
    assert px._qty(100.125, precise=True, unit="sf") == "100.13"
    assert px._qty(4.0, unit="EA") == "4"
    assert px._qty(None) == "—"


def test_measured_quantities_line_rounds_half_up():
    si = ScopeItem(id="sx", finish_tag="T-1", flooring_type=FlooringType.lvt, measure=Measure(area_sf=100.125, perimeter_lf=2.5))
    assert px._measures(si) == "100.13 SF · 2.50 LF perimeter"
    si = ScopeItem(id="sy", finish_tag="T-2", flooring_type=FlooringType.lvt, measure=Measure(area_sf=100.0, perimeter_lf=40.0))
    assert px._measures(si) == "100 SF · 40 LF perimeter"


def test_client_copy_never_prints_the_lvt_code():
    """Novice pass 2026-11-21: a canvas condition (no product, no trade) of flooring type LVT printed "FLR-2 lvt" and
    "Division 9 flooring — lvt." — an internal code. The client reads the condition's own name (or the words)."""
    import pricing as pricing_mod
    m = WorksheetModel(project_id="p")
    m.scope_items = [ScopeItem(id="s1", finish_tag="FLR-2", flooring_type=FlooringType.lvt, measure=Measure(area_sf=1000.0))]
    m.estimate_lines = [EstimateLine(id="EL1", item="Luxury vinyl tile", role="finish", unit="sf", qty=1070.0,
                                     finish_tag="FLR-2", scope_item_ref="s1")]
    priced = pricing_mod.price_model(m, PRICING)
    ctx = px.build_context(m, {"name": "T", "gc": "GC Co"}, {}, priced)
    cond = next(c for c in ctx["conditions"] if c["tag"] == "FLR-2")
    assert cond["scope_text"] == "Luxury vinyl tile"
    assert "lvt" not in ctx["scope_line"].lower().split() and "lvt" not in cond["scope_text"].lower().split()
    assert all("lvt" not in str(x).lower().split() for x in ctx["inclusions"])
