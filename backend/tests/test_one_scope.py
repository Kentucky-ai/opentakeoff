"""One Scope (owner 2026-10-21: "before the scope was really confusing and it had 2 seperate ones. it needs to be one
and based off the compnay prefences for what they bid and they need an option to add or rremove"). The project's trades
are its work packages: a new project starts from the company's "Trades you bid", the Scope tab adds or removes them,
and they decide which suite tools the project offers. Fictional projects only."""
from fastapi.testclient import TestClient

import main
import project_scope
import settings as settings_mod
import store
import suites


def _client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    return TestClient(main.app)


def test_a_new_project_starts_with_the_company_trades(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    settings_mod.update_settings(trades_in_scope=["flooring", "plumbing", "paint", "doors and windows", "wood base"])
    rec = store.get_project(client.post("/api/projects", json={"name": "Maple Clinic"}).json()["id"])
    # owner 2026-10-31: a picked Plumbing is its own package and label, not folded into General
    assert [(p["id"], p["suite_id"]) for p in rec["work_packages"]] == [
        ("general", None), ("flooring", "flooring"), ("plumbing", "plumbing"), ("paint", None),
        ("doors_windows", "doors_windows"), ("wood-base", None)]
    assert [p["label"] for p in rec["work_packages"]][-1] == "Finish carpentry"
    offered = client.get("/api/company/trade-packages").json()
    assert [p["id"] for p in offered["company_packages"]] == [p["id"] for p in rec["work_packages"]]
    assert offered["company_trades_set"] is True
    assert {"drywall", "casework", "acoustical ceiling", "plumbing", "electrical", "roofing"} <= {
        p["trade"] for p in offered["choices"]}
    assert [t["id"] for t in offered["catalog"]] == [p["id"] for p in client.get("/api/trades").json()["trades"]]


def test_flooring_only_and_unset_companies_keep_the_legacy_flooring_default(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    settings_mod.update_settings(trades_in_scope=["flooring"])
    rec = store.get_project(client.post("/api/projects", json={"name": "Flooring only"}).json()["id"])
    assert "work_packages" not in rec
    assert [p["id"] for p in project_scope.projection(rec)["work_packages"]] == ["legacy-flooring"]
    assert [p["id"] for p in client.get("/api/company/trade-packages").json()["company_packages"]] == ["flooring"]


def test_adding_and_removing_a_trade_persists_and_decides_the_suite_tools(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    monkeypatch.setattr(suites, "is_on", lambda name: True)
    settings_mod.update_settings(trades_in_scope=["flooring", "paint"])
    pid = client.post("/api/projects", json={"name": "Hotel"}).json()["id"]
    store.update_project(pid, closed_suites=["doors_windows"])           # someone closed it by hand earlier
    assert not suites.is_available("doors_windows", pid)
    rec = store.get_project(pid)
    added = [*rec["work_packages"], {"id": "doors_windows", "label": "Doors & Windows", "trade": "doors_windows",
                                      "suite_id": "doors_windows"}]
    body = {"work_packages": added, "active_work_package_id": "general", "base_version": rec["work_package_version"]}
    assert client.put(f"/api/projects/{pid}/work-packages", json=body).status_code == 200
    rec = store.get_project(pid)
    assert [p["id"] for p in rec["work_packages"]] == ["general", "flooring", "paint", "doors_windows"]
    assert suites.is_available("doors_windows", pid) and "doors_windows" not in rec.get("closed_suites", [])
    store.update_project(pid, opened_suites=["flooring"])
    kept = [p for p in rec["work_packages"] if p["id"] != "flooring"]
    body = {"work_packages": kept, "active_work_package_id": "general", "base_version": rec["work_package_version"]}
    assert client.put(f"/api/projects/{pid}/work-packages", json=body).status_code == 200
    rec = store.get_project(pid)
    assert "flooring" not in [p["id"] for p in rec["work_packages"]]
    assert not suites.is_available("flooring", pid) and "flooring" not in rec.get("opened_suites", [])
    # a stale page cannot overwrite a newer trade list
    stale = {**body, "base_version": rec["work_package_version"] - 1}
    assert client.put(f"/api/projects/{pid}/work-packages", json=stale).status_code == 409


def test_a_trade_with_saved_takeoff_stays_in_the_bid(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    settings_mod.update_settings(trades_in_scope=["flooring", "paint"])
    pid = client.post("/api/projects", json={"name": "School"}).json()["id"]
    monkeypatch.setattr(main, "_read_annotations", lambda project_id: {"conditions": [{"id": "c1", "work_package_id": "paint"}]})
    rec = store.get_project(pid)
    body = {"work_packages": [p for p in rec["work_packages"] if p["id"] != "paint"], "active_work_package_id": "general",
            "base_version": rec["work_package_version"]}
    response = client.put(f"/api/projects/{pid}/work-packages", json=body)
    assert response.status_code == 409 and "cannot be removed" in response.json()["detail"]
    assert "paint" in [p["id"] for p in store.get_project(pid)["work_packages"]]


def test_an_existing_project_keeps_its_packages_and_floor_takeoff_books_to_flooring(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    settings_mod.update_settings(trades_in_scope=["drywall"])
    own = [{"id": "floors", "label": "Floor finishes", "trade": "flooring", "suite_id": "flooring"},
           {"id": "walls", "label": "Walls", "trade": "drywall", "suite_id": "drywall"}]
    pid = client.post("/api/projects", json={"name": "Existing", "work_packages": own,
                                             "active_work_package_id": "walls"}).json()["id"]
    settings_mod.update_settings(trades_in_scope=["paint"])               # the company changes its trades later
    rec = store.get_project(pid)
    assert [p["id"] for p in project_scope.projection(rec)["work_packages"]] == ["floors", "walls"]
    # floor_takeoff books to the project's flooring packages whichever package is active (main.floor_takeoff)
    assert [p["id"] for p in project_scope.suite_packages(rec, "flooring")] == ["floors"]
    made = store.get_project(client.post("/api/projects", json={"name": "From company"}).json()["id"])
    assert [p["id"] for p in made["work_packages"]] == ["general", "paint"]
    assert project_scope.suite_packages(made, "flooring") == []


def test_every_condition_is_booked_to_one_suite_by_trade_on_first_open(tmp_path, monkeypatch):
    """Owner 2026-10-21: the suite picker filters the condition list, so nothing may float in all suites. Conditions
    without a package (the demo's floor finishes, older projects) are shown booked by trade the first time the canvas
    opens, and stored by the next save. A read never writes (sweep 06): it must not move the rev under other readers."""
    import json
    client = _client(tmp_path, monkeypatch)
    settings_mod.update_settings(trades_in_scope=["flooring", "drywall"])
    pid = client.post("/api/projects", json={"name": "Clinic"}).json()["id"]
    conds = [{"id": "c1", "finish_tag": "CPTT-1", "flooring_type": "carpet_tile"},
             {"id": "c2", "finish_tag": "GWB-1", "trade": "drywall", "measure_kind": "area"},
             {"id": "c3", "finish_tag": "DOOR", "trade": "doors_windows", "measure_kind": "count"},
             {"id": "c4", "finish_tag": "EQ", "trade": "general", "measure_kind": "count"},
             {"id": "c5", "finish_tag": "WB-1", "flooring_type": "base", "work_package_id": "flooring"},
             {"id": "c6", "finish_tag": "OLD", "flooring_type": "vct", "work_package_id": "gone"}]
    path = tmp_path / pid / "takeoff_canvas" / "annotations.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"conditions": conds, "shapes": [], "rev": 3}))
    got = client.get(f"/api/projects/{pid}/canvas/annotations").json()
    booked = {c["id"]: c["work_package_id"] for c in got["conditions"]}
    assert booked == {"c1": "flooring", "c2": "drywall", "c3": "general", "c4": "general", "c5": "flooring", "c6": "flooring"}
    assert got["rev"] == 3 and json.loads(path.read_text())["rev"] == 3       # shown booked, nothing written
    assert not any(c.get("work_package_id") == "drywall" for c in json.loads(path.read_text())["conditions"])
    again = client.get(f"/api/projects/{pid}/canvas/annotations").json()
    assert again["rev"] == 3
    saved = client.put(f"/api/projects/{pid}/canvas/annotations", json={**again, "base_rev": 3})
    assert saved.status_code == 200 and saved.json()["rev"] == 4              # the next save stores it
    assert {c["id"]: c["work_package_id"] for c in json.loads(path.read_text())["conditions"]} == booked


def test_a_project_from_before_work_packages_is_left_alone(tmp_path, monkeypatch):
    import json
    client = _client(tmp_path, monkeypatch)
    settings_mod.update_settings(trades_in_scope=["flooring"])
    pid = client.post("/api/projects", json={"name": "Legacy"}).json()["id"]
    path = tmp_path / pid / "takeoff_canvas" / "annotations.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"conditions": [{"id": "c1", "finish_tag": "CPT-1"}], "shapes": [], "rev": 1}))
    got = client.get(f"/api/projects/{pid}/canvas/annotations").json()
    assert got["rev"] == 1 and "work_package_id" not in got["conditions"][0]


def test_typed_trades_keep_their_acronyms_in_package_labels():
    """Trade check 2026-10-30: a company that typed "hvac" saw "Hvac" in the canvas Suite / trade list. A typed catalog
    trade takes the catalog's label (hvac is Mechanical / HVAC); a typed trade outside the catalog keeps its acronyms."""
    labels = [p["label"] for p in project_scope.packages_for_company_trades(
        ["hvac", "fire alarm", "low voltage", "wood base", "mep coordination"])]
    assert labels == ["General", "Mechanical / HVAC", "Fire alarm", "Low voltage", "Finish carpentry", "MEP coordination"]


def test_a_new_project_opens_on_the_company_primary_trade(tmp_path, monkeypatch):
    """Tester 2026-12-15: a new project's trade was General instead of the company's trade (the blank canvas creates the
    project with no packages, and the company packages always opened on General)."""
    client = _client(tmp_path, monkeypatch)
    settings_mod.update_settings(trades_in_scope=["paint", "drywall"], primary_trade="drywall")
    rec = store.get_project(client.post("/api/projects", json={"name": "Primary trade", "blank_start": True}).json()["id"])
    assert rec["active_work_package_id"] == "drywall"
    assert client.get("/api/company/trade-packages").json()["company_active_package_id"] == "drywall"
    settings_mod.update_settings(trades_in_scope=["paint", "drywall"], primary_trade="")
    rec = store.get_project(client.post("/api/projects", json={"name": "No primary"}).json()["id"])
    assert rec["active_work_package_id"] == "paint", "no primary: the first trade the company picked"


def test_a_new_project_opens_on_general_only_when_the_company_picked_no_trade(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    rec = store.get_project(client.post("/api/projects", json={"name": "Unset company"}).json()["id"])
    assert [p["id"] for p in rec["work_packages"]] == ["general"]
    assert rec["active_work_package_id"] == "general"
