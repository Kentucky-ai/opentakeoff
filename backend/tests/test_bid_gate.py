"""Client-document readiness, Internal drafts, the gated send and the client's online acceptance (UI rewrite
2026-10-30, audit #5, #6, #7, #38, #39, #72, #74, #75).

The contracts pinned here:
  1. A client proposal never prints internal review notes; any blocker makes the file a watermarked, named
     Internal draft instead (and only that carries the notes).
  2. Inclusions list only what the price carries; measured work at $0 is a blocker ("4 EA included at $0").
  3. One gate (bid_gate) for every client document and for Send; Send refuses on blockers unless a company admin
     types a reason, and that override is logged.
  4. A download never writes the project.
  5. The accept link is public, bound to the bid total it was sent with, and its acceptance marks the bid Won.
Fictional companies, people and projects only."""
import copy
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import bid_gate
import library_render
import main
import mail_transport
import outbound_docs
import pricing as pricing_mod
import proposal_export as px
import store
import takeoff_export
import users
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateLine, FlooringType, Measure, ScopeItem, WorksheetModel

PRICING = {"source": "test-feed", "stub": False, "currency": "USD", "flat": None, "items": {}, "by_role": {}, "note": ""}


def _priced_model(project_id="p"):
    """Every line priced (a typed rep quote): nothing open."""
    m = WorksheetModel(project_id=project_id)
    m.scope_items = [ScopeItem(id="s1", finish_tag="SV-1", flooring_type=FlooringType.sheet_vinyl,
                               measure=Measure(area_sf=500.0))]
    m.estimate_lines = [EstimateLine(id="EL1", item="SV-1 Field Material", role="finish", unit="sq ft", qty=500.0,
                                     finish_tag="SV-1", scope_item_ref="s1")]
    m.finish_price_overrides = {"sv-1 field material": 2.5}
    return m


def _ctx(model, record=None):
    priced = pricing_mod.price_model(model, PRICING)
    return px.build_context(model, record or {"name": "Fictional Clinic", "gc": "Fictional Builders"}, {}, priced)


# ── 1. client document vs Internal draft ──────────────────────────────────────

def test_a_clear_bid_is_a_client_document_with_no_internal_text():
    ctx = _ctx(_priced_model())
    assert ctx["mode"] == "client" and not [i for i in ctx["issues"] if i["severity"] == "block"]
    html = px.render_html(ctx)
    assert "INTERNAL DRAFT" not in html and "General notes" not in html and "NOT a real bid" not in html
    assert px.filename({"name": "Fictional Clinic"}, ctx, "pdf") == "Fictional Clinic Proposal.pdf"


def test_placeholder_prices_make_a_watermarked_named_internal_draft():
    m = _priced_model()
    priced = copy.deepcopy(pricing_mod.price_model(m, PRICING))
    priced["lines"][0]["matched_by"] = "stub"
    priced["stub_lines"] = 1
    ctx = px.build_context(m, {"name": "Fictional Clinic"}, {}, priced)
    assert ctx["mode"] == "internal"
    assert [i["key"] for i in ctx["issues"] if i["severity"] == "block"] == ["placeholder_prices"]
    html = px.render_html(ctx)
    assert 'class="otp-watermark"' in html and "<title>INTERNAL DRAFT" in html
    assert "NOT a real bid" in html                       # the notes print on the Internal draft only
    assert px.filename({"name": "Fictional Clinic"}, ctx, "pdf").startswith("INTERNAL DRAFT - ")


def test_a_company_template_without_banner_or_notes_still_reads_as_internal():
    ctx = px.as_internal(_ctx(_priced_model()))
    html = px.render_html(ctx, {"body": "# {{project_name}}\n{{cost_breakdown}}"})
    assert "INTERNAL DRAFT — not for the client" in html and "Internal review notes" in html


# ── 2. inclusions only what the price carries ─────────────────────────────────

def test_measured_counts_with_no_price_block_as_included_at_zero_and_leave_the_inclusions():
    m = _priced_model()
    m.scope_items += [ScopeItem(id="s2", finish_tag="FT-1", trade="general", measure=Measure(count=4.0)),
                      ScopeItem(id="s3", finish_tag="W2", trade="general", measure=Measure(count=7.0))]
    ctx = _ctx(m)
    zero = next(i for i in ctx["issues"] if i["key"] == "included_at_zero")
    assert zero["severity"] == "block" and zero["detail"].startswith("11 EA included at $0.00")
    assert zero["items"] == ["FT-1", "W2"]
    text = {c["tag"]: c["scope_text"] for c in ctx["conditions"]}
    assert text["SV-1"] in ctx["inclusions"]
    assert text["FT-1"] not in ctx["inclusions"] and text["W2"] not in ctx["inclusions"]
    assert ctx["mode"] == "internal"


# ── 3. the gate (pure) ────────────────────────────────────────────────────────

def test_the_gate_blocks_on_unreviewed_suggestions_and_lists_header_gaps_with_a_plans_preview():
    ctx = _ctx(_priced_model())
    ann = {"shapes": [{"id": "a", "sheet_id": "A1.pdf#1", "origin": {"reviewed": False}},
                      {"id": "b", "sheet_id": "A1.pdf#1", "origin": {"reviewed": True}}],
           "conditions": [{"id": "c", "buildup": [{"item": "Adhesive", "origin": {"reviewed": False}}]}]}
    readiness = {"checks": [{"key": "pricing_stub", "label": "Pricing source", "status": "warn", "detail": "x"},
                            {"key": "partial", "label": "Whole-project scope", "status": "warn", "detail": "y"},
                            {"key": "margin", "label": "Margin set", "status": "ok", "detail": ""}]}
    plans = {"found": {"architect": {"value": "Fictional Design Studio", "sheet": "G001", "line": "ARCHITECT", "strong": True}}}
    gate = bid_gate.evaluate(readiness=readiness, ctx=ctx, ann=ann, record={"gc": "Fictional Builders"}, plans=plans,
                             review={"stale": True})
    assert [b["key"] for b in gate["blockers"]] == ["pending_suggestions"]
    assert gate["blockers"][0]["count"] == 2 and gate["blockers"][0]["fix"]["route"] == "canvas"
    keys = [w["key"] for w in gate["warnings"]]
    assert "pricing_stub" not in keys                     # superseded by the proposal's own placeholder check
    assert {"partial", "ai_review_stale", "header_fields"} <= set(keys)
    arch = next(g for g in gate["header_gaps"] if g["field"] == "architect")
    assert arch["from_plans"]["value"] == "Fictional Design Studio"
    assert not gate["client_ready"] and gate["level"] == "block"


def test_no_estimate_is_a_blocker():
    gate = bid_gate.evaluate(readiness=None, ctx=None)
    assert [b["key"] for b in gate["blockers"]] == ["estimate"]


def test_an_override_needs_an_admin_and_a_typed_reason():
    from fastapi import HTTPException
    gate = {"blockers": [{"key": "unpriced"}]}
    with pytest.raises(HTTPException) as no_admin:
        bid_gate.override_entry(gate, reason="The GC asked for it today", user={"role": "estimator"}, purpose="send")
    assert no_admin.value.status_code == 403
    with pytest.raises(HTTPException) as short:
        bid_gate.override_entry(gate, reason="ok", user={"role": "precon_manager"}, purpose="send")
    assert short.value.status_code == 422
    entry = bid_gate.override_entry(gate, reason="  The GC asked for the number today  ",
                                    user={"role": "precon_manager", "name": "Pat Manager"}, purpose="send")
    assert entry["reason"] == "The GC asked for the number today" and entry["blockers"] == ["unpriced"]


# ── the section builder ───────────────────────────────────────────────────────

def test_the_default_builder_layout_is_the_standard_proposal():
    assert px.builder_body(px.DEFAULT_LAYOUT) == library_render.DEFAULT_PROPOSAL


def test_sections_switch_off_and_the_detail_level_changes_the_price_block():
    lay = px.clean_layout({"sections": {"inclusions": False, "price": False}, "detail": "lump_sum"})
    assert lay["sections"]["price"] is True               # the price is never optional
    body = px.builder_body(lay)
    assert "## Inclusions" not in body and "{{labor_table}}" not in body and "{{bid_amount_table}}" in body
    html = px.render_html(_ctx(_priced_model()), {"layout": lay})
    assert "Labor" not in html.split("Bid Total")[0] or "<h2>Labor</h2>" not in html
    assert "<h2>Inclusions</h2>" not in html
    summary = px.builder_body({"detail": "summary"})
    assert "{{materials_table}}" in summary and "{{labor_table}}" not in summary


def test_a_raw_template_keeps_its_code_and_a_project_toggles_a_builder_template():
    assert px.layout_for({"body": "# x"}) is None
    lay = px.layout_for({"layout": px.DEFAULT_LAYOUT}, {"proposal_layout": {"sections": {"terms": False}, "detail": "summary"}})
    assert lay["sections"]["terms"] is False and lay["detail"] == "summary"


# ── the estimate spreadsheet ──────────────────────────────────────────────────

def test_the_estimate_spreadsheet_has_estimator_columns_and_a_plain_status():
    m = _priced_model()
    priced = pricing_mod.price_model(m, PRICING)
    data = takeoff_export.build(m, priced, {}, {}, prices="bid")
    rows = takeoff_export.estimate_rows(data)
    assert rows[0][:7] == ["Condition", "Trade", "Item", "Type", "Quantity", "Unit", "Waste %"]
    assert "scope_item_ref" not in rows[0] and rows[0][-2:] == ["Status", "Notes"]
    assert rows[1][0] == "SV-1" and rows[1][rows[0].index("Status")] == "Priced"
    assert rows[-1][0] == "Bid total"


def test_the_estimate_spreadsheet_adds_up_to_the_bid_with_readable_unit_prices():
    # trade check (electrical, 2026-11-21): the bid export listed Labor, Materials and Bid total only — 4,904.50 of a
    # 5,984.17 bid, the tax, overhead and profit nowhere — and unit prices like 4.427142857142857
    m = _priced_model()
    m.tax_rate_pct, m.overhead_pct, m.profit_pct = 6.5, 10.0, 8.0
    priced = pricing_mod.price_model(m, PRICING)
    data = takeoff_export.build(m, priced, {}, {}, prices="bid")
    rows = takeoff_export.estimate_rows(data)
    head = rows[0]
    ext = head.index("Sell extended (USD)")
    blank = rows.index([""] * len(head))
    summary = rows[blank + 1:]
    assert summary[-1][0] == "Bid total"
    assert [r[0] for r in summary if r[0] in ("Overhead", "Profit")] == ["Overhead", "Profit"]
    assert any(str(r[0]).startswith("Sales tax") for r in summary)
    labels = [r[0] for r in summary]
    sub = labels.index("Subtotal")   # owner decision: Subtotal, tax, overhead, profit, bid
    assert "Materials" in labels[:sub] and labels[sub + 1].startswith("Sales tax")
    assert round(sum(r[ext] for r in summary[:sub]), 2) == summary[sub][ext]
    parts = summary[sub][ext] + sum(r[ext] for r in summary[sub + 1:-1])
    assert round(parts, 2) == summary[-1][ext] == priced["totals"]["bid_total"]
    up = head.index("Sell unit price (USD)")
    for r in rows[1:blank]:
        if isinstance(r[up], float):
            assert len(repr(r[up]).split(".")[-1]) <= 4, r
            assert r[up] == round(r[ext] / r[head.index("Quantity")], 4), r
def test_the_estimate_spreadsheet_bid_rows_add_up_to_the_bid_total():
    # drywall trade check 2026-11-21: the summary listed Labor and Materials, then a Bid total $6,228.77 higher (tax,
    # overhead and profit had no row), and a unit price printed 1.7212487867346264
    from decimal import Decimal
    m = _priced_model()
    m.freight_rate_pct, m.labor_margin_pct, m.material_margin_pct, m.tax_rate_pct = 2.0, 25.0, 20.0, 7.0
    m.overhead_pct, m.profit_pct = 8.0, 10.0
    priced = pricing_mod.price_model(m, PRICING)
    data = takeoff_export.build(m, priced, {}, {}, prices="bid")
    rows = takeoff_export.estimate_rows(data)
    amount = rows[0].index("Sell extended (USD)")
    summary = rows[rows.index([""] * len(rows[0])) + 1:]
    assert summary[-1][0] == "Bid total"
    # the addends: the Subtotal row (owner decision B6, electrical) is a running total of the sections, not one of them
    parts = [Decimal(str(r[amount])) for r in summary[:-1] if r[0] != "Subtotal"]
    assert sum(parts) == Decimal(str(summary[-1][amount])) == Decimal(str(priced["totals"]["bid_total"]))
    assert any(r[0].startswith("Sales tax") for r in summary) and any(r[0] == "Profit" for r in summary)
    unit = rows[1][rows[0].index("Sell unit price (USD)")]
    assert Decimal(str(unit)).as_tuple().exponent >= -4, unit


# ── endpoints: the proposal download, the gated send, the accept link ────────

@pytest.fixture
def client(tmp_path, monkeypatch):
    import config
    import plan_index
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    (tmp_path / "projects").mkdir()
    monkeypatch.setattr(plan_index, "schedule", lambda pid: None)
    monkeypatch.setattr(pricing_mod, "load_pricing", lambda **kw: dict(PRICING))
    return TestClient(main.app)


def _project(model=None, **info):
    rec = store.create_project("Fictional Clinic", gc="Fictional Builders")
    store.update_project(rec["id"], gc_email="dana@fictional-builders.example", **info)
    if model is not None:
        model.project_id = rec["id"]
        pipeline.save_model(rec["id"], model)
    return rec["id"]


def test_the_proposal_download_never_writes_the_project(client, monkeypatch):
    import title_block
    monkeypatch.setattr(title_block, "fill", lambda pid: pytest.fail("a download must not fill project fields"))
    pid = _project(_priced_model())
    before = store.get_project(pid)
    r = client.get(f"/api/projects/{pid}/proposal?format=html")
    assert r.status_code == 200 and r.headers["x-otp-document"] in ("client", "internal-draft")
    after = store.get_project(pid)
    assert {k: v for k, v in after.items() if k != "updated_at"} == {k: v for k, v in before.items() if k != "updated_at"}
    forced = client.get(f"/api/projects/{pid}/proposal?format=html&draft=1")
    assert forced.headers["x-otp-document"] == "internal-draft" and "INTERNAL DRAFT" in forced.text
    assert 'filename="INTERNAL DRAFT - Fictional Clinic Proposal.html"' in forced.headers["content-disposition"]


def test_client_readiness_route_reports_the_same_items(client):
    pid = _project(_priced_model())
    gate = client.get(f"/api/projects/{pid}/client-readiness").json()
    assert set(gate) >= {"level", "blockers", "warnings", "header_gaps", "documents"}
    assert "proposal" in gate["documents"]


@pytest.fixture
def mail(monkeypatch):
    calls = []
    monkeypatch.setattr(mail_transport, "available", lambda user: True)
    monkeypatch.setattr(mail_transport, "send", lambda message, *, user, mode=None: calls.append(message) or
                        {"via": "smtp", "sent": True, "drafted": False})
    monkeypatch.setattr(outbound_docs, "render",
                        lambda pid, key, client_override=None: calls.append({"render": key, "override": client_override})
                        or (f"{key}.bin", b"x", "application/octet-stream"))
    return calls


def test_send_refuses_open_blockers_and_an_admin_override_is_logged(client, mail):
    pid = _project()                                       # no estimate yet: a blocker
    body = {"to": ["dana@fictional-builders.example"], "documents": ["proposal_pdf"], "text": "Attached."}
    refused = client.post(f"/api/projects/{pid}/proposal/send", json=body)
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "not_ready" and mail == []
    estimator = TestClient(main.app)
    estimator.cookies.set("spline_session", users.make_token("Sam Estimator"))
    no = estimator.post(f"/api/projects/{pid}/proposal/send", json={**body, "override_reason": "The GC needs the number now"})
    assert no.status_code == 403 and mail == []
    ok = client.post(f"/api/projects/{pid}/proposal/send",
                     json={**body, "override_reason": "The GC needs the number now", "include_accept_link": False})
    assert ok.status_code == 200, ok.text
    assert ok.json()["override"]["reason"] == "The GC needs the number now"
    assert mail[0]["override"]["by"] == "Pat Manager"      # the attachment was built as the overridden client document
    logged = store.get_project(pid)["readiness_overrides"][-1]
    assert logged["purpose"] == "send" and "estimate" in logged["blockers"]


def test_a_sent_bid_carries_an_accept_link_and_the_client_accepts_it_online(client, mail, monkeypatch):
    monkeypatch.setattr(bid_gate, "for_project", lambda pid, **kw: {"blockers": [], "warnings": []})
    pid = _project(_priced_model())
    r = client.post(f"/api/projects/{pid}/proposal/send",
                    json={"to": ["dana@fictional-builders.example"], "documents": ["proposal_pdf"], "text": "Attached."})
    assert r.status_code == 200 and r.json()["accept_link"]
    message = next(m for m in mail if "text" in m)
    url = message["text"].rsplit("To accept this proposal online: ", 1)[1].strip()
    path = "/api/" + url.split("/api/", 1)[1]
    public = TestClient(main.app)
    public.cookies.clear()
    page = public.get(path)
    assert page.status_code == 200 and "Accept the proposal" in page.text and "noindex" in page.text
    missing = public.post(path, content="name=Dana+Reyes", headers={"content-type": "application/x-www-form-urlencoded"})
    assert missing.status_code == 422 and store.get_project(pid).get("status") != "won"
    done = public.post(path, content="name=Dana+Reyes&title=PM&email=dana%40fictional-builders.example&agree=yes",
                       headers={"content-type": "application/x-www-form-urlencoded"})
    assert done.status_code == 200 and "accepted" in done.text.lower()
    rec = store.get_project(pid)
    assert rec["status"] == "won" and rec["acceptance"]["accepted"]["name"] == "Dana Reyes"
    assert rec["award"]["accepted_online"]["name"] == "Dana Reyes"
    again = public.post(path, content="name=Someone+Else&agree=yes", headers={"content-type": "application/x-www-form-urlencoded"})
    assert again.status_code == 409 and store.get_project(pid)["acceptance"]["accepted"]["name"] == "Dana Reyes"
    assert public.get("/api/accept/" + "x" * 30).status_code == 404


def test_an_accept_link_dies_when_the_bid_is_revised(client, monkeypatch):
    pid = _project(_priced_model())
    link = client.post(f"/api/projects/{pid}/accept-link").json()
    monkeypatch.setattr(outbound_docs, "_bid", lambda project_id: {"bid_number": None, "bid_total": 1.0, "currency": "USD"})
    public = TestClient(main.app)
    public.cookies.clear()
    page = public.get(link["path"])
    assert "revised" in page.text and "Accept the proposal" not in page.text
    assert public.post(link["path"], content="name=Dana+Reyes&agree=yes",
                       headers={"content-type": "application/x-www-form-urlencoded"}).status_code == 409


def test_no_accept_link_while_items_are_open(client):
    pid = _project()                                       # no estimate: blocked
    r = client.post(f"/api/projects/{pid}/accept-link")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_ready"
    assert not store.get_project(pid).get("acceptance")


def test_a_project_saves_its_own_proposal_sections(client):
    pid = _project(_priced_model())
    view = client.put(f"/api/projects/{pid}/proposal-layout", json={"sections": {"terms": False}, "detail": "summary"}).json()
    assert view["mode"] == "builder" and view["layout"]["sections"]["terms"] is False and view["layout"]["detail"] == "summary"
    assert client.put(f"/api/projects/{pid}/proposal-layout", json={"detail": "nope"}).status_code == 422
    reset = client.put(f"/api/projects/{pid}/proposal-layout", json={"reset": True}).json()
    assert reset["layout"]["sections"]["terms"] is True and reset["project_layout"] is None


def test_the_readiness_header_names_each_field_as_the_compose_form_labels_it():
    # trade check (electrical, 2026-11-21): readiness said "Would print blank: Owner, Date of plans" while the form's
    # fields read "Building owner" and "Date of the plans"; the estimator looked for fields that were not there
    import re
    from pathlib import Path
    import bid_gate
    form = (Path(__file__).resolve().parents[2] / "frontend/src/pages/project/BidTab.jsx").read_text()
    labels = dict(re.findall(r'field\("(\w+)", "([^"]+)"', form))
    for key, label, _ in bid_gate.HEADER_FIELDS:
        if key in labels:
            assert label == labels[key], (key, label, labels[key])
def test_a_line_added_from_the_takeoff_follows_it_and_a_typed_quantity_does_not():
    # drywall trade check 2026-11-21: "Add line › from the takeoff" copied the number once; a revision moved the walls
    # and the labor line kept the old quantity
    from modules.estimator_guide import pipeline as P
    m = _priced_model()
    P._dispatch_decision(m, {"ts": "1", "id": "lab", "target": "addon_add", "fields": {
        "name": "Fictional install labor", "qty": 500, "unit": "sf", "unit_cost": 2, "section": "labor", "qty_from": "s1:area_sf"}})
    line = lambda mm: next(l for l in pricing_mod.price_model(mm, PRICING)["lines"] if l.get("addon_id") == "lab")
    assert line(m)["qty"] == 500 and line(m)["extended"] == 1000
    m.scope_items[0].measure.area_sf = 640.004321                 # the takeoff moved (measures keep their precision)
    assert line(m)["qty"] == 640 and line(m)["extended"] == 1280 and line(m)["qty_from"] == "s1:area_sf"
    m.scope_items = []                                              # the condition is gone: the saved number, said so
    assert line(m)["qty"] == 500 and "gone" in line(m)["formula_issue"]
    P._dispatch_decision(m, {"ts": "2", "id": "lab", "target": "addon_update", "fields": {"qty": 450}})
    assert m.addons[0].qty_from == "" and line(m)["qty"] == 450   # a typed number stays typed


def test_a_line_following_an_sf_takeoff_in_sy_is_converted_not_billed_9x():
    # Test 2026-11-21 ISSUE-20: the row previewed 264.46 SF as 29.38 SY ($117.52) but the saved line billed 264.46 SY.
    from modules.estimator_guide import pipeline as P
    m = _priced_model()
    m.scope_items[0].measure.area_sf = 264.46
    P._dispatch_decision(m, {"ts": "1", "id": "sub", "target": "addon_add", "fields": {
        "name": "Fictional install sub labor", "qty": 29.38, "unit": "sy", "unit_cost": 4, "section": "labor", "qty_from": "s1:area_sf"}})
    line = next(l for l in pricing_mod.price_model(m, PRICING)["lines"] if l.get("addon_id") == "sub")
    assert line["qty"] == 29.38 and line["extended"] == 117.52
    m.scope_items[0].measure.area_sf = 270.0                       # the takeoff moves: still followed, still in SY
    line = next(l for l in pricing_mod.price_model(m, PRICING)["lines"] if l.get("addon_id") == "sub")
    assert line["qty"] == 30.0


def test_takeoff_qty_in_unit_matches_the_add_line_row():
    t = pricing_mod.takeoff_qty_in_unit
    assert t(264.46, "sf", "sy") == 29.38 and t(250, "sf", "sq") == 2.5 and t(54, "cf", "cy") == 2.0
    assert t(100, "lf", "ft") == 100 and t(100, "sf", "") == 100
    assert t(100, "sf", "lf") is None and t(100, "sf", "box") is None


def test_a_hand_added_line_exports_with_its_work_package_trade():
    from modules.estimator_guide import pipeline as P
    m = _priced_model()
    P._dispatch_decision(m, {"ts": "1", "id": "crane", "target": "addon_add", "fields": {
        "name": "Fictional lift rental", "qty": 1, "unit": "ls", "unit_cost": 300, "section": "equipment", "work_package_id": "ceilings"}})
    priced = pricing_mod.price_model(m, PRICING)
    data = takeoff_export.build(m, priced, {"work_packages": [{"id": "ceilings", "trade": "acoustical ceiling"}]}, {}, prices="cost")
    assert next(l for l in data["lines"] if l["item"] == "Fictional lift rental")["trade"] == "acoustical ceiling"


# ── addenda: a bid never says "Addendum 1 acknowledged" over a takeoff that ignores it (Pass 2, addenda lane) ───────

def _addendum_record(statuses, revises=None):
    rows = [{"sheet_id": f"ADD1.pdf#{i}" if i > 1 else "ADD1.pdf", "status": st, "revises": revises if st == "linked" else None}
            for i, st in enumerate(statuses, 1)]
    return {"addendum_records": [{"id": "addendum-1", "label": "Addendum 1", "files": ["ADD1.pdf"], "pages": rows}]}


def test_the_gate_warns_when_addendum_pages_are_not_paired():
    items = bid_gate.addenda_items(_addendum_record(["unread", "linked", "new"], revises="BID.pdf"), {"shapes": []})
    assert [k for k, _, _ in items] == ["addenda_unpaired"]
    assert "Addendum 1: 1 page" in items[0][2]
    assert bid_gate.addenda_items(_addendum_record(["linked", "new", "unlinked"], revises="BID.pdf"), {"shapes": []}) == []
    assert bid_gate.addenda_items({}, {"shapes": []}) == []


def test_the_gate_warns_of_takeoff_still_counting_on_a_replaced_sheet():
    rec = _addendum_record(["linked"], revises="BID.pdf#2")
    ann = {"shapes": [{"id": "a", "sheet_id": "BID.pdf#2", "verts_norm": [[0.1, 0.1]], "origin": {"reviewed": True}},
                      {"id": "b", "sheet_id": "BID.pdf#2", "verts_norm": [[0.2, 0.2]], "origin": {"reviewed": False}},   # a waiting suggestion is not counting
                      {"id": "c", "sheet_id": "ADD1.pdf", "verts_norm": [[0.3, 0.3]], "origin": {"reviewed": True}},      # on the new sheet
                      {"id": "d", "sheet_id": "BID.pdf", "verts_norm": [[0.4, 0.4]], "origin": {"reviewed": True}}]}       # untouched sheet
    items = bid_gate.addenda_items(rec, ann)
    assert [k for k, _, _ in items] == ["takeoff_on_superseded"]
    assert "BID.pdf p.2 (1 takeoff, replaced in Addendum 1)" in items[0][2]
    ev = bid_gate.evaluate(readiness=None, ctx=None, ann=ann, record=rec)
    assert "takeoff_on_superseded" in [w["key"] for w in ev["warnings"]]          # a warning: the estimator decides
    assert "takeoff_on_superseded" not in [b["key"] for b in ev["blockers"]]
