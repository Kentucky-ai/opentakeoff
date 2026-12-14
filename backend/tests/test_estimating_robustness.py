"""Estimating/pricing robustness regressions (audit 2026-10-17); fictional amounts only."""
import json

import pytest
from fastapi.testclient import TestClient

import bid_freeze
import change_orders
import main
import pricing
import proposal_export
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateAddon, EstimateLine, Measure, ScopeItem, WorksheetModel
from test_quantity_evidence import project, files  # noqa: F401 (fixtures)
from test_region_calibration import authored


def test_save_to_estimate_keeps_pending_ai_drafts_while_publishing_computed_values(project):
    """Pending (reviewed:False) shapes and buildup rows are excluded from pricing only.

    Persisting the refreshed regional quantities used to write the filtered view back,
    deleting every pending AI draft on an ordinary Save to estimate.
    """
    pid, ann = authored(project)
    ann["conditions"][0]["buildup"] = [{"id": "pending-row", "item": "Fictional primer",
                                        "origin": {"reviewed": False, "op": "add"}}]
    ann["conditions"].append({"id": "count-c", "trade": "paint", "finish_tag": "P2", "label": "Fictional count",
                              "measure_kind": "count", "multiplier": 1, "buildup": []})
    ann["shapes"].append({"id": "pending-count", "sheet_id": "plan.pdf", "condition_id": "count-c",
                          "measure_role": "count", "verts_norm": [[.2, .2]],
                          "origin": {"reviewed": False, "actor": "agent:mcp"}})
    main._write_annotations(pid, ann, server_state=True)
    TestClient(main.app).post(f"/api/projects/{pid}/canvas/commit").raise_for_status()
    saved = main._read_annotations(pid)
    shapes = {row["id"]: row for row in saved["shapes"]}
    assert shapes["pending-count"]["origin"]["reviewed"] is False
    assert saved["conditions"][0]["buildup"][0]["id"] == "pending-row"
    # The accepted regional shapes still receive the ruler's values.
    assert shapes["s"]["computed"]["area_sf"] == 16 and shapes["detail-shape"]["computed"]["area_sf"] == 64
    scope = next(row for row in pipeline.load_model(pid).scope_items if row.finish_tag == "P1")
    assert scope.measure.area_sf == 80


# ── proposal sell-level lines ───────────────────────────────────────────────

def test_proposal_does_not_move_untagged_scope_cost_onto_the_largest_printed_line():
    """Untagged (shell) scope stays in the totals but off the itemized table.

    The old drift correction put its whole sell value (60.00) on the largest printed
    line, which then read 260.00 for 100 units at a 2.00 sell. The line now prints its
    own sell and the hidden amount is disclosed in the notes.
    """
    m = WorksheetModel(project_id="fictional", labor_margin_pct=0, material_margin_pct=50, tax_rate_pct=0,
                       freight_rate_pct=0, finish_price_overrides={"tagged widget": 1, "shell widget": 1},
                       scope_items=[ScopeItem(id="a", finish_tag="A", measure=Measure(area_sf=10)),
                                    ScopeItem(id="shell", finish_tag="", measure=Measure(area_sf=10))],
                       estimate_lines=[EstimateLine(id="t", item="Tagged widget", role="finish", unit="ea", qty=100, scope_item_ref="a", cost_code="T"),
                                       EstimateLine(id="h", item="Shell widget", role="finish", unit="ea", qty=30, scope_item_ref="shell", cost_code="H")])
    priced = pricing.price_model(m, pricing.STUB)
    assert priced["totals"]["hard_material_bid"] == 260
    ctx = proposal_export.build_context(m, {}, {}, priced)
    assert [(line["id"], line["extended"]) for line in ctx["material_lines"]] == [("t", 200.0)]
    assert ctx["unitemized"] == {"labor": 0.0, "material": 60.0}
    assert any("not itemized" in note and "$60.00" in note for note in ctx["warnings"])
    # The accounting budget keeps the untagged sell on its own cost code.
    import accounting_export
    rows = {row["cost_code"]: row["base_bid"] for row in accounting_export.build(m, priced, {}, {}, [])["rows"]}
    assert rows["T"] == "200.00" and rows["H"] == "60.00"


def test_scaled_lines_absorb_only_cent_rounding_drift():
    # Three 10.01 lines at a 45.05 bid: each scales to 15.02 (45.06); one cent comes off the largest.
    lines = [{"id": str(i), "extended": 10.01, "unit_price": 10.01} for i in range(3)]
    out = proposal_export._scaled(lines, 30.03, 45.05)
    assert round(sum(line["extended"] for line in out), 2) == 45.05
    assert sorted(line["extended"] for line in out) == [15.01, 15.02, 15.02]
    # When the given lines are only part of the section, they sum to their own share.
    part = proposal_export._scaled(lines[:1], 30.03, 45.05)
    assert part[0]["extended"] == 15.02


# ── add-on quantity formulas ────────────────────────────────────────────────

def _addon_model(scope, **addon):
    return WorksheetModel(project_id="fictional-addons", labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0,
                          freight_rate_pct=0, scope_items=scope,
                          addons=[EstimateAddon(id="a", name="Fictional supervision", unit_cost=5, **addon)])


def _addon_line(model):
    return next(line for line in pricing.price_model(model, pricing.STUB)["lines"] if line["id"] == "ADD-a")


def test_addon_formula_ignores_alternate_only_scope():
    m = _addon_model([ScopeItem(id="b", finish_tag="B", measure=Measure(area_sf=100)),
                      ScopeItem(id="alt", finish_tag="ALT", alternate_only=True, measure=Measure(area_sf=900))],
                     qty_formula="area_sf / 100")
    assert _addon_line(m)["qty"] == 1 and _addon_line(m)["extended"] == 5


def test_addon_formula_withholds_stale_unmeasured_and_mixed_trade_inputs():
    """Policy: a live formula input must be measured, current and from one trade.

    Otherwise the saved quantity is used and the reason is disclosed; nothing is
    silently summed as zero, from an old value, or across unlike trades.
    """
    from measurement_metadata import QuantityMetadata
    stale = Measure(area_sf=200, quantity_metadata={"area_sf": QuantityMetadata(
        dimension="area", unit="ft2", state="saved", recorded_value=100)})
    m = _addon_model([ScopeItem(id="s", finish_tag="S", measure=stale)], qty=3, qty_formula="area_sf / 100")
    line = _addon_line(m)
    assert line["extended"] == 15 and "area_sf is stale" in line["formula_issue"]
    m = _addon_model([ScopeItem(id="s", finish_tag="S", measure=Measure(area_sf=100))], qty=3, qty_formula="perimeter_lf / 10")
    assert "perimeter_lf is not measured" in _addon_line(m)["formula_issue"] and _addon_line(m)["extended"] == 15
    m = _addon_model([ScopeItem(id="f", finish_tag="F", measure=Measure(area_sf=100)),
                      ScopeItem(id="p", finish_tag="P", trade="paint", measure=Measure(area_sf=300))],
                     qty=3, qty_formula="area_sf / 100")
    line = _addon_line(m)
    assert line["extended"] == 15 and "mixed trades (flooring, paint)" in line["formula_issue"]
    # The template preview keeps computing the sum, but says to review it.
    import company_library
    plan = company_library.estimate_plan(m, {"items": [{"name": "Protection", "qty_formula": "area_sf", "unit_cost": 1}]})
    assert plan["add"][0]["qty"] == 400 and "mixed trades" in plan["warnings"][0] and not plan["errors"]


def test_failed_addon_formula_without_saved_quantity_is_unpriced_not_quantity_one():
    m = _addon_model([ScopeItem(id="s", finish_tag="S", measure=Measure(area_sf=100, count=0))],
                     qty_formula="area_sf / count")
    line = _addon_line(m)
    assert line["extended"] is None and line["qty"] is None and line["matched_by"] == "addon_unpriced"
    assert "left unpriced" in line["formula_issue"]
    # A plain lump-sum add-on with no quantity still means one lump sum.
    plain = _addon_model([], unit="ls")
    assert _addon_line(plain)["qty"] == 1 and _addon_line(plain)["extended"] == 5


def test_turning_a_credit_off_does_not_keep_its_negative_rate():
    m = WorksheetModel(project_id="fictional-credit")
    pipeline._dispatch_decision(m, {"target": "addon_add", "id": "c", "fields": {
        "name": "Fictional credit", "credit": True, "unit_cost": -50, "qty": 1}})
    assert m.addons[0].unit_cost == -50
    pipeline._dispatch_decision(m, {"target": "addon_update", "id": "c", "fields": {"credit": False}})
    assert m.addons[0].unit_cost is None


# ── change orders ────────────────────────────────────────────────────────────

@pytest.fixture
def rounded_bid(tmp_path, monkeypatch):
    """A fictional submitted bid whose legacy stack rounds the bid up to the next 1000."""
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1/project.json").write_text(json.dumps({"id": "p1", "name": "Fictional project", "status": "in_review"}))
    model = WorksheetModel(project_id="p1", labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0,
                           freight_rate_pct=0, profit_pct=0, round_to=1000,
                           finish_price_overrides={"widget": 2},
                           estimate_lines=[EstimateLine(id="EL-0001", scope_item_ref="s", item="Widget", role="finish",
                                                        unit="ea", qty=10, cost_code="Generic")])
    pipeline.save_model("p1", model)
    client = TestClient(main.app)
    assert client.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    return client


def test_change_order_does_not_inherit_the_bids_presentation_rounding(rounded_bid):
    """Policy: a bid's round-up step applies to the whole bid, never to a change order.

    Before the fix a 50.00 change order on a bid that rounds to the next 1000 billed 1000.00.
    Every other snapshotted step is kept; the order is priced to the cent.
    """
    frozen = bid_freeze.latest("p1")
    assert any(step["kind"] == "round" and step["round_to"] == 1000 for step in frozen["priced"]["legacy_markup_stack"])
    response = rounded_bid.post("/api/projects/p1/change-orders", json={
        "lines": [{"description": "Fictional extra", "qty": 1, "unit_cost": 50, "category": "labor"}]})
    assert response.status_code == 200, response.text
    co = response.json()
    assert co["totals"]["total"] == "50.00"
    assert all(step["kind"] != "round" for step in co["markup"])
    assert [step["id"] for step in co["markup"]] == [step["id"] for step in frozen["priced"]["legacy_markup_stack"]
                                                      if step["kind"] != "round"]


def test_draft_saved_with_a_round_step_drops_it_on_the_next_edit(rounded_bid, tmp_path):
    co = rounded_bid.post("/api/projects/p1/change-orders", json={
        "lines": [{"id": "l1", "description": "Fictional extra", "qty": 1, "unit_cost": 50, "category": "labor"}]}).json()
    path = tmp_path / "p1/change_orders/CO-001.json"
    legacy = json.loads(path.read_text())
    legacy["markup"].append({"id": "round", "kind": "round", "name": "Round up", "round_to": 1000})
    path.write_text(json.dumps(legacy))
    edited = rounded_bid.patch("/api/projects/p1/change-orders/CO-001", json={"revision": co["revision"], "title": "Edited"})
    assert edited.status_code == 200, edited.text
    assert edited.json()["totals"]["total"] == "50.00"


def test_change_order_create_replays_a_client_request_id(rounded_bid):
    """Opt-in idempotency: the same key and body return the existing order; a reused key conflicts."""
    body = {"client_request_id": "retry-key-0001", "title": "Fictional", "lines": []}
    first = rounded_bid.post("/api/projects/p1/change-orders", json=body).json()
    again = rounded_bid.post("/api/projects/p1/change-orders", json=body).json()
    assert again["id"] == first["id"] == "CO-001"
    assert len(rounded_bid.get("/api/projects/p1/change-orders").json()["orders"]) == 1
    assert rounded_bid.post("/api/projects/p1/change-orders", json={**body, "title": "Other"}).status_code == 409
    assert rounded_bid.post("/api/projects/p1/change-orders", json={"client_request_id": 5}).status_code == 422
    assert rounded_bid.post("/api/projects/p1/change-orders", json={"title": "No key"}).json()["id"] == "CO-002"


def _approved_order(client, unit_cost="5"):
    value = client.post("/api/projects/p1/change-orders", json={"title": "Fictional extra", "lines": [
        {"description": "Fictional work", "category": "labor", "qty": 1, "unit_cost": unit_cost}]}).json()
    for status in ("submitted", "approved"):
        value = client.post(f"/api/projects/p1/change-orders/{value['id']}/status",
                            json={"status": status, "revision": value["revision"]}).json()
    return value


def test_accounting_budget_counts_only_change_orders_on_the_current_bid(rounded_bid):
    """Policy: like change_orders.create, the budget adds approved orders on the current freeze.

    After a reprice (bid #2 re-freezes the estimate) the bid #1 orders are not added
    a second time; they are listed in superseded_orders with a warning instead.
    """
    import accounting_export
    store.update_project("p1", status="won", award={"total": 25})
    first = _approved_order(rounded_bid)
    model, priced, settings = bid_freeze.context_for("p1")
    data = accounting_export.build(model, priced, store.get_project("p1"), settings, change_orders.list_orders("p1"))
    assert data["approved_orders"] == [first["id"]] and data["approved_co_bid"] == "5.00"
    response = rounded_bid.post("/api/projects/p1/bid-freeze/reprice", json={"reason": "Fictional takeoff change"})
    assert response.status_code == 200, response.text
    second = _approved_order(rounded_bid, "7")
    model, priced, settings = bid_freeze.context_for("p1")
    data = accounting_export.build(model, priced, store.get_project("p1"), settings, change_orders.list_orders("p1"))
    assert data["approved_orders"] == [second["id"]] and data["superseded_orders"] == [first["id"]]
    assert data["approved_co_bid"] == "7.00"
    assert any(first["id"] in warning and "bid #1" in warning for warning in data["warnings"])
    # The contract value shown on the Change orders panel follows the same rule.
    contract = rounded_bid.get("/api/projects/p1/change-orders").json()["contract"]
    assert contract["approved_change_orders"] == "7.00" and contract["contract_total"] == "32.00"
    assert contract["approved_count"] == 1 and contract["bid_number"] == 2
    assert contract["superseded_orders"] == [{"id": first["id"], "bid_number": 1}]


# ── equipment billing periods ──────────────────────────────────────────────

@pytest.mark.parametrize("explicit", [False, True])
def test_equipment_period_mismatch_is_unpriced_with_a_rate_issue(explicit):
    """Policy: no implied billing-day conversion between periods.

    A day rate prices day lines, and hour lines through the row's own stated
    hours_per_period (kept: test_pricing_v2 covers 80/day -> 10/hr). The old code
    turned an 80/day rate into 400/week via a hard-coded 40-hour week.
    """
    import costbook
    costbook.put("equipment", "lift", {"name": "Fictional lift", "rate": 80, "period": "day"})
    ref = {"cost_item_ref": "lift"} if explicit else {}
    lines = [EstimateLine(id="D", item="Fictional lift", role="equipment", unit="day", qty=2, **ref),
             EstimateLine(id="W", item="Fictional lift", role="equipment", unit="wk", qty=1, **ref)]
    out = pricing.price_model(WorksheetModel(project_id="fictional-equipment", estimate_lines=lines), pricing.STUB)
    by_id = {line["id"]: line for line in out["lines"]}
    assert by_id["D"]["extended"] == 160
    assert by_id["W"]["extended"] is None and by_id["W"]["matched_by"] == "equipment_period_mismatch"
    assert "rated per day" in by_id["W"]["rate_issue"]


# ── customer library imports ────────────────────────────────────────────────

def _commit_import(kind, data, filename):
    import costbook
    preview = costbook.preview(kind, data, filename)
    assert not preview["row_errors"], preview["row_errors"]
    costbook.commit(preview["preview_id"])
    return preview


def test_blank_import_cells_keep_existing_library_values():
    """Policy: for an existing entry a blank cell is an omission, like an unmapped column.

    It used to reset burden to 0 and overtime to 1. New entries still take defaults,
    and an item's blank price keeps its explicit "unpriced" meaning
    (test_costbook_import_accuracy.test_mapped_blank_is_explicit_and_unmapped_is_preserved).
    """
    import costbook
    costbook.put("labor_classes", "inst", {"name": "Fictional installer", "base_wage": 20, "burden_pct": 25,
                                           "overtime_multiplier": 1.5, "fringe": 2})
    preview = _commit_import("labor_classes", b"Name,Base wage,Burden,Overtime\nFictional installer,24,,\n", "wages.csv")
    saved = costbook.load()["labor_classes"]["inst"]
    assert (saved["base_wage"], saved["burden_pct"], saved["overtime_multiplier"], saved["fringe"]) == (24, 25, 1.5, 2)
    assert any("Blank or merged cells kept" in warning for warning in preview["warnings"])


def test_merged_xlsx_cells_do_not_reset_the_second_entry():
    import io
    import costbook
    import openpyxl
    costbook.put("equipment", "lift", {"name": "Fictional lift", "rate": 80, "period": "day", "vendor": "Fictional rental"})
    costbook.put("equipment", "cart", {"name": "Fictional cart", "rate": 30, "period": "week", "vendor": "Fictional rental"})
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["Name", "Rate", "Period", "Vendor"])
    sheet.append(["Fictional lift", 85, "day", "Fictional rental"])
    sheet.append(["Fictional cart", 35, None, None])
    sheet.merge_cells("D2:D3")
    out = io.BytesIO()
    book.save(out)
    _commit_import("equipment", out.getvalue(), "equipment.xlsx")
    cart = costbook.load()["equipment"]["cart"]
    assert (cart["rate"], cart["period"], cart["vendor"]) == (35, "week", "Fictional rental")


# ── estimate diffs ──────────────────────────────────────────────────────────

def test_cost_code_reassignment_is_one_component_not_removal_plus_new_work(tmp_path, monkeypatch):
    """Policy: a component whose only change is its cost code keeps its identity.

    It used to diff as a credit of the old line plus an unpriced new item. The pair
    now reports one row (before_key, before_cost_code) and the takeoff change order
    charges only the quantity delta at the frozen rate, counting approvals under
    either code.
    """
    import costbook
    from test_generic_diff_identity import approve, create, freeze, model as paint_model, nothing_left
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1/project.json").write_text(json.dumps({"id": "p1", "name": "Fictional", "status": "in_review"}))
    costbook.put("items", "a", {"name": "Fictional A", "unit": "gal", "unit_cost": 5})
    client = TestClient(main.app)

    def coded(qty, code):
        value = paint_model(qty, second=False)
        value.scope_items[0].buildup[0].cost_code = code
        from modules.estimator_guide.engines import takeoff
        return takeoff.run_takeoff(value)

    freeze(client, coded(1, "Old"))
    pipeline.save_model("p1", coded(2, "New"))
    diff = client.get("/api/projects/p1/estimate-diff").json()
    assert len(diff["lines"]) == 1
    row = diff["lines"][0]
    assert row["cost_code"] == "New" and row["before_cost_code"] == "Old" and row["qty_delta"] == 1 and not row["new_item"]
    first = create(client)
    assert [(line["qty"], line["unit_cost"], line["cost_code"]) for line in first["lines"]] == [("1.0", "5.0", "New")]
    approve(client, first)
    assert nothing_left(client)


# ── bid sheet alternates tab ────────────────────────────────────────────────

def test_alternates_tab_states_the_unrounded_base_in_the_bid_currency():
    import openpyxl
    import bidsheet_export
    from display_format import money
    from modules.estimator_guide.model import BidAlternate
    m = WorksheetModel(project_id="fictional-alt", currency="EUR", round_to=1000, labor_margin_pct=0,
                       material_margin_pct=0, tax_rate_pct=0, freight_rate_pct=0,
                       estimate_lines=[EstimateLine(id="L", item="Labor", role="labor", unit="hr", qty=10)],
                       alternates=[BidAlternate(id="alt", label="ALT 1")],
                       addons=[EstimateAddon(id="x", name="Fictional upgrade", qty=1, unit_cost=50, alternate="alt")])
    priced = pricing.price_model(m, pricing.STUB)
    assert priced["totals"]["bid_total"] == 1000 and priced["totals"]["rounding_adj"] == 990
    wb = openpyxl.Workbook()
    bidsheet_export._write_alternates(wb, m, priced=priced)
    text = wb[bidsheet_export.ALT_SHEET]["A2"].value
    assert f"Base bid before rounding: {money(10, 'EUR')}." in text and "$" not in text


# ── purchase orders ─────────────────────────────────────────────────────────

def test_purchase_orders_match_estimate_cents_and_leave_out_subcontracts(tmp_path, monkeypatch):
    """1 x 1.005 was 1.00 in the estimate (float round) but 1.01 on the PO (Decimal
    HALF_UP). The estimate now prices a line as its printed quantity × printed unit cost, half up — 1.01, as
    the grid prints it (e2e round 4) — and the PO carries the estimate's cent.
    A selected subcontract quote is not a vendor purchase and is left out.
    Placeholder-priced lines stay on the PO with their PLACEHOLDER PRICE warning
    (test_po covers that established behavior)."""
    import po
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1/project.json").write_text(json.dumps({"id": "p1", "status": "in_review"}))
    m = WorksheetModel(project_id="p1", finish_price_overrides={"fictional widget": 1.005},
                       estimate_lines=[EstimateLine(id="M", item="Fictional widget", role="finish", unit="ea", qty=1)],
                       subcontract_quotes=[{"id": "q", "package": "Fictional sub package", "amount": 500, "selected": True}])
    pipeline.save_model("p1", m)
    priced = pricing.price_model(m, pricing.STUB)
    widget = next(line for line in priced["lines"] if line["id"] == "M")
    assert widget["extended"] == 1.01
    data = po.build_pos("p1", model=m, priced=priced)
    lines = [line for order in data["orders"] for line in order["lines"]]
    assert [(line["item"], line["extended"]) for line in lines] == [("Fictional widget", "1.01")]

@pytest.mark.parametrize("text,value", [("12.50", 12.5), ("$1,234.56", 1234.56), ("12.50/SF", 12.5),
                                        ("4.10 per SY", 4.1), ("12.50 ea", 12.5),
                                        ("1.234,56", None), ("(12.50)", None), ("$45 per 1,000 SF", None),
                                        ("-5", None), ("1,23", None), ("nan", None)])
def test_feed_prices_parse_plainly_or_not_at_all(text, value):
    """Stripping non-digits read 1.234,56 as 1.23456, lost the (12.50) credit sign and
    turned "$45 per 1,000 SF" into 451000. Ambiguous text is now unpriced."""
    assert pricing._to_price(text) == value


def test_feed_units_are_checked_and_conflicting_duplicates_are_not_chosen():
    feed = pricing._parse_csv("item,unit,price\nFictional tile,SY,9\nFictional grout,,3\n"
                              "Fictional base,,2\nFictional base,,2.5\n", "file:fictional.csv")
    assert feed["units"] == {"fictional tile": "sy"} and feed["conflicts"] == ["fictional base"]
    assert "fictional base" not in feed["items"] and "listed twice" in feed["note"]
    lines = {"sf": EstimateLine(id="a", item="Fictional tile", role="finish", unit="sf", qty=9),
             "lf": EstimateLine(id="b", item="Fictional tile", role="finish", unit="lf", qty=9),
             "any": EstimateLine(id="c", item="Fictional grout", role="finish", unit="bag", qty=1)}
    assert pricing.unit_price_for(lines["sf"], feed) == (1.0, "item")      # 9 per SY = 1 per SF
    assert pricing.unit_price_for(lines["lf"], feed) == (None, "feed_unit_mismatch")
    assert pricing.unit_price_for(lines["any"], feed) == (3.0, "item")    # no stated unit: unchanged
    out = pricing.price_model(WorksheetModel(project_id="fictional-feed", estimate_lines=[lines["sf"], lines["lf"]]), feed)
    by_id = {line["id"]: line for line in out["lines"]}
    assert by_id["a"]["extended"] == 9
    assert by_id["b"]["extended"] is None and "per sy" in by_id["b"]["rate_issue"]


def _bid_project(tmp_path, monkeypatch, status="in_review"):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1/project.json").write_text(json.dumps({"id": "p1", "name": "Fictional project", "status": status}))
    model = WorksheetModel(project_id="p1", finish_price_overrides={"widget": 2},
                           estimate_lines=[EstimateLine(id="EL-0001", item="Widget", role="finish", unit="ea", qty=10)])
    pipeline.save_model("p1", model)
    return model


def test_corrupt_costbook_is_flagged_and_cannot_be_frozen(tmp_path, monkeypatch):
    """Policy: an unreadable library still prices for viewing (no 503 on every estimate),
    but the result is flagged library_unavailable, documents say so, and no bid is
    frozen or repriced from it."""
    import costbook
    model = _bid_project(tmp_path, monkeypatch)
    costbook._path().parent.mkdir(parents=True, exist_ok=True)
    costbook._path().write_text("{not json")
    priced = pricing.price_model(model, pricing.STUB)
    assert priced["library_unavailable"] == "unreadable"
    ctx = proposal_export.build_context(model, {}, {}, priced)
    assert any("cost library could not be read" in note for note in ctx["warnings"])
    response = TestClient(main.app).post("/api/projects/p1/status", json={"status": "submitted"})
    assert response.status_code == 503 and response.json()["detail"]["code"] == "library_unavailable"
    assert store.get_project("p1")["status"] == "in_review" and bid_freeze.latest("p1") is None


def test_unreadable_frozen_copy_of_a_legacy_locked_bid_is_flagged(tmp_path, monkeypatch):
    import costbook
    model = _bid_project(tmp_path, monkeypatch, status="submitted")
    (tmp_path / "p1" / "costbook.frozen.json").write_text("{not json")
    assert pricing.price_model(model, pricing.STUB)["library_unavailable"] == "frozen_copy_unreadable"
    # A readable library is not flagged.
    (tmp_path / "p1" / "costbook.frozen.json").write_text(json.dumps(costbook.load()))
    assert "library_unavailable" not in pricing.price_model(model, pricing.STUB)
