"""Base asks reach the base derivation (live 2026-11-07, a restroom proof run on the team workspace: the person asked for
the base three times). Fictional projects only.

- "I added a Flooring work package. Derive the PTB-1 cove base ..." was read as a room lookup (the verb led the second
  sentence), so nothing was measured.
- "Take off the base for the four restrooms" with Doors & windows active skipped the base step; the model ran a
  linear-runs procedure ("generic:PTB-1") on a sheet with no rooms: twelve "which system is network N" decisions.
- Packages with trade "flooring" made while the company Flooring suite was off kept suite_id null, so after the suite
  was switched on derive_base was still never offered; a project made with an "Everything" trade never reached it.
"""
from fastapi.testclient import TestClient

import agent_tools
import floor_auto
import main
import project_scope
import store
import suites
from agent_v2 import record


def _client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    return TestClient(main.app)


def _project(client, packages, active):
    pid = client.post("/api/projects", json={"name": "Fictional restrooms", "work_packages": packages,
                                             "active_work_package_id": active}).json()["id"]
    return pid


# ── the request classifier ──

def test_a_request_verb_leading_a_later_sentence_is_an_action_not_a_lookup():
    for message in ("I added a Flooring work package to the project. Derive the PTB-1 cove base from the four "
                    "restroom floors now, with the door openings read off the plan.",
                    "The canvas trade is on Flooring now. Finish A102, derive the PTB-1 cove base for all four "
                    "restrooms (doors deducted)",
                    "Take off the base for the four restrooms."):
        c = record.classify(message)
        assert c["class"] == "action" and c["write"], (message, c)
    # questions stay questions
    assert record.classify("Where is the PTB-1 base used?")["class"] == "lookup"
    assert record.classify("How is the base derived?")["write"] is False
    assert record.classify("What finish is in room 106? It is the lobby.")["write"] is False


# ── suites: an unstamped flooring package, a catch-all package ──

def test_a_flooring_package_without_a_suite_id_counts_once_the_company_has_flooring_on(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    suites.set_enabled(["doors_windows"])
    pid = _project(client, [{"id": "general", "label": "General", "trade": "general"},
                            {"id": "doors_windows", "label": "Doors & windows", "trade": "doors_windows",
                             "suite_id": "doors_windows"},
                            {"id": "flooring", "label": "Flooring", "trade": "flooring"}], "doors_windows")
    rec = store.get_project(pid)
    assert [p.get("suite_id") for p in rec["work_packages"]] == [None, "doors_windows", None]
    assert not suites.is_available("flooring", pid)                    # the company switch is off
    suites.set_enabled(["doors_windows", "flooring"])
    assert [p["id"] for p in project_scope.suite_packages(rec, "flooring")] == ["flooring"]
    assert suites.is_available("flooring", pid)
    view = {s["id"]: s for s in client.get(f"/api/projects/{pid}/capabilities").json()["suites"]}
    assert view["flooring"]["enabled"] and view["flooring"]["can_execute"]


def test_an_everything_package_reaches_every_suite_the_company_has_on(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    suites.set_enabled(["doors_windows"])
    pid = _project(client, [{"id": "general", "label": "General", "trade": "general"},
                            {"id": "everything", "label": "Everything", "trade": "everything"}], "everything")
    assert not suites.is_available("flooring", pid)
    suites.set_enabled(["doors_windows", "flooring"])
    assert suites.is_available("flooring", pid)
    view = {s["id"]: s for s in client.get(f"/api/projects/{pid}/capabilities").json()["suites"]}
    assert view["flooring"]["can_execute"]
    assert not suites.is_available("drywall", pid)                     # still only what the company has on


# ── the turn: a base ask on a project with rooms runs the flooring steps whichever package is active ──


# ── run_takeoff never takes wall base ──

def _canvas(monkeypatch, conditions):
    monkeypatch.setattr(main, "_read_annotations", lambda project_id: {"conditions": conditions, "shapes": []})


def test_run_takeoff_for_a_base_condition_points_at_derive_base_when_there_are_rooms(monkeypatch):
    _canvas(monkeypatch, [{"id": "c1", "name": "PTB-1", "flooring_type": "base"},
                          {"id": "c2", "name": "PTF-1", "flooring_type": "tile"}])
    rooms = ["plans.pdf#14"]
    monkeypatch.setattr(floor_auto, "floor_sheets", lambda project_id, **_: rooms)
    ran = []
    monkeypatch.setattr("procedures.engine.run", lambda *a, **k: ran.append(a) or {"status": "done"})
    for trade in ("generic:PTB-1", "PTB-1", "base", "generic:wall_base", "cove base"):
        out = agent_tools._h_run_takeoff("p1", {"trade": trade}, "", "", None)["json"]
        assert out["status"] == "use_derive_base" and "derive_base" in out["text"], trade
    assert not ran
    # a floor finish, another trade, or a project with no rooms yet still runs
    agent_tools._h_run_takeoff("p1", {"trade": "generic:PTF-1"}, "", "", None)
    agent_tools._h_run_takeoff("p1", {"trade": "plumbing_fixtures"}, "", "", None)
    rooms.clear()
    agent_tools._h_run_takeoff("p1", {"trade": "generic:PTB-1"}, "", "", None)
    assert len(ran) == 3
