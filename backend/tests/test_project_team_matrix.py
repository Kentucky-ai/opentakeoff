"""Project-team access, exhaustively: every per-project route x every seat x every storage mode.

The HTTP gate (``main._project_access``) is exercised directly for EVERY registered
``/api/projects/{project_id}/...`` route and method, so a newly added route is covered with
no edit here. Representative handlers are then driven end to end through the client.
"""
import asyncio
import json
import re

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from starlette.requests import Request

import agent_tokens
import config
import db
import main
import otp_users
import store
import users
from collab import context, projection
from conftest import TEST_ROSTER
from project_access import can_access
from test_db import database  # noqa: F401  (fixture)

DENIED = "You don't have access to this project."
READ_ONLY = "This seat is read-only."
# Awareness, not project data (main.py read-only gate): presence, and the reader's own "since you left" bookkeeping —
# each writes only the signed-in person's own visit/seen row, so a read-only seat keeps it.
AWARENESS = ("/live/presence", "/visit", "/catchup/done", "/sheets-seen")


def _awareness(path: str) -> bool:
    return path.endswith(AWARENESS)

EXTRA = {"Eve Estimator": "estimator", "Vic Viewer": "estimator", "Rae Reviewer": "estimator",
         "Tess Teamlead": "estimator"}
ROLES = {"Sam Estimator": "estimator", "Vic Viewer": "viewer", "Rae Reviewer": "reviewer", "Tess Teamlead": "lead"}


def _email(name):
    return f"{name.split()[0].lower()}@example.invalid"


@pytest.fixture(params=["files", "dual", "postgres"])
def world(request, tmp_path, monkeypatch):
    mode = request.param
    if mode != "files":
        request.getfixturevalue("database")
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    (tmp_path / "projects").mkdir()
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", "shared-agent-token")
    monkeypatch.setattr(config, "AUTH_TOKEN", "service-token")
    everyone = {**TEST_ROSTER, **EXTRA}
    config.ROSTER.update(everyone)
    monkeypatch.setattr(otp_users, "ROLES", tuple(set(everyone.values())))
    otp_users.save([{"email": _email(n), "name": n, "role": r, "pw": ""} for n, r in everyone.items()])
    monkeypatch.setenv("OTP_COLLAB_STORE", mode)
    if mode != "files":
        db.migrate()
    c = TestClient(main.app)
    # Sam owns the project in files mode (main's rule); in database modes the creator becomes lead.
    pid = c.post("/api/projects", json={"name": "Maple Clinic"}).json()["id"]
    if mode == "files":
        store.update_project(pid, owner="Sam Estimator")
    else:
        set_member = pytest.importorskip("collab.team.members").set_member
        for name, role in ROLES.items():
            set_member(pid, _email(name), role)
    return mode, pid


def _cookie(name):
    return f"spline_session={users.make_token(name, user_id=_email(name))}"


def _gate(method, path, *, cookie="", headers=None):
    hdrs = [(b"host", b"testserver")]
    if cookie:
        hdrs.append((b"cookie", cookie.encode()))
    for k, v in (headers or {}).items():
        hdrs.append((k.lower().encode(), v.encode()))
    scope = {"type": "http", "method": method, "path": path, "raw_path": path.encode(), "query_string": b"",
             "headers": hdrs, "client": ("127.0.0.1", 1), "server": ("testserver", 80), "scheme": "http"}

    async def call_next(_request):
        from starlette.responses import PlainTextResponse
        return PlainTextResponse("PASSED")

    async def run():
        return await main._project_access(Request(scope), call_next)

    response = asyncio.run(run())
    body = response.body.decode()
    if body == "PASSED":
        return "pass"
    return json.loads(body)["detail"]


def _flat(routes, prefix=""):
    """FastAPI >= 0.143 keeps include_router() routers as opaque _IncludedRouter objects in app.routes,
    so a sweep that only reads app.routes silently skipped every included router (teams, live, ops,
    activity, costbook, ledger, exports...). Walk into them."""
    for route in routes:
        inner = getattr(route, "original_router", None)
        if inner is not None:
            yield from _flat(inner.routes, prefix + getattr(route.include_context, "prefix", ""))
        elif isinstance(route, APIRoute):
            yield route, prefix + route.path


def _routes(pid):
    seen = set()
    for route, full in _flat(main.app.routes):
        if full.startswith("/api/projects/{project_id}") and isinstance(route, APIRoute):
            route_path = full
            path = route_path.replace("{project_id}", pid)
            for part in ("{co_id}", "{rfi_id}", "{sheet}", "{format}", "{item_id}", "{user_id}", "{name}"):
                path = path.replace(part, "x")
            import re
            path = re.sub(r"\{[^}]+(:path)?\}", "x", path)
            for method in route.methods - {"HEAD", "OPTIONS"}:
                seen.add((method, path))
    return sorted(seen)


def _token(name):
    return {"X-Spline-Agent-Token": agent_tokens.mint(name)}


# expectation: (read, write) -> "pass" | DENIED | READ_ONLY
def _expected(mode, who):
    team = mode != "files"
    table = {
        "manager": ("pass", "pass"), "company_lead": ("pass", "pass"), "owner_seat": ("pass", READ_ONLY),
        "shared_agent": ("pass", "pass"), "service": ("pass", "pass"),
        "estimator_member": ("pass", "pass") if team else ("pass", "pass"),   # files: Sam owns the project
        "team_lead": ("pass", "pass") if team else (DENIED, DENIED),
        "viewer": ("pass", DENIED) if team else (DENIED, DENIED),
        "reviewer": ("pass", DENIED) if team else (DENIED, DENIED),
        "stranger": (DENIED, DENIED),
    }
    return table[who]


def _identity(who):
    names = {"manager": "Pat Manager", "company_lead": "Lee Lead", "owner_seat": "Olive Owner",
             "estimator_member": "Sam Estimator", "team_lead": "Tess Teamlead", "viewer": "Vic Viewer",
             "reviewer": "Rae Reviewer", "stranger": "Eve Estimator"}
    if who == "shared_agent":
        return {"headers": {"X-Spline-Agent-Token": "shared-agent-token"}}
    if who == "service":
        return {"headers": {"Authorization": "Bearer service-token"}}
    if who.endswith("+agent"):
        return {"headers": _token(names[who[:-6]])}
    return {"cookie": _cookie(names[who])}


SEATS = ["manager", "company_lead", "owner_seat", "shared_agent", "service", "estimator_member", "team_lead",
         "viewer", "reviewer", "stranger"]


@pytest.mark.parametrize("who", SEATS)
def test_gate_matrix_for_every_project_route(world, who):
    mode, pid = world
    read, write = _expected(mode, who)
    routes = _routes(pid)
    assert len(routes) > 150            # the sweep really is exhaustive, included routers (teams, live, ops) too
    wrong = []
    for method, path in routes:
        # Presence is ephemeral awareness, not project data: anyone who can read the project may
        # announce themselves (the view-only owner seat and viewers included); no record is written.
        want = read if method == "GET" or _awareness(path) else write
        # A reviewer reads and comments (plan: role table); leads and estimators already pass. Nothing else opens.
        if who in ("reviewer", "team_lead", "estimator_member") and mode != "files" and method in ("POST", "PATCH") \
                and re.fullmatch(r"/api/projects/[^/]+/comments(/[^/]+)?", path):
            want = "pass"
        got = _gate(method, path, **_identity(who))
        if got != want:
            wrong.append((method, path, got, want))
    assert not wrong, wrong[:10]


@pytest.mark.parametrize("who", ["estimator_member", "team_lead", "viewer", "reviewer", "stranger", "manager", "company_lead"])
def test_personal_agent_token_is_exactly_as_wide_as_its_person(world, who):
    """A personal token reads what its person reads and writes what its person writes. The
    read-only seat and the shared token are separate rows above."""
    mode, pid = world
    person_read, person_write = _expected(mode, who)
    for method, path in _routes(pid)[::7]:
        want = person_read if method == "GET" or _awareness(path) else person_write
        # Same rule as the cookie matrix: a reviewer (and anyone who may edit) comments; the sampled route set shifts
        # whenever a route is added, so the exception is stated rather than depending on which routes are sampled.
        if who in ("reviewer", "team_lead", "estimator_member") and mode != "files" and method in ("POST", "PATCH") \
                and re.fullmatch(r"/api/projects/[^/]+/comments(/[^/]+)?", path):
            want = "pass"
        assert _gate(method, path, **_identity(who + "+agent")) == want, (who, method, path)


def test_owner_seat_personal_token_is_read_only(world):
    _, pid = world
    for method, path in _routes(pid):
        # Match the exhaustive human-seat matrix: ephemeral presence is allowed
        # to anyone who can read; domain mutations remain read-only.
        want = "pass" if method == "GET" or _awareness(path) else READ_ONLY
        assert _gate(method, path, **_identity("owner_seat+agent")) == want, (method, path)


def test_anonymous_falls_through_to_the_route_401(world):
    _, pid = world
    anon = TestClient(main.app)
    anon.cookies.clear()
    for method, path in _routes(pid):
        r = anon.request(method, path)
        # 422 is body validation running before the auth dependency (main behaves the same).
        assert r.status_code >= 400, (method, path, r.status_code)


def test_non_project_routes_with_a_project_id_are_gated(world, monkeypatch):
    """Routes that carry a project id outside /api/projects/{id}/: the assistant, its chat
    history and the template saver."""
    mode, pid = world
    monkeypatch.setattr(main.claude, "is_configured", lambda: True)
    eve = TestClient(main.app)
    eve.cookies.set("spline_session", users.make_token("Eve Estimator", user_id=_email("Eve Estimator")))
    assert eve.post("/api/assistant/chat", json={"project_id": pid, "message": "hi"}).status_code == 403
    assert eve.post("/api/assistant/stream", json={"project_id": pid, "message": "hi"}).status_code == 403
    assert eve.get(f"/api/assistant/conversations?project_id={pid}").status_code == (403 if mode != "files" else 200)
    assert eve.post("/api/project-templates", json={"project_id": pid, "name": "steal"}).status_code in (403, 404)
    assert eve.delete(f"/api/projects/{pid}").status_code == 403
    assert eve.post(f"/api/projects/{pid}/archive", json={"archived": True}).status_code == 403


def test_assistant_turn_token_carries_the_asking_persons_team_role(world):
    """The assistant calls the API back with a short-lived token for the person who asked. It
    must be exactly as wide as that person: a viewer's turn cannot write, a stranger's cannot read."""
    mode, pid = world
    for who, name in (("viewer", "Vic Viewer"), ("stranger", "Eve Estimator"), ("estimator_member", "Sam Estimator"),
                      ("team_lead", "Tess Teamlead")):
        read, write = _expected(mode, who)
        token = agent_tokens.mint_turn(name, **({"user_id": _email(name)} if mode != "files" else {}))
        headers = {"X-Spline-Agent-Token": token}
        try:
            assert _gate("GET", f"/api/projects/{pid}", headers=headers) == read, who
            assert _gate("POST", f"/api/projects/{pid}/status", headers=headers) == write, who
        finally:
            agent_tokens.revoke_turn(token)


def _client(name):
    c = TestClient(main.app)
    c.cookies.set("spline_session", users.make_token(name, user_id=_email(name)))
    return c


READS = {"project": ("GET", ""), "annotations": ("GET", "/canvas/annotations"), "archive export": ("GET", "/archive"),
         "plan index": ("GET", "/plan-index"), "plan search": ("GET", "/canvas/plan-search?q=x"),
         "change orders": ("GET", "/change-orders"), "activity feed": ("GET", "/activity?limit=5"),
         "live stream": ("GET", "/live?last_seq=999999999"),
         "canvas state snapshot": ("GET", "/state"),
         # Estimating exports (#70): every download is a read of the project, so the team gate decides it.
         "takeoff file": ("GET", "/exports/takeoff.csv?prices=bid"), "bid summary": ("GET", "/exports/bid-summary?format=html"),
         "accounting budget": ("GET", "/exports/accounting?profile=procore&format=xlsx"),
         "Word proposal": ("GET", "/proposal?format=docx")}
WRITES = {"canvas PUT": ("PUT", "/canvas/annotations", {"base_rev": 0, "shapes": []}), "RFI": ("POST", "/rfi", {"title": "Q"}),
          "status": ("POST", "/status", {"status": "in_review"}), "bid export/freeze": ("POST", "/export", None),
          "change order": ("POST", "/change-orders", {}),
          "canvas ops": ("POST", "/ops", {"base_seq": 0, "ops": [{"kind": "shape", "id": "s1", "op": "create", "client_op_id": "m1", "fields": {"id": "s1"}}]}), "plan reindex": ("POST", "/plan-index/rebuild", None),
          "history revert": ("POST", "/revert", {"seq": 1}),
          "estimate edit": ("POST", "/edit", {"target": "addon_update", "id": "a", "fields": {"qty": 1}})}


@pytest.mark.parametrize("who,name", [("manager", "Pat Manager"), ("team_lead", "Tess Teamlead"), ("estimator_member", "Sam Estimator"),
                                      ("reviewer", "Rae Reviewer"), ("viewer", "Vic Viewer"), ("stranger", "Eve Estimator"),
                                      ("owner_seat", "Olive Owner")])
def test_real_handlers_follow_the_role_ladder(world, who, name):
    """The routes an estimator actually uses, driven through the client (not only the gate): a
    refused seat gets 403 on every one, an allowed seat reaches the handler (anything but 403)."""
    mode, pid = world
    read, write = _expected(mode, who)
    c = _client(name)
    p = f"/api/projects/{pid}"
    for label, (method, tail) in READS.items():
        got = c.request(method, p + tail).status_code
        assert (got == 403) == (read != "pass"), (label, got)
    for label, (method, tail, body) in WRITES.items():
        got = c.request(method, p + tail, **({"json": body} if body is not None else {})).status_code
        assert (got == 403) == (write != "pass"), (label, got)


def test_canvas_state_and_ops_routes_are_in_the_gate_sweep(world):
    """/state and /ops are per-project routes: the sweep above gates them with no edit, and this
    pins that they stay registered (a rename would silently drop them from the matrix)."""
    _, pid = world
    routes = _routes(pid)
    assert ("GET", f"/api/projects/{pid}/state") in routes and ("POST", f"/api/projects/{pid}/ops") in routes


def test_canvas_ops_cannot_write_through_a_refused_seat(world):
    """A refused seat's /ops changes nothing, in every storage mode: the project's document is
    identical afterwards (files mode answers 409 ops_unavailable to seats that may edit)."""
    mode, pid = world
    before = _client("Pat Manager").get(f"/api/projects/{pid}/canvas/annotations").json()
    body = WRITES["canvas ops"][2]
    for name in ("Vic Viewer", "Rae Reviewer", "Eve Estimator", "Olive Owner"):
        assert _client(name).post(f"/api/projects/{pid}/ops", json=body).status_code == 403, name
    after = _client("Pat Manager").get(f"/api/projects/{pid}/canvas/annotations").json()
    assert after == before


def test_import_archive_makes_the_importer_the_lead_in_database_modes(world):
    mode, pid = world
    if mode == "files":
        pytest.skip("teams exist only in database modes")
    import io, zipfile
    c = _client("Sam Estimator")
    r = c.post("/api/projects", json={"name": "Sam job"})
    assert r.status_code == 200, r.text
    created = r.json()["id"]
    assert [m for m in _client("Sam Estimator").get(f"/api/projects/{created}/members").json()["members"]
            if m["user_id"] == _email("Sam Estimator")][0]["role"] == "lead"
    assert created in [p["id"] for p in c.get("/api/projects").json()]
    assert pid in [p["id"] for p in c.get("/api/projects").json()]          # Sam is a member of the matrix project
    assert pid not in [p["id"] for p in _client("Eve Estimator").get("/api/projects").json()]


def test_unimported_dual_project_keeps_mains_name_rule(database, tmp_path, monkeypatch):
    """Regression: in dual mode a project that has only its JSON files (not yet imported) fell
    through the gate as 'no record', so any signed-in seat could open anyone's project."""
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    config.ROSTER.update(EXTRA)
    monkeypatch.setattr(otp_users, "ROLES", tuple(set({**TEST_ROSTER, **EXTRA}.values())))
    otp_users.save([{"email": _email(n), "name": n, "role": r, "pw": ""} for n, r in {**TEST_ROSTER, **EXTRA}.items()])
    monkeypatch.setenv("OTP_COLLAB_STORE", "files")
    mine = _client("Sam Estimator").post("/api/projects", json={"name": "Sam job"}).json()["id"]
    pats = _client("Pat Manager").post("/api/projects", json={"name": "Pat job"}).json()["id"]
    monkeypatch.setenv("OTP_COLLAB_STORE", "dual")
    db.migrate()
    sam = _client("Sam Estimator")
    assert sam.get(f"/api/projects/{mine}").status_code == 200
    assert sam.post(f"/api/projects/{mine}/status", json={"status": "in_review"}).status_code != 403
    assert sam.get(f"/api/projects/{pats}").status_code == 403
    assert sam.put(f"/api/projects/{pats}/canvas/annotations", json={"base_rev": 0}).status_code == 403
    assert [p["id"] for p in sam.get("/api/projects").json()] == [mine]
    assert _client("Eve Estimator").get(f"/api/projects/{mine}").status_code == 403
    assert _client("Pat Manager").get(f"/api/projects/{mine}").status_code == 200


def test_removal_revokes_cookie_personal_token_and_turn_token_at_once(world):
    mode, pid = world
    if mode == "files":
        pytest.skip("teams exist only in database modes")
    set_member = pytest.importorskip("collab.team.members").set_member
    sam = _client("Sam Estimator")
    personal = {"X-Spline-Agent-Token": agent_tokens.mint("Sam Estimator")}
    turn = {"X-Spline-Agent-Token": agent_tokens.mint_turn("Sam Estimator", user_id=_email("Sam Estimator"))}
    path = f"/api/projects/{pid}"
    agent = TestClient(main.app)
    agent.cookies.clear()
    assert sam.get(path).status_code == agent.get(path, headers=personal).status_code == agent.get(path, headers=turn).status_code == 200
    # an agent write it is given (rename_project; project status is not an agent route: agent_routes.ALLOWED)
    assert agent.patch(path, json={"name": "Maple Clinic (agent)"}, headers=personal).status_code == 200
    _client("Pat Manager").delete(path + f"/members/{_email('Sam Estimator')}").raise_for_status()
    assert sam.get(path).status_code == 403
    assert agent.get(path, headers=personal).status_code == 403
    assert agent.get(path, headers=turn).status_code == 403
    assert agent.patch(path, json={"name": "Maple Clinic (gone)"}, headers=personal).status_code == 403
    assert path.rsplit("/", 1)[1] not in [p["id"] for p in sam.get("/api/projects").json()]
    set_member(pid, _email("Sam Estimator"), "viewer")      # demotion is immediate too
    assert sam.get(path).status_code == 200
    assert sam.post(path + "/status", json={"status": "in_review"}).status_code == 403


def test_membership_api_validation_and_authority(world):
    mode, pid = world
    if mode == "files":
        pytest.skip("teams exist only in database modes")
    path = f"/api/projects/{pid}/members"
    lead, viewer, stranger, owner = _client("Tess Teamlead"), _client("Vic Viewer"), _client("Eve Estimator"), _client("Olive Owner")
    for bad in ({"user_id": "nobody@example.invalid", "role": "viewer"}, {"user_id": _email("Eve Estimator"), "role": "admin"},
                {"user_id": "", "role": "viewer"}, {"role": "viewer"}, {"user_id": "Eve Estimator", "role": "viewer"}):
        assert lead.post(path, json=bad).status_code in (400, 422), bad          # unknown account / role / display name
    assert viewer.post(path, json={"user_id": _email("Eve Estimator"), "role": "lead"}).status_code == 403   # no self-service escalation
    assert viewer.post(path, json={"user_id": _email("Vic Viewer"), "role": "lead"}).status_code == 403
    assert stranger.post(path, json={"user_id": _email("Eve Estimator"), "role": "lead"}).status_code == 403
    assert owner.post(path, json={"user_id": _email("Eve Estimator"), "role": "viewer"}).status_code == 403
    assert viewer.delete(path + f"/{_email('Rae Reviewer')}").status_code == 403
    assert stranger.get(path).status_code == 403
    assert "candidates" not in viewer.get(path).json() or viewer.get(path).json()["candidates"] == []
    assert lead.get(path).json()["candidates"]
    assert lead.post(path, json={"user_id": _email("Eve Estimator"), "role": "estimator"}).status_code == 200
    assert _client("Eve Estimator").get(f"/api/projects/{pid}").status_code == 200
    # a team on one project grants nothing on another
    other = _client("Pat Manager").post("/api/projects", json={"name": "Other"}).json()["id"]
    assert _client("Eve Estimator").get(f"/api/projects/{other}").status_code == 403
    assert lead.get(f"/api/projects/{other}/members").status_code == 403
    assert lead.post(f"/api/projects/{other}/members", json={"user_id": _email("Eve Estimator"), "role": "lead"}).status_code == 403


def test_last_lead_removal_is_defined_and_never_orphans_the_project(world):
    """Defined behavior: a lead may remove themself (even the last lead), and the project is
    never orphaned, because company managers and company leads always keep manage rights and
    can re-add a team."""
    mode, pid = world
    if mode == "files":
        pytest.skip("teams exist only in database modes")
    path = f"/api/projects/{pid}"
    set_member = pytest.importorskip("collab.team.members").set_member
    # the project's creator (Pat) is also a lead member; remove every project lead
    for name in ("Pat Manager", "Tess Teamlead"):
        set_member(pid, _email(name), None)
    tess = _client("Tess Teamlead")
    assert tess.get(path).status_code == 403
    assert _client("Pat Manager").get(path + "/members").json()["can_manage"]
    assert _client("Lee Lead").get(path + "/members").json()["can_manage"]
    assert _client("Pat Manager").post(path + "/members", json={"user_id": _email("Tess Teamlead"), "role": "lead"}).status_code == 200
    assert tess.get(path + "/members").json()["can_manage"]


def test_rename_and_duplicate_display_names_never_move_access(world):
    mode, pid = world
    if mode == "files":
        pytest.skip("teams exist only in database modes")
    rows = otp_users.load()
    for row in rows:
        if row["email"] == _email("Sam Estimator"):
            row["name"] = "Eve Estimator"          # Sam takes Eve's display name
    otp_users.save(rows)
    config.ROSTER.update({"Eve Estimator": "estimator"})
    sam = TestClient(main.app)
    sam.cookies.set("spline_session", users.make_token("Eve Estimator", user_id=_email("Sam Estimator")))
    eve_cookie = _client("Eve Estimator")             # a stale cookie naming Eve with Eve's own id
    path = f"/api/projects/{pid}"
    assert sam.get(path).status_code == 200            # access follows the account, not the label
    assert eve_cookie.get(path).status_code == 403
    assert sam.get("/api/me").json()["name"] == "Eve Estimator"


@pytest.mark.parametrize("who,allowed_files,allowed_db", [
    ("manager", True, True), ("company_lead", False, False), ("shared_agent", False, False), ("service", True, True),
    ("estimator_member", True, False), ("team_lead", False, True), ("viewer", False, False), ("reviewer", False, False),
    ("stranger", False, False), ("owner_seat", False, False)])
def test_delete_keeps_mains_rule_plus_explicit_project_lead(world, who, allowed_files, allowed_db):
    """Main: a manager or the project's owner may delete. Teams add exactly one grant: the explicit
    project lead. Whole-board seats that are not managers (company lead, shared agent token) still cannot
    (Sam is the legacy owner only in files mode; in database modes Sam is a plain estimator member)."""
    mode, pid = world
    c = TestClient(main.app)
    c.cookies.clear()
    kw = _identity(who)
    if kw.get("cookie"):
        c.cookies.set("spline_session", kw["cookie"].split("=", 1)[1])
    r = c.delete(f"/api/projects/{pid}", headers=kw.get("headers", {}))
    assert (r.status_code == 200) == (allowed_files if mode == "files" else allowed_db), (who, r.status_code, r.text)


def test_archive_export_import_round_trip_for_a_non_manager(world):
    """An estimator exports a project they belong to and imports it as a NEW one: they become its
    lead, others do not see it, a viewer cannot import into anyone else's project, and the failed-import
    cleanup (a delete) works for a non-manager."""
    mode, pid = world
    if mode == "files":
        pytest.skip("teams exist only in database modes")
    import pdf_fixtures as fitz
    doc = fitz.open()
    doc.new_page(width=300, height=200).insert_text((40, 60), "A101 FLOOR PLAN")
    src = store.PROJECTS_DIR / pid / "source"
    src.mkdir(parents=True, exist_ok=True)
    (src / "A101.pdf").write_bytes(doc.tobytes())
    store.update_project(pid, source_files=[{"name": "A101.pdf", "sha256": "x", "kind": "plan"}])
    sam = _client("Sam Estimator")
    data = sam.get(f"/api/projects/{pid}/archive")
    assert data.status_code == 200
    r = sam.post("/api/projects/import-archive", files={"file": ("a.otk", data.content, "application/zip")})
    assert r.status_code == 200, r.text
    new = r.json()["project"]["id"]
    assert new != pid
    assert sam.get(f"/api/projects/{new}").status_code == 200
    assert _client("Eve Estimator").get(f"/api/projects/{new}").status_code == 403
    assert _client("Vic Viewer").get(f"/api/projects/{new}").status_code == 403       # membership of the source does not carry over
    assert sam.get(f"/api/projects/{new}/members").json()["can_manage"]
    # the importer is the project lead, so they may delete it; a stranger may not
    assert _client("Eve Estimator").delete(f"/api/projects/{new}").status_code == 403
    assert sam.delete(f"/api/projects/{new}").status_code == 200
    assert sam.get(f"/api/projects/{new}").status_code == 404
    assert _client("Olive Owner").post("/api/projects/import-archive", files={"file": ("a.otk", data.content)}).status_code == 403


def test_company_wide_settings_and_library_ignore_project_roles(world):
    """Company library / trade settings (trades_in_scope, assemblies, costbook) belong to the company,
    not to a project: a project role (even lead) grants or removes nothing there."""
    mode, pid = world
    results = {}
    for who, name in (("lead", "Tess Teamlead"), ("viewer", "Vic Viewer"), ("stranger", "Eve Estimator"), ("manager", "Pat Manager")):
        c = _client(name)
        results[who] = (c.post("/api/settings", json={"trades_in_scope": ["flooring", "paint"]}).status_code,
                        c.put("/api/library/costbook/material/x", json={}).status_code,
                        c.get("/api/settings").status_code)
    assert results["lead"] == results["viewer"] == results["stranger"], results
    assert results["manager"][0] == 200
    assert results["stranger"][0] in (401, 403)


@pytest.mark.parametrize("who,name", [("viewer", "Vic Viewer"), ("reviewer", "Rae Reviewer"), ("estimator_member", "Sam Estimator"),
                                      ("stranger", "Eve Estimator")])
def test_estimating_exports_deliver_files_to_readers_and_refuse_strangers(world, who, name, monkeypatch):
    """#70: with a real estimate behind the project, every seat that may read it downloads all four
    export kinds (a 404 'no model' would hide a broken lookup), and a stranger gets a bare 403."""
    mode, pid = world
    from modules.estimator_guide import pipeline
    from modules.estimator_guide.model import EstimateLine, Measure, ScopeItem, WorksheetModel
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/no-such-dir-otp/pricing.json")
    pipeline.save_model(pid, WorksheetModel(
        project_id=pid, scope_items=[ScopeItem(id="s", finish_tag="X", measure=Measure(area_sf=10))],
        estimate_lines=[EstimateLine(id="m", item="Tile", role="finish", scope_item_ref="s", finish_tag="X", unit="sf", qty=10)]))
    read, _ = _expected(mode, who)
    c = _client(name)
    for tail in ("/exports/takeoff.csv", "/exports/takeoff.xlsx?prices=cost", "/exports/bid-summary?format=html",
                 "/exports/accounting", "/proposal?format=docx"):
        got = c.get(f"/api/projects/{pid}{tail}")
        assert got.status_code == (200 if read == "pass" else 403), (tail, got.status_code, got.text[:120])


@pytest.mark.parametrize("who,name,revert,restore", [
    ("manager", "Pat Manager", "ok", "ok"), ("company_lead", "Lee Lead", "ok", "ok"), ("team_lead", "Tess Teamlead", "ok", "ok"),
    ("estimator_member", "Sam Estimator", "ok", 403), ("reviewer", "Rae Reviewer", 403, 403), ("viewer", "Vic Viewer", 403, 403),
    ("stranger", "Eve Estimator", 403, 403), ("owner_seat", "Olive Owner", 403, 403)])
def test_history_revert_and_restore_never_exceed_the_seat(world, who, name, revert, restore):
    """P5-T1: reverting needs edit rights, restoring a version needs manage rights; refusal changes nothing."""
    mode, pid = world
    if mode == "files":
        pytest.skip("history requires collaboration storage")
    c = _client(name)
    with db.read_connection() as conn:
        seq = conn.execute("select seq from projects where id=%s", (pid,)).fetchone()["seq"]
    r = c.post(f"/api/projects/{pid}/revert", json={"seq": seq})
    assert (r.status_code == 403) == (revert == 403), (r.status_code, r.text)
    r = c.post(f"/api/projects/{pid}/restore", json={"seq": seq, "base_seq": seq})
    assert (r.status_code == 403) == (restore == 403), (r.status_code, r.text)
    with db.read_connection() as conn:
        assert conn.execute("select seq from projects where id=%s", (pid,)).fetchone()["seq"] >= seq
    if revert == 403:
        assert c.post(f"/api/projects/{pid}/revert", json={"seq": 1, "group_id": "g"}).status_code in (400, 403)
