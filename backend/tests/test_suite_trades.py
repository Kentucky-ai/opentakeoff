"""Plumbing / Electrical / Doors & Windows suites: the package, the tool gate that follows the project's enabled packages
(same rule as Flooring after #494), the trade guidance, and the work package a count tool books to (2026-10-18)."""
import pytest
from fastapi.testclient import TestClient

import agent_tools
import main
import project_scope
import settings
import store
import suites
from suites.registry import DEFINITIONS

GENERAL = {"id": "general", "label": "General takeoff", "trade": "general"}
PLUMBING = {"id": "plumbing", "label": "Plumbing", "trade": "plumbing", "suite_id": "plumbing"}
ELECTRICAL = {"id": "electrical", "label": "Electrical", "trade": "electrical", "suite_id": "electrical"}
FLOOR = {"id": "floors", "label": "Flooring", "trade": "flooring", "suite_id": "flooring"}


@pytest.fixture(autouse=True)
def isolated_projects(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")


def create(packages):
    r = TestClient(main.app).post("/api/projects", json={"name": "Fictional Trades", "work_packages": packages,
                                                         "active_work_package_id": packages[0]["id"]})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _names(pid):
    return {t["name"] for t in agent_tools.schemas(project_id=pid)}


def _trade_enum(pid):
    schema = next((s for s in agent_tools.schemas(project_id=pid) if s["name"] == "trade_takeoff"), None)
    return schema and schema["input_schema"]["properties"]["trade"]["enum"]


def test_plumbing_definition_and_default_on():
    d = DEFINITIONS["plumbing"]
    assert (d.version, d.trades, d.measurements, d.tools) == ("1", ("plumbing",), ("count",), ("trade_takeoff",))
    assert d.available and d.support_level == "automatic_fixture_counts" and d.automation_status == "experimental"
    assert "plumbing" in suites.DEFAULT_ON and suites.KNOWN["plumbing"]["label"] == "Plumbing"
    project_scope.WorkPackage.model_validate(PLUMBING)                       # the package's trade belongs to its suite
    with pytest.raises(ValueError):
        project_scope.WorkPackage.model_validate({**PLUMBING, "trade": "electrical"})


def test_trade_takeoff_stays_available_on_every_project_for_every_trade():
    suites.set_enabled({"flooring", "plumbing"})
    for packages in ([GENERAL], [GENERAL, FLOOR], [GENERAL, PLUMBING]):
        pid = create(packages)
        assert {"plumbing", "electrical", "lighting", "mechanical"} <= set(_trade_enum(pid))
    suites.set_enabled({"flooring"})
    assert "plumbing" in _trade_enum(create([GENERAL]))          # even with the company switch off


def test_plumbing_and_electrical_are_part_of_general_takeoff():
    """owner 2026-10-18: "merge electrical and plumbing into general takeoff suite so they arent standalone any more".
    The company switch cannot turn them off, a General package carries them for a company that bids them (owner
    2026-10-31: nothing they did not select), a Flooring-only project does not, and a project that closes the suite
    still closes it."""
    suites.set_enabled({"flooring"})
    roofer = create([GENERAL])
    assert not suites.is_available("plumbing", roofer) and not suites.is_available("electrical", roofer)   # not picked
    settings.update_settings(trades_in_scope=["plumbing", "electrical"])
    general, floor_only = create([GENERAL]), create([FLOOR])
    assert suites.is_available("plumbing", general) and suites.is_available("electrical", general)
    assert not suites.is_available("plumbing", floor_only) and "plumbing" in _trade_enum(floor_only)   # the tool stays
    assert suites.is_available("plumbing", create([GENERAL, PLUMBING]))            # a project made with the old package
    store.update_project(general, closed_suites=["plumbing"])
    assert not suites.is_available("plumbing", general)
    assert {"plumbing", "electrical"} <= suites.enabled() and {"plumbing", "electrical"}.isdisjoint(
        {s["name"] for s in suites.listing()})


def test_capabilities_list_the_plumbing_suite():
    suites.set_enabled({"flooring", "plumbing"})
    pid = create([GENERAL, PLUMBING])
    view = TestClient(main.app).get(f"/api/projects/{pid}/capabilities").json()
    row = next(s for s in view["suites"] if s["id"] == "plumbing")
    assert row["state"] == "available" and row["enabled"] and not row["selected"] and row["label"] == "Plumbing"
    assert row["support_level"] == "automatic_fixture_counts"


def test_guidance_rides_along_only_for_a_project_with_the_package():
    from suites.plumbing import guidance
    suites.set_enabled({"flooring", "plumbing"})
    assert guidance(create([GENERAL]), store.get_project(create([GENERAL]))) == ""   # the company does not bid plumbing
    settings.update_settings(trades_in_scope=["plumbing"])
    ticked, plain = create([GENERAL]), create([FLOOR])                 # General carries the company's plumbing
    text = guidance(ticked, store.get_project(ticked))
    assert "trade_takeoff" in text and "needs_you" in text and len(text) < 1800
    assert guidance(plain, store.get_project(plain)) == ""


def test_a_count_tool_books_to_the_suite_package_when_there_is_one_else_a_plain_package():
    suites.set_enabled({"flooring", "plumbing"})
    ticked = create([GENERAL, PLUMBING])
    assert main._package_for_trade(ticked, project_scope.projection(store.get_project(ticked)), "plumbing")["id"] == "plumbing"
    pid = create([GENERAL])
    ctx = project_scope.projection(store.get_project(pid))
    package = main._package_for_trade(pid, ctx, "plumbing")
    assert (package["trade"], package["suite_id"]) == ("plumbing", None)       # today's behaviour, no suite
    again = main._package_for_trade(pid, project_scope.projection(store.get_project(pid)), "plumbing")
    assert again["id"] == package["id"]


def test_create_project_tool_maps_a_plumbing_trade_to_its_suite(monkeypatch):
    monkeypatch.setattr(agent_tools, "_board", lambda *a, **k: [])
    sent = {}
    monkeypatch.setattr(agent_tools, "_loopback", lambda *a, **k: sent.update(body=k.get("body")) or None)
    monkeypatch.setattr(agent_tools, "_json_of", lambda r: {"id": "x"})
    agent_tools._h_create_project(None, {"name": "Fictional", "trades": ["plumbing", "paint"]}, "http://x", "t", [])
    assert [(p["trade"], p["suite_id"]) for p in sent["body"]["work_packages"]] == [("plumbing", "plumbing"), ("paint", None)]


def _runs_past_the_suite_gate(pid, tool, args):
    """The call is not refused for its suite (it then fails reaching the unreachable loopback server, which is the point)."""
    try:
        agent_tools.run_tool(pid, tool, args, "http://invalid.local")
    except agent_tools.ToolError as e:
        assert "suite" not in str(e).lower(), str(e)
    except Exception:       # noqa: BLE001 - the loopback itself failing is past the gate
        pass


def test_a_general_only_project_can_still_run_trade_takeoff_plumbing():
    suites.set_enabled({"flooring", "plumbing"})
    pid = create([GENERAL])
    assert "trade_takeoff" in _names(pid)
    _runs_past_the_suite_gate(pid, "trade_takeoff", {"trade": "plumbing"})


def test_electrical_definition_and_default_on():
    d = DEFINITIONS["electrical"]
    assert (d.version, d.trades, d.tools) == ("1", ("electrical", "lighting"), ("symbol_sweep", "trade_takeoff"))
    assert d.available and d.automation_status == "experimental" and "electrical" in suites.DEFAULT_ON
    project_scope.WorkPackage.model_validate(ELECTRICAL)
    project_scope.WorkPackage.model_validate({**ELECTRICAL, "trade": "lighting"})


def test_a_general_only_project_can_still_run_the_electrical_trades():
    suites.set_enabled({"flooring", "plumbing", "electrical"})
    pid = create([GENERAL])
    assert "symbol_sweep" in _names(pid) and {"electrical", "lighting"} <= set(_trade_enum(pid))
    assert "electrical_takeoff" not in _names(pid)          # gone 2026-10-29: devices are counted by the symbol sweep
    _runs_past_the_suite_gate(pid, "trade_takeoff", {"trade": "lighting"})
    suites.set_enabled({"flooring"})
    assert "symbol_sweep" in _names(pid)


def test_lighting_conditions_join_the_electrical_package_when_there_is_one():
    suites.set_enabled({"flooring", "plumbing", "electrical"})
    pid = create([GENERAL, ELECTRICAL])
    assert main._package_for_trade(pid, project_scope.projection(store.get_project(pid)), "lighting")["id"] == "electrical"
    bare = create([GENERAL])
    made = main._package_for_trade(bare, project_scope.projection(store.get_project(bare)), "lighting")
    assert (made["trade"], made["suite_id"]) == ("lighting", None)             # today's behaviour


def test_electrical_guidance_is_short_and_only_for_the_package():
    from suites.electrical import guidance
    suites.set_enabled({"flooring", "plumbing", "electrical"})
    settings.update_settings(trades_in_scope=["electrical"])
    ticked, plain = create([GENERAL]), create([FLOOR])                 # General carries the company's electrical
    text = guidance(ticked, store.get_project(ticked))
    assert "symbol_sweep" in text and "needs_you" in text and "trade_takeoff" in text and len(text) < 2000
    assert "electrical_takeoff" not in text
    assert guidance(plain, store.get_project(plain)) == ""


DOORS = {"id": "doors_windows", "label": "Doors & Windows", "trade": "doors_windows", "suite_id": "doors_windows"}


def test_doors_windows_definition_guidance_and_the_tool_on_every_project():
    from suites.doors_windows import guidance
    d = DEFINITIONS["doors_windows"]
    assert (d.version, d.trades, d.tools) == ("1", ("doors_windows", "doors", "windows"), ("doors_windows_takeoff",))
    assert d.available and d.automation_status == "experimental" and "doors_windows" in suites.DEFAULT_ON
    suites.set_enabled({"flooring", "doors_windows"})
    ticked, plain = create([GENERAL, DOORS]), create([GENERAL, FLOOR])
    assert "doors_windows_takeoff" in _names(ticked) and "doors_windows_takeoff" in _names(plain)
    text = guidance(ticked, store.get_project(ticked))
    assert "doors_windows_takeoff" in text and "needs_you" in text and len(text) < 2000
    assert guidance(plain, store.get_project(plain)) == ""
    suites.set_enabled({"flooring"})
    assert "doors_windows_takeoff" in _names(ticked)


def test_a_general_only_project_can_still_run_doors_windows_takeoff():
    suites.set_enabled({"flooring"})
    pid = create([GENERAL])
    assert "doors_windows_takeoff" in _names(pid)
    _runs_past_the_suite_gate(pid, "doors_windows_takeoff", {})


def test_a_doors_condition_joins_the_doors_windows_package_when_there_is_one():
    suites.set_enabled({"flooring", "doors_windows"})
    bare = create([GENERAL])
    made = main._package_for_trade(bare, project_scope.projection(store.get_project(bare)), "doors_windows")
    assert (made["trade"], made["suite_id"]) == ("doors_windows", None)        # no package yet: today's behaviour
    assert made["label"] == "Doors & windows"            # the catalogue's name, never the raw id ("Doors_Windows")
    for trade, label in (("fire alarm", "Fire alarm"), ("hvac", "HVAC")):     # a typed trade reads as its chip would
        assert main._package_for_trade(bare, project_scope.projection(store.get_project(bare)), trade)["label"] == label
    ticked = create([GENERAL, DOORS])
    assert main._package_for_trade(ticked, project_scope.projection(store.get_project(ticked)), "doors_windows")["id"] == "doors_windows"
