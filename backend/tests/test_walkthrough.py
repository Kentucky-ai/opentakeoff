"""Office walkthrough persistence (the /edit walkthrough target)."""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from modules.estimator_guide.model import empty_model


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "P"}))
    (tmp_path / "p1" / "model.json").write_text(json.dumps(empty_model("p1").model_dump(by_alias=True)))
    return TestClient(main.app)


def test_walkthrough_checks_and_notes_merge(client):
    r = client.post("/api/projects/p1/edit", json={"target": "walkthrough", "id": "docs", "fields": {"checks": {"0": True, "2": True}}})
    assert r.status_code == 200
    wt = r.json()["walkthrough"]
    assert wt["docs"]["checks"] == {"0": True, "2": True}
    # adding notes must not wipe the checks (per-section merge)
    r2 = client.post("/api/projects/p1/edit", json={"target": "walkthrough", "id": "docs", "fields": {"notes": "spec book confirmed"}})
    wt2 = r2.json()["walkthrough"]
    assert wt2["docs"]["notes"] == "spec book confirmed"
    assert wt2["docs"]["checks"] == {"0": True, "2": True}
    # a different section is independent
    r3 = client.post("/api/projects/p1/edit", json={"target": "walkthrough", "id": "substrate", "fields": {"checks": {"1": True}}})
    wt3 = r3.json()["walkthrough"]
    assert set(wt3.keys()) == {"docs", "substrate"}
