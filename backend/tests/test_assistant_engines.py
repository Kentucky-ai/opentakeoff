"""symbol_sweep / propose_symbol_count / get_wall_model on the agent surface.

The three MCP-only tools now have backend routes that drive the SAME JS engines the
canvas runs (mcp/scripts/engine_cli.mjs: symbol-sweep, wall-model). The fixture is a
generated vector PDF: one distinctive symbol stamped three times, plus a lone tick.
Pinned: the sweep finds the other instances from one seed and counts the seed too;
propose lands count markers as PENCIL (mcp_agent_v1, reviewed False, sweep provenance);
refusals (thin seed, base/transition condition, unknown condition) write nothing; the
routes are agent-only; get_wall_model reads surface runs into developed walls. Then
the assistant tool layer is exercised over the real routes. Skipped without node.
"""
import json
import os
import shutil

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import agent_tools
import config
import main
import store

pytestmark = pytest.mark.skipif(
    not (shutil.which("node") or os.path.exists("/opt/homebrew/bin/node")),
    reason="node not on this host — the endpoints 503 by design")

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
SHEET = "plan.pdf"
W, H = 400, 300
SYMBOLS = [(60, 60), (200, 120), (320, 220)]   # centres, points


def _stamp(page, cx, cy):
    """A square with an X and a short stem: distinctive, ~6 segments."""
    r = fitz.Rect(cx - 10, cy - 10, cx + 10, cy + 10)
    page.draw_rect(r, color=(0, 0, 0), width=0.8)
    page.draw_line(r.tl, r.br, color=(0, 0, 0), width=0.8)
    page.draw_line(r.tr, r.bl, color=(0, 0, 0), width=0.8)
    page.draw_line(fitz.Point(cx, cy + 10), fitz.Point(cx, cy + 18), color=(0, 0, 0), width=0.8)


def _make_pdf(path):
    doc = fitz.open()
    p = doc.new_page(width=W, height=H)
    for cx, cy in SYMBOLS:
        _stamp(p, cx, cy)
    p.draw_line(fitz.Point(300, 40), fitz.Point(303, 41), color=(0, 0, 0), width=0.8)   # a lone tick
    # an L-shaped drawn run (trace_line fixture): 170 pt across + 30 pt up = 200 pt = 400 px = 20 ft at 0.05
    p.draw_line(fitz.Point(30, 280), fitz.Point(200, 280), color=(0, 0, 0), width=0.8)
    p.draw_line(fitz.Point(200, 280), fitz.Point(200, 250), color=(0, 0, 0), width=0.8)
    doc.save(path)
    doc.close()


def _seed(tmp, shapes=(), conditions=None):
    doc = {
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1",
        "sheets": [{"sheet_id": SHEET, "units_per_px": 0.05}],
        "conditions": conditions or [
            {"id": "c-count", "finish_tag": "FB-1", "flooring_type": "accessory"},
            {"id": "c-base", "finish_tag": "RB-1", "flooring_type": "base"},
        ],
        "shapes": list(shapes),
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
    (tmp_path / "p1" / "project.json").write_text(json.dumps({
        "id": "p1", "name": "Sample", "source_files": [{"name": SHEET, "sha256": "x", "pages": 1}]}))
    _make_pdf(src / SHEET)
    _seed(tmp_path)
    c = TestClient(main.app)
    c.cookies.clear()
    return c


def _rect(cx, cy, pad=1.5):
    return [(cx - 10 - pad) / W, (cy - 10 - pad) / H, (cx + 10 + pad) / W, (cy + 18 + pad) / H]


SWEEP = "/api/projects/p1/canvas/symbol-sweep"
PROPOSE = "/api/projects/p1/canvas/agent-symbol-count"
WALLS = "/api/projects/p1/canvas/wall-model"


def test_routes_are_agent_only(ws):
    body = {"sheet_id": SHEET, "seed": {"rect": _rect(*SYMBOLS[0])}}
    assert ws.post(SWEEP, json=body).status_code == 401
    assert ws.get(WALLS).status_code == 401
    ws.cookies.set("spline_session", __import__("users").make_token("Pat Manager"))
    assert ws.post(SWEEP, json=body).status_code == 403, "a person drives the canvas; the agent route is not theirs"


def test_sweep_finds_the_other_instances_from_one_seed(ws):
    r = ws.post(SWEEP, headers=HDR, json={"sheet_id": SHEET, "seed": {"rect": _rect(*SYMBOLS[0])}})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["seed"]["thin"] is False
    row = out["sheets"][0]
    assert len(row["matches"]) == 2, row
    found = sorted(tuple(round(c, 2) for c in m["at_norm"]) for m in row["matches"])
    want = sorted((round(cx / W, 2), round((cy + 4) / H, 2)) for cx, cy in SYMBOLS[1:])
    for (fx, fy), (wx, wy) in zip(found, want):
        assert abs(fx - wx) < 0.04 and abs(fy - wy) < 0.04
    assert out["totals"]["with_seed"] == 3
    assert "propose_symbol_count" in out["next"]


def test_a_click_seed_works_and_a_tick_is_thin(ws):
    # click ON the square's edge: the connected ink under it seeds
    r = ws.post(SWEEP, headers=HDR, json={"sheet_id": SHEET, "seed": {"point": [(60 - 10) / W, 60 / H]}})
    assert r.status_code == 200 and r.json()["totals"]["with_seed"] == 3, r.text
    # Precise (the default) refuses a bare tick as too generic to count, saying what to box instead; the standard
    # engine, named, still counts it with the thin-seed warning
    tick = ws.post(SWEEP, headers=HDR, json={"sheet_id": SHEET, "seed": {"rect": [0.74, 0.12, 0.77, 0.15]}})
    assert tick.status_code == 422 and "marquee" in tick.json()["detail"]
    tick = ws.post(SWEEP, headers=HDR, json={"sheet_id": SHEET, "engine": "v1", "seed": {"rect": [0.74, 0.12, 0.77, 0.15]}})
    assert tick.status_code == 200 and tick.json()["seed"]["thin"] is True
    assert "tick" in tick.json()["note"]


def test_bad_seed_is_a_422(ws):
    assert ws.post(SWEEP, headers=HDR, json={"sheet_id": SHEET, "seed": {}}).status_code == 422
    assert ws.post(SWEEP, headers=HDR, json={"sheet_id": SHEET, "seed": {"rect": [0.5, 0.5, 0.4, 0.6]}}).status_code == 422


def test_scope_all_walks_every_sheet(ws):
    r = ws.post(SWEEP, headers=HDR, json={"sheet_id": SHEET, "scope": "all",
                                          "seed": {"rect": _rect(*SYMBOLS[0])}})
    assert r.status_code == 200 and [s["sheet_id"] for s in r.json()["sheets"]] == [SHEET]


def test_propose_lands_pencil_count_markers_with_provenance(ws):
    r = ws.post(PROPOSE, headers=HDR, json={"sheet_id": SHEET, "seed": {"rect": _rect(*SYMBOLS[0])},
                                            "condition_id": "c-count", "label": "floor boxes"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["proposed"] == 3 and out["pending_review"] is True and len(out["shape_ids"]) == 3
    shapes = ws.get("/api/projects/p1/canvas/annotations", headers=HDR).json()["shapes"]
    assert len(shapes) == 3 and len({s["id"] for s in shapes}) == 3
    for s in shapes:
        assert s["measure_role"] == "count" and len(s["verts_norm"]) == 1 and s["label"] == "floor boxes"
        assert s["origin"]["method"] == "mcp_agent_v1" and s["origin"]["reviewed"] is False
        assert s["origin"]["sweep"]["method"] == "symbol_sweep" and s["origin"]["sweep"]["seed_sheet"] == SHEET
    assert sum(1 for s in shapes if s["origin"]["sweep"].get("seed")) == 1
    # undo is the ordinary withdrawal
    w = ws.post("/api/projects/p1/canvas/agent-shapes/withdraw", headers=HDR, json={"shape_ids": out["shape_ids"]})
    assert w.status_code == 200


def test_include_seed_false_skips_the_seed(ws):
    r = ws.post(PROPOSE, headers=HDR, json={"sheet_id": SHEET, "seed": {"rect": _rect(*SYMBOLS[0])},
                                            "condition_id": "c-count", "include_seed": False})
    assert r.json()["proposed"] == 2


@pytest.mark.parametrize("cond,code", [("c-base", 422), ("nope", 422)])
def test_propose_refuses_a_bad_condition_and_writes_nothing(ws, cond, code):
    r = ws.post(PROPOSE, headers=HDR, json={"sheet_id": SHEET, "seed": {"rect": _rect(*SYMBOLS[0])},
                                            "condition_id": cond})
    assert r.status_code == code
    assert ws.get("/api/projects/p1/canvas/annotations", headers=HDR).json()["shapes"] == []


def test_propose_refuses_a_thin_seed(ws):
    # Precise (the default) refuses the tick outright; the standard engine, named, stages nothing for a thin seed
    r = ws.post(PROPOSE, headers=HDR, json={"sheet_id": SHEET, "seed": {"rect": [0.74, 0.12, 0.77, 0.15]},
                                            "condition_id": "c-count"})
    assert r.status_code == 422
    r = ws.post(PROPOSE, headers=HDR, json={"sheet_id": SHEET, "engine": "v1", "seed": {"rect": [0.74, 0.12, 0.77, 0.15]},
                                            "condition_id": "c-count"})
    assert r.status_code == 200 and "thin seed" in r.json()["refused"] and r.json()["proposed"] == 0
    assert ws.get("/api/projects/p1/canvas/annotations", headers=HDR).json()["shapes"] == []


def test_a_sheet_the_canvas_never_registered_is_reported_not_written(ws, tmp_path):
    _seed(tmp_path)
    doc = json.loads((tmp_path / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    doc["sheets"] = [{"sheet_id": "other.pdf", "units_per_px": 0.05}]
    (tmp_path / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    r = ws.post(PROPOSE, headers=HDR, json={"sheet_id": SHEET, "seed": {"rect": _rect(*SYMBOLS[0])},
                                            "condition_id": "c-count"})
    out = r.json()
    assert out["proposed"] == 0 and out["not_proposed"][0]["count"] == 3


# ── trace_line ───────────────────────────────────────────────────────────────

TRACE = "/api/projects/p1/canvas/trace-line"
ON_RUN = [100 / W, 280 / H]


# the walker's npm packages: the image ships them; CI's backend job has no frontend
# install, where the route must answer an honest 503 (pinned below) instead
HAS_WALKER = main._linetrace_deps_present()
needs_walker = pytest.mark.skipif(not HAS_WALKER, reason="frontend packages not installed — the 503 path is pinned instead")


def test_without_the_walker_packages_trace_is_an_honest_503(ws, monkeypatch):
    monkeypatch.setattr(main, "_linetrace_deps_present", lambda: False)
    r = ws.post(TRACE, headers=HDR, json={"sheet_id": SHEET, "point": ON_RUN})
    assert r.status_code == 503 and "Trace line tool" in r.json()["detail"]


def test_trace_line_route_is_agent_only(ws):
    assert ws.post(TRACE, json={"sheet_id": SHEET, "point": ON_RUN}).status_code == 401
    ws.cookies.set("spline_session", __import__("users").make_token("Pat Manager"))
    assert ws.post(TRACE, json={"sheet_id": SHEET, "point": ON_RUN}).status_code == 403


@needs_walker
def test_trace_line_is_read_only_by_default(ws):
    r = ws.post(TRACE, headers=HDR, json={"sheet_id": SHEET, "point": ON_RUN})
    assert r.status_code == 200, r.text
    out = r.json()
    assert abs(out["length_ft"] - 20) < 0.1 and out["segments"] == 2
    assert any(v["kind"] == "elbow" for v in out["vertices"])
    assert "proposed" not in out and "propose:true" in out["next"]
    assert ws.get("/api/projects/p1/canvas/annotations", headers=HDR).json()["shapes"] == []


@needs_walker
def test_trace_line_open_paper_and_bad_point_refuse(ws):
    assert ws.post(TRACE, headers=HDR, json={"sheet_id": SHEET, "point": [0.9, 0.05]}).status_code == 422
    assert ws.post(TRACE, headers=HDR, json={"sheet_id": SHEET, "point": [1.5, 0.2]}).status_code == 422


@needs_walker
def test_trace_line_propose_stages_one_pencil_linear_shape(ws, tmp_path):
    _seed(tmp_path, conditions=[{"id": "c-base", "finish_tag": "RB-1", "flooring_type": "base"},
                                {"id": "c-lvt", "finish_tag": "LVT-1", "flooring_type": "lvt"}])
    r = ws.post(TRACE, headers=HDR, json={"sheet_id": SHEET, "point": ON_RUN, "propose": True,
                                          "condition_id": "c-base", "label": "corridor"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["proposed"] == 1 and out["pending_review"] is True and len(out["shape_ids"]) == 1
    (s,) = ws.get("/api/projects/p1/canvas/annotations", headers=HDR).json()["shapes"]
    assert s["measure_role"] == "linear" and s["label"] == "corridor" and len(s["verts_norm"]) == 3
    assert s["origin"]["method"] == "mcp_agent_v1" and s["origin"]["reviewed"] is False
    assert s["origin"]["trace"]["method"] == "trace_line" and s["origin"]["trace"]["segments"] == 2
    # an agent trace stays pencil: nothing the canvas would read as human review
    # refusals write nothing more
    for body in ({"condition_id": ""}, {"condition_id": "nope"}, {"condition_id": "c-lvt"}):
        bad = ws.post(TRACE, headers=HDR, json={"sheet_id": SHEET, "point": ON_RUN, "propose": True, **body})
        assert bad.status_code == 422, body
    assert len(ws.get("/api/projects/p1/canvas/annotations", headers=HDR).json()["shapes"]) == 1


# ── wall model ───────────────────────────────────────────────────────────────

def _wall_shape(i, pts, cond="c-wall"):
    return {"id": f"w{i}", "sheet_id": SHEET, "condition_id": cond, "measure_role": "surface_area",
            "verts_norm": pts, "height_ft": 4.0}


def test_wall_model_reads_surface_runs_into_walls(ws, tmp_path):
    # page 400x300 pt -> canvas 800x600 px at 0.05 ft/px: x 0.1->0.5 = 0.4*800*0.05 = 16 ft
    _seed(tmp_path, shapes=[_wall_shape(1, [[0.1, 0.2], [0.5, 0.2]])],
          conditions=[{"id": "c-wall", "finish_tag": "WT-1", "flooring_type": "ceramic", "labor_class": "wall"}])
    r = ws.get(WALLS, headers=HDR)
    assert r.status_code == 200, r.text
    out = r.json()
    assert len(out["walls"]) == 1
    wall = out["walls"][0]
    assert wall["length_ft"] == 16 and wall["height_ft"] == 4
    assert wall["faces"][0]["finish_tag"] == "WT-1" and wall["faces"][0]["width_ft"] == 16
    assert out["skipped_sheets"] == []


def test_wall_model_unknown_sheet_and_unscaled_sheet(ws, tmp_path):
    _seed(tmp_path, shapes=[_wall_shape(1, [[0.1, 0.2], [0.5, 0.2]])],
          conditions=[{"id": "c-wall", "finish_tag": "WT-1", "flooring_type": "ceramic", "labor_class": "wall"}])
    assert ws.get(WALLS, headers=HDR, params={"sheet": "nope.pdf"}).status_code == 422
    doc = json.loads((tmp_path / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    doc["sheets"] = [{"sheet_id": SHEET}]
    (tmp_path / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    out = ws.get(WALLS, headers=HDR).json()
    assert out["skipped_sheets"] == [{"sheet_id": SHEET, "reason": "no_scale"}] and out["walls"] == []


def test_wall_model_with_no_wall_runs_is_empty_not_an_error(ws):
    out = ws.get(WALLS, headers=HDR).json()
    assert out["walls"] == []


# ── the assistant's tool layer over the real routes ──────────────────────────

class _Loop:
    def __init__(self, **_kw):
        self.tc = TestClient(main.app)
        self.tc.cookies.clear()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def request(self, method, url, **kw):
        return self.tc.request(method, url, **kw)


def test_the_assistant_runs_the_engine_tools(ws, monkeypatch):
    import httpx
    import agent_tokens
    import otp_users
    from conftest import TEST_ROSTER
    monkeypatch.setattr(otp_users, "roster", lambda: dict(TEST_ROSTER))
    monkeypatch.setattr(httpx, "Client", _Loop)
    store.update_project("p1", owner="Sam Estimator")
    tok = agent_tokens.mint_turn("Sam Estimator")
    try:
        sweep = agent_tools.run_tool("p1", "symbol_sweep", {"sheet_id": SHEET, "seed": {"rect": _rect(*SYMBOLS[0])}},
                                     "http://127.0.0.1:1", token=tok)
        assert sweep["json"]["totals"]["with_seed"] == 3
        assert "match(es)" in agent_tools.summarize("symbol_sweep", {}, sweep)
        prop = agent_tools.run_tool("p1", "propose_symbol_count",
                                    {"sheet_id": SHEET, "seed": {"rect": _rect(*SYMBOLS[0])}, "condition_id": "c-count"},
                                    "http://127.0.0.1:1", token=tok)
        assert prop["json"]["proposed"] == 3
        link = agent_tools.ui_link("propose_symbol_count", {"sheet_id": SHEET}, prop)
        assert link == {"kind": "canvas", "count": 3, "sheet_id": SHEET}
        if HAS_WALKER:
            tr = agent_tools.run_tool("p1", "trace_line", {"sheet_id": SHEET, "point": ON_RUN}, "http://127.0.0.1:1", token=tok)
            assert abs(tr["json"]["length_ft"] - 20) < 0.1 and "nothing written" in agent_tools.summarize("trace_line", {}, tr)
            tp = agent_tools.run_tool("p1", "propose_candidates", {"candidate_ids": [tr["json"]["candidate_id"]], "condition_id": "c-base"},
                                      "http://127.0.0.1:1", token=tok)
            assert tp["json"]["proposed"] == 1 and "pencil" in agent_tools.summarize("propose_candidates", {}, tp)
            assert abs(tp["json"]["quantities"][0]["perimeter_lf"] - 20) < .1
            assert agent_tools.ui_link("propose_candidates", {}, tp) == {"kind": "canvas", "count": 1, "sheet_id": SHEET}
        walls = agent_tools.run_tool("p1", "get_wall_model", {}, "http://127.0.0.1:1", token=tok)
        assert walls["json"]["walls"] == []
        # another seat's project stays out of reach for the same token
        with pytest.raises(agent_tools.ToolError, match="403"):
            store.update_project("p1", owner="Pat Manager")
            agent_tools.run_tool("p1", "symbol_sweep", {"sheet_id": SHEET, "seed": {"rect": _rect(*SYMBOLS[0])}},
                                 "http://127.0.0.1:1", token=tok)
    finally:
        agent_tokens.revoke_turn(tok)


def test_sweep_takes_the_canvas_wire_options(ws):
    """The chat runs Precise — the canvas Symbol tool's engine and setting — unless it names engine "v1"
    (symbols.js matchOptionsFromWire — the terminal's own mapping)."""
    seed = {"rect": _rect(*SYMBOLS[0])}
    plain = ws.post(SWEEP, headers=HDR, json={"sheet_id": SHEET, "seed": seed})
    assert plain.status_code == 200 and plain.json()["seed"].get("engine") == "v2" and plain.json()["seed"]["affine"] is True, plain.text
    assert plain.json()["totals"]["with_seed"] == 3
    rigid = ws.post(SWEEP, headers=HDR, json={"sheet_id": SHEET, "seed": seed, "affine": False, "variant_guard": True})
    assert rigid.status_code == 200 and rigid.json()["totals"]["with_seed"] == 3 and rigid.json()["seed"]["affine"] is False, rigid.text
    standard = ws.post(SWEEP, headers=HDR, json={"sheet_id": SHEET, "seed": seed, "engine": "v1"})
    assert standard.status_code == 200 and standard.json()["totals"]["with_seed"] == 3 and "engine" not in standard.json()["seed"], standard.text
    fitted = ws.post(SWEEP, headers=HDR, json={"sheet_id": SHEET, "seed": seed, "affine": True})
    assert fitted.status_code == 200 and fitted.json()["seed"].get("engine") == "v2", fitted.text
    # an exclude box holding nothing like the seed is the engine's own instructive refusal — proof it arrived
    empty = ws.post(SWEEP, headers=HDR, json={"sheet_id": SHEET, "seed": seed, "exclude": [[0.0, 0.9, 0.05, 0.99]]})
    assert empty.status_code == 422 and "exclude[0]" in empty.json()["detail"], empty.text
    assert ws.post(SWEEP, headers=HDR, json={"sheet_id": SHEET, "seed": seed,
                                            "exclude": [[0.1, 0.1, 0.2, 0.2]] * 9}).status_code == 422


def test_read_only_trace_exposes_exemplar_without_changing_primary(ws,monkeypatch):
    monkeypatch.setenv('OTP_LINEAR_ENGINE','on')
    plain=ws.post(TRACE,headers=HDR,json={'sheet_id':SHEET,'point':[.2,.9333333]})
    repeated=ws.post(TRACE,headers=HDR,json={'sheet_id':SHEET,'point':[.2,.9333333],'exemplar':True})
    assert plain.status_code==repeated.status_code==200,(plain.text,repeated.text)
    assert repeated.json()['points_norm']==plain.json()['points_norm']
    assert repeated.json()['length_ft']==plain.json()['length_ft']
    assert repeated.json()['reading_proposal']['proposal'] is True
    assert ws.get('/api/projects/p1/canvas/annotations',headers=HDR).json()['shapes']==[]


@needs_walker
def test_guided_line_end_is_separate_and_read_only(ws, tmp_path):
    path = tmp_path / 'p1' / 'takeoff_canvas' / 'annotations.json'
    before = path.read_bytes()
    r = ws.post(TRACE, headers=HDR, json={
        'sheet_id': SHEET, 'point': ON_RUN, 'exemplar': True,
        'until': [[150 / W, 280 / H]],
    })
    assert r.status_code == 200, r.text
    out = r.json()
    assert abs(out['length_ft'] - 20) < 0.1
    proposal = out['reading_proposal']
    assert proposal['guided'] is True and proposal['proposal'] is True
    assert abs(proposal['length_ft'] - 12) < 0.1
    assert any(stop['reason'] == 'until' for stop in proposal['stops'].values())
    assert path.read_bytes() == before
    bad = ws.post(TRACE, headers=HDR, json={
        'sheet_id': SHEET, 'point': ON_RUN, 'exemplar': True,
        'until': [[0.8, 0.1]],
    })
    assert bad.status_code == 200, bad.text
    assert bad.json()['reading']['reason'] == 'until_off_line'
    assert 'reading_proposal' not in bad.json()
    assert path.read_bytes() == before


@needs_walker
@pytest.mark.parametrize('extra', [
    {'until': [[1.2, 0.5]]}, {'through': [[0.2]]},
    {'until': [[0.3, 0.4]] * 33},
    {'until': [[0.3, 0.4]], 'propose': True, 'condition_id': 'c-base'},
])
def test_guided_line_invalid_or_staging_request_writes_nothing(ws, tmp_path, extra):
    path = tmp_path / 'p1' / 'takeoff_canvas' / 'annotations.json'
    before = path.read_bytes()
    r = ws.post(TRACE, headers=HDR, json={'sheet_id': SHEET, 'point': ON_RUN, **extra})
    assert r.status_code == 422, r.text
    assert path.read_bytes() == before

@needs_walker
def test_guided_candidate_proposes_bounded_run_not_the_unchanged_primary(ws,tmp_path):
    path=tmp_path/'p1/takeoff_canvas/annotations.json'
    response=ws.post('/api/projects/p1/canvas/agent-candidates/analyze/trace_line',headers=HDR,json={
        'sheet_id':SHEET,'point':ON_RUN,'exemplar':True,'until':[[150/W,280/H]]})
    assert response.status_code==200,response.text
    result=response.json()
    assert result['guided_requested'] and result['candidate_count']==1
    assert abs(result['length_ft']-20)<.1  # The original measurement is retained.
    guided=result['guided_candidate']
    assert abs(guided['length_ft']-12)<.1 and 'candidate_id' not in result
    assert 'points_norm' not in json.dumps(result) and '"points"' not in json.dumps(result)
    stored=json.loads(path.read_text())
    record=stored['_agent_candidates'][guided['candidate_id']]
    assert max(point[0] for point in record['geometry'])<=150/W+1e-6
    assert stored['shapes']==[]
    proposed=ws.post('/api/projects/p1/canvas/agent-candidates/propose',headers=HDR,json={
        'candidate_ids':[guided['candidate_id']],'condition_id':'c-base'})
    assert proposed.status_code==200,proposed.text
    assert proposed.json()['quantities'][0]['perimeter_lf']==pytest.approx(12,abs=.1)
    shape=json.loads(path.read_text())['shapes'][0]
    assert shape['origin']['reviewed'] is False
    assert max(point[0] for point in shape['verts_norm'])<=150/W+1e-6


@needs_walker
@pytest.mark.parametrize('mode',['on','shadow'])
def test_unavailable_guided_candidate_never_falls_back_to_primary(ws,tmp_path,monkeypatch,mode):
    monkeypatch.setenv('OTP_LINEAR_ENGINE',mode)
    response=ws.post('/api/projects/p1/canvas/agent-candidates/analyze/trace_line',headers=HDR,json={
        'sheet_id':SHEET,'point':ON_RUN,'exemplar':True,'until':[[.8,.1]]})
    assert response.status_code==200,response.text
    result=response.json()
    assert result['guided_requested'] and result['candidate_count']==0
    assert result['partial'] and result['reason']=='guided_trace_unavailable'
    assert not result.get('candidate_id') and not result.get('guided_candidate')
    assert json.loads((tmp_path/'p1/takeoff_canvas/annotations.json').read_text())['shapes']==[]


def test_symbol_sweep_cpu_budget_leaves_time_for_a_chat_answer(ws, monkeypatch):
    client = ws
    budgets = []
    def bounded(tool, mode, source, sheet, job, timeout):
        budgets.append(timeout)
        return {"seed": {"thin": True, "segments": 0, "length_px": 0, "measurement_available": False},
                "sheets": [], "totals": {"matches": 0, "dropped": 0, "withheld": 0},
                "partial": True, "reason": "timeout",
                "coverage": {"analyzed_fraction": 0}}
    monkeypatch.setattr(main, "_bounded_engine_conversation", bounded)
    response = client.post("/api/projects/p1/canvas/symbol-sweep", headers=HDR,
                           json={"sheet_id": SHEET, "seed": {"rect": _rect(*SYMBOLS[0])}, "engine": "v2"})
    assert response.status_code == 200, response.text
    assert budgets == [45.]
    assert response.json()["partial"] is True
    assert response.json()["reason"] == "timeout"
    assert 'not determined' in response.json()['note']
    assert 'tick or a text stroke' not in response.json()['note']
    assert '0 segment' not in response.json()['note']
    assert not json.loads((store.PROJECTS_DIR / "p1/takeoff_canvas/annotations.json").read_text())["shapes"]


@pytest.mark.parametrize('options', [{'engine':'v2','affine':True}, {'affine':True}, {'affine':{}}])
def test_precise_reads_native_labels_without_a_ready_index_or_legend_mode(ws, monkeypatch, options):
    from types import SimpleNamespace
    from reading import settings, tools
    import sheet_image
    monkeypatch.setattr(settings, 'SETTINGS', SimpleNamespace(modes={**settings.SETTINGS.modes, 'symbol_legend': 'off'}))
    monkeypatch.setattr(main, '_reading_context', lambda pid: {})
    monkeypatch.setattr(tools, 'indexed_sheet_text', lambda *a, **kw: None)
    calls = []
    def text(*args, **kwargs):
        calls.append(kwargs)
        return {'page_pt': [100,100], 'lines': [{'text':'FC-203','bbox':[.1,.2,.3,.4]}], 'truncated':False}
    monkeypatch.setattr(sheet_image, 'extract_sheet_text', text)
    captured = {}
    def bounded(tool, mode, source, sheet, job, timeout):
        captured.update(job)
        return {'seed': {'thin':False}, 'sheets':[], 'totals':{'matches':0,'withheld':0,'dropped':0}}
    monkeypatch.setattr(main, '_bounded_engine_conversation', bounded)
    r=ws.post('/api/projects/p1/canvas/symbol-sweep',headers=HDR,
              json={'sheet_id':SHEET,'seed':{'rect':_rect(*SYMBOLS[0])},**options})
    assert r.status_code == 200,r.text
    assert calls == [{'max_lines':800}]
    assert captured['seed_spans'] == [{'str':'FC-203','x0':20,'y0':40,'x1':60,'y1':80}]
    assert captured['seed_span_coverage']['source'] == 'native_pdf_text'
    assert captured['include_luminance'] is True


def test_precise_preserves_tag_word_box_beside_duct_dimension(ws, monkeypatch):
    from reading import tools
    monkeypatch.setattr(main, '_reading_context', lambda pid: {})
    monkeypatch.setattr(tools, 'indexed_sheet_text', lambda *a, **kw: {
        'page_pt':[100,100], 'coverage':{'complete':True},
        'lines':[{'text':'FC-203 10"ø','bbox':[.1,.2,.8,.4]}],
        'words':[{'text':'FC-203','bbox':[.1,.2,.3,.4]}, {'text':'10"ø','bbox':[.7,.2,.8,.4]}]})
    captured={}
    def bounded(tool,mode,source,sheet,job,timeout):
        captured.update(job)
        return {'seed':{'thin':False},'sheets':[],'totals':{'matches':0,'withheld':0,'dropped':0}}
    monkeypatch.setattr(main,'_bounded_engine_conversation',bounded)
    r=ws.post('/api/projects/p1/canvas/symbol-sweep',headers=HDR,
        json={'sheet_id':SHEET,'seed':{'rect':_rect(*SYMBOLS[0])},'engine':'v2','affine':True})
    assert r.status_code==200,r.text
    assert captured['seed_spans'][0]=={'str':'FC-203','x0':20,'y0':40,'x1':60,'y1':80}
    assert captured['seed_spans'][1]['str']=='10"ø'


@pytest.mark.plan_reading_locked
def test_symbol_sweep_from_a_seed_is_free_with_no_plan_indexer_and_no_account(ws, monkeypatch):
    """Owner rule: Symbol Sweep is a manual tool. Counting a symbol from the user's seed reads only the sheet's vector
    linework (geometry), so it works with no Plan Indexer and no Kentucky AI sign-in at all."""
    import kentucky_ai
    import plan_reading
    monkeypatch.setattr(kentucky_ai, "me", lambda force=False: {
        "signed_in": False, "account": None, "features": {n: False for n in kentucky_ai.FEATURES}, "teams": None,
        "error": None})
    plan_reading.forget()
    assert plan_reading.allowed() is False
    r = ws.post(SWEEP, headers=HDR, json={"sheet_id": SHEET, "seed": {"rect": _rect(*SYMBOLS[0])}})
    assert r.status_code == 200, r.text
    assert r.json()["totals"]["with_seed"] == 3


def test_signed_out_the_manual_sweep_counts_without_label_masking_never_402(ws, monkeypatch):
    """Electrical trade check 2026-11-21: signed out of Kentucky AI, the agent's symbol_sweep (a manual tool, free)
    answered 402 paid_feature_locked, because its label masking reads the sheet text through served_reading, which
    requires the Plan Indexer. A manual tool is never locked: it counts without masking and says so."""
    import kentucky_ai
    import served_reading
    from reading import tools

    def locked(feature, *a, **k):
        raise kentucky_ai.PaidFeatureLocked(feature, signed_in=False)
    monkeypatch.setattr(served_reading, "STANDIN", None)
    monkeypatch.setattr(kentucky_ai, "require", locked)
    monkeypatch.setattr(main, "_reading_context", lambda pid: {})
    monkeypatch.setattr(tools, "indexed_sheet_text", lambda *a, **kw: None)
    r = ws.post(SWEEP, headers=HDR, json={"sheet_id": SHEET, "seed": {"rect": _rect(*SYMBOLS[0])}})
    assert r.status_code == 200, r.text
    out = r.json()
    assert len(out["sheets"][0]["matches"]) == 2
    assert out["labels_masked"] is False and "label" in out["note"].lower()
    p = ws.post(PROPOSE, headers=HDR, json={"sheet_id": SHEET, "seed": {"rect": _rect(*SYMBOLS[0])}, "condition_id": "c-count"})
    assert p.status_code == 200, p.text


@pytest.fixture
def signed_out(monkeypatch):
    """No Kentucky AI account and no stand-in reader: every served_reading call is refused as the app refuses it."""
    import kentucky_ai
    import served_reading
    from reading import tools

    def locked(feature, *a, **k):
        raise kentucky_ai.PaidFeatureLocked(feature, signed_in=False)
    monkeypatch.setattr(served_reading, "STANDIN", None)
    monkeypatch.setattr(kentucky_ai, "require", locked)
    monkeypatch.setattr(main, "_reading_context", lambda pid: {})
    monkeypatch.setattr(tools, "indexed_sheet_text", lambda *a, **kw: None)


@needs_walker
def test_signed_out_the_line_trace_is_free(ws, signed_out):
    r = ws.post(TRACE, headers=HDR, json={"sheet_id": SHEET, "point": ON_RUN})
    assert r.status_code == 200, r.text
    assert abs(r.json()["length_ft"] - 20) < 0.1


def test_signed_out_the_wall_model_is_free(ws, signed_out):
    assert ws.get(WALLS, headers=HDR).status_code != 402


def test_a_sweep_on_a_sheet_the_project_does_not_have_is_a_404_the_caller_can_read(ws):
    """A model (or a script) that spells a sheet key the project does not hold ("plan.pdf#page1": the page suffix is
    "#1") used to get a 500 from deep inside the text read; the reply has to name the sheet and say what to use."""
    body = {"sheet_id": "plan.pdf#page1", "seed": {"rect": _rect(100, 100)}}
    r = ws.post(SWEEP, headers=HDR, json=body)
    assert r.status_code == 404, r.text
    detail = str(r.json()["detail"])
    assert "plan.pdf#page1" in detail and "plan.pdf" in detail, detail


@pytest.mark.parametrize("ref", ["FB-1", "fb-1"])
def test_propose_takes_the_condition_tag_as_well_as_its_id(ws, ref):
    """The Assistant has the tag the estimator named ("SPR-KN2"), not the internal id: a tag resolves to its condition."""
    r = ws.post(PROPOSE, headers=HDR, json={"sheet_id": SHEET, "seed": {"rect": _rect(*SYMBOLS[0])}, "condition_id": ref})
    assert r.status_code == 200, r.text
    assert r.json()["proposed"] == 3
    shapes = ws.get("/api/projects/p1/canvas/annotations", headers=HDR).json()["shapes"]
    assert {s["condition_id"] for s in shapes} == {"c-count"}


def test_an_ambiguous_or_unknown_condition_lists_the_choices(ws, tmp_path):
    doc = json.loads((tmp_path / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    doc["conditions"].append({"id": "c-count-2", "finish_tag": "FB-1", "trade": "other", "flooring_type": "accessory"})
    (tmp_path / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    body = {"sheet_id": SHEET, "seed": {"rect": _rect(*SYMBOLS[0])}}
    amb = ws.post(PROPOSE, headers=HDR, json={**body, "condition_id": "FB-1"})
    assert amb.status_code == 422 and "c-count" in amb.text and "c-count-2" in amb.text, amb.text
    unknown = ws.post(PROPOSE, headers=HDR, json={**body, "condition_id": "NOPE-9"})
    assert unknown.status_code == 422 and "c-count" in unknown.text and "RB-1" in unknown.text, unknown.text
    assert ws.get("/api/projects/p1/canvas/annotations", headers=HDR).json()["shapes"] == []


def test_a_sweep_stopped_at_its_budget_is_not_called_a_thin_seed(ws, monkeypatch):
    # MCP audit 2026-12-02: a toilet seed hit memory_limit, the placeholder seed read as thin, and the reply said "thin seed"
    import bounded_analysis
    real = bounded_analysis.run

    def stopped(payload, **kw):
        if payload.get("tool") != "symbol_sweep":
            return real(payload, **kw)
        return {"seed": {"thin": True, "segments": 0, "length_px": 0, "measurement_available": False}, "sheets": [],
                "totals": {"matches": 0, "dropped": 0, "withheld": 0}, "partial": True, "reason": "memory_limit"}
    monkeypatch.setattr(bounded_analysis, "run", stopped)
    r = ws.post(PROPOSE, headers=HDR, json={"sheet_id": SHEET, "engine": "v1", "seed": {"rect": _rect(*SYMBOLS[0])},
                                            "condition_id": "c-count"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "stopped" and "memory_limit" in out["refused"] and "thin seed" not in out["refused"]
    assert out["proposed"] == 0
