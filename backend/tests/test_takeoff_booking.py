"""Every takeoff reply names the trade(s) its work went to (takeoff_booking.py, phase 5 2026-11-20): `booked_to` plus one
line in `next`. It is done once, in the shared write path (the condition and agent-shape seams record; _receipt and
_shapes_receipt report), so a new tool gets it by writing through them. The Conditions panel's trade filter is strict
(owner, 2026-10-31): the reply is how the person hears where the work is. Fictional data."""
from __future__ import annotations

import ast
import inspect
import json
import sys
from pathlib import Path

import pytest

import agent_tools
import main
import takeoff_booking

BACKEND = Path(main.__file__).resolve().parent
WRITES = {"_trade_condition", "_add_condition_for", "_append_agent_shapes", "_propose_or_refuse"}
REPORTS = {"_receipt", "_shapes_receipt", "_with_booking"}


def _routes(routes, out):
    for r in routes:
        if type(r).__name__ == "_IncludedRouter":
            _routes(r.original_router.routes, out)
        elif hasattr(r, "endpoint") and getattr(r, "methods", None):
            for m in r.methods:
                out[(r.path, m)] = r.endpoint
    return out


_TREES: dict = {}


def _functions(module_name: str) -> dict:
    if module_name not in _TREES:
        path = Path(sys.modules[module_name].__file__)
        tree = ast.parse(path.read_text())
        _TREES[module_name] = {n.name: n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    return _TREES[module_name]


def _reach(module_name: str, name: str, depth: int = 5, seen: set | None = None) -> set:
    """Every function name reachable from `name` (its module's functions and main's), a few calls deep."""
    seen = seen if seen is not None else set()
    for mod in (module_name, "main"):
        fn = _functions(mod).get(name)
        if fn is None or (mod, name) in seen or depth < 0:
            continue
        seen.add((mod, name))
        for call in ast.walk(fn):
            if isinstance(call, ast.Call):
                callee = call.func.id if isinstance(call.func, ast.Name) else (
                    call.func.attr if isinstance(call.func, ast.Attribute) else None)
                if callee:
                    seen.add((None, callee))          # a call by name, resolved below when it is a function here
                    _reach(module_name, callee, depth - 1, seen)
    return {n for _, n in seen}


def _write_tools():
    routes = _routes(main.app.router.routes, {})
    for tool in agent_tools.TOOLS:
        method = tool.get("method", "GET")
        if method == "GET":
            continue
        endpoint = routes.get((tool["path"], method))
        if endpoint is None:
            # an in-process handler (run_takeoff: a procedure whose writes are loopback requests through TurnCaller)
            handler = tool.get("handler")
            assert handler, f"{tool['name']}: no route {method} {tool['path']} and no handler"
            fn = getattr(agent_tools, f"_h_{handler}", None)
            assert fn is not None, f"{tool['name']}: handler _h_{handler} not found"
            reached = _reach("agent_tools", fn.__name__)
            if reached & (WRITES | {"TurnCaller", "Loopback"}):
                yield tool["name"], fn, reached | ({"_with_booking"} if "from_caller" in reached else set())
            continue
        reached = _reach(endpoint.__module__, endpoint.__name__)
        if reached & WRITES:
            yield tool["name"], endpoint, reached


# A condition-writing tool whose reply is not a takeoff receipt, with why. Keep this list short and explained.
NOT_A_TAKEOFF_REPLY = {
    "add_condition": "adds one condition by name; its reply is the condition itself, and the chat names the trade it picked",
}


def test_every_tool_that_writes_conditions_or_takeoff_names_the_trade_in_its_reply():
    tools = list(_write_tools())
    names = {name for name, _, _ in tools}
    # the takeoff tools this was asked for are all in the loop (a rename must not drop one silently)
    for expected in ("count_takeoff", "trade_takeoff", "ceiling_takeoff", "framing_takeoff", "roof_takeoff",
                     "wall_finish_takeoff", "painter_trim_takeoff", "elevation_wall_area", "doors_windows_takeoff",
                     "propose_takeoff", "propose_symbol_count", "trace_line", "run_takeoff"):
        assert expected in names, f"{expected} is not found as a condition/takeoff writer: {sorted(names)}"
    missing = [name for name, _, reached in tools if not reached & REPORTS and name not in NOT_A_TAKEOFF_REPLY]
    assert not missing, f"these tools write conditions or takeoff but do not reply through _receipt/_shapes_receipt: {missing}"


def test_the_seam_names_the_trades_of_what_this_request_wrote(tmp_path, monkeypatch):
    import store
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1" / "takeoff_canvas").mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Fictional", "work_packages": [
        {"id": "general", "label": "General", "trade": "general"}, {"id": "plumbing", "label": "Plumbing", "trade": "plumbing"},
        {"id": "doors-windows", "label": "Doors & windows", "trade": "doors_windows"}], "active_work_package_id": "general"}))
    (tmp_path / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps({"conditions": [
        {"id": "c-p", "finish_tag": "P-1", "work_package_id": "plumbing"},
        {"id": "c-d", "finish_tag": "DR-CHECK", "work_package_id": "doors-windows"},
        {"id": "c-old", "finish_tag": "LVT-1"}], "shapes": []}))
    token = takeoff_booking._RECORD.set({"project": None, "ids": []})
    try:
        out = main._receipt({"status": "done", "proposed_count": 0, "next": "x."})
        assert "booked_to" not in out                                     # nothing written: nothing named
        takeoff_booking.record("p1", ["c-d", "c-old", "c-p", "c-d"])
        takeoff_booking.record("other", ["c-x"])                          # another project's ids never mix in
        out = main._receipt({"status": "done", "proposed_count": 2, "next": "x."})
        assert out["booked_to"] == ["Doors & windows", "Plumbing"]
        assert out["next"].endswith("Booked to the Doors & windows and Plumbing trades: tell the person it is listed under "
                                    "Doors & windows / Plumbing in the Conditions panel.")
        assert main._shapes_receipt({"proposed": 1})["booked_to"] == ["Doors & windows", "Plumbing"]
    finally:
        takeoff_booking._RECORD.reset(token)
    # a reply this request did not write (floor_takeoff joining another request's run): its shapes' conditions
    ann = json.loads((tmp_path / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    ann["shapes"] = [{"id": "s-1", "condition_id": "c-p"}]
    (tmp_path / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(ann))
    token = takeoff_booking._RECORD.set({"project": None, "ids": []})
    try:
        assert main._with_booking({"shape_ids": ["s-1"], "next": ""}, "p1")["booked_to"] == ["Plumbing"]
    finally:
        takeoff_booking._RECORD.reset(token)
    # outside a request nothing is recorded
    takeoff_booking.record("p1", ["c-p"])
    assert takeoff_booking.recorded() == (None, [])


def test_each_request_starts_its_own_record_and_a_real_tool_reports_through_it(tmp_path, monkeypatch):
    """Two agent-shape calls on a project with packages: each names only its own write's trade."""
    from fastapi.testclient import TestClient
    import config
    import store
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", "test-agent-token")
    (tmp_path / "p1" / "takeoff_canvas").mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Fictional", "work_packages": [
        {"id": "general", "label": "General", "trade": "general"}, {"id": "plumbing", "label": "Plumbing", "trade": "plumbing"}],
        "active_work_package_id": "general"}))
    (tmp_path / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps({
        "schema": "spline.takeoff_canvas.v1", "project_id": "p1", "sheets": [{"sheet_id": "plan.pdf", "units_per_px": 0.05}],
        "conditions": [{"id": "c-p", "finish_tag": "P-1", "measure_kind": "count", "work_package_id": "plumbing"},
                       {"id": "c-g", "finish_tag": "G-1", "measure_kind": "count", "work_package_id": "general"}],
        "shapes": []}))
    client = TestClient(main.app)
    client.cookies.clear()
    hdr = {"X-Spline-Agent-Token": "test-agent-token"}
    shape = lambda cid, x: {"sheet_id": "plan.pdf", "condition_id": cid, "measure_role": "count", "verts_norm": [[x, 0.5]]}  # noqa: E731
    r = client.post("/api/projects/p1/canvas/agent-shapes", json={"shapes": [shape("c-p", 0.2)]}, headers=hdr)
    assert r.status_code == 200, r.text
    assert r.json()["booked_to"] == ["Plumbing"] and "Booked to the Plumbing trade" in r.json()["next"]
    r = client.post("/api/projects/p1/canvas/agent-shapes", json={"shapes": [shape("c-g", 0.4)]}, headers=hdr)
    assert r.status_code == 200, r.text
    assert r.json()["booked_to"] == ["General"]                       # the first request's Plumbing does not leak in
