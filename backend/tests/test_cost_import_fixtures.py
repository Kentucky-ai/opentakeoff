"""Contractor cost and labor files, end to end through the importer the Library wizard and the Assistant share.

The fixtures (tests/fixtures/cost_imports, built by make_fixtures.py, fictional vendors and prices) are what contractors
actually send: a workbook with a cover sheet, a merged two-row header, section banners, blank rows, formula subtotals and
a grand total; a CSV with a preamble, currency strings and a footer note; an Excel 97-2003 .xls; labor as $/hr, $/unit
and crew-day; a typed PDF; a scanned PDF and a photo of a quote; and a quote pasted from an email. Every priced row must
arrive with its description, unit and price; every row left out is listed; anything ambiguous waits for the person.
"""
import io
import base64
import json
import time
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import company_library as lib
import costbook
import costbook_imports
import main

FIX = Path(__file__).parent / "fixtures" / "cost_imports"
EXPECTED = json.loads((FIX / "expected.json").read_text())
MATERIALS = {row["code"]: row for row in EXPECTED["materials"]}
FLOORING = [c for c in MATERIALS if c.startswith("NG-")]
TILE = [c for c in MATERIALS if c.startswith("RT-")]


def ocr_available():
    """The open-source OCR (os_ocr.py: Node, the OCR packages, the pinned models, fetched once) can run here."""
    import os_ocr
    import platform_compat
    try:
        os_ocr.models()
    except os_ocr.Unavailable:
        return False
    return bool(platform_compat.node_bin())


needs_ocr = pytest.mark.skipif(not ocr_available(), reason="the open-source OCR cannot run here (Node, models)")


@pytest.fixture
def hosted(monkeypatch):
    """Kentucky AI's price-list reader, replayed from its recorded answers (tests/price_list_answers.py)."""
    from price_list_answers import replay
    asked = []
    replay(monkeypatch, asked)
    return asked


def stage(name, kind="items", sheet=None, mapping=None, resolutions=None):
    """The wizard's own calls: options (sheet and header row), the unmapped read (suggested mapping), the staged read."""
    data = (FIX / name).read_bytes()
    opts = costbook_imports.options(data, name, max_bytes=costbook.MAX_BYTES, sheet=sheet)
    sheet = opts.get("sheet") or None
    first = costbook.preview(kind, data, name, sheet=sheet, header_row=opts["header_row"])
    return costbook.preview(kind, data, name, mapping=mapping or first["suggested_mapping"], sheet=sheet,
                            header_row=opts["header_row"], resolutions=resolutions), opts


def rows_by_code(preview):
    return {c["after"]["code"]: c["after"] for c in preview["diff"]}


def assert_materials(preview, codes):
    got = rows_by_code(preview)
    assert sorted(got) == sorted(codes), f"rows: {sorted(got)}"
    for code in codes:
        want, have = MATERIALS[code], got[code]
        assert (have["name"], have["unit"], have["unit_cost"]) == (want["name"], want["unit"], want["unit_cost"]), code


def issue(preview, kind):
    return next((g for g in preview["issues"] if g["type"] == kind), None)


def left_out_rows(preview):
    group = issue(preview, "left_out")
    return {r["row"]: r["note"] for r in group["rows"]} if group else {}


# ── spreadsheets ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_messy_workbook_skips_the_cover_reads_the_merged_header_and_lists_every_non_item_row():
    preview, opts = stage("supplier_pricelist_messy.xlsx")
    assert opts["sheet"] == "Flooring" and opts["header_row"] == 5, "the cover sheet and the merged band are no table"
    assert preview["mapping"] == {"code": "Item #", "name": "Description", "unit_cost": "Net Price", "unit": "U/M"}
    assert not preview["row_errors"]
    assert_materials(preview, FLOORING)
    left = left_out_rows(preview)
    # three section banners, three formula subtotals (no saved value), the grand total and the footer note
    assert set(left) == {6, 10, 12, 18, 20, 23, 25, 27}
    assert all("subtotal" in left[r] for r in (10, 18, 23, 25)) and "heading" in left[6]
    assert issue(preview, "left_out")["resolved"], "obvious subtotals do not block; they are listed"
    result = costbook.commit(preview["preview_id"])
    assert result["applied"] and result["added"] == len(FLOORING)
    assert {i["code"]: i["unit_cost"] for i in costbook.load()["items"].values()} == {
        c: MATERIALS[c]["unit_cost"] for c in FLOORING}


def test_workbook_second_sheet_finds_its_own_header_row_with_the_unit_before_the_price():
    preview, opts = stage("supplier_pricelist_messy.xlsx", sheet="Tile & Setting")
    assert opts["header_row"] == 5
    assert_materials(preview, TILE)


def test_formula_values_saved_by_excel_import_as_shown():
    import io
    import re
    import zipfile
    import openpyxl
    wb = openpyxl.load_workbook(FIX / "supplier_pricelist_messy.xlsx")
    wb["Flooring"]["C7"] = "=21.4"   # a price that is a formula, with the value Excel calculated and saved beside it
    buf = io.BytesIO()
    wb.save(buf)
    out = io.BytesIO()
    with zipfile.ZipFile(buf) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            part = src.read(info)
            if info.filename == "xl/worksheets/sheet2.xml":
                part = re.sub(rb"<f>21.4</f>(<v\s*/>|<v></v>)?", b"<f>21.4</f><v>21.4</v>", part)
            dst.writestr(info, part)
    data = out.getvalue()
    preview = costbook.preview("items", data, "saved.xlsx", sheet="Flooring", header_row=5,
                               mapping={"code": "Item #", "name": "Description", "unit_cost": "Net Price", "unit": "U/M"})
    assert rows_by_code(preview)["NG-CT-2424"]["unit_cost"] == 21.4
    assert any("formula cells are the ones the workbook saved" in w for w in preview["warnings"])


def test_messy_csv_reads_past_the_preamble_and_lists_subtotals_totals_and_the_footer():
    preview, opts = stage("supplier_pricelist_messy.csv")
    assert opts["header_row"] == 4
    assert not preview["row_errors"], "a footer note is not a broken row"
    assert_materials(preview, FLOORING)
    left = left_out_rows(preview)
    assert set(left) == {8, 15, 19, 20, 22} and "note" in left[22]
    assert costbook.commit(preview["preview_id"])["added"] == len(FLOORING)


def test_excel_97_xls_imports():
    preview, opts = stage("tile_pricelist_legacy.xls")
    assert opts["sheet"] == "Price List" and opts["header_row"] == 4
    assert_materials(preview, TILE)
    assert set(left_out_rows(preview)) == {11}
    # the $1,460 membrane roll is far above the rest: the person confirms it is a unit price
    big = issue(preview, "total_like")
    assert [r["row"] for r in big["rows"]] == [9] and not big["resolved"]
    with pytest.raises(lib.LibraryError, match="flagged group"):
        costbook.commit(preview["preview_id"])
    preview, _ = stage("tile_pricelist_legacy.xls", resolutions={"total_like": "keep"})
    assert costbook.commit(preview["preview_id"])["added"] == len(TILE)
    assert costbook.load()["items"][rows_by_code(preview)["RT-MEM-200"]["id"]]["unit_cost"] == 1460.0


@pytest.mark.parametrize("name", ["tile_pricelist_office.ods", "tile_pricelist_office.xlsm"])
def test_libreoffice_saved_ods_and_xlsm_import(name):
    """LibreOffice pads every saved sheet with empty repeated cells to column 1024: padding is not a 1024-column table."""
    preview, opts = stage(name)
    assert opts["sheet"] == "Tile" and opts["header_row"] == 3
    assert_materials(preview, TILE)


def test_a_file_that_is_not_an_xlsb_is_refused_as_one():
    with pytest.raises(lib.LibraryError, match="does not match its workbook extension"):
        costbook.preview("items", b"x" * 64, "costs.xlsb")
    with pytest.raises(lib.LibraryError, match="not an Excel Binary"):
        costbook.preview("items", (FIX / "tile_pricelist_office.xlsm").read_bytes(), "costs.xlsb")


def test_the_bounded_reader_runs_on_every_os(monkeypatch):
    """No platform refusal: the same bounded worker serves Windows (Job Object cap) and macOS (rlimits it can set)."""
    import legacy_spreadsheets
    monkeypatch.setattr(legacy_spreadsheets.sys, "platform", "darwin")
    preview, _ = stage("tile_pricelist_legacy.xls")
    assert_materials(preview, TILE)


# ── labor: $/hr, $/unit, crew-day ────────────────────────────────────────────────────────────────────────────────────

def test_labor_hourly_rates_with_currency_and_percent_strings():
    preview, _ = stage("installer_labor_rates.xlsx", kind="labor_classes", sheet="Hourly")
    assert preview["mapping"] == {"name": "Craft", "base_wage": "Rate / hr", "burden_pct": "Burden", "fringe": "Fringe / hr"}
    got = {c["after"]["name"]: c["after"] for c in preview["diff"]}
    for want in EXPECTED["labor_hourly"]:
        row = got[want["name"]]
        assert (row["base_wage"], row["burden_pct"], row["fringe"]) == (want["base_wage"], want["burden_pct"], want["fringe"])
    costbook.commit(preview["preview_id"])
    journeyman = next(r for r in costbook.summary()["labor_classes"] if r["name"].endswith("journeyman"))
    assert journeyman["loaded_rate"] == pytest.approx(34.50 * 1.28 + 9.25)


def test_labor_rates_sheet_with_excel_percent_cells_keeps_exact_burden():
    preview, opts = stage("supplier_pricelist_messy.xlsx", kind="labor_classes", sheet="Labor rates")
    assert opts["header_row"] == 3
    assert {c["after"]["burden_pct"] for c in preview["diff"]} == {28.0, 30.0}, "0.28 × 100 must be 28, not 28.000000000000004"


def test_labor_unit_prices_import_as_labor_items_with_their_units():
    preview, _ = stage("installer_labor_rates.xlsx", sheet="Unit prices")
    assert preview["mapping"] == {"name": "Task", "labor_cost": "Labor $/Unit", "unit": "Per"}
    got = {c["after"]["name"]: c["after"] for c in preview["diff"]}
    for want in EXPECTED["labor_unit"]:
        row = got[want["name"]]
        assert (row["category"], row["unit"], row["unit_cost"]) == ("labor", want["unit"], want["unit_cost"])
    assert set(left_out_rows(preview)) == {9}   # the =SUM total


def test_crew_day_rates_wait_for_the_person_to_confirm_the_hourly_conversion():
    preview, _ = stage("installer_labor_rates.xlsx", kind="labor_classes", sheet="Crew day")
    assert preview["mapping"] == {"name": "Crew", "day_rate": "Day rate", "hours_per_day": "Hours / day"}
    group = issue(preview, "day_rate")
    assert not group["resolved"] and [r["suggestion"] for r in group["rows"]] == [185.0, 140.0]
    with pytest.raises(lib.LibraryError, match="flagged group"):
        costbook.commit(preview["preview_id"])
    confirmed, _ = stage("installer_labor_rates.xlsx", kind="labor_classes", sheet="Crew day",
                         resolutions={"day_rate": "hourly"})
    costbook.commit(confirmed["preview_id"])
    rates = {r["name"]: r["loaded_rate"] for r in costbook.summary()["labor_classes"]}
    for want in EXPECTED["labor_crew_day"]:
        assert rates[want["name"]] == want["hourly"]
    # a 10-hour day the person states instead
    ten, _ = stage("installer_labor_rates.xlsx", kind="labor_classes", sheet="Crew day",
                   resolutions={"day_rate": {"action": "set", "value": "10"}})
    assert {c["after"]["base_wage"] for c in ten["diff"]} == {148.0, 112.0}


def test_crew_day_without_hours_is_never_guessed():
    data = b"Crew,Day rate\nFictional crew,\"$1,200.00\"\n"
    preview = costbook.preview("labor_classes", data, "crews.csv")
    assert not preview["diff"] and issue(preview, "day_rate")["rows"][0]["note"] == "the file states no hours per day"
    preview = costbook.preview("labor_classes", data, "crews.csv", resolutions={"day_rate": {"action": "set", "value": "8"}})
    assert preview["diff"][0]["after"]["base_wage"] == 150.0


# ── documents and text ───────────────────────────────────────────────────────────────────────────────────────────────

def test_typed_pdf_price_list(hosted):
    """A digital PDF is read here, from its text layer: nothing is sent to Kentucky AI."""
    preview, opts = stage("pricelist_typed.pdf")
    assert opts["sheets"] == ["Text, page 1"]
    assert_materials(preview, FLOORING + TILE)
    assert hosted == []


@pytest.mark.parametrize("name", ["tile_quote_scanned.pdf", "tile_quote_photo.png"])
def test_scanned_pdf_and_photo_of_a_quote_are_read_by_kentucky_ais_price_list_reader(name, hosted):
    preview, opts = stage(name)
    assert hosted, "a scan goes to the hosted price-list reader"
    assert opts["sheet"] == "Scanned text, page 1 (OCR)"
    assert preview["mapping"] == {"code": "Item", "name": "Description", "unit_cost": "Price", "unit": "Unit"}
    assert_materials(preview, TILE)
    assert any("text recognition" in w for w in preview["warnings"])
    assert not any("offline" in w.lower() for w in preview["warnings"])
    left = left_out_rows(preview)
    assert any("subtotal or total" in note for note in left.values()), "the quote total is not an item"


@needs_ocr
@pytest.mark.parametrize("name", ["tile_quote_scanned.pdf", "tile_quote_photo.png"])
def test_offline_a_scan_is_read_by_the_open_source_ocr_and_says_so(name, monkeypatch):
    """Kentucky AI's reader unreachable (signed out, offline): the open-source app's OCR reads the scan on this computer,
    every row, unit and price, and the import says it was read offline. A space OCR adds inside a size ("6 x36") is the
    open-source engine's known cost (its engineOptions.ts), so names are compared without spaces."""
    import price_list_reader

    def down(*_a, **_k):
        raise price_list_reader.Unreachable("Kentucky AI could not be reached")
    monkeypatch.setattr(price_list_reader, "read", down)
    preview, opts = stage(name)
    assert opts["sheet"] == "Scanned text, page 1 (OCR)"
    got = rows_by_code(preview)
    assert sorted(got) == sorted(TILE)
    for code in TILE:
        want, have = MATERIALS[code], got[code]
        assert (have["unit"], have["unit_cost"]) == (want["unit"], want["unit_cost"]), code
        assert have["name"].replace(" ", "") == want["name"].replace(" ", ""), code
    assert any("offline" in w.lower() and "accuracy may be lower" in w for w in preview["warnings"])


@needs_ocr
@pytest.mark.parametrize("degrees", [90, 180, 270])
def test_a_photo_of_a_quote_taken_sideways_or_upside_down_is_read_the_same(degrees):
    """The page-turn detector is tuned for plan sheets: a quote photo upside down or turned clockwise read as nothing."""
    import io
    from PIL import Image
    img = Image.open(FIX / "tile_quote_photo.png").convert("RGB").rotate(degrees, expand=True)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    data = buf.getvalue()
    first = costbook.preview("items", data, "turned.png")
    preview = costbook.preview("items", data, "turned.png", mapping=first["suggested_mapping"])
    assert_materials(preview, TILE)


@needs_ocr
def test_an_upright_photo_of_a_short_quote_is_read_once(tmp_path, monkeypatch):
    """A three-row quote photographed upright reads as a table of nine words: never the fifteen the turn retry asks
    for, and table cells were not counted at all, so it was OCR'd four times over (0.9 s became 21 s and the intake
    read outlived its wait; integration 2026-11-20). Most of what it read is real words: it is upright, read once."""
    import io
    import sys
    from PIL import Image
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from backend import price_documents
    img = Image.new("RGB", (900, 360), "white")
    from PIL import ImageDraw
    d = ImageDraw.Draw(img)
    for i, (a, b, c) in enumerate([("Item", "Unit", "Price"), ("Base 4in vinyl", "LF", "$1.10"), ("Cove cap", "LF", "$0.85")]):
        y = 40 + i * 100
        d.rectangle([20, y, 880, y + 100], outline="black", width=3)
        for x0, text in ((40, a), (500, b), (700, c)):
            d.text((x0, y + 35), text, fill="black", font_size=36)
    for x in (480, 680):
        d.line([x, 40, x, 340], fill="black", width=3)
    photo = tmp_path / "quote photo.png"
    img.save(photo)
    reads = []
    real = price_documents._read
    monkeypatch.setattr(price_documents, "_read", lambda path, n, ocr: reads.append(path) or real(path, n, ocr))
    got = price_documents.read(str(photo), 5, "os-ocr")
    assert len(reads) == 1, reads
    cells = [c for t in got["tables"] for row in t["rows"] for c in row] + \
            [w["text"] for line in got["lines"] for w in line["words"]]
    assert any("vinyl" in str(c).lower() for c in cells), cells


def test_pasted_quote_reads_each_line_and_asks_about_the_line_with_two_prices():
    preview, opts = stage("tile_quote_pasted.txt")
    assert opts.get("source") == "text"
    assert_materials(preview, TILE)
    two = issue(preview, "ambiguous_price")
    assert [r["row"] for r in two["rows"]] == [6] and "27.40" in two["rows"][0]["note"] and not two["resolved"]
    assert set(left_out_rows(preview)) == {1, 9, 10}   # the greeting, the total and the sign-off
    with pytest.raises(lib.LibraryError, match="flagged group"):
        costbook.commit(preview["preview_id"])
    answered, _ = stage("tile_quote_pasted.txt", resolutions={"ambiguous_price": "keep", "total_like": "keep"})
    assert costbook.commit(answered["preview_id"])["added"] == len(TILE)


def test_price_line_reader():
    pl = costbook_imports.price_line
    assert pl("RT-P-0636  Porcelain wall tile 6x36 - $6.10 per SF")[:4] == ("RT-P-0636", "Porcelain wall tile 6x36", "SF", "$6.10")
    assert pl("Membrane, 200 SF roll  $1,460.00 ea roll")[2:4] == ("roll", "$1,460.00")
    assert pl("Hi - pricing below, good for 30 days.") is None
    assert costbook_imports.ocr_fix("Crack isolation membrane, 2o0 SF roll, 50 Ib") == "Crack isolation membrane, 200 SF roll, 50 lb"


# ── the wizard's routes ──────────────────────────────────────────────────────────────────────────────────────────────

def test_options_route_takes_the_sheet_the_person_picked():
    client = TestClient(main.app)
    data = (FIX / "installer_labor_rates.xlsx").read_bytes()
    first = client.post("/api/library/costbook/import/options", files={"file": ("rates.xlsx", data)}).json()
    picked = client.post("/api/library/costbook/import/options", data={"sheet": "Unit prices"},
                         files={"file": ("rates.xlsx", data)}).json()
    assert first["sheet"] == "Hourly" and first["header_row"] == 1
    assert picked["sheet"] == "Unit prices" and picked["header_row"] == 3
    assert ".pdf" in costbook.summary()["import_formats"] and ".png" in costbook.summary()["import_formats"]


# ── the Assistant's company-file intake ──────────────────────────────────────────────────────────────────────────────

def _wait(client, uid):
    for _ in range(600):
        got = client.get(f"/api/library/intake/{uid}").json()
        if got["status"] in ("ready", "failed"):
            return got
        time.sleep(0.05)
    raise AssertionError("intake read did not finish")


def _upload(client, name):
    data = (FIX / name).read_bytes()
    uid = uuid.uuid4().hex
    r = client.post("/api/library/intake/chunks", data={"upload_id": uid, "offset": "0", "total": str(len(data)),
                                                        "filename": name}, files={"chunk": (name, data)})
    assert r.status_code == 200, r.text
    return uid, _wait(client, uid)


@pytest.fixture
def client(monkeypatch):
    import deps
    monkeypatch.setattr(deps, "_reload_roster", lambda **kwargs: None)
    return TestClient(main.app)


def test_intake_stages_the_file_itself_and_reports_rows_and_questions(client):
    uid, got = _upload(client, "tile_quote_pasted.txt")
    assert got["status"] == "ready" and got["summary"]["format"] == "text"
    sheet = got["summary"]["sheets"][0]
    assert sheet["columns"] == ["Code", "Description", "Unit", "Price"] and sheet["row_count"] == 8
    body = {"sheet": sheet["name"], "kind": "items",
            "mapping": {"code": "Code", "name": "Description", "unit": "Unit", "unit_cost": "Price"}}
    p = client.post(f"/api/library/intake/{uid}/preview", json=body).json()
    assert {(r["code"], r["unit"], r["unit_cost"]) for r in p["staged"]} == {
        (c, MATERIALS[c]["unit"], MATERIALS[c]["unit_cost"]) for c in TILE}
    assert not p["can_import"] and {q["type"] for q in p["questions"]} == {"ambiguous_price", "total_like"}
    assert "ask the person" in p["notice"]
    assert client.post(f"/api/library/intake/{uid}/import", json={"preview_id": p["preview_id"]}).status_code == 422
    p = client.post(f"/api/library/intake/{uid}/preview", json={
        **body, "resolutions": {"ambiguous_price": "keep", "total_like": "keep"}}).json()
    assert p["can_import"] and not p["questions"]
    done = client.post(f"/api/library/intake/{uid}/import", json={"preview_id": p["preview_id"]}).json()
    assert done["applied"] and done["added"] == len(TILE)


def test_intake_reads_merged_headers_and_xls(client):
    uid, got = _upload(client, "supplier_pricelist_messy.xlsx")
    sheets = {s["name"]: s for s in got["summary"]["sheets"]}
    assert sheets["Flooring"]["header_row"] == 5 and sheets["Flooring"]["columns"][:4] == ["Item #", "Description", "Net Price", "U/M"]
    p = client.post(f"/api/library/intake/{uid}/preview", json={"sheet": "Flooring", "kind": "items", "mapping": {
        "code": "Item #", "name": "Description", "unit_cost": "Net Price", "unit": "U/M"}}).json()
    assert p["added"] == len(FLOORING) and p["can_import"] and p["error_count"] == 0
    assert any(q["type"] == "left_out" and q["row_count"] == 8 for q in p["answered"])
    uid, got = _upload(client, "tile_pricelist_legacy.xls")
    assert got["status"] == "ready", got
    assert got["summary"]["sheets"][0]["header_row"] == 4


class _Scripted:
    """agent_core's model, scripted: script(n, request) -> [("text", s) | ("tool", name, args)]."""
    model = "scripted"

    def __init__(self, script):
        self.messages, self.script, self.requests = self, script, []

    def create(self, **kw):
        from types import SimpleNamespace as NS
        self.requests.append(kw)
        out = []
        for i, step in enumerate(self.script(len(self.requests) - 1, kw)):
            out.append(NS(type="text", text=step[1]) if step[0] == "text"
                       else NS(type="tool_use", id=f"t{len(self.requests)}-{i}", name=step[1], input=step[2]))
        return NS(content=out, usage=None)


def _last_results(request) -> dict:
    """{tool name: parsed JSON} of the tool results agent_core sent back on its last user turn."""
    names = {}
    for m in request["messages"]:
        for b in m["content"] if isinstance(m["content"], list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_use":
                names[b["id"]] = b["name"]
            if isinstance(b, dict) and b.get("type") == "tool_result":
                text = b["content"] if isinstance(b["content"], str) else b["content"][0]["text"]
                names[b["tool_use_id"]] = (names.get(b["tool_use_id"]), text)
    return {v[0]: json.loads(v[1]) for v in names.values() if isinstance(v, tuple)}


@needs_ocr
def test_a_quote_photo_attached_in_the_chat_reaches_the_intake_through_the_assistant(monkeypatch):
    """Scripted model (no live model call) through agent_core, the turn token and the real HTTP routes: the photo
    attached to the message reaches the company-file intake with add_attachments_to_library, the preview lists every
    row and its question, and only the person's click imports."""
    import httpx
    import llm
    import library_intake
    from agent_core import catalogue, loop
    import otp_users
    from conftest import TEST_ROSTER
    monkeypatch.setattr(catalogue, "fetch", lambda force=False: ([], {}))
    # a turn token re-reads the seats on every call: the seats file holds the test roster
    monkeypatch.setattr(otp_users, "ROLES", tuple(set(TEST_ROSTER.values())))
    otp_users.save([{"email": f"{n.split()[0].lower()}@acme.test", "name": n, "role": r, "pw": ""}
                    for n, r in TEST_ROSTER.items()])
    app = TestClient(main.app)
    app.cookies.clear()     # the loopback is the agent: its turn token only, no browser session
    real_client = httpx.Client

    def loopback(request):
        r = app.request(request.method, request.url.path, params=request.url.params, content=request.content,
                        headers=dict(request.headers))
        return httpx.Response(r.status_code, content=r.content, headers=dict(r.headers))
    monkeypatch.setattr(httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(loopback),
                                                                  **{k: v for k, v in kw.items() if k != "transport"}))
    ids = {}

    def script(n, req):
        if n == 0:
            assert "add_attachments_to_library" in json.dumps(req["messages"][-1]["content"])
            return [("tool", "add_attachments_to_library", {})]
        got = _last_results(req)
        if n == 1:
            ids["uid"] = got["add_attachments_to_library"]["files"][0]["intake_id"]
            for _ in range(600):
                if library_intake._meta(ids["uid"]).get("status") in ("ready", "failed"):
                    break
                time.sleep(0.05)
            return [("tool", "read_library_intake", {"intake_id": ids["uid"]})]
        if n == 2:
            ids["sheet"] = got["read_library_intake"]["summary"]["sheets"][0]["name"]
            return [("tool", "preview_library_import", {"intake_id": ids["uid"], "sheet": ids["sheet"], "kind": "items",
                     "mapping": {"code": "Item", "name": "Description", "unit": "Unit", "unit_cost": "Price"}})]
        ids["staged"] = got["preview_library_import"]
        return [("text", "Five tile items are staged. Is the $1,460.00 membrane price per roll?")]

    model = _Scripted(script)
    monkeypatch.setattr(llm, "assistant_client", lambda: model)
    png = (FIX / "tile_quote_photo.png").read_bytes()
    out = loop.chat(None, "Add this quote to my prices.", [], user="Pat Manager", base_url="http://127.0.0.1:8031",
                    attachments=[{"kind": "image", "media_type": "image/png", "name": "quote.png",
                                  "data": base64.b64encode(png).decode()}])
    staged = ids["staged"]
    assert {(r["code"], r["unit"], r["unit_cost"]) for r in staged["staged"]} == {
        (c, MATERIALS[c]["unit"], MATERIALS[c]["unit_cost"]) for c in TILE}
    assert [q["type"] for q in staged["questions"]] == ["total_like"] and not staged["can_import"]
    assert "membrane" in out["reply"]
    assert costbook.load()["items"] == {}, "the turn staged it; only the person's click imports"


def test_a_pdf_price_list_is_read_as_a_cost_document_not_plan_content(monkeypatch):
    """A company whose plan reading is locked still imports its PDF price lists: the estimating reader tells a gated
    run_json that this is no plan content (plan_content=False), and reads nothing through the plan helpers."""
    import reading.launch
    seen = {}

    def gated(engine, module, args=(), *, plan_content=True, **kwargs):
        seen.update(engine=engine, module=module, plan_content=plan_content)
        if plan_content:
            raise reading.launch.ReadingSidecarError(engine, "locked")
        return price_documents.read(args[0], int(args[1]))

    import sys
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))   # the sidecar's own import root
    import price_documents
    monkeypatch.setattr(reading.launch, "run_json", gated)
    preview, _ = stage("pricelist_typed.pdf")
    assert seen == {"engine": "price-documents", "module": "backend.price_documents", "plan_content": False}
    assert_materials(preview, FLOORING + TILE)


# ── item_match: a row that may already be a library item ─────────────────────────────────────────────────────────────

def _library_lvt():
    costbook.put("items", "lvthouse", {"name": "LVT plank 7x48 20 mil", "unit": "sf", "unit_cost": 3.10,
                                        "code": "HOUSE-LVT", "category": "material"})
    costbook.put("items", "lvtlabor", {"name": "LVT plank 7x48 20 mil", "unit": "sf", "unit_cost": 1.5,
                                        "category": "labor"})
    costbook.put("items", "basehouse", {"name": "Rubber base 4 in coved", "unit": "lf", "unit_cost": 1.4,
                                         "category": "material"})


ROWS = json.dumps([{"name": "LVT plank 7x48, 20 mil wear", "unit": "SF", "unit_cost": 3.25},
                   {"name": "Rubber base 4in coved", "unit": "SF", "unit_cost": 1.62},
                   {"name": "Fictional transition strip", "unit": "EA", "unit_cost": 12.0}]).encode()


def test_item_match_offers_library_candidates_and_waits_for_the_person():
    _library_lvt()
    preview = costbook.preview("items", ROWS, "profile.json")
    group = issue(preview, "item_match")
    assert [r["row"] for r in group["rows"]] == [1] and not group["resolved"]
    candidates = group["rows"][0]["candidates"]
    assert [c["id"] for c in candidates] == ["lvthouse"], "same category and unit only (labor and LF items are not offered)"
    assert candidates[0]["why"] == "name" and candidates[0]["unit_cost"] == 3.10
    with pytest.raises(lib.LibraryError, match="flagged group"):
        costbook.commit(preview["preview_id"])
    with pytest.raises(lib.LibraryError, match="which library item"):
        costbook.preview("items", ROWS, "profile.json", resolutions={"item_match:1": {"action": "use"}})


def test_item_match_use_updates_that_item_and_remembers_the_name():
    _library_lvt()
    preview = costbook.preview("items", ROWS, "profile.json", resolutions={"item_match:1": {"action": "use", "value": "lvthouse"}})
    after = {c["after"]["id"]: c for c in preview["diff"]}
    assert after["lvthouse"]["state"] == "changed" and after["lvthouse"]["after"]["unit_cost"] == 3.25
    assert after["lvthouse"]["after"]["name"] == "LVT plank 7x48 20 mil"
    assert "LVT plank 7x48, 20 mil wear" in after["lvthouse"]["after"]["aliases"]
    costbook.commit(preview["preview_id"])
    again = costbook.preview("items", ROWS, "profile.json")
    assert issue(again, "item_match") is None, "the alias the person made is a confident match next time"
    assert {c["after"]["id"]: c["state"] for c in again["diff"]}["lvthouse"] == "unchanged"


@pytest.mark.parametrize("action,added", [("create", 3), ("skip", 2)])
def test_item_match_create_or_skip(action, added):
    _library_lvt()
    preview = costbook.preview("items", ROWS, "profile.json", resolutions={"item_match": action})
    assert issue(preview, "item_match")["resolved"]
    assert preview["added"] == added
    costbook.commit(preview["preview_id"])
    assert costbook.load()["items"]["lvthouse"]["unit_cost"] == 3.10


def test_item_match_never_offers_another_cost_type_or_unit():
    _library_lvt()
    rows = json.dumps([{"name": "LVT plank 7x48 20 mil glue down", "unit": "LF", "unit_cost": 2.0}]).encode()
    assert issue(costbook.preview("items", rows, "p.json"), "item_match") is None


# ── .xlsb: a public sample fetched at test time (no XLSB writer is a project dependency) ─────────────────────────────
XLSB_URL = "https://raw.githubusercontent.com/dimastbk/python-calamine/v0.8.3/tests/data/base.xlsb"
XLSB_SHA256 = "b3a6b5034076373fcf2c93979839738275fac80b9de64ac557235f5a286f7e89"


@pytest.fixture(scope="module")
def xlsb_sample():
    """python-calamine's own XLSB test workbook (MIT), pinned by tag and sha256; skipped cleanly offline."""
    import hashlib
    import urllib.request
    try:
        with urllib.request.urlopen(XLSB_URL, timeout=20) as response:
            data = response.read(1_000_000)
    except OSError as exc:
        pytest.skip(f"public XLSB sample unreachable ({exc.__class__.__name__})")
    if hashlib.sha256(data).hexdigest() != XLSB_SHA256:
        pytest.skip("public XLSB sample changed upstream; re-pin XLSB_SHA256 after checking it")
    return data


def test_an_xlsb_workbook_is_read(xlsb_sample):
    import legacy_spreadsheets
    assert legacy_spreadsheets.read(xlsb_sample, "sample.xlsb", inspect_only=True)["sheets"] == [
        "Sheet1", "Sheet2", "Sheet3", "Merged Cells"]
    packet = legacy_spreadsheets.read(xlsb_sample, "sample.xlsb", sheet="Sheet1", header_row=2)
    row = packet["headers"]
    # text, numbers, booleans, and date / time / duration cells as text (a duration crashed the reader before)
    assert row[:5] == ["String", 1, 1.1, True, False] and row[5] == "2010-10-10" and row[6] == "2010-10-10T10:10:10"
    assert row[8] == "10:10:10.100000" and packet["reader"]["format"] == "xlsb"



# ── text encodings ───────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("delimiter", [",", ";", "\t"])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1252", "latin-1", "utf-16"])
def test_csv_in_every_common_encoding_and_delimiter_keeps_accents_and_prices(delimiter, encoding):
    """A Windows "Save as CSV" is Windows-1252, not UTF-8: it must import (with a note), never be refused."""
    rows = [("Item", "Description", "Unit", "Price"), ("A1", "Café tile 12x12 ½ in", "sf", '"1,234.50"'),
            ("A2", "Señor base 4\" ±", "lf", "2.50")]
    text = "\n".join(delimiter.join(r) for r in rows) + "\n"
    data = text.encode(encoding)
    name = "list.csv"
    first = costbook.preview("items", data, name)
    out = costbook.preview("items", data, name, mapping=first["suggested_mapping"])
    got = [(c["after"]["name"], c["after"]["unit"], c["after"]["unit_cost"]) for c in out["diff"]]
    assert got == [("Café tile 12x12 ½ in", "sf", 1234.5), ('Señor base 4" ±', "lf", 2.5)]
    assert not out["row_errors"]
    legacy = encoding in ("cp1252", "latin-1")
    assert any("Windows-1252" in w for w in out["warnings"]) == legacy


def test_price_cells_with_usd_prefix_or_suffix_import_and_other_currencies_are_refused_by_name():
    data = (b"Item,Description,Unit,Price\n"
            b"A1,Stud,ea,USD 9.99\nA2,Board,sht,US$12.50\nA3,Tape,roll,3.50 USD\nA4,Mud,pail,\"$1,234.50\"\n"
            b"A5,Foreign,ea,\xe2\x82\xac 18.75\nA6,Bad,ea,EUR 4.00\n")
    first = costbook.preview("items", data, "p.csv")
    out = costbook.preview("items", data, "p.csv", mapping=first["suggested_mapping"])
    assert {c["after"]["code"]: c["after"]["unit_cost"] for c in out["diff"]} == {
        "A1": 9.99, "A2": 12.5, "A3": 3.5, "A4": 1234.5}
    errs = {e["row"]: e["message"] for e in out["row_errors"]}
    assert set(errs) == {6, 7} and "not US dollars" in errs[6] and "EUR" in errs[7]


def test_reimporting_a_5000_row_list_is_unchanged_and_fast_and_a_price_update_changes_only_those_rows():
    """The name lookup used to scan the whole library per row (16 s for 5,000 re-imported rows)."""
    def csv_bytes(bump=0):
        lines = ["SKU,Description,UoM,Cost"]
        for i in range(5000):
            cost = 10.00 + i * 0.37 + (0.01 if i < bump else 0)
            lines.append(f"SKU{i:05d},Item number {i} fictional,{['ea', 'sf', 'lf', 'bf'][i % 4]},{cost:.2f}")
        return ("\n".join(lines) + "\n").encode()

    def run(data):
        first = costbook.preview("items", data, "big.csv")
        return costbook.preview("items", data, "big.csv", mapping=first["suggested_mapping"])

    first = run(csv_bytes())
    assert first["added"] == 5000 and not first["row_errors"]
    costbook.commit(first["preview_id"])
    started = time.time()
    again = run(csv_bytes())
    assert (again["added"], again["changed"], again["unchanged"]) == (0, 0, 5000)
    assert time.time() - started < 10, "re-import must not scan the library once per row"
    updated = run(csv_bytes(bump=3))
    assert (updated["added"], updated["changed"], updated["unchanged"]) == (0, 3, 4997)
    assert [(c["before"]["unit_cost"], c["after"]["unit_cost"]) for c in updated["diff"] if c["state"] == "changed"] == [
        (10.0, 10.01), (10.37, 10.38), (10.74, 10.75)]


def test_pasted_quote_never_reads_a_quote_number_or_phone_number_as_a_price():
    text = (b"Vendor quote Q-1042\nCarpet tile 24x24 loop - $21.40/sy\nAdhesive 4 gal pail  118.00 ea\n"
            b"Rubber base 4\" cove  $1.62 / lf\nCall me. 555-0100\nPO REF AB-77\nFreight: $250.00 flat\nSubtotal 389.02\n")
    first = costbook.preview("items", text, "quote.txt")
    out = costbook.preview("items", text, "quote.txt", mapping=first["suggested_mapping"],
                           resolutions={"missing_unit": "skip"})
    got = [(c["after"]["name"], c["after"]["unit_cost"]) for c in out["diff"]]
    assert got == [("Carpet tile 24x24 loop", 21.4), ("Adhesive 4 gal pail", 118.0), ('Rubber base 4" cove', 1.62)]
    left = {r["name"] for g in out["issues"] if g["type"] == "left_out" for r in g["rows"]}
    assert any("Q-1042" in n for n in left) and any("555-0100" in n for n in left)


@pytest.mark.parametrize("header", ["Journeyman Rate", "Hourly", "$/hr", "Wage ($/hr)", "Pay Rate", "Base Pay"])
def test_labor_wage_column_is_recognised_under_the_names_contractors_use(header):
    data = f"Trade,{header},Burden %\nCarpenter,$38.50,32%\nLaborer,27.25,28%\n".encode()
    first = costbook.preview("labor_classes", data, "labor.csv")
    assert first["suggested_mapping"].get("base_wage") == header
    out = costbook.preview("labor_classes", data, "labor.csv", mapping=first["suggested_mapping"])
    assert not out["row_errors"]
    assert [(c["after"]["name"], c["after"]["base_wage"], c["after"]["burden_pct"]) for c in out["diff"]] == [
        ("Carpenter", 38.5, 32.0), ("Laborer", 27.25, 28.0)]


@pytest.mark.parametrize("header", ["Member", "Crew Member", "Labor Class", "Role"])
def test_crew_members_by_name_resolve_to_labor_classes_and_price_the_crew_hour_to_the_cent(header):
    labor = b"Trade,Hourly Wage,Burden %\nFlooring Installer,52,35\nLaborer,27.25,28\n"
    first = costbook.preview("labor_classes", labor, "labor.csv")
    costbook.commit(costbook.preview("labor_classes", labor, "labor.csv", mapping=first["suggested_mapping"])["preview_id"])
    crew = f"Crew,{header},Count\nCrew A,Flooring Installer,2\nCrew A,Laborer,1\n".encode()
    first = costbook.preview("crews", crew, "crew.csv")
    assert first["suggested_mapping"].get("labor_class_id") == header
    out = costbook.preview("crews", crew, "crew.csv", mapping=first["suggested_mapping"])
    assert not out["row_errors"] and len(out["diff"]) == 1
    # 2 x (52 x 1.35) + 1 x (27.25 x 1.28) = 140.40 + 34.88
    assert out["diff"][0]["after_rate"]["value"] == 175.28


def test_imported_supplier_prices_price_an_estimate_to_the_cent():
    """File -> wizard -> library -> estimate: every extended amount is qty x the printed price, worked by hand."""
    import pricing
    from modules.estimator_guide.model import EstimateLine, WorksheetModel
    preview, _ = stage("supplier_pricelist_messy.xlsx", resolutions={"container_coverage": "keep"})
    costbook.commit(preview["preview_id"])
    cases = [  # (item name, line unit, qty, expected extended)
        ("LVT plank 7x48, 20 mil wear", "sf", 1200, 3900.00),              # 1200 x 3.25
        ("Carpet tile 24x24, loop pile", "sy", 87.5, 1872.50),             # 87.5 x 21.40
        ("Carpet tile 24x24, loop pile", "sf", 90, 214.00),                 # 90 sf = 10 sy x 21.40
        ("VCT 12x12 standard", "sf", 333, 392.94),                         # 333 x 1.18
        ('Rubber base 4" coved, 120\' roll', "lf", 250.5, 405.81),         # 250.5 x 1.62
        ("Patching compound, 50 lb bag", "bag", 7, 229.25),                # 7 x 32.75
    ]
    lines = [EstimateLine(id=f"l{i}", item=name, role="finish", unit=unit, qty=qty)
             for i, (name, unit, qty, _) in enumerate(cases)]
    model = WorksheetModel(project_id="fictional", labor_margin_pct=0, material_margin_pct=0, freight_rate_pct=0,
                           tax_rate_pct=0, estimate_lines=lines)
    out = pricing.price_model(model, {"source": "fictional", "items": {}})
    got = [(ln["extended"], ln.get("matched_by")) for ln in out["lines"]]
    assert [g[0] for g in got] == [c[3] for c in cases], got
    assert out["totals"]["unpriced"] == 0


def test_merged_title_band_and_percent_formatted_blank_cells_read_the_same_in_xlsx_xls_and_ods(tmp_path):
    """An .ods whose price sheet has a merged title band and a % column formatted past its last value used to be
    skipped by the sheet scan (the wizard silently opened another sheet) or refused as 'formatting disagrees'."""
    import shutil
    import subprocess
    import openpyxl
    soffice = shutil.which("soffice")
    if not soffice:
        pytest.skip("LibreOffice (soffice) is not installed")
    wb = openpyxl.Workbook()
    wb.active.title = "Cover"
    wb.active["A1"] = "Fictional Supply price list"
    ws = wb.create_sheet("Drywall & Framing")
    ws.merge_cells("A1:E1")
    ws["A1"] = "DRYWALL & FRAMING"
    ws.merge_cells("A2:B2")
    ws["A2"] = "Product"
    ws.merge_cells("C2:E2")
    ws["C2"] = "Pricing"
    ws.append(["SKU", "Description", "UoM", "Price", "Disc %"])
    for row in [("ST-248", "2x4x8 stud", "ea", 4.25, 0.05), ("DW-12", "Drywall 1/2 in 4x8", "sht", 12.5, None),
                ("DW-58", "Drywall 5/8 in 4x8", "sht", 15.75, None)]:
        ws.append(list(row))
    ws.append(["", "Subtotal", "", 32.5, None])
    for r in range(4, 9):
        ws.cell(r, 5).number_format = "0%"          # formatted as percent past the last value: blank cells
        ws.cell(r, 4).number_format = '"$"#,##0.00'
    other = wb.create_sheet("Paint")
    other.append(["Item", "Name", "Unit", "Cost"])
    other.append(["PT-1", "Eggshell paint", "gal", 32.1])
    source = tmp_path / "nasty.xlsx"
    wb.save(source)
    for ext in ("xls", "ods"):
        subprocess.run([soffice, "--headless", "--convert-to", ext, "--outdir", str(tmp_path), str(source)],
                       check=True, capture_output=True, timeout=120)
    seen = {}
    for ext in ("xlsx", "xls", "ods"):
        data = (tmp_path / f"nasty.{ext}").read_bytes()
        opts = costbook_imports.options(data, f"nasty.{ext}", max_bytes=costbook.MAX_BYTES)
        assert (opts["sheet"], opts["header_row"]) == ("Drywall & Framing", 3), ext
        first = costbook.preview("items", data, f"nasty.{ext}", sheet=opts["sheet"], header_row=3)
        out = costbook.preview("items", data, f"nasty.{ext}", mapping=first["suggested_mapping"], sheet=opts["sheet"],
                               header_row=3)
        seen[ext] = [(c["after"]["code"], c["after"]["unit"], c["after"]["unit_cost"]) for c in out["diff"]]
    assert seen["xlsx"] == [("ST-248", "ea", 4.25), ("DW-12", "sht", 12.5), ("DW-58", "sht", 15.75)]
    assert seen["xls"] == seen["ods"] == seen["xlsx"]


def test_item_match_use_on_a_row_with_a_code_is_remembered_on_the_next_import_without_a_code_question():
    """'Use' puts the file's code on the library item; the re-import then found it as a code twin under another name
    and asked "Code already in your library under another name" instead of recognising the alias the person made."""
    costbook.put("items", "lvthouse", {"name": "LVT plank 7x48 20 mil", "unit": "sf", "unit_cost": 3.10, "category": "material"})
    rows = json.dumps([{"code": "Q1", "name": "LVT plank 7x48, 20 mil wear", "unit": "SF", "unit_cost": 3.25}]).encode()
    first = costbook.preview("items", rows, "q.json", resolutions={"item_match:1": {"action": "use", "value": "lvthouse"}})
    costbook.commit(first["preview_id"])
    item = costbook.load()["items"]["lvthouse"]
    assert item["code"] == "Q1" and item["unit_cost"] == 3.25 and "LVT plank 7x48, 20 mil wear" in item["aliases"]
    again = costbook.preview("items", rows, "q.json")
    assert issue(again, "library_duplicate") is None and issue(again, "item_match") is None
    assert not again["issues"] or all(g["type"] != "library_duplicate" for g in again["issues"])
    assert [(c["after"]["id"], c["state"]) for c in again["diff"]] == [("lvthouse", "unchanged")]
    # a different wording of the same code is still asked about
    other = json.dumps([{"code": "Q1", "name": "Some other wording", "unit": "SF", "unit_cost": 3.25}]).encode()
    assert issue(costbook.preview("items", other, "o.json"), "library_duplicate") is not None


def test_a_labor_import_opens_the_workbook_on_its_labor_sheet():
    # drywall trade check 2026-11-21: a contractor's workbook with a cover, a price list and a labor sheet opened its
    # labor import on the price list (more price-list words), with no column a labor rate could map to
    import openpyxl
    book = openpyxl.Workbook()
    book.active.title = "Cover"
    book.active["A1"] = "Fictional contractor costs"
    prices = book.create_sheet("Price list")
    prices.append(["Item #", "Description", "U/M", "Net Price", "Category"])
    prices.append(["FX-1", "Fictional 5/8 board", "SF", 0.58, "Board"])
    labor = book.create_sheet("Labor")
    labor.append(["Craft", "Rate / hr", "Fringe / hr"])
    labor.append(["Fictional hanger", 38.5, 9.25])
    buf = io.BytesIO()
    book.save(buf)
    data = buf.getvalue()
    client = TestClient(main.app)
    def sheet(**form):
        return client.post("/api/library/costbook/import/options", data=form, files={"file": ("costs.xlsx", data)}).json()["sheet"]
    assert sheet(kind="labor_classes") == "Labor"
    assert sheet(kind="items") == "Price list" and sheet() == "Price list"

