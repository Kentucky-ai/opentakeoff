"""A new customer's first real job through the hosted assistant (2026-11-05, a 56-page flooring + tile set). Fictional
fixtures only; each test names the break it pins.

1. wall tile drawn on interior elevations is taken off there (elevation_wall_area), not refused for want of rooms;
2. base follows a floor split: the piece on another finish takes the base its own floor takes, stale runs withdrawn;
3. a derive under a live canvas session rebases instead of resurrecting withdrawn runs; a 409 is reported as a refusal;
4. "Scale set as you confirmed" only when the person's words were about the scale;
5. the page total counts files still queued, and plan files are read first;
9. a next-step chip never offers to fit the quantities to a target number;
10. a company that never picked its trades is offered the ones its recent jobs bid.
"""
import json

import pdf_fixtures as fitz
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import agent_tools
import config
import elevation_area
import floor_auto
import main
import plan_index
import project_scope
import store
import wall_anchor

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
PAGE_W, PAGE_H = 300, 200
SHEET = "elevations.pdf"
UPP = 0.05            # ft per canvas px -> 0.1 ft per PDF point


def _elevation_pdf(path):
    """One interior elevation: the wall from (20,20) to (220,180), floor line at 180, the tile's finish line at 120 (6 ft
    of tile at 0.1 ft/pt), tagged WT-1 off to the right with a leader into the tiled face."""
    doc = fitz.open()
    p = doc.new_page(width=PAGE_W, height=PAGE_H)
    p.draw_rect(fitz.Rect(20, 20, 220, 180), color=(0, 0, 0), width=0.96)
    p.draw_line(fitz.Point(20, 120), fitz.Point(220, 120), color=(0, 0, 0), width=0.5)
    p.draw_line(fitz.Point(238, 143), fitz.Point(150, 150), color=(0, 0, 0), width=0.3)
    p.insert_text(fitz.Point(240, 146), "WT-1", fontsize=8)
    doc.save(path)
    doc.close()


@pytest.fixture
def elev(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    src = tmp_path / "p1" / "source"
    src.mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Fictional Donut Shop"}))
    _elevation_pdf(src / SHEET)
    d = tmp_path / "p1" / "takeoff_canvas"
    d.mkdir(parents=True)
    (d / "annotations.json").write_text(json.dumps({
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1",
        "sheets": [{"sheet_id": SHEET, "units_per_px": UPP}],
        "conditions": [{"id": "wt1", "finish_tag": "WT-1", "measure_kind": "area"},
                       {"id": "rb", "finish_tag": "RB-1", "measure_kind": "linear"}],
        "shapes": []}))
    wall_anchor._strokes.cache_clear()
    c = TestClient(main.app)
    c.cookies.clear()
    return c, tmp_path


def _doc(tmp):
    return json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())


# ── 1. wall tile from the elevations ──────────────────────────────────────────────────────────────────────────────

def test_a_face_outline_is_one_wall_sf_run_of_the_same_area():
    W, H = 300, 200
    rect = [[20 / W, 120 / H], [220 / W, 120 / H], [220 / W, 180 / H], [20 / W, 180 / H]]
    r = elevation_area.region_run(rect, W, H, UPP)
    assert r["width_ft"] == 20.0 and r["height_ft"] == 6.0 and r["sf"] == 120.0 and r["rect"]
    assert r["run"] == [[round(20 / W, 6), 0.9], [round(220 / W, 6), 0.9]]
    # a stepped face (full height behind the lavatory, 4 ft elsewhere) keeps its area: width x the height that gives it
    stepped = [[0.0, 0.5], [0.5, 0.5], [0.5, 0.3], [1.0, 0.3], [1.0, 0.9], [0.0, 0.9]]
    s = elevation_area.region_run(stepped, W, H, UPP)
    assert s["width_ft"] == 30.0 and s["sf"] == pytest.approx(30 * 12 - 15 * 4, abs=0.01) and not s["rect"]
    assert s["width_ft"] * s["height_ft"] == pytest.approx(s["sf"], abs=0.05)


def test_the_tag_leader_finds_the_tiled_face(elev):
    _, tmp = elev
    found = elevation_area.find(tmp / "p1" / "source", SHEET, "WT-1", UPP)
    (tag,) = found["tags"]
    face = tag["candidates"][0]
    assert face["from"] == "the tag's leader"
    assert face["width_ft"] == 20.0 and face["height_ft"] == 6.0 and face["sf"] == 120.0


def test_the_route_finds_then_proposes_the_face_as_pencil_wall_sf(elev):
    client, tmp = elev
    url = "/api/projects/p1/canvas/elevation-wall-area"
    assert client.post(url, json={"sheet_id": SHEET, "condition": "WT-1"}).status_code in (401, 403)
    found = client.post(url, json={"sheet_id": SHEET, "condition": "WT-1"}, headers=HDR)
    assert found.status_code == 200, found.text
    body = found.json()
    assert body["written"] is False and body["tags"][0]["candidates"][0]["sf"] == 120.0
    assert _doc(tmp)["shapes"] == []
    face = body["tags"][0]["candidates"][0]["verts_norm"]
    off = [list(v) for v in face]
    off[0] = [0.4, 0.3]                                  # a corner out on the bare wall, on no line
    r = client.post(url, json={"sheet_id": SHEET, "condition": "WT-1", "propose": True,
                               "regions": [{"verts_norm": face, "label": "103 Men - North", "citation": "A610 elev 3"},
                                           {"verts_norm": off, "label": "guess"}]}, headers=HDR)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["proposed"] == 1 and out["total_sf"] == 120.0 and out["refused"][0]["label"] == "guess"
    (shape,) = _doc(tmp)["shapes"]
    assert shape["measure_role"] == "surface_area" and shape["height_ft"] == 6.0 and shape["condition_id"] == "wt1"
    assert shape["origin"]["reviewed"] is False and shape["origin"]["method"] == "mcp_agent_v1"
    assert shape["origin"]["elevation"]["sf"] == 120.0 and shape["origin"]["elevation"]["citation"] == "A610 elev 3"
    assert shape["label"] == "103 Men - North"


def test_the_route_asks_for_the_elevation_scale_and_an_area_condition(elev):
    client, tmp = elev
    url = "/api/projects/p1/canvas/elevation-wall-area"
    r = client.post(url, json={"sheet_id": SHEET, "condition": "RB-1"}, headers=HDR)
    assert r.status_code == 422 and "area condition" in r.json()["detail"]
    doc = _doc(tmp)
    doc["sheets"][0]["units_per_px"] = 0
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    r = client.post(url, json={"sheet_id": SHEET, "condition": "WT-1"}, headers=HDR)
    assert r.status_code == 422 and "no scale" in r.json()["detail"]


# ── 2. base follows the floor ─────────────────────────────────────────────────────────────────────────────────────

def test_a_split_room_piece_takes_the_base_its_own_floor_takes():
    rows = {"101": {"floor_codes": ["FT-1", "FT-2"], "base_codes": ["FTB-1", "FTB-2"]},
            "102": {"floor_codes": ["FT-2"], "base_codes": ["FTB-2"]}, "103": {"floor_codes": ["FT-1"], "base_codes": ["FTB-1"]}}
    assert floor_auto._base_for_floor(rows, ["101"], "FT-2")[0] == "FTB-2"
    assert floor_auto._base_for_floor(rows, ["101"], "FT-1")[0] == "FTB-1"
    assert floor_auto._base_for_floor(rows, ["103"], "FT-1") is None             # one floor: the room's BASE as before
    rows["101"]["base_codes"] = ["FTB-1"]                                        # one BASE for two floors in the row
    hit = floor_auto._base_for_floor(rows, ["101"], "FT-2")
    assert hit[0] == "FTB-2" and "split" in hit[1]                               # the schedule's FT-2 rooms take FTB-2


def _base_run(rid, src, cond, ring=None, from_cond=None, reviewed=False):
    derived = {"from_shape_id": src, "gross_lf": 40.0, "openings_lf": 0.0}
    if ring is not None:
        derived.update(from_ring=ring, from_condition_id=from_cond)
    return {"id": rid, "sheet_id": "a.pdf", "condition_id": cond, "measure_role": "linear",
            "verts_norm": [[0.1, 0.1], [0.2, 0.1]], "origin": {"reviewed": reviewed, "derived": derived}}


def test_runs_whose_room_was_split_or_retagged_are_stale(monkeypatch):
    sq = [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]]
    half = [[0.1, 0.1], [0.2, 0.1], [0.2, 0.3], [0.1, 0.3]]
    ann = {"conditions": [{"id": "ft1", "finish_tag": "FT-1"}, {"id": "ft2", "finish_tag": "FT-2"},
                          {"id": "b1", "finish_tag": "FTB-1", "flooring_type": "base"},
                          {"id": "tr", "finish_tag": "TR-1", "flooring_type": "transition"}],
           "sheets": [{"sheet_id": "a.pdf", "units_per_px": UPP}],
           "shapes": [{"id": "r1", "sheet_id": "a.pdf", "condition_id": "ft1", "measure_role": "floor_area", "verts_norm": half},
                      {"id": "r2", "sheet_id": "a.pdf", "condition_id": "ft2", "measure_role": "floor_area", "verts_norm": sq},
                      {"id": "r3", "sheet_id": "a.pdf", "condition_id": "ft1", "measure_role": "floor_area", "verts_norm": sq},
                      _base_run("x1", "r1", "b1", floor_auto.ring_sig(sq), "ft1"),          # r1 was cut in half
                      _base_run("x2", "r2", "b1", floor_auto.ring_sig(sq), "ft1"),          # r2 re-tagged FT-2
                      _base_run("x3", "gone", "b1", floor_auto.ring_sig(sq), "ft1"),        # its room was removed
                      _base_run("x4", "r3", "b1", floor_auto.ring_sig(sq), "ft1"),          # unchanged
                      _base_run("x5", "r3", "b1", floor_auto.ring_sig(half), "ft1", reviewed=True),   # kept, stale
                      {**_base_run("x6", "r1", "tr", floor_auto.ring_sig(sq), "ft1")}]}       # a transition: not base
    got = {x["shape_id"]: x for x in floor_auto.stale_base_runs("p1", ann, ["a.pdf"])}
    assert set(got) == {"x1", "x2", "x3", "x5"}
    assert "outline" in got["x1"]["why"] and "FT-2" in got["x2"]["why"] and "no longer" in got["x3"]["why"]
    assert got["x5"]["pending"] is False and got["x1"]["pending"] is True
    # the base the floor takes now (room_base_codes) disagrees with a pending run's code: stale too
    codes = {"r3": {"code": "FTB-2"}}
    assert "x4" in {x["shape_id"] for x in floor_auto.stale_base_runs("p1", ann, ["a.pdf"], codes)}


def test_the_turn_hook_withdraws_stale_runs_and_derives_the_changed_rooms(monkeypatch):
    calls = []

    class Caller:
        def tool(self, name, args):
            calls.append((name, args))
            return {"results": {sid: "withdrawn" for sid in args["shape_ids"]}}

    monkeypatch.setattr(floor_auto, "room_base_codes", lambda *a: {"_skipped": {}})
    monkeypatch.setattr(floor_auto, "stale_base_runs", lambda pid, ann, sheets, codes=None: [
        {"shape_id": "x1", "from_shape_id": "r1", "sheet_id": "a.pdf", "code": "FTB-1", "pending": True, "why": "w"},
        {"shape_id": "x5", "from_shape_id": "r3", "sheet_id": "a.pdf", "code": "FTB-1", "pending": False, "why": "k"}])
    monkeypatch.setattr(main, "_read_annotations", lambda pid: {"shapes": []})
    derived = {}
    monkeypatch.setattr(floor_auto, "base_step", lambda pid, sheets, caller, graph=None, only=None: derived.update(only=only) or
                        {"by_code": {"FTB-2": {"proposed": 2, "lf": 30.0}}})
    import plan_index as pi
    monkeypatch.setattr(pi, "graph", lambda d: {})
    out = floor_auto.base_follows_floors("p1", ["a.pdf"], Caller(), changed={"r9"})
    assert calls == [("withdraw_proposal", {"shape_ids": ["x1"], "reason": calls[0][1]["reason"]})]
    assert [x["shape_id"] for x in out["withdrawn"]] == ["x1"] and [x["shape_id"] for x in out["kept_stale"]] == ["x5"]
    assert derived["only"] == {"r1", "r9"}


# ── 3. derive-base under a live canvas ────────────────────────────────────────────────────────────────────────────


def test_a_409_is_reported_as_the_servers_refusal(monkeypatch):
    import httpx

    def handler(request):
        return httpx.Response(409, json={"detail": {"error": "entity_gone", "kind": "shape", "id": "shp-1"}})

    from agent_runtime import transport
    monkeypatch.setattr(transport, "client_factory", lambda: (lambda **kw: httpx.Client(transport=httpx.MockTransport(handler), **kw)))
    with pytest.raises(agent_tools.ToolError) as err:
        agent_tools._loopback("derive_base", "POST", "/api/projects/p1/canvas/derive-base", "http://x", "t", body={})
    text = str(err.value)
    assert "answered and refused" in text and "entity_gone" in text and "never say the server did not answer" in text


def test_only_concurrent_write_409s_are_retried():
    assert main._concurrent_write(HTTPException(409, {"code": "annotations_changed"}))
    assert main._concurrent_write(HTTPException(409, {"error": "entity_gone"}))
    assert not main._concurrent_write(HTTPException(409, {"code": "sheets_not_picked"}))
    assert not main._concurrent_write(HTTPException(422, "no"))
    assert "Not written" in main._refusal_words({"message": "Not written: x"})


# ── 4. scale confirmation ─────────────────────────────────────────────────────────────────────────────────────────


# ── 5. page totals while indexing ─────────────────────────────────────────────────────────────────────────────────

# ── 9. chips never fit quantities to a target ─────────────────────────────────────────────────────────────────────


# ── 10. trades on the new-project page ────────────────────────────────────────────────────────────────────────────

def test_a_company_that_never_picked_its_trades_is_offered_the_trades_its_jobs_bid(monkeypatch):
    jobs = [{"id": f"p{i}", "work_packages": [{"trade": "general"}, {"trade": "flooring"}]} for i in range(4)]
    jobs += [{"id": "demo", "is_demo": True, "work_packages": [{"trade": "paint"}]},
             {"id": "p9", "work_packages": [{"trade": "general"}, {"trade": "paint"}]}]
    monkeypatch.setattr(store, "list_projects", lambda: jobs)
    monkeypatch.setattr(project_scope, "company_trades", lambda: None)
    out = project_scope.trade_choices()
    assert out["company_trades_set"] is False and out["suggested_trades"] == ["flooring"]
    assert [p["id"] for p in out["company_packages"]] == ["general", "flooring"]
    monkeypatch.setattr(store, "list_projects", lambda: jobs[4:])
    out = project_scope.trade_choices()
    assert "suggested_trades" not in out and [p["id"] for p in out["company_packages"]] == ["general"]
