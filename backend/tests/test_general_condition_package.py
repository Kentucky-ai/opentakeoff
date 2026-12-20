"""A General condition never lands in another trade, whatever order its saves arrive in.

The canvas files G-1 (General, made with the picker on Doors in a Paint / Flooring / Doors project with no General
trade) in "general" and asks the project to gain the General package (PUT work-packages). When the canvas save of G-1
arrived first, the server re-booked the unknown package to the ACTIVE one, Doors: the coordinator's bug again,
intermittently. The server now gains the General package itself when a saved condition needs it."""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from conftest import put_ann

PACKAGES = [{"id": "paint", "label": "Paint", "trade": "paint"},
            {"id": "flooring", "label": "Flooring", "trade": "flooring", "suite_id": "flooring"},
            {"id": "doors_windows", "label": "Doors & windows", "trade": "doors_windows", "suite_id": "doors_windows"}]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    project = tmp_path / "projects/p1"
    project.mkdir(parents=True)
    (project / "project.json").write_text(json.dumps({"id": "p1", "name": "Fictional trades project"}))
    c = TestClient(main.app)
    c.put("/api/projects/p1/work-packages", json={"base_version": 0, "active_work_package_id": "doors_windows",
                                                  "work_packages": PACKAGES}).raise_for_status()
    return c


def _cond(cid, tag, trade, package):
    return {"id": cid, "finish_tag": tag, "trade": trade, "work_package_id": package, "measure_kind": "area",
            "color": "#123456", "params": {}, "buildup": []}


def _saved(client):
    return {c["finish_tag"]: c["work_package_id"] for c in client.get("/api/projects/p1/canvas/annotations").json()["conditions"]}


@pytest.mark.parametrize("trade", ["general", "roofing"])
def test_a_condition_filed_in_general_before_the_package_exists_stays_general(client, trade):
    put_ann(client, {"conditions": [_cond("c1", "G-1", trade, "general")], "shapes": []}).raise_for_status()
    assert _saved(client)["G-1"] == "general", "never the active trade's package"
    caps = client.get("/api/projects/p1/capabilities").json()
    assert [p["id"] for p in caps["work_packages"]] == ["paint", "flooring", "doors_windows", "general"]
    assert caps["active_work_package_id"] == "doors_windows", "the trade on screen is unchanged"
    # the canvas's own PUT (now stale) is a conflict; read again, and General is there
    late = client.put("/api/projects/p1/work-packages", json={"base_version": 1, "active_work_package_id": "doors_windows",
                                                              "work_packages": [*PACKAGES, {"id": "general", "label": "General", "trade": "general"}]})
    assert late.status_code == 409


def test_package_first_then_condition_is_unchanged(client):
    client.put("/api/projects/p1/work-packages", json={"base_version": 1, "active_work_package_id": "doors_windows",
               "work_packages": [*PACKAGES, {"id": "general", "label": "General", "trade": "general"}]}).raise_for_status()
    put_ann(client, {"conditions": [_cond("c1", "G-1", "general", "general")], "shapes": []}).raise_for_status()
    assert _saved(client)["G-1"] == "general"
    assert client.get("/api/projects/p1/capabilities").json()["version"] == 2, "no second package write"


def test_a_trade_condition_with_its_own_package_never_gains_general(client):
    put_ann(client, {"conditions": [_cond("c1", "P-1", "paint", "paint"), _cond("c2", "FL-1", "", "")], "shapes": []}).raise_for_status()
    assert _saved(client) == {"P-1": "paint", "FL-1": "flooring"}
    assert "general" not in [p["id"] for p in client.get("/api/projects/p1/capabilities").json()["work_packages"]]
