"""Sheet imagery endpoint — the MCP agent's eyes (sheet_image.py).

Contract pinned here:
- any page of an uploaded source renders, calibrated as a canvas sheet or not;
  key format "file.pdf#page", page 1 = bare file name;
- crop fractions are VISUAL space (rotation-aware, origin top-left, y down) —
  a rotated page reports swapped page_pt and crops in displayed coordinates;
- px is a long-side budget, clamped to [MIN_PX, MAX_PX];
- overlay=true burns existing shapes in (pending proposals dashed blue);
- missing file / page out of range are 404s, never 500s.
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
PAGE_W, PAGE_H = 200, 100  # unrotated points; red square at unrotated (0,0,20,20)


def _make_pdf(path):
    doc = fitz.open()
    for rotate in (0, 90):
        page = doc.new_page(width=PAGE_W, height=PAGE_H)
        sh = page.new_shape()
        sh.draw_rect(fitz.Rect(0, 0, 20, 20))
        sh.finish(fill=(1, 0, 0), color=None)
        sh.commit()
        if rotate:
            page.set_rotation(rotate)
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
    return client.get(f"/api/projects/p1/canvas/sheet-image?{q}", headers=HDR)


def _has_pixel(png_bytes, pred):
    pix = fitz.Pixmap(png_bytes)
    s, n = pix.samples, pix.n
    return any(pred(s[i], s[i + 1], s[i + 2]) for i in range(0, len(s), n))


def test_full_page_png_and_meta(ws):
    client, _ = ws
    r = _get(client, sheet="plan.pdf", px=400)
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.content[:4] == b"\x89PNG"
    assert r.headers["X-Sheet-Page"] == "1/2"
    assert r.headers["X-Sheet-Img-Px"] == "400,200"          # 200x100 aspect
    assert r.headers["X-Sheet-Page-Pt"] == "200.0,100.0"
    assert r.headers["X-Sheet-Rotation"] == "0"


def test_bare_name_is_page_one(ws):
    client, _ = ws
    assert _get(client, sheet="plan.pdf").headers["X-Sheet-Page"] == "1/2"
    assert _get(client, **{"sheet": "plan.pdf#2"}).headers["X-Sheet-Page"] == "2/2"


def test_crop_zooms_the_right_region(ws):
    client, _ = ws
    # the red square lives at visual top-left of page 1
    r = _get(client, sheet="plan.pdf", x0=0, y0=0, x1=0.1, y1=0.2, px=200)
    assert r.status_code == 200
    assert _has_pixel(r.content, lambda R, G, B: R > 200 and G < 60 and B < 60)
    # ...and nowhere near the bottom-right
    r2 = _get(client, sheet="plan.pdf", x0=0.5, y0=0.5, x1=1, y1=1, px=200)
    assert not _has_pixel(r2.content, lambda R, G, B: R > 200 and G < 60 and B < 60)


def test_rotated_page_is_visual_space(ws):
    client, _ = ws
    r = _get(client, **{"sheet": "plan.pdf#2", "px": 400})
    assert r.headers["X-Sheet-Rotation"] == "90"
    assert r.headers["X-Sheet-Page-Pt"] == "100.0,200.0"     # swapped = visual
    assert r.headers["X-Sheet-Img-Px"] == "200,400"
    # unrotated top-left square displays at visual TOP-RIGHT under /Rotate 90
    tr = _get(client, **{"sheet": "plan.pdf#2", "x0": 0.8, "y0": 0, "x1": 1, "y1": 0.1, "px": 200})
    assert _has_pixel(tr.content, lambda R, G, B: R > 200 and G < 60 and B < 60)
    tl = _get(client, **{"sheet": "plan.pdf#2", "x0": 0, "y0": 0, "x1": 0.2, "y1": 0.1, "px": 200})
    assert not _has_pixel(tl.content, lambda R, G, B: R > 200 and G < 60 and B < 60)


def test_px_clamped_and_bad_crop_falls_back(ws):
    client, _ = ws
    r = _get(client, sheet="plan.pdf", px=99999)
    assert int(r.headers["X-Sheet-Img-Px"].split(",")[0]) == 2000
    r2 = _get(client, sheet="plan.pdf", x0=0.5, y0=0.5, x1=0.5, y1=0.5, px=400)
    assert r2.headers["X-Sheet-Crop"].startswith("0.000000,0.000000,1.000000")  # degenerate → full page


def test_missing_file_and_page_are_404(ws):
    client, _ = ws
    assert _get(client, sheet="nope.pdf").status_code == 404
    assert _get(client, **{"sheet": "plan.pdf#9"}).status_code == 404
    assert client.get("/api/projects/ghost/canvas/sheet-image?sheet=plan.pdf",
                      headers=HDR).status_code == 404


def test_overlay_draws_pending_proposal_dashed_blue(ws):
    client, tmp = ws
    ann_dir = tmp / "p1" / "takeoff_canvas"
    ann_dir.mkdir()
    ann_dir.joinpath("annotations.json").write_text(json.dumps({
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1",
        "sheets": [], "conditions": [],
        "shapes": [{"id": "shp-x", "sheet_id": "plan.pdf", "condition_id": "cnd-x",
                    "measure_role": "floor_area",
                    "verts_norm": [[0.3, 0.3], [0.7, 0.3], [0.7, 0.7], [0.3, 0.7]],
                    "origin": {"method": "mcp_agent_v1", "actor": "agent:mcp",
                               "reviewed": False}}],
    }))
    blue = lambda R, G, B: B > 150 and R < 120
    plain = _get(client, sheet="plan.pdf", px=400)
    burned = _get(client, sheet="plan.pdf", px=400, overlay="true")
    assert burned.headers["X-Sheet-Overlay"] == "1"
    assert not _has_pixel(plain.content, blue)
    assert _has_pixel(burned.content, blue)


def test_overlay_draws_single_vertex_count_marks(ws):
    # A count is ONE vertex, and the old guard (len(verts) < 2 → skip) silently
    # dropped it — a swept census was invisible in the very render an agent
    # audits against the sheet. The marker is the marked set's circle + dot.
    client, tmp = ws
    ann_dir = tmp / "p1" / "takeoff_canvas"
    ann_dir.mkdir()
    ann_dir.joinpath("annotations.json").write_text(json.dumps({
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1",
        "sheets": [], "conditions": [],
        "shapes": [
            {"id": "shp-c1", "sheet_id": "plan.pdf", "condition_id": "cnd-x",
             "measure_role": "count", "verts_norm": [[0.6, 0.6]],
             "computed": {"count": 1},
             "origin": {"method": "symbol_sweep", "score": 1}},
            {"id": "shp-c2", "sheet_id": "plan.pdf", "condition_id": "cnd-x",
             "measure_role": "count", "verts_norm": [[0.8, 0.6]],
             "computed": {"count": 1},
             "origin": {"method": "mcp_agent_v1", "reviewed": False}},
        ],
    }))
    red = lambda R, G, B: R > 150 and G < 90 and B < 90
    blue = lambda R, G, B: B > 150 and R < 120
    # bottom-right crop: the fixture's red square lives at top-left, so any
    # red/blue here is the overlay's own ink
    region = {"sheet": "plan.pdf", "x0": 0.5, "y0": 0.5, "x1": 1, "y1": 1, "px": 400}
    plain = _get(client, **region)
    assert not _has_pixel(plain.content, red) and not _has_pixel(plain.content, blue)
    burned = _get(client, **region, overlay="true")
    assert _has_pixel(burned.content, red), "an accepted count mark renders in ink"
    assert _has_pixel(burned.content, blue), "a pending count mark renders in pencil"


def test_parse_grid_math():
    import sheet_image as si
    assert si.parse_grid("", None, "x") is None
    assert si.parse_grid("1/4", None, "x") == 18.0          # 1/4" = 1'-0" → 18 pt/ft
    assert si.parse_grid("1/8", None, "x") == 9.0
    assert si.parse_grid("0.25", None, "x") == 18.0
    ann = {"sheets": [{"sheet_id": "plan.pdf", "units_per_px": 1 / 36}]}
    assert si.parse_grid("auto", ann, "plan.pdf") == 18.0   # 2 px/pt canvas render
    with pytest.raises(ValueError):
        si.parse_grid("auto", ann, "other.pdf")             # uncalibrated sheet
    with pytest.raises(ValueError):
        si.parse_grid("banana", None, "x")
    with pytest.raises(ValueError):
        si.parse_grid("99", None, "x")                      # out of range


@pytest.mark.parametrize("stored", [1e6, -0.02, float("nan"), float("inf"), "fictional"])
def test_parse_grid_auto_refuses_an_unusable_stored_scale(stored):
    # a huge stored ft/px made points-per-foot ~0 and the grid loop drew lines without end
    import sheet_image as si
    with pytest.raises(ValueError, match="out of range"):
        si.parse_grid("auto", {"sheets": [{"sheet_id": "plan.pdf", "units_per_px": stored}]}, "plan.pdf")


def test_grid_draws_and_headers(ws):
    client, _ = ws
    blue = lambda R, G, B: B > 180 and R < 120 and G < 150
    plain = _get(client, sheet="plan.pdf", px=400)
    gridded = _get(client, sheet="plan.pdf", px=400, grid="1/4")
    assert gridded.status_code == 200
    assert gridded.headers["X-Sheet-Grid-Ppf"] == "18"
    assert plain.headers["X-Sheet-Grid-Ppf"] == "0"
    assert not _has_pixel(plain.content, blue)
    assert _has_pixel(gridded.content, blue)


def test_grid_auto_and_errors(ws):
    client, tmp = ws
    assert _get(client, sheet="plan.pdf", grid="auto").status_code == 400    # not calibrated
    assert _get(client, sheet="plan.pdf", grid="junk").status_code == 400
    ann_dir = tmp / "p1" / "takeoff_canvas"
    ann_dir.mkdir(exist_ok=True)
    ann_dir.joinpath("annotations.json").write_text(json.dumps({
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1",
        "sheets": [{"sheet_id": "plan.pdf", "units_per_px": 1 / 36}],
        "conditions": [], "shapes": [],
    }))
    r = _get(client, sheet="plan.pdf", grid="auto", px=400)
    assert r.status_code == 200
    assert r.headers["X-Sheet-Grid-Ppf"] == "18"


def _make_text_pdf(path):
    doc = fitz.open()
    for rotate in (0, 90):
        page = doc.new_page(width=PAGE_W, height=PAGE_H)
        page.insert_text(fitz.Point(50, 50), "RECEPTION", fontsize=8)
        page.insert_text(fitz.Point(52, 60), "116", fontsize=8)
        if rotate:
            page.set_rotation(rotate)
    doc.save(path)
    doc.close()


def test_sheet_text_search(ws):
    client, tmp = ws
    _make_text_pdf(tmp / "p1" / "source" / "labeled.pdf")
    r = client.get("/api/projects/p1/canvas/sheet-text",
                   params={"sheet": "labeled.pdf", "q": "116"}, headers=HDR)
    assert r.status_code == 200
    d = r.json()
    assert d["count"] == 1
    cx, cy = d["hits"][0]["center_norm"]
    assert abs(cx - 55 / PAGE_W) < 0.02 and abs(cy - 57 / PAGE_H) < 0.05
    # case-insensitive label search
    d2 = client.get("/api/projects/p1/canvas/sheet-text",
                    params={"sheet": "labeled.pdf", "q": "reception"}, headers=HDR).json()
    assert d2["count"] == 1
    # no match ≠ error
    assert client.get("/api/projects/p1/canvas/sheet-text",
                      params={"sheet": "labeled.pdf", "q": "ZZZ"}, headers=HDR).json()["count"] == 0
    # empty q → 400; missing sheet → 404
    assert client.get("/api/projects/p1/canvas/sheet-text",
                      params={"sheet": "labeled.pdf", "q": " "}, headers=HDR).status_code == 400
    assert client.get("/api/projects/p1/canvas/sheet-text",
                      params={"sheet": "nope.pdf", "q": "x"}, headers=HDR).status_code == 404


def test_sheet_text_search_rotated_is_visual(ws):
    client, tmp = ws
    _make_text_pdf(tmp / "p1" / "source" / "labeled.pdf")
    d = client.get("/api/projects/p1/canvas/sheet-text",
                   params={"sheet": "labeled.pdf#2", "q": "116"}, headers=HDR).json()
    assert d["count"] == 1
    cx, cy = d["hits"][0]["center_norm"]
    # unrotated (55,57) on a 200x100 page under /Rotate 90 displays at visual
    # (100-57, 55) on a 100x200 visual page
    assert abs(cx - (PAGE_H - 57) / PAGE_H) < 0.05 and abs(cy - 55 / PAGE_W) < 0.05


@pytest.mark.parametrize('role', ['linear','surface_area'])
def test_open_run_overlay_does_not_invent_closing_segment(ws, role):
    import pdf_fixtures as fitz
    import sheet_image
    doc=fitz.open()
    page=doc.new_page(width=200,height=200)
    sheet_image._draw_overlay(page,{'shapes':[{'sheet_id':'open.pdf','measure_role':role,
        'verts_norm':[[.1,.8],[.1,.1],[.8,.1]],'origin':{'reviewed':False}}]},'open.pdf',200)
    drawing=page.get_drawings()[0]
    assert not drawing['closePath']
    assert len(drawing['items']) == 2
    assert drawing['items'][0][1] == fitz.Point(20,160)
    assert drawing['items'][-1][2] == fitz.Point(160,20)
    doc.close()


def test_area_overlay_preserves_separate_cutout_boundary(ws):
    import pdf_fixtures as fitz
    import sheet_image
    doc=fitz.open()
    page=doc.new_page(width=200,height=200)
    sheet_image._draw_overlay(page,{'shapes':[{'sheet_id':'cutout.pdf','measure_role':'floor_area',
        'verts_norm':[[.1,.1],[.9,.1],[.9,.9],[.1,.9]],
        'verts_norm_holes':[[[.4,.4],[.6,.4],[.6,.6],[.4,.6]]]}]},'cutout.pdf',200)
    drawings=page.get_drawings()
    assert len(drawings) == 2
    assert tuple(drawings[0]['rect']) == pytest.approx((20,20,180,180))
    assert tuple(drawings[1]['rect']) == pytest.approx((80,80,120,120))
    for drawing in drawings:
        items=drawing['items']
        # The PDF reader canonicalizes closing edges as a rectangle or quad.
        assert (len(items)==1 and items[0][0] in ('re','qu')) or (
            len(items)==4 and items[0][1]==items[-1][2])
    doc.close()


def test_an_overlay_draws_on_a_one_page_copy_and_keeps_the_sets_page_meta(ws):
    """Bench 2026-11-07: an overlay used to clone and rewrite every page of the set (2.8 s per check on 56 pages); it
    now draws on a cached one-page copy, with the same pixels and the source's page numbers, rotation and count."""
    import sheet_image
    client, tmp = ws
    sheet_image._ONE_PAGE.clear()
    src = tmp / "p1" / "source"
    ann = {"shapes": [{"id": "s1", "sheet_id": "plan.pdf#2", "condition_id": "c", "measure_role": "floor_area",
                       "verts_norm": [[0.3, 0.3], [0.7, 0.3], [0.7, 0.7], [0.3, 0.7]]}], "conditions": []}
    png, meta = sheet_image.render_sheet_image(src, "plan.pdf#2", px=400, ann=ann)
    plain_png, plain = sheet_image.render_sheet_image(src, "plan.pdf#2", px=400)
    assert meta["pages"] == plain["pages"] == 2 and meta["page"] == 2
    assert meta["rotation"] == plain["rotation"] == 90 and meta["page_pt"] == plain["page_pt"]
    assert meta["img_px"] == plain["img_px"] and png != plain_png
    assert len(sheet_image._ONE_PAGE) == 1
    empty_png, _ = sheet_image.render_sheet_image(src, "plan.pdf#2", px=400, ann={"shapes": [], "conditions": []})
    assert empty_png == plain_png            # the copy renders the page exactly as the set does
    with pytest.raises(IndexError):
        sheet_image.render_sheet_image(src, "plan.pdf#9", px=400, ann=ann)


def test_a_plan_that_cannot_be_read_is_a_clear_422_never_a_500(ws):
    """A truncated or damaged PDF in the project (an old import, an upload from before the check) answered 500 "internal error"."""
    client, root = ws
    (root / "p1" / "source" / "cut.pdf").write_bytes((root / "p1" / "source" / "plan.pdf").read_bytes()[:200])
    r = _get(client, sheet="cut.pdf")
    assert r.status_code == 422, r.text
    assert "can't be read" in r.json()["detail"]
