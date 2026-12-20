"""Removing a trade that still holds lines (tester report W8 on 90d2dcfa9): Flooring was removed while it held an
add-on line and F-1, and its Flooring tab stayed in the Estimate with them in it. The server's refusal counted only
work filed under the package's id; the Estimate files a line under a trade by its add-on's package and by its
condition's trade (lib/estimateView.js, lib/conditionTrades.js tradeKeyOf: a Flooring-type condition in General is
Flooring). Now the refusal counts what the Estimate shows under that trade. Fictional projects only."""
from fastapi.testclient import TestClient

import main
import settings as settings_mod
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateAddon, WorksheetModel


def _project(tmp_path, monkeypatch, conditions=(), addons=()):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    client = TestClient(main.app)
    settings_mod.update_settings(trades_in_scope=["flooring", "paint"])
    pid = client.post("/api/projects", json={"name": "Fictional school"}).json()["id"]
    monkeypatch.setattr(main, "_read_annotations", lambda project_id: {"conditions": list(conditions)})
    if addons:
        m = WorksheetModel(project_id=pid)
        m.addons = list(addons)
        pipeline.save_model(pid, m)
    return client, pid


def _remove(client, pid, package_id):
    rec = store.get_project(pid)
    body = {"work_packages": [p for p in rec["work_packages"] if p["id"] != package_id],
            "active_work_package_id": "general", "base_version": rec["work_package_version"]}
    return client.put(f"/api/projects/{pid}/work-packages", json=body)


def test_an_add_on_line_filed_under_the_trade_keeps_it(tmp_path, monkeypatch):
    client, pid = _project(tmp_path, monkeypatch, addons=[
        EstimateAddon(id="a1", name="Fictional transition strip", qty=2, unit="ea", unit_cost=5, work_package_id="flooring")])
    r = _remove(client, pid, "flooring")
    assert r.status_code == 409 and "cannot be removed" in r.json()["detail"]
    assert "flooring" in [p["id"] for p in store.get_project(pid)["work_packages"]]


def test_a_flooring_condition_filed_in_general_keeps_flooring(tmp_path, monkeypatch):
    client, pid = _project(tmp_path, monkeypatch, conditions=[
        {"id": "c1", "name": "F-1", "work_package_id": "general", "flooring_type": "carpet"}])
    assert _remove(client, pid, "flooring").status_code == 409
    assert "flooring" in [p["id"] for p in store.get_project(pid)["work_packages"]]


def test_a_trade_with_nothing_in_it_is_removed(tmp_path, monkeypatch):
    client, pid = _project(tmp_path, monkeypatch, conditions=[
        {"id": "c1", "name": "G-1 Mobilization", "work_package_id": "general"}], addons=[
        EstimateAddon(id="a1", name="Supervision", qty=1, unit="ls", unit_cost=500, work_package_id="general")])
    assert _remove(client, pid, "flooring").status_code == 200
    assert "flooring" not in [p["id"] for p in store.get_project(pid)["work_packages"]]
