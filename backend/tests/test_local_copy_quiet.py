"""UX sweep 20: a single-person local copy answers the project-team read with an empty team, not a 404 the browser
logs on every project page."""
from fastapi.testclient import TestClient

import config
import main
import store


def test_members_read_is_an_empty_team_without_collaboration_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    (tmp_path / "projects").mkdir()
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setenv("OTP_COLLAB_STORE", "files")
    c = TestClient(main.app)
    pid = c.post("/api/projects", json={"name": "Maple Clinic"}).json()["id"]
    r = c.get(f"/api/projects/{pid}/members")
    assert r.status_code == 200, r.text
    assert r.json() == {"members": [], "candidates": [], "can_manage": False, "enabled": False}
    assert c.post(f"/api/projects/{pid}/members", json={"user_id": "x", "role": "viewer"}).status_code == 404
