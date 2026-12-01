"""Scanned sheets (project_record/text_coverage.py; 2026-10-28): a sheet whose drawing text is a raster image the index
never read is marked at record build from the source PDF, an absence claim over it is "unverified" rather than standing,
and the hand-off names it. Fictional fixtures: tiny PDFs synthesized here with PDFium; no customer data."""
import ctypes
import io
import json

import pytest

pdfium = pytest.importorskip("pypdfium2")
import pypdfium2.raw as R  # noqa: E402

from project_record import text_coverage as tc  # noqa: E402


W, H = 1224.0, 792.0       # an 11x17 sheet, landscape


def _jpeg(mode: str, size=(400, 300)) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new(mode, size, 255 if mode == "L" else (200, 120, 40)).save(buf, format="JPEG")
    return buf.getvalue()


def _image(pdf, page, data: bytes, box):
    img = pdfium.PdfImage.new(pdf)
    img.load_jpeg(io.BytesIO(data), inline=False, pages=[page])
    x0, y0, x1, y1 = box
    img.set_matrix(pdfium.PdfMatrix().scale(x1 - x0, y1 - y0).translate(x0, y0))
    page.insert_obj(img)


def _text(pdf, page, text: str, x: float, y: float):
    obj = R.FPDFPageObj_NewTextObj(pdf.raw, b"Helvetica", ctypes.c_float(10))
    buf = ctypes.create_string_buffer((text + "\0").encode("utf-16-le"))
    R.FPDFText_SetText(obj, ctypes.cast(buf, ctypes.POINTER(R.FPDF_WCHAR)))
    R.FPDFPageObj_Transform(obj, 1, 0, 0, 1, x, y)
    R.FPDFPage_InsertObject(page.raw, obj)


def _pdf(path, pages):
    """pages: [{"images": [(mode, (x0, y0, x1, y1) in points, px size)], "texts": [(text, x, y)], "rotate": deg}]"""
    pdf = pdfium.PdfDocument.new()
    for spec in pages:
        page = pdf.new_page(W, H)
        for mode, box, px in spec.get("images") or []:
            _image(pdf, page, _jpeg(mode, px), box)
        for text, x, y in spec.get("texts") or []:
            _text(pdf, page, text, x, y)
        if spec.get("rotate"):
            page.set_rotation(spec["rotate"])
        page.gen_content()
    pdf.save(str(path))
    pdf.close()


TITLE_BLOCK = [("SHEET E-601", 1150, 40), ("ELECTRICAL SCHEDULES", 1150, 60)]


def test_bilevel_images_are_text_bearing_at_any_size_above_the_floor():
    m = {"image_fraction": 0.2, "text_chars": 600, "text_objects": 90,
         "images": [{"bbox_norm": [0.58, 0.04, 0.85, 0.63], "fraction": 0.16, "bpp": 1, "gray": True, "dpi": 400},
                    {"bbox_norm": [0.1, 0.1, 0.2, 0.2], "fraction": 0.01, "bpp": 1, "gray": True, "dpi": 400}]}
    got = tc.judge(m, {"items": [["CONDUIT TRENCH DETAIL", 0.1, 0.5, 0.2, 0.52]]})
    assert got["scanned"] and got["kind"] == "regions" and got["unread_regions"][0] == [0.58, 0.04, 0.85, 0.63]
    tiny = {**m, "images": m["images"][1:]}
    assert not tc.judge(tiny, {"items": []})["scanned"]          # 1% of the sheet is under the floor


# ── the absence verifier and the hand-off ───────────────────────────────────────────────────────────────────────────

def _rec(*sheets):
    """A record holding scanned sheets: (number, discipline, sheet_id)."""
    ents, scanned = {}, []
    for number, disc, sid in sheets:
        cov = {"scanned": True, "image_fraction": 0.2, "text_chars": 600, "text_objects": 90, "unread_fraction": 0.2,
               "kind": "regions", "unread_regions": [[0.58, 0.04, 0.85, 0.63]]}
        ents[f"sheet:{sid}"] = {"kind": "sheet", "facts": {"number": number, "discipline": disc, "text_coverage": cov}}
        scanned.append({"sheet_id": sid, "number": number, "discipline": disc, "kind": "regions", "unread_fraction": 0.2})
    ents["sheet:set.pdf#1"] = {"kind": "sheet", "facts": {"number": "A-101", "discipline": "architectural"}}
    return {"entities": ents, "parts": {"plans": {"text_coverage": {"scanned": scanned}}}}


def _nothing(project_id, subject, **kw):
    return {"passages": [], "partial": False}


SCANS = (("E-601", "electrical", "set.pdf#44"), ("P-601", "plumbing", "set.pdf#33"))


def test_an_absence_over_scanned_sheets_is_unverified_not_standing(tmp_path):
    from reply_checks import absence_event, check_absence
    reply = "No crash rating is printed anywhere in the set for the security bollards."
    res = check_absence(reply, None, rec=_rec(*SCANS), project_dir=tmp_path, search=_nothing)
    entry = res["checked"][0]
    assert entry["decision"] == "unverified" and entry["scanned"] == ["E-601", "P-601"]
    assert "E-601, P-601" in entry["why"] and "not indexed" in entry["why"]
    assert [x["number"] for x in res["unverified"][0]["scanned"]] == ["E-601", "P-601"] and not res["contradicted"]
    ev = absence_event(res)
    assert ev["unverified"] == 1 and ev["checked"][0]["decision"] == "unverified"
    # a set without scanned sheets: the same claim stands as before
    plain = check_absence(reply, None, rec=_rec(), project_dir=tmp_path, search=_nothing)
    assert plain["checked"][0]["decision"] == "stands" and plain["unverified"] == []
    assert "scanned" not in absence_event(plain)["checked"][0]


def test_the_claims_scope_decides_which_scanned_sheets_matter(tmp_path):
    from reply_checks import check_absence
    rec = _rec(*SCANS)
    on_a101 = check_absence("Sheet A-101 does not show any crash rating for the bollards.", None, rec=rec,
                            project_dir=tmp_path, search=_nothing)
    assert on_a101["checked"][0]["decision"] == "stands"
    on_e601 = check_absence("Sheet E-601 does not show any crash rating for the bollards.", None, rec=rec,
                            project_dir=tmp_path, search=_nothing)
    assert on_e601["checked"][0]["decision"] == "unverified" and on_e601["checked"][0]["scanned"] == ["E-601"]
    plumbing = check_absence("The plumbing drawings do not specify a backflow preventer model.", None, rec=rec,
                             project_dir=tmp_path, search=_nothing)
    assert plumbing["checked"][0]["scope"] == "discipline:plumbing"
    assert plumbing["checked"][0]["decision"] == "unverified" and plumbing["checked"][0]["scanned"] == ["P-601"]
    spec = check_absence("The specifications do not specify a crash rating for the bollards.", None, rec=rec,
                         project_dir=tmp_path, search=_nothing)
    assert [(c["scope"], c["decision"]) for c in spec["checked"]] == [("spec", "stands")]   # the books are not sheets


def test_a_reply_that_already_names_the_scans_stands(tmp_path):
    from reply_checks import check_absence
    reply = ("No crash rating is printed in the indexed text; E-601 and P-601 are scanned images whose text is not "
             "indexed.")
    res = check_absence(reply, None, rec=_rec(*SCANS), project_dir=tmp_path, search=_nothing)
    assert all(c["decision"] != "unverified" for c in res["checked"]) and res["unverified"] == []


def test_the_repair_note_and_the_code_caveat_name_the_scanned_sheets(tmp_path):
    import reply_checks
    reply =("The bollards are Forms and Surfaces Helio.\n\nNo crash rating is printed anywhere in the set for the "
             "security bollards.\n\nAsk if you want the fixture schedule.")
    absence = reply_checks.check_absence(reply, None, rec=_rec(*SCANS), project_dir=tmp_path, search=_nothing)
    res = {"absence": absence, "polarity": [], "found": bool(absence["unverified"])}
    note = reply_checks.source_note(res)
    assert note.startswith("[OpenTakeoff] Before this is shown")
    assert "cannot be established over E-601, P-601" in note and "not indexed" in note
    assert 'get_sheet_image sheet_id "set.pdf#44", crop x0=0.58 y0=0.04 x1=0.85 y1=0.63' in note
    assert "say that the indexed text does not show it" in note
    fixed = reply_checks.source_replace(reply, res)
    paras = fixed.split("\n\n")
    assert paras[1].startswith("No crash rating is printed anywhere")          # the claim is kept as written
    assert paras[2] == reply_checks.scanned_caveat(absence["unverified"])       # one line under it
    assert paras[2].startswith("Not verified on E-601, P-601:") and paras[3].startswith("Ask if")


def test_source_check_counts_an_unverified_claim_as_found(tmp_path, monkeypatch):
    import reply_checks
    real = reply_checks.check_absence
    monkeypatch.setattr(reply_checks, "check_absence", lambda reply, pid, results=(), **kw: real(
        reply, pid, results, rec=_rec(*SCANS), project_dir=tmp_path, search=_nothing))
    res = reply_checks.source_check("No crash rating is printed anywhere in the set.", None, [], project_dir=tmp_path)
    assert res["found"] and res["absence"]["unverified"] and not res["absence"]["contradicted"]


def test_the_handoff_names_scanned_sheets_of_the_questions_discipline():
    from agent_v2 import record
    res = {"status": "not_in_record", "missing": ["crash rating"]}
    rec = _rec(*SCANS, ("G-020", "general", "set.pdf#3"))
    note = record.handoff_note("lookup_mark", "crash rating", res, {"arg": "What crash rating do the electrical "
                                                                            "bollards have?"}, None, rec=rec)
    line = next(ln for ln in note.splitlines() if ln.startswith("- SCANNED:"))
    assert "E-601 (sheet_id set.pdf#44)" in line and "G-020" in line and "P-601" not in line
    assert line.endswith("are images whose drawing text is not indexed; read them as images (get_sheet_image) before "
                         "saying something is not printed.")
    one = record.handoff_note("lookup_mark", "x", res, {"arg": "What crash rating do the bollards have?"}, None,
                              rec=_rec(SCANS[0]))
    assert "- SCANNED: E-601 (sheet_id set.pdf#44) is an image whose drawing text is not indexed; read it as an image" in one
    # no discipline asked: every scanned sheet; no scanned sheet: no line
    assert "P-601" in record.handoff_note("lookup_mark", "x", res, {"arg": "What is the crash rating?"}, None, rec=rec)
    assert "- SCANNED:" not in record.handoff_note("lookup_mark", "x", res, {"arg": "q"}, None, rec=_rec())


def test_a_scanned_sheet_counts_only_where_it_could_print_the_subject(tmp_path):
    """Round 7, 2026-10-28: 'shelf counts' was unverified over a UL-assemblies sheet and a site plan's code excerpt."""
    from reply_checks import check_absence
    rec = _rec(("G020A", "general", "set.pdf#20"), ("E-601", "electrical", "set.pdf#44"))
    rec["entities"]["sheet:set.pdf#20"]["facts"]["title"] = "UL ASSEMBLIES"
    rec["entities"]["sheet:set.pdf#44"]["facts"]["title"] = "ELECTRICAL SCHEDULES AND DETAILS"
    shelf = check_absence("No shelf counts are given for the casework anywhere in the set.", None, rec=rec,
                          project_dir=tmp_path, search=_nothing)
    assert shelf["checked"][0]["decision"] == "unverified" and shelf["checked"][0]["scanned"] == ["E-601"]
    rec["entities"]["sheet:set.pdf#44"]["facts"]["title"] = "ELECTRICAL SITE PLAN"
    shelf = check_absence("No shelf counts are given for the casework anywhere in the set.", None, rec=rec,
                          project_dir=tmp_path, search=_nothing)
    assert shelf["checked"][0]["decision"] == "stands"
