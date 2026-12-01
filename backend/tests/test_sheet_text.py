"""Sheet text layer — the reading half of the agent loop (sheet_image.extract_sheet_text).

Contract pinned here:
- lines come back with normalized bboxes in the SAME visual frame as
  sheet-image (origin top-left, y down, fractions of visual W/H) — including
  on ROTATED pages, where PyMuPDF extracts words in unrotated space and the
  extractor must push every bbox through page.rotation_matrix. Skipping that
  transform shifts every bbox without anything crashing (the frame-alignment
  law), so the rotated case is asserted numerically here;
- crop keeps lines by bbox CENTER; q is a case-insensitive substring filter;
- a scanned/raster page (no text layer) returns empty lines, not an error;
- missing file / page out of range are 404s.
"""
import json
from urllib.parse import urlencode

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import config
import main
import store

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
PAGE_W, PAGE_H = 200, 100


def _make_pdf(path):
    doc = fitz.open()
    # page 1: unrotated, two labels far apart (left-middle and right-top)
    p1 = doc.new_page(width=PAGE_W, height=PAGE_H)
    p1.insert_text(fitz.Point(50, 60), "ROOM 101", fontsize=10)
    p1.insert_text(fitz.Point(120, 20), "CPT-01 CARPET", fontsize=10)
    # page 2: same label, page rotated 90 — visual rect becomes 100x200
    p2 = doc.new_page(width=PAGE_W, height=PAGE_H)
    p2.insert_text(fitz.Point(50, 60), "ROT", fontsize=12)
    p2.set_rotation(90)
    # page 3: no text at all (a scanned sheet)
    doc.new_page(width=PAGE_W, height=PAGE_H)
    doc.save(path)
    doc.close()


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    src = tmp_path / "p1" / "source"
    src.mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Clinic"}))
    _make_pdf(src / "plan.pdf")
    return TestClient(main.app), tmp_path


def _get(client, **params):
    q = urlencode(params)   # '#' in sheet keys must never read as a URL fragment
    return client.get(f"/api/projects/p1/canvas/sheet-lines?{q}", headers=HDR)


def test_lines_with_normalized_bboxes(ws):
    client, _ = ws
    r = _get(client, sheet="plan.pdf")
    assert r.status_code == 200
    body = r.json()
    assert body["page_pt"] == [PAGE_W, PAGE_H] and body["rotation"] == 0
    texts = {l["text"]: l["bbox"] for l in body["lines"]}
    assert "ROOM 101" in texts and "CPT-01 CARPET" in texts
    for bb in texts.values():
        assert all(0.0 <= v <= 1.0 for v in bb) and bb[0] < bb[2] and bb[1] < bb[3]
    # insert_text's point is the BASELINE: glyphs sit mostly above y=60 → the
    # bbox brackets it. x starts at the insertion point.
    room = texts["ROOM 101"]
    assert room[0] == pytest.approx(50 / PAGE_W, abs=0.02)
    assert room[1] < 60 / PAGE_H < room[3] + 0.05


def test_rotated_page_bboxes_are_visual_frame(ws):
    client, _ = ws
    r = _get(client, sheet="plan.pdf#2")
    assert r.status_code == 200
    body = r.json()
    assert body["rotation"] == 90
    assert body["page_pt"] == [PAGE_H, PAGE_W]   # visual: swapped
    (line,) = body["lines"]
    assert line["text"] == "ROT"
    x0, y0, x1, y1 = line["bbox"]
    # unrotated word bbox ≈ (50, 51..64) maps through rotation_matrix
    # (x' = 100 - y, y' = x) then normalizes by visual W=100, H=200:
    # x ≈ (100-64)/100 .. (100-51)/100 ≈ 0.36..0.49, y ≈ 50/200 .. 77/200
    assert all(0.0 <= v <= 1.0 for v in (x0, y0, x1, y1))
    assert x0 == pytest.approx(0.36, abs=0.06) and x1 == pytest.approx(0.49, abs=0.06)
    assert y0 == pytest.approx(0.25, abs=0.03)


def test_crop_filters_by_line_center(ws):
    client, _ = ws
    r = _get(client, sheet="plan.pdf", x0=0.5, y0=0.0, x1=1.0, y1=0.5)
    texts = [l["text"] for l in r.json()["lines"]]
    assert texts == ["CPT-01 CARPET"]


def test_q_substring_filter_is_case_insensitive(ws):
    client, _ = ws
    r = _get(client, sheet="plan.pdf", q="cpt")
    texts = [l["text"] for l in r.json()["lines"]]
    assert texts == ["CPT-01 CARPET"]


def test_scanned_page_returns_empty_lines_not_error(ws):
    client, _ = ws
    r = _get(client, sheet="plan.pdf#3")
    assert r.status_code == 200
    assert r.json()["lines"] == [] and r.json()["truncated"] is False


def test_missing_source_and_page_out_of_range_are_404(ws):
    client, _ = ws
    assert _get(client, sheet="ghost.pdf").status_code == 404
    assert _get(client, sheet="plan.pdf#9").status_code == 404
