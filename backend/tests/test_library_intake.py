"""Company files handed to the assistant during setup: read once into a bounded summary, staged through the unchanged
costbook importer, committed only by the admin's own click, and kept as reference when the library has no place."""
import csv
import io
import json
import time
import uuid

import openpyxl
import pytest
from fastapi.testclient import TestClient

import agent_tokens
import costbook
import library_intake
import main


@pytest.fixture
def client(monkeypatch):
    import deps
    monkeypatch.setattr(deps, "_reload_roster", lambda **kwargs: None)   # keep the test roster for agent tokens
    return TestClient(main.app)


def _agent():
    """The assistant's own loopback client: its turn token and no session cookie (a shared TestClient would carry the
    person's cookie on the agent's requests, which production never does)."""
    agent = TestClient(main.app, headers={"x-spline-agent-token": agent_tokens.mint_turn("Pat Manager")})
    agent.cookies.clear()       # conftest signs every TestClient in as the manager
    return agent


def _upload(client, name, data, chunk=1 << 20):
    uid = uuid.uuid4().hex
    for offset in range(0, len(data), chunk):
        r = client.post("/api/library/intake/chunks",
                        data={"upload_id": uid, "offset": str(offset), "total": str(len(data)), "filename": name},
                        files={"chunk": (name, data[offset:offset + chunk])})
        assert r.status_code == 200, r.text
    deadline = time.monotonic() + 180   # a scan read offline by the open-source OCR (Node) takes seconds, more on a busy runner
    while time.monotonic() < deadline:
        got = client.get(f"/api/library/intake/{uid}").json()
        if got["status"] in ("ready", "failed"):
            return uid, got
        time.sleep(0.05)
    raise AssertionError("intake read did not finish")


def _workbook() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Materials 2026"
    ws.append(["Acme Flooring price book"])            # a title row and a blank row before the table
    ws.append([])
    ws.append(["Item", "Category", "UOM", "Unit Price", "Vendor"])
    ws.append(["LVT plank 7x48", "finish", "SF", 3.25, "Shaw"])
    ws.append(["Carpet tile 24x24", "finish", "SF", 2.1, "Interface"])
    ws.append(["Adhesive 4 gal", "adhesive", "EA", "=40*2", "Mapei"])   # a formula Excel never saved a value for
    labor = wb.create_sheet("Labor")
    labor.append(["Labor class", "Base wage", "Burden %", "Fringe"])
    labor.append(["Installer", 32, 0.28, 6.5])
    labor["C2"].number_format = "0%"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_a_workbook_is_summarized_staged_and_only_the_admin_imports_it(client):
    uid, got = _upload(client, "Acme price book.xlsx", _workbook(), chunk=4000)
    assert got["status"] == "ready", got
    sheets = {s["name"]: s for s in got["summary"]["sheets"]}
    mats, labor = sheets["Materials 2026"], sheets["Labor"]
    assert mats["header_row"] == 3 and mats["columns"] == ["Item", "Category", "UOM", "Unit Price", "Vendor"]
    assert mats["guess"]["kind"] == "items" and labor["guess"]["kind"] == "labor_classes"
    assert mats["samples"][0] == {"Item": "LVT plank 7x48", "Category": "finish", "UOM": "SF", "Unit Price": "3.25",
                                  "Vendor": "Shaw"}

    agent = _agent()
    body = {"sheet": "Materials 2026", "kind": "items",
            "mapping": {"name": "Item", "unit": "UOM", "unit_cost": "Unit Price", "vendor": "Vendor"}}
    staged = agent.post(f"/api/library/intake/{uid}/preview", json=body)
    assert staged.status_code == 200, staged.text
    p = staged.json()
    assert p["added"] == 2 and p["error_count"] == 0 and p["can_import"]
    assert any("formula there has no saved value (rows 6)" in w for w in p["warnings"])
    assert costbook.load()["items"] == {}, "a preview changes nothing"

    # the assistant can stage; only the person commits
    assert agent.post(f"/api/library/intake/{uid}/import", json={"preview_id": p["preview_id"]}).status_code == 403
    done = client.post(f"/api/library/intake/{uid}/import", json={"preview_id": p["preview_id"]})
    assert done.status_code == 200 and done.json()["applied"] and done.json()["added"] == 2
    prices = {i["name"]: i["unit_cost"] for i in costbook.load()["items"].values()}
    assert prices == {"LVT plank 7x48": 3.25, "Carpet tile 24x24": 2.1}

    labor_preview = agent.post(f"/api/library/intake/{uid}/preview", json={
        "sheet": "Labor", "kind": "labor_classes",
        "mapping": {"name": "Labor class", "base_wage": "Base wage", "burden_pct": "Burden %", "fringe": "Fringe"}}).json()
    assert labor_preview["added"] == 1 and labor_preview["error_count"] == 0
    client.post(f"/api/library/intake/{uid}/import", json={"preview_id": labor_preview["preview_id"]})
    installer = next(iter(costbook.load()["labor_classes"].values()))
    assert installer["burden_pct"] == 28 and installer["base_wage"] == 32


def test_mapping_must_use_real_fields_and_columns(client):
    uid, _ = _upload(client, "book.xlsx", _workbook())
    r = client.post(f"/api/library/intake/{uid}/preview", json={
        "sheet": "Materials 2026", "kind": "items", "mapping": {"unit_cost": "Price (made up)"}})
    assert r.status_code == 422 and "exact column names" in r.json()["detail"]
    r = client.post(f"/api/library/intake/{uid}/preview", json={"sheet": "Nope", "kind": "items"})
    assert r.status_code == 422


def _big_csv(rows: int) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["SKU", "Description", "Division", "Price"])
    for i in range(rows):
        w.writerow([f"S{i:06d}", f"Part {i}", "09" if i % 50 == 0 else "26", f"{1 + i % 7}.50"])
    return buf.getvalue().encode()


def test_a_sheet_over_the_cost_book_ceiling_imports_through_a_filter(client):
    uid, got = _upload(client, "supplier.csv", _big_csv(25_000), chunk=256 * 1024)
    sheet = got["summary"]["sheets"][0]
    assert sheet["row_count"] == 25_000 and sheet["guess"]["kind"] == "items"
    body = {"sheet": sheet["name"], "kind": "items", "mapping": {"code": "SKU", "name": "Description", "unit_cost": "Price"}}
    r = client.post(f"/api/library/intake/{uid}/preview", json=body)
    assert r.status_code == 422 and "25,000 rows" in r.json()["detail"] and "filter" in r.json()["detail"]
    r = client.post(f"/api/library/intake/{uid}/preview", json={**body, "filter": {"column": "Division", "values": ["09"]}})
    assert r.status_code == 200 and r.json()["added"] == 500


def test_a_file_with_no_place_is_kept_and_reported_without_its_contents(client, monkeypatch):
    sent = []
    monkeypatch.setattr(library_intake, "report_unplaced", lambda *a: sent.append(a))
    uid, _ = _upload(client, "Markups by customer.csv", b"Customer,Markup\nBigCo,12%\n")
    agent = _agent()
    r = agent.post(f"/api/library/intake/{uid}/keep",
                    json={"what": "markup rules per customer", "why": "no markup-by-customer setting"})
    assert r.status_code == 200
    for _ in range(50):
        if sent:
            break
        time.sleep(0.02)
    assert sent == [("Markups by customer.csv", "markup rules per customer", "no markup-by-customer setting")]
    docs = client.get("/api/library/reference-documents").json()["documents"]
    assert [d["filename"] for d in docs] == ["Markups by customer.csv"] and docs[0]["what"] == "markup rules per customer"


def test_assembly_drafts_are_validated_and_added_only_by_the_admin(client):
    uid, _ = _upload(client, "book.xlsx", _workbook())
    agent = _agent()
    bad = {"name": "LVT glue-down", "trade": "flooring", "measure_kind": "area",
           "components": [{"item": "LVT", "unit": "sf", "basis": "area_sf", "cost_item_ref": "missing"}]}
    good = {"name": "LVT float", "trade": "flooring", "measure_kind": "area",
            "components": [{"item": "LVT plank", "unit": "sf", "basis": "area_sf", "waste_pct": 0.05}]}
    r = agent.post(f"/api/library/intake/{uid}/assemblies", json={"assemblies": [bad, good]}).json()
    assert [d["ok"] for d in r["drafts"]] == [False, True] and "cost item does not exist" in r["drafts"][0]["error"]
    assert agent.post(f"/api/library/intake/{uid}/assemblies/1/add").status_code == 403
    saved = client.post(f"/api/library/intake/{uid}/assemblies/1/add")
    assert saved.status_code == 200 and saved.json()["name"] == "LVT float"
    again = client.post(f"/api/library/intake/{uid}/assemblies/1/add")
    assert again.json()["id"] == saved.json()["id"], "adding twice is one assembly"


def test_another_admins_file_is_not_found_and_bad_uploads_are_refused(client):
    uid = uuid.uuid4().hex
    r = client.post("/api/library/intake/chunks", data={"upload_id": uid, "offset": "0", "total": "5", "filename": "x.exe"},
                    files={"chunk": ("x.exe", b"MZ...")})
    assert r.status_code == 415
    r = client.post("/api/library/intake/chunks", data={"upload_id": uid, "offset": "3", "total": "5", "filename": "x.csv"},
                    files={"chunk": ("x.csv", b"a,b")})
    assert r.status_code == 409
    assert client.get(f"/api/library/intake/{uuid.uuid4().hex}").status_code == 404
    assert client.get("/api/library/intake/../../etc").status_code == 404


def _pdf_price_list() -> bytes:
    import io
    from reportlab.pdfgen import canvas
    out = io.BytesIO()
    page = canvas.Canvas(out, pagesize=(612, 792))
    rows = [["Item", "Unit", "Price"], ["Base 4in vinyl", "LF", "$1.10"], ["Cove cap", "LF", "$0.85"],
            ["Transition strip", "EA", "$12.00"]]
    x0, top, w, h = 72, 692, 150, 24
    page.setLineWidth(0.8)
    page.setFont("Helvetica", 10)
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            page.rect(x0 + c * w, top - (r + 1) * h, w, h)
            page.drawString(x0 + c * w + 4, top - (r + 1) * h + 8, text)
    page.save()
    return out.getvalue()


def test_a_pdf_price_list_table_is_read_and_staged(client):
    uid, got = _upload(client, "vendor quote.pdf", _pdf_price_list())
    assert got["status"] == "ready", got
    table = got["summary"]["sheets"][0]
    assert table["columns"] == ["Item", "Unit", "Price"] and table["row_count"] == 3
    p = client.post(f"/api/library/intake/{uid}/preview", json={
        "sheet": table["name"], "kind": "items", "mapping": {"name": "Item", "unit": "Unit", "unit_cost": "Price"}}).json()
    assert p["added"] == 3 and p["error_count"] == 0


@pytest.mark.plan_reading_locked
def test_a_locked_company_imports_a_pdf_price_list(client, monkeypatch):
    """The free estimating path (option B condition 4): a company with no Kentucky AI features, not even signed in, reads
    a vendor's PDF price list (its text layer, read on this computer) and imports it. This runs in the public build,
    where the Plan Indexer's readers are absent."""
    import kentucky_ai
    import plan_reading
    signed_out = {"signed_in": False, "account": None, "features": {f: False for f in kentucky_ai.FEATURES},
                  "teams": None, "error": None}
    monkeypatch.setattr(kentucky_ai, "me", lambda force=False: signed_out)
    assert not plan_reading.allowed()
    with pytest.raises(kentucky_ai.PaidFeatureLocked):
        plan_reading.require()
    uid, got = _upload(client, "vendor quote.pdf", _pdf_price_list())
    assert got["status"] == "ready", got
    table = got["summary"]["sheets"][0]
    assert table["columns"] == ["Item", "Unit", "Price"] and table["row_count"] == 3
    mapping = {"sheet": table["name"], "kind": "items", "mapping": {"name": "Item", "unit": "Unit", "unit_cost": "Price"}}
    p = client.post(f"/api/library/intake/{uid}/preview", json=mapping).json()
    assert p["added"] == 3 and p["error_count"] == 0
    r = client.post(f"/api/library/intake/{uid}/import", json={"preview_id": p["preview_id"]})
    assert r.status_code == 200, r.text
    assert r.json()["kind"] == "items" and r.json()["sheet"] == table["name"]


def _scanned(kind: str) -> bytes:
    """The fictional price list as a scan: rendered to pixels (no text layer left) and saved as a PDF or a JPG photo."""
    import io
    import pypdfium2 as pdfium
    image = pdfium.PdfDocument(_pdf_price_list())[0].render(scale=200 / 72).to_pil().convert("RGB")
    out = io.BytesIO()
    if kind == "pdf":
        image.save(out, "PDF", resolution=200.0)
    else:
        image.save(out, "JPEG", quality=90)
    return out.getvalue()


@pytest.mark.plan_reading_locked
@pytest.mark.parametrize("name, kind", [("scanned price list.pdf", "pdf"), ("quote photo.jpg", "jpg")])
def test_a_locked_company_imports_a_scanned_price_list_and_a_quote_photo(client, monkeypatch, name, kind):
    """Cost lists, quotes and labor rates import free in any format, scans included (owner): a company with no Kentucky
    AI features, not signed in, reads a scanned price list and a photo of a quote by OCR and imports it. Signed in, any
    account's scan is read by Kentucky AI's free price-list reader; signed out (here) it is read on this computer by the
    open-source app's OCR (os_ocr.py), marked offline. Runs in the public build."""
    import kentucky_ai
    import plan_reading
    signed_out = {"signed_in": False, "account": None, "features": {f: False for f in kentucky_ai.FEATURES},
                  "teams": None, "error": None}
    monkeypatch.setattr(kentucky_ai, "me", lambda force=False: signed_out)
    assert not plan_reading.allowed()
    data = _scanned(kind)
    import pypdfium2 as pdfium
    if kind == "pdf":       # a real scan: no text on the page, only pixels
        page = pdfium.PdfDocument(data)[0]
        assert page.get_textpage().count_chars() == 0
    uid, got = _upload(client, name, data)
    assert got["status"] == "ready", got
    table = got["summary"]["sheets"][0]
    assert table["columns"] == ["Item", "Unit", "Price"] and table["row_count"] == 3, table
    mapping = {"sheet": table["name"], "kind": "items", "mapping": {"name": "Item", "unit": "Unit", "unit_cost": "Price"}}
    p = client.post(f"/api/library/intake/{uid}/preview", json=mapping).json()
    assert p["added"] == 3 and p["error_count"] == 0, p
    # not signed in, so Kentucky AI's price-list reader is not asked: the open-source OCR read it here, and says so
    assert any("Read offline" in w and "accuracy may be lower" in w for w in p["warnings"]), p["warnings"]
    if any(q["type"] == "uncertain" for q in p["questions"]):   # a word OCR was unsure of: the person checks it
        p = client.post(f"/api/library/intake/{uid}/preview", json={**mapping, "resolutions": {"uncertain": "keep"}}).json()
        assert p["added"] == 3 and p["error_count"] == 0, p
    r = client.post(f"/api/library/intake/{uid}/import", json={"preview_id": p["preview_id"]})
    assert r.status_code == 200, r.text


def test_guess_kind_reads_column_names():
    assert library_intake.guess_kind(["Crew", "Labor class", "Count"])["kind"] == "crews"
    assert library_intake.guess_kind(["Cost code", "Description", "Division"])["kind"] == "cost_codes"
    assert library_intake.guess_kind(["Jurisdiction", "Tax rate"])["kind"] == "taxes"
    assert library_intake.guess_kind(["Foo", "Bar"])["kind"] == "unknown"


def test_files_never_kept_are_pruned_after_a_month_and_kept_ones_stay(client, monkeypatch):
    monkeypatch.setattr(library_intake, "report_unplaced", lambda *a: None)
    old, _ = _upload(client, "old.csv", b"a,b\n1,2\n")
    kept, _ = _upload(client, "kept.csv", b"a,b\n1,2\n")
    client.post(f"/api/library/intake/{kept}/keep", json={"what": "x", "why": "y"})
    for uid in (old, kept):
        meta = library_intake._meta(uid)
        meta["created_at"] = "2020-01-01T00:00:00+00:00"
        library_intake._save(meta)
    _upload(client, "new.csv", b"a,b\n1,2\n")
    assert client.get(f"/api/library/intake/{old}").status_code == 404
    assert client.get(f"/api/library/intake/{kept}").status_code == 200
