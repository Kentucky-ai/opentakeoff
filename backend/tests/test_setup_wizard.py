"""Company setup, part A (owner 2026-10-21): every step of the walk-through, its progress saved per step so it resumes,
and reading an old proposal or estimate for the markups and the standard language. The read offers only what the
document prints (a percentage on the same line as its label, items under a printed heading), never saves on its own,
and is for company admins only. Fictional companies and documents throughout."""
import io

import pdf_fixtures as fitz
import openpyxl
import pytest
from docx import Document
from fastapi.testclient import TestClient

import main
import settings as settings_mod
import users
from setup_import import document_text, read_markups, read_proposal, split_proposal

# One job's bid-form proposal (fictional): its scope, prices and alternate follow the warranty and fill its lists.
JOB_PROPOSAL = """Example Floors LLC
BID SUBMITTAL FORM
Project
Maple Street Clinic - Riverton
WARRANTY
Example Floors LLC warrants its labor and installation to be free from defects in workmanship for one (1) year from
the date of substantial completion. Flooring materials carry their manufacturers' warranties.
BID PRICES / COST BREAKDOWN
Labor
$4,100.00
Bid Amount
$9,876.54
ADD ALTERNATE
ADD ALT 1 - 4" vinyl base in Storage 107 and Utility 108 (120 LF).
ADD $321.00
INCLUSIONS
T-1 Sampleco Field Grey 12x24 porcelain in Lobby 101, Corridor 102 and Toilet 103 (A-2.1); Sampleco grout color
matched to the finish schedule
RB1 Sampleco 4" rubber base in Office 104 and Office 105
Setting materials, grout, sealant and normal installation cleanup
EXCLUSIONS
Epoxy flooring and integral base in Storage 107 / Utility 108 - by the G.C.'s epoxy installer (Addendum 1)
Wood base (101 / 102 / 104) - trim carpentry, by others
Floor preparation, leveling and patching beyond minor trowel patching; moisture testing and moisture
mitigation
Hazardous material testing, identification or abatement
Substrate preparation beyond ASTM F710 requirements
"""


def test_an_old_job_proposal_offers_only_the_company_language_and_shows_what_it_left_out():
    keep, dropped = split_proposal(read_proposal(JOB_PROPOSAL), JOB_PROPOSAL)
    # the warranty ends where the price block starts: no job's dollars, no ADD ALT in the company warranty
    assert keep["warranty_text"].startswith("Example Floors LLC warrants") and "$" not in keep["warranty_text"]
    assert "ALT" not in keep["warranty_text"] and keep["warranty_text"].endswith("manufacturers' warranties.")
    assert keep["standard_inclusions"] == ["Setting materials, grout, sealant and normal installation cleanup"]
    assert keep["standard_exclusions"] == [
        "Floor preparation, leveling and patching beyond minor trowel patching; moisture testing and moisture mitigation",
        "Hazardous material testing, identification or abatement",
        "Substrate preparation beyond ASTM F710 requirements"]                 # a standard's number is not a tag
    left = {(d["key"], d["text"][:12]): d["why"] for d in dropped}
    assert left[("standard_inclusions", "T-1 Sampleco")] == "a finish tag or sheet"
    assert left[("standard_inclusions", "RB1 Sampleco")] == "a finish tag or sheet"
    assert left[("standard_exclusions", "Epoxy floori")] == "a room number"
    assert left[("standard_exclusions", "Wood base (1")] == "a room number"
    assert all(d["text"] for d in dropped) and len(dropped) == 4

PROPOSAL = """Example Floors LLC
Proposal for Maple Street Clinic
This proposal is valid for 45 days.

Pricing basis
Labor margin: 28%
Material markup 25%
Sales tax 7%
Freight 3%
Overhead 10%
Contingency included in pricing

INCLUSIONS:
- Floor preparation up to 1/8 in.
- Rubber base at all resilient flooring
3. Transitions at changes of finish

Exclusions
• Moisture mitigation
• Furniture moving

Warranty: One (1) year workmanship from substantial completion.

Terms and Conditions
Net 30 from invoice.
Retainage not to exceed 5%.

Acceptance
Signed ____________________
"""


def test_markups_are_read_only_where_a_percentage_is_printed_beside_its_label():
    found = read_markups(PROPOSAL)
    values = {k: v["value"] for k, v in found.items()}
    assert values == {"default_labor_margin_pct": 28.0, "default_material_margin_pct": 20.0,
                      "default_tax_rate_pct": 7.0, "default_freight_rate_pct": 3.0, "default_overhead_pct": 10.0}
    # a 25% markup is a 20% gross margin (bid = cost / (1 - margin)), and the line it came from travels with it
    assert found["default_material_margin_pct"]["converted_from_markup"] is True
    assert found["default_material_margin_pct"]["evidence"] == "Material markup 25%"
    # "Contingency included" names no number, and no bond is printed: nothing is offered for either
    assert "default_contingency_pct" not in found and "default_bond_pct" not in found


def test_no_number_is_invented():
    assert read_markups("Labor margin per our standard rates\nTax: see attached\nOverhead and profit included") == {}
    assert read_markups("Labor margin 120%") == {}          # not a margin a bid can carry
    assert read_proposal("Scope: install LVT in rooms 101-110.\nThank you for the opportunity.") == {}


def test_proposal_language_is_read_under_its_printed_headings():
    found = read_proposal(PROPOSAL)
    assert found["standard_inclusions"] == ["Floor preparation up to 1/8 in.", "Rubber base at all resilient flooring",
                                            "Transitions at changes of finish"]
    assert found["standard_exclusions"] == ["Moisture mitigation", "Furniture moving"]
    assert found["warranty_text"] == "One (1) year workmanship from substantial completion."
    assert found["terms_text"] == "Net 30 from invoice.\nRetainage not to exceed 5%."   # "Acceptance" ends it
    assert found["proposal_valid_days"] == 45


def _pdf(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    page.insert_textbox(fitz.Rect(40, 40, 572, 752), text, fontsize=9)
    out = doc.tobytes()
    doc.close()
    return out


def _docx(text: str) -> bytes:
    doc = Document()
    for line in text.splitlines():
        doc.add_paragraph(line)
    table = doc.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text, table.rows[0].cells[1].text = "Bond", "1.5%"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _xlsx() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Item", "Value"])
    ws.append(["Labor margin", "32%"])
    ws.append(["Material margin", 0.3])   # a bare fraction in a cell is not read as a percent
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_pdf_word_and_excel_documents_are_read_and_other_files_refused():
    pdf = document_text("old.pdf", _pdf(PROPOSAL))
    assert read_markups(pdf)["default_labor_margin_pct"]["value"] == 28.0
    # the PDF's font has no bullet glyph and extracts "•" as "?": the bullet is still dropped from the item
    assert read_proposal(pdf)["standard_exclusions"] == ["Moisture mitigation", "Furniture moving"]
    word = document_text("old.docx", _docx(PROPOSAL))
    assert read_markups(word)["default_bond_pct"]["value"] == 1.5           # a table row reads as one line
    assert read_proposal(word)["standard_exclusions"] == ["Moisture mitigation", "Furniture moving"]
    sheet = read_markups(document_text("old.xlsx", _xlsx()))
    assert {k: v["value"] for k, v in sheet.items()} == {"default_labor_margin_pct": 32.0}
    with pytest.raises(ValueError):
        document_text("notes.txt", b"Labor margin 30%")


def test_the_import_saves_nothing_and_is_for_admins_only():
    before = settings_mod.get_settings()
    admin = TestClient(main.app)   # conftest: the manager seat
    r = admin.post("/api/company/setup/import", files={"file": ("old-proposal.pdf", _pdf(PROPOSAL), "application/pdf")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["markups"]["default_labor_margin_pct"]["value"] == 28.0 and body["proposal"]["proposal_valid_days"] == 45
    assert settings_mod.get_settings() == before           # nothing saved until the person saves the step
    assert admin.post("/api/company/setup/import", files={"file": ("x.txt", b"hello", "text/plain")}).status_code == 422
    estimator = TestClient(main.app)
    estimator.cookies.set("spline_session", users.make_token("Sam Estimator"))
    assert estimator.post("/api/company/setup/import",
                          files={"file": ("old-proposal.pdf", _pdf(PROPOSAL), "application/pdf")}).status_code == 403
    anon = TestClient(main.app)
    anon.cookies.clear()
    assert anon.post("/api/company/setup/import", files={"file": ("a.pdf", b"x", "application/pdf")}).status_code == 401


def test_step_progress_is_saved_and_keeps_only_known_steps():
    s = settings_mod.update_settings(setup_steps=["company", "labor", "bogus", "company", "team"])
    assert s["setup_steps"] == ["company", "labor", "team"]
    assert settings_mod.get_settings()["setup_steps"] == ["company", "labor", "team"]
    c = TestClient(main.app)
    assert c.post("/api/settings", json={"setup_steps": ["company", "trades", "markups"]}).json()["setup_steps"] == [
        "company", "trades", "markups"]
    assert settings_mod.update_settings(setup_steps="company")["setup_steps"] == ["company", "trades", "markups"]  # not a list: ignored
    estimator = TestClient(main.app)
    estimator.cookies.set("spline_session", users.make_token("Sam Estimator"))
    assert estimator.post("/api/settings", json={"setup_steps": []}).status_code == 403


def test_the_walk_through_lists_every_part_a_step_in_order():
    # The backend's allowed step ids and the setup sheets are one list; a sheet added to one must reach the other
    # (redesign v2 §2: the walk-through became the G-001…G-010 setup sheets, lib/setupModel.js).
    import re
    from pathlib import Path
    import company_setup
    js = (Path(main.__file__).resolve().parent.parent / "frontend/src/lib/setupModel.js").read_text()
    block = js[js.index("export const SHEETS = ["):js.index("];", js.index("export const SHEETS = ["))]
    assert tuple(re.findall(r'id: "([a-z_]+)"', block)) == settings_mod.SETUP_STEPS == company_setup.SHEETS == (
        "company", "trades", "cost_data", "import", "conditions", "labor", "markups", "proposal", "team", "first_bid")
