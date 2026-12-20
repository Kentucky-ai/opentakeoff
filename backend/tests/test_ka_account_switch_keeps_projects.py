"""Switching Kentucky AI accounts on one computer never loses or hides a project.

Any laptop may sign in to any account, and people keep their projects: the projects live in this computer's workspace
(store.PROJECTS_DIR) and belong to its local seat (local_mode.identity), not to the Kentucky AI account the app is signed
in to. Signed in as A, out, in as B, and back as A: every project made as A stays listed, opens, and stays on disk."""
import urllib.parse

import pytest
from fastapi.testclient import TestClient

import ka_account
import kentucky_link
import store
from tests.fake_ka_platform import serve


@pytest.fixture
def platform(monkeypatch):
    p, srv = serve()
    p.allowlist.add("olive")                  # B: a second fictional account on the beta list
    monkeypatch.setenv("KENTUCKY_AI_URL", p.base)
    monkeypatch.delenv("KENTUCKY_AI_API_BASE", raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    monkeypatch.setenv("OTP_SECRET_KEY", "fictional-install-secret-for-tests")
    ka_account.reset_for_tests()
    ka_account.set_token_store(None)
    kentucky_link.forget()
    yield p
    ka_account.reset_for_tests()
    kentucky_link.forget()
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def client(monkeypatch):
    """The desktop app's own caller: this computer's local seat (local_mode.implicit_user) over loopback with the
    per-launch token, no session cookie (a manager's cookie would see every project whoever owned it)."""
    import main
    monkeypatch.setenv("OTP_LOCAL", "1")
    monkeypatch.setenv("OTP_LOCAL_TOKEN", "fictional-launch-token")
    return TestClient(main.app, base_url="http://127.0.0.1:8765", client=("127.0.0.1", 50000),
                      headers={"X-OTP-Local-Token": "fictional-launch-token"})


def _sign_in_as(c, p, user):
    url = c.post("/api/account/start", json={"intent": "signin", "pressed": True}).json()["authorize_url"]
    assert c.get("/auth/callback?" + urllib.parse.urlsplit(p.approve(url, user)).query).status_code == 200
    view = c.get("/api/account").json()
    assert view["state"] == "signed_in", view
    return view["profile"]["name"]


def _listed(c):
    return {p["id"] for p in c.get("/api/projects").json()}


def _on_disk():
    return {d.name for d in store.PROJECTS_DIR.iterdir() if (d / "project.json").exists()}


@pytest.mark.anonymous
def test_projects_made_as_a_survive_sign_out_another_account_and_coming_back(platform, client):
    assert _sign_in_as(client, platform, "pat") == "Pat Estimator"
    assert "spline_session" not in client.cookies     # the local seat, not a manager's session
    assert client.get("/api/projects", headers={"X-OTP-Local-Token": "not-this-launch"}).status_code == 401
    made = {}
    for name in ("Fictional clinic remodel", "Fictional school addition"):
        r = client.post("/api/projects", json={"name": name})
        assert r.status_code == 200, r.text
        made[r.json()["id"]] = name
    archived = client.post("/api/projects", json={"name": "Fictional archived bid"}).json()["id"]
    assert client.post(f"/api/projects/{archived}/archive", json={"archived": True}).status_code == 200
    ours = set(made) | {archived}
    assert ours <= _on_disk()

    def every_project_is_there(when):
        assert set(made) <= _listed(client), f"{when}: a project is missing from the list"
        for pid, name in made.items():
            r = client.get(f"/api/projects/{pid}")
            assert r.status_code == 200 and r.json()["name"] == name, f"{when}: {name} does not open ({r.status_code})"
        assert archived in {p["id"] for p in client.get("/api/projects?archived=true").json()}, f"{when}: the archived one is gone"
        # this test's own folders only: the projects dir is shared by every test in the worker, and a background
        # write from an earlier test made a whole-folder equality flaky in the full parallel run
        assert ours <= _on_disk(), f"{when}: a project folder is gone from disk"

    every_project_is_there("signed in as A")
    assert client.post("/api/account/signout").json()["state"] == "signed_out"
    every_project_is_there("signed out")
    assert _sign_in_as(client, platform, "olive") == "Olive Owner"
    every_project_is_there("signed in as B")
    client.post("/api/account/signout")
    assert _sign_in_as(client, platform, "pat") == "Pat Estimator"
    every_project_is_there("back as A")
