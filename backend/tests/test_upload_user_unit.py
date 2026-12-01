"""A sheet drawn at 2 points to the unit (/UserUnit 2) is twice the size its box says. The size an upload records, and
the 36 x 24 in the Documents tab shows, must be the sheet's real size, as the canvas and the scale reads have it."""
import io
import json
from pathlib import Path

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter
from pypdf.generic import FloatObject, NameObject

import main
import page_sort
import store


def _pdf(units: list[float]) -> bytes:
    doc = fitz.open()
    for _ in units:
        doc.new_page(width=1296, height=864).insert_text((72, 72), "A201")
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(doc.tobytes())))
    for page, unit in zip(writer.pages, units):
        if unit != 1:
            page[NameObject("/UserUnit")] = FloatObject(unit)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_sizes_apply_user_unit(tmp_path):
    path = tmp_path / "uu.pdf"
    path.write_bytes(_pdf([2, 1]))
    assert page_sort.sizes(path) == [[2592.0, 1728.0], [1296.0, 864.0]]
    assert page_sort.size_summary(page_sort.sizes(path)) == [{"w_in": 36.0, "h_in": 24.0, "pages": 1},
                                                             {"w_in": 18.0, "h_in": 12.0, "pages": 1}]


def test_upload_records_real_sheet_size(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "P", "source_files": []}))
    body = TestClient(main.app).post("/api/projects/p1/upload",
                                     files={"files": ("uu.pdf", _pdf([2]), "application/pdf")}).json()
    assert body["source_files"][0]["page_sizes"] == [{"w_in": 36.0, "h_in": 24.0, "pages": 1}]


def _odd_boxes() -> bytes:
    """Pages whose shown size is not their MediaBox: a crop box, a media box off the origin, /Rotate, /UserUnit."""
    from pypdf.generic import ArrayObject, NumberObject
    writer = PdfWriter()
    specs = [dict(media=(0, 0, 1000, 800), crop=(100, 100, 900, 700)),
             dict(media=(50, 60, 1250, 860), rotate=90),
             dict(media=(0, 0, 612, 792), rotate=270, unit=2),
             dict(media=(-100, -100, 500, 400), crop=(0, 0, 300, 200), rotate=180)]
    for spec in specs:
        page = writer.add_blank_page(100, 100)
        page[NameObject("/MediaBox")] = ArrayObject([FloatObject(v) for v in spec["media"]])
        if "crop" in spec:
            page[NameObject("/CropBox")] = ArrayObject([FloatObject(v) for v in spec["crop"]])
        if "rotate" in spec:
            page[NameObject("/Rotate")] = NumberObject(spec["rotate"])
        if "unit" in spec:
            page[NameObject("/UserUnit")] = FloatObject(spec["unit"])
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_page_tree_sizes_match_what_pdfium_shows(tmp_path):
    # sizes() reads the page tree (no page content, so a 1 GB plan set is not held in memory to count sheets); it must
    # say what PDFium shows for every box and turn, with /UserUnit on top
    path = tmp_path / "odd.pdf"
    path.write_bytes(_odd_boxes())
    got = page_sort.sizes(path)
    assert got == [[800.0, 600.0], [800.0, 1200.0], [1584.0, 1224.0], [300.0, 200.0]]
    assert got == page_sort._pdfium_sizes(path)


def test_a_file_that_does_not_open_has_no_sizes(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.7\nnot a document")
    with pytest.raises(Exception):
        page_sort.sizes(bad)


def test_a_sheets_frame_is_read_without_reading_the_whole_file(tmp_path, monkeypatch):
    # a 1 GB plan set was read whole into memory (and held until the garbage collector found pypdf's reference
    # cycles) for the size of one sheet: 2 s and 1 GB per canvas image request
    import pdfdoc
    path = tmp_path / "odd.pdf"
    path.write_bytes(_odd_boxes())
    monkeypatch.setattr(Path, "read_bytes", lambda self: (_ for _ in ()).throw(AssertionError("read the whole file")))
    frame = pdfdoc.page_metadata(path, 2)
    assert (frame.rect.width, frame.rect.height) == (1584.0, 1224.0) and frame.unit == 2 and frame.rotation == 270
    with pytest.raises(IndexError):
        pdfdoc.page_metadata(path, 9)
