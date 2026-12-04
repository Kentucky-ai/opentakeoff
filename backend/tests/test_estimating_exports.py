"""Fictional export fixtures. Saved quantities and dollars must travel together."""
import csv
import io
import json

import pytest
from docx import Document
from fastapi.testclient import TestClient
from openpyxl import load_workbook

import accounting_export
import bid_freeze
import bid_summary
import main
import pricing
import proposal_docx
import proposal_export
import store
import takeoff_export
from money import decimal
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateLine, Measure, ScopeItem, WorksheetModel


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1/project.json").write_text(json.dumps({"id": "p1", "name": "Fictional export project", "status": "in_review"}))
    model = WorksheetModel(project_id="p1", labor_margin_pct=20, material_margin_pct=20,
                           tax_rate_pct=0, freight_rate_pct=0,
                           scope_items=[ScopeItem(id="s", finish_tag="X", measure=Measure(area_sf=10))],
                           estimate_lines=[EstimateLine(id="m", item="=HYPERLINK(\"fictional\")", role="finish",
                                                        scope_item_ref="s", finish_tag="X", cost_code="@fictional", unit="sf", qty=10)],
                           finish_price_overrides={'=hyperlink("fictional")': 2})
    pipeline.save_model("p1", model)
    return TestClient(main.app)


def context():
    model, priced, settings = bid_freeze.context_for("p1")
    return model, priced, store.get_project("p1"), settings


def test_quantity_only_json_does_not_leak_frozen_money(client):
    assert client.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    value = client.get("/api/projects/p1/exports/takeoff.json").json()
    assert value["lines"][0]["qty"] == 10 and value["measures"][0]["area_sf"] == 10
    def scan(value):
        if isinstance(value, dict):
            assert not set(value) & {"totals", "unit_price", "extended", "bid_total", "total", "unit_cost"}
            for child in value.values():
                scan(child)
        elif isinstance(value, list):
            for child in value:
                scan(child)
    scan(value)
    assert value["freeze"]["verified"] is True


@pytest.mark.parametrize("prices", ["none", "cost", "bid"])
@pytest.mark.parametrize("format", ["csv", "xlsx", "json"])
def test_takeoff_files_and_frozen_context(client, monkeypatch, prices, format):
    assert client.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    old = context()[1]
    live = pipeline.load_model("p1")
    live.scope_items[0].measure.area_sf = 100
    live.estimate_lines[0].qty = 100
    live.finish_price_overrides = {'=hyperlink("fictional")': 99}
    pipeline.save_model("p1", live)
    response = client.get(f"/api/projects/p1/exports/takeoff.{format}?prices={prices}")
    assert response.status_code == 200, response.text
    if format == "json":
        data = response.json()
        assert data["lines"][0]["qty"] == 10 and data["lines"][0]["area_sf"] == 10
        if prices != "none":
            assert data["totals"]["bid_total"] == old["totals"]["bid_total"]
    else:
        if format == "xlsx":
            book = load_workbook(io.BytesIO(response.content))
            values = list(book["Takeoff"].values)
            assert all(c.data_type != "f" for ws in book for row in ws for c in row)
        else:
            values = list(csv.reader(io.StringIO(response.text)))
            assert values[1][values[0].index("item")].startswith("'=HYPERLINK")
            assert values[1][values[0].index("cost_code")].startswith("'@fictional")
        assert str(values[1][values[0].index("qty")]) in ("10", "10.0")
        assert ("unit_price" in values[0]) == (prices != "none")


def test_bid_components_match_proposal_and_shared_charges_are_explicit(client):
    model, priced, record, settings = context()
    model.overhead_pct = 10
    priced = pricing.price_model(model)
    ctx = proposal_export.build_context(model, record, settings, priced)
    data = takeoff_export.build(model, priced, record, settings, prices="bid")
    assert data["lines"][0]["extended"] == ctx["material_lines"][0]["extended"]
    assert data["totals"]["bid_total"] == ctx["totals"]["bid_total"]
    assert "shared" in data["note"].lower()


def test_takeoff_keeps_pre_waste_measure_separate_from_purchase_units(client):
    model, priced, record, settings = context()
    model.estimate_lines[0].base_qty = 40
    model.estimate_lines[0].basis = "area_sf"
    model.estimate_lines[0].coverage = 20
    model.estimate_lines[0].qty = 2
    priced = pricing.price_model(model)
    data = takeoff_export.build(model, priced, record, settings)
    assert data["lines"][0]["base_qty"] == 40 and data["lines"][0]["qty"] == 2
    assert data["lines"][0]["basis"] == "area_sf" and data["lines"][0]["coverage"] == 20


def doc_text(content):
    doc = Document(io.BytesIO(content))
    return doc, "\n".join([p.text for p in doc.paragraphs] + [c.text for t in doc.tables for r in t.rows for c in r.cells])


def test_docx_opens_matches_pdf_template_and_frozen_total(client):
    assert client.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    model, priced, rec, settings = context()
    response = client.get("/api/projects/p1/proposal?format=docx")
    assert response.status_code == 200, response.text
    doc, text = doc_text(response.content)
    assert f"${priced['totals']['bid_total']:,.2f}" in text
    assert "Fictional export project" in text and doc.tables
    ctx = proposal_export.build_context(model, rec, settings, priced)
    custom = proposal_docx.build(ctx, {"body": "# Custom offer\n\nHello {{client_name}}. **We quote {{base_bid}}.**\n\n{{cost_breakdown}}\n\n{{signature}}"})
    doc, text = doc_text(custom)
    assert "Custom offer" in text and f"We quote ${priced['totals']['bid_total']:,.2f}." in text
    assert "Materials & Quantities" not in text
    _, sample = doc_text(proposal_docx.build(proposal_export.sample_context()))
    # one term, page-neutral, on page one and at the end (e2e round 4: "Bid Amount" vs "Bid Total")
    assert "Base Bid Total (excludes alternates)" in sample and "alternates on page 1" not in sample and "Bid Amount" not in sample


def test_bid_summary_markup_steps_readiness_and_render(client, tmp_path):
    data = bid_summary.build(*context())
    assert data["steps"][-1]["total"] == data["totals"]["bid_total"]
    response = client.get("/api/projects/p1/exports/bid-summary?format=html")
    assert response.status_code == 200 and "Markup stack" in response.text and "Readiness" in response.text
    assert "&quot;fictional&quot;" not in response.text  # summary groups by category and code, not line labels
    from pdf_render import html_to_pdf
    source, pdf = tmp_path / "summary.html", tmp_path / "summary.pdf"
    source.write_text(response.text)
    assert html_to_pdf(source, pdf)
    assert pdf.read_bytes().startswith(b"%PDF")


def test_accounting_approved_cos_decimal_reconciliation(client):
    orders = [{"id": "CO-001", "status": "approved", "verified": True, "currency": "USD",
               "lines": [{"category": "material", "cost_code": "@fictional", "extended": "0.10"}],
               "totals": {"total": "0.13"}},
              {"id": "CO-002", "status": "draft", "verified": None, "currency": "USD", "lines": [], "totals": {"total": "99.00"}}]
    data = accounting_export.build(*context(), orders)
    assert sum(decimal(r["approved_co_bid"]) for r in data["rows"]) == decimal("0.13")
    assert sum(decimal(r["bid_budget"]) for r in data["rows"]) == decimal(data["bid_budget"])
    assert data["approved_orders"] == ["CO-001"]
    orders[0]["verified"] = False
    with pytest.raises(Exception) as exc:
        accounting_export.build(*context(), orders)
    assert exc.value.status_code == 409


@pytest.mark.parametrize("profile", ["generic", "quickbooks", "sage", "procore"])
def test_profile_mapping_roundtrip_csv_guard_and_xlsx(client, profile):
    preset = accounting_export.defaults(profile)
    preset["columns"] = [{"header": "=Header", "field": "cost_code"}, {"header": "Account", "field": "account"},
                         {"header": "Budget", "field": "bid_budget"}, {"header": "Literal", "constant": "+fictional"}]
    preset["account_map"] = {"@fictional": "=fictional"}
    assert accounting_export.save_preset(profile, preset) == accounting_export.get_preset(profile)
    data = accounting_export.build(*context(), [])
    result = list(csv.reader(io.StringIO(accounting_export.csv(data, preset))))
    assert result[0][0] == "'=Header" and result[1][:2] == ["'@fictional", "'=fictional"]
    assert result[1][3] == "'+fictional"
    book = load_workbook(io.BytesIO(accounting_export.xlsx(data, preset)))
    assert all(cell.data_type != "f" for ws in book for row in ws for cell in row)
    for format in ("csv", "xlsx"):
        response = client.get(f"/api/projects/p1/exports/accounting?profile={profile}&format={format}")
        assert response.status_code == 200 and "Verify" in response.headers["x-otp-import-warning"]


def test_account_mapping_groups_duplicate_accounts_without_losing_cents(client):
    preset = accounting_export.defaults("sage")
    preset["account_map"] = {"A": "100", "B": "100"}
    data = {"rows": [{"cost_code": code, "category": "material", "project_id": "p1", "cost_budget": amount} for code, amount in [("A", "0.10"), ("B", "0.20")]]}
    values = accounting_export.mapped_rows(data, preset)
    assert len(values) == 2 and values[1][-1] == decimal("0.30")


def test_accounting_api_reads_real_approved_ledger_and_refuses_tampering(client, tmp_path):
    assert client.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    store.update_project("p1", status="won", award={"total": 25})
    created = client.post("/api/projects/p1/change-orders", json={"title": "Fictional extra", "lines": [
        {"description": "Extra paint", "category": "material", "cost_code": "Paint", "qty": 2, "unit": "gal", "unit_cost": "0.10"}]})
    assert created.status_code == 200, created.text
    value = created.json()
    for status in ("submitted", "approved"):
        response = client.post(f"/api/projects/p1/change-orders/{value['id']}/status", json={"status": status, "revision": value["revision"]})
        assert response.status_code == 200, response.text
        value = response.json()
    data = client.get("/api/projects/p1/exports/accounting").text
    rows = list(csv.DictReader(io.StringIO(data)))
    base = client.post("/api/projects/p1/priced-estimate").json()["totals"]["bid_total"]
    assert sum(decimal(r["Bid Budget"]) for r in rows) == decimal(base) + decimal(value["totals"]["total"])
    path = tmp_path / "p1/change_orders" / (value["id"] + ".json")
    altered = json.loads(path.read_text()); altered["totals"]["total"] = "999.00"; path.write_text(json.dumps(altered))
    assert client.get("/api/projects/p1/exports/accounting").status_code == 409


def test_procore_groups_categories_mapped_to_same_wbs_cost_type():
    preset = accounting_export.defaults("procore")
    preset["cost_type_map"] = {"labor": "L", "material": "L"}
    rows = [{"cost_code": "Paint", "category": category, "description": category.title(), "cost_budget": amount}
            for category, amount in [("labor", "0.10"), ("material", "0.20")]]
    values = accounting_export.mapped_rows({"rows": rows}, preset)
    assert len(values) == 2 and values[1][-1] == decimal("0.30")
    assert values[1][2] == "Labor + Material"


def test_accounting_returns_a_clear_bound_error_without_changing_legacy_pricing(client):
    model = pipeline.load_model("p1")
    model.estimate_lines[0].qty = 1_000_000_000_000
    pipeline.save_model("p1", model)
    priced = client.post("/api/projects/p1/priced-estimate")
    assert priced.status_code == 200 and priced.json()["totals"]["bid_total"] == 2_500_000_000_000
    exported = client.get("/api/projects/p1/exports/accounting")
    assert exported.status_code == 422 and "supported bounds" in exported.json()["detail"]


@pytest.mark.parametrize("stack", [False, True])
def test_accounting_cost_budget_keeps_saved_cost_stage_charges(client, stack):
    model, priced, rec, settings = context()
    model.freight_rate_pct = 10
    if stack:
        model.escalation_pct = 10
    priced = pricing.price_model(model)
    expected = "24.20" if stack else "22.00"
    assert decimal(priced["totals"]["cost"]) == decimal(expected)
    data = accounting_export.build(model, priced, rec, settings, [])
    assert sum(decimal(row["cost_budget"]) for row in data["rows"]) == decimal(expected)
    assert sum(decimal(row["bid_budget"]) for row in data["rows"]) == decimal(priced["totals"]["bid_total"])


def test_frozen_category_exports_do_not_adopt_later_margin_or_rate_edits(client):
    model = pipeline.load_model("p1")
    model.material_margin_pct = 0
    model.equipment_margin_pct = 50
    model.estimate_lines.append(EstimateLine(id="eq", item="Fictional lift", role="equipment",
        cost_category="equipment", scope_item_ref="s", finish_tag="X", unit="day", qty=100))
    model.finish_price_overrides = {'=hyperlink("fictional")': 10, 'fictional lift': 1}
    pipeline.save_model("p1", model)
    assert client.post("/api/projects/p1/status", json={"status": "submitted"}).status_code == 200
    frozen = client.get("/api/projects/p1/exports/takeoff.json?prices=bid").json()
    assert {line["id"]: line["extended"] for line in frozen["lines"]} == {"m": 100, "eq": 200}
    model.equipment_margin_pct = 0
    model.finish_price_overrides['fictional lift'] = 99
    pipeline.save_model("p1", model)
    after = client.get("/api/projects/p1/exports/takeoff.json?prices=bid").json()
    assert after == frozen
    assert after["freeze"]["verified"] is True
    exported_model, priced, rec, settings = context()
    budget = accounting_export.build(exported_model, priced, rec, settings, [])
    assert sum(decimal(row["base_bid"]) for row in budget["rows"]) == decimal(300)


def test_company_presets_are_admin_only_and_project_exports_are_readable(client):
    import users
    preset = accounting_export.defaults("generic")
    assert client.put("/api/library/accounting-presets/generic", json=preset).status_code == 200
    client.cookies.set("spline_session", users.make_token("Sam Estimator"))
    assert client.get("/api/library/accounting-presets/generic").status_code == 200
    assert client.put("/api/library/accounting-presets/generic", json=preset).status_code == 403


def test_exports_validate_auth_missing_project_and_formats(client, monkeypatch):
    for path in ("exports/takeoff.json", "exports/accounting", "exports/bid-summary"):
        assert client.get(f"/api/projects/missing/{path}").status_code == 404
    assert client.get("/api/projects/p1/exports/takeoff.csv?prices=garbage").status_code == 422
    assert client.get("/api/projects/p1/proposal?format=garbage").status_code == 400
    import library_api
    monkeypatch.setattr(library_api, "is_real_manager", lambda request: False)
    assert client.put("/api/library/accounting-presets/generic", json={}).status_code == 403
    client.cookies.clear()
    assert client.get("/api/projects/p1/exports/takeoff.csv").status_code == 401


@pytest.mark.parametrize("value", [{"columns": []}, {"columns": [{"header": "x", "field": "nope"}]},
                                    {"columns": [{"header": "x", "constant": float("inf")}]},
                                    {"account_map": {"a": 2}}])
def test_preset_validation(value):
    with pytest.raises(Exception) as exc:
        accounting_export.validate("generic", value)
    assert exc.value.status_code == 422


def test_control_characters_from_plan_text_cannot_break_word_or_excel_files(client):
    """PDF text extraction can leave form feeds, bells and NULs in labels. XML 1.0 cannot carry them,
    so python-docx and openpyxl used to raise (HTTP 500) for the whole download."""
    model = pipeline.load_model("p1")
    model.estimate_lines[0].item = "Tile\x07 \x0bfield\x00"
    model.exclusions = ["By owner\x0c", "Abate\x1fment"]
    model.finish_price_overrides = {"tile\x07 \x0bfield\x00": 2}
    pipeline.save_model("p1", model)
    store.update_project("p1", name="Clinic\x07 \x0b\x00 fit-out")
    for url in ("/exports/takeoff.xlsx?prices=bid", "/exports/accounting?format=xlsx", "/exports/accounting?profile=procore&format=xlsx",
                "/exports/takeoff.csv", "/exports/bid-summary?format=html", "/proposal?format=docx"):
        response = client.get("/api/projects/p1" + url)
        assert response.status_code == 200, (url, response.status_code, response.text[:200])
    book = load_workbook(io.BytesIO(client.get("/api/projects/p1/exports/takeoff.xlsx").content))
    assert not any(ch in str(c.value) for ws in book for row in ws for c in row for ch in "\x07\x0b\x00")
    doc, text = doc_text(client.get("/api/projects/p1/proposal?format=docx").content)
    assert "Clinic" in text and "fit-out" in text and "\x07" not in text and "By owner" in text


def test_large_takeoff_workbook_builds_in_linear_time():
    """openpyxl's ws.max_row scans every cell, so asking it per appended row made a 9,000-line
    takeoff take about 80 seconds (3,000 rows x 30 columns: 3.6 s; 6,000: ~15 s). Linear it is ~0.4 s.

    Timed against a baseline in the same process, interleaved with it (five pairs, fastest of each): the baseline writes
    the same cells with ws.cell and nothing else, the least any writer must do. Both are timed in this thread's CPU
    time (time.thread_time), not wall time: a wall-clock budget failed at load average 100+ across sweeps, and a
    wall-clock ratio still read 6-16 under xdist -n 8 at load ~30, where the scheduler stalls one half of a pair and
    not the other. Idle the ratio is about 1.2; the per-row max_row bug is about 40x and a writer made 10x slower
    about 12x."""
    import time
    from openpyxl import Workbook
    rows = [[f"=cell {i}" if c == 0 else i * c for c in range(30)] for i in range(6000)]

    def baseline():
        ws = Workbook().create_sheet("Baseline")
        for r, row in enumerate(rows, 1):
            for c, value in enumerate(row, 1):
                ws.cell(row=r, column=c, value=value)

    import gc
    builds, baselines, ws = [], [], None
    gc.collect()
    gc.disable()   # after 8,000 earlier tests the heap is large, and a full collection landing in one half of a pair skews it
    try:
        for _ in range(5):
            started = time.thread_time()
            ws = takeoff_export.sheet(Workbook(), "Big", rows)
            builds.append(time.thread_time() - started)
            started = time.thread_time()
            baseline()
            baselines.append(time.thread_time() - started)
    finally:
        gc.enable()
    # Load only ever adds time, so the fastest run of each is the closest to its true cost (timeit's rule). A per-pair
    # median still read 4.3-4.9 on shared CI runners while another pair in the same run read 1.2.
    ratio = min(builds) / max(min(baselines), 1e-6)
    assert ratio < 4, (ratio, builds, baselines)
    assert ws.max_row == 6000 and ws["A1"].data_type == "s" and ws["B2"].value == 1


def test_control_characters_cannot_break_the_bid_sheet(client):
    """The same plan-text control characters made GET /bidsheet a 500: the bid sheet writes text
    through many cells, so every string cell is scrubbed once before the workbook is saved."""
    model = pipeline.load_model("p1")
    model.estimate_lines[0].item = "=Tile\x07 \x0bfield\x00"
    model.exclusions = ["By owner\x0c"]
    pipeline.save_model("p1", model)
    store.update_project("p1", name="Clinic\x07 \x0b\x00 fit-out")
    response = client.get("/api/projects/p1/bidsheet")
    assert response.status_code == 200, response.text[:200]
    book = load_workbook(io.BytesIO(response.content))
    cells = [c for ws in book for row in ws for c in row]
    assert not any(ch in str(c.value) for c in cells for ch in "\x07\x0b\x00\x0c")
    texts = [c for c in cells if isinstance(c.value, str) and "Tile" in c.value]
    assert texts and all(c.data_type == "s" for c in texts)   # scrubbed text stays text, never a formula


def test_accounting_labor_hours_print_as_hours_not_float_noise(client):
    # plumbing trade check 2026-11-21: the budget CSV printed "140.0789200000000023" labor hours (a float's exact binary
    # expansion); hours print to the hundredth of a minute at most, like the estimate (4 places)
    model, priced, record, settings = context()
    priced = {**priced, "lines": [{**line, "role": "labor", "cost_category": "labor", "hours": 223.76 * 0.132}
                                  for line in priced["lines"][:1]] + priced["lines"][1:]}
    data = accounting_export.build(model, priced, record, settings, [])
    hours = [r["labor_hours"] for r in data["rows"] if r["category"] == "labor"]
    assert hours == ["29.5363"], hours   # 223.76 SF x 0.132 h/SF, not 29.536320000000003


def test_estimate_files_list_each_alternate_after_the_base_bid():
    """Plumbing trade check 2026-11-21: the estimate CSV/XLSX carried only the base bid; the alternates (ALT 1 ADD
    $20,264.99, ALT 2 ADD $5,011.36) were on the proposal alone. Each alternate gets its own section after the base total,
    its lines and its ADD/DEDUCT total; the base total row is unchanged."""
    line = {"finish_tag": "FD-1", "trade": "plumbing", "item": "Floor drain", "role": "finish", "cost_category": "material",
            "qty": 37, "unit": "ea", "waste_pct": 0, "unit_price": 254.4, "extended": 9412.8}
    alt = {"id": "alt-1", "label": "ALT 1", "description": "Alternate 1 restrooms", "sign": "add", "total": 20264.99,
           "delta": {"cost": 14798.34},
           "lines": [{"finish_tag": "FD-1 — Alt 1", "item": "Floor drain", "role": "finish", "unit": "ea", "alt_qty": 15.0,
                      "delta_qty": 15.0, "unit_price": 212.0, "delta_cost": 3180.0}]}
    data = {"prices": "bid", "currency": "USD", "lines": [line], "totals": {"labor_bid": 0, "hard_material_bid": 9412.8,
            "bid_total": 33203.78}, "alternates": [alt]}
    rows = takeoff_export.estimate_rows(data)
    flat = [[str(c) for c in r] for r in rows]
    base = next(i for i, r in enumerate(flat) if r[0] == "Bid total")
    assert rows[base][-3] == 33203.78
    after = flat[base + 1:]
    assert any(r[0].startswith("ALT 1") and "Alternate 1 restrooms" in r[0] for r in after)
    assert any(r[0] == "FD-1 — Alt 1" and "15.0" in r for r in after)
    total = next(r for r in rows[base + 1:] if str(r[0]) == "ALT 1 ADD total")
    assert total[-3] == 20264.99
    cost = takeoff_export.estimate_rows({**data, "prices": "cost", "totals": {"labor_cost": 0, "material_cost": 7844}})
    assert next(r for r in cost if str(r[0]) == "ALT 1 ADD total")[-3] == 14798.34
    assert "ALT 1" in takeoff_export.estimate_csv(data)
    # a sell unit price is extended / qty: printed to 4 places, not 254.39999999999998
    noisy = {**data, "lines": [{**line, "unit_price": 254.39999999999998}]}
    assert "254.39999999999998" not in takeoff_export.estimate_csv(noisy) and "254.4" in takeoff_export.estimate_csv(noisy)

def test_estimate_rows_print_unit_prices_without_float_noise():
    """Concrete trade check 2026-11-21: the estimate CSV printed 1.3800000000000001 and 170.7750642673522."""
    import takeoff_export
    data = {"prices": "bid", "lines": [{"finish_tag": "EDGE", "item": "Fictional edge forms", "qty": 420.0, "unit": "lf",
                                        "unit_price": 1.3800000000000001, "extended": 579.6, "cost_category": "material"},
                                       {"finish_tag": "FTG", "item": "Fictional ready-mix", "qty": 15.56, "unit": "cy",
                                        "unit_price": 170.7750642673522, "extended": 2657.26, "cost_category": "material"}]}
    rows = takeoff_export.estimate_rows(data)
    price = rows[0].index("Unit price (USD)")
    assert [r[price] for r in rows[1:3]] == [1.38, 170.7751]


def test_bid_summary_prints_rates_without_float_noise_and_no_false_crew_days(client):
    """Concrete trade check 2026-11-21: a 15% markup stored as a margin printed "13.043478260869565%", and hourly labor
    printed "Crew-days 0.0" beside 783.85 labor hours."""
    data = bid_summary.build(*context())
    data["steps"] = [{**data["steps"][0], "kind": "pct", "rate_pct": 13.043478260869565}]
    data["totals"] = {**data["totals"], "labor_hours": 783.85, "crew_days": 0.0}
    page = bid_summary.render_html(data)
    assert "13.04%" in page and "13.043478" not in page      # the rate as people read it (doors' _rate, one format)
    assert "Crew-days" not in page
    data["totals"]["crew_days"] = 12.5      # crews define crew-days: then they print
    assert "Crew-days 12.5" in bid_summary.render_html(data)


def test_estimate_rows_print_waste_as_a_percent():
    """Concrete trade check 2026-11-21: the "Waste %" column printed 0.05 for 5% waste."""
    import takeoff_export
    rows = takeoff_export.estimate_rows({"prices": "none", "lines": [
        {"finish_tag": "SOG", "item": "Fictional ready-mix", "qty": 29.72, "unit": "cy", "waste_pct": 0.05},
        {"finish_tag": "PUMP", "item": "Fictional pump", "qty": 1, "unit": "ls", "waste_pct": None}]})
    waste = rows[0].index("Waste %")
    assert [r[waste] for r in rows[1:3]] == [5.0, None]
def test_bid_summary_prints_rates_and_hours_as_people_read_them():
    """Doors trade check 2026-11-21: a 15 % markup printed as "Labor margin 13.043478260869565%" and the
    hours as "327.0934 · Crew-days 40.8867" on the internal bid summary."""
    data = {"currency": "USD", "project": {"name": "Fictional openings"}, "company": {"name": "Fictional Co."},
            "totals": {"bid_total": 100.0, "labor_hours": 327.0934, "crew_days": 40.8867, "by_category": {"labor": 50.0},
                       "by_cost_code": {"Unassigned": 50.0}},
            "steps": [{"name": "Labor margin", "kind": "margin", "base": 50.0, "rate_pct": 13.043478260869565, "amount": 7.5, "total": 57.5},
                      {"name": "Profit", "kind": "sell", "base": 57.5, "rate_pct": 5.0, "amount": 2.88, "total": 60.38}],
            "quotes": [], "alternates": [], "freeze": {}, "readiness": {"checks": []}}
    out = bid_summary.render_html(data)
    assert "13.04%" in out and "13.0434" not in out
    assert ">5%<" in out
    assert "Labor hours 327.09 · Crew-days 40.89" in out
