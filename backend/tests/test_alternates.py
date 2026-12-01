"""Bid alternates — priced separately, never in the base bid.

The GC asks for alternates on its own numbering ("ALT 1: glue-down in lieu of stretch-in",
"VE-2: 12 mil plank"), and without them an alternate could only be faked as a blank-rate
add-on that joined the base the moment a rate was typed. The cases (fictional numbers):

  * ALT 1 add — floor scrape + primer as add-ons that exist only in the alternate
  * R1 deduct — the MEN 82.63 + WOMEN 89.62 SF bathrooms and 8.09 LF of TR-1 as a
    deduct on shapes that stay in the base
  * LVP VE — the spec plank + its adhesive swapped for two value-engineered planks + another
    adhesive (Alt 1, Alt 2) on the same 105,325 SF, 129 → 103 pails
  * area add — a restroom finish drawn ONLY as Alternate 1

The invariant under every one of them: the base bid total is identical, to the cent, to the
same job with no alternates at all.
"""
import json
import tempfile

import openpyxl
import pytest
from fastapi.testclient import TestClient

import bidsheet_export as bx
import config
import main
import pricing as pricing_mod
import proposal_export as px
import store
from modules.estimator_guide import alternates as alt_mod
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines import takeoff
from modules.estimator_guide.model import (
    AlternateMeasure, BidAlternate, BuildupComponent, EstimateAddon, FlooringType, Measure, ScopeItem,
    WorksheetModel,
)
from modules.estimator_guide.pipeline import _dispatch_decision

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}


def _priced(model, pricing=None):
    takeoff.run_takeoff(model)
    return pricing_mod.price_model(model, pricing or dict(pricing_mod.STUB))


def _by_label(priced) -> dict:
    return {a["label"]: a for a in priced["alternates"]}


# ── the decision log ─────────────────────────────────────────────────────────

def test_registry_add_update_delete_replay_by_id():
    m = WorksheetModel(project_id="p")
    _dispatch_decision(m, {"target": "alternate_add", "id": "alt-1", "fields": {
        "label": "ALT 1", "description": "Floor scrape, ECO Prim Grip, glue-down", "kind": "add"}})
    _dispatch_decision(m, {"target": "alternate_add", "id": "alt-1", "fields": {"label": "ALT 1"}})
    assert [a.id for a in m.alternates] == ["alt-1"]               # replay is idempotent
    _dispatch_decision(m, {"target": "alternate_update", "id": "alt-1", "fields": {"kind": "DEDUCT"}})
    assert m.alternates[0].kind == "deduct" and m.alternates[0].description.startswith("Floor scrape")
    _dispatch_decision(m, {"target": "alternate_update", "id": "alt-1", "fields": {"kind": "sideways"}})
    assert m.alternates[0].kind == "add"                           # only the two words the form has
    _dispatch_decision(m, {"target": "alternate_update", "id": "ghost", "fields": {"label": "x"}})
    assert len(m.alternates) == 1                                  # patching a gone one is a no-op
    _dispatch_decision(m, {"target": "alternate_delete", "id": "alt-1", "fields": {}})
    assert m.alternates == []


def test_addon_membership_rides_the_addon_decisions():
    m = WorksheetModel(project_id="p")
    _dispatch_decision(m, {"target": "addon_add", "id": "ad-1", "fields": {"name": "Floor scrape", "alternate": "alt-1"}})
    assert m.addons[0].alternate == "alt-1"
    _dispatch_decision(m, {"target": "addon_update", "id": "ad-1", "fields": {"alternate": "", "deduct_alternates": "alt-2, alt-3"}})
    assert m.addons[0].alternate == "" and m.addons[0].deduct_alternates == ["alt-2", "alt-3"]
    _dispatch_decision(m, {"target": "addon_update", "id": "ad-1", "fields": {"unit_cost": 1.25}})
    assert m.addons[0].deduct_alternates == ["alt-2", "alt-3"]     # a rate edit never blanks membership


def test_mint_and_resolve_ids_from_the_gc_label():
    assert alt_mod.mint_alternate_id("ALT 1", []) == "alt-1"
    assert alt_mod.mint_alternate_id("ALT 1", ["alt-1"]) == "alt-1-2"
    assert alt_mod.mint_alternate_id("VE Option 2", []) == "alt-ve-option-2"
    m = WorksheetModel(project_id="p", alternates=[BidAlternate(id="alt-1", label="ALT 1")])
    assert alt_mod.resolve_alternate(m, "alt-1") == "alt-1"
    assert alt_mod.resolve_alternate(m, "  alt 1 ") == "alt-1"      # the GC's label, any case/spacing
    assert alt_mod.resolve_alternate(m, "ALT 2") is None


def test_scenario_membership_rule():
    assert alt_mod.in_scenario("", [], None) and alt_mod.in_scenario("", [], "alt-1")
    assert not alt_mod.in_scenario("alt-1", [], None)              # an alternate's own item is never base
    assert alt_mod.in_scenario("alt-1", [], "alt-1") and not alt_mod.in_scenario("alt-1", [], "alt-2")
    assert alt_mod.in_scenario("", ["alt-1"], None)                # a deducted item IS base
    assert not alt_mod.in_scenario("", ["alt-1"], "alt-1") and alt_mod.in_scenario("", ["alt-1"], "alt-2")
    # a shape's own add wins; deducts union with its condition's
    assert alt_mod.shape_membership({"alternate": "alt-2"}, {"deduct_alternates": ["alt-1"]}) == ("alt-2", [])
    assert alt_mod.shape_membership({"deduct_alternates": ["alt-2"]}, {"deduct_alternates": ["alt-1"]}) == ("", ["alt-1", "alt-2"])
    assert alt_mod.shape_membership({}, {"alternate": "alt-1"}) == ("alt-1", [])


# ── ALT 1 add: add-ons that exist only in the alternate ─────────────────────

def _maple(rates=True):
    """The base carries a demo add-on; ALT 1 is a floor scrape + primer. As first bid the
    alternate's add-ons are UNRATED (no scrape rate yet) — `rates` types illustrative ones
    for the arithmetic."""
    m = WorksheetModel(project_id="maple", labor_margin_pct=30, material_margin_pct=30,
                       tax_rate_pct=6, freight_rate_pct=2,
                       alternates=[BidAlternate(id="alt-1", label="ALT 1", kind="add",
                                                description="Floor scrape, primer, glue-down")])
    m.addons = [
        EstimateAddon(id="addon-carpet-demo", name="Demo existing carpet & haul-off", qty=358, unit="sy",
                      unit_cost=4.5, section="labor"),
        EstimateAddon(id="addon-alt1-scrape", name="ALTERNATE 1 — Floor scrape", qty=3219, unit="sf",
                      unit_cost=0.75 if rates else None, section="labor", alternate="alt-1"),
        EstimateAddon(id="addon-alt1-primgrip", name="ALTERNATE 1 — Acme Grip Primer", qty=11, unit="ea",
                      unit_cost=40.0 if rates else None, section="material", alternate="alt-1"),
    ]
    return m


def test_alt1_addons_are_priced_separately_and_the_base_never_moves():
    with_alt = _priced(_maple())
    bare = _maple()
    bare.addons = bare.addons[:1]
    bare.alternates = []
    base = _priced(bare)
    # the base bid is the job with no alternate at all, to the cent
    assert with_alt["totals"]["bid_total"] == base["totals"]["bid_total"]
    assert [l["item"] for l in with_alt["lines"]] == ["Demo existing carpet & haul-off"]
    a = _by_label(with_alt)["ALT 1"]
    # by hand: labor 3,219 × 0.75 = 2,414.25 → ÷0.7 = 3,448.93
    #          material 11 × 40 = 440 → ×1.02 freight = 448.80 → ÷0.7 = 641.14 → +6% tax 38.47
    labor_bid = 2414.25 / 0.7
    mat_bid = 440 * 1.02 / 0.7
    assert a["total"] == pytest.approx(round(labor_bid + mat_bid + mat_bid * 0.06, 2), abs=0.01)
    assert a["total"] == pytest.approx(4128.54, abs=0.01)
    assert a["sign"] == "add" and a["notes"] == []
    assert {l["item"]: l["delta_cost"] for l in a["lines"]} == {
        "ALTERNATE 1 — Floor scrape": 2414.25, "ALTERNATE 1 — Acme Grip Primer": 440.0}


def test_alt1_with_blank_rates_is_a_question_not_a_zero():
    a = _by_label(_priced(_maple(rates=False)))["ALT 1"]
    assert a["total"] == 0 and a["unpriced"] == 2
    assert any("no price" in n for n in a["notes"])


# ── LVP VE: substitution alternates on the same area ───────────────────────

_NET = 93208.0            # net installed LVP-01/02/03 field, SF
_FIELD = 105325.0         # RFQ order total (net + 8% waste + 5% attic), SF
A1_TOTAL = -180887.46     # Alt 1 at sell, as the proposal prints it


def _office():
    """The base is the spec'd plank set down with Adhesive 800 (800 SF/pail); Alt 1 = a 20 mil
    VE plank + Adhesive 1000 (1,000 SF/pail); Alt 2 = a 12 mil VE plank + Adhesive 1000.
    Adhesive is figured on net + 10%. Prices are fictional, carried as this project's price
    overrides."""
    rows = [
        BuildupComponent(key="f", item="Sample Spec Plank LVT", role="finish", unit="sf", basis="manual",
                         basis_qty=_FIELD, deduct_alternates=["alt-1", "alt-2"]),
        BuildupComponent(key="a", item="Sample Adhesive 800 (4-gal pail)", role="adhesive", unit="pail", coverage=800,
                         waste_pct=0.10, deduct_alternates=["alt-1", "alt-2"]),
        BuildupComponent(key="f1", item="Example Grove Plank 20 mil (EG-20)", role="finish", unit="sf",
                         basis="manual", basis_qty=_FIELD, alternate="alt-1"),
        BuildupComponent(key="e1", item="Acme Adhesive 1000 (4-gal pail)", role="adhesive", unit="pail",
                         coverage=1000, waste_pct=0.10, alternate="alt-1"),
        BuildupComponent(key="f2", item="Example Lite Plank 9x48 12 mil", role="finish", unit="sf",
                         basis="manual", basis_qty=_FIELD, alternate="alt-2"),
        BuildupComponent(key="e2", item="Acme Adhesive 1000 (4-gal pail)", role="adhesive", unit="pail",
                         coverage=1000, waste_pct=0.10, alternate="alt-2"),
        BuildupComponent(key="l", item="LVT Labor", role="labor", unit="sf"),
    ]
    m = WorksheetModel(project_id="office", labor_margin_pct=33.3333, material_margin_pct=33.3333,
                       tax_rate_pct=6, freight_rate_pct=2,
                       alternates=[BidAlternate(id="alt-1", label="Alternate 1 (VE)", kind="deduct",
                                                description="Example Grove Plank 20 mil + Acme Adhesive 1000"),
                                   BidAlternate(id="alt-2", label="Alternate 2 (VE)", kind="deduct",
                                                description="Example Lite Plank 12 mil + Acme Adhesive 1000")],
                       scope_items=[ScopeItem(id="SI-lvp", finish_tag="LVP-01", flooring_type=FlooringType.lvt,
                                              measure=Measure(area_sf=_NET), buildup=rows)])
    takeoff.run_takeoff(m)
    base_finish = next(l.item for l in m.estimate_lines if l.role == "finish")
    feed = {"source": "test", "stub": False, "flat": None, "by_role": {}, "items": {
        pricing_mod._norm(base_finish): 3.00,
        "sample adhesive 800 (4-gal pail)": 120.0,
        "example grove plank 20 mil (eg-20)": 2.00,
        "example lite plank 9x48 12 mil": 1.00,
        "acme adhesive 1000 (4-gal pail)": 90.00,
        "lvt labor": 1.0,
    }}
    return m, feed


def test_lvp_ve_deducts_match_the_hand_figures_to_the_cent():
    m, feed = _office()
    out = pricing_mod.price_model(m, feed)
    base_lines = {l["item"]: l for l in out["lines"]}
    # the base is ONLY the spec set: no VE product and no ECO 399 anywhere in it
    assert base_lines["Sample Adhesive 800 (4-gal pail)"]["qty"] == 129              # 93,208 × 1.10 ÷ 800 → 129
    assert not any("Grove" in i or "Lite Plank" in i or "Adhesive 1000" in i for i in base_lines)
    alts = _by_label(out)
    a1, a2 = alts["Alternate 1 (VE)"], alts["Alternate 2 (VE)"]
    # at COST, exactly the hand figures: 105,325 SF × (2.00 − 3.00) + (103 × 90 − 129 × 120)
    assert a1["delta"]["material_cost"] == -111535.00
    assert a2["delta"]["material_cost"] == -216860.00
    pails = {l["item"]: (l["base_qty"], l["alt_qty"]) for l in a1["lines"] if l["unit"] == "pail"}
    assert pails == {"Sample Adhesive 800 (4-gal pail)": (129.0, 0.0), "Acme Adhesive 1000 (4-gal pail)": (0.0, 103.0)}
    # at SELL: freight 2% rides inside material, ×1.5, then 6% tax — the proposal's ruler.
    # −111,535 × 1.02 × 1.5 × 1.06 = −180,887.463; the amount is the difference of the two
    # PRINTED totals (each rounded to the cent), so base + alternate = the accepted bid exactly
    assert a1["total"] == A1_TOTAL
    assert a1["total"] == pytest.approx(-111535.00 * 1.02 * 1.5 * 1.06, abs=0.011)
    assert a1["sign"] == "deduct" and a1["kind"] == "deduct" and a1["notes"] == []
    # labor is untouched by a product swap
    assert a1["delta"]["labor_cost"] == 0


def test_ve_base_equals_the_job_with_no_alternates():
    m, feed = _office()
    with_alts = pricing_mod.price_model(m, feed)["totals"]["bid_total"]
    for si in m.scope_items:
        si.buildup = [b for b in si.buildup if not b.alternate]
        for b in si.buildup:
            b.deduct_alternates = []
    m.alternates = []
    takeoff.run_takeoff(m)
    assert pricing_mod.price_model(m, feed)["totals"]["bid_total"] == with_alts


def test_an_alternate_finish_row_prices_under_its_own_name_not_the_spec():
    m, feed = _office()
    s = alt_mod.scenario_model(m, "alt-1")
    takeoff.run_takeoff(s, scenario="alt-1")
    fin = [l for l in s.estimate_lines if l.role == "finish"]
    assert [l.item for l in fin] == ["Example Grove Plank 20 mil (EG-20)"]
    assert fin[0].alternate == "alt-1" and not fin[0].price_tbd


def test_a_kind_that_disagrees_with_its_sign_is_flagged_not_flipped():
    m, feed = _office()
    m.alternates[0].kind = "add"
    a = _by_label(pricing_mod.price_model(m, feed))["Alternate 1 (VE)"]
    assert a["sign"] == "deduct" and a["total"] < 0
    assert any("entered as ADD but it prices as DEDUCT" in n for n in a["notes"])


def test_an_alternate_with_nothing_assigned_prices_zero_and_says_so():
    m = _maple()
    m.alternates.append(BidAlternate(id="alt-2", label="ALT 2", kind="deduct"))
    a = _by_label(_priced(m))["ALT 2"]
    assert a["total"] == 0 and a["lines"] == []
    assert any("nothing is assigned" in n for n in a["notes"])


def test_a_member_naming_an_unlisted_alternate_is_priced_and_flagged():
    m = _maple()
    m.alternates = []
    a = _by_label(_priced(m))["alt-1"]
    assert not a["registered"] and a["total"] > 0
    assert any("not in the Alternates list" in n for n in a["notes"])


def test_no_alternates_is_the_old_result_plus_an_empty_list():
    m = _maple()
    m.addons = m.addons[:1]
    m.alternates = []
    out = _priced(m)
    assert out["alternates"] == [] and [l["item"] for l in out["lines"]] == ["Demo existing carpet & haul-off"]


# ── the canvas commit: area deduct (R1) + area add ─────────────────────────

@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Cedar Office"}))
    m = WorksheetModel(project_id="p1", labor_margin_pct=33.3333, material_margin_pct=33.3333,
                       tax_rate_pct=6, freight_rate_pct=2,
                       alternates=[BidAlternate(id="alt-r1", label="R1", kind="deduct", description="Bathroom deduct"),
                                   BidAlternate(id="alt-1", label="Alternate 1", kind="add", description="Restrooms")])
    (tmp_path / "p1" / "model.json").write_text(json.dumps(m.model_dump(by_alias=True)))
    return TestClient(main.app), tmp_path


_LVP_BU = [{"key": "f", "item": "LVP-1 field", "role": "finish", "unit": "sf", "waste_pct": 0.10},
           {"key": "g", "item": "LVP adhesive (4-gal pail)", "role": "adhesive", "unit": "pail", "coverage": 1000},
           {"key": "l", "item": "LVT Labor", "role": "labor", "unit": "sf"}]


def _r1_doc(deduct=True):
    """R1: MEN 82.63 + WOMEN 89.62 = 172.25 SF of LVP-1 and 8.09 LF
    of TR-1 come out; the hallway stays. `deduct=False` is the same doc with no alternates."""
    ded = {"deduct_alternates": ["alt-r1"]} if deduct else {}
    return {
        "conditions": [
            {"id": "c-lvp", "finish_tag": "LVP-1", "flooring_type": "lvt", "buildup": _LVP_BU},
            {"id": "c-tr", "finish_tag": "TR-1", "flooring_type": "transition",
             "buildup": [{"key": "t", "item": "TR-1 transition", "role": "transition", "unit": "lf", "basis": "perimeter_lf"}]},
        ],
        "shapes": [
            {"id": "hall", "condition_id": "c-lvp", "measure_role": "floor_area", "computed": {"area_sf": 538.67}},
            {"id": "open", "condition_id": "c-lvp", "measure_role": "floor_area", "computed": {"area_sf": 1950.0}},
            {"id": "men", "condition_id": "c-lvp", "measure_role": "floor_area", "computed": {"area_sf": 82.63}, **ded},
            {"id": "women", "condition_id": "c-lvp", "measure_role": "floor_area", "computed": {"area_sf": 89.62}, **ded},
            {"id": "tr-hall", "condition_id": "c-tr", "measure_role": "linear", "computed": {"perimeter_lf": 30.0}},
            {"id": "tr-rr", "condition_id": "c-tr", "measure_role": "linear", "computed": {"perimeter_lf": 8.09}, **ded},
        ],
    }


def _commit(client, doc):
    rev = client.get("/api/projects/p1/canvas/annotations/rev").json().get("rev")
    body = dict(doc, base_rev=rev) if rev else doc
    r = client.put("/api/projects/p1/canvas/annotations", json=body)
    assert r.status_code == 200, r.text
    r = client.post("/api/projects/p1/canvas/commit")
    assert r.status_code == 200, r.text
    return r.json()


def test_r1_deduct_leaves_the_base_measure_and_bid_untouched(ws):
    c, _ = ws
    _commit(c, _r1_doc(deduct=False))
    plain = pipeline.load_model("p1")
    plain_bid = pricing_mod.price_model(plain, dict(pricing_mod.STUB))["totals"]["bid_total"]
    res = _commit(c, _r1_doc(deduct=True))
    m = pipeline.load_model("p1")
    by = {s.finish_tag: s for s in m.scope_items}
    # the base measure is the whole floor, bathrooms included — a deduct is base scope
    assert by["LVP-1"].measure.area_sf == round(538.67 + 1950 + 82.63 + 89.62, 2) == 2660.92
    assert by["TR-1"].measure.perimeter_lf == 38.09
    # and the R1 scenario is the floor without them
    am = {s.finish_tag: s.alternate_measures for s in m.scope_items}
    assert [(a.alternate, a.area_sf) for a in am["LVP-1"]] == [("alt-r1", 2488.67)]
    assert [(a.alternate, a.perimeter_lf) for a in am["TR-1"]] == [("alt-r1", 30.0)]
    assert res["alternates"][0]["alternate"] == "alt-r1"
    out = pricing_mod.price_model(m, dict(pricing_mod.STUB))
    assert out["totals"]["bid_total"] == plain_bid                    # base unchanged to the cent
    r1 = _by_label(out)["R1"]
    d = {l["item"]: l["delta_qty"] for l in r1["lines"]}
    assert d["LVT Labor"] == -172.25                                  # the bathrooms, exactly
    assert d["LVP-1 field"] == pytest.approx(-172.25 * 1.10, abs=0.01)
    assert "LVP adhesive (4-gal pail)" not in d                       # 3 pails either way (next test)
    assert r1["total"] < 0 and r1["sign"] == "deduct"


def test_r1_pails_unchanged_when_the_deduct_does_not_cross_a_pail(ws):
    """R1 keeps the adhesive pail count. 2,660.92 SF and 2,488.67 SF both round UP to
    3 pails at 1,000 SF/pail, so the re-run prices $0 of adhesive — only a re-run knows that;
    a proration would have deducted 6.5% of three pails."""
    c, _ = ws
    _commit(c, _r1_doc(deduct=True))
    m = pipeline.load_model("p1")
    s = alt_mod.scenario_model(m, "alt-r1")
    takeoff.run_takeoff(s, scenario="alt-r1")
    pails = [l.qty for l in s.estimate_lines if l.unit == "pail"]
    base_pails = [l.qty for l in m.estimate_lines if l.unit == "pail"]
    assert pails == base_pails == [3.0]


def test_area_add_alternate_is_out_of_the_base_entirely(ws):
    """Restrooms 'as Alternate 1 only': a condition assigned to an ADD alternate. Its
    scope item exists (so the alternate prices), is flagged alternate_only, and the base bid
    has no line for it — not even a needs-qty one."""
    c, _ = ws
    doc = _r1_doc(deduct=False)
    doc["conditions"].append({"id": "c-rr", "finish_tag": "LVT-2", "flooring_type": "lvt",
                              "alternate": "alt-1", "buildup": _LVP_BU})
    doc["shapes"].append({"id": "rr", "condition_id": "c-rr", "measure_role": "floor_area",
                          "computed": {"area_sf": 1666.54}})
    base_bid = None
    _commit(c, _r1_doc(deduct=False))
    base_bid = pricing_mod.price_model(pipeline.load_model("p1"), dict(pricing_mod.STUB))["totals"]["bid_total"]
    res = _commit(c, doc)
    m = pipeline.load_model("p1")
    rr = next(s for s in m.scope_items if s.finish_tag == "LVT-2")
    assert rr.alternate_only and rr.measure.area_sf is None
    assert [(a.alternate, a.area_sf) for a in rr.alternate_measures] == [("alt-1", 1666.54)]
    assert not any(l.scope_item_ref == rr.id for l in m.estimate_lines)
    # the canvas's unsent marker clears on the alternate-only condition too
    assert any("c-rr" in (row.get("cond_ids") or []) and row.get("alternate_only") for row in res["committed"])
    out = pricing_mod.price_model(m, dict(pricing_mod.STUB))
    assert out["totals"]["bid_total"] == base_bid
    a1 = _by_label(out)["Alternate 1"]
    assert {l["item"]: l["delta_qty"] for l in a1["lines"]}["LVT Labor"] == 1666.54
    assert a1["sign"] == "add"


def test_a_shape_taken_out_of_an_alternate_leaves_nothing_behind(ws):
    c, _ = ws
    _commit(c, _r1_doc(deduct=True))
    _commit(c, _r1_doc(deduct=False))
    m = pipeline.load_model("p1")
    assert all(s.alternate_measures == [] for s in m.scope_items)


def test_a_job_with_no_alternates_commits_exactly_as_before(ws):
    c, _ = ws
    res = _commit(c, _r1_doc(deduct=False))
    assert "alternates" not in res
    m = pipeline.load_model("p1")
    assert all(not s.alternate_measures and not s.alternate_only for s in m.scope_items)


def test_row_membership_is_part_of_row_identity_across_conditions(ws):
    """Two conditions of one tag both carry 'Glue': one as the base row, one only in ALT 1.
    They are two lines, never merged into one (which would put the alternate's glue in the
    base, or drop the base's)."""
    c, _ = ws
    base_row = {"key": "g", "item": "Glue", "role": "adhesive", "unit": "pail", "coverage": 1000}
    doc = {"conditions": [
        {"id": "a", "finish_tag": "LVP-1", "flooring_type": "lvt", "buildup": [base_row]},
        {"id": "b", "finish_tag": "LVP-1", "flooring_type": "lvt", "variant_label": "2nd",
         "buildup": [dict(base_row, key="g2", alternate="alt-1")]}],
        "shapes": [{"id": "s1", "condition_id": "a", "measure_role": "floor_area", "computed": {"area_sf": 1500}},
                   {"id": "s2", "condition_id": "b", "measure_role": "floor_area", "computed": {"area_sf": 500}}]}
    _commit(c, doc)
    si = next(s for s in pipeline.load_model("p1").scope_items if s.finish_tag == "LVP-1")
    assert [(b.item, b.alternate) for b in si.buildup] == [("Glue", ""), ("Glue", "alt-1")]


# ── the REST surface + the agent's pencil tools ─────────────────────────────

def test_alternates_endpoint_creates_by_label_and_never_twins(ws):
    c, _ = ws
    r = c.post("/api/projects/p1/alternates", json={"label": "ALT 2", "description": "Walk-off tile", "kind": "add"})
    assert r.status_code == 200 and r.json()["id"] == "alt-2"
    r = c.post("/api/projects/p1/alternates", json={"label": "alt 2", "kind": "deduct"})
    assert r.json()["id"] == "alt-2"
    alts = {a["id"]: a for a in c.get("/api/projects/p1/alternates").json()["alternates"]}
    assert alts["alt-2"]["kind"] == "deduct" and alts["alt-2"]["description"] == "Walk-off tile"
    assert c.post("/api/projects/p1/alternates", json={"kind": "add"}).status_code == 422
    assert c.post("/api/projects/p1/alternates", json={"label": "X", "kind": "sideways"}).status_code == 422
    assert c.post("/api/projects/p1/alternates", json={"id": "nope", "kind": "add"}).status_code == 404
    got = c.get("/api/projects/p1/alternates").json()
    assert "base_bid_total" in got and isinstance(got["priced"], list)


@pytest.mark.parametrize("project_rate", [None, 100])
def test_alternates_distinguishes_actual_sample_lines_from_project_rates(monkeypatch, project_rate):
    import bid_freeze
    from modules.estimator_guide.model import EstimateLine
    model = WorksheetModel(project_id="p1", estimate_lines=[EstimateLine(
        id="fc", item="FC-200 allowance", role="finish", qty=8, unit="ea")])
    if project_rate is not None:
        model.finish_price_overrides = {"fc-200 allowance": project_rate}
    priced = pricing_mod.price_model(model, dict(pricing_mod.STUB))
    monkeypatch.setattr(bid_freeze, "context_for", lambda *a, **k: (model, priced, {}))
    result = main._alternates_payload("p1", model)
    assert result["stub"] is (project_rate is None)
    assert result["stub_lines"] == (1 if project_rate is None else 0)
    assert result["base_bid_total"] == priced["totals"]["bid_total"]
    if project_rate is not None:
        assert priced["lines"][0]["extended"] == 800
        assert "No sample prices were used" in result["pricing_note"]


def test_agent_proposes_membership_by_label_as_pencil(ws):
    c, tmp = ws
    c.put("/api/projects/p1/canvas/annotations", json={
        "sheets": [{"sheet_id": "plan.pdf#1", "units_per_px": 0.05}],
        "conditions": [{"id": "c1", "finish_tag": "CPT-01", "flooring_type": "carpet", "buildup": [
            {"key": "bld-1", "item": "Stretch-in labor", "role": "labor", "unit": "sy"}]}], "shapes": []})
    c.cookies.clear()                    # from here on the AGENT calls — its token, no human session
    r = c.post("/api/projects/p1/canvas/propose-condition-edit", headers=HDR, json={
        "condition_id": "c1",
        "add": [{"item": "Glue-down adhesive", "role": "adhesive", "unit": "pail", "alternate": "Alternate 1"}],
        "patch": [{"key": "bld-1", "fields": {"deduct_alternates": "Alternate 1"}}]})
    assert r.status_code == 200, r.text
    rows = {b["key"]: b for b in r.json()["buildup"]}
    added = rows[r.json()["proposed"]["added"][0]]
    assert added["alternate"] == "alt-1" and added["origin"]["reviewed"] is False
    assert rows["bld-1"]["origin"]["patch"] == {"deduct_alternates": ["alt-1"]}
    assert "deduct_alternates" not in rows["bld-1"]                  # pencil: nothing applied yet
    bad = c.post("/api/projects/p1/canvas/propose-condition-edit", headers=HDR, json={
        "condition_id": "c1", "add": [{"item": "x", "alternate": "ALT 9"}]})
    assert bad.status_code == 422 and "no bid alternate" in bad.json()["detail"]
    shp = c.post("/api/projects/p1/canvas/agent-shapes", headers=HDR, json={"shapes": [
        {"sheet_id": "plan.pdf#1", "condition_id": "c1", "verts_norm": [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]],
         "deduct_alternates": ["R1"]}]})
    assert shp.status_code == 200, shp.text
    doc = c.get("/api/projects/p1/canvas/annotations", headers=HDR).json()
    s = next(x for x in doc["shapes"] if x["id"] == shp.json()["shape_ids"][0])
    assert s["deduct_alternates"] == ["alt-r1"] and s["origin"]["reviewed"] is False


# ── exports: the bid sheet's Alternates tab and the proposal ────────────────

def _office_with_sheet_ruler(monkeypatch):
    m, feed = _office()
    monkeypatch.setattr(pricing_mod, "load_pricing", lambda: feed)
    return m, feed


def test_bidsheet_alternates_tab_equals_the_proposal_rows(monkeypatch):
    m, feed = _office_with_sheet_ruler(monkeypatch)
    out = tempfile.mktemp(suffix=".xlsx")
    summary = bx.export(m, out)
    wb = openpyxl.load_workbook(out)
    assert bx.ALT_SHEET in wb.sheetnames
    ws = wb[bx.ALT_SHEET]
    summary_rows = {}
    for r in range(1, ws.max_row + 1):
        if ws.cell(row=r, column=3).value in ("ADD", "DEDUCT") and ws.cell(row=r, column=2).value:
            summary_rows[ws.cell(row=r, column=1).value] = ws.cell(row=r, column=4).value
    ctx = px.build_context(m, {"name": "Sample Office Building"}, {}, pricing_mod.price_model(m, feed))
    assert summary_rows == {a["label"]: a["total"] for a in ctx["alternates"]}
    assert {a["label"] for a in summary["alternates"]} == {"Alternate 1 (VE)", "Alternate 2 (VE)"}
    # the bid sheet books the base: the spec plank and its adhesive, never the VE rows
    og = wb[bx.SHEET]
    names = [str(og.cell(row=r, column=1).value or "") for r in range(1, og.max_row + 1)]
    assert any("Sample Adhesive 800" in n for n in names)
    assert not any("Grove Plank" in n or "Lite Plank" in n or "Adhesive 1000" in n for n in names)


def test_bidsheet_has_no_alternates_tab_and_identical_og_cells_without_alternates(monkeypatch):
    m, feed = _office_with_sheet_ruler(monkeypatch)
    out_a = tempfile.mktemp(suffix=".xlsx")
    bx.export(m, out_a)
    for si in m.scope_items:
        si.buildup = [b for b in si.buildup if not b.alternate]
        for b in si.buildup:
            b.deduct_alternates = []
    m.alternates = []
    out_b = tempfile.mktemp(suffix=".xlsx")
    bx.export(m, out_b)
    wa, wb_ = openpyxl.load_workbook(out_a), openpyxl.load_workbook(out_b)
    assert bx.ALT_SHEET not in wb_.sheetnames
    a, b = wa[bx.SHEET], wb_[bx.SHEET]
    cells = lambda ws: [[c.value for c in row] for row in ws.iter_rows()]
    assert cells(a) == cells(b)                                        # the base sheet, cell for cell


def test_addon_only_in_an_alternate_never_books_on_the_base_sheet(monkeypatch):
    monkeypatch.setattr(pricing_mod, "load_pricing", lambda: dict(pricing_mod.STUB))
    out = tempfile.mktemp(suffix=".xlsx")
    bx.export(_maple(), out)
    og = openpyxl.load_workbook(out)[bx.SHEET]
    names = [str(og.cell(row=r, column=1).value or "") for r in range(1, og.max_row + 1)]
    assert any(n.startswith("Demo existing carpet") for n in names)
    assert not any("ALTERNATE 1" in n for n in names)


def test_proposal_prints_base_bid_and_one_line_per_alternate(monkeypatch):
    m, feed = _office()
    m.alternates.append(BidAlternate(id="alt-3", label="Alternate 3", kind="add", description="nothing yet"))
    priced = pricing_mod.price_model(m, feed)
    ctx = px.build_context(m, {"name": "Sample Office Building"}, {}, priced)
    html = px.render_html(ctx)
    assert "Base Bid Total (excludes alternates)" in html
    assert html.count("Alternate 1 (VE)") == 1 and html.count("Alternate 2 (VE)") == 1
    a1 = _by_label(priced)["Alternate 1 (VE)"]["total"]
    assert f"DEDUCT (${abs(a1):,.2f})" in html
    # an alternate with nothing in it stays off the page, and the notes say why
    assert "nothing yet" not in html.split("General Notes")[0]
    assert any("Alternate 3: nothing is assigned" in w for w in ctx["warnings"])
    assert ctx["totals"]["bid_total"] == priced["totals"]["bid_total"]


def test_proposal_without_alternates_is_unchanged():
    m = _maple()
    m.addons = m.addons[:1]
    m.alternates = []
    takeoff.run_takeoff(m)
    html = px.render_html(px.build_context(m, {"name": "T"}, {}, pricing_mod.price_model(m, dict(pricing_mod.STUB))))
    assert ">Bid Total<" in html and "Bid Amount" not in html and "Alternates</h2>" not in html


def test_roll_goods_scenario_that_changes_the_area_says_its_plan_is_not_refigured():
    si = ScopeItem(id="SI-c", finish_tag="CPT-1", flooring_type=FlooringType.carpet,
                   measure=Measure(area_sf=900, roll_plan="figured", roll_order_lf=90, roll_order_sf=1080),
                   buildup=[BuildupComponent(item="Carpet", role="finish", unit="sy", waste_pct=0.1)],
                   alternate_measures=[AlternateMeasure(alternate="alt-1", area_sf=700)])
    m = WorksheetModel(project_id="p", alternates=[BidAlternate(id="alt-1", label="ALT 1", kind="deduct")],
                       scope_items=[si])
    a = _by_label(_priced(m))["ALT 1"]
    assert any("roll cut plan not re-figured" in n for n in a["notes"])
    fin = next(l for l in a["lines"] if l["role"] == "finish")
    assert fin["base_qty"] == 120.0                                   # 1,080 SF cut plan ÷ 9
    assert fin["alt_qty"] == pytest.approx(round(700 / 9 * 1.1, 2), abs=0.01)


def test_an_alternate_with_every_line_unrated_never_prints_a_zero(monkeypatch):
    """As first bid, ALT 1's scrape and primer have no rate. The proposal must not
    say "ADD $0.00" (a number the GC could hold us to) and the bid sheet says [set rates]."""
    m = _maple(rates=False)
    takeoff.run_takeoff(m)
    priced = pricing_mod.price_model(m, dict(pricing_mod.STUB))
    ctx = px.build_context(m, {"name": "Maple Clinic"}, {}, priced)
    assert ctx["alternates"] == []
    assert any("ALT 1: 2 line(s) have no price yet" in w for w in ctx["warnings"])
    monkeypatch.setattr(pricing_mod, "load_pricing", lambda: dict(pricing_mod.STUB))
    out = tempfile.mktemp(suffix=".xlsx")
    bx.export(m, out)
    ws = openpyxl.load_workbook(out)[bx.ALT_SHEET]
    amounts = [ws.cell(row=r, column=4).value for r in range(1, ws.max_row + 1)
               if ws.cell(row=r, column=1).value == "ALT 1"]
    assert amounts and all(v == "[set rates]" for v in amounts)


def test_a_substitute_that_lives_only_in_an_alternate_takes_a_project_price():
    """Live 2026-10-20, Clinic ALT 1: the Mohawk plank existed only inside the alternate, so propose_price_edit refused
    its label ("No estimate line prices under ...") and the alternate stayed at the $1.00 sample rate."""
    from agent_runtime import protected_actions
    m, _feed = _office()
    labels = protected_actions.price_labels(m, "finish_price")
    assert "example grove plank 20 mil (eg-20)" in labels and "example lite plank 9x48 12 mil" in labels
    assert "lvt labor" not in labels and "lvt labor" in protected_actions.price_labels(m, "labor_override")
