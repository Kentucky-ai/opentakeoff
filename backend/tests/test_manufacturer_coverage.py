"""Manufacturer coverage lookup (coverage_lookup.py, coverage_api.py, protected_actions.propose_coverage_edit).

A container-priced material with no coverage waits for a quantity (engines/takeoff.purchase_unit_gap). The assistant
looks up the manufacturer's PUBLISHED coverage through the control plane's metered search, reads figures only out of the
quoted page text, and proposes one for the person's approval, cited. Every manufacturer, product, URL and figure here is
fictional; the control plane is a fake transport (no web, no model).
"""
import json

import httpx
import pytest

import claude
import costbook
import coverage_lookup
import pricing
from modules.estimator_guide import pipeline
from modules.estimator_guide.engines import takeoff
from modules.estimator_guide.model import BuildupComponent, Measure, ScopeItem, WorksheetModel
from test_agent_approvals import env  # noqa: F401 - fixture

URL = "https://acme-setting.example.com/tds/thinset-500.pdf"
QUOTE = ("Coverage: 1/4 in. x 3/8 in. square-notch trowel: 60-67 sq. ft. per 50 lb bag; 1/2 in. x 1/2 in. square-notch "
         "trowel: 40-45 sq. ft. per 50 lb bag.")


def control_plane(quotes=None, status=200, body=None):
    """A fake control plane: records each request and answers like /v1/tenant/web/manufacturer-lookup."""
    calls = []

    def handle(request):
        calls.append(request)
        if body is not None:
            return httpx.Response(status, json=body)
        return httpx.Response(status, json={
            "results": [{"url": URL, "title": "Thinset 500 Technical Data", "page_age": "2026-03-03"}],
            "quotes": quotes if quotes is not None else [{"url": URL, "title": "Thinset 500 Technical Data", "quote": QUOTE}],
            "queries": ["Acme Thinset 500 coverage"], "none_found": not (quotes if quotes is not None else [1]),
            "model_answer": "40-45 sq ft per bag", "retrieved_at": "2026-11-05T15:00:00Z",
            "domains_searched": ["acme-setting.example.com"], "searches": 1, "charged_usd": 0.0112, "charged_credits": 0.0896})
    return calls, httpx.MockTransport(handle)


@pytest.fixture
def gateway(monkeypatch):
    def use(**kw):
        calls, transport = control_plane(**kw)
        monkeypatch.setattr(coverage_lookup, "TRANSPORT", transport)
        return calls
    monkeypatch.setattr(coverage_lookup, "mode", lambda: "gateway")   # the workspace's own gate stays as it is
    monkeypatch.setattr(coverage_lookup, "_control", lambda: ("https://control.example.test", "tok-fictional"))
    return use


def thinset_scope(**row):
    return ScopeItem(id="tile", finish_tag="TL2", measure=Measure(area_sf=1000),
                     buildup=[BuildupComponent(item="Acme Thinset 500", role="sundry", unit="bag", basis="area_sf", **row)])


def with_thinset(pid):
    model = pipeline.load_model(pid)
    model.scope_items = [thinset_scope()]
    takeoff.run_takeoff(model)
    pipeline.save_model(pid, model)


# ── reading figures out of quoted text ─────────────────────────────────────────────────────────────────────────────

def test_each_figure_is_read_with_its_own_trowel_and_a_range_uses_its_low_end():
    figs = coverage_lookup.figures(QUOTE)
    assert [(f["low"], f["high"], f["per_unit"]) for f in figs] == [(60, 67, "bag"), (40, 45, "bag")]
    assert "1/4 in. x 3/8 in." in figs[0]["conditions"]["trowel"]["text"]
    assert "1/2 in. x 1/2 in." in figs[1]["conditions"]["trowel"]["text"]
    cands = coverage_lookup.candidates([{"url": URL, "quote": QUOTE}], sales_unit="bag",
                                       details={"trowel": "1/2 x 1/2 square notch"})
    # the job's own trowel first; the conservative (low) end of the range; the other trowel flagged as differing
    assert cands[0]["coverage"] == 40 and cands[0]["range"] == [40, 45] and cands[0]["conservative"]
    assert "low end (40)" in cands[0]["range_note"] and cands[0]["differs"] == []
    assert cands[1]["coverage"] == 60 and cands[1]["differs"][0]["condition"] == "trowel"


@pytest.mark.parametrize("quote,expected", [
    ("One roll covers 54 sq ft (5 m2).", (54, "SF", "roll")),
    ("Each 10.1 oz tube yields approximately 25 linear feet of a 1/4 in. bead.", (25, "LF", "tube")),
    ("Grout: 12 x 12 tile with 1/8\" joint: 110 sq ft per 25 lb box.", (110, "SF", "box")),
    ("1 pail covers approx. 300 sq. ft.", (300, "SF", "pail")),
    ("Coverage 240 sq. ft. per unit when applied 1/8\" thick.", (240, "SF", "unit")),
])
def test_figures_are_read_only_with_their_sales_unit(quote, expected):
    [f] = coverage_lookup.figures(quote)
    assert (f["low"], f["measure"], f["per_unit"]) == expected


@pytest.mark.parametrize("quote", ["Ships 40 bags per pallet; 24 in. wide rolls.", "Mix one 50 lb bag with 5 qt water.",
                                   "Install over 40 sq ft areas or larger."])
def test_text_without_a_coverage_figure_yields_none(quote):
    assert coverage_lookup.figures(quote) == []


def test_a_figure_per_another_unit_is_shown_but_never_applied():
    [c] = coverage_lookup.candidates([{"url": URL, "quote": "Approximately 150 to 200 square feet per gallon."}],
                                     sales_unit="pail")
    assert c["applies"] is False and "not converted" in c["why_not"] and c["coverage"] == 150


def test_job_conditions_the_quote_does_not_state_are_named():
    [c] = coverage_lookup.candidates([{"url": URL, "quote": "One roll covers 54 sq ft."}], sales_unit="roll",
                                     details={"tile_size": "24x24"})
    assert c["differs"] == [{"condition": "tile_size", "job": "24x24", "published": None,
                             "note": "the quote does not state a tile size; check the data sheet for the job's 24x24"}]


# ── the metered search ───────────────────────────────────────────────────────────────────────────────────────────────

def test_a_self_hosted_workspace_says_the_lookup_needs_the_gateway(monkeypatch):
    monkeypatch.setattr(claude, "hosted_enabled", lambda: False)
    out = coverage_lookup.lookup(None, manufacturer="Acme Setting", product="Thinset 500", sales_unit="bag")
    assert out["status"] == "unavailable" and out["code"] == "needs_hosted_gateway" and out["candidates"] == []
    assert "Do not guess" in out["note"]


def test_the_lookup_goes_to_the_control_plane_with_the_tenant_token(gateway, tmp_path, monkeypatch):
    import config
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    calls = gateway()
    out = coverage_lookup.lookup(None, manufacturer="Acme Setting", product="Thinset 500", sales_unit="bag",
                                 details={"trowel": "1/2 x 1/2", "tile_size": ""})
    [req] = calls
    assert str(req.url) == "https://control.example.test/v1/tenant/web/manufacturer-lookup"
    assert req.headers["authorization"] == "Bearer tok-fictional"
    assert json.loads(req.content) == {"manufacturer": "Acme Setting", "product": "Thinset 500", "sales_unit": "bag",
                                       "details": {"trowel": "1/2 x 1/2"}}
    assert out["status"] == "found" and out["lookup_id"].startswith("cov-") and out["charged_credits"] == 0.0896
    assert out["candidates"][0]["url"] == URL and out["candidates"][0]["quote"] == QUOTE
    assert out["candidates"][0]["retrieved_at"] == "2026-11-05T15:00:00Z"


def test_no_published_figure_is_none_found_never_a_guess(gateway):
    gateway(quotes=[{"url": URL, "quote": "Mix one 50 lb bag with 5 qt of clean water."}])
    out = coverage_lookup.lookup(None, manufacturer="Acme Setting", product="Thinset 500", sales_unit="bag")
    assert out["status"] == "none_found" and out["candidates"] == [] and "Do not guess" in out["note"]
    assert out["quotes_without_a_figure"][0]["url"] == URL


def test_a_refused_search_reports_the_control_planes_reason(gateway, monkeypatch):
    calls, transport = control_plane(status=429, body={"error": {"code": "web_lookup_daily_limit",
                                                                 "message": "This company has used today's 60 searches."}})
    monkeypatch.setattr(coverage_lookup, "TRANSPORT", transport)
    out = coverage_lookup.lookup(None, product="Thinset 500", sales_unit="bag")
    assert out["status"] == "unavailable" and out["code"] == "web_lookup_daily_limit" and "60 searches" in out["message"]


# ── the estimate: needs coverage, then the approved figure ───────────────────────────────────────────────────────────

def test_a_bag_line_with_no_coverage_offers_the_lookup():
    m = WorksheetModel(project_id="fictional", scope_items=[thinset_scope()])
    takeoff.run_takeoff(m)
    [ln] = m.estimate_lines
    assert ln.needs_qty and any(takeoff.COVERAGE_NOTE in n for n in ln.notes)
    assert pricing._coverage_context(ln) == {"coverage_needed": True}


def test_a_project_coverage_orders_the_bags_and_cites_its_source():
    m = WorksheetModel(project_id="fictional", scope_items=[thinset_scope(waste_pct=0)], coverage_overrides={
        takeoff.coverage_key("Acme Thinset 500", "bag", "TL2"): {
            "coverage": 40.0, "measure": "SF", "source_url": URL, "quote": QUOTE, "retrieved_at": "2026-11-05T15:00:00Z",
            "manufacturer": "Acme Setting", "range": [40.0, 45.0]}})
    takeoff.run_takeoff(m)
    [ln] = m.estimate_lines
    assert not ln.needs_qty and ln.qty == 25 and ln.coverage == 40
    note = next(n for n in ln.notes if n.startswith("coverage 40 SF per bag"))
    assert URL in note and "2026-11-05" in note and "low (conservative) end" in note
    assert pricing._coverage_context(ln) == {"coverage_source": note}


def test_a_row_with_its_own_coverage_keeps_it():
    m = WorksheetModel(project_id="fictional", scope_items=[thinset_scope(coverage=50.0, waste_pct=0)], coverage_overrides={
        takeoff.coverage_key("Acme Thinset 500", "bag"): {"coverage": 40.0, "measure": "SF", "source_url": URL, "quote": QUOTE}})
    takeoff.run_takeoff(m)
    assert m.estimate_lines[0].qty == 20 and not any("published data" in n for n in m.estimate_lines[0].notes)


def test_the_assistant_proposes_the_cited_coverage_and_one_approval_saves_it(env, gateway):  # noqa: F811
    user, agent, pid = env
    with_thinset(pid)
    gateway()
    found = agent.post(f"/api/projects/{pid}/coverage-lookup", json={
        "manufacturer": "Acme Setting", "product": "Thinset 500", "sales_unit": "bag", "trowel": "1/2 x 1/2 square notch",
        "finish_tag": "TL2", "item": "Acme Thinset 500"})
    assert found.status_code == 200, found.text
    out = found.json()
    best = out["candidates"][0]
    assert best["coverage"] == 40 and best["differs"] == []
    assert not pipeline.load_model(pid).coverage_overrides            # a lookup never writes
    ask = {"lookup_id": out["lookup_id"], "candidate_id": best["id"], "finish_tag": "TL2", "item": "Acme Thinset 500"}
    r = agent.post(f"/api/projects/{pid}/coverage-edit", json=ask)
    assert r.status_code == 409, r.text
    card = r.json()["detail"]["approval"]
    view = card["preview"]
    assert (view["to"], view["measure"], view["per_unit"], view["url"], view["quote"]) == (40, "SF", "bag", URL, QUOTE)
    assert view["waiting"] == 1 and "low end" in view["range_note"]
    assert agent.post(f"/api/projects/{pid}/agent-approvals/{card['approval_id']}/decision",
                      json={"approve": True, "execute": True}).status_code == 403
    done = user.post(f"/api/projects/{pid}/agent-approvals/{card['approval_id']}/decision",
                     json={"approve": True, "execute": True})
    assert done.status_code == 200 and done.json()["state"] == "committed", done.text
    model = pipeline.load_model(pid)
    [saved] = model.coverage_overrides.values()
    assert saved["coverage"] == 40 and saved["source_url"] == URL and saved["quote"] == QUOTE
    assert saved["retrieved_at"] == "2026-11-05T15:00:00Z" and saved["range"] == [40.0, 45.0]
    [ln] = [ln for ln in model.estimate_lines if ln.item == "Acme Thinset 500"]
    assert not ln.needs_qty and ln.qty and ln.coverage == 40


def test_a_candidate_the_lookup_did_not_return_cannot_be_proposed(env, gateway):  # noqa: F811
    user, agent, pid = env
    with_thinset(pid)
    r = agent.post(f"/api/projects/{pid}/coverage-edit", json={"lookup_id": "cov-" + "0" * 16, "candidate_id": "0" * 12,
                                                               "item": "Acme Thinset 500"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "lookup_not_found"
    # no coverage argument exists to type one in
    r = agent.post(f"/api/projects/{pid}/coverage-edit", json={"lookup_id": "cov-" + "0" * 16, "candidate_id": "0" * 12,
                                                               "item": "Acme Thinset 500", "coverage": 999})
    assert r.status_code == 422


def test_a_figure_for_another_unit_is_refused_on_the_line(env, gateway):  # noqa: F811
    user, agent, pid = env
    with_thinset(pid)
    gateway(quotes=[{"url": URL, "quote": "One pail covers approx. 300 sq. ft."}])
    out = agent.post(f"/api/projects/{pid}/coverage-lookup", json={"product": "Thinset 500", "sales_unit": "pail"}).json()
    r = agent.post(f"/api/projects/{pid}/coverage-edit", json={"lookup_id": out["lookup_id"],
                                                               "candidate_id": out["candidates"][0]["id"],
                                                               "item": "Acme Thinset 500"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "unit_mismatch"


# ── the price list: the import flags it, the source rides on the item ─────────────────────────────────────────────

def test_the_import_check_flags_container_rows_with_no_coverage(tmp_path, monkeypatch):
    import config
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    csv = (b"Item,Unit,Unit cost,Coverage,Vendor\n"
           b"Acme Thinset 500,bag,20,,Acme Setting\nAcme Membrane,roll,300,54,Acme Setting\n"
           b"Fictional Plank,sf,3,,\nFictional Grout Sealer,qt,15,,\n")
    p = costbook.preview("items", csv, "list.csv", mapping={"name": "Item", "unit": "Unit", "unit_cost": "Unit cost",
                                                            "coverage": "Coverage", "vendor": "Vendor"})
    [group] = [g for g in p["issues"] if g["type"] == "container_coverage"]
    assert sorted(r["name"] for r in group["rows"]) == ["Acme Thinset 500", "Fictional Grout Sealer"]
    assert group["resolved"] and group["rows"][0]["action"] == "keep"     # flagged, never blocks the import
    assert next(r for r in group["rows"] if r["name"] == "Acme Thinset 500")["note"] == "Acme Setting"
    # the admin's pick of a looked-up figure corrects the staged row, with its source
    row = next(r for r in group["rows"] if r["name"] == "Acme Thinset 500")
    source = {"coverage": 40.0, "measure": "SF", "source_url": URL, "quote": QUOTE, "retrieved_at": "2026-11-05T15:00:00Z"}
    fixed = costbook.correct_preview(p["preview_id"], row["id"], {"coverage": 40.0, "coverage_source": source})
    after = next(c["after"] for c in fixed["diff"] if c["after"]["id"] == row["id"])
    assert after["coverage"] == 40.0 and after["coverage_source"]["source_url"] == URL
    costbook.commit(fixed["preview_id"], name="Fictional list")
    assert costbook.load()["items"][row["id"]]["coverage_source"]["quote"] == QUOTE


def test_a_coverage_source_only_rides_with_the_coverage_it_describes(tmp_path, monkeypatch):
    import config
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    source = {"coverage": 40.0, "source_url": URL, "quote": QUOTE}
    row = costbook.put("items", "thinset", {"name": "Acme Thinset 500", "unit": "bag", "unit_cost": 20, "coverage": 40,
                                            "coverage_source": source})
    assert row["coverage_source"]["source_url"] == URL
    retyped = costbook.put("items", "thinset", {**row, "coverage": 45})
    assert "coverage_source" not in retyped
    assert "coverage_source" not in costbook.put("items", "x", {"name": "X", "unit": "bag", "coverage": 40,
                                                                "coverage_source": {**source, "source_url": "http://x"}})
