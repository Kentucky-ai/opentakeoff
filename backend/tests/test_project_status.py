"""Manual project status override."""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "P", "status": "in_review"}))
    return TestClient(main.app)


def test_set_status(client):
    r = client.post("/api/projects/p1/status", json={"status": "won"})
    assert r.status_code == 200 and r.json()["status"] == "won"
    assert client.get("/api/projects/p1").json()["status"] == "won"


def test_bad_status_400(client):
    assert client.post("/api/projects/p1/status", json={"status": "banana"}).status_code == 400


def test_unknown_project_404(client):
    assert client.post("/api/projects/ghost/status", json={"status": "won"}).status_code == 404


def test_lost_keeps_its_reason_as_the_bid_result(client):
    r = client.post("/api/projects/p1/status", json={"status": "lost", "reason": "  Price: 8% over the low bid "})
    assert r.status_code == 200 and r.json()["status"] == "lost"
    result = client.get("/api/projects/p1").json()["bid_result"]
    assert result["result"] == "lost" and result["note"] == "Price: 8% over the low bid" and result["date"]
