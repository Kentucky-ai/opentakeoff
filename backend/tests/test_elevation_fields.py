"""Wall tile on an interior elevation is the drawn tile field of every view a tag points into, and a face already on a
view is revised in place with a reason, never silently re-drawn. Fictional vector fixtures only.

Live 2026-11-06 (a new customer's restaurant set, interior elevation sheet): step 1 offered the rectangle of lines around
each tag's leader end, so the assistant carried WT-1 at 25.58 LF x 6'-10" (the estimator's own takeoff: 193.76 SF) and
WT-2 at one box, then another (79.5 / 139.3 SF; key 167.80); a later pricing turn re-drew WT-2 back to 79.5 SF.
"""
import json

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import config
import elevation_area
import main
import store
import turn_ledger
import wall_anchor

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
SHEET = "elev.pdf"
FT = 18.0                 # 1/4" = 1'-0": 18 points to the foot
UPP = 1 / 36.0            # feet per canvas px (2 px per point)
PAGE_W, PAGE_H = 60 * FT, 22 * FT
GREY_A, GREY_B, BLACK = (0.6, 0.6, 0.6), (0.8, 0.8, 0.8), (0, 0, 0)
URL = "/api/projects/p1/canvas/elevation-wall-area"


def P(x_ft, y_ft):
    return fitz.Point(x_ft * FT, y_ft * FT)


def _line(page, a, b, color=BLACK, width=0.24):
    page.draw_line(P(*a), P(*b), color=color, width=width)


def _tile_courses(page, x0, x1, ys, gaps=(), split=None):
    """Level tile joints from x0 to x1 (ft) at each y, broken across openings [(x0, x1, y0, y1)]; drawn in two greys
    either side of split (a wall plane change in the drawing)."""
    for y in ys:
        spans = [(x0, x1)]
        for a, b, ylo, yhi in gaps:
            if ylo < y < yhi:
                spans = [s for sp in spans for s in ((sp[0], min(sp[1], a)), (max(sp[0], b), sp[1])) if s[1] > s[0]]
        for a, b in spans:
            if split and a < split < b:
                _line(page, (a, y), (split, y), GREY_A)
                _line(page, (split, y), (b, y), GREY_B)
            else:
                _line(page, (a, y), (b, y), GREY_A)


def _elevation_pdf(path):
    """One view, 1/4" = 1'-0": a 24 ft wall (x 2..26 ft) and a 2 ft pier past a 3 ft door (x 29..31), floor at y 14,
    top of base at 13.5 (base ticks every 3"), tile coursing every foot from 12.5 up to 8.5 and the top-of-tile line at
    8 (5.5 ft of tile), a 4 x 3 ft window in the tile (x 10..14, y 9..12). Tagged WT-1 under the floor line: its leader
    runs level off the tag, then up on the slant into the tile; FTB-1 stacked under it points into the base. A second
    view to the right draws the same coursing with no WT-1 tag."""
    doc = fitz.open()
    p = doc.new_page(width=PAGE_W, height=PAGE_H)
    _line(p, (1, 14), (33, 14), width=0.9)                       # floor
    _line(p, (2, 4), (2, 14), width=0.5)
    _line(p, (26, 4), (26, 14), width=0.5)
    _line(p, (2, 4), (26, 4), width=0.5)
    _line(p, (2, 13.5), (26, 13.5), width=0.36)                  # top of base
    for i in range(int((26 - 2) / 0.25)):                        # base hatch
        x = 2 + 0.125 + i * 0.25
        _line(p, (x, 13.5), (x, 14), GREY_B)
    _line(p, (2, 8), (26, 8), width=0.36)                        # top of tile
    window = (10, 14, 9, 12)
    _line(p, (10, 9), (14, 9), width=0.5)
    _line(p, (10, 12), (14, 12), width=0.5)
    _line(p, (10, 9), (10, 12), width=0.5)
    _line(p, (14, 9), (14, 12), width=0.5)
    _tile_courses(p, 2, 26, [8.5, 9.5, 10.5, 11.5, 12.5], gaps=[window], split=18)
    for x in range(4, 26, 2):                                    # plumb joints, stack bond
        if not 10 <= x <= 14:
            _line(p, (x, 8), (x, 13.5), GREY_A)
    # the pier past the door
    _line(p, (29, 8), (31, 8), width=0.36)
    _line(p, (29, 13.5), (31, 13.5), width=0.36)
    _line(p, (29, 4), (29, 14), width=0.5)
    _line(p, (31, 4), (31, 14), width=0.5)
    _tile_courses(p, 29, 31, [8.5, 9.5, 10.5, 11.5, 12.5])
    # tags under the floor line, leaders level then on the slant
    p.insert_text(P(8.2, 15.2), "WT-1", fontsize=9)
    _line(p, (8.1, 14.95), (7.0, 14.95))
    _line(p, (7.0, 14.95), (5.0, 12.0))
    p.insert_text(P(8.2, 15.9), "FTB-1", fontsize=9)
    _line(p, (8.1, 15.65), (6.5, 15.65))
    _line(p, (6.5, 15.65), (4.0, 13.8))
    p.insert_text(P(2, 18), "INTERIOR ELEVATION @ TEST WALL", fontsize=14)
    p.insert_text(P(2, 18.8), 'SCALE: 1/4" = 1\'-0"', fontsize=7)
    p.insert_text(P(0.3, 11), "5'-6\"", fontsize=7)
    # a second view with the same coursing and no WT-1 tag
    _line(p, (38, 14), (46, 14), width=0.9)
    _line(p, (38, 9.5), (46, 9.5), width=0.36)
    _line(p, (38, 13.5), (46, 13.5), width=0.36)
    _tile_courses(p, 38, 46, [10, 11, 12, 13])
    p.insert_text(P(38, 18), "INTERIOR ELEVATION @ OTHER WALL", fontsize=14)
    p.insert_text(P(38, 18.8), 'SCALE: 1/4" = 1\'-0"', fontsize=7)
    doc.save(path)
    doc.close()


@pytest.fixture
def elev(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    src = tmp_path / "p1" / "source"
    src.mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Fictional Bakery"}))
    _elevation_pdf(src / SHEET)
    d = tmp_path / "p1" / "takeoff_canvas"
    d.mkdir(parents=True)
    (d / "annotations.json").write_text(json.dumps({
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1",
        "sheets": [{"sheet_id": SHEET, "units_per_px": UPP}],
        "conditions": [{"id": "wt1", "finish_tag": "WT-1", "measure_kind": "area"}],
        "shapes": []}))
    wall_anchor._strokes.cache_clear()
    c = TestClient(main.app)
    c.cookies.clear()
    return c, tmp_path


def _doc(tmp):
    return json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())


def _save(tmp, doc):
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))


# ── step 1: the drawn tile field, every view ─────────────────────────────────────────────────────────────────────────

def test_the_field_is_the_drawn_coursing_to_the_top_of_tile_and_the_top_of_base(elev):
    _, tmp = elev
    found = elevation_area.find(tmp / "p1" / "source", SHEET, "WT-1", UPP)
    (tag,) = found["tags"]
    field = tag["field"]
    # 24 ft x 5.5 ft less the 4 x 3 ft window, and the 2 ft pier beside the door on the same view: 120 + 11 SF.
    # Not the base below it (its own hatch), not the rectangle around the leader end.
    assert field["total_sf"] == pytest.approx(131.0, abs=1.0)
    assert field["view"] == "INTERIOR ELEVATION @ TEST WALL" and field["scale"] == '1/4" = 1\'-0"'
    assert field["coursing"] == {"along": "level", "spacing_in": 12.0, "lines": field["coursing"]["lines"]}
    assert len(field["faces"]) >= 2 and "5'-6\"" in field["printed_dims"]
    assert sum(f["sf"] for f in field["faces"]) == pytest.approx(field["total_sf"], abs=0.05)
    for face in field["faces"]:      # every face is one hole-free outline a region can carry
        run = elevation_area.region_run(face["verts_norm"], PAGE_W, PAGE_H, UPP)
        assert run["sf"] == pytest.approx(face["sf"], abs=0.05)
    # the same coursing where no WT-1 tag points is listed, so the model says whether it is the finish
    (other,) = found["untagged_fields"]
    assert other["view"] == "INTERIOR ELEVATION @ OTHER WALL" and other["total_sf"] > 20


def test_courses_are_one_pattern_across_greys_and_a_stray_line_is_a_boundary():
    f = 1 / FT
    strokes = []
    for y in (20, 38, 56, 74, 92):
        strokes.append((0, y, 100, y, (0.24, "grey")))
        strokes.append((100, y, 200, y, (0.24, "grey")))      # the same joint, another plane's grey
    strokes.append((0, 14, 200, 14, (0.24, "grey")))          # top-of-tile line a third of a course above the joints
    strokes.append((0, 110, 200, 110, (0.5, "black")))        # top of base
    (field,) = [x for x in elevation_area.tiled_fields(strokes, f) if x["axis"] == "h"]
    assert field["poly"].bounds == pytest.approx((0, 14, 200, 110), abs=0.3)
    assert field["spacing_pt"] == pytest.approx(18)


def test_the_route_reports_every_view_and_the_total_not_one_box(elev):
    client, _ = elev
    r = client.post(URL, json={"sheet_id": SHEET, "condition": "WT-1"}, headers=HDR)
    assert r.status_code == 200, r.text
    body = r.json()
    nxt = body["next"]
    assert "INTERIOR ELEVATION @ TEST WALL" in nxt and "EVERY view" in nxt and "untagged_fields" in nxt
    assert body["untagged_fields"] and body["tags"][0]["field"]["total_sf"] > 100


def test_a_view_at_another_scale_is_measured_at_its_own():
    run = {"sf": 100.0, "width_ft": 20.0, "height_ft": 5.0}
    same = elevation_area.at_view_scale(run, 1 / 18, ft_per_pt=1 / 18)
    assert same["sf"] == 100.0 and "view_scale" not in same
    # a 1/2" view on a 1/4" sheet: half the feet per point, a quarter of the SF; the run keeps the sheet's width
    half = elevation_area.at_view_scale(run, 1 / 36, ft_per_pt=1 / 18)
    assert half["sf"] == 25.0 and half["width_ft"] == 10.0 and half["height_ft_run"] * 20.0 == pytest.approx(25.0)


# ── step 2: the faces land; a later turn revises in place, with a reason ─────────────────────────────────────────────

def _propose_faces(client):
    found = client.post(URL, json={"sheet_id": SHEET, "condition": "WT-1"}, headers=HDR).json()
    faces = found["tags"][0]["field"]["faces"]
    r = client.post(URL, json={"sheet_id": SHEET, "condition": "WT-1", "propose": True,
                               "regions": [{"verts_norm": f["verts_norm"], "label": "Test wall",
                                            "citation": "elev.pdf, Test Wall"} for f in faces]}, headers=HDR)
    assert r.status_code == 200, r.text
    return faces, r.json()


def test_step_one_faces_land_as_given_with_their_sf(elev):
    client, tmp = elev
    faces, out = _propose_faces(client)
    assert out["proposed"] == len(faces) and not out["refused"]
    shapes = _doc(tmp)["shapes"]
    assert sum(s["computed"]["area_sf"] for s in shapes) == pytest.approx(sum(f["sf"] for f in faces), abs=0.1)
    assert all(s["origin"]["elevation"]["view"] == "INTERIOR ELEVATION @ TEST WALL" for s in shapes)


def test_a_later_turn_does_not_silently_redraw_a_face(elev):
    client, tmp = elev
    _propose_faces(client)
    before = _doc(tmp)
    snap0 = turn_ledger.snapshot_of(before)
    # the face left of the window, re-drawn smaller (8 x 4 ft) on a later turn
    target = min(before["shapes"], key=lambda s: min(v[0] for v in s["origin"]["elevation"]["region_verts_norm"]))
    smaller = [[2 / 60, 9.5 / 22], [10 / 60, 9.5 / 22], [10 / 60, 13.5 / 22], [2 / 60, 13.5 / 22]]
    r = client.post(URL, json={"sheet_id": SHEET, "condition": "WT-1", "propose": True,
                               "regions": [{"verts_norm": smaller, "label": "Test wall left"}]}, headers=HDR)
    assert r.status_code == 200, r.text
    (ref,) = r.json()["refused"]
    assert "already has a face here" in ref["why"] and target["id"] in {e["shape_id"] for e in ref["existing"]}
    assert _doc(tmp)["shapes"] == before["shapes"]
    # replaces without a reason: refused too
    r = client.post(URL, json={"sheet_id": SHEET, "condition": "WT-1", "propose": True,
                               "regions": [{"verts_norm": smaller, "replaces": target["id"]}]}, headers=HDR)
    assert "reason" in r.json()["refused"][0]["why"] and _doc(tmp)["shapes"] == before["shapes"]
    # with the reason it is revised in place: same shape, its SF before and after recorded
    r = client.post(URL, json={"sheet_id": SHEET, "condition": "WT-1", "propose": True,
                               "reason": "the tile stops at the 5'-6\" line left of the window",
                               "regions": [{"verts_norm": smaller, "replaces": target["id"]}]}, headers=HDR)
    assert r.status_code == 200, r.text
    (rev,) = r.json()["revised"]
    after = _doc(tmp)
    assert len(after["shapes"]) == len(before["shapes"])
    shape = next(s for s in after["shapes"] if s["id"] == target["id"])
    assert rev["sf_before"] == target["computed"]["area_sf"] and rev["sf_after"] == pytest.approx(32.0, abs=0.1)
    assert shape["computed"]["area_sf"] == pytest.approx(32.0, abs=0.1)
    assert shape["origin"]["elevation_revisions"][-1]["reason"].startswith("the tile stops")
    # the turn's change list counts the elevation face's SF, and a pricing message did not ask for it
    changes = turn_ledger.diff(snap0, turn_ledger.snapshot_of(after))
    (ch,) = [c for c in changes if c["kind"] == "quantity"]
    assert ch["tag"] == "WT-1" and ch["unit"] == "SF" and ch["delta"] == pytest.approx(32.0 - rev["sf_before"], abs=0.1)
    (cl,) = turn_ledger.classify([ch], "WT-1 material $4.00/SF")
    assert cl["asked"] == "unrequested"


def test_an_accepted_face_is_not_redrawn_and_a_face_is_withdrawn_only_with_a_reason(elev):
    client, tmp = elev
    _propose_faces(client)
    doc = _doc(tmp)
    kept, pending = doc["shapes"][0], doc["shapes"][-1]
    kept["origin"]["reviewed"] = True
    _save(tmp, doc)
    r = client.post(URL, json={"sheet_id": SHEET, "condition": "WT-1", "propose": True, "reason": "re-read the view",
                               "regions": [{"verts_norm": kept["origin"]["elevation"]["region_verts_norm"],
                                            "replaces": kept["id"]}]}, headers=HDR)
    assert "kept" in r.json()["refused"][0]["why"]
    w = client.post("/api/projects/p1/canvas/agent-shapes/withdraw", json={"shape_ids": [pending["id"]]}, headers=HDR)
    assert w.json()["results"][pending["id"]] == "refused_elevation_face" and "replaces" in w.json()["note"]
    w = client.post("/api/projects/p1/canvas/agent-shapes/withdraw",
                    json={"shape_ids": [pending["id"]], "reason": "the pier is FRP, not tile (legend)"}, headers=HDR)
    assert w.json()["results"][pending["id"]] == "withdrawn"


def test_a_retried_proposal_answers_with_what_it_wrote(elev):
    client, tmp = elev
    found = client.post(URL, json={"sheet_id": SHEET, "condition": "WT-1"}, headers=HDR).json()
    body = {"sheet_id": SHEET, "condition": "WT-1", "propose": True,
            "regions": [{"verts_norm": f["verts_norm"]} for f in found["tags"][0]["field"]["faces"]]}
    hdr = {**HDR, "X-Agent-Operation-ID": "elev-op-1"}
    first = client.post(URL, json=body, headers=hdr).json()
    again = client.post(URL, json=body, headers=hdr).json()
    assert again["replayed"] is True and again["shape_ids"] == first["shape_ids"]
    assert len(_doc(tmp)["shapes"]) == first["proposed"]
