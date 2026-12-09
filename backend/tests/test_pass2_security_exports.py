"""Pass 2 security: hostile text (formula starters, markup) in every free-text field must come out of every export as
inert text. Fictional data only."""
import csv
import re
import io
import json
import re

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

import main
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateLine, Measure, ScopeItem, WorksheetModel

FORMULA = '=HYPERLINK("http://evil.invalid/x","click")'
STARTERS = ("=", "+", "-", "@")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("SPLINE_PRICING_FILE", "/nonexistent")
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1/project.json").write_text(json.dumps({
        "id": "p1", "name": FORMULA, "gc": "+cmd|' /C calc'!A0", "architect": "@SUM(1+1)", "building_owner": "-2+3",
        "address": FORMULA, "estimator": FORMULA, "gc_attn": FORMULA, "gc_email": "=cmd@evil.invalid", "status": "in_review"}))
    model = WorksheetModel(
        project_id="p1", labor_margin_pct=20, material_margin_pct=20, tax_rate_pct=0, freight_rate_pct=0,
        scope_items=[ScopeItem(id="s", finish_tag=FORMULA, measure=Measure(area_sf=10))],
        estimate_lines=[EstimateLine(id="m", item=FORMULA, role="finish", scope_item_ref="s", finish_tag=FORMULA,
                                     cost_code="@x", unit="sf", qty=10)])
    pipeline.save_model("p1", model)
    return TestClient(main.app)


def _bad_text(value) -> bool:
    return isinstance(value, str) and value.lstrip(" \t\r\n﻿").startswith(STARTERS) \
        and not re.fullmatch(r"[-+]?\$?[\d,]*\.?\d+%?", value.strip())


def _scan_xlsx(content: bytes) -> list[str]:
    book = load_workbook(io.BytesIO(content))
    found = []
    for ws in book:
        for row in ws.iter_rows():
            for c in row:
                # A stored string (t="s") is text whatever it starts with; only a formula cell (t="f") runs.
                if c.data_type == "f" and "evil" in str(c.value):
                    found.append(f"{ws.title}!{c.coordinate} formula {c.value!r}")
    return found


def _scan_csv(text: str) -> list[str]:
    return [f"csv cell {v!r}" for row in csv.reader(io.StringIO(text)) for v in row if _bad_text(v) and not v.startswith("'")]


URLS = [
    "/api/projects/p1/exports/takeoff.csv?prices=bid", "/api/projects/p1/exports/takeoff.csv?prices=bid&view=estimate",
    "/api/projects/p1/exports/takeoff.xlsx?prices=bid", "/api/projects/p1/exports/takeoff.xlsx?prices=bid&view=estimate",
    "/api/projects/p1/exports/accounting?profile=generic&format=csv", "/api/projects/p1/exports/accounting?profile=quickbooks&format=xlsx",
    "/api/projects/p1/exports/accounting?profile=sage&format=csv", "/api/projects/p1/exports/accounting?profile=procore&format=xlsx",
    "/api/projects/p1/exports/rooms.csv", "/api/projects/p1/exports/rooms.xlsx",
    "/api/projects/p1/condition-report", "/api/projects/p1/bidsheet",
]


@pytest.mark.parametrize("url", URLS)
def test_hostile_text_is_inert_in_every_export(client, url):
    r = client.get(url)
    assert r.status_code == 200, (url, r.status_code, r.text[:200])
    ctype = r.headers["content-type"]
    found = _scan_xlsx(r.content) if "spreadsheetml" in ctype else _scan_csv(r.text)
    assert not found, (url, found[:5])


@pytest.mark.parametrize("url", ["/api/projects/p1/exports/bid-summary?format=html", "/api/projects/p1/proposal?format=html"])
def test_markup_in_names_is_escaped_in_html_documents(client, url):
    p = json.loads((store.PROJECTS_DIR / "p1/project.json").read_text())
    p["name"] = '<script>alert(1)</script><img src=x onerror=alert(2)>'
    p["gc"] = '"><svg onload=alert(3)>'
    (store.PROJECTS_DIR / "p1/project.json").write_text(json.dumps(p))
    r = client.get(url)
    assert r.status_code == 200, r.text[:200]
    for needle in ("<script>alert(1)", "<img src=x", "<svg onload"):
        assert needle not in r.text, needle


@pytest.mark.anonymous
def test_a_non_ascii_agent_token_is_refused_not_a_server_error(monkeypatch):
    import config
    monkeypatch.setattr(config, "AGENT_TOKEN", "agent-secret-for-tests-0123456789")
    c = TestClient(main.app, raise_server_exceptions=False)
    r = c.get("/api/me", headers={b"X-Spline-Agent-Token": b"caf\xe9-token"})
    assert r.status_code == 401, (r.status_code, r.text[:100])
    ok = c.get("/api/me", headers={"X-Spline-Agent-Token": "agent-secret-for-tests-0123456789", "X-OTP-Connector": "opentakeoff-mcp/1.0.0"})
    assert ok.status_code == 200 and ok.json()["role"] == "agent"


def test_the_access_log_never_carries_the_local_token_or_an_oauth_code():
    import logging
    import local_mode
    record = logging.LogRecord("uvicorn.access", logging.INFO, "x", 1, '%s - "%s %s HTTP/%s" %d',
                               ("127.0.0.1:5", "GET", "/api/local/session?token=tok_SECRET_123&next=%2F", "1.1", 303), None)
    assert local_mode.RedactAccessLog().filter(record)
    line = record.getMessage()
    assert "tok_SECRET_123" not in line and "token=<redacted>&next=%2F" in line
    handoff = logging.LogRecord("uvicorn.access", logging.INFO, "x", 1, '%s "%s %s"',
                                ("c", "GET", "/api/local/session?code=one_use_SECRET_123&next=%2F"), None)
    local_mode.RedactAccessLog().filter(handoff)
    assert "one_use_SECRET_123" not in handoff.getMessage() and "code=<redacted>" in handoff.getMessage()
    cb = logging.LogRecord("uvicorn.access", logging.INFO, "x", 1, '%s "%s %s"', ("c", "GET", "/auth/callback?code=ABC&state=XYZ"), None)
    local_mode.RedactAccessLog().filter(cb)
    assert "ABC" not in cb.getMessage() and "XYZ" not in cb.getMessage()


@pytest.mark.parametrize("hostile", ["../x.pdf", "a/../../x.pdf", "C:/Windows/x.pdf", "C:x.pdf", "plans/C:/x", "a.pdf:stream", "a\\..\\x", "a\x00b"])
def test_a_folder_import_path_cannot_leave_the_stage_folder(hostile):
    assert main._safe_rel(hostile) is None, hostile


def test_a_plain_folder_import_path_is_kept():
    assert main._safe_rel("Job 12/plans\\A-101.pdf") == ["Job 12", "plans", "A-101.pdf"]


@pytest.mark.parametrize("sent,stored", [("C:evil.pdf", "C_evil.pdf"), ("..\\..\\C:\\x.pdf", "x.pdf"), ("a.pdf:stream", "a.pdf_stream"),
                                         ("A-101 Floor Plan.pdf", "A-101 Floor Plan.pdf")])
def test_an_upload_name_never_names_a_drive_or_a_stream(sent, stored):
    assert main._plain_upload_name(sent) == stored


PERSON_ONLY = [("PUT", "/api/agent/settings", {"auto_approve_usd_per_call": 25}), ("POST", "/api/demo/reset", {}),
               ("PUT", "/api/stamp-library", {}), ("POST", "/api/materials-library", {}), ("DELETE", "/api/materials-library/x", None),
               ("POST", "/api/condition-plays", {}), ("DELETE", "/api/condition-plays/x", None)]


@pytest.mark.anonymous
@pytest.mark.parametrize("method,path,body", PERSON_ONLY)
def test_the_agent_token_cannot_change_company_settings_or_libraries(monkeypatch, method, path, body):
    import config
    monkeypatch.setattr(config, "AGENT_TOKEN", "agent-secret-for-tests-0123456789")
    c = TestClient(main.app, raise_server_exceptions=False, headers={"X-Spline-Agent-Token": "agent-secret-for-tests-0123456789", "X-OTP-Connector": "opentakeoff-mcp/1.0.0"})
    r = c.request(method, path, json=body)
    assert r.status_code == 403 and "person" in r.text, (method, path, r.status_code, r.text[:120])


@pytest.mark.anonymous
def test_the_agent_token_cannot_archive_a_project_but_a_person_can(monkeypatch, tmp_path, persisted_test_seats):
    import config
    import users
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1/project.json").write_text(json.dumps({"id": "p1", "name": "x", "owner": "Pat Manager"}))
    monkeypatch.setattr(config, "AGENT_TOKEN", "agent-secret-for-tests-0123456789")
    agent = TestClient(main.app, raise_server_exceptions=False, headers={"X-Spline-Agent-Token": "agent-secret-for-tests-0123456789", "X-OTP-Connector": "opentakeoff-mcp/1.0.0"})
    assert agent.post("/api/projects/p1/archive", json={"archived": True}).status_code == 403
    person = TestClient(main.app, raise_server_exceptions=False)
    person.cookies.set("spline_session", users.make_token("Pat Manager"))
    assert person.post("/api/projects/p1/archive", json={"archived": True}).status_code == 200


@pytest.mark.parametrize("path", ["/%00", "/index.html%00.png", "/assets/%00", "/" + "a" * 5000])
def test_odd_static_paths_never_crash_the_server(path, monkeypatch, tmp_path):
    monkeypatch.setattr(main, "STATIC_DIR", tmp_path)
    (tmp_path / "index.html").write_text("<!doctype html><title>x</title>")
    c = TestClient(main.app, raise_server_exceptions=False)
    r = c.get(path)
    assert r.status_code in (200, 404), (path, r.status_code, r.text[:100])


@pytest.mark.parametrize("url", ["/api/projects/p1/condition-report", "/api/projects/p1/bidsheet"])
def test_a_workbook_export_leaves_no_copy_in_the_temp_folder(client, url, tmp_path, monkeypatch):
    import tempfile
    mine = tmp_path / "tmpdir"
    mine.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(mine))
    assert client.get(url).status_code == 200
    assert list(mine.iterdir()) == []


def _zip_of(members: dict[str, bytes]) -> bytes:
    import zipfile as zf
    buf = io.BytesIO()
    with zf.ZipFile(buf, "w", zf.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buf.getvalue()


def test_a_zip_member_streams_to_a_file_and_is_never_inflated_whole(monkeypatch, tmp_path):
    import zipfile as zf
    pdf = b"%PDF-1.4\n" + b"0" * 5000
    reads = []
    real = zf.ZipFile.read
    monkeypatch.setattr(zf.ZipFile, "read", lambda self, *a, **k: reads.append(a) or real(self, *a, **k))
    got = []
    for name, data in main._upload_members("set.zip", _zip_of({"A-101.pdf": pdf, "B.png": b"\x89PNG" + b"1" * 100}), tmp_path):
        got.append((name, data.read_bytes() if hasattr(data, "read_bytes") else data, hasattr(data, "read_bytes")))
    assert reads == [], "a member was inflated with ZipFile.read (whole, in memory)"
    assert got[0] == ("A-101.pdf", pdf, True)          # a PDF arrives as a file path
    assert got[1][0] == "B.png" and got[1][2] is False  # a small image is read


def test_a_zip_member_over_its_cap_is_refused_with_a_clear_message(monkeypatch, tmp_path):
    from fastapi import HTTPException
    monkeypatch.setattr(main.security, "upload_limit", lambda: 4096)
    zipped = _zip_of({"big.pdf": b"%PDF-1.4\n" + b"0" * 50_000})   # compresses to a few hundred bytes: a bomb in miniature
    with pytest.raises(HTTPException) as e:
        list(main._upload_members("bomb.zip", zipped, tmp_path))
    assert e.value.status_code == 413 and "big.pdf" in e.value.detail and "once unzipped" in e.value.detail


def test_a_non_pdf_zip_member_over_the_read_cap_is_refused(monkeypatch, tmp_path):
    from fastapi import HTTPException
    monkeypatch.setattr(main, "_ZIP_MEMBER_READ_CAP", 2048)
    with pytest.raises(HTTPException) as e:
        list(main._upload_members("s.zip", _zip_of({"huge.png": b"\x89PNG" + b"0" * 30_000}), tmp_path))
    assert e.value.status_code == 413


def test_a_zip_past_the_total_cap_is_refused(monkeypatch, tmp_path):
    import project_archive
    from fastapi import HTTPException
    monkeypatch.setattr(project_archive, "MAX_TOTAL_BYTES", 11_000)
    zipped = _zip_of({"a.pdf": b"%PDF-1.4\n" + b"0" * 5991, "b.pdf": b"%PDF-1.4\n" + b"0" * 5991})
    with pytest.raises(HTTPException) as e:
        list(main._upload_members("s.zip", zipped, tmp_path))
    assert e.value.status_code == 413


# ── the agent allow-list (agent_runtime/agent_routes.py) ────────────────────────────────────────────────────────────

def test_every_route_a_tool_names_is_on_the_agent_allow_list():
    """A new tool whose route is not listed would be blocked for the agent: this fails first, with the route to add."""
    from agent_runtime import agent_routes
    missing = sorted(agent_routes.derive() - set(agent_routes.ALLOWED))
    assert not missing, f"tool routes missing from ALLOWED (run `python -m agent_runtime.agent_routes` in backend/): {missing}"


def test_nothing_is_on_the_agent_allow_list_without_a_tool_behind_it():
    """A route left in ALLOWED after its tool went away would stay open to the agent for nothing."""
    from agent_runtime import agent_routes
    stale = sorted(set(agent_routes.ALLOWED) - agent_routes.derive())
    assert not stale, f"ALLOWED routes no tool names any more: {stale}"


def test_every_registered_tool_path_is_allowed():
    import agent_tools
    from agent_runtime import agent_routes
    for tool in agent_tools.TOOLS:
        path = tool.get("path")
        if isinstance(path, str) and path.startswith("/api/"):
            concrete = re.sub(r"\{[^}]*\}", "x", path)
            assert agent_routes.allowed(concrete, tool.get("method", "GET")), (tool["name"], path)


@pytest.mark.anonymous
@pytest.mark.parametrize("method,path", [("GET", "/api/contacts/companies"), ("GET", "/api/projects/p1/exports/accounting"),
                                         ("GET", "/api/workspace/export"), ("POST", "/api/mcp/connect"), ("GET", "/api/account"),
                                         ("DELETE", "/api/projects/p1"), ("POST", "/api/inbox/sync")])
def test_a_route_no_tool_uses_is_refused_to_the_agent(monkeypatch, method, path):
    import config
    monkeypatch.setattr(config, "AGENT_TOKEN", "agent-secret-for-tests-0123456789")
    c = TestClient(main.app, raise_server_exceptions=False, headers={"X-Spline-Agent-Token": "agent-secret-for-tests-0123456789", "X-OTP-Connector": "opentakeoff-mcp/1.0.0"})
    r = c.request(method, path)
    assert r.status_code == 403, (method, path, r.status_code)


@pytest.mark.anonymous
def test_the_agent_still_reaches_the_routes_its_tools_use(monkeypatch):
    import config
    monkeypatch.setattr(config, "AGENT_TOKEN", "agent-secret-for-tests-0123456789")
    c = TestClient(main.app, raise_server_exceptions=False, headers={"X-Spline-Agent-Token": "agent-secret-for-tests-0123456789", "X-OTP-Connector": "opentakeoff-mcp/1.0.0"})
    for method, path in [("GET", "/api/mcp/whoami"), ("GET", "/api/projects"), ("GET", "/api/mcp/tools")]:
        assert c.request(method, path).status_code not in (401, 403), (method, path)
    # a person with a cookie is not the agent: no allow-list for them
    person = TestClient(main.app, raise_server_exceptions=False)
    assert person.get("/api/contacts/companies").status_code != 403


def test_a_local_server_started_without_a_token_makes_one_and_needs_it(tmp_path):
    """Jupyter-style: no OTP_LOCAL_TOKEN -> a random one, with a one-use printed handoff; no cookie -> 401; the address
    sets an HttpOnly SameSite=Strict cookie that then works; a cross-site write with that cookie is still refused."""
    import os
    import secrets
    import socket
    import subprocess
    import sys
    import time
    import urllib.error
    import urllib.parse
    import urllib.request
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "OTP_COLLAB_STORE", "OTP_ENV",
                                                          "OTP_LOCAL_TOKEN", "OTP_LOCAL_HANDOFF_KEY", "OTP_DESKTOP")}
    env.update(OTP_LOCAL="1", SPLINE_WORKSPACE=str(tmp_path / "ws"), OTP_CACHE_DIR=str(tmp_path / "cache"),
               SPLINE_SESSION_SECRET=secrets.token_hex(24), OTP_SECRET_KEY=secrets.token_hex(12), PYTHONUNBUFFERED="1")
    log = tmp_path / "out.log"
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = subprocess.Popen([sys.executable, str(root / "backend/local_server.py"), "--port", str(port), "--log-level", "warning"],
                              cwd=root / "backend", env=env, stdout=open(log, "wb"), stderr=subprocess.STDOUT)

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    opener = urllib.request.build_opener(NoRedirect)

    def call(path, headers=None, method="GET", data=None):
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=headers or {}, method=method, data=data)
        try:
            with opener.open(request, timeout=30) as r:
                return r.status, dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers)
        except (urllib.error.URLError, OSError):   # not listening yet
            return 0, {}
    try:
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline and call("/api/health")[0] != 200:
            time.sleep(0.3)
        text = log.read_text(errors="replace")
        url = next(line.strip() for line in text.splitlines() if "/api/local/session?code=" in line)
        code = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["code"][0]
        assert len(code.split(".")) == 4
        assert call("/api/me")[0] == 401                                              # nothing without the token
        status, headers = call(url.replace(f"http://127.0.0.1:{port}", ""))
        assert status == 303
        assert call(url.replace(f"http://127.0.0.1:{port}", ""))[0] == 403            # one use only
        cookie = headers["set-cookie"]
        assert "otp_local=" in cookie and "HttpOnly" in cookie and "SameSite=strict" in cookie
        assert code not in cookie
        jar = cookie.split(";", 1)[0]
        assert call("/api/me", {"Cookie": jar})[0] == 200                            # the cookie works
        assert call("/api/projects", {"Cookie": jar, "Origin": "http://evil.example", "Content-Type": "application/json"},
                    "POST", b'{"name":"x"}')[0] == 403                                # and a foreign page still cannot write
    finally:
        server.terminate()
        server.wait(30)
