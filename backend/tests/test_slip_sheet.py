"""Revision overlay + slip-sheet routes (revision_api.py) on real vector PDFs built in-test.

Contract pinned here:
- sheet-compare finds the moved wall as a changed region, in the BASE sheet's frame, aligned by drawing frame when
  the re-issue is plotted offset, and names the takeoff shapes each region hits; a scan falls back to raster;
- slip-sheet plan pairs pages by the addendum record's link, then by the Plan Indexer's title-block numbers, and
  NEVER reads a page itself: a file the indexer has not read comes back unpaired, to pair by hand;
- slip-sheet apply moves untouched kept shapes onto the new sheet (same id, geometry through the alignment) and turns
  every shape that crosses changed linework into a pencil suggestion naming the original — the original stays on
  the old sheet, unchanged and counting, until the estimator keeps the suggestion;
- the scale rides along unconfirmed; a second apply carries nothing twice; an agent cannot apply;
- compare_sheets is an Assistant read tool on the same route.
"""
import json

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import agent_tools
import config
import main
import plan_index
import store

TOKEN = "test-agent-token"
W, H = 2592.0, 1728.0          # 36 × 24 in


def _plan(east_wall_x=1800.0, shift=(0.0, 0.0), sheet_no="A101", scan=False, title="LEVEL 1 FLOOR PLAN"):
    """A floor plan: sheet frame, two rooms side by side, a title block. ``east_wall_x`` moves room 2's east wall."""
    doc = fitz.open()
    pg = doc.new_page(width=W, height=H)
    if scan:
        import io
        from PIL import Image, ImageDraw
        img = Image.new("L", (648, 432), 255)
        d = ImageDraw.Draw(img)
        d.rectangle((75, 75, 225, 225), outline=0, width=3)              # room 1
        d.rectangle((300, 75, int(east_wall_x / 4), 225), outline=0, width=3)   # room 2, east wall moves
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        pg.insert_image((0, 0, W, H), stream=buf.getvalue())
        return doc.tobytes()
    sx, sy = shift
    L = lambda a, b: pg.draw_line((a[0] + sx, a[1] + sy), (b[0] + sx, b[1] + sy), width=0.8)
    for a, b in (((60, 60), (W - 60, 60)), ((W - 60, 60), (W - 60, H - 60)), ((W - 60, H - 60), (60, H - 60)),
                 ((60, H - 60), (60, 60))):
        L(a, b)
    for x0, x1 in ((300, 900), (1200, east_wall_x)):
        for a, b in (((x0, 300), (x1, 300)), ((x1, 300), (x1, 900)), ((x1, 900), (x0, 900)), ((x0, 900), (x0, 300))):
            L(a, b)
    pg.insert_text((W - 300 + sx, H - 230 + sy), title, fontsize=15)
    pg.insert_text((W - 200 + sx, H - 90 + sy), sheet_no, fontsize=32)
    return doc.tobytes()


def _n(x, y):
    return [round(x / W, 6), round(y / H, 6)]


ROOM1 = [_n(300, 300), _n(900, 300), _n(900, 900), _n(300, 900)]
ROOM2 = [_n(1200, 300), _n(1800, 300), _n(1800, 900), _n(1200, 900)]
BASE_RUN = [_n(1800, 300), _n(1800, 900)]      # base along room 2's east wall
OUTLET = [_n(600, 600)]


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    # the Plan Indexer's text path (a test that wants the free reader says so): these fictional plans have no recorded
    # Plan Indexer job, and a set whose job failed is read free (plan_index.free_reading), part way through a test as the
    # upload's background pass ends
    import os_reading
    monkeypatch.setattr(os_reading, "use", lambda *a, **k: False)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps(
        {"id": "p1", "name": "Maple", "status": "in_review", "source_files": []}))
    return TestClient(main.app), tmp_path


def _upload(c, name, data):
    r = c.post("/api/projects/p1/upload", files=[("files", (name, data, "application/pdf"))])
    assert r.status_code == 200, r.text


def _seed(tmp, sheet="Bid Set.pdf", pending=False):
    shapes = [
        {"id": "room1", "sheet_id": sheet, "condition_id": "c1", "measure_role": "floor_area", "verts_norm": ROOM1,
         "computed": {"area_sf": 400.0}, "origin": {"method": "human", "reviewed": True}},
        {"id": "room2", "sheet_id": sheet, "condition_id": "c1", "measure_role": "floor_area", "verts_norm": ROOM2,
         "computed": {"area_sf": 400.0}, "origin": {"method": "human"}},
        {"id": "base2", "sheet_id": sheet, "condition_id": "c2", "measure_role": "linear", "verts_norm": BASE_RUN,
         "computed": {"length_lf": 20.0}},
        {"id": "outlet", "sheet_id": sheet, "condition_id": "c3", "measure_role": "count", "verts_norm": OUTLET},
    ]
    if pending:
        shapes.append({"id": "pend", "sheet_id": sheet, "condition_id": "c1", "measure_role": "floor_area",
                       "verts_norm": ROOM1, "origin": {"reviewed": False, "method": "mcp_agent_v1"}})
    doc = {"schema": "spline.takeoff_canvas.v1", "project_id": "p1", "rev": 3, "units": "imperial",
           "sheets": [{"sheet_id": sheet, "units_per_px": 0.0125, "scale_label": "1/4\" = 1'-0\""}],
           "conditions": [{"id": "c1", "name": "CPT-1"}, {"id": "c2", "name": "Base"}, {"id": "c3", "name": "Outlets"}],
           "shapes": shapes, "markups": []}
    d = tmp / "p1" / "takeoff_canvas"
    d.mkdir(parents=True, exist_ok=True)
    (d / "annotations.json").write_text(json.dumps(doc))
    return doc


def _ann(tmp):
    return json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())


def _set(c, tmp, east=1900.0, shift=(0.0, 0.0), scan=False):
    _upload(c, "Bid Set.pdf", _plan(scan=scan))
    _upload(c, "ADD1.pdf", _plan(east_wall_x=east, shift=shift, scan=scan, title="LEVEL 1 FLOOR PLAN - ADD 1"))


# ── compare ──────────────────────────────────────────────────────────────────

def test_compare_finds_the_moved_wall_and_the_shapes_it_hits(ws):
    c, tmp = ws
    _set(c, tmp)
    _seed(tmp)
    r = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": "Bid Set.pdf", "incoming": "ADD1.pdf",
                                                               "segments": True})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["method"] == "vector"
    # the east wall moved: removed there; the two walls it stretched still run along the old ones, so only their
    # new length (and the new east wall) is added
    assert out["stats"]["removed_count"] == 1 and out["stats"]["added_count"] == 3
    lines = [g for g in out["regions"] if not g.get("ink")]
    assert len(lines) == 1 and lines[0]["type"] == "modified"
    b = lines[0]["bounds_norm"]
    assert b[0] < 1800 / W < b[2] and b[2] >= 1900 / W - 1e-3
    # the retitled title block ("... - ADD 1") is text: the pixel compare lists it, away from every takeoff
    ink = [g for g in out["regions"] if g.get("ink")]
    assert len(ink) == 1 and ink[0]["bounds_norm"][0] > 0.85 and ink[0]["bounds_norm"][1] > 0.8
    assert {h["shape_id"] for h in out["hits"]} == {"room2", "base2"}
    assert len(out["segments"]["removed"]) == 4 and len(out["segments"]["added"]) == 12


def test_compare_aligns_a_reissue_plotted_offset(ws):
    c, tmp = ws
    _set(c, tmp, shift=(24.0, -12.0))
    out = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": "Bid Set.pdf", "incoming": "ADD1.pdf"}).json()
    assert out["alignment"]["method"] == "auto_frame"
    assert out["alignment"]["dx"] == pytest.approx(-48.0, abs=0.5) and out["alignment"]["dy"] == pytest.approx(24.0, abs=0.5)
    assert len(out["regions"]) == 1        # only the moved wall, not the whole sheet


def test_compare_keeps_the_two_point_method_it_was_given(ws):
    c, tmp = ws
    _set(c, tmp, shift=(24.0, -12.0))
    q = {"base": "Bid Set.pdf", "incoming": "ADD1.pdf", "dx": -48, "dy": 24, "scale": 1.0, "rotation": 0}
    assert c.get("/api/projects/p1/canvas/sheet-compare", params={**q, "align_method": "manual_two_point"}).json()["alignment"]["method"] == "manual_two_point"
    assert c.get("/api/projects/p1/canvas/sheet-compare", params={**q, "align_method": "auto_frame"}).json()["alignment"]["method"] == "manual"


def test_compare_falls_back_to_raster_for_scans(ws):
    c, tmp = ws
    _set(c, tmp, scan=True)
    out = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": "Bid Set.pdf", "incoming": "ADD1.pdf"}).json()
    assert out["method"] == "raster" and out["regions"]
    assert any("raster compare" in n for n in out["notes"])


def test_compare_refuses_the_same_sheet(ws):
    c, tmp = ws
    _set(c, tmp)
    r = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": "Bid Set.pdf", "incoming": "Bid Set.pdf#1"})
    assert r.status_code == 422


# ── plan (pairing) ───────────────────────────────────────────────────────────

def test_plan_without_the_indexer_pairs_nothing_and_reads_nothing(ws, monkeypatch):
    c, tmp = ws
    _set(c, tmp)
    import sheet_index
    monkeypatch.setattr(plan_index, "pages_for", lambda *a, **k: None)
    # the app's own page readers (sheet_index.read_file moved to the Plan Indexer stand-in with the strip)
    for reader in ("index_file",):
        monkeypatch.setattr(sheet_index, reader, lambda *a, **k: pytest.fail("slip-sheet must not read a page"))
    out = c.get("/api/projects/p1/canvas/slip-sheet/plan", params={"files": ["ADD1.pdf"]}).json()
    row = out["pairs"][0]
    assert row["status"] == "unpaired" and row["base"] is None and "by hand" in row["reason"]
    assert "Bid Set.pdf" in {o["key"] for o in out["base_options"]}


def test_plan_pairs_by_the_indexers_sheet_numbers(ws, monkeypatch):
    c, tmp = ws
    _set(c, tmp)
    _seed(tmp)
    monkeypatch.setattr(plan_index, "pages_for", lambda pdir, sha: [{"page": 1, "sheet_no": "A-101"}])
    out = c.get("/api/projects/p1/canvas/slip-sheet/plan", params={"files": ["ADD1.pdf"]}).json()
    row = out["pairs"][0]
    assert (row["status"], row["base"], row["source"], row["shapes_on_base"]) == ("paired", "Bid Set.pdf", "plan_index", 4)


# ── apply (carry forward) ────────────────────────────────────────────────────

def _apply(c, **kw):
    body = {"pairs": [{"base": "Bid Set.pdf", "incoming": "ADD1.pdf", **kw}]}
    return c.post("/api/projects/p1/canvas/slip-sheet/apply", json=body)


def test_apply_moves_clean_shapes_and_flags_the_rest_for_review(ws):
    c, tmp = ws
    _set(c, tmp)
    _seed(tmp, pending=True)
    r = _apply(c)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["moved"] == 2 and out["flagged"] == 2
    ann = _ann(tmp)
    by = {s["id"]: s for s in ann["shapes"]}
    # untouched: moved in place, same id, geometry and review state
    assert by["room1"]["sheet_id"] == "ADD1.pdf"
    assert [v for p in by["room1"]["verts_norm"] for v in p] == pytest.approx([v for p in ROOM1 for v in p], abs=1e-6)
    assert by["room1"]["origin"]["reviewed"] is True and by["room1"]["origin"]["carried"]["from_sheet"] == "Bid Set.pdf"
    assert by["outlet"]["sheet_id"] == "ADD1.pdf"
    # crossing the moved wall: the original is untouched on the old sheet, a pencil suggestion replaces it
    for orig in ("room2", "base2"):
        assert by[orig]["sheet_id"] == "Bid Set.pdf" and "carried" not in (by[orig].get("origin") or {})
        sug = next(s for s in ann["shapes"] if (s.get("origin") or {}).get("replaces_shape_id") == orig)
        o = sug["origin"]
        assert sug["sheet_id"] == "ADD1.pdf" and o["reviewed"] is False and o["flagged_for_revision"] is True
        assert o["review_reason"] == "Check after revision" and o["intersected_change_regions"]
        assert o["carried"]["from_shape"] == orig     # an intentional double-count mark follows it (overlap_guard)
    assert by["pend"]["sheet_id"] == "Bid Set.pdf"           # a suggestion is decided where it was drawn
    # the new sheet measures at the old scale; the seeded base scale has no recorded origin, so neither has this one
    rec = next(s for s in ann["sheets"] if s["sheet_id"] == "ADD1.pdf")
    assert rec["units_per_px"] == pytest.approx(0.0125) and rec["scale_origin"]["method"] == "slip_sheet"
    assert "confirmed" not in rec["scale_origin"]
    assert ann["slip_sheets"][-1]["base"] == "Bid Set.pdf"


def test_apply_twice_carries_nothing_twice(ws):
    c, tmp = ws
    _set(c, tmp)
    _seed(tmp)
    _apply(c)
    n = len(_ann(tmp)["shapes"])
    again = _apply(c).json()
    assert again["moved"] == 0 and again["flagged"] == 0 and len(_ann(tmp)["shapes"]) == n


def test_apply_with_an_offset_reissue_moves_vertices_onto_the_new_drawing(ws):
    c, tmp = ws
    _set(c, tmp, shift=(24.0, -12.0))
    _seed(tmp)
    _apply(c)
    room1 = next(s for s in _ann(tmp)["shapes"] if s["id"] == "room1")
    assert room1["verts_norm"][0] == pytest.approx([(300 + 24) / W, (300 - 12) / H], abs=1e-4)


def test_apply_with_manual_alignment(ws):
    c, tmp = ws
    _set(c, tmp, shift=(24.0, -12.0))
    _seed(tmp)
    out = _apply(c, alignment={"dx": -48.0, "dy": 24.0, "scale": 1.0, "rotation": 0.0, "method": "manual_two_point"}).json()
    assert out["runs"][0]["alignment"]["method"] == "manual_two_point" and out["moved"] == 2


def test_a_differently_scaled_new_sheet_flags_everything(ws):
    c, tmp = ws
    _set(c, tmp, east=1800.0)              # nothing moved…
    doc = _seed(tmp)
    doc["sheets"].append({"sheet_id": "ADD1.pdf", "units_per_px": 0.025})   # …but calibrated at another scale
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    r = _apply(c)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["moved"] == 0 and out["flagged"] == 4 and "calibrated differently" in out["runs"][0]["scale_note"]


def test_a_stale_base_rev_is_refused(ws):
    c, tmp = ws
    _set(c, tmp)
    _seed(tmp)
    r = c.post("/api/projects/p1/canvas/slip-sheet/apply",
               json={"pairs": [{"base": "Bid Set.pdf", "incoming": "ADD1.pdf"}], "base_rev": 1})
    assert r.status_code == 409
    # the rev the plan named is the one the dialog sends: that carry goes through
    rev = c.get("/api/projects/p1/canvas/slip-sheet/plan", params={"files": ["ADD1.pdf"]}).json()["rev"]
    r = c.post("/api/projects/p1/canvas/slip-sheet/apply",
               json={"pairs": [{"base": "Bid Set.pdf", "incoming": "ADD1.pdf"}], "base_rev": rev})
    assert r.status_code == 200, r.text


def test_an_agent_cannot_apply(ws):
    c, tmp = ws
    _set(c, tmp)
    _seed(tmp)
    agent = TestClient(main.app)
    agent.cookies.clear()
    agent.headers.update({"X-Spline-Agent-Token": TOKEN})
    r = agent.post("/api/projects/p1/canvas/slip-sheet/apply", json={"pairs": [{"base": "Bid Set.pdf", "incoming": "ADD1.pdf"}]})
    assert r.status_code == 403
    assert _ann(tmp)["shapes"][0]["sheet_id"] == "Bid Set.pdf"


def test_cut_outs_travel_with_their_parent(ws):
    c, tmp = ws
    _set(c, tmp)
    doc = _seed(tmp)
    col = {"id": "col", "sheet_id": "Bid Set.pdf", "condition_id": "c1", "measure_role": "deduct", "cuts_shape_id": "room2",
           "verts_norm": [_n(1400, 500), _n(1450, 500), _n(1450, 550), _n(1400, 550)]}
    doc["shapes"].append(col)
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    _apply(c)
    ann = _ann(tmp)
    sug_room = next(s for s in ann["shapes"] if (s.get("origin") or {}).get("replaces_shape_id") == "room2")
    sug_col = next(s for s in ann["shapes"] if (s.get("origin") or {}).get("replaces_shape_id") == "col")
    assert sug_col["cuts_shape_id"] == sug_room["id"]


# ── the Assistant tool ───────────────────────────────────────────────────────

def test_compare_sheets_is_a_read_tool_on_the_compare_route():
    spec = agent_tools.BY_NAME["compare_sheets"]
    assert spec["kind"] == "read" and spec["path"].endswith("/canvas/sheet-compare")
    path, params, body = agent_tools._build(spec, "p1", {"sheet_a": "Bid Set.pdf", "sheet_b": "ADD1.pdf",
                                                         "alignment": {"dx": 3, "dy": -2}})
    assert path == "/api/projects/p1/canvas/sheet-compare" and body is None
    assert params["base"] == "Bid Set.pdf" and params["incoming"] == "ADD1.pdf" and params["dx"] == "3"


def test_a_pair_with_nothing_to_carry_is_not_compared(ws, monkeypatch):
    c, tmp = ws
    _set(c, tmp)
    _seed(tmp, sheet="Other.pdf")
    import revision_api
    monkeypatch.setattr(revision_api, "compare", lambda *a, **k: pytest.fail("no takeoffs: no compare"))
    out = _apply(c).json()
    assert out["moved"] == 0 and out["empty"][0]["note"] == "no takeoffs or markups on the earlier sheet"


def test_markups_move_and_those_on_changed_linework_are_flagged(ws):
    c, tmp = ws
    _set(c, tmp, shift=(24.0, -12.0))
    doc = _seed(tmp)
    doc["markups"] = [
        {"id": "note", "sheet_id": "Bid Set.pdf", "type": "text", "at": _n(600, 600), "text": "verify finish"},
        {"id": "cloud", "sheet_id": "Bid Set.pdf", "type": "cloud", "rect": [_n(1750, 400), _n(1850, 500)], "text": "moved wall"},
        {"id": "hl", "sheet_id": "Bid Set.pdf", "type": "highlight", "pts": [_n(1800, 320), _n(1800, 880)]},   # on the moved wall
        {"id": "hl-near", "sheet_id": "Bid Set.pdf", "type": "highlight", "pts": [_n(1700, 320), _n(1700, 880)]},   # 100 pt inside the room
        {"id": "img", "sheet_id": "Bid Set.pdf", "type": "image", "at": _n(400, 1200), "w": 0.1},
        {"id": "other", "sheet_id": "Other.pdf", "type": "text", "at": [0.5, 0.5], "text": "elsewhere"},
    ]
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    out = _apply(c).json()
    assert (out["markups_moved"], out["markups_flagged"]) == (3, 2)
    by = {m["id"]: m for m in _ann(tmp)["markups"]}
    assert "flagged_for_revision" not in by["hl-near"]["carried"]      # inside the room, clear of the changed stretch
    for mid in ("note", "cloud", "hl", "img"):
        assert by[mid]["sheet_id"] == "ADD1.pdf" and by[mid]["carried"]["from_sheet"] == "Bid Set.pdf"
    assert by["note"]["at"] == pytest.approx([(600 + 24) / W, (600 - 12) / H], abs=1e-4)
    assert by["cloud"]["carried"]["flagged_for_revision"] is True and by["hl"]["carried"]["flagged_for_revision"] is True
    assert "flagged_for_revision" not in by["note"]["carried"] and by["img"]["w"] == pytest.approx(0.1)
    assert by["other"]["sheet_id"] == "Other.pdf" and "carried" not in by["other"]
    again = _apply(c).json()
    assert again["markups_moved"] == 0 and again["markups_flagged"] == 0


# ── long runs, re-plots and shifted scans (sweep: revisions) ──────────────────────────────────────

def _long_run_plan(east, k=1.0):
    """Two rooms whose top and bottom walls are ONE line each across both rooms (a CAD export that does not split
    walls at the shared partition); ``east`` is where the second room's east wall stands; ``k`` re-plots the sheet
    at another size."""
    doc = fitz.open()
    pg = doc.new_page(width=W * k, height=H * k)
    L = lambda a, b: pg.draw_line((a[0] * k, a[1] * k), (b[0] * k, b[1] * k), width=0.8)
    for a, b in (((60, 60), (W - 60, 60)), ((W - 60, 60), (W - 60, H - 60)), ((W - 60, H - 60), (60, H - 60)),
                 ((60, H - 60), (60, 60))):
        L(a, b)
    L((300, 300), (east, 300))
    L((300, 900), (east, 900))
    L((300, 300), (300, 900))
    L((900, 300), (900, 900))
    L((1200, 300), (1200, 900))
    L((east, 300), (east, 900))
    return doc.tobytes()


def test_an_extended_wall_does_not_flag_the_unchanged_room_beside_it(ws):
    c, tmp = ws
    _upload(c, "Bid Set.pdf", _long_run_plan(1800.0))
    _upload(c, "ADD1.pdf", _long_run_plan(1900.0))
    _seed(tmp)
    out = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": "Bid Set.pdf", "incoming": "ADD1.pdf"}).json()
    assert len(out["regions"]) == 1
    b = out["regions"][0]["bounds_norm"]
    assert b[0] >= 1790 / W                                  # starts at the old east wall, not at room 1
    assert {h["shape_id"] for h in out["hits"]} == {"room2", "base2"}
    res = _apply(c).json()
    ann = {s["id"]: s for s in _ann(tmp)["shapes"] if s["sheet_id"] == "ADD1.pdf" or s["id"] in ("room2", "base2")}
    assert ann["room1"]["sheet_id"] == "ADD1.pdf" and ann["room1"]["origin"]["reviewed"] is not False
    assert ann["outlet"]["sheet_id"] == "ADD1.pdf"
    assert res["moved"] == 2 and res["flagged"] == 2


def test_a_half_size_replot_aligns_itself_not_changed(ws):
    c, tmp = ws
    _upload(c, "Bid Set.pdf", _long_run_plan(1800.0))
    _upload(c, "REPLOT.pdf", _long_run_plan(1800.0, k=0.5))                  # the same drawing plotted at half size
    out = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": "Bid Set.pdf", "incoming": "REPLOT.pdf"}).json()
    # the frame at another plot size is found by itself (OpenTakeoff #677): scale 2, nothing changed, no misalignment
    assert abs(out["alignment"]["scale"] - 2.0) < 0.002, out["alignment"]
    assert out["regions"] == [] and not any("misaligned" in n for n in out["notes"]), out
    # aligned by two points (the incoming is half size: scale 2) it is clean, with no note
    q = {"base": "Bid Set.pdf", "incoming": "REPLOT.pdf", "dx": 0, "dy": 0, "scale": 2.0, "rotation": 0,
         "align_method": "manual_two_point"}
    ok = c.get("/api/projects/p1/canvas/sheet-compare", params=q).json()
    assert ok["regions"] == [] and not any("misaligned" in n for n in ok["notes"]), ok


def _scan(east, shift=(0, 0), extra=False):
    import io
    from PIL import Image, ImageDraw
    img = Image.new("L", (648, 432), 255)
    d = ImageDraw.Draw(img)
    sx, sy = shift
    d.rectangle((75 + sx, 75 + sy, 225 + sx, 225 + sy), outline=0, width=3)
    d.rectangle((300 + sx, 75 + sy, east // 4 + sx, 225 + sy), outline=0, width=3)
    d.rectangle((10 + sx, 10 + sy, 638 + sx, 422 + sy), outline=0, width=2)           # the sheet border
    if extra:
        d.line((100 + sx, 300 + sy, 500 + sx, 300 + sy), fill=0, width=3)
    doc = fitz.open()
    pg = doc.new_page(width=W, height=H)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    pg.insert_image((0, 0, W, H), stream=buf.getvalue())
    return doc.tobytes()


def test_a_re_scan_offset_from_the_earlier_one_is_aligned_before_the_pixels_are_compared(ws):
    c, tmp = ws
    _upload(c, "Bid Set.pdf", _scan(1800))
    _upload(c, "ADD1.pdf", _scan(1800, shift=(9, -6), extra=True))        # same drawing, re-scanned 9 px right, 6 up; one new line
    out = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": "Bid Set.pdf", "incoming": "ADD1.pdf"}).json()
    assert out["method"] == "raster"
    assert out["alignment"]["method"] == "auto_ink" and out["alignment"]["dx"] != 0
    assert len(out["regions"]) == 1, out["regions"]           # the new line only; not the whole frame
    b = out["regions"][0]["bounds_norm"]                     # the new line: y = 300 of the 432-px scan, x 100..500 of 648
    assert b[0] <= 100 / 648 and b[2] >= 500 / 648 and b[1] <= 300 / 432 <= b[3] and out["stats"]["change_ratio"] < 0.01
    assert not any("misaligned" in n for n in out["notes"])


# ── the carried scale (sweep: revisions) ──────────────────────────────────────────────────────────

def _seed_origin(tmp, origin):
    doc = _ann(tmp)
    doc["sheets"][0]["scale_origin"] = origin
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))


def test_a_confirmed_scale_carries_confirmed_when_the_linework_lies_on_the_earlier_sheet(ws):
    c, tmp = ws
    _set(c, tmp, shift=(24.0, -12.0))
    _seed(tmp)
    _seed_origin(tmp, {"actor": "Dana", "confirmed": True, "ts": "2026-01-01T00:00:00+00:00"})
    out = _apply(c).json()
    rec = next(s for s in _ann(tmp)["sheets"] if s["sheet_id"] == "ADD1.pdf")
    assert rec["scale_origin"]["confirmed"] is True and rec["scale_origin"]["method"] == "slip_sheet"
    assert "same scale holds" in out["runs"][0]["scale_note"]


def test_carried_takeoff_keeps_its_quantity_through_the_canvas_save(ws):
    """The canvas saves the whole document; the server recomputes every shape's quantity from its geometry on a
    CONFIRMED scale only. A carried area that came back "unavailable" left the estimate without it."""
    c, tmp = ws
    _set(c, tmp, shift=(24.0, -12.0))
    _seed(tmp)
    _seed_origin(tmp, {"actor": "Dana", "confirmed": True, "ts": "2026-01-01T00:00:00+00:00"})
    _apply(c)
    ann = c.get("/api/projects/p1/canvas/annotations").json()
    r = c.put("/api/projects/p1/canvas/annotations", json={**ann, "base_rev": ann["rev"]})
    assert r.status_code == 200, r.text
    room1 = next(s for s in _ann(tmp)["shapes"] if s["id"] == "room1")
    assert room1["sheet_id"] == "ADD1.pdf" and "quantity_status" not in room1
    assert room1["computed"]["area_sf"] == pytest.approx(225.0, abs=0.005)       # 1200 px × 0.0125 ft/px = 15 ft a side


def test_an_unconfirmed_base_scale_carries_unconfirmed(ws):
    c, tmp = ws
    _set(c, tmp)
    _seed(tmp)
    _seed_origin(tmp, {"actor": "agent", "confirmed": False, "ts": "2026-01-01T00:00:00+00:00"})
    _apply(c)
    rec = next(s for s in _ann(tmp)["sheets"] if s["sheet_id"] == "ADD1.pdf")
    assert rec["scale_origin"]["confirmed"] is False


def test_a_replot_at_another_size_carries_its_scale_unconfirmed(ws):
    c, tmp = ws
    _upload(c, "Bid Set.pdf", _long_run_plan(1800.0))
    _upload(c, "ADD1.pdf", _long_run_plan(1800.0, k=0.5))
    doc = _seed(tmp)
    doc["sheets"][0]["scale_origin"] = {"actor": "Dana", "confirmed": True, "ts": "2026-01-01T00:00:00+00:00"}
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    out = _apply(c, alignment={"dx": 0, "dy": 0, "scale": 2.0, "rotation": 0, "method": "manual_two_point"}).json()
    rec = next(s for s in _ann(tmp)["sheets"] if s["sheet_id"] == "ADD1.pdf")
    assert rec["scale_origin"]["confirmed"] is False                  # a different plot size: the person confirms it
    assert rec["units_per_px"] == pytest.approx(0.0125 * 2.0)


def test_a_two_point_alignment_clicked_slightly_off_is_settled_on_the_linework(ws):
    c, tmp = ws
    _upload(c, "Bid Set.pdf", _long_run_plan(1800.0))
    _upload(c, "REPLOT.pdf", _long_run_plan(1800.0, k=0.5))
    q = {"base": "Bid Set.pdf", "incoming": "REPLOT.pdf", "dx": 3.0, "dy": -2.5, "scale": 1.9963, "rotation": 0.09,
         "align_method": "manual_two_point"}
    out = c.get("/api/projects/p1/canvas/sheet-compare", params=q).json()
    assert out["alignment"]["method"] == "manual_two_point"
    assert out["alignment"]["scale"] == pytest.approx(2.0, abs=0.001) and abs(out["alignment"]["rotation"]) < 0.01
    assert out["regions"] == [] and not any("misaligned" in n for n in out["notes"])


def _base_with_calibration(tmp, regions=None, axes=None, confirmed=True):
    doc = _ann(tmp)
    rec = doc["sheets"][0]
    rec.pop("units_per_px", None)
    if regions is not None:
        rec["calibration_regions"] = regions
    if axes is not None:
        rec["calibration_axes"] = axes
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))


def test_confirmed_calibration_regions_and_axes_ride_a_confirmed_carry(ws):
    c, tmp = ws
    _set(c, tmp, shift=(24.0, -12.0))
    _seed(tmp)
    _base_with_calibration(
        tmp, regions=[{"id": "rg1", "bounds_norm": [0.1, 0.1, 0.5, 0.6], "units_per_px": 0.0125, "confirmed": True}],
        axes={"units_per_px_x": 0.0125, "units_per_px_y": 0.0125, "confirmed": True})
    out = _apply(c).json()
    rec = next(s for s in _ann(tmp)["sheets"] if s["sheet_id"] == "ADD1.pdf")
    b = rec["calibration_regions"][0]["bounds_norm"]
    assert b[0] == pytest.approx(0.1 + 48.0 / (W * 2), abs=2e-4) and b[1] == pytest.approx(0.1 - 24.0 / (H * 2), abs=2e-4)
    assert rec["calibration_axes"]["confirmed"] is True
    assert "calibration" in out["runs"][0]["scale_note"]


def test_unconfirmed_calibration_is_not_carried(ws):
    c, tmp = ws
    _set(c, tmp)
    _seed(tmp)
    _base_with_calibration(tmp, regions=[{"id": "rg1", "bounds_norm": [0.1, 0.1, 0.5, 0.6], "units_per_px": 0.0125, "confirmed": False}],
                           axes={"units_per_px_x": 0.0125, "units_per_px_y": 0.0125, "confirmed": False})
    _apply(c)
    rec = next((s for s in _ann(tmp)["sheets"] if s["sheet_id"] == "ADD1.pdf"), {})
    assert "calibration_regions" not in rec and "calibration_axes" not in rec


def test_plan_pairs_a_same_name_reupload_with_the_file_it_revises(ws, monkeypatch):
    # trade check (electrical, 2026-11-21): E101.pdf uploaded again with the revision's content is kept as E101-2.pdf,
    # "revises E101.pdf", and the canvas's Compare pairs them. The slip-sheet plan read only addenda links, and left the
    # superseded E101.pdf (every takeoff on it) out of its choices: nothing could be carried, not even by hand.
    c, tmp = ws
    _upload(c, "Bid Set.pdf", _plan())
    _upload(c, "Bid Set.pdf", _plan(east_wall_x=1900.0, title="LEVEL 1 FLOOR PLAN - REV 1"))
    files = json.loads((tmp / "p1" / "project.json").read_text())["source_files"]
    new = next(f for f in files if f.get("revises") == "Bid Set.pdf")["name"]
    _seed(tmp)
    import sheet_index
    monkeypatch.setattr(plan_index, "pages_for", lambda *a, **k: None)
    for reader in ("index_file",):
        monkeypatch.setattr(sheet_index, reader, lambda *a, **k: pytest.fail("slip-sheet must not read a page"))
    out = c.get("/api/projects/p1/canvas/slip-sheet/plan", params={"files": [new]}).json()
    row = out["pairs"][0]
    assert (row["status"], row["base"], row["shapes_on_base"]) == ("paired", "Bid Set.pdf", 4)
    assert row["source"] == "file_revision"
    assert "Bid Set.pdf" in {o["key"] for o in out["base_options"]}
    applied = c.post("/api/projects/p1/canvas/slip-sheet/apply", json={"pairs": [{"base": row["base"], "incoming": new}]})
    assert applied.status_code == 200, applied.text


def test_the_slip_sheet_dialog_words_every_pairing_source():
    # the dialog says each pair's source through lib/slipSheetText.js sourceText (translated; it was an English SOURCE
    # map in the dialog until verify-b): a source the plan route returns without a word showed as "file_revision"
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[2] / "frontend/src"
    dialog = (root / "components/SlipSheetDialog.jsx").read_text()
    assert "sourceText(r.source" in dialog
    words = re.search(r"export function sourceText\([^)]*\) \{(.*?)\n\}", (root / "lib/slipSheetText.js").read_text(), re.S).group(1)
    api_src = (Path(__file__).resolve().parents[1] / "revision_api.py").read_text()
    for code in ("addendum", "plan_index", "file_revision"):
        assert f'"{code}"' in api_src and re.search(rf'source === "{code}" \? tx\(', words), code


def test_the_sheet_list_carries_each_sheets_hand_set_scale(ws):
    # Documents read "Scale not read" for a sheet the estimator scaled by hand (trade check, electrical): the canvas
    # sheet list now names each sheet's canvas scale so the list can say "1/4\" = 1'-0\" · set by hand"
    c, tmp = ws
    _upload(c, "Bid Set.pdf", _plan())
    _seed(tmp)
    out = c.get("/api/projects/p1/canvas/sheets").json()
    assert out["hand_scales"] == {"Bid Set.pdf": 0.0125}


# ── a retyped tag is text: the linework compare cannot see it, the pixel supplement does ───────────────────

def _plan_tag(tag, box_wall=False):
    """The two-room plan with a finish tag typed inside room 2 (text only, no linework)."""
    doc = fitz.open(stream=_plan(), filetype="pdf")
    pg = doc[0]
    pg.insert_text((1400, 650), tag, fontsize=28)
    return doc.tobytes()


def test_a_retyped_finish_tag_is_a_change_and_flags_the_takeoff_over_it(ws):
    c, tmp = ws
    _upload(c, "Bid Set.pdf", _plan_tag("FIN: EP-1"))
    _upload(c, "ADD1.pdf", _plan_tag("FIN: EP-2"))
    _seed(tmp)
    r = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": "Bid Set.pdf", "incoming": "ADD1.pdf"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["method"] == "vector" and out["stats"]["added_count"] == 0 and out["stats"]["removed_count"] == 0
    assert [g.get("ink") for g in out["regions"]] == [True], out["regions"]
    assert {h["shape_id"] for h in out["hits"]} == {"room2"}          # room 2 holds the retyped tag; room 1 does not
    assert any("text or shading" in n for n in out["notes"])
    # an explicit vector compare stays linework only
    v = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": "Bid Set.pdf", "incoming": "ADD1.pdf", "mode": "vector"}).json()
    assert v["regions"] == []


# ── revision delta ledger and the text layer (OpenTakeoff #677) ──────────────

def test_ledger_ties_the_moved_wall_to_the_takeoffs_before_and_after_the_carry(ws):
    """Before the carry the revised sheet is not measured: room 2 and its base run are exposure. The carry moves the
    1-vertex outlet and room 1 (same ids, the before quantity on their trail), and the 2-point base run and room 2
    wait as suggestions: the originals keep counting (delta 0, status review). Keeping room 2's suggestion at a new
    area makes the wall's entry a +50 SF delta, attributed, and the sheet reconciles."""
    c, tmp = ws
    _set(c, tmp)
    _seed(tmp)
    q = {"base": "Bid Set.pdf", "incoming": "ADD1.pdf"}
    led = c.get("/api/projects/p1/canvas/sheet-compare", params=q).json()["ledger"]
    assert led["measured"] is False
    wall = next(e for e in led["entries"] if e["kind"] == "linework")
    assert wall["status"] == "exposure" and {l["key"] for l in wall["lines"]} == {"room2", "base2"}
    assert {(x["unit"], x["exposure"]) for x in wall["quantities"]} == {("SF", 400.0), ("LF", 20.0)}
    assert "linear" in wall["reasons"] and "area" in wall["reasons"]
    assert _apply(c).status_code == 200
    ann = _ann(tmp)
    by = {s["id"]: s for s in ann["shapes"]}
    assert by["outlet"]["origin"]["carried"]["before"] == {"qty": 1.0, "unit": "EA"}
    led = c.get("/api/projects/p1/canvas/sheet-compare", params=q).json()["ledger"]
    assert led["measured"] is True and led["pending"] == 2
    wall = next(e for e in led["entries"] if e["kind"] == "linework")
    assert wall["status"] == "review" and all(l["delta"] == 0 and l.get("pending_id") for l in wall["lines"])
    assert all(r["reconciles"] and r["delta"] == 0 for r in led["reconciliation"])
    # the estimator keeps room 2's suggestion (the original retires) and it measures 450 SF on the new sheet
    sug = next(s for s in ann["shapes"] if (s.get("origin") or {}).get("replaces_shape_id") == "room2")
    sug["origin"]["reviewed"] = True
    sug["computed"] = {"area_sf": 450.0}
    ann["shapes"] = [s for s in ann["shapes"] if s["id"] != "room2"]
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(ann))
    led = c.get("/api/projects/p1/canvas/sheet-compare", params=q).json()["ledger"]
    wall = next(e for e in led["entries"] if e["kind"] == "linework")
    room = next(l for l in wall["lines"] if l["key"] == "room2")
    assert (room["before"], room["after"], room["delta"], room["state"]) == (400.0, 450.0, 50.0, "replaced")
    sf = next(r for r in led["reconciliation"] if r["unit"] == "SF")
    assert (sf["before"], sf["after"], sf["delta"], sf["attributed"], sf["unattributed"], sf["reconciles"]) == \
        (800.0, 850.0, 50.0, 50.0, 0.0, True)
    assert not any(e["kind"] == "unattributed" for e in led["entries"])


def test_free_text_diff_names_the_retyped_title_without_the_indexer(ws, monkeypatch):
    """No Plan Indexer: the sheets' text comes from the open-source reader on this computer (os_reading), one page at
    a time; the retyped title is listed before → after on the region the pixels found, and nothing paid is read."""
    import os_reading
    import served_reading
    c, tmp = ws
    _set(c, tmp)
    _seed(tmp)
    monkeypatch.setattr(os_reading, "use", lambda *a: True)
    monkeypatch.setattr(served_reading, "query", lambda *a, **k: pytest.fail("the free compare must not read the Plan Indexer"))
    out = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": "Bid Set.pdf", "incoming": "ADD1.pdf"}).json()
    texts = [t for r in out["regions"] for t in r.get("text_changes") or []]
    assert texts == [{"type": "modified", "before": "LEVEL 1 FLOOR PLAN", "after": "LEVEL 1 FLOOR PLAN - ADD 1",
                      "bounds": texts[0]["bounds"], "id": "txt-1"}], texts
    assert out["stats"]["text_changes"] == 1
    e = next(e for e in out["ledger"]["entries"] if e["text_changes"])
    assert e["status"] == "no_takeoff" and "text" in e["reasons"]
    assert all("segments" not in r and "cells" not in r for r in out["regions"])     # the ink stays server-side


def test_a_text_reader_that_fails_leaves_the_linework_answer(ws, monkeypatch):
    import revision_api
    c, tmp = ws
    _set(c, tmp)
    monkeypatch.setattr(revision_api, "_text_runs", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no node")))
    out = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": "Bid Set.pdf", "incoming": "ADD1.pdf"}).json()
    assert any(not r.get("ink") for r in out["regions"])
    assert any("text could not be compared" in n for n in out["notes"])


def test_staging_never_hides_the_bid_set_or_a_file_holding_takeoffs(ws):
    c, tmp = ws
    _set(c, tmp)
    _seed(tmp)
    r = c.post("/api/projects/p1/documents/staging", json={"files": ["Bid Set.pdf", "ADD1.pdf"], "staged": True})
    assert r.status_code == 200, r.text
    assert r.json()["changed"] == ["ADD1.pdf"] and r.json()["refused"] == ["Bid Set.pdf"]


def test_a_stored_alignment_must_be_finite_and_name_the_projects_pages(ws):
    c, tmp = ws
    _set(c, tmp)
    url = "/api/projects/p1/sheet-pairs/alignment"
    ok = {"base": "Bid Set.pdf", "incoming": "ADD1.pdf", "dx": 3.0, "dy": -2.0}
    assert c.put(url, json=ok).status_code == 200
    assert c.put(url, content=json.dumps({**ok, "dx": float("inf")}), headers={"content-type": "application/json"}).status_code in (400, 422)
    assert c.put(url, json={**ok, "base": "Nope.pdf"}).status_code == 400
    assert c.put(url, json={**ok, "points": {"base": [["a", 1]]}}).status_code == 400


def test_the_slip_sheet_plan_names_the_rev_the_carry_checks(ws):
    c, tmp = ws
    _set(c, tmp)
    _seed(tmp)
    plan = c.get("/api/projects/p1/canvas/slip-sheet/plan", params={"files": ["ADD1.pdf"]}).json()
    assert plan["rev"] == 3
