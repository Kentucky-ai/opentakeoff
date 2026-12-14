"""GET /canvas/dxf (#316) — the takeoff as CAD geometry, through the ONE
writer: Python reads annotations + page size, node runs frontend/src/lib/dxf.js
via mcp/scripts/engine_cli.mjs, exactly the derive-transitions precedent.

Contract pinned here:
- one sheet → application/dxf named "<project> - <sheet>.dxf"; several sheets
  → a .zip of per-sheet drawings; ?sheet= picks one;
- every committed shape lands on OT-<TAG> (+ role suffix layers), in feet
  (page points × 2·units_per_px), origin bottom-left, and the ring's CAD area
  equals its computed area_sf;
- a reconciled deduct ships once, as its parent's -HOLE ring;
- uncalibrated sheets are named in X-Spline-Skipped-Sheets, refused when asked
  for by name; nothing drawn → 409; unknown sheet → 404; bad units → 422;
- the in-app assistant's twin (agent_tools export_dxf) reaches the same route;
- and the ruler: ezdxf's strict audit reports 0 errors (skipped, not passed,
  when ezdxf is absent — CI installs it from requirements.txt).

Skipped wholesale when node is missing (the endpoint 503s then — a clean
"unavailable on this install"; the MCP server builds the file itself).
"""
import io
import json
import os
import re
import shutil
import zipfile

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import agent_tools
import config
import main
import store

pytestmark = pytest.mark.skipif(
    not (shutil.which("node") or os.path.exists("/opt/homebrew/bin/node")),
    reason="node not on this host — the endpoint 503s by design")

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
# 3000×2000 pt pages; units_per_px 1/72 → ft/pt = 1/36 → 83.33 ft × 55.56 ft
PAGE_W, PAGE_H = 3000, 2000
UPP = 1 / 72
A, B = "plan.pdf", "plan.pdf#2"
ROOM = [[200 / 3000, 200 / 2000], [1640 / 3000, 200 / 2000], [1640 / 3000, 1100 / 2000], [200 / 3000, 1100 / 2000]]  # 40×25 ft
HOLE = [[600 / 3000, 500 / 2000], [900 / 3000, 500 / 2000], [900 / 3000, 800 / 2000], [600 / 3000, 800 / 2000]]     # 8.33×8.33 ft


def _ann(sheets=None):
    return {
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1",
        "sheets": sheets if sheets is not None else [{"sheet_id": A, "units_per_px": UPP}, {"sheet_id": B, "units_per_px": UPP}],
        "conditions": [{"id": "c1", "finish_tag": "LVT-1"}, {"id": "c2", "finish_tag": "RB-1"}, {"id": "c3", "finish_tag": "WT-1"}],
        "shapes": [
            {"id": "s1", "sheet_id": A, "condition_id": "c1", "measure_role": "floor_area",
             "verts_norm": ROOM, "verts_norm_holes": [HOLE], "label": "Phase 1",
             "computed": {"area_sf": 930.56, "perimeter_lf": 163.33}},
            {"id": "d1", "sheet_id": A, "condition_id": "c1", "measure_role": "deduct",
             "verts_norm": HOLE, "cuts_shape_id": "s1", "computed": {"area_sf": 69.44}},
            {"id": "r1", "sheet_id": A, "condition_id": "c2", "measure_role": "linear",
             "verts_norm": [[0.1, 0.6], [0.5, 0.6]], "computed": {"perimeter_lf": 33.33}},
            {"id": "w1", "sheet_id": A, "condition_id": "c3", "measure_role": "surface_area",
             "verts_norm": [[0.1, 0.7], [0.3, 0.7]], "height_ft": 8},
            {"id": "n1", "sheet_id": A, "condition_id": "c1", "measure_role": "count", "verts_norm": [[0.5, 0.5]]},
            {"id": "s2", "sheet_id": B, "condition_id": "c1", "measure_role": "floor_area",
             "verts_norm": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.4], [0.1, 0.4]]},
        ],
    }


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    src = tmp_path / "p1" / "source"
    src.mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple / Lobby"}))
    doc = fitz.open()
    doc.new_page(width=PAGE_W, height=PAGE_H)
    doc.new_page(width=PAGE_W, height=PAGE_H)
    doc.save(src / A)
    doc.close()
    d = tmp_path / "p1" / "takeoff_canvas"
    d.mkdir()
    (d / "annotations.json").write_text(json.dumps(_ann()))
    return TestClient(main.app), tmp_path


def _entities(dxf: str):
    """Model-space entities as [{type, layer, pts, closed}] — the same
    hand parser the node suite uses, so no CAD library is needed here."""
    lines = dxf.split("\n")
    pairs = [(int(lines[i]), lines[i + 1]) for i in range(0, len(lines) - 1, 2)]
    start = next(i for i, (c, v) in enumerate(pairs) if c == 2 and v == "ENTITIES" and pairs[i - 1][1] == "SECTION")
    out, cur = [], None
    for c, v in pairs[start + 1:]:
        if c == 0:
            if v == "ENDSEC":
                break
            cur = {"type": v, "layer": "", "pts": [], "closed": False}
            out.append(cur)
        elif cur is not None:
            if c == 8:
                cur["layer"] = v
            elif c == 10:
                cur["pts"].append([float(v), 0.0])
            elif c == 20 and cur["pts"]:
                cur["pts"][-1][1] = float(v)
            elif c == 70:
                cur["closed"] = (int(v) & 1) == 1
    return out


def _area(pts):
    return abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))) / 2


def test_one_sheet_is_a_dxf_on_tag_layers_in_feet(ws):
    client, _ = ws
    r = client.get("/api/projects/p1/canvas/dxf", params={"sheet": A})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/dxf")
    assert r.headers["content-disposition"] == 'attachment; filename="Maple  Lobby - plan.pdf - ft.dxf"'
    assert r.headers["x-spline-dxf-sheets"] == "1"
    text = r.content.decode("utf-8")
    assert text.startswith("999\nOpenTakeoff DXF export — sheet plan.pdf — units feet")
    assert "\n$ACADVER\n1\nAC1015\n" in text and "\n$INSUNITS\n70\n2\n" in text
    assert text.rstrip().endswith("\n0\nEOF")
    ents = _entities(text)
    by_layer = {e["layer"]: e for e in ents}
    assert set(by_layer) == {"OT-LVT-1", "OT-LVT-1-HOLE", "OT-LABELS", "OT-RB-1-LINEAR",
                             "OT-WT-1-WALL", "OT-LVT-1-COUNT"}
    assert int(r.headers["x-spline-dxf-layers"]) == 6
    assert int(r.headers["x-spline-dxf-entities"]) == len(ents) == 6   # d1 is reconciled → ships as the hole, never twice
    outer, hole = by_layer["OT-LVT-1"], by_layer["OT-LVT-1-HOLE"]
    assert outer["type"] == "LWPOLYLINE" and outer["closed"] and len(outer["pts"]) == 4
    assert hole["closed"] and len(hole["pts"]) == 4
    assert abs(_area(outer["pts"]) - 1000) < 0.01                       # 40 × 25 ft
    assert abs(_area(outer["pts"]) - _area(hole["pts"]) - 930.56) < 0.01  # = computed.area_sf
    # origin bottom-left, Y up: the sheet's top edge (y = 200 pt) is the HIGHER Y
    assert abs(max(p[1] for p in outer["pts"]) - (2000 - 200) / 36) < 1e-3
    assert not by_layer["OT-RB-1-LINEAR"]["closed"] and not by_layer["OT-WT-1-WALL"]["closed"]
    assert by_layer["OT-LVT-1-COUNT"]["type"] == "CIRCLE"
    assert by_layer["OT-LABELS"]["type"] == "TEXT" and "\n1\nPhase 1\n" in text


def test_all_sheets_zip_one_drawing_per_sheet(ws):
    client, _ = ws
    r = client.get("/api/projects/p1/canvas/dxf")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/zip")
    assert r.headers["content-disposition"] == 'attachment; filename="Maple  Lobby - dxf - ft.zip"'
    assert r.headers["x-spline-dxf-sheets"] == "2"
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    assert sorted(zf.namelist()) == ["Maple  Lobby - plan.pdf - ft.dxf", "Maple  Lobby - plan.pdf p2 - ft.dxf"]
    second = zf.read("Maple  Lobby - plan.pdf p2 - ft.dxf").decode("utf-8")
    ents = _entities(second)
    assert len(ents) == 1 and ents[0]["layer"] == "OT-LVT-1" and ents[0]["closed"]
    assert abs(_area(ents[0]["pts"]) - (0.3 * 3000 / 36) * (0.3 * 2000 / 36)) < 0.01


def test_metres(ws):
    client, _ = ws
    r = client.get("/api/projects/p1/canvas/dxf", params={"sheet": B, "units": "m"})
    assert r.status_code == 200
    text = r.content.decode("utf-8")
    assert "\n$INSUNITS\n70\n6\n" in text
    [ring] = _entities(text)
    assert abs(_area(ring["pts"]) - (0.3 * 3000 / 36) * (0.3 * 2000 / 36) * 0.3048 ** 2) < 1e-4
    assert client.get("/api/projects/p1/canvas/dxf", params={"units": "yd"}).status_code == 422


def test_refusals_and_skips(ws, tmp_path):
    client, _ = ws
    assert client.get("/api/projects/p1/canvas/dxf", params={"sheet": "Z-999.pdf"}).status_code == 404
    assert client.get("/api/projects/nope/canvas/dxf").status_code == 404
    d = tmp_path / "p1" / "takeoff_canvas" / "annotations.json"
    # sheet B loses its scale: named in the skip header, refused by name
    doc = _ann(sheets=[{"sheet_id": A, "units_per_px": UPP}, {"sheet_id": B}])
    d.write_text(json.dumps(doc))
    r = client.get("/api/projects/p1/canvas/dxf")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/dxf")
    assert r.headers["x-spline-skipped-sheets"] == "plan.pdf#2 (no scale)"
    r = client.get("/api/projects/p1/canvas/dxf", params={"sheet": B})
    assert r.status_code == 409 and "no scale" in r.json()["detail"]
    # a calibrated sheet with nothing drawn on it
    doc["sheets"][1]["units_per_px"] = UPP
    doc["shapes"] = [s for s in doc["shapes"] if s["sheet_id"] != B]
    d.write_text(json.dumps(doc))
    r = client.get("/api/projects/p1/canvas/dxf", params={"sheet": B})
    assert r.status_code == 409 and "nothing drawn" in r.json()["detail"]
    # nothing drawn anywhere
    doc["shapes"] = []
    d.write_text(json.dumps(doc))
    assert client.get("/api/projects/p1/canvas/dxf").status_code == 409


def test_agent_twin_reaches_the_same_route(ws):
    """The in-app assistant's export_dxf is the MCP verb's twin: binary kind,
    same endpoint, sheet/units carried as query — and the download link it
    hands back keeps them (a link that dropped ?sheet= would fetch the zip)."""
    client, _ = ws
    spec = agent_tools.BY_NAME["export_dxf"]
    assert spec["kind"] == "binary" and spec["method"] == "GET"
    path, params, body = agent_tools._build(spec, "p1", {"sheet": A, "units": "m"})
    assert path == "/api/projects/p1/canvas/dxf" and params == {"sheet": A, "units": "m"} and body is None
    r = client.get(path, params=params, headers=HDR)   # the agent token passes the gate
    assert r.status_code == 200 and "\n$INSUNITS\n70\n6\n" in r.content.decode("utf-8")


def test_ezdxf_strict_audit_zero_errors(ws):
    """The ruler (OT's bar): ezdxf reads the file and its audit reports no
    errors — and no fixes, so the R2000 skeleton is right, not merely
    tolerated. Both drawings, feet and metres."""
    ezdxf = pytest.importorskip("ezdxf")
    client, _ = ws
    for params in ({"sheet": A}, {"sheet": B, "units": "m"}):
        r = client.get("/api/projects/p1/canvas/dxf", params=params)
        assert r.status_code == 200
        doc = ezdxf.read(io.StringIO(r.content.decode("utf-8")))
        auditor = doc.audit()
        assert len(auditor.errors) == 0, [e.message for e in auditor.errors]
        assert len(auditor.fixes) == 0, [f.message for f in auditor.fixes]
        msp = doc.modelspace()
        polys = msp.query("LWPOLYLINE")
        if params["sheet"] == A:
            assert len(msp) == 6 and len(polys) == 4
            assert {e.dxf.layer for e in msp} == {"OT-LVT-1", "OT-LVT-1-HOLE", "OT-LABELS",
                                                   "OT-RB-1-LINEAR", "OT-WT-1-WALL", "OT-LVT-1-COUNT"}
            assert doc.header["$INSUNITS"] == 2
        else:
            assert len(msp) == 1 and polys[0].closed
            assert doc.header["$INSUNITS"] == 6
        assert [ly.dxf.name for ly in doc.layers][0] == "0"
        assert re.match(r"^AC1015$", doc.dxfversion)


def test_pending_ai_geometry_never_leaks_into_accepted_cad_export(ws):
    client, root = ws
    doc = _ann()
    doc["conditions"].append({"id": "pending", "finish_tag": "UNREVIEWED-ONLY"})
    doc["shapes"].append({"id": "p1", "sheet_id": A, "condition_id": "pending",
                          "measure_role": "count", "verts_norm": [[.7, .7]],
                          "origin": {"reviewed": False, "method": "mcp_agent_v1"}})
    doc["shapes"].append({"id": "p2", "sheet_id": "pending.pdf", "condition_id": "pending",
                          "measure_role": "linear", "verts_norm": [[.1, .1], [.2, .1]],
                          "origin": {"reviewed": False}})
    doc["sheets"].append({"sheet_id": "pending.pdf", "units_per_px": UPP})
    (root / "p1/takeoff_canvas/annotations.json").write_text(json.dumps(doc))
    result = client.get("/api/projects/p1/canvas/dxf", params={"sheet": A})
    assert result.status_code == 200, result.text
    assert result.headers["X-Spline-Excluded-Pending-Shapes"] == "1"
    assert "UNREVIEWED-ONLY" not in result.text
    assert len(_entities(result.text)) == 6  # all existing human geometry stays
    all_sheets = client.get("/api/projects/p1/canvas/dxf")
    assert all_sheets.headers["X-Spline-Excluded-Pending-Shapes"] == "2"
    with zipfile.ZipFile(io.BytesIO(all_sheets.content)) as archive:
        assert len(archive.namelist()) == 2
        assert all(b"UNREVIEWED-ONLY" not in archive.read(name) for name in archive.namelist())
    assert client.get("/api/projects/p1/canvas/dxf", params={"sheet": "pending.pdf"}).status_code == 409
    # Export is read-only: pending work is retained for later human review.
    assert json.loads((root / "p1/takeoff_canvas/annotations.json").read_text()) == doc


def test_the_assistant_exports_the_marked_set(ws):
    """Multi-Trade timed test 2026-10-18: "export the marked set" had no assistant tool. export_marked_set is the canvas
    Export button's twin: binary kind, the same route, sheet carried as query, the agent token passes the gate."""
    client, _ = ws
    spec = agent_tools.BY_NAME["export_marked_set"]
    assert spec["kind"] == "binary" and spec["method"] == "GET"
    path, params, body = agent_tools._build(spec, "p1", {"sheet": A})
    assert path == "/api/projects/p1/canvas/export" and params == {"sheet": A} and body is None
    r = client.get(path, params=params, headers=HDR)
    assert r.status_code == 200 and r.content[:5] == b"%PDF-"
    whole = client.get("/api/projects/p1/canvas/export", headers=HDR)
    assert whole.status_code == 200 and "marked set" in whole.headers["content-disposition"]


def test_include_pencil_draws_the_unreviewed_shapes_and_counts_them(ws):
    # the open-source MCP's DXF (MCP audit 2026-12-02 ask 4): headless, nobody keeps the agent's shapes, so the OS-shaped
    # export draws them and says how many are unreviewed; the default export above still leaves them out
    client, root = ws
    doc = _ann()
    doc["conditions"].append({"id": "pending", "finish_tag": "UNREVIEWED-ONLY"})
    doc["shapes"].append({"id": "p1", "sheet_id": A, "condition_id": "pending", "measure_role": "count",
                          "verts_norm": [[.7, .7]], "origin": {"reviewed": False, "method": "mcp_agent_v1"}})
    (root / "p1/takeoff_canvas/annotations.json").write_text(json.dumps(doc))
    r = client.get("/api/projects/p1/canvas/dxf", params={"sheet": A, "include_pencil": True})
    assert r.status_code == 200, r.text
    assert r.headers["X-Spline-Unreviewed-Shapes"] == "1" and r.headers["X-Spline-Excluded-Pending-Shapes"] == "0"
    assert "UNREVIEWED-ONLY" in r.text


def test_the_assistant_marked_set_follows_the_export_menu_rule(ws):
    """The canvas Export menu prints kept work only and refuses a set with nothing kept, pointing at Keep. The
    assistant's export_marked_set is the same route: by default it leaves the suggestions out and its result says how
    many and that Keep puts them in; with include_pencil the file carries the same X-Spline-Unreviewed-Shapes flag the
    DXF export sets, so the assistant hands it over as containing unreviewed shapes, never as kept work."""
    from agent_runtime.transport import backend_transport
    client, root = ws
    doc = _ann()
    doc["shapes"].append({"id": "p1", "sheet_id": A, "condition_id": "c1", "measure_role": "count",
                          "verts_norm": [[.7, .7]], "origin": {"reviewed": False, "method": "agent"}})
    (root / "p1/takeoff_canvas/annotations.json").write_text(json.dumps(doc))
    menu = client.get("/api/projects/p1/canvas/export", headers=HDR)
    assert menu.status_code == 200 and menu.headers["X-Spline-Excluded-Pending-Shapes"] == "1"
    assert "X-Spline-Unreviewed-Shapes" not in menu.headers
    with backend_transport(lambda **_kw: TestClient(main.app)):
        kept = agent_tools._run_tool("p1", "export_marked_set", {}, "")["json"]
        assert kept["ok"] and kept["excluded_pending_shapes"] == 1 and "Keep" in kept["excluded_pending_note"]
        assert "unreviewed_shapes" not in kept
        draft = agent_tools._run_tool("p1", "export_marked_set", {"include_pencil": True}, "")["json"]
        assert draft["unreviewed_shapes"] == 1 and "say so" in draft["unreviewed_note"]
        assert draft["excluded_pending_shapes"] == 0 and "excluded_pending_note" not in draft
        # nothing kept: refused like the menu, with the same pointer to Keep
        doc["shapes"] = [s for s in doc["shapes"] if s["id"] == "p1"]
        doc["markups"] = []
        (root / "p1/takeoff_canvas/annotations.json").write_text(json.dumps(doc))
        assert client.get("/api/projects/p1/canvas/export", headers=HDR).status_code == 409
        with pytest.raises(agent_tools.ToolError, match="Keep them on the canvas"):
            agent_tools._run_tool("p1", "export_marked_set", {}, "")
    desc = agent_tools.BY_NAME["export_marked_set"]["description"]
    assert "Export menu" in desc and "Keep them first" in desc
