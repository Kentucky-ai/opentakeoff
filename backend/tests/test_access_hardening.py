"""Authorization edges found in the 2026-10 access audit, each pinned by a test:

- a project id in a request BODY gets the same gate as one in the path (templates);
- the read-only owner seat can't write anywhere, not just under /api/projects/{id};
- condition plays are their estimator's own, including delete;
- the shared agent token is not a manager for company-wide writes;
- a seat's role and roster membership are re-read on every request (local seats);
- a browser write from another origin is refused (CSRF from sibling subdomains).
"""
import pytest
from fastapi.testclient import TestClient

import config
import library
import main
import users


def _client(name=None, **headers):
    c = TestClient(main.app, headers=headers or None)
    if name:
        c.cookies.set("spline_session", users.make_token(name))
    return c


@pytest.fixture
def pid():
    r = _client().post("/api/projects", json={"name": "Pat's Hospital Bid"})   # owned by Pat Manager
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_template_cannot_copy_a_project_the_caller_cannot_open(pid):
    sam = _client("Sam Estimator")
    assert sam.get(f"/api/projects/{pid}").status_code == 403
    assert sam.post("/api/project-templates", json={"project_id": pid}).status_code == 404
    own = sam.post("/api/projects", json={"name": "Sam's job"}).json()["id"]
    assert sam.post("/api/project-templates", json={"project_id": own}).status_code == 200
    assert _client("Lee Lead").post("/api/project-templates", json={"project_id": pid}).status_code == 200
    assert sam.post("/api/project-templates", json={"project_id": "../etc"}).status_code == 404


@pytest.mark.parametrize("method,path,body", [
    ("POST", "/api/projects", {"name": "x"}),
    ("POST", "/api/announcements", {"title": "t", "body": "b"}),
    ("POST", "/api/materials-library", {"name": "x"}),
    ("DELETE", "/api/materials-library/m1", None),
    ("DELETE", "/api/project-templates/t1", None),
    ("POST", "/api/condition-plays", {"name": "x", "condition": {}}),
    ("PUT", "/api/stamp-library", {}),
    ("POST", "/api/demo/reset", None),
    ("PATCH", "/api/feedback/f1", {"status": "done"}),
])
def test_owner_seat_is_read_only_everywhere(method, path, body):
    r = _client("Olive Owner").request(method, path, json=body)
    assert r.status_code == 403 and r.json()["detail"] == "This seat is read-only.", (path, r.text)


def test_owner_seat_keeps_its_own_self_service_writes():
    olive = _client("Olive Owner")
    assert olive.post("/api/feedback", json={"message": "hello"}).status_code == 200
    assert olive.post("/api/announcements/a1/ack").status_code != 403
    assert olive.post("/api/logout").status_code == 200


def test_plays_are_private_to_their_estimator(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "PLAYS_FILE", tmp_path / "plays.json")
    sam = _client("Sam Estimator")
    play = sam.post("/api/condition-plays", json={"name": "Sam's LVT", "condition": {"flooring_type": "lvt"}}).json()
    for other in ("Lee Lead", "Pat Manager"):
        assert _client(other).delete(f"/api/condition-plays/{play['id']}").status_code == 404
    assert [p["id"] for p in sam.get("/api/condition-plays").json()["plays"]] == [play["id"]]
    assert sam.delete(f"/api/condition-plays/{play['id']}").status_code == 200


def test_shared_agent_token_is_not_a_company_admin(pid, monkeypatch):
    monkeypatch.setattr(config, "AGENT_TOKEN", "shared-agent-token-for-tests")
    agent = TestClient(main.app, headers={"x-spline-agent-token": "shared-agent-token-for-tests"})
    agent.cookies.clear()
    assert agent.get(f"/api/projects/{pid}").status_code == 200          # still reads, as before
    assert agent.delete(f"/api/projects/{pid}").status_code == 403
    assert agent.post("/api/announcements", json={"title": "t", "body": "b"}).status_code == 403
    assert agent.patch("/api/feedback/f1", json={"status": "done"}).status_code == 403
    assert _client().post("/api/announcements", json={"title": "t", "body": "b"}).status_code == 200


def test_a_demoted_manager_loses_manager_routes_at_once():
    pat = _client("Pat Manager")                     # cookie signed while Pat is a manager
    assert pat.get("/api/admin/keys").status_code == 200
    config.ROSTER["Pat Manager"] = "estimator"
    assert pat.get("/api/admin/keys").status_code == 403
    assert pat.get("/api/me").json()["role"] == "estimator"


def test_a_removed_manager_cookie_reaches_no_admin_route(pid):
    pat = _client("Pat Manager")
    del config.ROSTER["Pat Manager"]
    assert pat.get("/api/me").status_code == 401
    assert pat.get("/api/admin/keys").status_code == 403
    assert pat.post(f"/api/projects/{pid}/owner", json={"owner": "Sam Estimator"}).status_code == 403


@pytest.mark.parametrize("headers", [
    {"origin": "https://other-company.example.test"},
    {"origin": "null"},
    {"sec-fetch-site": "same-site"},
    {"sec-fetch-site": "cross-site"},
])
def test_cross_origin_browser_writes_are_refused(headers):
    r = _client("Pat Manager", **headers).post("/api/projects", json={"name": "forged"})
    assert r.status_code == 403 and r.json()["detail"] == "cross-site request refused"


def test_same_origin_and_headerless_writes_and_cross_origin_reads_pass():
    assert _client("Pat Manager", origin="http://testserver").post("/api/projects", json={"name": "a"}).status_code == 200
    assert _client("Pat Manager", **{"sec-fetch-site": "same-origin"}).post("/api/projects", json={"name": "b"}).status_code == 200
    assert _client("Pat Manager").post("/api/projects", json={"name": "c"}).status_code == 200      # curl / MCP
    assert _client("Pat Manager", origin="https://elsewhere.example").get("/api/projects").status_code == 200


def test_listed_cors_origin_may_write(monkeypatch):
    monkeypatch.setenv("OTP_CORS_ORIGINS", "https://ops.example.test")
    r = _client("Pat Manager", origin="https://ops.example.test").post("/api/projects", json={"name": "d"})
    assert r.status_code == 200


def test_writes_from_the_company_address_pass_behind_the_edge(monkeypatch):
    """A proxy forwards to the app, so Host is not the company address the
    page came from; the workspace's own public URL is still the same site."""
    monkeypatch.setattr(config, "PUBLIC_URL", "https://acme.example.test")
    edge = _client("Pat Manager", origin="https://acme.example.test")
    assert edge.post("/api/projects", json={"name": "via the edge"}).status_code in (200, 201)
    sibling = _client("Pat Manager", origin="https://other.example.test")
    r = sibling.post("/api/projects", json={"name": "forged"})
    assert r.status_code == 403 and r.json()["detail"] == "cross-site request refused"
