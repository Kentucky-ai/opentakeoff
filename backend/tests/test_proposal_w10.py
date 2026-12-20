"""Proposal retest W10 (testers on build 90d2dcfa9): the client copy's quantities, names and the PDF page. Fictional data
only."""
import re

import pytest

import pricing as pricing_mod
import proposal_export as px
from modules.estimator_guide.model import EstimateLine, Measure, ScopeItem, WorksheetModel
from test_proposal_client_copy_retest import _leave_out
from test_proposal_reconciliation import PRICING

RECORD = {"name": "Fictional clinic", "work_packages": [
    {"id": "general", "trade": "general", "label": "General"}, {"id": "doors", "trade": "doors", "label": "Doors"},
    {"id": "flooring", "trade": "flooring", "label": "Flooring"}]}
SETTINGS = {"trades_in_scope": ["flooring", "doors"]}


def _ctx(model):
    return px.build_context(model, RECORD, SETTINGS, pricing_mod.price_model(model, PRICING))


def _client_html(ctx):
    return px.render_html({**ctx, "mode": "client"})


def _quantities(html):
    return html.split("blk-materials_table")[1].split("</table>")[0]


def _cells(table):
    rows = [[re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", row)]
            for row in re.findall(r"<tr[^>]*>(.*?)</tr>", table)]
    return [r for r in rows if r]


# ── c) two "General / General" rows; "General — by others" ─────────────────────────────────────────────────────────

def _general_model():
    """Two schedule conditions in the General package that nothing names (their lines carry only their tags), beside a
    named carpet."""
    m = WorksheetModel(project_id="w10-general")
    m.scope_items = [
        ScopeItem(id="cpt", finish_tag="CPT-1", flooring_type="carpet_tile", work_package_id="flooring", measure=Measure(area_sf=300.0)),
        ScopeItem(id="g1", finish_tag="GEN-1", trade="general", work_package_id="general", measure=Measure(count=2)),
        ScopeItem(id="g2", finish_tag="GEN-2", trade="general", work_package_id="general", measure=Measure(count=5)),
    ]
    m.estimate_lines = [
        EstimateLine(id="cpt-m", item="Carpet tile", role="finish", unit="sf", qty=300, finish_tag="CPT-1", scope_item_ref="cpt"),
        EstimateLine(id="g1-m", item="GEN-1", role="finish", unit="ea", qty=2, finish_tag="GEN-1", scope_item_ref="g1"),
        EstimateLine(id="g2-m", item="GEN-2", role="finish", unit="ea", qty=5, finish_tag="GEN-2", scope_item_ref="g2"),
    ]
    m.finish_price_overrides = {"carpet tile": 3.0, "gen-1": 10.0, "gen-2": 20.0}
    return m


def test_a_group_name_is_never_an_item_in_materials_and_quantities():
    """W10 c: the client Materials table printed two rows "General | General" (the General package's label as both the
    item and its type) for two conditions nothing names."""
    ctx = _ctx(_general_model())
    rows = _cells(_quantities(_client_html(ctx)))
    assert rows and rows[0][0] == "Carpet tile", rows
    assert not [r for r in rows if "General" in r], rows
    assert not [r for r in rows if not r[0]], rows          # and never a row with no item


def test_a_left_out_condition_nothing_names_is_not_excluded_as_general():
    """W10 c: after the unpriced lines were left out, the exclusion read "General — by others"."""
    ctx = _ctx(_leave_out(_general_model(), "g1-m", "g2-m"))
    assert not [x for x in ctx["exclusions"] if x.startswith("General")], ctx["exclusions"]
    rows = _cells(_quantities(_client_html(ctx)))
    assert not [r for r in rows if "General" in r], rows
    # the pre-flight still names both, by tag, for the estimator
    unnamed = next(i for i in ctx["issues"] if i["key"] == "unnamed_scope")
    assert {"GEN-1", "GEN-2"} <= set(unnamed["items"]), unnamed


# ── d) a door with no name: a blank row of 3 EA ─────────────────────────────────────────────────────────────────────

def test_a_condition_nothing_names_prints_no_blank_row():
    """W10 d: Materials & Quantities printed a row with no item and no type for a door counted 3 EA (a schedule tag on no
    trade, no schedule words). The client copy names no condition it cannot name: the pre-flight lists it instead."""
    m = _general_model()
    m.scope_items.append(ScopeItem(id="d3", finish_tag="D3", work_package_id="doors", measure=Measure(count=3)))
    m.estimate_lines.append(EstimateLine(id="d3-m", item="D3", role="finish", unit="ea", qty=3, finish_tag="D3",
                                         scope_item_ref="d3"))
    m.finish_price_overrides["d3"] = 250.0
    ctx = _ctx(m)
    rows = _cells(_quantities(_client_html(ctx)))
    assert not [r for r in rows if not r[0]], rows
    unnamed = next(i for i in ctx["issues"] if i["key"] == "unnamed_scope")
    assert "D3" in unnamed["items"], unnamed
    # the Internal draft keeps every condition, by its tag, for the estimator
    internal = _cells(_quantities(px.render_html({**ctx, "mode": "internal"})))
    assert any(r[0].startswith("D3") for r in internal), internal


# ── e) 558 SF printed beside an amount priced on 558.35 ─────────────────────────────────────────────────────────────

def _fraction_model():
    m = WorksheetModel(project_id="w10-qty", labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0, freight_rate_pct=0)
    m.scope_items = [ScopeItem(id="cpt", finish_tag="CPT-1", flooring_type="carpet_tile", work_package_id="flooring",
                               measure=Measure(area_sf=558.35))]
    m.estimate_lines = [EstimateLine(id="cpt-m", item="Carpet tile", role="finish", unit="sf", qty=558.35,
                                     finish_tag="CPT-1", scope_item_ref="cpt")]
    m.finish_price_overrides = {"carpet tile": 2.0}
    return m


def _itemized(html):
    return html.split("blk-itemized_table")[1].split("</table>")[0]


def test_a_quantity_prints_at_the_precision_its_amount_is_priced_on():
    """W10 e: the itemized line printed "558 SF" while its amount, $1,116.70, is 558.35 × $2.00 (the owner's rule: a line
    is priced on its printed two-decimal quantity). The quantity prints as 558.35, in the itemized lines and the
    quantities schedule; a whole quantity still prints whole."""
    ctx = _ctx(_fraction_model())
    assert ctx["material_lines"][0]["extended"] == 1116.70
    html = _client_html(ctx)
    row = _cells(_itemized(html))[0]
    assert row[1] == "558.35" and row[-1] == "$1,116.70", row
    assert "558.35 SF" in _quantities(html), _quantities(html)
    # with unit prices the quantity, its price and its amount agree to the cent
    priced = px.render_html({**ctx, "mode": "client", "record_layout": {"detail": "itemized_units"}})
    row = _cells(_itemized(priced))[0]
    assert row[1] == "558.35" and row[3] == "$2.00" and row[4] == "$1,116.70", row
    # whole quantities stay whole
    assert px._qty(500.0) == "500" and px._qty(4, unit="EA") == "4" and px._qty(558.349) == "558.35"


# ── g) how long a proposal is valid: 0, 45.5 and 1,000,000 were accepted, -5 was dropped with no word ──────────────

@pytest.mark.parametrize("bad", [0, 45.5, 1_000_000, -5, "abc", 366])
def test_proposal_validity_is_a_whole_number_of_days_from_1_to_365(bad):
    import settings
    from fastapi.testclient import TestClient
    from main import app
    client = TestClient(app)
    assert client.post("/api/settings", json={"proposal_valid_days": 45}).status_code == 200
    r = client.post("/api/settings", json={"proposal_valid_days": bad})
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "invalid_fields" and detail["fields"]["proposal_valid_days"] == settings.VALID_DAYS_MESSAGE
    assert settings.get_settings()["proposal_valid_days"] == 45, "nothing saved"
    # another caller of update_settings (an import, the assistant) keeps the saved value too
    assert settings.update_settings(proposal_valid_days=bad)["proposal_valid_days"] == 45


@pytest.mark.parametrize("good", [1, 30, 365, "60", 90.0])
def test_a_whole_number_of_days_saves(good):
    import settings
    from fastapi.testclient import TestClient
    from main import app
    r = TestClient(app).post("/api/settings", json={"proposal_valid_days": good})
    assert r.status_code == 200, r.text
    assert settings.get_settings()["proposal_valid_days"] == int(float(good))
