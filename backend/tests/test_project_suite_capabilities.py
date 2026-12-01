"""Real project context narrows suite execution without changing company grants."""
import pytest
from fastapi.testclient import TestClient

import agent_tools
import main
import jobs
import project_scope
import settings
import store
import suites
import users
from agent_runtime import approvals
from test_project_access import team
from test_db import database


GENERAL = {"id": "general", "label": "General takeoff", "trade": "general"}
FLOOR = {"id": "floors", "label": "Flooring", "trade": "flooring", "suite_id": "flooring"}
DRYWALL = {"id": "walls", "label": "Drywall", "trade": "drywall", "suite_id": "drywall"}


@pytest.fixture(autouse=True)
def isolated_projects(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")


def create(client, packages=None):
    body = {"name": "Fictional Mixed Trade Project"}
    if packages is not None:
        body.update(work_packages=packages, active_work_package_id=packages[0]["id"])
    response = client.post("/api/projects", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_legacy_capability_reads_do_not_rewrite_project_or_models():
    client = TestClient(main.app)
    settings.update_settings(trades_in_scope=["flooring"])    # a Flooring company: new projects keep the legacy default
    record = create(client)
    path = store.PROJECTS_DIR / record["id"] / "project.json"
    before = path.read_bytes()
    view = client.get(f"/api/projects/{record['id']}/capabilities").json()
    assert view["legacy_defaults"] and view["active_work_package_id"] == "legacy-flooring"
    assert next(s for s in view["suites"] if s["id"] == "flooring")["can_execute"]
    assert path.read_bytes() == before
    assert not (path.parent / "model.json").exists()


def test_general_project_retains_core_without_turning_flooring_off_company_wide(monkeypatch):
    client = TestClient(main.app)
    record = create(client, [GENERAL])
    pid = record["id"]
    view = client.get(f"/api/projects/{pid}/capabilities").json()
    assert suites.is_on("flooring")
    assert view["core"]["source_browsing"] and view["core"]["company_assemblies"]
    assert {"area", "linear", "count", "surface", "volume"} == set(view["core"]["measurements"])
    # Owner 2026-10-31: a company that did not pick flooring sees no flooring, General or not.
    floor = next(s for s in view["suites"] if s["id"] == "flooring")
    assert floor["state"] == "not_selected" and not floor["can_execute"]
    names = {tool["name"] for tool in agent_tools.schemas(project_id=pid)}
    assert "derive_base" not in names and "search_drawings" in names
    # Owner 2026-10-21: General takeoff reaches every suite of the company's own trades, flooring included.
    settings.update_settings(trades_in_scope=["flooring", "paint"])
    view = client.get(f"/api/projects/{pid}/capabilities").json()
    floor = next(s for s in view["suites"] if s["id"] == "flooring")
    assert floor["state"] == "available" and floor["can_execute"]
    names = {tool["name"] for tool in agent_tools.schemas(project_id=pid)}
    assert "derive_base" in names and "search_drawings" in names
    launches = []
    monkeypatch.setattr(jobs, "start_index", lambda project_id: launches.append(project_id) or {"mode": "index"})
    store.update_project(pid, source_files=["owned.pdf"])
    assert client.post(f"/api/projects/{pid}/parse?mode=index").json()["mode"] == "index"
    assert launches == [pid]
    assert client.post(f"/api/projects/{pid}/parse?mode=extract").status_code == 422


def test_work_packages_coexist_but_selection_cannot_elevate_suite_permission():
    client = TestClient(main.app)
    record = create(client, [FLOOR, DRYWALL, GENERAL])
    pid = record["id"]
    view = client.get(f"/api/projects/{pid}/capabilities").json()
    assert len(view["work_packages"]) == 3
    drywall = next(s for s in view["suites"] if s["id"] == "drywall")
    assert drywall["state"] == "off" and not drywall["can_execute"]
    assert drywall["automation_status"] == "unsupported"
    suites.set_enabled(set())
    assert next(s for s in client.get(f"/api/projects/{pid}/capabilities").json()["suites"]
                if s["id"] == "flooring")["state"] == "off"
    response = client.post(f"/api/projects/{pid}/parse?mode=extract")
    assert response.status_code == 400 and response.json()["detail"] == "upload documents first"
    assert store.get_project(pid)["work_packages"][0]["suite_id"] == "flooring"


def test_package_switch_is_revision_checked_and_invalidates_exact_action_snapshot():
    client = TestClient(main.app)
    record = create(client, [FLOOR, GENERAL])
    pid = record["id"]
    before = approvals.snapshot(pid, None, {})
    body = {"work_packages": [FLOOR, GENERAL], "active_work_package_id": "general", "base_version": 1}
    response = client.put(f"/api/projects/{pid}/work-packages", json=body)
    assert response.status_code == 200 and response.json()["version"] == 2
    assert approvals.snapshot(pid, None, {}) != before
    # owner 2026-10-18: the suite follows the ENABLED packages, so switching the active one to General keeps Flooring.
    assert suites.is_available("flooring", pid)
    assert client.put(f"/api/projects/{pid}/work-packages", json=body).status_code == 409
    assert store.get_project(pid)["work_package_version"] == 2


def test_package_with_saved_scope_cannot_be_removed_or_reassigned():
    from modules.estimator_guide import pipeline
    from modules.estimator_guide.model import ScopeItem, WorksheetModel
    client = TestClient(main.app)
    pid = create(client, [FLOOR, GENERAL])["id"]
    model = WorksheetModel(project_id=pid, scope_items=[ScopeItem(id="saved", work_package_id="floors")])
    pipeline.save_model(pid, model)
    before = pipeline.model_path(pid).read_bytes()
    response = client.put(f"/api/projects/{pid}/work-packages", json={"work_packages": [GENERAL],
        "active_work_package_id": "general", "base_version": 1})
    assert response.status_code == 409 and pipeline.model_path(pid).read_bytes() == before
    assert store.get_project(pid)["work_package_version"] == 1


@pytest.mark.parametrize("pending_shape", [False, True])
@pytest.mark.parametrize("change", ["remove", "trade", "suite"])
@pytest.mark.parametrize("original", [FLOOR, DRYWALL])
def test_saved_canvas_scope_protects_package_before_estimate_commit(pending_shape, change, original):
    client = TestClient(main.app)
    pid = create(client, [original, GENERAL])["id"]
    ann = {"conditions": [{"id": "uncommitted", "trade": original["trade"], "work_package_id": original["id"]}],
           "shapes": [{"id": "pencil", "condition_id": "uncommitted", "sheet_id": "plan.pdf",
                       "verts_norm": [[.1, .1], [.9, .1]], "measure_role": "linear",
                       "origin": {"reviewed": False}}] if pending_shape else []}
    response = client.put(f"/api/projects/{pid}/canvas/annotations", json={**ann, "base_rev": 0})
    assert response.status_code == 200, response.text
    from modules.estimator_guide import pipeline
    assert pipeline.load_model(pid) is None
    before = store.get_project(pid)
    canvas = main._read_annotations(pid)
    package = ({**original, "trade": "paint", "suite_id": None} if change == "trade" else {**original, "suite_id": None})
    packages = [GENERAL] if change == "remove" else [package, GENERAL]
    response = client.put(f"/api/projects/{pid}/work-packages", json={"work_packages": packages,
        "active_work_package_id": "general", "base_version": 1})
    assert response.status_code == 409, response.text
    assert store.get_project(pid) == before
    assert main._read_annotations(pid) == canvas
    assert pipeline.load_model(pid) is None


def test_canvas_package_can_be_renamed_switched_and_have_policies_edited():
    client = TestClient(main.app)
    plumbing = {"id": "pipes", "trade": "plumbing", "label": "Plumbing"}
    pid = create(client, [plumbing, GENERAL, FLOOR])["id"]
    ann = {"conditions": [{"id": "fixture", "trade": "plumbing", "work_package_id": "pipes"}], "shapes": []}
    client.put(f"/api/projects/{pid}/canvas/annotations", json={**ann, "base_rev": 0}).raise_for_status()
    saved = main._read_annotations(pid)
    edited = {**plumbing, "label": "Plumbing installation", "phase": "rough-in", "scope_ownership": "owner_furnished",
              "inclusion": ["Fixture installation"], "exclusion": ["Equipment supply"]}
    response = client.put(f"/api/projects/{pid}/work-packages", json={"work_packages": [edited, GENERAL],
        "active_work_package_id": "general", "base_version": 1})
    assert response.status_code == 200, response.text
    assert response.json()["work_packages"][0]["scope_ownership"] == "owner_furnished"
    assert main._read_annotations(pid) == saved
    # Once its condition is explicitly removed, an unused package can be removed.
    client.put(f"/api/projects/{pid}/canvas/annotations", json={**saved, "conditions": [], "base_rev": saved["rev"]}).raise_for_status()
    response = client.put(f"/api/projects/{pid}/work-packages", json={"work_packages": [GENERAL],
        "active_work_package_id": "general", "base_version": 2})
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("change", ["remove", "trade"])
def test_postgres_canvas_conditions_protect_package_without_local_annotations(team, change):
    ops_tests = pytest.importorskip("test_collab_ops_api")   # Team storage: the private build only
    state, send = ops_tests.state, ops_tests.send
    pid, _ = team
    client = TestClient(main.app)
    client.put(f"/api/projects/{pid}/work-packages", json={"work_packages": [DRYWALL, GENERAL],
        "active_work_package_id": "walls", "base_version": 0}).raise_for_status()
    send(pid, [{"kind": "condition", "op": "create", "id": "wall", "client_op_id": "authored-condition",
        "fields": {"id": "wall", "trade": "drywall", "work_package_id": "walls"}}], state(pid)["seq"]).raise_for_status()
    assert not main._ann_path(pid).exists()
    saved, record = state(pid), store.get_project(pid)
    changed = [GENERAL] if change == "remove" else [{**DRYWALL, "trade": "paint", "suite_id": None}, GENERAL]
    response = client.put(f"/api/projects/{pid}/work-packages", json={"work_packages": changed,
        "active_work_package_id": "general", "base_version": 1})
    assert response.status_code == 409, response.text
    assert state(pid) == saved and store.get_project(pid) == record


def test_unreadable_canvas_refuses_package_change_without_rewriting_project():
    client = TestClient(main.app)
    pid = create(client, [FLOOR, GENERAL])["id"]
    path = main._ann_path(pid); path.parent.mkdir(parents=True, exist_ok=True); path.write_text("{broken")
    saved = store.get_project(pid)
    response = client.put(f"/api/projects/{pid}/work-packages", json={"work_packages": [GENERAL],
        "active_work_package_id": "general", "base_version": 1})
    assert response.status_code == 503 and "annotations could not be read" in response.text
    assert store.get_project(pid) == saved and path.read_text() == "{broken"


@pytest.mark.parametrize("legacy_reference", [None, ""])
def test_unassigned_legacy_condition_does_not_invent_package_ownership(legacy_reference):
    client = TestClient(main.app)
    settings.update_settings(trades_in_scope=["flooring"])    # a Flooring company: the project has no packages of its own
    pid = create(client)["id"]
    ann = {"conditions": [{"id": "old", "work_package_id": legacy_reference}], "shapes": []}
    client.put(f"/api/projects/{pid}/canvas/annotations", json={**ann, "base_rev": 0}).raise_for_status()
    saved = main._read_annotations(pid)
    response = client.put(f"/api/projects/{pid}/work-packages", json={"work_packages": [GENERAL],
        "active_work_package_id": "general", "base_version": 0})
    assert response.status_code == 200, response.text
    assert main._read_annotations(pid) == saved


@pytest.mark.parametrize("packages", [[], [GENERAL, GENERAL], [{**GENERAL, "suite_id": "flooring"}],
    [{**FLOOR, "suite_version": "999"}], [{**GENERAL, "id": "../escape"}], [{**GENERAL, "trade": " "}]])
def test_invalid_packages_are_refused_before_creation(packages):
    response = TestClient(main.app).post("/api/projects", json={"name": "Fictional", "work_packages": packages})
    assert response.status_code == 422


def test_read_only_seat_and_locked_entitlement_keep_inspection_but_refuse_execution(monkeypatch):
    client = TestClient(main.app)
    record = create(client, [FLOOR])
    pid = record["id"]
    client.cookies.set("spline_session", users.make_token("Olive Owner"))
    view = client.get(f"/api/projects/{pid}/capabilities").json()
    assert not view["core"]["can_edit"]
    assert next(s for s in view["suites"] if s["id"] == "flooring")["state"] == "read_only"
    assert client.put(f"/api/projects/{pid}/work-packages", json={"work_packages": [GENERAL],
        "active_work_package_id": "general", "base_version": 1}).status_code == 403


def test_registry_and_project_routes_require_authentication():
    client = TestClient(main.app)
    record = create(client, [GENERAL])
    pid = record["id"]
    catalog = client.get("/api/suites/registry")
    assert catalog.status_code == 200
    assert {entry["id"] for entry in catalog.json()["suites"]} == {"flooring", "plumbing", "electrical", "doors_windows", "drywall",
                                                                      "roofing", "siding", "soffit_fascia", "glazing",
                                                                      "acoustical_ceilings", "insulation"}
    client.cookies.clear()
    assert client.get("/api/suites/registry").status_code == 401
    assert client.get(f"/api/projects/{pid}/capabilities").status_code == 401
    assert client.put(f"/api/projects/{pid}/work-packages", json={}).status_code == 401


def test_postgres_packages_persist_and_project_viewer_cannot_elevate_execution(team):
    set_member = pytest.importorskip("collab.team.members").set_member
    pid, _ = team
    manager = TestClient(main.app)
    body = {"work_packages": [FLOOR, GENERAL], "active_work_package_id": "general", "base_version": 0}
    response = manager.put(f"/api/projects/{pid}/work-packages", json=body)
    assert response.status_code == 200, response.text
    assert store.get_project(pid)["work_package_version"] == 1
    assert manager.get(f"/api/projects/{pid}/capabilities").json()["active_work_package_id"] == "general"
    set_member(pid, "sam@example.invalid", "viewer")
    viewer = TestClient(main.app)
    viewer.cookies.set("spline_session", users.make_token("Sam Estimator"))
    assert not viewer.get(f"/api/projects/{pid}/capabilities").json()["core"]["can_edit"]
    assert viewer.put(f"/api/projects/{pid}/work-packages", json={**body, "base_version": 1}).status_code == 403
    assert store.get_project(pid)["work_package_version"] == 1


def test_enabled_flooring_package_runs_its_suite_while_general_is_active():
    """Live 2026-10-18 (Multi-Trade: General + Flooring + Drywall ticked, General active): suite capability and the
    assistant's tools follow the ENABLED packages; the active package is unchanged and still drives Drywall inputs."""
    suites.set_enabled({"flooring", "drywall"})
    client = TestClient(main.app)
    pid = create(client, [GENERAL, FLOOR, DRYWALL])["id"]
    assert store.get_project(pid)["active_work_package_id"] == "general"
    assert suites.is_available("flooring", pid) and suites.is_available("drywall", pid)
    view = client.get(f"/api/projects/{pid}/capabilities").json()
    floor = next(s for s in view["suites"] if s["id"] == "flooring")
    assert floor["state"] == "available" and floor["can_execute"] and floor["enabled"] and not floor["selected"]
    names = {tool["name"] for tool in agent_tools.schemas(project_id=pid)}
    assert {"derive_base", "derive_transitions", "set_roll_setup"} <= names
    # A flooring condition added while General is active is booked to the Flooring package (it was a general-trade
    # condition in the General package before, with no schedule build-up).
    made = client.post(f"/api/projects/{pid}/canvas/add-condition", json={"tag": "RB-1", "flooring_type": "base",
                                                                         "measure_kind": "linear"})
    assert made.status_code == 200, made.text
    cond = next(c for c in main._read_annotations(pid)["conditions"] if c["id"] == made.json()["condition_id"])
    assert cond["work_package_id"] == "floors" and not cond.get("trade")
    assert store.get_project(pid)["active_work_package_id"] == "general"


def test_a_project_without_general_or_a_flooring_package_still_refuses_flooring():
    client = TestClient(main.app)
    pid = create(client, [DRYWALL])["id"]
    assert not suites.is_available("flooring", pid)
    floor = next(s for s in client.get(f"/api/projects/{pid}/capabilities").json()["suites"] if s["id"] == "flooring")
    assert floor["state"] == "not_selected" and not floor["can_execute"] and not floor["enabled"]
    assert "derive_base" not in {tool["name"] for tool in agent_tools.schemas(project_id=pid)}
    response = client.post(f"/api/projects/{pid}/canvas/derive-base", json={})
    assert response.status_code == 409 and response.json()["detail"]["code"] == "suite_not_selected"


def test_company_switch_still_grants_an_enabled_package():
    client = TestClient(main.app)
    pid = create(client, [GENERAL, FLOOR])["id"]
    suites.set_enabled(set())
    assert not suites.is_available("flooring", pid)
    assert client.post(f"/api/projects/{pid}/canvas/derive-base", json={}).json()["detail"]["code"] == "suite_off"


OTHER_TRADE_TOOLS = {"framing_takeoff", "trade_takeoff", "doors_windows_takeoff", "ceiling_takeoff",
                     "count_takeoff", "symbol_sweep", "trace_line", "floor_takeoff"}


@pytest.mark.parametrize("packages", [[FLOOR], [GENERAL], [FLOOR, GENERAL], [DRYWALL]])
def test_every_trade_s_takeoff_tools_are_offered_whatever_package_was_picked(packages, monkeypatch):
    """owner 2026-10-19: "make sure were not refusing to do takeoffs on this stuff across unseen projects" and "tool
    suites denying prompts that werent flooring". A person's ask for framing, electrical, plumbing, doors, ceilings or
    floors always finds its tool; only the Flooring suite's own derived lines (base, transitions, roll setup) follow it."""
    monkeypatch.setattr(__import__("floor_model"), "mode", lambda: "gateway")      # the floor model is a configured service
    client = TestClient(main.app)
    pid = create(client, packages)["id"]
    names = {tool["name"] for tool in agent_tools.schemas(project_id=pid)}
    assert OTHER_TRADE_TOOLS <= names, OTHER_TRADE_TOOLS - names
