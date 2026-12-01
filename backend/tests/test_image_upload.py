"""Image (PNG/JPG) plan ingest: raster uploads become single-page-PDF plan sheets.

Regression for a silent-loss bug: /upload and /upload-chunk only stored .pdf files,
so a scan uploaded as a plan came back {added: 0} with no error — the image was
simply dropped. _store_image now wraps PNG/JPG/JPEG into fitz-built single-page
PDFs at storage time, deduped by the ORIGINAL image bytes (the converted PDF is
not byte-stable across conversions). .webp stays out: this venv's PyMuPDF 1.28.0
cannot decode WebP (fitz.Pixmap raises FzErrorFormat 'unknown image file format').
"""
import hashlib
import io
import json
import zipfile

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import config
import main
import store


def _pdf(label="sheet") -> bytes:
    """A real one-page PDF: an upload that does not open is refused (sweep-04), so stand-in bytes no longer pass."""
    doc = fitz.open()
    doc.new_page(width=612, height=792).insert_text((72, 72), label)
    return doc.tobytes()


def _img(width=100, height=80, dpi=None, shade=220, fmt="png") -> bytes:
    """Small solid-shade raster built with fitz (the venv has no PIL).
    Without set_dpi, fitz round-trips PNG metadata as 96 DPI."""
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, width, height), 0)
    pix.clear_with(shade)
    if dpi:
        pix.set_dpi(dpi, dpi)
    return pix.tobytes(fmt)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "proj1").mkdir()
    (tmp_path / "proj1" / "project.json").write_text(json.dumps({"id": "proj1", "name": "P", "source_files": []}))
    return TestClient(main.app)


def _upload(client, *files):
    return client.post("/api/projects/proj1/upload", files=[("files", f) for f in files])


# ── conversion math (deterministic — pinned) ──────────────────────────────────

def test_plausible_dpi_gate():
    assert main._plausible_dpi(0) == 150      # absent
    assert main._plausible_dpi(35) == 150     # below floor
    assert main._plausible_dpi(36) == 36      # floor inclusive
    assert main._plausible_dpi(96) == 96      # fitz's no-metadata default kept
    assert main._plausible_dpi(1200) == 1200  # ceiling inclusive
    assert main._plausible_dpi(1201) == 150   # above ceiling


def test_image_to_pdf_rect_math_300dpi():
    # 100×80 px @ 300 DPI → page rect 100/300*72 = 24pt × 80/300*72 = 19.2pt
    doc = fitz.open(stream=main._image_to_pdf(_img(100, 80, dpi=300)), filetype="pdf")
    assert doc.page_count == 1
    assert doc[0].rect.width == pytest.approx(24.0, abs=0.01)
    assert doc[0].rect.height == pytest.approx(19.2, abs=0.01)


def test_image_to_pdf_implausible_dpi_defaults_150():
    # 2400 DPI metadata is implausible (>1200) → assume 150: 100/150*72 = 48pt
    doc = fitz.open(stream=main._image_to_pdf(_img(100, 80, dpi=2400)), filetype="pdf")
    assert doc[0].rect.width == pytest.approx(48.0, abs=0.01)
    assert doc[0].rect.height == pytest.approx(38.4, abs=0.01)


# ── /upload ───────────────────────────────────────────────────────────────────

def test_single_png_becomes_plan_sheet(client, tmp_path):
    png = _img(100, 80, dpi=300)
    r = _upload(client, ("Floor Plan.png", png, "image/png"))
    assert r.status_code == 200
    j = r.json()
    assert j["added"] == 1
    (entry,) = j["source_files"]
    assert entry["name"] == "Floor Plan.pdf"
    assert entry["kind"] == "plan"
    assert entry["converted_from"] == "png"
    assert entry["orig_sha256"] == hashlib.sha256(png).hexdigest()
    stored = (tmp_path / "proj1" / "source" / "Floor Plan.pdf").read_bytes()
    assert entry["sha256"] == hashlib.sha256(stored).hexdigest()  # sha of the stored PDF, not the image
    assert entry["bytes"] == len(stored)
    doc = fitz.open(stream=stored, filetype="pdf")
    assert doc.page_count == 1
    assert doc[0].rect.width == pytest.approx(24.0, abs=0.01)   # 100px / 300dpi * 72
    assert doc[0].rect.height == pytest.approx(19.2, abs=0.01)  # 80px / 300dpi * 72


def test_jpg_accepted(client):
    j = _upload(client, ("hall scan.jpg", _img(fmt="jpg", dpi=150), "image/jpeg")).json()
    assert j["added"] == 1
    assert j["source_files"][0]["name"] == "hall scan.pdf"
    assert j["source_files"][0]["converted_from"] == "jpg"


def test_reupload_same_png_dedups(client):
    png = _img()
    assert _upload(client, ("scan.png", png, "image/png")).json()["added"] == 1
    j = _upload(client, ("scan.png", png, "image/png")).json()
    assert j["added"] == 0                      # true duplicate skipped, no error
    assert len(j["source_files"]) == 1
    # content-keyed, not name-keyed: same bytes under a new name still dedup
    assert _upload(client, ("renamed.png", png, "image/png")).json()["added"] == 0


def test_same_name_different_image_decollides(client, tmp_path):
    assert _upload(client, ("A101.png", _img(shade=100), "image/png")).json()["added"] == 1
    j = _upload(client, ("A101.png", _img(shade=200), "image/png")).json()
    assert j["added"] == 1                      # BOTH kept, not dropped
    assert sorted(s["name"] for s in j["source_files"]) == ["A101-2.pdf", "A101.pdf"]
    assert (tmp_path / "proj1" / "source" / "A101.pdf").exists()
    assert (tmp_path / "proj1" / "source" / "A101-2.pdf").exists()


def test_image_decollides_against_existing_pdf(client):
    # a converted image must not overwrite a real PDF sheet that owns the name
    assert _upload(client, ("A101.pdf", _pdf("real sheet"), "application/pdf")).json()["added"] == 1
    j = _upload(client, ("A101.png", _img(), "image/png")).json()
    assert j["added"] == 1
    assert sorted(s["name"] for s in j["source_files"]) == ["A101-2.pdf", "A101.pdf"]


def test_undecodable_image_skipped(client):
    j = _upload(client, ("broken.png", b"not a real png", "image/png")).json()
    assert j["added"] == 0 and j["source_files"] == []
    # reported, not silently dropped: the estimator learns which file did not land
    assert [s["name"] for s in j["skipped"]] == ["broken.png"]


def test_zip_mixed_pdf_png_txt(client, tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("plans/A101.pdf", _pdf())
        z.writestr("plans/scan.png", _img())
        z.writestr("notes.txt", "not a plan")
    j = _upload(client, ("planset.zip", buf.getvalue(), "application/zip")).json()
    assert j["added"] == 2                      # pdf + converted png; txt skipped
    by_name = {s["name"]: s for s in j["source_files"]}
    assert sorted(by_name) == ["A101.pdf", "scan.pdf"]
    assert "converted_from" not in by_name["A101.pdf"]   # verbatim PDFs keep _store_pdf's shape
    assert by_name["scan.pdf"]["converted_from"] == "png"
    assert (tmp_path / "proj1" / "source" / "scan.pdf").exists()


# ── /upload-chunk ─────────────────────────────────────────────────────────────

def test_chunked_image_upload(client, tmp_path):
    png = _img(120, 90, dpi=300)
    mid = len(png) // 2
    data = {"upload_id": "u1", "name": "Big Scan.png", "index": "0", "total": "2"}
    r1 = client.post("/api/projects/proj1/upload-chunk", data=data,
                     files={"chunk": ("chunk", png[:mid], "application/octet-stream")})
    assert r1.status_code == 200 and r1.json().get("received") == 1
    r2 = client.post("/api/projects/proj1/upload-chunk", data={**data, "index": "1"},
                     files={"chunk": ("chunk", png[mid:], "application/octet-stream")})
    assert r2.status_code == 200
    j = r2.json()
    assert j["added"] == 1 and j["done"] is True
    (entry,) = j["source_files"]
    assert entry["name"] == "Big Scan.pdf"
    assert entry["converted_from"] == "png"
    assert entry["orig_sha256"] == hashlib.sha256(png).hexdigest()
    doc = fitz.open(tmp_path / "proj1" / "source" / "Big Scan.pdf")
    assert doc.page_count == 1
    assert doc[0].rect.width == pytest.approx(28.8, abs=0.01)   # 120px / 300dpi * 72
    assert doc[0].rect.height == pytest.approx(21.6, abs=0.01)  # 90px / 300dpi * 72
