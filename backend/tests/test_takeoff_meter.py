"""The annotations write seam (main._write_annotations → metering.check_write).

Takeoff is never metered in this app, but the seam still enforces the turn's picked sheets for AI writes. This file
pins that the seam is the only way into the annotations doc, that every route reaching it is classified, and that an
AI turn writes only to the sheets in its run while a person's own canvas work is never restricted.
"""
import inspect
import json
import re
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import agent_tokens
import config
import main
import metering
import store

TOKEN = "test-agent-token"
SERVICE = "test-service-bearer-token-0000"
HDR = {"X-Spline-Agent-Token": TOKEN}
RING = [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3], [0.1, 0.3]]


def _pdf_bytes(pages: int = 20) -> bytes:
    # reportlab (BSD-3, a runtime dependency) rather than the AGPL library being removed
    import io

    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(1224, 792))
    for _ in range(pages):
        c.showPage()
    c.save()
    return buf.getvalue()


PDF = _pdf_bytes()

# ── 1. classification ────────────────────────────────────────────────────────

# Routes whose handler can write the annotations doc. "ai_takeoff": an AI principal lands
# takeoff geometry on a page through it — metered (several are exercised below).
# "no_new_geometry": it writes the doc but never adds or moves a shape, so the seam sees
# nothing to count. "human": a person's own canvas work or a sample project — never counted
# (the seam only charges AI principals). "exempt": restores work that already exists, under
# metering.exempt().
ANNOTATION_WRITE_ROUTES = {
    ("POST", "/api/projects/{project_id}/canvas/agent-shapes"): "ai_takeoff",
    ("POST", "/api/projects/{project_id}/canvas/agent-shapes-from-walls"): "ai_takeoff",
    ("POST", "/api/projects/{project_id}/canvas/elevation-wall-area"): "ai_takeoff",
    ("POST", "/api/projects/{project_id}/canvas/agent-shapes/revise"): "ai_takeoff",
    ("POST", "/api/projects/{project_id}/canvas/agent-shapes/correct"): "ai_takeoff",
    ("POST", "/api/projects/{project_id}/canvas/agent-detect-rooms"): "ai_takeoff",
    ("POST", "/api/projects/{project_id}/canvas/agent-symbol-count"): "ai_takeoff",
    ("POST", "/api/projects/{project_id}/canvas/trace-line"): "ai_takeoff",
    ("POST", "/api/projects/{project_id}/canvas/trace-open-area"): "ai_takeoff",     # through the agent-shapes path
    ("POST", "/api/projects/{project_id}/canvas/detect-pours"): "ai_takeoff",        # through the agent-shapes path
    ("POST", "/api/projects/{project_id}/canvas/derive-base"): "ai_takeoff",
    # the model seeded from the canvas takeoff (main.seed_model_from_canvas) when an export or build_estimate finds none:
    # it stamps the committed quantities back on the conditions, and adds no geometry
    ("GET", "/api/projects/{project_id}/bidsheet"): "no_new_geometry",
    ("GET", "/api/projects/{project_id}/condition-report"): "no_new_geometry",
    ("GET", "/api/projects/{project_id}/proposal"): "no_new_geometry",
    ("POST", "/api/projects/{project_id}/estimate"): "no_new_geometry",
    ("POST", "/api/projects/{project_id}/edit"): "no_new_geometry",          # an inclusion typed before the first send
    ("POST", "/api/projects/{project_id}/canvas/derive-transitions"): "ai_takeoff",
    ("POST", "/api/projects/{project_id}/canvas/plan-finishes"): "ai_takeoff",
    ("POST", "/api/projects/{project_id}/canvas/agent-candidates/propose"): "ai_takeoff",   # through _append_agent_shapes
    ("POST", "/api/projects/{project_id}/canvas/agent-candidates/propose-analysis"): "ai_takeoff",   # a sweep's handle, through _append_agent_shapes
    ("POST", "/api/projects/{project_id}/canvas/count-takeoff"): "ai_takeoff",
    ("POST", "/api/projects/{project_id}/canvas/trade-takeoff"): "ai_takeoff",              # through _append_agent_shapes
    ("POST", "/api/projects/{project_id}/canvas/wall-finish-takeoff"): "ai_takeoff",
    ("POST", "/api/projects/{project_id}/canvas/ceiling-takeoff"): "ai_takeoff",
    ("POST", "/api/projects/{project_id}/canvas/painter-trim-takeoff"): "ai_takeoff",     # through _append_agent_shapes        # through _append_agent_shapes              # through _append_agent_shapes
    ("POST", "/api/projects/{project_id}/canvas/doors-windows-takeoff"): "ai_takeoff",       # through _append_agent_shapes
    ("POST", "/api/projects/{project_id}/canvas/find-doors"): "ai_takeoff",                  # the door detector, pencil
    ("POST", "/api/projects/{project_id}/canvas/agent-condition-trade"): "no_takeoff",       # moves a condition, adds none
    ("POST", "/api/projects/{project_id}/canvas/condition-height"): "no_takeoff",           # sets a condition height, adds none
    ("POST", "/api/projects/{project_id}/canvas/framing-takeoff"): "ai_takeoff",            # through _append_agent_shapes
    ("POST", "/api/projects/{project_id}/canvas/roof-takeoff"): "ai_takeoff",               # through _append_agent_shapes
    ("POST", "/api/projects/{project_id}/canvas/floor-takeoff"): "ai_takeoff",              # through _append_agent_shapes
    ("POST", "/api/projects/{project_id}/canvas/trace-open-area"): "ai_takeoff",            # through _append_agent_shapes
    ("POST", "/api/projects/{project_id}/canvas/detect-pours"): "ai_takeoff",               # through _append_agent_shapes
    ("POST", "/api/projects/{project_id}/canvas/agent-open-sheet"): "no_new_geometry",          # registers the sheet only
    ("POST", "/api/projects/{project_id}/canvas/confirm-scale"): "no_new_geometry",             # a person's scale only
    ("POST", "/api/projects/{project_id}/canvas/agent-scale"): "no_new_geometry",               # an agent's unconfirmed scale only
    ("POST", "/api/projects/{project_id}/canvas/auto-scales"): "no_new_geometry",               # printed scales applied, no shapes
    ("PUT", "/api/projects/{project_id}/canvas/annotations"): "ai_takeoff",   # agent/service whole-doc PUT; a person's autosave is never charged
    ("POST", "/api/projects/{project_id}/canvas/agent-shapes/withdraw"): "no_new_geometry",
    ("POST", "/api/projects/{project_id}/canvas/agent-candidates/analyze/{tool}"): "no_new_geometry",   # stores candidates only
    ("POST", "/api/projects/{project_id}/canvas/floor-model/start"): "no_new_geometry",            # stores the job record only
    ("POST", "/api/projects/{project_id}/canvas/agent-candidates/combine"): "no_new_geometry",      # stores candidates only
    ("GET", "/api/projects/{project_id}/canvas/floor-model/{job_id}"): "no_new_geometry",           # stores candidates only
    ("GET", "/api/projects/{project_id}/canvas/floor-model-open-areas"): "no_new_geometry",         # stores candidates only
    ("POST", "/api/projects/{project_id}/canvas/floor-model/{job_id}/click"): "no_new_geometry",    # stores candidates only
    ("POST", "/api/projects/{project_id}/canvas/agent-markups"): "no_new_geometry",
    ("POST", "/api/projects/{project_id}/canvas/agent-markups/link"): "no_new_geometry",
    ("POST", "/api/projects/{project_id}/canvas/agent-markups/edit"): "no_new_geometry",     # a note's text only
    ("POST", "/api/projects/{project_id}/canvas/agent-one-click"): "no_new_geometry",       # reads; the ring lands through agent-shapes
    ("POST", "/api/projects/{project_id}/canvas/agent-verdicts"): "no_new_geometry",
    ("POST", "/api/projects/{project_id}/canvas/agent-verdicts/withdraw"): "no_new_geometry",
    ("POST", "/api/projects/{project_id}/canvas/propose-condition-edit"): "no_new_geometry",
    ("POST", "/api/projects/{project_id}/canvas/propose-condition-edit/withdraw"): "no_new_geometry",
    ("POST", "/api/projects/{project_id}/canvas/roll-setup"): "no_new_geometry",
    ("POST", "/api/projects/{project_id}/canvas/set-multiplier"): "no_new_geometry",
    ("POST", "/api/projects/{project_id}/canvas/add-condition"): "no_new_geometry",
    ("POST", "/api/projects/{project_id}/canvas/duplicate-condition"): "no_new_geometry",
    ("POST", "/api/projects/{project_id}/canvas/split-condition"): "no_new_geometry",
    ("POST", "/api/projects/{project_id}/canvas/remove-condition"): "no_new_geometry",
    ("PUT", "/api/projects/{project_id}/canvas/agent-correction-permission"): "no_new_geometry",
    ("POST", "/api/projects/{project_id}/scope/merge"): "no_new_geometry",
    ("POST", "/api/projects/{project_id}/canvas/commit"): "human",
    ("POST", "/api/projects/{project_id}/sheets/void"): "human",     # re-sends the takeoff to the estimate (agents are refused 403)
    ("POST", "/api/demo/reset"): "human",
    ("POST", "/api/projects/import-archive"): "exempt",
    # oss_import.py: open-source projects (.otkx / .otk / .takeoff.json / folder) land as they were, no AI takeoff
    ("POST", "/api/project-import/commit"): "exempt",
    ("POST", "/api/projects/{project_id}/import/restore-held"): "exempt",
}

EXEMPT_REASONS = {"archive import"}


def _main_functions() -> dict[str, str]:
    out = {}
    for name, obj in vars(main).items():
        if inspect.isfunction(obj) and obj.__module__ == "main":
            try:
                out[name] = inspect.getsource(obj)
            except (OSError, TypeError):
                pass
    return out


def _writers(funcs: dict[str, str]) -> set[str]:
    """main's functions that reach _write_annotations, transitively."""
    w = {n for n, src in funcs.items() if "_write_annotations(" in src and n != "_write_annotations"}
    grew = True
    while grew:
        grew = False
        for n, src in funcs.items():
            if n in w or n == "_write_annotations":
                continue
            if any(re.search(rf"\b{re.escape(x)}\b", src) for x in w):
                w.add(n)
                grew = True
    return w


def test_every_annotations_write_route_is_classified():
    funcs = _main_functions()
    writers = _writers(funcs)
    found = set()
    for r in main.app.routes:
        if not isinstance(r, APIRoute):
            continue
        ep = r.endpoint
        try:
            src = inspect.getsource(ep)
        except (OSError, TypeError):
            src = ""
        hit = ep.__name__ in writers if ep.__module__ == "main" else "_write_annotations(" in src
        # the import service (oss_import.py) writes through main._write_annotations from its own module
        hit = hit or any(f"oss_import.{name}(" in src for name in ("commit", "restore_held"))
        if hit:
            found |= {(m, r.path) for m in r.methods - {"HEAD"}}
    assert len(found) > 15, "route walk found suspiciously few annotation writers"
    new = found - set(ANNOTATION_WRITE_ROUTES)
    assert not new, ("these routes write the annotations doc and are not classified for the takeoff-sheet "
                     f"meter: {sorted(new)} — add each to ANNOTATION_WRITE_ROUTES (does an AI land takeoff "
                     "through it?)")
    gone = set(ANNOTATION_WRITE_ROUTES) - found
    assert not gone, f"classified routes that no longer write the doc: {sorted(gone)}"


def test_the_write_seam_is_the_only_way_into_the_annotations_doc():
    """Only _write_annotations writes the doc file, and only it calls the meter."""
    funcs = _main_functions()
    seam = funcs["_write_annotations"]
    assert "metering.check_write(" in seam
    # the meter check comes before the write (the atomic temp-file-then-rename writer: workspace.atomic_write)
    assert seam.index("metering.check_write(") < seam.index("atomic_write(")
    for name, src in funcs.items():
        if name == "_write_annotations":
            continue
        assert '"annotations.json"' not in src or name == "_ann_path", name
    backend = Path(main.__file__).parent
    direct = sorted(str(p.relative_to(backend)) for p in backend.rglob("*.py")
                    if ".venv" not in p.parts and "tests" not in p.parts and p.name != "main.py"
                    and '"annotations.json"' in p.read_text() and "write_text(" in p.read_text())
    # the guided tour writes its fixed sample takeoff directly (no AI, no person's plans); the public
    # demo (sandbox.py) re-points a visitor's copy of the operator's demo takeoff at the copy (no AI);
    # learning.py only READS the doc (it no longer writes any file)
    assert direct == ["modules/demo_tour.py"], direct
    assert "ann_path.write" not in (backend / "learning.py").read_text()


def test_exemptions_are_named():
    backend = Path(main.__file__).parent
    reasons = set()
    for p in backend.rglob("*.py"):
        if ".venv" in p.parts or "tests" in p.parts or p.name == "metering.py":
            continue
        reasons |= set(re.findall(r'metering\.exempt\("([^"]+)"\)', p.read_text()))
    assert reasons == EXEMPT_REASONS


# ── 2./3. behaviour ──────────────────────────────────────────────────────────

def _doc(shapes=()):
    return {"schema": "spline.takeoff_canvas.v1", "project_id": "p1",
            "sheets": [{"sheet_id": "plan.pdf#16", "units_per_px": 0.05},
                       {"sheet_id": "plan.pdf#17", "units_per_px": 0.05},
                       {"sheet_id": "plan.pdf#18", "units_per_px": 0.05}],
            "conditions": [{"id": "c1", "finish_tag": "CPT-01", "flooring_type": "carpet"},
                           {"id": "c2", "finish_tag": "RB-1", "flooring_type": "base"}],
            "shapes": list(shapes)}


def _read_doc(tmp):
    return json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    monkeypatch.setattr(config, "AUTH_TOKEN", SERVICE)
    # personal and turn tokens re-read the tenant's seats on every call
    import otp_users
    from conftest import TEST_ROSTER
    monkeypatch.setattr(otp_users, "roster", lambda: dict(TEST_ROSTER))
    (tmp_path / "p1" / "source").mkdir(parents=True)
    (tmp_path / "p1" / "source" / "plan.pdf").write_bytes(PDF)
    import hashlib
    sha = hashlib.sha256(PDF).hexdigest()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({
        "id": "p1", "name": "Maple Clinic",
        "source_files": [{"name": "plan.pdf", "bytes": len(PDF), "sha256": sha}]}))
    d = tmp_path / "p1" / "takeoff_canvas"
    d.mkdir()
    (d / "annotations.json").write_text(json.dumps(_doc()))
    c = TestClient(main.app)
    c.cookies.clear()
    return c, tmp_path, sha


def _shape(sheet="plan.pdf#16", **kw):
    return {"sheet_id": sheet, "condition_id": "c1", "verts_norm": RING, **kw}


def _propose(c, shapes, headers=HDR):
    return c.post("/api/projects/p1/canvas/agent-shapes", json={"shapes": shapes}, headers=headers)


def _put(c, doc, headers):
    rev = c.get("/api/projects/p1/canvas/annotations", headers=headers).json()["rev"]
    return c.put("/api/projects/p1/canvas/annotations", json={**doc, "base_rev": rev}, headers=headers)


def test_an_agent_or_service_whole_doc_put_is_metered(ws):
    c, tmp, _ = ws
    shape = {"id": "shp-x", "gid": "g", "measure_role": "floor_area", **_shape()}
    for hdr in (HDR, {"Authorization": f"Bearer {SERVICE}"}):
        r = _put(c, _doc([shape]), hdr)
        assert r.status_code == 200, r.text
    assert len(_read_doc(tmp)["shapes"]) == 1


def test_a_person_drawing_on_the_canvas_is_never_charged(ws):
    _, tmp, _ = ws
    human = TestClient(main.app)       # signed in as the test manager (conftest)
    shape = {"id": "shp-h", "gid": "g", "measure_role": "floor_area", **_shape()}
    r = _put(human, _doc([shape]), {})
    assert r.status_code == 200, r.text
    assert len(_read_doc(tmp)["shapes"]) == 1


def test_revise_and_derive_land_through_the_meter(ws):
    c, tmp, _ = ws
    assert _propose(c, [_shape("plan.pdf#16")]).status_code == 200
    sid = _read_doc(tmp)["shapes"][0]["id"]
    moved = [[0.12, 0.1], [0.4, 0.1], [0.4, 0.3], [0.12, 0.3]]
    r = c.post("/api/projects/p1/canvas/agent-shapes/revise", json={"shape_id": sid, "verts_norm": moved},
               headers=HDR)
    assert r.status_code == 200, r.text
    # an accepted room on an uncounted page, base derived from it with the allowance used up
    doc = _read_doc(tmp)
    doc["shapes"].append({"id": "room-17", "gid": "g17", "sheet_id": "plan.pdf#17", "condition_id": "c1",
                          "measure_role": "floor_area", "verts_norm": RING,
                          "computed": {"area_sf": 60.0, "perimeter_lf": 26.0}})
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    r = c.post("/api/projects/p1/canvas/derive-base",
               json={"source_condition": "c1", "condition": "c2", "propose": True}, headers=HDR)
    assert r.status_code == 200, r.text
    assert {sid, "room-17"}.issubset({s["id"] for s in _read_doc(tmp)["shapes"]})


# ── the sheet picker, enforced server side ───────────────────────────────────

def test_a_turn_writes_only_to_its_picked_sheets(ws):
    c, tmp, _ = ws
    tok = agent_tokens.mint_turn("Pat Manager", sheets=["plan.pdf#16"])
    hdr = {"X-Spline-Agent-Token": tok}
    r = _propose(c, [_shape("plan.pdf#17")], headers=hdr)
    assert r.status_code == 403
    d = r.json()["detail"]
    assert d["code"] == "sheet_not_picked" and d["sheets"] == ["plan.pdf#17"]
    assert "open_sheet" in d["message"] and "Sheets button" not in d["message"]
    assert _propose(c, [_shape("plan.pdf#16")], headers=hdr).status_code == 200
    assert len(_read_doc(tmp)["shapes"]) == 1


def test_touched_sheets_counts_new_and_moved_shapes_only():
    a = {"id": "a", "sheet_id": "s#1", "verts_norm": RING}
    b = {"id": "b", "sheet_id": "s#2", "verts_norm": RING}
    old = {"shapes": [a, b]}
    assert metering.touched_sheets(old, {"shapes": [a, b]}) == []
    assert metering.touched_sheets(old, {"shapes": [a]}) == []                       # a delete lands nothing
    assert metering.touched_sheets(old, {"shapes": [a, {**b, "verts_norm": RING[:3]}]}) == ["s#2"]
    assert metering.touched_sheets(old, {"shapes": [a, b, {"id": "c", "sheet_id": "s", "verts_norm": RING}]}) == ["s"]
    assert metering.split_key("s") == ("s", 1) and metering.same_sheet("s", "s#1")


def test_ai_write_in_a_metered_workspace_keeps_its_operation_receipt(ws):
    """A retry with the same operation id must replay, not append a second shape: main's
    agent receipts and the meter's write path must compose."""
    c, tmp, sha = ws
    h = {**HDR, "X-Agent-Operation-ID": "op-trial-1"}
    r1 = _propose(c, [_shape()], headers=h)
    assert r1.status_code == 200, r1.text
    n1 = len(_read_doc(tmp)["shapes"])
    r2 = _propose(c, [_shape()], headers=h)
    assert r2.status_code == 200, r2.text
    assert len(_read_doc(tmp)["shapes"]) == n1


def test_a_sheet_opened_mid_request_takes_that_requests_writes(ws, monkeypatch):
    """trade_takeoff / wall_finish_takeoff open a sheet and write to it in ONE request: the write seam reads the
    caller snapshotted at auth, so the first write was refused "not in this takeoff run" until the model retried
    (live 2026-10-18, Restaurant plumbing)."""
    from fastapi import Request
    c, tmp, _ = ws

    async def open_then_write(project_id: str, request: Request) -> dict:
        await main.agent_open_sheet(project_id, main.OpenSheetBody(sheet_id="plan.pdf#17"), request)
        return await main.agent_append_shapes(project_id, request)

    path = "/api/projects/{project_id}/test-open-then-write"
    main.app.add_api_route(path, open_then_write, methods=["POST"])
    # a route only this test registers: the agent allow-list (agent_routes.py) names the routes the tools use
    from agent_runtime import agent_routes
    monkeypatch.setitem(agent_routes.EXTRA, "POST /api/projects/{x}/test-open-then-write", "this test's own route")
    monkeypatch.setattr(agent_routes, "_COMPILED", [])
    try:
        tok = agent_tokens.mint_turn("Pat Manager", sheets=["plan.pdf#16"])
        r = c.post("/api/projects/p1/test-open-then-write", json={"shapes": [_shape("plan.pdf#17")]},
                   headers={"X-Spline-Agent-Token": tok})
    finally:
        main.app.router.routes[:] = [rt for rt in main.app.router.routes if getattr(rt, "path", "") != path]
    assert r.status_code == 200, r.text
    assert [s["sheet_id"] for s in _read_doc(tmp)["shapes"]] == ["plan.pdf#17"]




def test_trace_open_area_lands_its_pieces_through_the_metered_agent_path():
    """trace_open_area proposes AI geometry: it must reach the annotations doc only through _append_agent_shapes (the
    metered agent path every other ai_takeoff route shares), never by writing the document itself."""
    src = inspect.getsource(main.agent_trace_open_area)
    assert "_append_agent_shapes(" in src
    assert "_write_annotations(" not in src
