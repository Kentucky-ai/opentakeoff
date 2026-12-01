"""Personal agent tokens + the ``lead`` role.

A personal token is the same ``agent:mcp`` principal as the shared one, plus the
roster person it acts for. Pinned here:

- a project created with it is OWNED by that person (it shows on their board);
- it reads what its person reads — an estimator's token sees only their own
  projects, a lead's or manager's sees the whole board;
- it never unlocks a manager surface for a non-manager;
- revoking it (or the holder leaving the roster) is a hard 401;
- a ``lead`` sees, archives and edits every project, deletes only their own,
  and gets none of the manager surfaces.
"""
import json

import pytest
from fastapi.testclient import TestClient

import agent_tokens
import config
import main
import otp_users
import store
import users
from conftest import TEST_ROSTER


@pytest.fixture
def ws(tmp_path, monkeypatch):
    projects = tmp_path / "projects"
    projects.mkdir()
    monkeypatch.setattr(store, "PROJECTS_DIR", projects)
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", "shared-token")
    # A personal token re-reads the tenant's seats on every call, so the seats file
    # must hold the same people as the test roster. Hosted seats only provision
    # precon_manager/estimator; the lead and owner roles are admitted here so the
    # role gates below are exercised exactly as the roster states them.
    monkeypatch.setattr(otp_users, "ROLES", tuple(set(TEST_ROSTER.values())))
    otp_users.save([{"email": f"{n.split()[0].lower()}@acme.test", "name": n, "role": r, "pw": ""}
                    for n, r in TEST_ROSTER.items()])
    for pid, owner in (("p-sam", "Sam Estimator"), ("p-pat", "Pat Manager"),
                       ("p-lee", "Lee Lead"), ("p-agent", "agent:mcp")):
        (projects / pid).mkdir()
        (projects / pid / "project.json").write_text(json.dumps({"id": pid, "name": pid, "owner": owner}))
    c = TestClient(main.app)
    c.cookies.clear()   # header calls are the agent's; a person's session is passed per call
    return c


def _hdr(name):
    return {"X-Spline-Agent-Token": agent_tokens.mint(name)}


def _ids(client, **kw):
    r = client.get("/api/projects", **kw)
    assert r.status_code == 200
    return sorted(p["id"] for p in r.json())


def _session(name):
    return {"spline_session": users.make_token(name)}


ALL = ["p-agent", "p-lee", "p-pat", "p-sam"]


def test_personal_token_is_still_the_agent_principal(ws):
    me = ws.get("/api/me", headers=_hdr("Sam Estimator")).json()
    assert me == {"name": "agent:mcp", "role": "agent", "on_behalf_of": "Sam Estimator"}


def test_project_created_with_personal_token_is_owned_by_the_person(ws):
    hdr = _hdr("Sam Estimator")
    rec = ws.post("/api/projects", json={"name": "New Job"}, headers=hdr).json()
    assert rec["owner"] == "Sam Estimator"
    # and the person sees it in their own browser session
    ws.cookies.clear()
    assert rec["id"] in _ids(ws, cookies=_session("Sam Estimator"))


def test_shared_token_still_creates_agent_owned_projects(ws):
    rec = ws.post("/api/projects", json={"name": "Shared"},
                  headers={"X-Spline-Agent-Token": "shared-token"}).json()
    assert rec["owner"] == "agent:mcp"


def test_estimator_token_sees_only_their_projects(ws):
    assert _ids(ws, headers=_hdr("Sam Estimator")) == ["p-sam"]


def test_lead_and_manager_tokens_see_the_whole_board(ws):
    assert _ids(ws, headers=_hdr("Lee Lead")) == ALL
    assert _ids(ws, headers=_hdr("Pat Manager")) == ALL


def test_estimator_and_lead_tokens_do_not_unlock_manager_surfaces(ws):
    for name in ("Sam Estimator", "Lee Lead"):
        hdr = _hdr(name)
        assert ws.get("/api/ai-spend", headers=hdr).status_code == 403
        assert ws.get("/api/dashboard", headers=hdr).status_code == 403
        assert ws.get("/api/admin/keys", headers=hdr).status_code == 403


def test_revoked_token_is_401(ws):
    hdr = _hdr("Sam Estimator")
    assert ws.get("/api/projects", headers=hdr).status_code == 200
    assert agent_tokens.revoke("Sam Estimator") is True
    assert ws.get("/api/projects", headers=hdr).status_code == 401


def test_reminting_replaces_the_old_token(ws):
    old = _hdr("Sam Estimator")
    new = _hdr("Sam Estimator")
    assert ws.get("/api/projects", headers=old).status_code == 401
    assert ws.get("/api/projects", headers=new).status_code == 200


def test_holder_off_the_roster_is_401(ws):
    hdr = _hdr("Sam Estimator")
    assert ws.get("/api/projects", headers=hdr).status_code == 200
    # the seat is disabled in the tenant's seats file: the very next call is refused
    rows = otp_users.load()
    for r in rows:
        if r["name"] == "Sam Estimator":
            r["disabled"] = True
    otp_users.save(rows)
    assert ws.get("/api/projects", headers=hdr).status_code == 401


def test_mint_refuses_a_name_off_the_roster(ws):
    with pytest.raises(ValueError):
        agent_tokens.mint("Nobody Here")


def test_registry_never_stores_the_token(ws, tmp_path):
    tok = agent_tokens.mint("Lee Lead")
    assert tok not in (tmp_path / "agent_tokens.json").read_text()


# ── lead role, signed in ─────────────────────────────────────────────────────

def test_lead_session_sees_every_project(ws):
    assert _ids(ws, cookies=_session("Lee Lead")) == ALL
    ws.cookies.clear()
    assert _ids(ws, cookies=_session("Sam Estimator")) == ["p-sam"]


def test_lead_archives_any_project_but_deletes_only_their_own(ws):
    c = _session("Lee Lead")
    assert ws.post("/api/projects/p-pat/archive", json={"archived": True}, cookies=c).status_code == 200
    assert ws.delete("/api/projects/p-pat", cookies=c).status_code == 403
    assert ws.delete("/api/projects/p-lee", cookies=c).status_code == 200


def test_lead_edits_ai_settings_on_any_project(ws):
    r = ws.post("/api/projects/p-pat/ai-settings", json={"rfi": False}, cookies=_session("Lee Lead"))
    assert r.status_code == 200


def test_lead_gets_no_manager_surface(ws):
    c = _session("Lee Lead")
    for path in ("/api/dashboard", "/api/ai-spend", "/api/admin/keys", "/api/feedback"):
        assert ws.get(path, cookies=c).status_code == 403, path


# ── owner hand-off ───────────────────────────────────────────────────────────

def test_manager_reassigns_an_agent_owned_project(ws):
    r = ws.post("/api/projects/p-agent/owner", json={"owner": "Lee Lead"}, cookies=_session("Pat Manager"))
    assert r.status_code == 200 and r.json()["owner"] == "Lee Lead"


def test_owner_handoff_is_manager_only_and_roster_only(ws):
    body = {"owner": "Lee Lead"}
    assert ws.post("/api/projects/p-agent/owner", json=body, cookies=_session("Lee Lead")).status_code == 403
    ws.cookies.clear()
    assert ws.post("/api/projects/p-agent/owner", json=body,
                   headers={"X-Spline-Agent-Token": "shared-token"}).status_code == 403
    r = ws.post("/api/projects/p-agent/owner", json={"owner": "Nobody"}, cookies=_session("Pat Manager"))
    assert r.status_code == 422
