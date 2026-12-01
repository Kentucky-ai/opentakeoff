"""The flood pair on the agent surface — trace_room / detect_rooms endpoints.

Runs the REAL engine conversation end-to-end: FastAPI → engine_cli.mjs
(line-delimited JSON over pipes) → tracevec/detect.js → back. The fixture is a
layered PDF whose annotation ink would bisect the room — the exact trap #225's
layer-aware masking exists to kill — so a correct full-room area is proof the
roles flowed through the whole pipe, not just that a flood ran.

Contract pinned:
- agent-only (403); vector tier only (a scan page answers no_vectors + a note,
  never an error or a fabricated ring);
- trace_room is READ-ONLY and returns quantities on a calibrated sheet;
- detect_rooms finds label-seeded rooms, withholds honestly, and propose:true
  lands standard pencil (origin mcp_agent_v1, reviewed False, label = room no);
- propose without condition_id refuses (422).

Skipped wholesale when node is missing (the endpoints 503 by design then).
"""
import json
import shutil

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import config
import main
import store

pytestmark = pytest.mark.skipif(
    not (shutil.which("node") or __import__("os").path.exists("/opt/homebrew/bin/node")),
    reason="node not on this host — the endpoints 503 by design")

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
PAGE_W, PAGE_H = 200, 100
SHEET = "plan.pdf"
# room (40,20)-(90,70): 50x50 pt; at upp 0.05 → ft_per_pt 0.1 → 5ft x 5ft = 25 SF
UPP = 0.05
ROOM_SF = 25.0


def _make_pdf(path):
    doc = fitz.open()
    walls = doc.add_ocg("A-WALL-FULL", on=True)
    anno = doc.add_ocg("A-ANNO-DIMS", on=True)
    p = doc.new_page(width=PAGE_W, height=PAGE_H)
    p.draw_rect(fitz.Rect(40, 20, 90, 70), color=(0, 0, 0), width=0.96, oc=walls)
    # the trap: wall-weight ANNOTATION ink bisecting the room — heuristics
    # would read it as a wall and halve the room; stated layers drop it
    p.draw_line(fitz.Point(40, 45), fitz.Point(90, 45), width=0.96, oc=anno)
    # a room-number label inside the room (detect's seed source)
    p.insert_text(fitz.Point(60, 32), "101", fontsize=4)
    # page 2: a scan (nothing vectored)
    doc.new_page(width=PAGE_W, height=PAGE_H)
    doc.save(path)
    doc.close()


def _seed_ann(tmp, conditions=()):
    doc = {
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1",
        "sheets": [{"sheet_id": SHEET, "units_per_px": UPP}],
        "conditions": list(conditions) or [{"id": "c1", "finish_tag": "CPT-01"}],
        "shapes": [],
    }
    d = tmp / "p1" / "takeoff_canvas"
    d.mkdir(parents=True, exist_ok=True)
    (d / "annotations.json").write_text(json.dumps(doc))


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    src = tmp_path / "p1" / "source"
    src.mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple"}))
    _make_pdf(src / SHEET)
    _seed_ann(tmp_path)
    c = TestClient(main.app)
    c.cookies.clear()   # the agent calls: agent header only, no human session
    return c, tmp_path


def _trace(client, body, headers=HDR):
    return client.post("/api/projects/p1/canvas/agent-trace-room", json=body, headers=headers)


def _detect(client, body, headers=HDR):
    return client.post("/api/projects/p1/canvas/agent-detect-rooms", json=body, headers=headers)


def test_agent_only(ws):
    client = TestClient(main.app)   # a signed-in manager, no agent token
    assert _trace(client, {"sheet_id": SHEET, "seed_norm": [0.3, 0.3]}, headers={}).status_code == 403
    assert _detect(client, {"sheet_id": SHEET}, headers={}).status_code == 403


def test_trace_room_is_layer_aware_end_to_end(ws):
    client, tmp = ws
    # seed ABOVE the annotation divider: a heuristic mask would trap the flood
    # in the top half (~12.5 SF); the layer-aware mask frees the whole room
    r = _trace(client, {"sheet_id": SHEET, "seed_norm": [0.325, 0.3]})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "ok" and out["source"] == "vector"
    assert out["layered"] is True
    assert out["calibrated"] is True
    assert abs(out["area_sf"] - ROOM_SF) < 2.0, out["area_sf"]
    assert out["perimeter_lf"] > 15
    assert len(out["verts_norm"]) >= 4
    assert "propose_takeoff" in out["next"]
    # READ-ONLY: nothing landed in the doc
    doc = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    assert doc["shapes"] == []


def test_scan_page_answers_no_vectors_with_the_playbook_note(ws):
    client, _ = ws
    r = _trace(client, {"sheet_id": f"{SHEET}#2", "seed_norm": [0.5, 0.5]})
    assert r.status_code == 404 or r.json().get("status") == "no_vectors"
    if r.status_code == 200:
        assert "manual playbook" in r.json()["note"]


def test_detect_rooms_finds_the_labeled_room_and_proposes_pencil(ws):
    client, tmp = ws
    r = _detect(client, {"sheet_id": SHEET})
    assert r.status_code == 200, r.text
    out = r.json()
    assert [rm["room"] for rm in out["rooms"]] == ["101"]
    assert abs(out["rooms"][0]["area_sf"] - ROOM_SF) < 2.0
    assert out["skipped"]["label_count"] == 1

    r = _detect(client, {"sheet_id": SHEET, "propose": True, "condition_id": "c1"})
    out = r.json()
    assert out["proposed"] == 1 and out["pending_review"] is True
    doc = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    (shape,) = doc["shapes"]
    assert shape["label"] == "101" and shape["condition_id"] == "c1"
    o = shape["origin"]
    assert o["method"] == "mcp_agent_v1" and o["actor"] == "agent:mcp" and o["reviewed"] is False


def test_propose_needs_condition_id(ws):
    client, _ = ws
    r = _detect(client, {"sheet_id": SHEET, "propose": True})
    assert r.status_code == 422 and "condition_id" in r.json()["detail"]


def test_unknown_sheet_404(ws):
    client, _ = ws
    assert _trace(client, {"sheet_id": "gone.pdf", "seed_norm": [0.5, 0.5]}).status_code == 404


def _add_labels(tmp, numbers):
    """Rebuild the fixture PDF with extra labeled rooms stacked left of the
    original (each its own walled box so every label traces cleanly)."""
    doc = fitz.open()
    walls = doc.add_ocg("A-WALL-FULL", on=True)
    p = doc.new_page(width=PAGE_W, height=PAGE_H)
    p.draw_rect(fitz.Rect(40, 20, 90, 70), color=(0, 0, 0), width=0.96, oc=walls)
    p.insert_text(fitz.Point(60, 32), "101", fontsize=4)
    x = 95
    for n in numbers:
        # 30x50 pt = 3ft x 5ft = 15 SF at UPP — comfortably over the 5 SF floor
        p.draw_rect(fitz.Rect(x, 20, x + 30, 70), color=(0, 0, 0), width=0.96, oc=walls)
        p.insert_text(fitz.Point(x + 8, 40), n, fontsize=4)
        x += 34
    doc.save(tmp / "p1" / "source" / SHEET)
    doc.close()


def test_detect_rooms_filter_and_unmatched(ws):
    """The 'detect the bathrooms' pattern: pass the numbers you mean; a number
    with no label comes back in `unmatched` — named, never guessed."""
    client, tmp = ws
    _add_labels(tmp, ["102"])
    r = _detect(client, {"sheet_id": SHEET, "rooms": ["102", "999"]})
    out = r.json()
    assert [rm["room"] for rm in out["rooms"]] == ["102"]
    assert out["unmatched"] == ["999"]
    assert "remaining" not in out


def test_detect_rooms_cap_paginates_with_remaining(ws):
    """A detect turn must FIT THE CHAT LOOP (a long sheet once ran past the proxy timeout):
    labels past max_rooms come back in `remaining`, and `next` says how to
    continue — nothing runs unbounded, nothing is silently skipped."""
    client, tmp = ws
    _add_labels(tmp, ["102", "103"])
    r = _detect(client, {"sheet_id": SHEET, "max_rooms": 2})
    out = r.json()
    assert len(out["rooms"]) == 2
    assert len(out["remaining"]) == 1
    assert "re-call with rooms=" in out["next"]
    assert out["skipped"]["label_count"] == 3
    # the continuation call picks up exactly the remainder
    r = _detect(client, {"sheet_id": SHEET, "rooms": out["remaining"]})
    out2 = r.json()
    assert [rm["room"] for rm in out2["rooms"]] == out["remaining"]


def test_detect_rooms_propose_does_not_double_charge_a_hosted_workspace(ws, monkeypatch):
    """A metered (gateway) workspace: detect_rooms propose:true lands its pencil and is charged
    like every other AI takeoff route, through the prepare/charge/commit path (#103), instead of
    reaching the locked write seam unadmitted (503 meter_admission_required)."""
    import fake_control_plane as fcp
    fcp.install(monkeypatch)
    client, tmp = ws
    r = _detect(client, {"sheet_id": SHEET, "propose": True, "condition_id": "c1"})
    assert r.status_code == 200, r.text
    assert r.json()["proposed"] == 1
    doc = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    assert len(doc["shapes"]) == 1
    assert not [e for e in fcp.STATE["log"] if e["path"].startswith("/v1/tenant/sheets")], "committing a result must not charge credits again"


def test_box_retry_seed_evidence_is_visible_in_candidate_note_without_changing_geometry(ws,monkeypatch):
    client,root=ws
    ring=[[.2,.2],[.4,.2],[.4,.4],[.2,.4]]
    monkeypatch.setattr(main,'_wall_trace',lambda *a,**k:{'status':'ok','verts_norm':ring,
        'boundary_retry_seeds':[{'side':'left','source_endpoint':.38,'seed_norm':[.3,.395]}]})
    body=main.AgentTraceRoomBody(sheet_id=SHEET,seed_norm=[.3,.3],engine='boxes')
    result=main._trace_room_geometry(root/'p1'/'source',body,{},UPP,(PAGE_W,PAGE_H),None)
    assert result['verts_norm']==ring
    assert result['boundary_retry_seeds'][0]['seed_norm']==[.3,.395]
    assert 'Unverified rectangle' in result['note'] and '[0.3, 0.395]' in result['note']
    assert 'do not infer a larger room' in result['note']


@pytest.mark.parametrize("route,body", [
    ("agent-trace-room", {"sheet_id": SHEET, "seed_norm": [0.325, 0.3]}),
    ("agent-detect-rooms", {"sheet_id": SHEET}),
])
def test_a_slow_trace_does_not_stall_the_workspace(ws, monkeypatch, route, body):
    """The tracers block for tens of seconds on a dense sheet. They run on a worker
    thread: on the event loop one whole-sheet detect held /api/health for 100 s+."""
    import asyncio
    import time

    import httpx

    real = main._engine_conversation

    def slow(*a, **k):
        time.sleep(1.5)
        return real(*a, **k)

    monkeypatch.setattr(main, "_engine_conversation", slow)
    # Room detection now runs through the bounded analysis runner; slow that path too.
    import bounded_analysis
    real_run = bounded_analysis.run

    def slow_run(*a, **k):
        time.sleep(1.5)
        return real_run(*a, **k)

    monkeypatch.setattr(bounded_analysis, "run", slow_run)

    async def go():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            done = {}

            async def call(name, coro):
                r = await coro
                done[name] = time.monotonic()
                return r.status_code

            t0 = time.monotonic()
            trace = asyncio.create_task(call("trace", c.post(f"/api/projects/p1/canvas/{route}", json=body, headers=HDR)))
            await asyncio.sleep(0)       # let the trace request start first
            health = await call("health", c.get("/api/health"))
            traced = await trace
        return health, traced, done["health"] - t0, done["trace"] - t0

    health, traced, health_s, trace_s = asyncio.run(go())
    assert health == 200 and traced == 200
    assert health_s < 1.0 < trace_s, f"/api/health answered at {health_s:.2f}s, the trace at {trace_s:.2f}s"
