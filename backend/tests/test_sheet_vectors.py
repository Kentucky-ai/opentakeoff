"""Sheet vector layer — the PDF's linework as data (sheet_image.extract_sheet_vectors).

trace_room floods a rendered raster, so its corners land on pixel centers. The
canvas is exact because it floods a mask built from the PDF's own segments and
snaps the traced ring onto real segment endpoints. This endpoint is the server
side of that: the lines, as segments, in the frame everything else speaks.

Contract pinned here:
- segments come back normalized in the SAME visual frame as sheet-image and
  sheet-lines (origin top-left, y down, fractions of visual W/H) — including on
  ROTATED pages, where PyMuPDF reports drawings in unrotated space and every
  point must go through page.rotation_matrix. Skipping that shifts every
  segment without anything crashing (the frame-alignment law), so the rotated
  case is asserted numerically;
- flags carry curve / fill-only bits, widths carry POINTS (device-independent);
- beziers flatten to exactly CURVE_STEPS chords, matching lib/oneclick.js — a
  differently-flattened door swing puts the two masks out of agreement at the
  gaps that matter most;
- a segment survives the crop if EITHER endpoint is inside it (a wall crossing
  the window edge still has to bound the flood);
- zero-length segments are dropped (they cannot bound anything);
- a dense page truncates at the cap and SAYS so;
- a page with no vector layer returns empty segs, not an error;
- missing file / page out of range are 404s.
"""
import json
from urllib.parse import urlencode

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import config
import main
import sheet_image
import store

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
PAGE_W, PAGE_H = 200, 100


@pytest.mark.parametrize("rotation", [0, 90])
def test_optional_precise_luminance_preserves_geometry_and_tracks_crops(tmp_path, rotation):
    doc = fitz.open()
    page = doc.new_page(width=200, height=100)
    page.draw_line((10, 10), (40, 10), color=(0, 0, 0))
    page.draw_line((60, 10), (90, 10), color=(.72, .72, .72))
    page.set_rotation(rotation)
    doc.save(tmp_path / "pens.pdf")
    doc.close()
    plain = sheet_image.extract_sheet_vectors(tmp_path, "pens.pdf")
    styled = sheet_image.extract_sheet_vectors(tmp_path, "pens.pdf", include_luminance=True)
    assert "lum" not in plain
    assert {k: v for k, v in styled.items() if k != "lum"} == plain
    assert styled["lum"] == [0, 184]
    capped = sheet_image.extract_sheet_vectors(tmp_path, "pens.pdf", max_segs=1, include_luminance=True)
    assert capped["truncated"] and capped["lum"] == [0]
    assert len(capped["lum"]) == len(capped["flags"]) == len(capped["segs"]) // 4


def _make_pdf(path):
    doc = fitz.open()
    # page 1: a closed 40x20 "room" at (20,20), one heavy wall + one hairline
    p1 = doc.new_page(width=PAGE_W, height=PAGE_H)
    p1.draw_rect(fitz.Rect(20, 20, 60, 40), color=(0, 0, 0), width=0.96)
    p1.draw_line(fitz.Point(120, 20), fitz.Point(160, 20), color=(0, 0, 0), width=0.24)
    # a bezier (door swing) far right
    p1.draw_bezier(fitz.Point(170, 60), fitz.Point(175, 65), fitz.Point(180, 70),
                   fitz.Point(185, 75), color=(0, 0, 0), width=0.5)
    # page 2: same single line, page rotated 90 → visual rect becomes 100x200
    p2 = doc.new_page(width=PAGE_W, height=PAGE_H)
    p2.draw_line(fitz.Point(0, 0), fitz.Point(PAGE_W, 0), color=(0, 0, 0), width=1)
    p2.set_rotation(90)
    # page 3: nothing drawn at all (a scanned sheet)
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
    return client.get(f"/api/projects/p1/canvas/sheet-vectors?{q}", headers=HDR)


def _quads(body):
    """segs flat array → [(x0,y0,x1,y1), ...]"""
    s = body["segs"]
    return [tuple(s[i:i + 4]) for i in range(0, len(s), 4)]


def test_segments_in_the_normalized_visual_frame(ws):
    client, _ = ws
    r = _get(client, sheet="plan.pdf")
    assert r.status_code == 200
    body = r.json()
    assert body["page_pt"] == [PAGE_W, PAGE_H] and body["rotation"] == 0
    assert body["seg_count"] == len(body["flags"]) == len(body["widths"])
    assert body["seg_count"] * 4 == len(body["segs"])
    # every coordinate is a 0..1 fraction
    assert all(0.0 <= v <= 1.0 for v in body["segs"])
    # the room rect's top edge: (20,20)→(60,20) = (0.1,0.2)→(0.3,0.2)
    quads = _quads(body)
    assert any(abs(q[0] - 0.1) < 1e-6 and abs(q[1] - 0.2) < 1e-6
               and abs(q[2] - 0.3) < 1e-6 and abs(q[3] - 0.2) < 1e-6 for q in quads)


def test_rotated_page_goes_through_the_rotation_matrix(ws):
    """The frame-alignment law: on a 90-rotated page the visual frame is
    100x200, and the line drawn along the unrotated top edge must come back
    along a visual EDGE — not floating in the middle, which is what skipping
    page.rotation_matrix produces (silently)."""
    client, _ = ws
    body = _get(client, sheet="plan.pdf#2").json()
    assert body["rotation"] == 90
    assert body["page_pt"] == [PAGE_H, PAGE_W]        # visual dims swapped
    quads = _quads(body)
    assert quads, "the rotated page must still yield segments"
    # unrotated (0,0)→(200,0) becomes a full-height run down a visual edge
    xs = {round(q[0], 3) for q in quads} | {round(q[2], 3) for q in quads}
    ys = sorted({round(q[1], 3) for q in quads} | {round(q[3], 3) for q in quads})
    assert xs <= {0.0, 1.0}, f"expected a vertical visual edge, got xs={xs}"
    assert ys[0] < 0.01 and ys[-1] > 0.99, f"expected full visual height, got {ys}"


def test_flags_mark_curves_and_widths_are_in_points(ws):
    client, _ = ws
    body = _get(client, sheet="plan.pdf").json()
    curved = [i for i, f in enumerate(body["flags"]) if f & sheet_image.SEG_CURVE]
    assert len(curved) == sheet_image.CURVE_STEPS, "one bezier → exactly CURVE_STEPS chords"
    # widths are the authored POINT widths, not device pixels
    assert 0.96 in body["widths"] and 0.24 in body["widths"]
    assert body["widths"][curved[0]] == 0.5


def test_bezier_flattening_matches_the_canvas_constant(ws):
    """oneclick.js flattens beziers to CURVE_STEPS chords. If the two sides
    disagree, the server mask and the canvas mask differ at door swings — the
    exact geometry that decides whether a room seals."""
    from pathlib import Path
    js = (Path(__file__).resolve().parents[2] / "frontend/src/lib/oneclick.js").read_text()
    assert f"CURVE_STEPS = {sheet_image.CURVE_STEPS};" in js


def test_crop_keeps_a_segment_with_either_endpoint_inside(ws):
    client, _ = ws
    # a window over the left room only; the hairline at x=120..160 (0.6..0.8) is out
    body = _get(client, sheet="plan.pdf", x0=0.0, y0=0.0, x1=0.4, y1=1.0).json()
    quads = _quads(body)
    assert quads
    assert all(q[0] <= 0.4 or q[2] <= 0.4 for q in quads)
    # …and a window whose edge CUTS the room keeps the crossing walls
    cut = _quads(_get(client, sheet="plan.pdf", x0=0.0, y0=0.0, x1=0.2, y1=1.0).json())
    assert any(max(q[0], q[2]) > 0.2 for q in cut), "a wall crossing the window edge must survive"


def test_dense_page_truncates_out_loud(ws):
    client, _ = ws
    body = _get(client, sheet="plan.pdf", max_segs=2).json()
    assert body["seg_count"] == 2
    assert body["truncated"] is True
    assert body["seg_total"] > 2, "seg_total reports what was actually there"


def test_untruncated_page_says_so(ws):
    client, _ = ws
    body = _get(client, sheet="plan.pdf").json()
    assert body["truncated"] is False and body["seg_count"] == body["seg_total"]


def test_page_with_no_vector_layer_is_empty_not_an_error(ws):
    client, _ = ws
    r = _get(client, sheet="plan.pdf#3")
    assert r.status_code == 200
    assert r.json()["segs"] == [] and r.json()["seg_count"] == 0


def test_missing_sheet_and_page_out_of_range_are_404s(ws):
    client, _ = ws
    assert _get(client, sheet="nope.pdf").status_code == 404
    assert _get(client, sheet="plan.pdf#9").status_code == 404


def test_unknown_project_is_404(ws):
    client, _ = ws
    q = urlencode({"sheet": "plan.pdf"})
    assert client.get(f"/api/projects/nope/canvas/sheet-vectors?{q}", headers=HDR).status_code == 404


# ── image_frac: the scan signal the tracer tiers on ──────────────────────────
# A scan wrapper is "mostly placed image, almost no linework". Its few vectors
# are a title block, and a flood bounded by those returns a confident WRONG
# room — so the tracer has to know the difference before it trusts a vector
# verdict. image_frac is the server-side twin of the canvas's imageFrac, and it
# is deliberately SHEET-level: the crop never changes it, because "is this
# sheet a picture?" is not a property of the window you asked about.

def test_image_frac_is_zero_on_a_pure_vector_page(ws):
    client, _ = ws
    body = _get(client, sheet="plan.pdf").json()
    assert body["image_frac"] == 0.0


def _put_image_pdf(ws_dir, name, img_rect, segs=0):
    """A page carrying one placed image over img_rect, plus `segs` stroked
    lines — the two axes the scan rule reads."""
    doc = fitz.open()
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 40), False)
    pix.clear_with(200)
    page.insert_image(img_rect, pixmap=pix)
    for i in range(segs):
        x = (i % 180) + 5
        page.draw_line(fitz.Point(x, 5), fitz.Point(x, 8), color=(0, 0, 0), width=0.5)
    out = ws_dir / "p1" / "source" / name
    doc.save(out)
    doc.close()


def test_image_frac_reports_a_placed_image(ws):
    client, ws_dir = ws
    # cover exactly the left half of the page with a raster image
    _put_image_pdf(ws_dir, "scan.pdf", fitz.Rect(0, 0, PAGE_W / 2, PAGE_H))
    body = _get(client, sheet="scan.pdf").json()
    assert 0.45 <= body["image_frac"] <= 0.55, body["image_frac"]
    # ...and a scan wrapper trips the canvas's rule: image >= 10%, segs < 500
    assert body["image_frac"] >= 0.10 and body["seg_total"] < 500


def test_image_frac_is_sheet_level_not_crop_level(ws):
    client, ws_dir = ws
    _put_image_pdf(ws_dir, "scan.pdf", fitz.Rect(0, 0, PAGE_W / 2, PAGE_H))
    whole = _get(client, sheet="scan.pdf").json()["image_frac"]
    # a crop entirely inside the UN-imaged right half still reports the sheet's
    # own fraction — cropping must not make a scan look like a vector sheet
    cropped = _get(client, sheet="scan.pdf", x0=0.6, y0=0.0, x1=1.0, y1=1.0).json()["image_frac"]
    assert cropped == whole


def test_image_frac_alone_never_declares_a_scan(ws):
    """The rule is an AND for a reason. Verified against the real Restaurant Hot
    Chicken title sheet: image_frac 0.114 (a logo/rendering) beside 268,293
    segments of real linework. An image-fraction-only rule would call that a
    scan and trace a CAD sheet off pixels. Image fraction says 'there is a
    picture here', never 'this is a picture of a plan'."""
    client, ws_dir = ws
    # a logo covering ~25% of the page, on a sheet dense with real linework
    _put_image_pdf(ws_dir, "titleblock.pdf", fitz.Rect(0, 0, PAGE_W / 2, PAGE_H / 2), segs=600)
    body = _get(client, sheet="titleblock.pdf").json()
    assert body["image_frac"] >= 0.10, body["image_frac"]
    assert body["seg_total"] >= 500, body["seg_total"]
    scan_wrapper = body["image_frac"] >= 0.10 and body["seg_total"] < 500
    assert scan_wrapper is False


def test_calibration_rides_along_iff_the_sheet_is_calibrated(ws):
    """Additive keys for readers that speak feet: a calibrated sheet's reply
    carries units_per_px + ft_per_pt (= 2 x upp — the canvas renders at 2 px/pt);
    an uncalibrated sheet carries neither. trace.js destructures named keys and
    ignores extras, so the tracer contract is untouched."""
    client, tmp = ws
    body = _get(client, sheet="plan.pdf").json()
    assert "units_per_px" not in body and "ft_per_pt" not in body

    ann_dir = tmp / "p1" / "takeoff_canvas"
    ann_dir.mkdir(parents=True, exist_ok=True)
    (ann_dir / "annotations.json").write_text(json.dumps({
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1", "rev": 1,
        "sheets": [{"sheet_id": "plan.pdf", "units_per_px": 0.05}],
        "conditions": [], "shapes": [],
    }))
    body = _get(client, sheet="plan.pdf").json()
    assert body["units_per_px"] == 0.05
    assert body["ft_per_pt"] == 0.1
    # a different, uncalibrated sheet of the same project still carries neither
    body = _get(client, sheet="plan.pdf#3").json()
    assert "units_per_px" not in body and "ft_per_pt" not in body


# ── PDF layers (OCGs) — the #180 follow-up: facts only, classification stays in JS ──

def _make_layered_pdf(path):
    doc = fitz.open()
    on = doc.add_ocg("A-WALL-FULL", on=True)
    off = doc.add_ocg("A-FLOR-PATT", on=False)
    anno = doc.add_ocg("A-ANNO-DIMS", on=True)
    p = doc.new_page(width=PAGE_W, height=PAGE_H)
    p.draw_line(fitz.Point(10, 10), fitz.Point(90, 10), width=0.96, oc=on)
    p.draw_line(fitz.Point(10, 30), fitz.Point(90, 30), width=0.96, oc=on)
    p.draw_line(fitz.Point(10, 50), fitz.Point(90, 50), width=0.3, oc=off)
    p.draw_line(fitz.Point(10, 70), fitz.Point(90, 70), width=0.24, oc=anno)
    p.draw_line(fitz.Point(10, 90), fitz.Point(90, 90), width=0.5)          # no layer
    doc.save(path)
    doc.close()


def test_layers_ride_the_reply_as_facts(ws):
    """`layers` (name + default visibility) and `seg_layers` (per-seg index, −1
    for unlayered ink) are FACTS — role classification stays in lib/layers.js,
    the one implementation the canvas and the MCP tracer share. Hidden-layer
    ink never even reaches the stream: fitz honors OCG default visibility when
    interpreting the file, which is ROLE_HIDDEN for free, server-side."""
    client, tmp = ws
    _make_layered_pdf(tmp / "p1" / "source" / "layered.pdf")
    body = _get(client, sheet="layered.pdf").json()
    names = [L["name"] for L in body["layers"]]
    assert names == ["A-WALL-FULL", "A-ANNO-DIMS"]      # first-seen order; OFF layer absent
    assert all(L["on"] is True for L in body["layers"])
    assert body["seg_count"] == 4                       # the A-FLOR-PATT line was never emitted
    assert len(body["seg_layers"]) == body["seg_count"] == len(body["flags"]) == len(body["widths"])
    wall = names.index("A-WALL-FULL")
    anno = names.index("A-ANNO-DIMS")
    assert body["seg_layers"] == [wall, wall, anno, -1]


def test_unlayered_sheet_payload_is_byte_compatible(ws):
    """No OCGs → no `layers`, no `seg_layers` — every pre-layer consumer sees
    the identical reply, and trace.js short-circuits to the pre-port mask."""
    client, _ = ws
    body = _get(client, sheet="plan.pdf").json()
    assert "layers" not in body and "seg_layers" not in body


def test_seg_layers_stay_parallel_through_a_crop(ws):
    client, tmp = ws
    _make_layered_pdf(tmp / "p1" / "source" / "layered.pdf")
    # a window over the bottom half keeps the anno + unlayered lines only
    body = _get(client, sheet="layered.pdf", x0=0, y0=0.55, x1=1, y1=1).json()
    assert len(body["seg_layers"]) == body["seg_count"] == 2
    names = [L["name"] for L in body["layers"]]
    assert body["seg_layers"] == [names.index("A-ANNO-DIMS"), -1]


def test_drop_layers_filters_server_side(ws):
    """Consumer-driven seg reduction: the caller names layers to leave out (the
    classification of WHICH stays in lib/layers.js — one rulebook), the server
    filters by name, and the whole seg budget goes to what remains. This is
    what turns a truncated dense-sheet window into a usable one."""
    client, tmp = ws
    _make_layered_pdf(tmp / "p1" / "source" / "layered.pdf")
    body = _get(client, sheet="layered.pdf").json()
    assert body["seg_count"] == 4
    from urllib.parse import urlencode
    q = urlencode({"sheet": "layered.pdf"}) + "&drop_layer=A-ANNO-DIMS"
    body = client.get(f"/api/projects/p1/canvas/sheet-vectors?{q}", headers=HDR).json()
    assert body["seg_count"] == 3                       # the anno line is gone
    names = [L["name"] for L in body.get("layers", [])]
    assert "A-ANNO-DIMS" not in names                   # dropped layers leave the table too
    assert len(body["seg_layers"]) == 3


def test_drop_layers_frees_the_truncation_budget(ws):
    client, tmp = ws
    _make_layered_pdf(tmp / "p1" / "source" / "layered.pdf")
    # cap tighter than the sheet: unfiltered truncates, filtered fits
    body = _get(client, sheet="layered.pdf", max_segs=3).json()
    assert body["truncated"] is True
    from urllib.parse import urlencode
    q = urlencode({"sheet": "layered.pdf", "max_segs": 3}) + "&drop_layer=A-ANNO-DIMS"
    body = client.get(f"/api/projects/p1/canvas/sheet-vectors?{q}", headers=HDR).json()
    assert body["truncated"] is False and body["seg_count"] == 3
