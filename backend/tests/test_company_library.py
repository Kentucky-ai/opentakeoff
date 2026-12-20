"""Company Library — the customer company's own bid sheets and document templates.

Pinned here: uploads refuse anything but a plain .xlsx (macros, wrong types, oversized
files, zip tricks, traversal names); a mapping round-trips; an export fills exactly the
mapped cells of a COPY of the company's workbook and keeps its formulas and formatting;
the built-in sheet's formulas land on the same bid total the pricing engine prints;
templates render with everything escaped; only the company admin writes the library;
and a project's choice persists.
"""
import io
import math
from decimal import ROUND_HALF_UP, Decimal
import re
import zipfile

import openpyxl
import pytest
from fastapi.testclient import TestClient

import company_library as lib
import library_render as lr
import main
import pricing as pricing_mod
import store
import users
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import (EstimateAddon, EstimateLine, FlooringType, Measure, RFI,
                                           ScopeItem, WorksheetModel)

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


# ── fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    (tmp_path / "projects").mkdir()
    monkeypatch.setattr(pricing_mod, "load_pricing", lambda: _feed())
    return TestClient(main.app)


def _as(client, name):
    client.cookies.set("spline_session", users.make_token(name))
    return client


def _feed():
    return {"source": "test", "stub": False, "currency": "USD", "note": "", "flat": None,
            "items": {"lvt labor": 2.0, "lvt-1 field material": 3.5}, "by_role": {}}


def _model(project_id="p"):
    m = WorksheetModel(project_id=project_id, project_name="Sample Office Building")
    m.scope_items = [ScopeItem(id="s1", finish_tag="LVT-1", flooring_type=FlooringType.lvt,
                               measure=Measure(area_sf=1000.0, perimeter_lf=300.0))]
    m.estimate_lines = [
        EstimateLine(id="EL1", item="LVT Labor", role="labor", unit="sq ft", qty=1000.0,
                     finish_tag="LVT-1", scope_item_ref="s1"),
        EstimateLine(id="EL2", item="LVT-1 Field Material", role="finish", unit="sq ft", qty=1080.0,
                     finish_tag="LVT-1", scope_item_ref="s1"),
    ]
    m.addons = [EstimateAddon(id="a1", name="Supervision", qty=2, unit="day", unit_cost=400, section="labor")]
    m.labor_margin_pct, m.material_margin_pct, m.tax_rate_pct, m.freight_rate_pct = 50.0, 20.0, 6.0, 2.0
    return m


def _project(name="Sample Office Building", **fields):
    rec = store.create_project(name, gc="Sample General Contractors")
    if fields:
        store.update_project(rec["id"], **fields)
    pipeline.save_model(rec["id"], _model(rec["id"]))
    return rec["id"]


def _company_sheet(n_rows=12) -> bytes:
    """A company's own bid sheet: a header block with labels, a line table whose Total
    column is a per-row formula, a SUM totals row, a styled cell, a second tab — and a
    PAST JOB's lines still sitting in the table, the way real templates are copies."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Estimate"
    ws["A1"] = "ACME FLOORING — ESTIMATE"
    ws["A1"].font = openpyxl.styles.Font(bold=True, size=18)
    ws["A3"], ws["A4"], ws["A5"] = "Job:", "Client:", "Date:"
    ws["A8"], ws["B8"], ws["C8"], ws["D8"], ws["E8"], ws["F8"] = "Item", "Qty", "Unit", "Kind", "Rate", "Total"
    first, last = 9, 9 + n_rows - 1
    for r in range(first, last + 1):
        ws[f"F{r}"] = f"=B{r}*E{r}"
    ws[f"A{first}"], ws[f"B{first}"], ws[f"E{first}"] = "Old job carpet", 999, 12.5    # a past job's line
    ws[f"A{last + 1}"] = "Total"
    ws[f"F{last + 1}"] = f"=SUM(F{first}:F{last})"
    ws["H1"] = "Grand total"
    ws["H2"] = f"=F{last + 1}"
    wb.create_sheet("Notes")["A1"] = "Company terms live here"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _mapping(**over):
    m = {"sheet": "Estimate",
         "header": {"project_name": "B3", "client_name": "B4", "bid_date": "B5", "company_name": "D1"},
         "lines": {"start_row": 9, "end_row": None,
                   "columns": {"description": "A", "qty": "B", "unit": "C", "kind": "D", "unit_price": "E", "total": "F"},
                   "section_rows": False},
         "totals": {"mode": "formulas"}}
    m.update(over)
    return m


def _upload(client, data, filename="Acme bid sheet.xlsx", name=""):
    return client.post("/api/library/bidsheets", files={"file": (filename, data, XLSX)}, data={"name": name})


def _zip(parts: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for k, v in parts.items():
            z.writestr(k, v)
    return buf.getvalue()


# ── upload validation ─────────────────────────────────────────────────────────

def test_upload_accepts_a_plain_xlsx_and_stores_it_under_a_fixed_name(client):
    r = _upload(client, _company_sheet(), filename="../../../etc/Acme sheet.xlsx")
    assert r.status_code == 200, r.text
    meta = r.json()
    assert re.fullmatch(r"[a-z0-9]{12}", meta["id"])
    assert "/" not in meta["original_filename"] and ".." not in meta["original_filename"].split(" ")[0]
    assert meta["mapped"] is False and meta["default"] is False
    stored = lib.root() / "bidsheets" / meta["id"] / "workbook.xlsx"
    assert stored.exists() and zipfile.is_zipfile(stored)
    # nothing landed anywhere but the library folder
    assert not (lib.root().parent.parent / "etc").exists()


@pytest.mark.parametrize("filename,data,status,word", [
    ("bid.csv", b"a,b\n1,2\n", 415, ".xlsx"),
    ("bid.xls", b"\xd0\xcf\x11\xe0" + b"\0" * 100, 415, ".xlsx"),
    ("bid.xlsm", b"PK", 415, "macro"),
    ("bid.xlsx", b"not a zip at all", 415, "valid"),
])
def test_upload_refuses_wrong_types(client, filename, data, status, word):
    r = _upload(client, data, filename=filename)
    assert r.status_code == status
    assert word in r.json()["detail"]


def test_upload_refuses_a_macro_workbook_renamed_to_xlsx(client):
    good = zipfile.ZipFile(io.BytesIO(_company_sheet()))
    parts = {n: good.read(n) for n in good.namelist()}
    parts["xl/vbaProject.bin"] = b"\0" * 64
    r = _upload(client, _zip(parts))
    assert r.status_code == 415 and "macro" in r.json()["detail"]
    parts.pop("xl/vbaProject.bin")
    parts["[Content_Types].xml"] = parts["[Content_Types].xml"].replace(
        b"sheet.main+xml", b"sheet.macroEnabled.main+xml")
    r = _upload(client, _zip(parts))
    assert r.status_code == 415 and "macro" in r.json()["detail"]


def test_upload_refuses_oversized_and_zip_bombs(client):
    r = _upload(client, b"PK" + b"\0" * (lib.MAX_XLSX_BYTES + 10))
    assert r.status_code == 413
    bomb = _zip({"[Content_Types].xml": "x", "xl/huge.xml": "A" * (lib.MAX_XLSX_UNZIPPED + 1024)})
    assert len(bomb) < lib.MAX_XLSX_BYTES
    r = _upload(client, bomb)
    assert r.status_code in (413, 415)


def test_ids_that_could_walk_the_filesystem_are_404(client):
    for bad in ("..%2F..%2Fetc", "%2E%2E", "ABC", "a" * 40, "x.y"):
        assert client.get(f"/api/library/bidsheets/{bad}").status_code == 404, bad
    with pytest.raises(lib.LibraryError):
        lib.check_id("../x")


def test_sanitize_filename():
    assert lib.sanitize_filename("..\\..\\secret/../My Sheet <v2>.xlsx") == "My Sheet _v2_.xlsx"
    assert lib.sanitize_filename("") == "file"
    assert lib.sanitize_filename(".hidden.xlsx") == "hidden.xlsx"


# ── mapping ───────────────────────────────────────────────────────────────────

def test_mapping_saves_validates_and_reads_back(client):
    sid = _upload(client, _company_sheet()).json()["id"]
    pv = client.get(f"/api/library/bidsheets/{sid}/preview").json()
    assert pv["sheets"] == ["Estimate", "Notes"] and pv["rows"][0][0] == "ACME FLOORING — ESTIMATE"
    assert "F9" in pv["formulas"] and "F21" in pv["formulas"]
    assert client.put(f"/api/library/bidsheets/{sid}/mapping", json=_mapping(sheet="Nope")).status_code == 422
    bad = _mapping()
    bad["header"]["project_name"] = "B3; DROP"
    r = client.put(f"/api/library/bidsheets/{sid}/mapping", json=bad)
    assert r.status_code == 422 and "project_name" in r.json()["detail"]
    r = client.put(f"/api/library/bidsheets/{sid}/mapping", json=_mapping())
    assert r.status_code == 200 and r.json()["mapped"] is True
    got = client.get(f"/api/library/bidsheets/{sid}").json()
    assert got["mapping"]["header"]["client_name"] == "B4"
    assert got["mapping"]["lines"]["columns"]["unit_price"] == "E"
    # stored as JSON next to the workbook
    assert (lib.root() / "bidsheets" / sid / "mapping.json").exists()


def test_an_unmapped_sheet_cannot_be_the_default_or_a_projects_pick(client):
    sid = _upload(client, _company_sheet()).json()["id"]
    assert client.post("/api/library/defaults", json={"kind": "bidsheet", "id": sid}).status_code == 409
    pid = _project()
    assert client.put(f"/api/projects/{pid}/library", json={"bidsheet": sid}).status_code == 409


# ── export into the company's workbook ────────────────────────────────────────

def _export(client, pid):
    r = client.get(f"/api/projects/{pid}/bidsheet")
    assert r.status_code == 200, r.text
    return openpyxl.load_workbook(io.BytesIO(r.content), data_only=False)


def test_export_fills_mapped_cells_and_keeps_the_companys_formulas(client):
    sid = _upload(client, _company_sheet()).json()["id"]
    client.put(f"/api/library/bidsheets/{sid}/mapping", json=_mapping())
    pid = _project("=HYPERLINK(\"http://x\",\"click\")")
    assert client.put(f"/api/projects/{pid}/library", json={"bidsheet": sid}).json()["choice"]["bidsheet"] == sid
    wb = _export(client, pid)
    ws = wb["Estimate"]
    # header cells
    assert ws["B4"].value == "Sample General Contractors"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", ws["B5"].value)
    # a project name that looks like a formula is stored as TEXT, never a live formula
    assert ws["B3"].value.startswith("=HYPERLINK") and ws["B3"].data_type == "s"
    # the past job's line is gone; this job's lines are in
    descs = [ws[f"A{r}"].value for r in range(9, 21)]
    assert "Old job carpet" not in descs
    assert {"LVT Labor", "LVT-1 Field Material", "Supervision"} <= set(descs)
    row = 9 + descs.index("LVT Labor")
    assert ws[f"B{row}"].value == 1000.0 and ws[f"E{row}"].value == 2.0 and ws[f"D{row}"].value == "Labor"
    # their formulas are untouched — per-line total, the SUM, the cross-reference
    for r in range(9, 21):
        assert ws[f"F{r}"].value == f"=B{r}*E{r}"
    assert ws["F21"].value == "=SUM(F9:F20)" and ws["H2"].value == "=F21"
    # formatting and the other tab survive
    assert ws["A1"].font.bold and ws["A1"].font.size == 18
    assert wb["Notes"]["A1"].value == "Company terms live here"
    # the library file itself was never modified
    stored = openpyxl.load_workbook(lib.root() / "bidsheets" / sid / "workbook.xlsx")
    assert stored["Estimate"]["A9"].value == "Old job carpet"


def test_lines_that_do_not_fit_go_to_an_overflow_tab_never_inserted_rows(client):
    sid = _upload(client, _company_sheet(n_rows=2)).json()["id"]
    client.put(f"/api/library/bidsheets/{sid}/mapping", json=_mapping())
    pid = _project()
    client.put(f"/api/projects/{pid}/library", json={"bidsheet": sid})
    wb = _export(client, pid)
    ws = wb["Estimate"]
    assert ws["F11"].value == "=SUM(F9:F10)"                 # the totals row did not move
    assert "Overflow lines" in wb.sheetnames
    ov = wb["Overflow lines"]
    assert "did not fit" in ov["A1"].value and ov.max_row >= 3


def test_totals_cells_mode_writes_values_but_never_over_a_formula(client):
    sid = _upload(client, _company_sheet()).json()["id"]
    m = _mapping(totals={"mode": "cells", "cells": {"bid_total": "H5", "labor_cost": "F21"}})
    client.put(f"/api/library/bidsheets/{sid}/mapping", json=m)
    pid = _project()
    client.put(f"/api/projects/{pid}/library", json={"bidsheet": sid})
    ws = _export(client, pid)["Estimate"]
    priced = pricing_mod.price_model(pipeline.load_model(pid), _feed())
    assert ws["H5"].value == priced["totals"]["bid_total"]
    assert ws["F21"].value == "=SUM(F9:F20)"                 # a formula cell is kept


# A tiny evaluator for the built-in sheet's own formulas (no spreadsheet app in CI): it
# only has to understand what builtin_workbook writes.
def _evaluate(ws, ref, seen=None):
    seen = seen or set()
    v = ws[ref].value
    if not (isinstance(v, str) and v.startswith("=")):
        return v
    expr = v[1:]

    def rng(a, b):
        from openpyxl.utils.cell import range_boundaries
        c1, r1, c2, r2 = range_boundaries(f"{a}:{b}")
        return [_evaluate(ws, f"{openpyxl.utils.get_column_letter(c)}{r}") for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]
    py = re.sub(r"\b([A-Z]{1,2}\d+):([A-Z]{1,2}\d+)\b", r'_R("\1","\2")', expr)
    py = re.sub(r'(?<!")\b([A-Z]{1,2}\d+)\b(?!")', r'_V("\1")', py)
    py = py.replace("SUMIF(", "_SUMIF(").replace("SUM(", "_SUM(").replace("IF(", "_IF(") \
           .replace("AND(", "_AND(").replace("ISNUMBER(", "_ISNUM(").replace("CEILING(", "_CEIL(").replace("ROUND(", "_ROUND(") \
           .replace("ABS(", "_ABS(").replace("<>", "!=").replace("_SUM_IF", "_SUMIF")
    py = re.sub(r"(?<![<>!=])=(?!=)", "==", py)     # a comparison (I14="Labor")
    num = lambda x: x if isinstance(x, (int, float)) else 0.0

    class Blank(float):            # an empty cell: 0 in arithmetic, not a number to ISNUMBER
        pass

    def val(r):
        v = _evaluate(ws, r)
        return Blank(0.0) if v is None or v == "" else v
    env = {
        "_R": rng, "_V": val,
        "_SUM": lambda xs: sum(num(x) for x in xs),
        "_SUMIF": lambda keys, want, vals: sum(num(v) for k, v in zip(keys, vals) if k == want),
        "_IF": lambda c, a, b: a if c else b, "_AND": lambda *a: all(a),
        "_ISNUM": lambda x: type(x) in (int, float),
        "_ROUND": lambda x, n: float(Decimal(repr(float(x))).quantize(Decimal(1).scaleb(-int(n)), rounding=ROUND_HALF_UP)),   # Excel rounds half away from zero
        "_CEIL": lambda x, s: math.ceil(x / s) * s if s else x,
        "_ABS": lambda x: abs(num(x)),
    }
    return eval(py, {"__builtins__": {}}, env)   # test-only: our own generated formulas


def test_builtin_sheet_formulas_land_on_the_priced_bid_total(client):
    pid = _project()
    m = pipeline.load_model(pid)
    m.overhead_pct, m.contingency_pct, m.bond_pct, m.round_to = 8.0, 3.0, 1.5, 100.0
    pipeline.save_model(pid, m)
    wb = _export(client, pid)
    ws = wb["Bid Sheet"]
    assert ws["B6"].value == "Sample Office Building" and ws["B8"].value == "Sample General Contractors"
    priced = pricing_mod.price_model(pipeline.load_model(pid), _feed())
    assert priced["totals"]["overhead"] > 0 and priced["totals"]["rounding_adj"] >= 0
    assert priced["totals"]["bid_total"] % 100 == 0
    assert _evaluate(ws, "H6") == pytest.approx(priced["totals"]["bid_total"], abs=0.01)
    # sections came from the estimate template's cost groups
    descs = [ws[f"A{r}"].value for r in range(14, 14 + 8)]
    assert "Labor" in descs and "General conditions" in descs


def test_builtin_preview_is_neutral_and_available_before_any_upload(client):
    pv = client.get("/api/library/bidsheets/builtin/preview").json()
    text = " ".join(" ".join(r) for r in pv["rows"])
    assert "Description" in text and "BID SHEET" in text
    assert not re.search(r"summit|\bSFG\b|O\.G\.", text, re.I)


# ── templates: rendering + escaping ───────────────────────────────────────────

def test_render_escapes_values_and_template_text():
    body = "# {{project_name}}\n<img src=x onerror=alert(1)>\n**{{client_name}}** and *it*\n- {{rfi_number}}"
    out, missing = lr.render(body, {"project_name": "<script>alert(1)</script>", "client_name": "A & B"})
    assert "<script>" not in out and "&lt;script&gt;" in out
    assert "<img" not in out and "&lt;img" in out
    assert "<strong>A &amp; B</strong>" in out and "<em>it</em>" in out
    assert missing == ["rfi_number"]


def test_render_sections_blocks_and_padding():
    blk = lr.list_block(["one", "<two>"])
    body = "{{#items}}\n## Items\n{{items}}\n{{/items}}\n{{^empty}}nothing here{{/empty}}\nRFI-{{n:03}}"
    out, _ = lr.render(body, {"items": blk, "empty": "", "n": 7})
    assert "<h2>Items</h2>" in out and "<li>&lt;two&gt;</li>" in out
    assert "nothing here" in out and "RFI-007" in out
    out, _ = lr.render(body, {"items": lr.list_block([]), "empty": "x", "n": 7})
    assert "Items" not in out and "nothing here" not in out
    text, _ = lr.render("# T\n- a **b**\n{{items}}", {"items": blk}, mode="text")
    assert text.startswith("T\n") and "- a b" in text and "- <two>" in text


def test_merge_field_braces_cannot_be_smuggled_in_values():
    out, _ = lr.render("{{a}} {{b}}", {"a": "{{b}}", "b": "0"})
    assert "{{b}}" in out           # a value is never re-rendered as a template


def test_unknown_fields_are_refused_on_save(client):
    r = client.post("/api/library/templates/proposal", json={"name": "Mine", "body": "Hi {{projcet_name}}"})
    assert r.status_code == 422 and "projcet_name" in r.json()["detail"]
    r = client.post("/api/library/templates/rfi", json={"name": "Mine", "body": "x", "numbering": "Q"})
    assert r.status_code == 422


def test_proposal_renders_through_the_projects_template_with_letterhead(client):
    pid = _project()
    t = client.post("/api/library/templates/proposal", json={
        "name": "Short form", "doc_title": "Quote",
        "body": "{{letterhead}}\n# Quote for {{project_name}}\nTo {{client_name}} — base bid **{{base_bid}}**, valid {{valid_days}} days.\n{{signature}}"}).json()
    # the letterhead logo is the company logo from Settings → Company
    logo = "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciLz4="
    assert client.post("/api/settings", json={"company_logo": logo}).status_code == 200
    client.put(f"/api/projects/{pid}/library", json={"proposal": t["id"]})
    html = client.get(f"/api/projects/{pid}/proposal?format=html").text
    priced = pricing_mod.price_model(pipeline.load_model(pid), _feed())
    assert "Quote for Sample Office Building" in html and "QUOTE" in html
    assert f"${priced['totals']['bid_total']:,.2f}" in html
    assert f'<img class="lh-logo" src="{logo}"' in html
    # the template is gone → the project falls back to the default, never an error
    client.delete(f"/api/library/templates/proposal/{t['id']}")
    assert "BID SUBMITTAL FORM" in client.get(f"/api/projects/{pid}/proposal?format=html").text


def test_rfi_document_and_email_use_the_rfi_template(client):
    pid = _project(gc_email="pm@samplegc.example")
    m = pipeline.load_model(pid)
    m.rfis = [RFI(id="r1", title="Which base at the lobby?", alternative="4in rubber base"),
              RFI(id="r2", title="Confirm <moisture> limit", rationale="No limit in the spec")]
    pipeline.save_model(pid, m)
    t = client.post("/api/library/templates/rfi", json={
        "name": "Ours", "numbering": "Q-{{n:02}}", "subject": "{{rfi_number}} {{project_name}}",
        "distribution": ["Architect of record", "Owner's rep"],
        "body": "# {{rfi_number}}\n{{rfi_title}}\n{{#distribution}}\n## Copies\n{{distribution}}\n{{/distribution}}"}).json()
    client.put(f"/api/projects/{pid}/library", json={"rfi": t["id"]})
    html = client.get(f"/api/projects/{pid}/rfi/r2/document?format=html").text
    assert "<h1>Q-02</h1>" in html and "Confirm &lt;moisture&gt; limit" in html and "Owner&#x27;s rep" in html
    email = client.get(f"/api/projects/{pid}/rfi/r2/email").json()
    assert email["subject"] == "Q-02 Sample Office Building" and email["to"] == "pm@samplegc.example"
    assert "Confirm <moisture> limit" in email["body"] and "- Architect of record" in email["body"]
    pkg = client.get(f"/api/projects/{pid}/rfi-package/document?format=html").text
    assert "Q-01" in pkg and "Q-02" in pkg and "pagebreak" in pkg


# ── estimate templates ────────────────────────────────────────────────────────

def test_estimate_template_preview_then_apply_is_non_destructive(client):
    pid = _project()
    t = client.post("/api/library/templates/estimate", json={
        "name": "Commercial", "sections": [{"name": "Labor", "roles": ["labor"]}, {"name": "Site", "roles": ["addon"]}],
        "items": [{"name": "Supervision", "unit": "day", "qty": 9, "unit_cost": 1, "cost_section": "labor", "section": "Site"},
                  {"name": "Floor protection", "unit": "sf", "qty_formula": "ceil(area_sf * 1.1)", "unit_cost": 0.12,
                   "cost_section": "material", "section": "Site"}],
        "markups": {"labor_margin_pct": 35, "material_margin_pct": 25, "overhead_pct": 5, "bond_pct": 1,
                    "contingency_pct": 2, "tax_rate_pct": 7, "freight_rate_pct": 0},
        "rounding": {"round_to": 50}})
    assert t.status_code == 200, t.text
    tid = t.json()["id"]
    plan = client.post(f"/api/projects/{pid}/estimate-template/preview", json={"template_id": tid}).json()
    assert [a["name"] for a in plan["add"]] == ["Floor protection"]
    assert plan["add"][0]["qty"] == 1100.0
    assert [k["name"] for k in plan["keep"]] == ["Supervision"]          # the typed one is kept
    assert {c["field"] for c in plan["markups"]} >= {"labor_margin_pct", "overhead_pct", "round_to"}
    before = pipeline.load_model(pid)
    r = client.post(f"/api/projects/{pid}/estimate-template/apply", json={"template_id": tid})
    assert r.status_code == 200
    after = pipeline.load_model(pid)
    sup = [a for a in after.addons if a.name == "Supervision"]
    assert len(sup) == 1 and sup[0].qty == 2 and sup[0].unit_cost == 400   # untouched
    assert any(a.name == "Floor protection" and a.qty == 1100.0 for a in after.addons)
    assert after.labor_margin_pct == 35 and after.overhead_pct == 5 and after.round_to == 50
    assert len(after.addons) == len(before.addons) + 1
    # re-applying adds nothing more
    client.post(f"/api/projects/{pid}/estimate-template/apply", json={"template_id": tid})
    assert len(pipeline.load_model(pid).addons) == len(after.addons)
    assert client.get(f"/api/projects/{pid}/library").json()["choice"]["estimate"] == tid


def test_quantity_formulas_are_arithmetic_only():
    env = {k: 2.0 for k in lib.FORMULA_NAMES}
    assert lib.eval_formula("ceil(area_sf / 3) + max(1, rooms)", env) == 3.0
    for bad in ("__import__('os')", "area_sf.__class__", "open('x')", "[1,2]", "lambda: 1", "9**99"):
        with pytest.raises(lib.LibraryError):
            lib.eval_formula(bad, env)


def test_markups_default_to_zero_and_leave_pricing_unchanged():
    m = _model()
    t = pricing_mod.price_model(m, _feed())["totals"]
    assert t["overhead"] == t["bond"] == t["contingency"] == t["rounding_adj"] == 0
    assert t["bid_total"] == round(t["labor_bid"] + t["material_bid"] + t["tax"], 2)


# ── roles + per-project choice ────────────────────────────────────────────────

def test_only_the_company_admin_writes_the_library(client):
    sid = _upload(client, _company_sheet()).json()["id"]
    est = _as(client, "Sam Estimator")
    assert est.get("/api/library").status_code == 200
    assert est.get("/api/library").json()["can_edit"] is False
    assert _upload(est, _company_sheet()).status_code == 403
    assert est.put(f"/api/library/bidsheets/{sid}/mapping", json=_mapping()).status_code == 403
    assert est.delete(f"/api/library/bidsheets/{sid}").status_code == 403
    assert est.post("/api/library/templates/proposal", json={"name": "x", "body": "y"}).status_code == 403
    assert est.post("/api/library/defaults", json={"kind": "proposal", "id": "builtin"}).status_code == 403
    for who in ("Lee Lead", "Olive Owner"):
        assert _upload(_as(client, who), _company_sheet()).status_code == 403
    # an estimator still picks templates for the project they are working
    pid = _project(assigned_to="Sam Estimator")
    r = _as(client, "Sam Estimator").put(f"/api/projects/{pid}/library", json={"proposal": "builtin"})
    assert r.status_code == 200
    assert _as(client, "Pat Manager").get("/api/library").json()["can_edit"] is True


@pytest.mark.anonymous
def test_signed_out_reads_nothing(tmp_path, monkeypatch):
    c = TestClient(main.app)
    c.cookies.clear()
    assert c.get("/api/library").status_code == 401


def test_project_choice_persists_and_falls_back_when_an_item_goes(client):
    pid = _project()
    t = client.post("/api/library/templates/proposal", json={"from": "builtin", "name": "Ours"}).json()
    assert t["body"] == lr.DEFAULT_PROPOSAL and t["builtin"] is False
    r = client.put(f"/api/projects/{pid}/library", json={"proposal": t["id"], "rfi": ""}).json()
    assert r["choice"]["proposal"] == t["id"] and r["picked"]["proposal"] is True
    assert store.get_project(pid)["library"] == {"proposal": t["id"]}
    assert client.get(f"/api/projects/{pid}/library").json()["choice"]["proposal"] == t["id"]
    assert client.put(f"/api/projects/{pid}/library", json={"proposal": "nope00000000"}).status_code == 404
    assert client.put(f"/api/projects/{pid}/library", json={"color": "red"}).status_code == 422
    # company default moves; a project with no pick follows it
    pid2 = _project("Second job")
    client.post("/api/library/defaults", json={"kind": "proposal", "id": t["id"]})
    assert client.get(f"/api/projects/{pid2}/library").json()["choice"]["proposal"] == t["id"]
    client.delete(f"/api/library/templates/proposal/{t['id']}")
    got = client.get(f"/api/projects/{pid}/library").json()
    assert got["choice"]["proposal"] == "builtin" and got["picked"]["proposal"] is False


def test_builtin_templates_are_read_only(client):
    assert client.put("/api/library/templates/proposal/builtin", json={"name": "x", "body": "y"}).status_code == 409
    assert client.delete("/api/library/templates/proposal/builtin").status_code == 404
    assert client.delete("/api/library/bidsheets/builtin").status_code == 404


def test_a_company_sheets_own_qty_times_price_formula_lands_on_the_engine_line_amount(client):
    """3.19 x a unit price that is not a round cent figure: the company's own Rate x Qty formula must reproduce the engine's
    line amount, so the mapped Rate cell carries the price at full precision (never rounded to the cent) and keeps its format."""
    from decimal import ROUND_HALF_UP, Decimal
    sid = _upload(client, _company_sheet()).json()["id"]
    client.put(f"/api/library/bidsheets/{sid}/mapping", json=_mapping())
    pid = _project()
    m = pipeline.load_model(pid)
    m.estimate_lines = [EstimateLine(id="x1", item="Fictional sheet goods", role="finish", unit="sy", qty=3.19, finish_tag="LVT-1", scope_item_ref="s1")]
    m.addons = []
    pipeline.save_model(pid, m)
    client.put(f"/api/projects/{pid}/library", json={"bidsheet": sid})
    price = 4514.16 / 3.19                                   # 1415.0 and a long tail: not a cent figure
    # the price comes from this project's own typed price, as a rep's quote would
    m = pipeline.load_model(pid)
    m.finish_price_overrides = {"fictional sheet goods": price}
    pipeline.save_model(pid, m)
    engine = next(l for l in pricing_mod.price_model(pipeline.load_model(pid), _feed())["lines"] if l["id"] == "x1")
    assert engine["extended"] == 4514.16
    ws = _export(client, pid)["Estimate"]
    row = next(r for r in range(9, 21) if ws[f"A{r}"].value == "Fictional sheet goods")
    qty, rate = ws[f"B{row}"].value, ws[f"E{row}"].value
    assert rate == pytest.approx(price, rel=1e-12) and rate != round(rate, 2)            # not rounded to the cent
    assert ws[f"F{row}"].value == f"=B{row}*E{row}"                                      # their formula, untouched
    assert (Decimal(repr(qty)) * Decimal(repr(rate))).quantize(Decimal("0.01"), ROUND_HALF_UP) == Decimal("4514.16")
    assert ws[f"E{row}"].number_format == "General"                                      # their number format is left alone
