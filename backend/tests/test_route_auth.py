"""Every /api route refuses an anonymous caller, except an explicit public allowlist.

This is the tenant's front door: a route added without ``Depends(require_auth)`` (or an
in-function check) would serve one company's data to the open internet. The test walks
the real route table, so a new route is covered the day it lands — if it must be public,
add it to PUBLIC deliberately, with a reason.
"""
import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import main

# (method, path) -> why it is public
PUBLIC = {
    ("GET", "/api/health"): "liveness probe; no tenant data (version + whether a key is set)",
    ("GET", "/api/product"): "branding before sign-in",
    ("GET", "/api/roster"): "login screen; empty list on a tenant",
    ("POST", "/api/login"): "the sign-in itself",
    ("GET", "/api/auth/config"): "sign-in mode (local or email), read before sign-in",
    ("POST", "/api/logout"): "clears the caller's own cookie",
    ("GET", "/api/email/unsubscribe"): "mail link, clicked signed out: an HMAC token binds one account + list + tenant and can only switch that person's mention emails off; bad token = generic page; rate-limited; tested in test_mention_unsubscribe.py",
    ("POST", "/api/email/unsubscribe"): "RFC 8058 one-click POST from the recipient's mail provider (no cookie, no Origin); same token, same single effect",
    ("GET", "/api/email/alerts/unsubscribe"): "job alert email link, clicked signed out: a sealed token binds one person + one alert kind + tenant and can only switch that kind off; bad token = generic page; rate-limited; tested in test_job_alerts.py",
    ("POST", "/api/email/alerts/unsubscribe"): "RFC 8058 one-click POST for a job alert (no cookie, no Origin); same token, same single effect",
    ("GET", "/api/email/activity-unsubscribe"): "activity email link, clicked signed out: the same HMAC token (list 'activity') binds one person + tenant and can only switch that person's activity emails off; bad token = generic page; rate-limited; tested in test_collab_catchup.py",
    ("POST", "/api/email/activity-unsubscribe"): "RFC 8058 one-click POST for activity emails (no cookie, no Origin); same token, same single effect",
    ("GET", "/api/share/{token}"): "capability URL: a 16+ char unguessable token, read-only GC report",
    ("GET", "/api/accept/{token}"): "client accept page (bid_outputs_api.py): a 22+ char unguessable token minted when a person sends the bid, bound to one project and the bid total it was sent with; shows only the client proposal; rate-limited; tested in test_bid_gate.py",
    ("GET", "/api/mcp/hello"): "the opentakeoff MCP server's discovery probe (mcp_api.py): says only that this port is the app, its MCP API version and whether it is the local app; no tenant data, no token; every other /api/mcp route needs the per-install agent token; tested in test_mcp_api.py",
    ("POST", "/api/accept/{token}"): "the client's acceptance from that page (same origin): same token, one effect — records the typed name and marks that bid Won through record_award; refused once accepted, revised, expired or closed",
}
# No route takes a machine token from a hosted control plane in this app.
CONTROL_TOKEN_ROUTES: dict = {}
# Refusal statuses that prove the gate held (404 = the object lookup came first, nothing leaked).
REFUSED = {401, 403, 404, 405}


def _routes():
    # FastAPI 0.143 keeps included routers as lazy route groups. OpenAPI expands
    # those groups, so router endpoints receive the same auth audit as inline routes.
    for path, operations in main.app.openapi()["paths"].items():
        if path.startswith("/api/"):
            for method in sorted(set(operations) & {"get", "post", "put", "patch", "delete"}):
                yield method.upper(), path


def _dummy(schema, spec, depth=0):
    """A minimal value satisfying an OpenAPI schema, so a request gets PAST body validation
    (FastAPI validates the body before a handler's in-function auth check runs, which would
    otherwise hide a missing gate behind a 422)."""
    if "$ref" in schema:
        schema = spec["components"]["schemas"][schema["$ref"].split("/")[-1]]
    for key in ("anyOf", "oneOf"):
        if key in schema:
            opts = [o for o in schema[key] if o.get("type") != "null"]
            return _dummy(opts[0], spec, depth + 1) if opts else None
    if "allOf" in schema:
        return _dummy(schema["allOf"][0], spec, depth + 1)
    if "enum" in schema:
        return schema["enum"][0]
    t = schema.get("type")
    if t == "object" or "properties" in schema:
        if depth > 4:
            return {}
        props = schema.get("properties", {})
        return {k: _dummy(props[k], spec, depth + 1) for k in schema.get("required", []) if k in props}
    return {"string": "x", "integer": 1, "number": 1.0, "boolean": False, "array": []}.get(t, "x")


def _probe(client, spec, method, path):
    url = _fill(path)
    r = client.request(method, url, json={})
    if r.status_code != 422:
        return r
    op = spec["paths"].get(path, {}).get(method.lower(), {})
    content = op.get("requestBody", {}).get("content", {})
    if "application/json" in content:
        r = client.request(method, url, json=_dummy(content["application/json"]["schema"], spec))
    elif "multipart/form-data" in content:
        sch = content["multipart/form-data"]["schema"]
        sch = spec["components"]["schemas"][sch["$ref"].split("/")[-1]] if "$ref" in sch else sch
        files, data = [], {}
        for k, v in sch.get("properties", {}).items():
            leaf = v.get("items", v)
            if leaf.get("format") == "binary" or leaf.get("contentMediaType") == "application/octet-stream":
                files.append((k, ("a.pdf", b"%PDF-1.4", "application/pdf")))
            else:
                data[k] = _dummy(v, spec)
        r = client.request(method, url, files=files or None, data={k: v for k, v in data.items() if v is not None})
    return r


def _fill(path: str) -> str:
    import re
    return re.sub(r"\{[^}]+\}", "x", path)


@pytest.mark.anonymous
def test_anonymous_client_is_refused_everywhere_but_the_allowlist():
    client = TestClient(main.app, raise_server_exceptions=False)
    spec = main.app.openapi()
    leaks = []
    n = 0
    for method, path in _routes():
        if (method, path) in PUBLIC:
            continue
        n += 1
        r = _probe(client, spec, method, path)
        if r.status_code not in REFUSED:
            leaks.append(f"{method} {path} -> {r.status_code}")
    assert n > 100, "route enumeration found suspiciously few routes"
    assert not leaks, "anonymous callers reached these routes:\n" + "\n".join(leaks)


@pytest.mark.anonymous
def test_public_routes_are_the_only_exceptions_and_exist():
    present = set(_routes())
    for key in PUBLIC:
        assert key in present, f"allowlist names a route that no longer exists: {key}"


@pytest.mark.anonymous
def test_public_routes_leak_no_names():
    client = TestClient(main.app)
    assert client.get("/api/roster").json()["users"] == []
    body = client.get("/api/health").json()
    assert "models" not in body and "extract" not in body


@pytest.mark.anonymous
def test_roster_says_whether_this_browser_has_a_session(persisted_test_seats):
    """The sign-in page asks /api/me only when the roster says there is a session (no 401 in a signed-out console);
    the flag is about the caller's own cookie only and names nobody."""
    import users
    anon = TestClient(main.app).get("/api/roster").json()
    assert anon["session"] is False and anon["users"] == []
    signed = TestClient(main.app)
    signed.cookies.set("spline_session", users.make_token("Pat Manager"))
    body = signed.get("/api/roster").json()
    assert body["session"] is True and body["users"] == []
    stale = TestClient(main.app)
    stale.cookies.set("spline_session", "not-a-token")
    assert stale.get("/api/roster").json()["session"] is False


@pytest.mark.anonymous
def test_api_docs_are_not_published():
    client = TestClient(main.app)
    for path in ("/api/docs", "/api/openapi.json", "/docs", "/openapi.json"):
        r = client.get(path)
        assert r.status_code == 404 or "swagger" not in r.text.lower(), path


def test_suites_routes_are_authenticated():
    """GET/PUT /api/company/suites: refused anonymous, readable signed in. (Routers pulled in with
    include_router do not show in app.routes on this FastAPI, so this checks them by name.)"""
    paths = main.app.openapi()["paths"]["/api/company/suites"]
    assert {"get", "put"} <= set(paths)
    anon = TestClient(main.app)
    anon.cookies.clear()
    assert anon.get("/api/company/suites").status_code == 401
    assert anon.put("/api/company/suites", json={"on": []}).status_code in (401, 403)
    assert TestClient(main.app).get("/api/company/suites").status_code == 200


