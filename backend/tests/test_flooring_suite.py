"""The Flooring suite (backend/suites/flooring): moved modules keep their old paths, flooring-only routes
and tools are gated by the suite switch, and the core keeps working with flooring OFF."""
import importlib
import sys

import pytest
from fastapi.testclient import TestClient

import agent_tools
import main
import suites
import users
from modules.estimator_guide.engines import risk, takeoff

SUITE_OFF = {"detail": {"code": "suite_off", "suite": "flooring",
                        "message": "The Flooring suite is off for this company."}}
GATED = [
    ("post", "/api/projects/p1/canvas/derive-base"),
    ("post", "/api/projects/p1/canvas/derive-transitions"),
    ("post", "/api/projects/p1/canvas/roll-setup"),
    ("post", "/api/projects/p1/attic-stock"),
    ("post", "/api/projects/p1/final-parse"),
    ("post", "/api/projects/p1/reassess"),
]
CORE = [
    ("get", "/api/projects/p1/canvas/wall-model"),
    ("post", "/api/projects/p1/canvas/symbol-sweep"),
    ("post", "/api/projects/p1/canvas/trace-line"),
    ("post", "/api/projects/p1/canvas/parse-schedule"),
    # the floor model (vision room finding) is general platform, for every workspace
    ("post", "/api/projects/p1/canvas/floor-model/start"),
    ("get", "/api/projects/p1/canvas/floor-model/sh_1"),
    ("post", "/api/projects/p1/canvas/floor-model/sh_1/click"),
]
FLOORING_TOOLS = {"derive_base", "derive_transitions", "set_roll_setup", "set_estimating_rule"}
# room detection is general platform: the floor-model tools stay offered with the Flooring suite off
FLOOR_MODEL_TOOLS = {"floor_model_start", "floor_model_status", "floor_model_click"}


def _client():
    c = TestClient(main.app)
    c.cookies.set("spline_session", users.make_token("Pat Manager"))
    return c


@pytest.mark.parametrize("mod", ["trade", "prompts", "attic_stock",
    "engines.risk", "engines.compliance", "engines.spec_gaps", "engines.crossref",
    "engines.sanity", "engines.site_walk"])
def test_old_import_paths_alias_the_moved_modules(mod):
    old = importlib.import_module(f"modules.estimator_guide.{mod}")
    new = importlib.import_module(f"suites.flooring.{mod}")
    assert old is new
    assert sys.modules[f"modules.estimator_guide.{mod}"] is new


def test_recipes_and_risk_rules_resolve_from_the_suite():
    assert takeoff._RECIPE_DIR.parts[-3:] == ("suites", "flooring", "assemblies")
    assert (takeoff._RECIPE_DIR / "carpet.yaml").exists() and takeoff.load_recipes()
    assert risk.RISK_RULES.exists() and "moisture" in risk.RISK_RULES.read_text().lower()


@pytest.mark.parametrize("method,path", GATED)
def test_gated_routes_refuse_when_flooring_is_off(method, path):
    suites.set_enabled(set())
    r = getattr(_client(), method)(path, **({} if method == "get" else {"json": {}}))
    assert r.status_code == 409 and r.json() == SUITE_OFF


@pytest.mark.parametrize("method,path", GATED)
def test_gated_routes_are_not_gated_when_flooring_is_on(method, path):
    r = getattr(_client(), method)(path, **({} if method == "get" else {"json": {}}))
    assert r.status_code != 409 or r.json() != SUITE_OFF


@pytest.mark.parametrize("method,path", CORE)
def test_core_routes_do_not_answer_suite_off(method, path):
    suites.set_enabled(set())
    r = getattr(_client(), method)(path, **({} if method == "get" else {"json": {}}))
    assert r.json() != SUITE_OFF


def test_flooring_tools_vanish_and_are_refused_when_off(monkeypatch):
    monkeypatch.setattr(__import__("floor_model"), "mode", lambda: "gateway")    # the floor-model tools also need their service
    assert FLOORING_TOOLS <= {t["name"] for t in agent_tools.schemas(project_open=True)}
    assert {n for n, s in agent_tools.BY_NAME.items() if s.get("suite") == "flooring"} == FLOORING_TOOLS
    suites.set_enabled(set())
    names = {t["name"] for t in agent_tools.schemas(project_open=True)}
    assert not (FLOORING_TOOLS & names)
    assert {"get_wall_model", "symbol_sweep", "trace_line", "read_room_finish_schedule", "build_estimate", "start_parse"} <= names
    assert FLOOR_MODEL_TOOLS <= names
    for n in FLOORING_TOOLS:
        with pytest.raises(agent_tools.ToolError):
            agent_tools.run_tool("p1", n, {}, "http://x", "t")
