"""Rename a project: PATCH /api/projects/{id} {name} (sweep-04). The id and folder stay; the name is validated."""
import pytest
from fastapi.testclient import TestClient

import main
import store


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    return TestClient(main.app)


def _make(client, name="Maple Clinic"):
    return client.post("/api/projects", json={"name": name}).json()["id"]


def test_rename_changes_the_name_and_keeps_the_id(client):
    pid = _make(client)
    r = client.patch(f"/api/projects/{pid}", json={"name": "  Maple Clinic - Phase 2 "})
    assert r.status_code == 200 and r.json() == {"id": pid, "name": "Maple Clinic - Phase 2"}
    assert client.get(f"/api/projects/{pid}").json()["name"] == "Maple Clinic - Phase 2"
    assert [p["name"] for p in client.get("/api/projects").json() if p["id"] == pid] == ["Maple Clinic - Phase 2"]


@pytest.mark.parametrize("name,status", [("", 400), ("   ", 400), ("\x00\x01", 400), ("x" * 201, 400)])
def test_bad_names_are_refused_and_nothing_changes(client, name, status):
    pid = _make(client)
    assert client.patch(f"/api/projects/{pid}", json={"name": name}).status_code == status
    assert client.get(f"/api/projects/{pid}").json()["name"] == "Maple Clinic"


def test_control_characters_become_spaces_and_unknown_fields_are_refused(client):
    pid = _make(client)
    assert client.patch(f"/api/projects/{pid}", json={"name": "A\x07B"}).json()["name"] == "A B"
    assert client.patch(f"/api/projects/{pid}", json={"name": "ok", "gc": "x"}).status_code == 422


def test_unknown_project_is_404(client):
    assert client.patch("/api/projects/nope", json={"name": "x"}).status_code == 404


def test_a_rename_reaches_the_model_the_exports_read(client):
    from modules.estimator_guide import pipeline
    from modules.estimator_guide.model import WorksheetModel
    pid = _make(client)
    pipeline.save_model(pid, WorksheetModel(project_id=pid, project_name="Maple Clinic"), by="t")
    assert pipeline.load_model(pid).project_name == "Maple Clinic"
    client.patch(f"/api/projects/{pid}", json={"name": "Maple Clinic - Phase 2"})
    assert pipeline.load_model(pid).project_name == "Maple Clinic - Phase 2"   # RFI, RFQ, guide exports use this
