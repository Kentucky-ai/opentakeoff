"""Marked-set PDF export tests (no Claude, no network).

GET /canvas/export burns the canvas shapes/markups onto the source sheets and
prepends a quantities legend. Real PDFs are built with fitz so the output can
be reopened and inspected — page count, legend totals, on-sheet labels, and
(for rotated pages) that geometry lands where the canvas showed it.
"""
from conftest import private_fixture
import json

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import canvas_export
import config
import main
import store


def _write_project(root, pid, name, pages, rotation=0, size=(1000, 700)):
    proj = root / pid
    (proj / "source").mkdir(parents=True)
    doc = fitz.open()
    for _ in range(pages):
        pg = doc.new_page(width=size[0], height=size[1])
        if rotation:
            pg.set_rotation(rotation)
    doc.save(proj / "source" / "A-160.pdf")
    doc.close()
    record = {"id": pid, "name": name, "source_files": [
        {"name": "A-160.pdf", "bytes": 1, "sha256": "a", "kind": "plan"}]}
    (proj / "project.json").write_text(json.dumps(record))
    return proj


def _write_ann(proj, ann):
    (proj / "takeoff_canvas").mkdir(exist_ok=True)
    (proj / "takeoff_canvas" / "annotations.json").write_text(json.dumps(ann))


def test_pin_reference_is_not_a_marked_sheet(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    proj = _write_project(tmp_path, "pin-only", "Reference only", pages=1)
    _write_ann(proj, {"shapes": [], "conditions": [], "markups": [
        {"id": "pin", "type": "image", "sheet_id": "A-160.pdf", "reference_only": True,
         "src": "data:image/png;base64,unneeded", "at": [0.5, 0.5], "w": 0.2, "aspect": 1}
    ]})
    record = json.loads((proj / "project.json").read_text())
    ann = json.loads((proj / "takeoff_canvas" / "annotations.json").read_text())
    assert canvas_export.build_marked_set(record, proj / "source", ann) == (None, [])


_ANN = {
    "schema": "spline.takeoff_canvas.v1", "project_id": "p1",
    "sheets": [{"sheet_id": "A-160.pdf", "units_per_px": 0.05}],
    "conditions": [
        {"id": "c1", "finish_tag": "lvt", "color": "#2563eb", "fill": "#c96442",
         "hatch": "diag", "multiplier": 1, "flooring_type": "lvt"},
        {"id": "c2", "finish_tag": "demo", "color": "#dc2626", "fill": "none",
         "hatch": "cross", "multiplier": 1},
    ],
    "shapes": [
        {"id": "s1", "sheet_id": "A-160.pdf", "condition_id": "c1",
         "measure_role": "floor_area",
         "verts_norm": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.4], [0.1, 0.4]],
         "computed": {"area_sf": 100.0, "perimeter_lf": 40.0}},
        {"id": "s2", "sheet_id": "A-160.pdf", "condition_id": "c1",
         "measure_role": "deduct",
         "verts_norm": [[0.2, 0.2], [0.3, 0.2], [0.3, 0.3], [0.2, 0.3]],
         "computed": {"area_sf": 10.0}},
        {"id": "s3", "sheet_id": "A-160.pdf#2", "condition_id": "c2",
         "measure_role": "linear",
         "verts_norm": [[0.5, 0.5], [0.8, 0.5]],
         "computed": {"perimeter_lf": 30.0, "area_sf": 0}},
        {"id": "s4", "sheet_id": "A-160.pdf#2", "condition_id": "c2",
         "measure_role": "count", "verts_norm": [[0.6, 0.6]],
         "computed": {"count": 1}},
    ],
    "markups": [
        {"id": "m1", "sheet_id": "A-160.pdf", "type": "text",
         "at": [0.7, 0.2], "text": "gc fixes curb"},
        {"id": "m2", "sheet_id": "A-160.pdf", "type": "highlight", "tip": "round",
         "color": "#ffd60a", "w": 0.012,
         "pts": [[0.1, 0.1], [0.2, 0.12], [0.3, 0.1], [0.4, 0.14]]},
        {"id": "m3", "sheet_id": "A-160.pdf", "type": "highlight", "tip": "chisel",
         "color": "#3fa9ff", "w": 0.012,
         "pts": [[0.1, 0.3], [0.25, 0.32], [0.4, 0.3]]},
    ],
}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    proj = _write_project(tmp_path, "p1", "Maple Test", pages=2)
    _write_ann(proj, _ANN)
    _write_project(tmp_path, "p2", "Empty", pages=1)  # no annotations at all
    return TestClient(main.app)


_NEW_TILED = ["chevron", "hexagon", "penny", "octagondot", "pinwheel",
              "harlequin", "woodgrain", "concrete"]


def test_export_draws_tiled_drafting_hatches(tmp_path, monkeypatch):
    """Every 2026-07 drafting-set pattern lands real vector work on the sheet
    (regression: unknown hatch ids fell through _hatch and exported blank)."""
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    proj = _write_project(tmp_path, "p3", "Hatch QA", pages=1)
    conds, shapes = [], []
    for i, h in enumerate(_NEW_TILED):
        x = 0.05 + (i % 4) * 0.22
        y = 0.08 + (i // 4) * 0.4
        conds.append({"id": f"c{i}", "finish_tag": f"H{i}", "color": "#2563eb",
                      "fill": "none", "hatch": h, "multiplier": 1})
        shapes.append({"id": f"s{i}", "sheet_id": "A-160.pdf",
                       "condition_id": f"c{i}", "measure_role": "floor_area",
                       "verts_norm": [[x, y], [x + 0.18, y],
                                      [x + 0.18, y + 0.3], [x, y + 0.3]],
                       "computed": {"area_sf": 50.0, "perimeter_lf": 30.0}})
    _write_ann(proj, {"schema": "spline.takeoff_canvas.v1", "project_id": "p3",
                      "sheets": [{"sheet_id": "A-160.pdf", "units_per_px": 0.05}],
                      "conditions": conds, "shapes": shapes, "markups": []})
    client = TestClient(main.app)
    r = client.get("/api/projects/p3/canvas/export")
    assert r.status_code == 200
    out = fitz.open(stream=r.content, filetype="pdf")
    assert out.page_count == 2
    # 8 outlined shapes alone would be a handful of drawing items; every tiled
    # pattern must contribute real clipped strokes/fills on top of that.
    items = sum(len(d["items"]) for d in out[1].get_drawings())
    assert items > 160


def test_export_pdf_has_legend_plus_marked_pages(client):
    r = client.get("/api/projects/p1/canvas/export")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/pdf")
    assert "marked set.pdf" in r.headers["content-disposition"]
    out = fitz.open(stream=r.content, filetype="pdf")
    assert out.page_count == 3  # legend + p.1 + p.2

    legend = out[0].get_text()
    assert "Maple Test" in legend
    assert "lvt" in legend and "demo" in legend
    assert "90 SF" in legend        # net: 100 floor − 10 deduct
    assert "30 LF" in legend
    assert "1 EA" in legend
    assert "A-160.pdf" in legend

    p1 = out[1].get_text()
    assert "100 SF" in p1           # floor_area chip
    assert "deduct" in p1
    assert "gc fixes curb" in p1  # text markup
    p2 = out[2].get_text()
    assert "30 LF" in p2


def test_cond_totals_reconciled_deduct_not_double_subtracted():
    """#140 — a deduct carrying cuts_shape_id was boolean-subtracted into its
    parent at commit time, so the parent's own area_sf already nets the hole
    out; the legend must NOT subtract the deduct's area again. A legacy
    independent deduct (no cuts_shape_id) still subtracts. Mirrors frontend
    lib/totals.js."""
    cond = {"multiplier": 1}
    parent = {"measure_role": "floor_area", "computed": {"area_sf": 90.0}}  # 100 gross − 10 hole
    reconciled = {"measure_role": "deduct", "cuts_shape_id": "sp",
                  "computed": {"area_sf": 10.0}}
    legacy = {"measure_role": "deduct", "computed": {"area_sf": 5.0}}
    out = canvas_export._cond_totals(cond, [parent, reconciled, legacy])
    assert "85 SF" in out          # 90 − 5; a double-deduct would read 75 SF


def test_export_draws_highlighter_ink(client):
    """Both highlighter tips reach the marked set: a translucent stroke (round)
    and a filled ribbon (chisel), in the stroke's own ink color."""
    r = client.get("/api/projects/p1/canvas/export")
    out = fitz.open(stream=r.content, filetype="pdf")
    drawings = out[1].get_drawings()
    yellow = [d for d in drawings if d.get("color") and all(abs(a - b) < 0.02 for a, b in zip(d["color"], (1.0, 0.839, 0.039)))]
    assert yellow, "round highlighter stroke missing"
    assert any(0.2 < (d.get("stroke_opacity") or 1) < 0.6 for d in yellow)
    blue_fill = [d for d in drawings if d.get("fill") and all(abs(a - b) < 0.02 for a, b in zip(d["fill"], (0.247, 0.663, 1.0)))]
    assert blue_fill, "chisel highlighter ribbon missing"
    assert any(0.2 < (d.get("fill_opacity") or 1) < 0.6 for d in blue_fill)


def test_export_conflict_when_canvas_empty(client):
    r = client.get("/api/projects/p2/canvas/export")
    assert r.status_code == 409
    assert "nothing drawn" in r.json()["detail"]


def test_export_unknown_project_404(client):
    assert client.get("/api/projects/nope/canvas/export").status_code == 404


def test_export_skips_missing_source_sheet(client, tmp_path):
    ann = json.loads((tmp_path / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    ann["shapes"].append({
        "id": "s9", "sheet_id": "GHOST.pdf", "condition_id": "c1",
        "measure_role": "floor_area",
        "verts_norm": [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]],
        "computed": {"area_sf": 5.0}})
    _write_ann(tmp_path / "p1", ann)
    r = client.get("/api/projects/p1/canvas/export")
    assert r.status_code == 200
    assert "GHOST.pdf" in r.headers.get("x-spline-skipped-sheets", "")
    out = fitz.open(stream=r.content, filetype="pdf")
    assert out.page_count == 3  # ghost sheet dropped, not fatal
    assert "GHOST.pdf" in out[0].get_text()  # legend calls out what's missing


def test_legend_by_sheet_breakdown(client, tmp_path):
    # one condition across two sheets, deduct on the first — the legend's
    # BY SHEET rows carry each sheet's NET quantity, distinct from the total
    proj = _write_project(tmp_path, "p4", "BySheet", pages=2)
    ann = {
        "schema": "spline.takeoff_canvas.v1", "project_id": "p4",
        "sheets": [], "markups": [],
        "conditions": [{"id": "c1", "finish_tag": "lvt", "color": "#2563eb",
                        "fill": "none", "hatch": "diag", "multiplier": 1}],
        "shapes": [
            {"id": "s1", "sheet_id": "A-160.pdf", "condition_id": "c1",
             "measure_role": "floor_area",
             "verts_norm": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.4], [0.1, 0.4]],
             "computed": {"area_sf": 100.0, "perimeter_lf": 40.0}},
            {"id": "s2", "sheet_id": "A-160.pdf", "condition_id": "c1",
             "measure_role": "deduct",
             "verts_norm": [[0.2, 0.2], [0.3, 0.2], [0.3, 0.3], [0.2, 0.3]],
             "computed": {"area_sf": 10.0}},
            {"id": "s3", "sheet_id": "A-160.pdf#2", "condition_id": "c1",
             "measure_role": "floor_area",
             "verts_norm": [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]],
             "computed": {"area_sf": 60.0}},
        ],
    }
    _write_ann(proj, ann)
    r = client.get("/api/projects/p4/canvas/export")
    assert r.status_code == 200
    legend = fitz.open(stream=r.content, filetype="pdf")[0].get_text()
    assert "BY SHEET" in legend
    assert "150 SF" in legend            # project total (100 − 10 + 60)
    assert "90 SF" in legend             # p.1 net (100 − 10)
    assert "60 SF" in legend             # p.2
    assert "A-160.pdf · p.1" in legend and "A-160.pdf · p.2" in legend


def test_dark_export_and_prepared_by(client, tmp_path):
    # ?dark=1 → negative print: dark legend chrome, inverted sheet bases,
    # branding present; prepared_by stamps the legend header
    r = client.get("/api/projects/p1/canvas/export?dark=1")
    assert r.status_code == 200
    assert "(dark)" in r.headers["content-disposition"]
    out = fitz.open(stream=r.content, filetype="pdf")
    assert out.page_count == 3
    assert "OpenTakeoff" in out[0].get_text()               # wordmark / brand row
    pix = out[0].get_pixmap()
    assert pix.pixel(5, 5) != (255, 255, 255)          # legend bg is dark
    sheet = out[1].get_pixmap()
    assert sheet.pixel(5, 5) != (255, 255, 255)        # blank source inverts to dark
    assert "100 SF" in out[1].get_text()               # chips still on the sheet

    import canvas_export
    ann = json.loads((tmp_path / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    pdf, _ = canvas_export.build_marked_set(
        {"id": "p1", "name": "Maple Test"}, tmp_path / "p1" / "source", ann,
        prepared_by="Sam Estimator")
    legend = fitz.open(stream=pdf, filetype="pdf")[0].get_text()
    assert "prepared by Sam Estimator" in legend


def test_rotated_sheet_geometry_lands_at_visual_position(client, tmp_path):
    # portrait mediabox rotated 90° → canvas (and PMs) see landscape; the filled
    # shape must cover the same visual spot the estimator drew it on.
    proj = _write_project(tmp_path, "p3", "Rotated", pages=1,
                          rotation=90, size=(700, 1000))
    ann = {
        "schema": "spline.takeoff_canvas.v1", "project_id": "p3",
        "sheets": [], "markups": [],
        "conditions": [{"id": "c1", "finish_tag": "lvt", "color": "#2563eb",
                        "fill": "#c96442", "hatch": "solid", "multiplier": 1}],
        "shapes": [{"id": "s1", "sheet_id": "A-160.pdf", "condition_id": "c1",
                    "measure_role": "floor_area",
                    "verts_norm": [[0.6, 0.6], [0.9, 0.6], [0.9, 0.9], [0.6, 0.9]],
                    "computed": {"area_sf": 50.0}}],
    }
    _write_ann(proj, ann)
    r = client.get("/api/projects/p3/canvas/export")
    assert r.status_code == 200
    out = fitz.open(stream=r.content, filetype="pdf")
    page = out[1]
    assert page.rotation == 90
    pix = page.get_pixmap()          # rendered in visual orientation
    assert (pix.width, pix.height) == (1000, 700)
    px = pix.pixel(int(0.75 * pix.width), int(0.75 * pix.height))
    assert px != (255, 255, 255)     # shape fill covers the drawn visual spot
    far = pix.pixel(int(0.2 * pix.width), int(0.2 * pix.height))
    assert far == (255, 255, 255)    # and not the wrong corner


def _solid_png_data_url(rgb=(220, 30, 30), w=40, h=20):
    import base64
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, w, h), False)
    pix.set_rect(pix.irect, rgb)
    return "data:image/png;base64," + base64.b64encode(pix.tobytes("png")).decode()


def test_export_image_markup_lands_at_visual_position_on_rotated_sheet(client, tmp_path):
    # An image markup (OT #346 port): a solid red PNG placed at the canvas's
    # visual center-right on a 90°-rotated sheet must burn at that visual spot,
    # with its caption above it — not at the un-rotated coordinates.
    proj = _write_project(tmp_path, "p4", "Image", pages=1, rotation=90, size=(700, 1000))
    ann = {
        "schema": "spline.takeoff_canvas.v1", "project_id": "p4",
        "sheets": [], "conditions": [], "shapes": [],
        "markups": [{
            "id": "m1", "sheet_id": "A-160.pdf", "type": "image", "text": "A-160-01",
            "at": [0.75, 0.5], "w": 0.2, "aspect": 0.5,
            "src": _solid_png_data_url(),
            "source": "capture", "src_sheet_id": "A-160.pdf#2", "src_label": "A-160",
            "src_rect": [[0.1, 0.1], [0.3, 0.2]], "source_label": True,
        }],
    }
    _write_ann(proj, ann)
    r = client.get("/api/projects/p4/canvas/export")
    assert r.status_code == 200
    out = fitz.open(stream=r.content, filetype="pdf")
    page = out[1]
    assert page.rotation == 90
    assert len(page.get_images()) == 1          # one embedded raster
    pix = page.get_pixmap()                     # visual orientation, 1000×700
    assert (pix.width, pix.height) == (1000, 700)
    inside = pix.pixel(int(0.75 * pix.width), int(0.5 * pix.height))
    assert inside[0] > 180 and inside[1] < 90   # red where the image was placed
    far = pix.pixel(int(0.2 * pix.width), int(0.8 * pix.height))
    assert far == (255, 255, 255)               # and nowhere else
    text = page.get_text()
    assert "Source: A-160" in text and "p.2" in text   # frozen caption, page from the sheet key


def test_export_image_markup_skips_bad_src_without_failing(client, tmp_path):
    # a non-data src (remote URL) or garbage payload is a clean skip — the rest
    # of the marked set still exports
    proj = _write_project(tmp_path, "p5", "BadImage", pages=1)
    ann = {
        "schema": "spline.takeoff_canvas.v1", "project_id": "p5",
        "sheets": [], "conditions": [], "shapes": [],
        "markups": [
            {"id": "m1", "sheet_id": "A-160.pdf", "type": "image", "at": [0.5, 0.5], "w": 0.2, "aspect": 1,
             "src": "https://example.invalid/x.png"},
            {"id": "m2", "sheet_id": "A-160.pdf", "type": "image", "at": [0.5, 0.5], "w": 0.2, "aspect": 1,
             "src": "data:image/png;base64,not-base64!!"},
            {"id": "m3", "sheet_id": "A-160.pdf", "type": "text", "at": [0.2, 0.2], "text": "still here"},
        ],
    }
    _write_ann(proj, ann)
    r = client.get("/api/projects/p5/canvas/export")
    assert r.status_code == 200
    out = fitz.open(stream=r.content, filetype="pdf")
    assert len(out[1].get_images()) == 0
    assert "still here" in out[1].get_text()


def test_export_cloud_scallops_and_callout_arrowhead(client, tmp_path):
    """A revision cloud exports as a scalloped bezier outline (not the old
    dashed rectangle) and a callout gets a filled arrowhead — the marked set
    grows over a markup-free baseline and the export doesn't crash."""
    proj = _write_project(tmp_path, "p5", "Clouded", pages=1)
    base = {
        "schema": "spline.takeoff_canvas.v1", "project_id": "p5",
        "sheets": [], "markups": [],
        "conditions": [{"id": "c1", "finish_tag": "lvt", "color": "#2563eb",
                        "fill": "none", "hatch": "solid", "multiplier": 1}],
        "shapes": [{"id": "s1", "sheet_id": "A-160.pdf", "condition_id": "c1",
                    "measure_role": "floor_area",
                    "verts_norm": [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]],
                    "computed": {"area_sf": 40.0}}],
    }
    _write_ann(proj, base)
    r0 = client.get("/api/projects/p5/canvas/export")
    assert r0.status_code == 200
    baseline = len(r0.content)

    marked = dict(base)
    marked["markups"] = [
        {"id": "m1", "sheet_id": "A-160.pdf", "type": "cloud",
         "rect": [[0.55, 0.55], [0.85, 0.8]], "text": "verify slab depression"},
        {"id": "m2", "sheet_id": "A-160.pdf", "type": "callout",
         "at": [0.7, 0.2], "target": [0.5, 0.4], "text": "see detail 5"},
    ]
    _write_ann(proj, marked)
    r1 = client.get("/api/projects/p5/canvas/export")
    assert r1.status_code == 200
    assert len(r1.content) > baseline   # scallops + arrowhead are real geometry
    out = fitz.open(stream=r1.content, filetype="pdf")
    sheet = out[1]
    assert "verify slab depression" in sheet.get_text()
    assert "see detail 5" in sheet.get_text()
    drawings = sheet.get_drawings()
    # cloud is curves now, not a rectangle polyline
    assert any(item[0] == "c" for d in drawings for item in d["items"])
    # arrowhead is a cobalt-FILLED triangle (the old open V only stroked;
    # label halos fill white, so an accent fill can only be the arrowhead)
    cobalt = (0x1F / 255, 0x3F / 255, 0xC7 / 255)
    assert any(d.get("fill")
               and all(abs(a - b) < 0.02 for a, b in zip(d["fill"], cobalt))
               for d in drawings)


def test_export_arrow_and_bubble_markups(client, tmp_path):
    """Stamp-placed arrow + bubble markups reach the marked set: the leader gets
    a filled arrowhead in its OWN ink (stamps mint color/line_style/weight) and
    the bubble a labeled circle — the export grows over a markup-free baseline."""
    proj = _write_project(tmp_path, "p6", "Stamped", pages=1)
    base = {
        "schema": "spline.takeoff_canvas.v1", "project_id": "p6",
        "sheets": [], "markups": [],
        "conditions": [{"id": "c1", "finish_tag": "lvt", "color": "#2563eb",
                        "fill": "none", "hatch": "solid", "multiplier": 1}],
        "shapes": [{"id": "s1", "sheet_id": "A-160.pdf", "condition_id": "c1",
                    "measure_role": "floor_area",
                    "verts_norm": [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]],
                    "computed": {"area_sf": 40.0}}],
    }
    _write_ann(proj, base)
    r0 = client.get("/api/projects/p6/canvas/export")
    assert r0.status_code == 200
    baseline = len(r0.content)

    marked = dict(base)
    marked["markups"] = [
        {"id": "m1", "sheet_id": "A-160.pdf", "type": "arrow",
         "from": [0.45, 0.6], "to": [0.6, 0.6], "text": "lay direction",
         "color": "#b03a26", "line_style": "dashed", "weight": 1.5},
        {"id": "m2", "sheet_id": "A-160.pdf", "type": "bubble",
         "at": [0.75, 0.75], "r": 0.02, "text": "PO", "color": "#0d9488"},
    ]
    _write_ann(proj, marked)
    r1 = client.get("/api/projects/p6/canvas/export")
    assert r1.status_code == 200
    assert len(r1.content) > baseline   # shaft + arrowhead + disc are real geometry
    out = fitz.open(stream=r1.content, filetype="pdf")
    sheet = out[1]
    text = sheet.get_text()
    assert "lay direction" in text      # arrow label
    assert "PO" in text                 # bubble label
    drawings = sheet.get_drawings()
    red = (0xB0 / 255, 0x3A / 255, 0x26 / 255)
    teal = (0x0D / 255, 0x94 / 255, 0x88 / 255)
    # arrowhead = a triangle FILLED in the arrow's own ink
    assert any(d.get("fill")
               and all(abs(a - b) < 0.02 for a, b in zip(d["fill"], red))
               for d in drawings), "filled arrowhead missing"
    # dashed shaft strokes in the same ink
    assert any(d.get("color")
               and all(abs(a - b) < 0.02 for a, b in zip(d["color"], red))
               and d.get("dashes") not in (None, "", "[] 0")
               for d in drawings), "dashed arrow shaft missing"
    # bubble = curve segments (fitz circles are beziers) stroked in ITS ink
    assert any(d.get("color")
               and all(abs(a - b) < 0.02 for a, b in zip(d["color"], teal))
               and any(item[0] == "c" for item in d["items"])
               for d in drawings), "bubble circle missing"


def test_export_arrow_bubble_on_rotated_sheet(client, tmp_path):
    """Arrow/bubble arms go through ctx.pt like every other markup — a rotated
    sheet still renders them at the drawn visual spot (regression guard for the
    isometry rule; a raw-coordinate draw would land in the wrong corner)."""
    proj = _write_project(tmp_path, "p7", "RotStamp", pages=1,
                          rotation=90, size=(700, 1000))
    ann = {
        "schema": "spline.takeoff_canvas.v1", "project_id": "p7",
        "sheets": [], "conditions": [], "shapes": [],
        "markups": [
            {"id": "m1", "sheet_id": "A-160.pdf", "type": "bubble",
             "at": [0.75, 0.75], "r": 0.03, "text": "", "color": "#b03a26"},
            {"id": "m2", "sheet_id": "A-160.pdf", "type": "arrow",
             "from": [0.2, 0.25], "to": [0.3, 0.25], "text": ""},
        ],
    }
    _write_ann(proj, ann)
    r = client.get("/api/projects/p7/canvas/export")
    assert r.status_code == 200
    out = fitz.open(stream=r.content, filetype="pdf")
    page = out[1]
    assert page.rotation == 90
    pix = page.get_pixmap()                     # rendered in visual orientation
    assert (pix.width, pix.height) == (1000, 700)

    def inked(nx, ny, reach=6):
        for dx in range(-reach, reach + 1, 2):
            for dy in range(-reach, reach + 1, 2):
                x = min(pix.width - 1, max(0, int(nx * pix.width) + dx))
                y = min(pix.height - 1, max(0, int(ny * pix.height) + dy))
                if pix.pixel(x, y) != (255, 255, 255):
                    return True
        return False

    assert inked(0.75 + 0.03, 0.75), "bubble ring not at its visual spot"
    assert inked(0.25, 0.25), "arrow shaft not at its visual spot"
    assert not inked(0.55, 0.55), "ink where nothing was drawn"


def test_metric_project_legend_and_chips_read_m2(client, tmp_path):
    """A metric project (annotations units:'metric') exports its legend and
    shape chips in m²/m — stored quantities stay feet/SF, format-time only."""
    proj = tmp_path / "p1"
    ann = json.loads((proj / "takeoff_canvas" / "annotations.json").read_text())
    ann["units"] = "metric"
    _write_ann(proj, ann)
    r = client.get("/api/projects/p1/canvas/export")
    assert r.status_code == 200
    out = fitz.open(stream=r.content, filetype="pdf")
    legend = out[0].get_text()
    assert "8.4 m²" in legend       # 90 SF net → 8.361… m², _num 1-decimal
    assert "9.1 m" in legend        # 30 LF → 9.144 m
    assert "1 EA" in legend         # counts don't convert
    assert " SF" not in legend and " LF" not in legend
    p1 = out[1].get_text()
    assert "9.3 m²" in p1           # 100 SF floor chip → 9.29 m²


def test_stitch_composite_page(client, tmp_path):
    """A stitch (OT #161/#200 port) burns in as ONE composite page: members
    placed at their aligned offsets, seam-clipped, shapes drawn once in the
    composite frame, stamped as a stitched composite — light and dark."""
    proj = tmp_path / "p1"
    ann = json.loads((proj / "takeoff_canvas" / "annotations.json").read_text())
    # A-160.pdf p1+p2 (1000x700pt each = 2000x1400px at RENDER_SCALE 2),
    # overlapped 200px at the match line → extent 3800x1400px = 1900x700pt
    sid = "stitch:test-uid"
    ann["stitches"] = [{"id": sid, "name": "A-160 + A-160 2", "members": [
        {"key": "A-160.pdf", "dx": 0, "dy": 0},
        {"key": "A-160.pdf#2", "dx": 1800, "dy": 0},
    ]}]
    # one room crossing the seam, committed on the composite
    ann["shapes"] = [{
        "id": "st1", "sheet_id": sid, "condition_id": "c1",
        "measure_role": "floor_area",
        "verts_norm": [[0.4, 0.2], [0.6, 0.2], [0.6, 0.5], [0.4, 0.5]],
        "computed": {"area_sf": 436.0, "perimeter_lf": 90.0},
    }]
    ann["markups"] = []   # keep the doc stitch-only: legend + one composite page
    _write_ann(proj, ann)
    for dark in (False, True):
        r = client.get(f"/api/projects/p1/canvas/export{'?dark=1' if dark else ''}")
        assert r.status_code == 200, r.text
        out = fitz.open(stream=r.content, filetype="pdf")
        assert out.page_count == 2                       # legend + ONE composite
        comp = out[1]
        assert abs(comp.rect.width - 1900) < 1 and abs(comp.rect.height - 700) < 1
        text = comp.get_text()
        assert "stitched composite (2 sheets)" in text   # the stamp
        assert "436 SF" in text                          # one chip, one quantity
        assert "stitched composite (2 sheets)" in out[0].get_text()  # legend line
        if dark:
            pix = comp.get_pixmap()
            assert pix.pixel(5, 5) != (255, 255, 255)    # true negative print


def test_stitch_member_missing_skips_whole_stitch(client, tmp_path):
    """A stitch whose member file is gone is SKIPPED (named in the header),
    never half-rendered."""
    proj = tmp_path / "p1"
    ann = json.loads((proj / "takeoff_canvas" / "annotations.json").read_text())
    sid = "stitch:gone"
    ann["stitches"] = [{"id": sid, "name": "L1 pair", "members": [
        {"key": "A-160.pdf", "dx": 0, "dy": 0},
        {"key": "MISSING.pdf", "dx": 1800, "dy": 0},
    ]}]
    ann["shapes"].append({
        "id": "st2", "sheet_id": sid, "condition_id": "c1",
        "measure_role": "floor_area",
        "verts_norm": [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2], [0.1, 0.2]],
        "computed": {"area_sf": 50.0},
    })
    _write_ann(proj, ann)
    r = client.get("/api/projects/p1/canvas/export")
    assert r.status_code == 200                          # plain sheets still render
    assert "L1 pair" in r.headers.get("X-Spline-Skipped-Sheets", "")


def test_single_sheet_export_filters_to_that_sheets_ink(client):
    """?sheet=<key> is the tab drag-out's payload: legend + that ONE sheet,
    that sheet's own ink only — the other sheet's quantities never ride."""
    r = client.get("/api/projects/p1/canvas/export", params={"sheet": "A-160.pdf"})
    assert r.status_code == 200
    assert "A-160.pdf marked.pdf" in r.headers["content-disposition"]
    out = fitz.open(stream=r.content, filetype="pdf")
    assert out.page_count == 2                  # legend + p.1 only
    legend = out[0].get_text()
    assert "90 SF" in legend                    # this sheet's net floor
    assert "30 LF" not in legend                # p.2's linear stays home
    assert "1 EA" not in legend
    assert "gc fixes curb" in out[1].get_text()

    r = client.get("/api/projects/p1/canvas/export", params={"sheet": "A-160.pdf#2"})
    assert r.status_code == 200
    assert "A-160.pdf p2 marked.pdf" in r.headers["content-disposition"]
    out = fitz.open(stream=r.content, filetype="pdf")
    assert out.page_count == 2
    legend = out[0].get_text()
    assert "30 LF" in legend and "1 EA" in legend
    assert "90 SF" not in legend


def test_single_sheet_export_refuses_an_uninked_sheet(client):
    r = client.get("/api/projects/p1/canvas/export", params={"sheet": "B-999.pdf"})
    assert r.status_code == 409
    assert "that sheet" in r.json()["detail"]


def test_marked_set_exports_a_sheet_past_the_stream_token_budget(tmp_path):
    """Live 2026-10-17: a dense CAD plumbing sheet's content stream is past pypdf's per-stream
    parsing budget, and finding the overlay clip parsed the WHOLE page: LimitReachedError, a 500.
    Scaled down: a real released sheet (SET04 A-103) under a budget its own content exceeds."""
    import shutil
    from pathlib import Path
    pypdf = pytest.importorskip("pypdf")
    if not hasattr(pypdf, "apply_configuration"):
        pytest.skip("this pypdf has no parsing-budget configuration")
    from pypdf.errors import LimitReachedError
    from pypdf.generic import ContentStream
    src = Path(__file__).parent / "fixtures" / "campaign" / "set04-a103.pdf"
    private_fixture(src)
    shutil.copy(src, tmp_path / "A-103.pdf")
    ann = {"conditions": [{"id": "c1", "finish_tag": "P-1", "color": "#e0457b", "multiplier": 1}],
           "shapes": [{"id": "s1", "sheet_id": "A-103.pdf", "condition_id": "c1", "measure_role": "count",
                       "verts_norm": [[0.5, 0.5]]}],
           "markups": [], "sheets": []}
    with pypdf.apply_configuration(stream_parsing_work_maximum_count=20_000):
        page = pypdf.PdfReader(src).pages[0]
        with pytest.raises(LimitReachedError):      # the sheet really is past this budget
            ContentStream(page.get_contents(), page.pdf).operations
        pdf, skipped = canvas_export.build_marked_set({"id": "p", "name": "Dense"}, tmp_path, ann)
    assert pdf and skipped == []
    out = fitz.open(stream=pdf, filetype="pdf")
    assert out.page_count == 2                            # legend + the marked sheet
    sheet = pypdf.PdfReader(__import__("io").BytesIO(pdf)).pages[1]
    with pypdf.apply_configuration(stream_parsing_work_maximum_count=10_000_000):
        ops = sheet.get_contents().operations
    box = [float(v) for v in sheet.cropbox]
    page_box = [box[0], box[1], box[2] - box[0], box[3] - box[1]]
    tail = ops[-400:]                                     # the overlay: drawn last
    assert any(op == b"c" for _, op in tail)              # the count marker's circle is drawn
    assert not any(op == b"re" and [float(v) for v in args] == page_box and tail[i + 1][1] == b"W"
                   for i, (args, op) in enumerate(tail[:-1]))   # pypdf's synthetic page-box clip is gone


def test_open_runs_are_not_closed_back_to_their_start(tmp_path):
    """A linear run (base, trim) is an open polyline: the marked set must not draw a line from its end back to its
    start. PyMuPDF closes a path by default, which put diagonal lines across every room (live 2026-10-18, Multi-Trade A1.1)."""
    proj = _write_project(tmp_path, "pr", "Open Runs", 1)
    record = json.loads((proj / "project.json").read_text())
    ann = {"conditions": [{"id": "c1", "name": "base", "color": "#b8860b"}],
           "shapes": [{"id": "s1", "sheet_id": "A-160.pdf#1", "condition_id": "c1", "measure_role": "linear",
                       "verts_norm": [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5]], "computed": {"perimeter_lf": 30}}],
           "markups": [{"id": "m1", "sheet_id": "A-160.pdf#1", "type": "pen", "color": "#ff0000", "width": 2,
                        "points": [[0.6, 0.2], [0.8, 0.2], [0.8, 0.6]]}]}
    pdf, skipped = canvas_export.build_marked_set(record, proj / "source", ann)
    assert pdf and not skipped
    page = fitz.open(stream=pdf, filetype="pdf")[1]
    run = [d for d in page.get_drawings() if d.get("width") and abs(d["width"] - 2.0) < 0.01
           and d.get("color") and abs(d["color"][0] - 0.722) < 0.02]
    assert run, "base run not drawn"
    lines = [it for d in run for it in d["items"] if it[0] == "l"]
    assert len(lines) == 2                                   # the two drawn legs, no closing third leg
    assert not any(d.get("closePath") for d in run)


def test_suggestions_are_left_out_of_the_marked_set_and_named_in_its_legend(tmp_path):
    """UI rewrite 2026-10-30 (audit #4): an AI suggestion nobody kept is not takeoff. The estimate and the proposal
    leave it out, so the marked set neither draws nor totals it; the legend says how many were left out."""
    proj = _write_project(tmp_path, "ps", "Suggestions", 1)
    record = json.loads((proj / "project.json").read_text())
    pencil = {"method": "mcp_agent_v1", "reviewed": False}
    ann = {"conditions": [{"id": "c1", "finish_tag": "CPT-1", "color": "#2563eb"},
                          {"id": "c2", "finish_tag": "CPTT-1", "color": "#c96442"}],
           "shapes": [{"id": "kept", "sheet_id": "A-160.pdf", "condition_id": "c1", "measure_role": "floor_area",
                       "verts_norm": [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]], "computed": {"area_sf": 120.0},
                       "origin": {"method": "mcp_agent_v1", "reviewed": True}},
                      {"id": "sug", "sheet_id": "A-160.pdf", "condition_id": "c2", "measure_role": "floor_area",
                       "verts_norm": [[0.5, 0.5], [0.9, 0.5], [0.9, 0.9], [0.5, 0.9]], "computed": {"area_sf": 1940.0},
                       "origin": pencil}]}
    pdf, skipped = canvas_export.build_marked_set(record, proj / "source", ann)
    assert pdf and not skipped
    legend = fitz.open(stream=pdf, filetype="pdf")[0].get_text()
    assert "120" in legend and "CPT-1" in legend
    assert "1,940" not in legend and "1940" not in legend           # never totalled
    assert "SUGGESTED, NOT IN BID" in legend
    assert "1 suggested shape on 1 sheet (CPTT-1)" in " ".join(legend.split())
    # nothing kept at all: there is no marked set to print yet
    only = {**ann, "shapes": [s for s in ann["shapes"] if s["id"] == "sug"]}
    assert canvas_export.build_marked_set(record, proj / "source", only) == (None, [])
    assert canvas_export.pending_note([], ann["conditions"]) == ""
    # include_pencil (the open-source MCP's marked set, headless, MCP audit 2026-12-02 ask 4): drawn, totalled, and
    # labelled not yet reviewed; with only suggestions there is still a set to print
    pdf, _ = canvas_export.build_marked_set(record, proj / "source", ann, include_pencil=True)
    legend = " ".join(fitz.open(stream=pdf, filetype="pdf")[0].get_text().split())
    assert "1,940" in legend and "NOT YET REVIEWED" in legend and "SUGGESTED, NOT IN BID" not in legend
    assert "1 shape in this set was traced by an agent" in legend
    assert canvas_export.build_marked_set(record, proj / "source", only, include_pencil=True)[0]


def test_legend_reads_a_volume_condition_in_cubic_yards():
    """Concrete trade check 2026-11-21: the marked set legend read a 12" footing ring as "400 SF"; its quantity is CY."""
    footing = {"id": "f", "measure_kind": "volume", "params": {"depth_ft": 1}, "multiplier": 1}
    shapes = [{"measure_role": "floor_area", "computed": {"area_sf": 400.0}}]
    assert canvas_export._cond_totals(footing, shapes) == "14.81 CY · 400 SF"
    assert canvas_export._cond_totals({**footing, "params": {}}, shapes) == "400 SF"   # no depth yet: the footprint
    assert canvas_export._cond_totals({"id": "a", "measure_kind": "area"}, shapes) == "400 SF"


def test_fast_overlay_merge_draws_the_same_pages_as_the_pypdf_merge(tmp_path, monkeypatch):
    """The marked set lays each sheet's drawn ink over the page without re-reading the page's own content (13.7 s -> 3.5 s on
    a 105-sheet, 6,000-shape set). Every page must come out the same as the pypdf merge: same sizes, same pixels at 150 dpi,
    same text, same annotations."""
    import numpy as np
    import pdfdoc
    import pypdfium2 as pdfium
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    proj = _write_project(tmp_path, "pf", "Fast", pages=3, rotation=90, size=(700, 1000))
    shapes = [{"id": f"s{n}", "sheet_id": f"A-160.pdf#{n + 1}", "condition_id": "c1", "measure_role": "floor_area",
               "kind": "area", "verts_norm": [[.1, .1], [.6, .1], [.6, .5], [.1, .5]]} for n in range(3)]
    ann = {"schema": "spline.takeoff_canvas.v1", "project_id": "pf", "markups": [],
           "sheets": [{"sheet_id": f"A-160.pdf#{n + 1}", "units_per_px": 0.1} for n in range(3)],
           "conditions": [{"id": "c1", "finish_tag": "lvt", "color": "#2563eb", "fill": "#c96442", "hatch": "solid", "multiplier": 1}],
           "shapes": shapes}
    record = json.loads((proj / "project.json").read_text())
    calls = {"fast": 0}
    real = pdfdoc._fast_merge

    def counted(page, overlay):
        done = real(page, overlay)
        calls["fast"] += bool(done)
        return done
    monkeypatch.setattr(pdfdoc, "_fast_merge", counted)
    fast, _ = canvas_export.build_marked_set(record, proj / "source", ann, prepared_by="Sam")
    assert calls["fast"] >= 3, "the fast path was not used"
    monkeypatch.setattr(pdfdoc, "_fast_merge", lambda page, overlay: False)
    slow, _ = canvas_export.build_marked_set(record, proj / "source", ann, prepared_by="Sam")
    a, b = pdfium.PdfDocument(fast), pdfium.PdfDocument(slow)
    assert len(a) == len(b) == 4
    for n in range(len(a)):
        assert a[n].get_size() == b[n].get_size()
        ia = np.asarray(a[n].render(scale=150 / 72).to_pil().convert("RGB"), dtype=np.int16)
        ib = np.asarray(b[n].render(scale=150 / 72).to_pil().convert("RGB"), dtype=np.int16)
        assert ia.shape == ib.shape and int(np.abs(ia - ib).max()) == 0, f"page {n + 1} differs"
        assert a[n].get_textpage().get_text_range() == b[n].get_textpage().get_text_range()


def test_export_an_imported_svg_stamp(client, tmp_path):
    """A vector symbol placed from an imported .svg (the open-source svgImport's {type:"svg", path, vb, at, w, fill})
    reaches the marked set as its own lines and curves, filled in its own colour, centred where the canvas draws it."""
    import canvas_export
    proj = _write_project(tmp_path, "p9", "SvgStamp", pages=1)
    ann = {"schema": "spline.takeoff_canvas.v1", "project_id": "p9", "sheets": [], "conditions": [], "shapes": [],
           "markups": [{"id": "m1", "sheet_id": "A-160.pdf", "type": "svg", "color": "#b03a26", "fill": "#0d9488",
                        "path": "M0 0L10 0L10 10Z M2 2Q5 0 8 2C9 4 9 6 8 8", "vb": [10, 10], "at": [0.5, 0.5], "w": 0.1}]}
    _write_ann(proj, ann)
    r = client.get("/api/projects/p9/canvas/export")
    assert r.status_code == 200
    drawings = fitz.open(stream=r.content, filetype="pdf")[1].get_drawings()
    red = (0xB0 / 255, 0x3A / 255, 0x26 / 255)
    teal = (0x0D / 255, 0x94 / 255, 0x88 / 255)
    mine = [d for d in drawings if d.get("color") and all(abs(a - b) < 0.02 for a, b in zip(d["color"], red))]
    assert any(d.get("fill") and all(abs(a - b) < 0.02 for a, b in zip(d["fill"], teal)) for d in mine), "the symbol's fill"
    assert any(item[0] == "c" for d in mine for item in d["items"]), "the curves (Q raised to C, C as drawn)"
    assert sum(1 for d in mine for item in d["items"] if item[0] == "l") >= 3, "the triangle's three sides"
    # the parser reads exactly what svgToStamp writes, and a broken record ends quietly
    subs = canvas_export.svg_path_segments("M0 0L10 0L10 10Z M2 2Q5 0 8 2")
    assert [[s[0] for s in sub] for sub in subs] == [["L", "L", "L"], ["C"]]
    assert canvas_export.svg_path_segments("M0 0L10") == [] and canvas_export.svg_path_segments("") == []


# ── count rings in paper space (OpenTakeoff #660) ──────────────────────────
def _count_circles(page):
    """(radius, stroke width, filled?) of every circle-like drawing on a page: four Bézier curves around one centre."""
    out = []
    for d in page.get_drawings():
        curves = [it for it in d["items"] if it[0] == "c"]
        if len(curves) == 4:
            r = d["rect"]
            out.append((round((r.x1 - r.x0) / 2, 2), round(d.get("width") or 0, 2), d.get("fill") is not None))
    return out


def test_count_diameter_rule_matches_the_canvas():
    f = canvas_export.count_diameter_pt
    assert f({"count_diameter_pt": 36}) == 36.0
    assert f({"count_diameter_pt": 1}) == 1.0 and f({"count_diameter_pt": 288}) == 288.0
    for bad in (None, 0, -4, 0.5, 289, float("nan"), float("inf"), "36", True):
        assert f({"count_diameter_pt": bad}) is None, bad
    assert f({}) is None and f(None) is None


@pytest.mark.parametrize("dark", [False, True])
def test_count_ring_is_printed_at_its_paper_size(tmp_path, monkeypatch, dark):
    """A ring condition prints hollow rings of exactly its diameter in points (white underlay + condition colour); a
    condition without one keeps the standard filled 5 pt pin; the quantity is unchanged."""
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    proj = _write_project(tmp_path, "pr", "Ring QA", pages=1)
    conds = [{"id": "ta", "finish_tag": "TA", "color": "#16a34a", "measure_kind": "count", "count_diameter_pt": 36},
             {"id": "sa", "finish_tag": "sa", "color": "#2563eb", "measure_kind": "count"}]
    shapes = [{"id": f"t{i}", "sheet_id": "A-160.pdf", "condition_id": "ta", "measure_role": "count",
               "verts_norm": [[0.2 + 0.1 * i, 0.3]], "computed": {"count": 1}} for i in range(3)]
    shapes.append({"id": "s0", "sheet_id": "A-160.pdf", "condition_id": "sa", "measure_role": "count",
                   "verts_norm": [[0.5, 0.7]], "computed": {"count": 1}})
    _write_ann(proj, {"schema": "spline.takeoff_canvas.v1", "project_id": "pr",
                      "sheets": [{"sheet_id": "A-160.pdf", "units_per_px": 0.05}],
                      "conditions": conds, "shapes": shapes, "markups": []})
    r = TestClient(main.app).get("/api/projects/pr/canvas/export" + ("?dark=1" if dark else ""))
    assert r.status_code == 200
    out = fitz.open(stream=r.content, filetype="pdf")
    circles = _count_circles(out[1])
    rings = [c for c in circles if c[0] == 18.0]
    assert len(rings) == 6                              # 3 counts × (underlay + coloured ring)
    assert all(not filled for _, _, filled in rings)    # hollow: the printed symbol shows through
    assert sorted({w for _, w, _ in rings}) == [1.2, 2.5]
    assert any(c[0] == 5.0 and c[2] for c in circles)   # the unset condition keeps its pin
    legend = out[0].get_text()
    assert "3 EA" in legend and "1 EA" in legend


def test_count_ring_ignores_a_bad_stored_size(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    proj = _write_project(tmp_path, "pb", "Ring QA", pages=1)
    _write_ann(proj, {"schema": "spline.takeoff_canvas.v1", "project_id": "pb",
                      "sheets": [{"sheet_id": "A-160.pdf", "units_per_px": 0.05}],
                      "conditions": [{"id": "c", "finish_tag": "X", "color": "#16a34a", "count_diameter_pt": -3}],
                      "shapes": [{"id": "s", "sheet_id": "A-160.pdf", "condition_id": "c", "measure_role": "count",
                                  "verts_norm": [[0.5, 0.5]], "computed": {"count": 1}}], "markups": []})
    r = TestClient(main.app).get("/api/projects/pb/canvas/export")
    assert r.status_code == 200
    circles = _count_circles(fitz.open(stream=r.content, filetype="pdf")[1])
    assert any(c[0] == 5.0 and c[2] for c in circles) and not any(c[0] == 1.5 for c in circles)


def test_stitch_seam_clips_honor_the_verified_seam():
    """#642: the Marked Set clips each member at the seam the canvas draws — the stitch's verified seam (where the
    linework meets), kept inside the page overlap; absent, null or non-finite → the overlap midline as before."""
    from canvas_export import _stitch_seam_clips
    boxes = [(0, 0, 2000, 1400), (1800, 0, 3800, 1400)]           # 200 px overlap, midline 1900
    assert _stitch_seam_clips(boxes)[0][2] == 1900
    clips = _stitch_seam_clips(boxes, [1850.0])
    assert clips[0][2] == 1850 and clips[1][0] == 1850
    assert _stitch_seam_clips(boxes, [100.0])[0][2] == 1800        # clamped into the overlap
    assert _stitch_seam_clips(boxes, [9999.0])[1][0] == 2000
    for bad in ([None], [float("nan")], [float("inf")], []):
        assert _stitch_seam_clips(boxes, bad)[0][2] == 1900
    vertical = [(0, 0, 1000, 800), (0, 700, 1000, 1500)]
    assert _stitch_seam_clips(vertical, [760.0])[0][3] == 760 and _stitch_seam_clips(vertical, [760.0])[1][1] == 760


def test_stitch_index_keeps_only_valid_seams():
    from canvas_export import _stitch_index
    members = [{"key": "a.pdf", "dx": 0, "dy": 0}, {"key": "b.pdf", "dx": 90, "dy": 0}]
    ok = _stitch_index({"stitches": [{"id": "stitch:a", "members": members, "seams": [95]}]})
    assert ok["stitch:a"]["seams"] == [95.0]
    for bad in ([], [1, 2], ["95"], [float("nan")], [True], "95", 95, None):
        out = _stitch_index({"stitches": [{"id": "stitch:a", "members": members, "seams": bad}]})
        assert "stitch:a" in out and "seams" not in out["stitch:a"], bad


def test_stitch_composite_page_with_a_verified_seam(client, tmp_path):
    """The composite still renders whole with a seam off the midline, and a corrupt seam never takes it down."""
    proj = tmp_path / "p1"
    ann = json.loads((proj / "takeoff_canvas" / "annotations.json").read_text())
    sid = "stitch:seamed"
    for seams in ([1850.0], ["bad"], [None]):
        ann["stitches"] = [{"id": sid, "name": "A-160 pair", "seams": seams, "members": [
            {"key": "A-160.pdf", "dx": 0, "dy": 0},
            {"key": "A-160.pdf#2", "dx": 1800, "dy": 0},
        ]}]
        ann["shapes"] = [{"id": "st1", "sheet_id": sid, "condition_id": "c1", "measure_role": "floor_area",
                          "verts_norm": [[0.4, 0.2], [0.6, 0.2], [0.6, 0.5], [0.4, 0.5]],
                          "computed": {"area_sf": 436.0, "perimeter_lf": 90.0}}]
        ann["markups"] = []
        _write_ann(proj, ann)
        r = client.get("/api/projects/p1/canvas/export")
        assert r.status_code == 200, r.text
        out = fitz.open(stream=r.content, filetype="pdf")
        assert out.page_count == 2 and abs(out[1].rect.width - 1900) < 1
        assert "436 SF" in out[1].get_text()


def test_legend_names_runs_by_what_they_are_not_a_fill_pattern(client, tmp_path):
    """Review 2026-12-03: the marked PDF's legend called framing walls and wall base "Square / tile" (their unused grid
    hatch). A run has no fill: it reads its kind (base, or its trade); a floor keeps its pattern."""
    proj = _write_project(tmp_path, "p9", "Legend", pages=1)
    _write_ann(proj, {
        "schema": "spline.takeoff_canvas.v1", "project_id": "p9", "sheets": [], "markups": [],
        "conditions": [
            {"id": "c1", "finish_tag": "LVT-1", "color": "#2563eb", "hatch": "grid", "flooring_type": "lvt"},
            {"id": "c2", "finish_tag": "WB-1", "color": "#111111", "hatch": "grid", "flooring_type": "base"},
            {"id": "c3", "finish_tag": "W1", "color": "#aa0000", "hatch": "grid", "trade": "framing"}],
        "shapes": [
            {"id": "s1", "sheet_id": "A-160.pdf", "condition_id": "c1", "measure_role": "floor_area",
             "verts_norm": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.4], [0.1, 0.4]], "computed": {"area_sf": 100.0}},
            {"id": "s2", "sheet_id": "A-160.pdf", "condition_id": "c2", "measure_role": "linear",
             "verts_norm": [[0.1, 0.1], [0.4, 0.1]], "computed": {"perimeter_lf": 30.0}},
            {"id": "s3", "sheet_id": "A-160.pdf", "condition_id": "c3", "measure_role": "linear",
             "verts_norm": [[0.5, 0.1], [0.8, 0.1]], "computed": {"perimeter_lf": 30.0}}],
    })
    r = client.get("/api/projects/p9/canvas/export")
    assert r.status_code == 200, r.text
    legend = fitz.open(stream=r.content, filetype="pdf")[0].get_text()
    assert legend.count("Square / tile") == 1                  # the floor only
    assert "base · 1 shape" in legend and "Framing · 1 shape" in legend
