"""The assistant traces floors from the drawing's wall linework (owner 2026-11-06), and measures wall tile on elevations.

- the doctrine no longer tells the model to leave hand tracing to gaps: wall-face tracing is the floor method, flood
  fill never makes a takeoff shape, and the full method is loaded on demand (takeoff_method), not grown into the doctrine;
- takeoff_method returns the method per kind with the company's own rules named as the company's (Settings), never one
  contractor's rules as general practice;
- wall_finish_takeoff on an interior elevation sheet routes to elevation_wall_area instead of "run floor_takeoff first";
- after the turn traced geometry, overlay checks of it have their own image allowance.
"""
import re
import pytest

import agent_tools
import main
import settings
import takeoff_methods
from agent_runtime import suite_scope, tool_catalog, tool_effects

SHEET = "plan.pdf#1"


# ── the doctrine ──────────────────────────────────────────────────────────────────────────────────────────────────────


# ── takeoff_method ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_floor_method_traces_wall_faces_and_never_flood_fills():
    m = takeoff_methods.method("floor")["method"]
    for step in ("get_sheet_vectors", "min_width_pt 0.5", "INNERMOST wall faces", "wall centerline",
                 "casework is never a deduction", "overlay:true", "revise_proposal", "propose_floor_from_walls",
                 "Never use flood fill", "finish tag"):
        assert step in m, step
    assert takeoff_methods.method("rooms")["kind"] == "floor"


def test_the_wall_tile_method_measures_on_the_elevation_at_its_own_scale():
    m = takeoff_methods.method("wall_tile")["method"]
    assert "elevation_wall_area" in m and "ELEVATION's own scale" in m and "never refuse it" in m
    # every template slot is filled; tool-call arguments ({sheet_id: …}) are part of the method's wording
    assert not re.search(r"\{[a-z_]+\}", m), re.findall(r"\{[a-z_]+\}", m)


def test_company_rules_come_from_settings_and_are_named_as_the_companys():
    plain = takeoff_methods.method("base", {})
    assert "follows the documents" in plain["method"] and "pooled" in plain["method"]
    theirs = takeoff_methods.method("base", {"base_behind_appliances": "run", "transition_sticks": "per_doorway"})
    assert "continues behind appliances (this company's rule" in theirs["method"]
    assert "own whole stick" in theirs["method"] and theirs["company_rules"]["transition_sticks"] == "per_doorway"
    trim = takeoff_methods.method("wall_tile", {"wall_tile_top_trim": "each_field"})
    assert "This company's rule" in trim["method"] and "every wall-tile field" in trim["method"]
    assert "every wall-tile field" not in takeoff_methods.method("wall_tile", {})["method"]
    with pytest.raises(ValueError):
        takeoff_methods.method("roof")


def test_the_company_settings_keep_only_known_choices(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "_path", lambda: tmp_path / "settings.json")
    out = settings.update_settings(base_behind_appliances="gap", wall_tile_top_trim="each_field")
    assert out["base_behind_appliances"] == "gap" and out["wall_tile_top_trim"] == "each_field"
    out = settings.update_settings(base_behind_appliances="sometimes", wall_tile_top_trim="")
    assert out["base_behind_appliances"] == "gap" and out["wall_tile_top_trim"] == "each_field"


def test_the_tool_is_registered_and_offered_with_the_takeoff_tools(monkeypatch):
    spec = agent_tools.BY_NAME["takeoff_method"]
    assert spec["kind"] == "read"
    assert "takeoff_method" in tool_effects.CONTRACTS
    for profile in ("flooring", "drywall", "wall_finishes"):
        assert "takeoff_method" in suite_scope.tool_names(profile, ""), profile
    assert "takeoff_method" in tool_catalog.TAKEOFF_CORE
    # every suite loads it now (2026-11-08: a floor takeoff on a General project must be traceable with the model off)
    for profile in ("general", "doors_windows", "electrical", "plumbing", "ceilings"):
        assert "takeoff_method" in suite_scope.tool_names(profile, "take off the floors"), profile
    monkeypatch.setattr(settings, "get_settings", lambda: {"wall_tile_top_trim": "each_field"})
    out = agent_tools.run_tool("p1", "takeoff_method", {"kind": "wall_tile"}, "http://127.0.0.1:1")
    assert out["json"]["kind"] == "wall_tile" and out["json"]["company_rules"] == {"wall_tile_top_trim": "each_field"}
    with pytest.raises(agent_tools.ToolError):
        agent_tools.run_tool("p1", "takeoff_method", {"kind": "roof"}, "http://127.0.0.1:1")


# ── wall tile on the elevations ───────────────────────────────────────────────────────────────────────────────────────

def test_wall_finish_takeoff_on_an_elevation_sheet_routes_to_elevation_wall_area(monkeypatch):
    rows = [{"sheet_id": "A610.pdf#1", "sheet_no": "A610", "title": "INTERIOR ELEVATIONS"}]
    monkeypatch.setattr(main, "_elevation_sheets", lambda pid: rows)
    out = main._wall_finish_no_rooms("p1", "A610.pdf#1")
    assert out["status"] == "elevation_sheet" and "elevation_wall_area" in out["next"]
    assert "floor_takeoff first" not in out["next"]
    plan = main._wall_finish_no_rooms("p1", "A101.pdf#1")
    assert plan["status"] == "no_rooms" and "A610" in plan["next"] and "elevation_wall_area" in plan["next"]
    monkeypatch.setattr(main, "_elevation_sheets", lambda pid: [])
    assert "elevation_wall_area" not in main._wall_finish_no_rooms("p1", "A101.pdf#1")["next"]


def test_elevation_sheets_come_from_the_index_titles(monkeypatch):
    import plan_index
    monkeypatch.setattr(plan_index, "summary", lambda pid, sheets=True: {"sheets": [
        {"sheet_id": "a", "title": "INTERIOR ELEVATIONS"}, {"sheet_id": "b", "title": "FLOOR PLAN"},
        {"sheet_id": "c", "title": "INTER. ELEV.", "superseded_by": "d"}, {"sheet_id": "e", "role": "elevation"}]})
    assert [r["sheet_id"] for r in main._elevation_sheets("p1")] == ["a", "e"]


# ── overlay checks after tracing ──────────────────────────────────────────────────────────────────────────────────────


# ── the Flooring suite's whole-sheet bar (owner 2026-11-07) ───────────────────────────────────────────────────────────

def test_every_floor_method_carries_the_whole_sheet_bar_whatever_the_suite():
    """2026-11-08: the whole-sheet traced bar (the spline-traced-takeoff skill) was Flooring-suite only, and the sandbox
    demo opens on General, so a visitor's floor takeoff never got it. Now every floor method carries it."""
    plain = takeoff_methods.method("floor")["method"]
    for rule in ("FILL every real room", "each shower stall", "BALCONY", "NIC", "LEAVE OUT", "chases, shafts",
                 "open to below", "SPLIT only where something is drawn", "cut at view edge",
                 "measure_role deduct", "EACH UNIT FROM ITS OWN LINES", "retry at 0.3, then 0.2",
                 "5-15 rooms", "withdraw_proposal", "timed out may have", "THE WHOLE SHEET", "SHEET CHECK",
                 "floor-area table", "UNASSIGNED FINISH"):
        assert rule in plain, rule
    for suite in ("flooring", "general", "drywall", "roofing", None):
        assert takeoff_methods.method("floor", {}, suite)["method"] == plain
    assert "reported, never guessed" not in plain and "never mention the model" in plain
    assert takeoff_methods.method("base", {}, "flooring") == takeoff_methods.method("base", {})
    assert takeoff_methods.method("wall_tile", {}, "flooring") == takeoff_methods.method("wall_tile", {})


def test_the_tool_result_fits_and_carries_the_bar_in_every_suite(monkeypatch):
    import json
    monkeypatch.setattr(settings, "get_settings", lambda: {})
    for profile in ("flooring", "general"):
        monkeypatch.setattr(suite_scope, "project_profile", lambda project_id, p=profile: p)
        out = agent_tools._h_takeoff_method("p1", {"kind": "floor"}, "", "", [])["json"]
        assert "SHEET CHECK" in out["method"]
        assert len(json.dumps(out)) < agent_tools.BY_NAME["takeoff_method"]["result_limit"]

    def broken(project_id):
        raise RuntimeError("no record")
    monkeypatch.setattr(suite_scope, "project_profile", broken)
    assert "SHEET CHECK" in agent_tools._h_takeoff_method("p1", {"kind": "floor"}, "", "", [])["json"]["method"]


def test_doors_windows_and_general_methods_carry_the_same_bar():
    """owner 2026-11-08: the assistant takes off doors & windows and any other trade with the same skill as floors:
    the one-call tool, the whole set, eyes on every result, misses fixed, totals reconciled, judgment calls reported."""
    dw = takeoff_methods.method("doors")
    assert dw["kind"] == "doors_windows" and takeoff_methods.method("windows")["kind"] == "doors_windows"
    for rule in ("doors_windows_takeoff", "THE WHOLE SET", "overlay:true", "needs_you", "NO SCHEDULE", "RECONCILE",
                 "propose_takeoff a measure_role count", "withdraw_proposal"):
        assert rule in dw["method"], rule
    gen = takeoff_methods.method("plumbing")
    assert gen["kind"] == "general" and takeoff_methods.method("general")["method"] == gen["method"]
    for rule in ("SCOPE FROM THE DOCUMENTS", "trade_takeoff", "symbol_sweep", "THE WHOLE SET", "LOOK AT EVERY BATCH",
                 "RECONCILE", "Never flood fill"):
        assert rule in gen["method"], rule
    import agent_tools
    names = set(agent_tools.BY_NAME)
    for text in (dw["method"], gen["method"]):           # every tool the methods name is a real assistant tool
        for tool in ("doors_windows_takeoff", "find_text", "propose_takeoff", "withdraw_proposal", "revise_proposal",
                     "trade_takeoff", "count_takeoff", "symbol_sweep", "propose_symbol_count", "ceiling_takeoff",
                     "framing_takeoff", "trace_line", "get_sheet_vectors", "query_table", "raise_decision"):
            if tool in text:
                assert tool in names, tool
    assert set(agent_tools.BY_NAME["takeoff_method"]["input_schema"]["properties"]["kind"]["enum"]) == set(takeoff_methods.KINDS)
    from agent_runtime import suite_scope
    for group in (suite_scope.DOORS, suite_scope.ELECTRICAL, suite_scope.PLUMBING, suite_scope.CEILINGS, suite_scope.WALLS):
        assert "takeoff_method" in group
