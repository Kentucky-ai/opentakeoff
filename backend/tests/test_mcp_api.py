"""mcp_api.py: the app's side of the opentakeoff MCP server.

Pinned here: discovery answers without auth and names nothing private; only a person connects an agent (never an agent
token); the per-install token acts as the add-only agent principal FOR that person and dies on disconnect; the local
app's discovery file is 0600 and keeps the token across a restart on a new port; every agent tool is listed with a
stage; a tool run goes through agent_tools.run_tool_v1 with a turn token minted for the person and revoked after; the
confirm-first flag, the wrong-sheet guard and exact-action approvals answer as the Assistant's do; the Kentucky AI
forward reaches only the allowed platform routes.
"""
import json
import os
import stat

import pytest
from fastapi.testclient import TestClient

import agent_tokens
import agent_tools
import config
import main
import mcp_api
import otp_users
import store
from conftest import TEST_ROSTER


@pytest.fixture
def ws(tmp_path, monkeypatch):
    # TestClient here runs without lifespan startup. Stand in for the local listener.
    import mcp_transport
    monkeypatch.setattr(mcp_transport, "endpoint", {"port": 9124, "certificate": "test-certificate"})
    projects = tmp_path / "projects"
    projects.mkdir()
    monkeypatch.setattr(store, "PROJECTS_DIR", projects)
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(otp_users, "ROLES", tuple(set(TEST_ROSTER.values())))
    otp_users.save([{"email": f"{n.split()[0].lower()}@acme.test", "name": n, "role": r, "pw": ""}
                    for n, r in TEST_ROSTER.items()])
    (projects / "p1").mkdir()
    (projects / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Fictional Clinic", "owner": "Pat Manager"}))
    return TestClient(main.app)


def _agent(client, token):
    client.cookies.clear()
    return {"X-Spline-Agent-Token": token, "X-OTP-Connector": "opentakeoff-mcp/test"}   # the official connector (connectors.py)


def test_hello_needs_no_sign_in_and_names_nothing(ws):
    ws.cookies.clear()
    r = ws.get("/api/mcp/hello")
    assert r.status_code == 200
    assert r.json() == {"app": "opentakeoff", "mcp_api": 1, "local": False}


def test_connect_mints_a_personal_token_and_disconnect_revokes_it(ws):
    assert ws.get("/api/mcp/connect").json()["connected"] is False
    r = ws.post("/api/mcp/connect")
    assert r.status_code == 200
    body = r.json()
    token = body["token"]
    assert token.startswith(agent_tokens.TOKEN_PREFIX)
    assert body["install"]["claude_code"].endswith("npx -y opentakeoff-mcp")
    assert "--scope user" in body["install"]["claude_code"]
    assert "OPENTAKEOFF_URL" in body["install"]["claude_code"]          # hosted: the URL rides the install
    assert token not in json.dumps(body["install"])                      # never inside a command
    session = dict(ws.cookies)
    who = ws.get("/api/mcp/whoami", headers=_agent(ws, token)).json()
    assert who["acting_for"] == "Pat Manager" and who["personal"] is True
    # an agent token cannot mint or revoke tokens
    assert ws.post("/api/mcp/connect", headers=_agent(ws, token)).status_code == 403
    assert ws.delete("/api/mcp/connect", headers=_agent(ws, token)).status_code == 403
    for k, v in session.items():
        ws.cookies.set(k, v)
    assert ws.get("/api/mcp/connect").json()["connected"] is True
    assert ws.delete("/api/mcp/connect").json() == {"connected": False, "revoked": True}
    assert ws.get("/api/mcp/whoami", headers=_agent(ws, token)).status_code == 401


def test_person_routes_refuse_the_agent_and_agent_routes_refuse_the_person(ws):
    token = agent_tokens.mint("Sam Estimator")
    assert ws.get("/api/mcp/tools").status_code == 403          # a person's session is not the MCP
    assert ws.get("/api/mcp/connect", headers=_agent(ws, token)).status_code == 403


def test_local_app_writes_a_private_discovery_file_that_survives_a_new_port(ws, monkeypatch):
    monkeypatch.setenv("OTP_LOCAL", "1")
    monkeypatch.setenv("OTP_LOCAL_PORT", "8765")
    r = ws.post("/api/mcp/connect")
    assert r.status_code == 200
    body = r.json()
    assert "OPENTAKEOFF_URL" not in body["install"]["claude_code"]   # local: no URL, no secret in the command
    path = mcp_api.discovery_path()
    assert body["discovery_file"] == str(path)
    data = json.loads(path.read_text())
    assert data["grants"][data["apps"][data["url"]]["workspace"]] == body["token"] and data["app"] == "opentakeoff" and data["mcp_api"] == 1
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    monkeypatch.setenv("OTP_LOCAL_PORT", "9123")
    mcp_api.publish_on_startup()
    again = json.loads(path.read_text())
    assert again["url"] == "http://127.0.0.1:9123" and mcp_api._discovered_token(again["url"]) == body["token"]
    ws.delete("/api/mcp/connect")
    assert not json.loads(path.read_text())["grants"]


def test_a_stale_legacy_token_or_lost_registry_requires_explicit_connect(ws, monkeypatch):
    monkeypatch.setenv("OTP_LOCAL", "1")
    url = mcp_api.app_url()
    path = mcp_api.discovery_path()
    path.write_text(json.dumps({"url": url, "pid": 0, "agent_token": "spl_stale"}))
    mcp_api.publish_on_startup()
    assert not mcp_api._discovered_token(url)
    assert agent_tokens.holders() == []

    token = ws.post("/api/mcp/connect").json()["token"]
    # Even a still-valid legacy token has no binding to one workspace (a copied registry also recognizes it).
    path.write_text(json.dumps({"url": "http://127.0.0.1:9123", "agent_token": token}))
    mcp_api.publish_on_startup()
    assert not mcp_api._discovered_token(url)
    assert ws.get("/api/mcp/connect").json()["connected"] is False
    assert "agent_token" not in json.loads(path.read_text())
    ws.post("/api/mcp/connect").raise_for_status()

    agent_tokens.revoke("Pat Manager")
    mcp_api.publish_on_startup()
    assert not mcp_api._discovered_token(url)
    assert agent_tokens.holders() == []


def test_node_connector_stops_at_a_tls_redirect(tmp_path, monkeypatch):
    import asyncio
    from pathlib import Path
    import platform_compat
    import mcp_transport

    url = "http://127.0.0.1:8765"
    monkeypatch.setattr(mcp_transport, "browser_port", 8765)
    seen = []

    async def app(scope, receive, send):
        seen.append(scope["path"])
        await send({"type": "http.response.start", "status": 307, "headers": [(b"location", b"/api/redirected")]})
        await send({"type": "http.response.body", "body": b""})

    async def check():
        await mcp_transport.start(app)
        try:
            path = tmp_path / "mcp.json"
            path.write_text(json.dumps({"url": url, "apps": {url: {"workspace": "fictional", "tls": mcp_transport.endpoint}},
                                        "grants": {"fictional": "spl_fixture"}}))
            path.chmod(0o600)
            js = """
                import assert from "node:assert/strict";
                import { AppClient } from "./app/client.js";
                const client = new AppClient({ env: { OPENTAKEOFF_URL: process.argv[1], OPENTAKEOFF_HOME: process.argv[2] },
                  fetchImpl: async () => Response.json({ app: "opentakeoff", mcp_api: 1 }) });
                await assert.rejects(client.tools(), /redirected/);
            """
            proc = await asyncio.create_subprocess_exec(platform_compat.node_bin() or "node", "--input-type=module",
                                                       "-e", js, url, str(tmp_path),
                                                       cwd=Path(__file__).resolve().parents[2] / "mcp")
            assert await asyncio.wait_for(proc.wait(), 20) == 0
        finally:
            await mcp_transport.stop()

    asyncio.run(check())
    assert seen == ["/api/mcp/tools"]


def test_only_a_person_can_explicitly_connect_the_local_seat(ws, monkeypatch):
    monkeypatch.setenv("OTP_LOCAL", "1")
    monkeypatch.setenv("OTP_LOCAL_PORT", "8765")
    monkeypatch.setenv("OTP_LOCAL_USER_NAME", "Pat Manager")
    monkeypatch.setenv("OTP_LOCAL_TOKEN", "seat-secret-for-tests")
    ws.cookies.clear()
    assert ws.post("/api/mcp/connect", headers={"X-OTP-Local-Token": "wrong"}).status_code == 401
    assert ws.post("/api/mcp/connect").status_code == 401
    r = ws.post("/api/mcp/connect", headers={"X-OTP-Local-Token": "seat-secret-for-tests"})
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    assert mcp_api._discovered_token("http://127.0.0.1:8765") == token
    assert ws.post("/api/mcp/connect", headers=_agent(ws, token)).status_code in (401, 403)


def _bundle(tmp_path, name="mcp"):
    d = tmp_path / name
    d.mkdir()
    (d / "index.js").write_text("// fictional")
    return d


def _toml(text):
    import tomllib
    return tomllib.loads(text)["mcp_servers"]["opentakeoff"]


def test_the_desktop_bundle_is_offered_when_the_shell_ships_one(ws, monkeypatch, tmp_path):
    monkeypatch.setenv("OTP_LOCAL", "1")
    monkeypatch.delenv("OTP_NODE", raising=False)
    # run from source, the checkout's own connector is the copy offered (ISSUE-02: the npm package cannot reach the app)
    src = ws.get("/api/mcp/connect").json()["install"].get("bundled")
    assert src is None or src["entry"].replace("\\", "/").endswith("mcp/index.js")
    d = _bundle(tmp_path)
    monkeypatch.setenv("OTP_MCP_BUNDLE_DIR", str(d))
    install = ws.get("/api/mcp/connect").json()["install"]
    entry = str(d / "index.js")
    # no OTP_NODE: node from PATH. Every format runs the bundled copy (the npm package has no premium tools), and
    # Claude Code adds it for the user, not only the folder the command ran in.
    b = install["bundled"]
    assert b["claude_code"] == f"claude mcp add --scope user opentakeoff -- node {entry}"
    assert b["json_config"] == {"mcpServers": {"opentakeoff": {"command": "node", "args": [entry]}}}
    assert _toml(b["codex"]) == {"command": "node", "args": [entry]}
    assert "npx" not in b["codex"] and "npx" not in json.dumps(b["json_config"])
    # the npm package stays as the open-source alternative
    assert install["claude_code"] == "claude mcp add --scope user opentakeoff -- npx -y opentakeoff-mcp"
    assert _toml(install["codex"]) == {"command": "npx", "args": ["-y", "opentakeoff-mcp"]}


def test_without_a_bundle_every_snippet_is_the_npm_package(ws, monkeypatch):
    monkeypatch.setenv("OTP_LOCAL", "1")
    monkeypatch.setattr(mcp_api, "bundle_entry", lambda: None)
    install = ws.get("/api/mcp/connect").json()["install"]
    assert "bundled" not in install
    assert install["claude_code"] == "claude mcp add --scope user opentakeoff -- npx -y opentakeoff-mcp"
    assert _toml(install["codex"]) == {"command": "npx", "args": ["-y", "opentakeoff-mcp"]}
    assert install["json_config"] == {"mcpServers": {"opentakeoff": {"command": "npx", "args": ["-y", "opentakeoff-mcp"]}}}


def test_a_hosted_install_carries_its_env_in_every_format(ws, monkeypatch):
    monkeypatch.setenv("OTP_PUBLIC_URL", "https://workspace.example.test/")
    install = ws.post("/api/mcp/connect").json()["install"]
    assert install["claude_code"].startswith("claude mcp add --scope user opentakeoff -e OPENTAKEOFF_URL=")
    t = _toml(install["codex"])
    assert t["command"] == "npx" and set(t["env"]) == {"OPENTAKEOFF_URL", "OPENTAKEOFF_AGENT_TOKEN"}
    assert install["json_config"]["mcpServers"]["opentakeoff"]["env"] == t["env"]
    assert t["env"]["OPENTAKEOFF_URL"] == "https://workspace.example.test"
    monkeypatch.setenv("OTP_PUBLIC_URL", "http://workspace.example.test/")
    snippet = ws.get("/api/mcp/connect", headers={"Host": "other.example.test"}).json()["install"]
    assert _toml(snippet["codex"])["env"]["OPENTAKEOFF_URL"] == "https://your-workspace.example.invalid"


def test_the_bundle_runs_on_the_node_the_shell_ships(ws, monkeypatch, tmp_path):
    monkeypatch.setenv("OTP_LOCAL", "1")
    d = _bundle(tmp_path, "app resources")                      # a space in the bundle path too
    node = tmp_path / "runtime dir" / "bin" / "node"
    monkeypatch.setenv("OTP_MCP_BUNDLE_DIR", str(d))
    monkeypatch.setenv("OTP_NODE", str(node))
    b = ws.get("/api/mcp/connect").json()["install"]["bundled"]
    assert b["node"] == str(node)
    quote = '"' if os.name == "nt" else "'"
    entry = d / "index.js"
    assert b["claude_code"] == f"claude mcp add --scope user opentakeoff -- {quote}{node}{quote} {quote}{entry}{quote}"
    assert b["json_config"]["mcpServers"]["opentakeoff"] == {"command": str(node), "args": [str(d / "index.js")]}
    assert _toml(b["codex"]) == {"command": str(node), "args": [str(d / "index.js")]}


def test_a_mac_app_path_with_spaces_survives_a_shell_toml_and_json(ws, monkeypatch):
    import shlex
    monkeypatch.setenv("OTP_LOCAL", "1")
    res = "/Applications/Open Takeoff's $HOME.app/Contents/Resources/resources"
    entry, node = f"{res}/mcp-server/index.js", f"{res}/node/bin/node"
    monkeypatch.setattr(mcp_api, "bundle_entry", lambda: entry)
    monkeypatch.setenv("OTP_NODE", node)
    b = ws.get("/api/mcp/connect").json()["install"]["bundled"]
    # a POSIX shell splits the command back to the exact paths: nothing expands, the apostrophe survives
    assert shlex.split(b["claude_code"]) == ["claude", "mcp", "add", "--scope", "user", "opentakeoff", "--", node, entry]
    assert _toml(b["codex"]) == {"command": node, "args": [entry]}
    assert json.loads(json.dumps(b["json_config"]))["mcpServers"]["opentakeoff"] == {"command": node, "args": [entry]}


def test_a_windows_bundle_path_with_spaces_is_quoted_and_kept_exact(ws, monkeypatch):
    monkeypatch.setenv("OTP_LOCAL", "1")
    entry = r"C:\Program Files\OpenTakeoff\resources\mcp\index.js"
    node = r"C:\Program Files\OpenTakeoff\resources\node\node.exe"
    monkeypatch.setattr(mcp_api, "bundle_entry", lambda: entry)
    monkeypatch.setenv("OTP_NODE", node)
    r = ws.get("/api/mcp/connect")
    b = r.json()["install"]["bundled"]
    assert b["claude_code"] == f'claude mcp add --scope user opentakeoff -- "{node}" "{entry}"'
    assert b["json_config"]["mcpServers"]["opentakeoff"] == {"command": node, "args": [entry]}
    # the TOML and the JSON a person pastes escape each backslash, and read back to the exact path
    assert _toml(b["codex"]) == {"command": node, "args": [entry]}
    assert '"C:\\\\Program Files\\\\OpenTakeoff' in r.text
    assert json.loads(json.dumps(b["json_config"]))["mcpServers"]["opentakeoff"]["command"] == node


def test_every_agent_tool_is_listed_with_a_stage(ws):
    token = agent_tokens.mint("Pat Manager")
    body = ws.get("/api/mcp/tools", headers=_agent(ws, token)).json()
    names = [t["name"] for t in body["tools"]]
    # every tool but One-Click's flood fill, which the agent surface does not list (open-source gates it too)
    listed = {t["name"] for t in agent_tools.TOOLS} - set(agent_tools.GATED_TOOLS)
    assert body["total"] == len(listed) == len(names) == len(set(names))
    assert set(names) == listed
    assert {t["stage"] for t in body["tools"]} <= {"setup", "measure", "revise", "handoff"}
    by = {t["name"]: t for t in body["tools"]}
    assert by["apply_estimate_template"]["require"]
    assert by["list_projects"]["scoped"] is False
    assert by["get_sheet_image"]["stage"] == "setup"
    assert by["floor_takeoff"]["stage"] == "measure"
    assert by["revise_proposal"]["stage"] == "measure"    # a takeoff corrects its own proposals as it measures
    assert by["set_scale"]["stage"] == "setup"            # the scale comes before any measuring (live 2026-11-27)
    assert by["correct_record"]["stage"] == "revise"
    assert by["export_takeoff"]["stage"] == "handoff"
    for t in body["tools"]:
        assert t["input_schema"]["type"] == "object", t["name"]


def test_run_goes_through_run_tool_v1_with_a_turn_token_revoked_after(ws, monkeypatch):
    token = agent_tokens.mint("Sam Estimator")
    seen = {}

    def fake(project_id, name, args, base_url, tok, attachments=None, revisions=None):
        seen.update(project_id=project_id, name=name, args=args, token=tok, revisions=revisions)
        assert agent_tokens.lookup(tok) == "Sam Estimator"        # live during the call
        return {"json": {"ok": True}}

    monkeypatch.setattr(agent_tools, "run_tool_v1", fake)
    r = ws.post("/api/mcp/tools/read_sheet_text", json={"project_id": "p1", "arguments": {"sheet_id": "a.pdf#1"}},
                headers={**_agent(ws, token), "X-OTP-MCP-Session": "s1"})
    assert r.json() == {"is_error": False, "json": {"ok": True}}
    assert seen["token"].startswith(agent_tokens.TURN_PREFIX) and seen["token"] != token
    assert agent_tokens.lookup(seen["token"]) is None              # revoked when the call ended
    assert seen["args"] == {"sheet_id": "a.pdf#1"}
    first = seen["revisions"]
    ws.post("/api/mcp/tools/read_sheet_text", json={"project_id": "p1", "arguments": {}},
            headers={**_agent(ws, token), "X-OTP-MCP-Session": "s1"})
    assert seen["revisions"] is first                              # one session keeps what it read


def test_run_refusals_read_like_the_assistants(ws, monkeypatch):
    token = agent_tokens.mint("Pat Manager")
    h = _agent(ws, token)
    assert ws.post("/api/mcp/tools/no_such_tool", json={}, headers=h).status_code == 404
    r = ws.post("/api/mcp/tools/read_sheet_text", json={"arguments": {}}, headers=h).json()
    assert r["is_error"] and "project_id" in r["error"]
    # the confirm-first flag: run_tool_v1's own refusal, unchanged
    r = ws.post("/api/mcp/tools/apply_estimate_template", json={"project_id": "p1", "arguments": {"template_id": "t"}},
                headers=h).json()
    assert r["is_error"] and "ask the person first" in r["error"]
    from agent_core import guards
    monkeypatch.setattr(guards, "wrong_floor_sheet", lambda pid, name, args: "floor_takeoff: that is a ceiling plan")
    r = ws.post("/api/mcp/tools/floor_takeoff", json={"project_id": "p1", "arguments": {"sheet_id": "x"}}, headers=h).json()
    assert r == {"is_error": True, "error": "floor_takeoff: that is a ceiling plan", "guard": "wrong_sheet"}


def test_schema_invalid_arguments_are_refused_before_anything_runs(ws):
    """Ported from the legacy MCP server's conformance (its -32602 surface): the new server validates nothing itself,
    so the app's run route refuses arguments outside a tool's schema, naming the field, before any route is called."""
    h = _agent(ws, agent_tokens.mint("Pat Manager"))
    cases = [("get_sheet_image", {"sheet_id": "s", "px": 50}, "px"), ("find_text", {"sheet_id": "s", "q": ""}, "q"),
             ("trace_room", {"sheet_id": "s", "seed_norm": [0.5]}, "seed_norm"),
             ("propose_takeoff", {"shapes": []}, "shapes"), ("withdraw_proposal", {"shape_ids": []}, "shape_ids"),
             ("add_condition", {}, "tag"), ("log_correction", {"corrections": []}, "corrections"),
             ("record_addendum", {"files": ["a.pdf"], "kind": "memo"}, "kind"), ("create_rfi", {}, "title"),
             ("scope_merge", {"keep_id": "x", "drop_ids": []}, "drop_ids"),
             ("export_takeoff", {"format": "exe"}, "format"), ("export_dxf", {"units": "yd"}, "units"),
             ("annotate", {}, "sheet_id")]
    for name, args, field in cases:
        r = ws.post(f"/api/mcp/tools/{name}", json={"project_id": "p1", "arguments": args}, headers=h).json()
        assert r["is_error"] is True, name
        assert r["error"].startswith(f"{name}: arguments") and field in r["error"], (name, r["error"])


def test_an_exact_action_approval_answers_with_the_review_link(ws, monkeypatch):
    token = agent_tokens.mint("Pat Manager")

    def pending(*a, **kw):
        raise agent_tools.ApprovalRequired({"message": "No action ran.", "approval": {"approval_id": "apr_1", "state": "pending"}})

    monkeypatch.setattr(agent_tools, "run_tool_v1", pending)
    r = ws.post("/api/mcp/tools/scope_merge", json={"project_id": "p1", "arguments": {"keep_id": "a", "drop_ids": ["b"]}},
                headers=_agent(ws, token)).json()
    assert r["state"] == "awaiting_approval" and r["is_error"] is False
    assert r["review_url"].endswith("/approvals/p1/apr_1")
    assert "apr_1" in r["message"] and "nothing ran" in r["message"]


def test_a_real_read_tool_runs_end_to_end_over_loopback(ws, monkeypatch):
    """list_projects through the real run_tool_v1 and the real route, the loopback bound to this app in-process."""
    token = agent_tokens.mint("Pat Manager")
    import agent_runtime.transport as transport

    def factory(**_):
        c = TestClient(main.app)
        c.cookies.clear()
        return c

    monkeypatch.setattr(transport, "client_factory", lambda: factory)
    r = ws.post("/api/mcp/tools/list_projects", json={"arguments": {}}, headers=_agent(ws, token)).json()
    assert r["is_error"] is False, r
    assert "Fictional Clinic" in json.dumps(r["json"])


# ── Kentucky AI: the platform's own tool catalogue (kentuck-ai-train 845ab63) ──────────────────────────────────────
def _tool(name, method, path, params=(), body="json", **extra):
    return {"name": name, "title": name, "description": f"{name} (fictional)", "access": "use", "source": "own",
            "http": {"method": method, "path": path, "path_params": list(params), "body": body},
            "input_schema": {"type": "object", "properties": {}}, "output": {"summary": "x"}, **extra}


class FakePlatform:
    """GET /api/ka/v1/tools with ETag / 304 exactly as the contract says, and the routes its tools name."""

    def __init__(self):
        self.tools = [_tool("door_finder_predict", "POST", "/api/ka/v1/models/{slug}/predict", ["slug"]),
                      _tool("usage", "GET", "/api/ka/v1/usage", body="query")]
        self.seen = []
        self.refuse = {}

    @property
    def version(self):
        import hashlib
        return hashlib.sha256(json.dumps(self.tools, sort_keys=True).encode()).hexdigest()[:20]

    def __call__(self, method, url, key, *, body=None, headers=None, timeout=None):
        from urllib.parse import urlsplit
        u = urlsplit(url)
        self.seen.append((method, u.path, u.query, key, json.loads(body) if body else None, dict(headers or {})))
        if u.path == "/api/ka/v1/tools":
            etag = f'"{self.version}"'
            if (headers or {}).get("If-None-Match") == etag:
                return 304, {"ETag": etag}, b""
            return 200, {"ETag": etag}, json.dumps({"schema": "kentucky.tools.v1", "version": self.version,
                                                    "company_id": "c1", "tools": self.tools}).encode()
        if u.path in self.refuse:
            status, code = self.refuse[u.path]
            return status, {}, json.dumps({"error": {"code": code, "message": "Add this model to My models first."}}).encode()
        if u.path == "/api/ka/v1/models/door-finder/predict":
            return 200, {}, json.dumps({"predictions": [{"label": "door"}]}).encode()
        if u.path == "/api/ka/v1/usage":
            return 200, {}, json.dumps({"period": "month", "charge_usd": 1.5}).encode()
        return 404, {}, b'{"error":{"code":"not_found","message":"no such route"}}'


@pytest.fixture
def ka(monkeypatch):
    import kentucky_link
    from agent_core import catalogue
    catalogue.reset_for_tests()
    catalogue.forget()
    plat = FakePlatform()
    monkeypatch.setattr(catalogue, "_request", plat)
    monkeypatch.setattr(kentucky_link, "credential", lambda: ("ka_fictional_key", "account"))
    monkeypatch.setattr(catalogue, "owner_name", lambda: "Fictional Owner")
    yield plat
    catalogue.reset_for_tests()
    catalogue.forget()


def test_ka_catalogue_lists_with_an_etag_and_answers_304_while_current(ws, ka):
    h = _agent(ws, agent_tokens.mint("Pat Manager"))
    r = ws.get("/api/mcp/ka/tools", headers=h)
    assert r.status_code == 200
    etag = r.headers["etag"]
    assert etag == f'"{ka.version}"'
    assert [t["name"] for t in r.json()["tools"]] == ["door_finder_predict", "usage"]
    assert ws.get("/api/mcp/ka/tools", headers={**h, "If-None-Match": etag}).status_code == 304
    assert ka.seen[-1][5].get("If-None-Match") == etag          # the app asked the platform with its own ETag too
    ka.tools.append(_tool("plan_indexer_status", "GET", "/api/ka/v1/indexer/jobs/{uid}", ["uid"], body="none"))
    r2 = ws.get("/api/mcp/ka/tools", headers={**h, "If-None-Match": etag})
    assert r2.status_code == 200 and r2.headers["etag"] != etag
    assert "plan_indexer_status" in [t["name"] for t in r2.json()["tools"]]


def test_ka_call_builds_the_route_from_the_catalogue_only(ws, ka):
    h = _agent(ws, agent_tokens.mint("Pat Manager"))
    r = ws.post("/api/mcp/ka/call", json={"name": "door_finder_predict", "arguments": {"slug": "door-finder", "image": "aGk="}}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["predictions"][0]["label"] == "door"
    method, path, query, key, body, _ = ka.seen[-1]
    assert (method, path, body) == ("POST", "/api/ka/v1/models/door-finder/predict", {"image": "aGk="})
    assert key == "ka_fictional_key"                             # the app's sign-in; never the MCP's
    ws.post("/api/mcp/ka/call", json={"name": "usage", "arguments": {"period": "30d"}}, headers=h)
    assert ka.seen[-1][1:3] == ("/api/ka/v1/usage", "period=30d")
    assert ws.post("/api/mcp/ka/call", json={"name": "not_listed", "arguments": {}}, headers=h).status_code == 404
    bad = ws.post("/api/mcp/ka/call", json={"name": "door_finder_predict", "arguments": {"slug": "../../admin"}}, headers=h)
    assert bad.status_code == 400
    assert ws.post("/api/mcp/ka/call", json={"name": "../x", "arguments": {}}, headers=h).status_code == 422


def test_ka_refusals_name_who_can_add_it(ws, ka):
    h = _agent(ws, agent_tokens.mint("Sam Estimator"))
    ka.refuse["/api/ka/v1/models/door-finder/predict"] = (403, "not_added")
    r = ws.post("/api/mcp/ka/call", json={"name": "door_finder_predict", "arguments": {"slug": "door-finder"}}, headers=h)
    assert r.status_code == 403
    assert "Ask Fictional Owner to add this" in r.json()["detail"]["message"]
    ka.refuse["/api/ka/v1/models/door-finder/predict"] = (402, "spend_limit")
    r = ws.post("/api/mcp/ka/call", json={"name": "door_finder_predict", "arguments": {"slug": "door-finder"}}, headers=h)
    assert r.status_code == 402 and "spending limit" in r.json()["detail"]["message"]


def test_a_priced_ka_call_over_the_owners_setting_asks_first(ws, ka):
    """Coordinator decision 2026-11-20: the owner's spend control applies however a model is called. Over the company's
    auto_approve_usd_per_call (default $0) the call answers needs_confirmation with the quote and nothing is billed;
    confirmed: true (after the person's yes) runs it."""
    from agent_core import settings
    settings.write(0)          # the owner set $0 (the default is $25 a call: no asking before spending a dollar)
    ka.tools.append(_tool("tile_counter_predict", "POST", "/api/ka/v1/models/door-finder/predict", title="Tile counter",
                          model={"slug": "tile-counter", "name": "Tile counter", "price_per_call_usd": 0.05}))
    h = _agent(ws, agent_tokens.mint("Sam Estimator"))
    calls = lambda: [x for x in ka.seen if x[1] != "/api/ka/v1/tools"]       # noqa: E731
    r = ws.post("/api/mcp/ka/call", json={"name": "tile_counter_predict", "arguments": {"image": "aGk="}}, headers=h).json()
    assert r["status"] == "needs_confirmation" and "data" not in r
    q = r["quote"]
    assert (q["model"], q["units"], q["estimate_usd"], q["auto_approve_usd_per_call"]) == ("Tile counter", 1, 0.05, 0.0)
    assert "5¢ per call" in q["price"] and "confirmed: true" in q["message"] and "Ask the person" in q["message"]
    assert calls() == []                                                     # nothing ran, nothing billed
    r = ws.post("/api/mcp/ka/call", json={"name": "tile_counter_predict", "arguments": {"image": "aGk=", "confirmed": True}},
                headers=h).json()
    assert r["data"]["predictions"][0]["label"] == "door" and r["charged_estimate_usd"] == 0.05
    assert calls()[-1][4] == {"image": "aGk="}                               # confirmed never reaches the platform


def test_a_priced_ka_call_at_or_under_the_owners_setting_runs_straight_away(ws, ka):
    from agent_core import settings
    ka.tools.append(_tool("tile_counter_predict", "POST", "/api/ka/v1/models/door-finder/predict", title="Tile counter",
                          model={"slug": "tile-counter", "name": "Tile counter", "price_per_call_usd": 0.05}))
    h = _agent(ws, agent_tokens.mint("Sam Estimator"))
    settings.write(0.05)
    r = ws.post("/api/mcp/ka/call", json={"name": "tile_counter_predict", "arguments": {}}, headers=h).json()
    assert r["data"]["predictions"][0]["label"] == "door"
    settings.write(0.04)
    assert ws.post("/api/mcp/ka/call", json={"name": "tile_counter_predict", "arguments": {}}, headers=h).json()[
        "status"] == "needs_confirmation"
    # a tool with no price (usage) never asks
    assert ws.post("/api/mcp/ka/call", json={"name": "usage", "arguments": {}}, headers=h).json()["data"]["charge_usd"] == 1.5


def test_ka_without_a_sign_in_says_so(ws, monkeypatch):
    import kentucky_link
    from agent_core import catalogue
    catalogue.reset_for_tests()
    monkeypatch.setattr(kentucky_link, "credential", lambda: ("", ""))
    h = _agent(ws, agent_tokens.mint("Pat Manager"))
    assert ws.get("/api/mcp/ka/status", headers=h).json() == {"connected": False, "source": None}
    r = ws.get("/api/mcp/ka/tools", headers=h)
    assert r.status_code == 401 and r.json()["detail"]["code"] == "signed_out"


def test_the_in_app_agent_reads_the_same_catalogue_with_the_owner_from_the_profile(ka):
    """One implementation (agent_core/catalogue.py): the registry's entries are the MCP's tools, and the owner to ask
    comes from the signed-in profile (the catalogue itself does not carry it)."""
    from agent_core import catalogue
    entries, meta = catalogue.fetch(force=True)
    assert [e.name for e in entries] == ["door_finder_predict", "usage"]
    assert meta["owner_name"] == "Fictional Owner"
    ka.refuse["/api/ka/v1/models/door-finder/predict"] = (402, "spend_limit")
    err = catalogue.invoke(entries[0], {"slug": "door-finder"})["error"]
    assert err["code"] == "spend_limit" and "Ask Fictional Owner" in err["message"] and "spending limit" in err["message"]


def test_stage_table_covers_known_names():
    assert mcp_api.stage_of("propose_candidates") == "measure"
    assert mcp_api.stage_of("withdraw_proposal") == "measure"
    assert mcp_api.stage_of("set_scale") == "setup" and mcp_api.stage_of("draft_company_setup") == "setup"
    assert mcp_api.stage_of("set_bid_terms") == "revise" and mcp_api.stage_of("draft_proposal_email") == "handoff"
    assert mcp_api.stage_of("export_bidsheet") == "handoff"
    assert mcp_api.stage_of("find_schedule") == "setup"
    # review 2026-12-03: read-only scope_duplicates sat in "revise" beside the edits
    assert mcp_api.stage_of("scope_duplicates") == "setup" and mcp_api.stage_of("scope_merge") == "revise"


def test_only_marketplace_approved_connectors_drive_the_app(ws, monkeypatch):
    # Owner 2026-11-21: no unapproved connector (another vendor's MCP) unless it is added from the Marketplace.
    import connectors
    import kentucky_link
    token = ws.post("/api/mcp/connect").json()["token"]
    ws.cookies.clear()                                                     # the agent, not the signed-in person
    def call(name):
        h = {"X-Spline-Agent-Token": token, **({"X-OTP-Connector": name} if name else {})}
        return ws.get("/api/mcp/whoami", headers=h)
    assert call("opentakeoff-mcp/0.10.0").status_code == 200
    r = call("kamai-mcp/1.2")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "connector_not_approved"
    assert call("").status_code == 403                                     # a connector that doesn't name itself
    monkeypatch.setattr(kentucky_link, "extensions", lambda force=False: {"connected": True, "extensions": ["connector:kamai-mcp"]})
    assert call("kamai-mcp/1.2").status_code == 200                       # added from the Marketplace
    assert connectors.name_of("Kamai-MCP/1.2") == "kamai-mcp"


def test_marketplace_closed_only_the_official_connector(ws, monkeypatch):
    # Owner + owner 2026-11-21: third-party connectors wait for the Marketplace, and the refusal never points at it.
    import kentucky_link
    monkeypatch.setenv("OTP_MARKETPLACE_OPEN", "0")
    monkeypatch.setattr(kentucky_link, "extensions", lambda force=False: {"connected": True, "extensions": ["connector:kamai-mcp"]})
    token = ws.post("/api/mcp/connect").json()["token"]
    ws.cookies.clear()
    h = lambda n: {"X-Spline-Agent-Token": token, "X-OTP-Connector": n}
    assert ws.get("/api/mcp/whoami", headers=h("opentakeoff-mcp/0.10.0")).status_code == 200
    r = ws.get("/api/mcp/whoami", headers=h("kamai-mcp/1.2"))
    assert r.status_code == 403 and "Marketplace" not in r.json()["detail"]["message"]


@pytest.mark.ka_signed_out_mcp
def test_mcp_needs_a_kentucky_ai_sign_in(ws, monkeypatch):
    # "No valid account token, no access" (owner 2026-11-21), checked on this computer only
    import ka_account
    import kentucky_link
    token = ws.post("/api/mcp/connect").json()["token"]
    ws.cookies.clear()
    h = {"X-Spline-Agent-Token": token, "X-OTP-Connector": "opentakeoff-mcp/1.0.0"}
    monkeypatch.setenv("OTP_REQUIRE_SIGN_IN", "1")   # the default: sign-in on (the suite runs with it off)
    monkeypatch.setattr(ka_account, "signed_in", lambda: False)
    r = ws.get("/api/mcp/whoami", headers=h)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "kentucky_ai_sign_in"
    assert "Sign in to Kentucky AI (free)" in r.json()["detail"]["message"]
    asked = []
    for name in ("extensions", "credential", "fetch_extensions"):
        monkeypatch.setattr(kentucky_link, name, lambda *a, **k: asked.append(1) or (_ for _ in ()).throw(AssertionError("no network per call")))
    monkeypatch.setattr(ka_account, "access_token", lambda *a, **k: asked.append(1) or "")
    monkeypatch.setattr(ka_account, "signed_in", lambda: True)
    for _ in range(3):
        assert ws.get("/api/mcp/whoami", headers=h).status_code == 200
    assert asked == [], "the per-call check reads the stored sign-in only: no token refresh, no platform call"


def test_workspace_consent_survives_port_reuse_without_granting_another_workspace(ws, tmp_path, monkeypatch):
    monkeypatch.setenv("OTP_LOCAL", "1")
    first, second = tmp_path / "first", tmp_path / "second"
    url = mcp_api.app_url()
    monkeypatch.setattr(config, "WORKSPACE_DIR", first)
    token = agent_tokens.mint("Pat Manager")
    mcp_api.publish_discovery(url, token)
    assert mcp_api._discovered_token(url) == token

    monkeypatch.setattr(config, "WORKSPACE_DIR", second)
    mcp_api.publish_on_startup()
    assert not mcp_api._discovered_token(url)
    assert agent_tokens.holders() == []
    second_token = agent_tokens.mint("Pat Manager")
    mcp_api.publish_discovery(url, second_token)

    monkeypatch.setattr(config, "WORKSPACE_DIR", first)
    moved = "http://127.0.0.1:9123"
    mcp_api.publish_discovery(moved)
    assert mcp_api._discovered_token(moved) == token
    monkeypatch.setattr(config, "WORKSPACE_DIR", second)
    assert mcp_api._discovered_token(url) == second_token


def test_publish_discovery_keeps_existing_grant_when_registry_is_unreadable(ws, monkeypatch):
    from pathlib import Path
    monkeypatch.setenv("OTP_LOCAL", "1")
    url = mcp_api.app_url()
    token = agent_tokens.mint("Pat Manager")
    mcp_api.publish_discovery(url, token)
    assert mcp_api._discovered_token(url) == token

    real_read_text = Path.read_text
    reg_path = agent_tokens._path()

    def failing_read_text(self, *args, **kwargs):
        if self == reg_path:
            raise PermissionError("sharing violation")
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", failing_read_text)
    moved = "http://127.0.0.1:9199"
    data = mcp_api.publish_discovery(moved)
    workspace_id = mcp_api._workspace_id()
    assert data["grants"].get(workspace_id) == token

    monkeypatch.setattr(Path, "read_text", real_read_text)
    assert mcp_api._discovered_token(moved) == token

    assert agent_tokens.revoke("Pat Manager")
    after_revoke = mcp_api.publish_discovery(moved)
    assert workspace_id not in after_revoke["grants"]


def test_connect_rolls_back_mint_when_discovery_write_fails(ws, monkeypatch):
    monkeypatch.setenv("OTP_LOCAL", "1")
    first = ws.post("/api/mcp/connect")
    assert first.status_code == 200
    old_token = first.json()["token"]
    assert agent_tokens.lookup(old_token) == "Pat Manager"

    def fail_publish(*_a, **_k):
        raise PermissionError("lock failed")

    monkeypatch.setattr(mcp_api, "publish_discovery", fail_publish)
    second = ws.post("/api/mcp/connect")
    assert second.status_code == 503
    assert agent_tokens.lookup(old_token) == "Pat Manager"


def _unreadable_registry(monkeypatch, reg_path):
    from pathlib import Path
    real_read_text = Path.read_text

    def failing_read_text(self, *args, **kwargs):
        if self == reg_path:
            raise PermissionError("sharing violation")
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", failing_read_text)


def test_mint_refuses_to_overwrite_an_unreadable_registry(ws, monkeypatch):
    # A transient read failure must abort the mint: treating the registry as empty
    # would _save a registry holding only the new row, revoking every other holder.
    token = agent_tokens.mint("Pat Manager")
    with monkeypatch.context() as m:
        _unreadable_registry(m, agent_tokens._path())
        with pytest.raises(agent_tokens.RegistryUnreadableError):
            agent_tokens.mint("Pat Manager")
    assert agent_tokens.lookup(token) == "Pat Manager"


def test_connect_returns_503_and_keeps_tokens_when_registry_is_unreadable(ws, monkeypatch):
    monkeypatch.setenv("OTP_LOCAL", "1")
    first = ws.post("/api/mcp/connect")
    assert first.status_code == 200
    old_token = first.json()["token"]

    with monkeypatch.context() as m:
        _unreadable_registry(m, agent_tokens._path())
        second = ws.post("/api/mcp/connect")
    assert second.status_code == 503
    assert "agent token registry" in second.json()["detail"]
    assert agent_tokens.lookup(old_token) == "Pat Manager"


def test_startup_survives_mcp_transport_failure(ws, monkeypatch, caplog):
    import asyncio
    import logging
    import mcp_transport

    monkeypatch.setenv("OTP_LOCAL", "1")
    called_publish = []
    monkeypatch.setattr(mcp_api, "publish_on_startup", lambda: called_publish.append(True))

    async def fail_start(_app):
        raise OSError("cannot bind TLS listener")

    monkeypatch.setattr(mcp_transport, "start", fail_start)
    with caplog.at_level(logging.WARNING):
        asyncio.run(main._publish_mcp_discovery())
    assert called_publish == []
    assert any("Unable to start local MCP connector" in r.message for r in caplog.records)


def test_a_long_agent_note_keeps_a_short_label_and_the_whole_text_in_detail():
    import main
    long = ("100B / 111A open into (E) TRAINING at new/existing line: confirm new HM frame in existing wall, not "
            "existing door to remain. A611 frame TYPE column blank for all 100-series doors; carry HM frame F1.")
    label = main._note_label(long)
    assert len(label) <= main.NOTE_LABEL_MAX + 2 and label.endswith("…") and label.startswith("100B / 111A")
    assert main._note_label("short") == "short"


def test_a_condition_moves_to_another_trade_with_its_shapes_and_flooring_types_are_born_right(ws, monkeypatch):
    """FLOOR demo 2026-11-21: WB-1 base and TR-1 transition were created as AREA conditions in General, and there was no
    way over MCP to move a condition to its trade."""
    import config
    import main
    from conftest import put_ann
    token = ws.post("/api/mcp/connect").json()["token"]
    pid = ws.pid if hasattr(ws, "pid") else None
    if pid is None:
        import store
        pid = store.create_project("Trades", "", "", "")["id"]
    assert put_ann(ws, {"sheets": [], "conditions": [{"id": "c1", "finish_tag": "WB-1", "trade": "general", "work_package_id": "general",
                                                      "measure_kind": "area"}],
                        "shapes": [{"id": "s1", "sheet_id": "a.pdf", "condition_id": "c1", "measure_role": "linear",
                                    "verts_norm": [[0.1, 0.1], [0.2, 0.1]]}]}, pid).status_code == 200
    ws.cookies.clear()
    h = {"X-Spline-Agent-Token": token, "X-OTP-Connector": "opentakeoff-mcp/1.0.0"}
    r = ws.post(f"/api/projects/{pid}/canvas/agent-condition-trade", headers=h, json={"condition_id": "WB-1", "trade": "flooring"})
    assert r.status_code == 200, r.text
    assert r.json()["trade"] == "flooring" and r.json()["shapes_kept"] == 1
    doc = main._read_annotations(pid)
    c = next(c for c in doc["conditions"] if c["id"] == "c1")
    assert c["trade"] == "flooring" and c["work_package_id"] != "general"
    assert [s["condition_id"] for s in doc["shapes"]] == ["c1"]
    body = main.AddConditionBody(tag="TR-1", flooring_type="transition")
    main._condition_kind_from_type(body)
    assert body.measure_kind == "linear" and body.trade == "flooring"
    body = main.AddConditionBody(tag="LVT-1", flooring_type="lvt")
    main._condition_kind_from_type(body)
    assert body.measure_kind == "area" and body.trade == "flooring"


def test_a_writing_agent_call_shows_as_activity_on_the_project(ws, monkeypatch):
    """Demo 2026-11-21: the canvas shows "Your AI agent is working: placing shapes on A101" while agent writes land."""
    import mcp_api
    import store
    mcp_api._ACTIVITY.clear()
    pid = store.create_project("Activity", "", "", "")["id"]
    token = ws.post("/api/mcp/connect").json()["token"]
    assert ws.get(f"/api/projects/{pid}/agent-activity").json() == {"active": False}
    h = {"X-Spline-Agent-Token": token, "X-OTP-Connector": "opentakeoff-mcp/1.0.0"}
    c = ws
    cookies = dict(c.cookies)
    c.cookies.clear()
    c.post("/api/mcp/tools/propose_takeoff", headers=h, json={"project_id": pid, "arguments": {"shapes": [
        {"sheet_id": "A101.pdf", "condition_id": "x", "verts_norm": [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]]}]}})
    for k, v in cookies.items():
        c.cookies.set(k, v)
    a = c.get(f"/api/projects/{pid}/agent-activity").json()
    assert a["active"] and a["doing"] == "placing shapes" and a["sheet_id"] == "A101.pdf" and a["connector"] == "Your AI agent"
    mcp_api._ACTIVITY[pid]["at"] -= 60                       # 60 s later: no longer working
    assert c.get(f"/api/projects/{pid}/agent-activity").json() == {"active": False}


def test_rename_project_renames_through_the_apps_own_rename_route(ws, monkeypatch):
    """Founder test 2026-11-25: "there is no rename tool available through the OpenTakeoff API". rename_project is the
    board's Rename (PATCH /api/projects/{id}): only the name changes, the person's edit permission applies."""
    import agent_runtime.transport as transport

    def factory(**_):
        c = TestClient(main.app)
        c.cookies.clear()
        return c

    monkeypatch.setattr(transport, "client_factory", lambda: factory)
    spec = agent_tools.BY_NAME["rename_project"]
    assert (spec["method"], spec["path"], spec["body"], spec["kind"]) == ("PATCH", "/api/projects/{project_id}", ("name",), "write")
    assert spec["input_schema"]["required"] == ["name"]
    from agent_runtime import agent_routes
    # the rename's method only: DELETE /api/projects/{id} (delete the project) stays closed to the agent
    assert agent_routes.allowed("/api/projects/p1", "PATCH") and not agent_routes.allowed("/api/projects/p1", "DELETE")
    row = next(t for t in mcp_api.catalog() if t["name"] == "rename_project")
    assert row["stage"] == "setup" and row["scoped"] and not row["require"]
    token = agent_tokens.mint("Pat Manager")
    r = ws.post("/api/mcp/tools/rename_project", json={"project_id": "p1", "arguments": {"name": "  Fictional Clinic - Phase 2 "}},
                headers=_agent(ws, token)).json()
    assert r["is_error"] is False, r
    assert r["json"] == {"id": "p1", "name": "Fictional Clinic - Phase 2"}
    rec = store.get_project("p1")
    assert rec["name"] == "Fictional Clinic - Phase 2" and rec["owner"] == "Pat Manager"
    bad = ws.post("/api/mcp/tools/rename_project", json={"project_id": "p1", "arguments": {"name": ""}}, headers=_agent(ws, token)).json()
    assert bad["is_error"] is True and store.get_project("p1")["name"] == "Fictional Clinic - Phase 2"


def test_local_connect_requires_a_running_listener(ws, monkeypatch):
    import mcp_transport
    monkeypatch.setenv("OTP_LOCAL", "1")
    token = ws.post("/api/mcp/connect").json()["token"]
    monkeypatch.setattr(mcp_transport, "endpoint", None)
    assert not ws.get("/api/mcp/connect").json()["connected"]
    assert ws.post("/api/mcp/connect").status_code == 503
    assert agent_tokens.lookup(token) == "Pat Manager"


def test_connect_publishes_the_new_grant_when_registry_read_fails_after_mint(ws, monkeypatch):
    monkeypatch.setenv("OTP_LOCAL", "1")
    previous = ws.post("/api/mcp/connect").json()["token"]
    save = agent_tokens._save
    with monkeypatch.context() as m:
        def save_then_lock(rows):
            save(rows)
            _unreadable_registry(m, agent_tokens._path())
        m.setattr(agent_tokens, "_save", save_then_lock)
        token = ws.post("/api/mcp/connect").json()["token"]
        assert ws.delete("/api/mcp/connect").status_code == 503
    assert mcp_api._discovered_token(mcp_api.app_url()) == token
    assert agent_tokens.lookup(previous) is None


@pytest.mark.parametrize("action", ["mint", "revoke"])
def test_registry_writer_waits_for_publication_and_rollback(ws, action):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    name = "Pat Manager"
    previous = agent_tokens.mint(name)
    publishing, release, started = Event(), Event(), Event()

    def fail(_token):
        publishing.set()
        assert release.wait(10)
        raise PermissionError("sharing violation")

    def write():
        started.set()
        return getattr(agent_tokens, action)(name)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(agent_tokens.mint, name, publish=fail)
        try:
            assert publishing.wait(5)
            second = pool.submit(write)
            assert started.wait(5)
            assert not second.done()
        finally:
            release.set()
        with pytest.raises(PermissionError):
            first.result(timeout=5)
        result = second.result(timeout=5)
    assert agent_tokens.lookup(previous) is None
    if action == "mint":
        assert agent_tokens.lookup(result) == name
    else:
        assert result and not agent_tokens.holders()


def test_write_outcomes_never_include_tool_arguments(ws, monkeypatch):
    import app_events
    import mcp_api
    seen = []
    monkeypatch.setattr(app_events, "activity", lambda event, props: seen.append((event, props)))
    headers = _agent(ws, agent_tokens.mint("Sam Estimator"))
    args = {"project_id": "private-project", "arguments": {"sheet_id": "private.pdf", "shapes": [[1, 2]]}}
    def invoke(name, response):
        monkeypatch.setattr(mcp_api, "_run_registered", lambda *a: response)
        r = ws.post("/api/mcp/tools/" + name, headers=headers, json=args)
        assert r.json() == response
    invoke("read_sheet_text", {"is_error": False})
    assert not seen
    for outcome, response in (("returned", {"is_error": False, "json": {"name": "hidden"}}),
                              ("error", {"is_error": True, "error": "private"}),
                              ("blocked", {"is_error": True, "guard": "wrong_sheet"}),
                              ("no_new_shapes", {"is_error": False, "json": {"proposed": 0}}),
                              ("conflict", {"is_error": True, "conflict": {}}),
                              ("awaiting_approval", {"is_error": False, "state": "awaiting_approval"})):
        invoke("propose_takeoff", response)
        assert seen.pop() == ("mcp_write_result", {"action": "propose_takeoff", "kind": "pencil", "outcome": outcome})
    for action in ("propose_candidates", "revise_proposal"):
        invoke(action, {"is_error": False})
        assert seen.pop() == ("mcp_write_result", {"action": action, "kind": "pencil", "outcome": "returned"})
    monkeypatch.setattr(app_events, "activity", lambda *a: 1 / 0)
    invoke("propose_takeoff", {"is_error": False})


def test_mcp_slope_survives_real_write_and_replay(ws, monkeypatch):
    """Exercise both HTTP routes in-process with a fresh roster and fictional sheet."""
    from agent_runtime import transport
    from test_agent_shapes import _seed_annotations, _read_doc
    import app_events
    seen = []
    monkeypatch.setattr(app_events, "activity", lambda event, props: seen.append(app_events.clean_activity(event, props)))

    def local_client(**kwargs):
        client = TestClient(main.app)
        client.cookies.clear()
        return client
    monkeypatch.setattr(transport, "client_factory", lambda: local_client)
    _seed_annotations(store.PROJECTS_DIR)
    headers = _agent(ws, agent_tokens.mint("Pat Manager"))
    ring = [[.15, .25], [.55, .27], [.55, .65], [.15, .65]]
    payload = {"project_id": "p1", "arguments": {"operation_id": "slope_regression", "shapes": [{
        "sheet_id": "plan.pdf#16", "measure_role": "floor_area", "condition_id": "c1", "verts_norm": ring}]}}
    for outcome in ("proposed", "replayed"):
        reply = ws.post("/api/mcp/tools/propose_takeoff", headers=headers, json=payload)
        assert reply.status_code == 200 and not reply.json()["is_error"], reply.text
        doc = _read_doc(store.PROJECTS_DIR)
        assert len(doc["shapes"]) == 1
        shape = doc["shapes"][0]
        assert shape["verts_norm"] == shape["origin"]["proposed_verts_norm"] == ring
        assert shape["origin"]["reviewed"] is False
        assert doc["_agent_receipts"]["slope_regression"]["result"]["shape_ids"] == [shape["id"]]
        assert seen[-1] == {"action": "propose_takeoff", "kind": "pencil", "outcome": outcome}
