"""The Team routes in files mode, in both builds (collab/solo_api.py).

Kentucky AI's build mounts the Team routers (collab.team), which answer files mode themselves; the open-source build
mounts their single-user stand-ins. A desktop copy must not tell the difference: the routes the app reads on every page
answer the same, and every other Team route is a 404, never a crash. These tests run against main.app in either build,
and compare the stand-ins with it, so the private build pins its stand-ins to its own routers.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import main
from collab import solo_api, team_gate


@pytest.fixture
def pid(monkeypatch):
    monkeypatch.delenv("OTP_COLLAB_STORE", raising=False)
    monkeypatch.delenv("OTP_MULTI_REPLICA", raising=False)
    response = TestClient(main.app).post("/api/projects", json={"name": "Sample Office Building"})
    assert response.status_code == 200, response.text
    return response.json()["id"]


def stand_ins() -> TestClient:
    app = FastAPI()
    for name in solo_api.ROUTERS:
        app.include_router(solo_api.stand_in(name))
    return TestClient(app)


# (method, path, body): the files-mode answers the app reads
ANSWERED = [
    ("GET", "/api/projects/{pid}/members", None),
    ("GET", "/api/notifications", None),
    ("GET", "/api/projects/{pid}/qa", None),
    ("GET", "/api/projects/{pid}/locks", None),
    ("GET", "/api/projects/{pid}/sheet-claims", None),
    ("POST", "/api/projects/{pid}/sheet-locks", {"sheet_id": "A101.pdf#1"}),
    ("POST", "/api/projects/{pid}/sheet-locks/heartbeat", None),
    ("POST", "/api/projects/{pid}/sheet-locks/release", {"sheet_id": "A101.pdf#1"}),
    ("POST", "/api/projects/{pid}/sheet-claims", {"sheet_id": "A101.pdf#1"}),
    ("GET", "/api/projects/{pid}/edit-flags", None),
    ("GET", "/api/projects/{pid}/state", None),
    ("GET", "/api/projects/{pid}/estimate-proposals", None),
]
# Team-only: 404 in files mode (the stand-ins: "Team is a paid plan")
TEAM_ONLY = [
    ("GET", "/api/projects/{pid}/comments"), ("GET", "/api/projects/{pid}/activity"),
    ("GET", "/api/projects/{pid}/history"), ("GET", "/api/projects/{pid}/catchup"), ("POST", "/api/projects/{pid}/visit"),
    ("GET", "/api/projects/{pid}/live"), ("GET", "/api/projects/{pid}/live/authors"), ("GET", "/api/projects/{pid}/record.pdf"),
    ("GET", "/api/projects/{pid}/live/changes"), ("GET", "/api/me/presence"), ("PATCH", "/api/notifications/prefs"),
    ("POST", "/api/projects/{pid}/members"),
]


@pytest.mark.parametrize("method,path,body", ANSWERED)
def test_files_mode_answers_match_the_team_routers(pid, method, path, body):
    url = path.format(pid=pid)
    app = TestClient(main.app).request(method, url, json=body)
    stand_in = stand_ins().request(method, url, json=body)
    assert app.status_code == 200, app.text
    assert (stand_in.status_code, stand_in.json()) == (app.status_code, app.json())


def test_files_mode_answers_say_there_is_no_team(pid):
    client = TestClient(main.app)
    assert client.get(f"/api/projects/{pid}/members").json() == {"members": [], "candidates": [], "can_manage": False, "enabled": False}
    assert client.get("/api/notifications").json() == {"notifications": [], "unread": 0, "live": False}
    assert client.get(f"/api/projects/{pid}/locks").json() == {"locks": []}
    claims = client.get(f"/api/projects/{pid}/sheet-claims").json()
    assert claims["enabled"] is False and claims["locks"] == [] and claims["can_manage"] is False
    state = client.get(f"/api/projects/{pid}/state").json()
    assert state["collab"] is False and state["live"] is False


@pytest.mark.parametrize("method,path", TEAM_ONLY)
def test_team_only_routes_are_404_never_a_crash(pid, method, path):
    url = path.format(pid=pid)
    # a Team router may refuse a malformed request (422) before it says files mode has no such feature (404)
    assert TestClient(main.app).request(method, url, json={}).status_code in (404, 422)
    refused = stand_ins().request(method, url, json={})
    assert refused.status_code == 404 and refused.json()["detail"]["error"] == "team_plan"


def test_ops_save_is_refused_in_files_mode(pid):
    for client in (TestClient(main.app), stand_ins()):
        response = client.post(f"/api/projects/{pid}/ops", json={"base_seq": 0, "ops": [
            {"kind": "shape", "id": "s1", "op": "create", "fields": {"sheet_id": "A101.pdf#1"}}]})
        assert response.status_code == 409 and response.json()["detail"]["error"] == "ops_unavailable"


def test_stand_ins_cover_every_team_route():
    """Every route of a Team router has its stand-in at the same path and method (private build only)."""
    if not team_gate.available():
        pytest.skip("the Team routers are in Kentucky AI's build only")
    for name, (prefix, _, routes) in solo_api.ROUTERS.items():
        real = set()
        for route in team_gate.team(name).router.routes:
            for method in (getattr(route, "methods", None) or ["WS"]):
                real.add((method, route.path))
        assert real == {(method, prefix + path) for method, path in routes}, name


def test_team_stores_are_refused_without_the_team_code(monkeypatch):
    from collab import config
    monkeypatch.setattr(team_gate, "available", lambda: False)
    monkeypatch.setattr(config.db, "enabled", lambda: True)
    monkeypatch.setenv("OTP_COLLAB_STORE", "postgres")
    with pytest.raises(RuntimeError, match="Team is a paid plan"):
        config.mode()
    monkeypatch.setenv("OTP_COLLAB_STORE", "files")
    assert config.mode() == "files"      # and no Team upgrade is looked for
    with pytest.raises(team_gate.TeamUnavailable):
        team_gate.team("store")
