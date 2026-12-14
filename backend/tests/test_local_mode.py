"""OTP_LOCAL=1: the single-user local server (local_mode.py). Hosted behaviour is unchanged when it is unset."""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

import local_mode

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def local(monkeypatch):
    monkeypatch.setenv("OTP_LOCAL", "1")
    monkeypatch.setenv("OTP_LOCAL_PORT", "8765")
    monkeypatch.delenv("OTP_LOCAL_TOKEN", raising=False)
    monkeypatch.delenv("OTP_LOCAL_HANDOFF_KEY", raising=False)
    monkeypatch.delenv("OTP_LOCAL_USER_NAME", raising=False)


def _app():
    app = FastAPI()

    @app.get("/who")
    def who(request: Request):
        return local_mode.implicit_user(request) or {}

    app.add_middleware(local_mode.LoopbackOnly)
    return app


def test_disabled_by_default(monkeypatch):
    monkeypatch.delenv("OTP_LOCAL", raising=False)
    assert not local_mode.enabled()
    client = TestClient(_app())
    assert client.get("/who", headers={"Host": "attacker.example"}).json() == {}


def test_loopback_and_host_guard(local):
    client = TestClient(_app())
    assert client.get("/who").json()["role"] == "precon_manager"
    for host in ("127.0.0.1:8765", "localhost:1", "[::1]:8765", "tauri.localhost"):
        assert client.get("/who", headers={"Host": host}).status_code == 200, host
    assert client.get("/who", headers={"Host": "attacker.example"}).status_code == 403
    assert client.get("/who", headers={"Host": "127.0.0.1.attacker.example:80"}).status_code == 403
    remote = TestClient(_app(), client=("203.0.113.9", 5000))
    assert remote.get("/who").status_code == 403


def test_extra_allowed_hosts(local, monkeypatch):
    monkeypatch.setenv("OTP_LOCAL_ALLOWED_HOSTS", "otp.test")
    assert TestClient(_app()).get("/who", headers={"Host": "otp.test:9"}).status_code == 200


def test_local_token_gates_the_implicit_seat(local, monkeypatch):
    monkeypatch.setenv("OTP_LOCAL_TOKEN", "fictional-token-123")
    client = TestClient(_app())
    assert client.get("/who").json() == {}
    assert client.get("/who", headers={"X-OTP-Local-Token": "wrong"}).json() == {}
    assert client.get("/who", headers={"X-OTP-Local-Token": "fictional-token-123"}).json()["name"]
    client.cookies.set(local_mode.LOCAL_TOKEN_COOKIE, "fictional-token-123")
    assert client.get("/who").json() == {}  # the persisted seat token is not a browser cookie
    client.cookies.set(local_mode.LOCAL_TOKEN_COOKIE, local_mode.browser_token())
    assert client.get("/who").json()["name"] == local_mode.DEFAULT_USER_NAME
    monkeypatch.setenv("OTP_LOCAL_HANDOFF_KEY", "22" * 32)
    assert client.get("/who").json() == {}  # a restarted server's fresh key rejects the old browser cookie
    from starlette.requests import Request as StarletteRequest
    malformed = StarletteRequest({"type": "http", "method": "GET", "path": "/who", "client": ("127.0.0.1", 1),
                                  "headers": [(b"host", b"127.0.0.1:8765"), (b"cookie", b"otp_local=\xe9")]})
    assert not local_mode.token_ok(malformed)  # malformed cookies must not raise during comparison
    from types import SimpleNamespace
    assert not local_mode.token_ok(SimpleNamespace(headers={}, cookies={local_mode.LOCAL_TOKEN_COOKIE: "\ud800"}))


def test_check_environment(local, monkeypatch):
    monkeypatch.delenv("SPLINE_SESSION_SECRET", raising=False)
    monkeypatch.delenv("OTP_SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="SPLINE_SESSION_SECRET"):
        local_mode.check_environment()
    monkeypatch.setenv("SPLINE_SESSION_SECRET", "s" * 32)
    monkeypatch.setenv("OTP_SECRET_KEY", "k" * 16)
    local_mode.check_environment()
    monkeypatch.setenv("OTP_DESKTOP", "1")
    with pytest.raises(RuntimeError, match="OTP_LOCAL_HANDOFF_KEY"):
        local_mode.check_environment()
    monkeypatch.setenv("OTP_LOCAL_HANDOFF_KEY", "11" * 32)
    local_mode.check_environment()
    monkeypatch.setenv("OTP_COLLAB_STORE", "postgres")
    with pytest.raises(RuntimeError, match="OTP_COLLAB_STORE"):
        local_mode.check_environment()


def test_handoff_code_is_canonical_port_bound_short_lived_and_one_use(local, monkeypatch):
    monkeypatch.setenv("OTP_LOCAL_TOKEN", "fictional-seat")
    monkeypatch.setenv("OTP_LOCAL_HANDOFF_KEY", "11" * 32)
    assert local_mode._handoff_mac(4321, 1700000000, "22" * 16) == (
        "6991e3ba8e23619f2b8c93d7a596941656ab15bcb3099e402442e319cbcd6970")
    monkeypatch.setattr(local_mode.time, "time", lambda: 1700000000)
    code = f"1.1700000000.{'22' * 16}.{local_mode._handoff_mac(8765, 1700000000, '22' * 16)}"
    assert not local_mode.consume_handoff("1.01700000000" + code[len("1.1700000000"):])
    monkeypatch.setenv("OTP_LOCAL_PORT", "8766")
    assert not local_mode.consume_handoff(code)
    monkeypatch.setenv("OTP_LOCAL_PORT", "8765")
    assert local_mode.consume_handoff(code)
    assert not local_mode.consume_handoff(code)
    later = f"1.1700000001.{'33' * 16}.{local_mode._handoff_mac(8765, 1700000001, '33' * 16)}"
    monkeypatch.setattr(local_mode.time, "time", lambda: 1700000301)
    assert not local_mode.consume_handoff(later)


def test_the_local_seat(local, monkeypatch):
    import otp_users
    monkeypatch.setenv("OTP_LOCAL_USER_NAME", "Pat Fictional")
    assert otp_users.roster()["Pat Fictional"] == "precon_manager"
    monkeypatch.delenv("OTP_LOCAL")
    assert "Pat Fictional" not in otp_users.roster()


@pytest.mark.workspace_git
def test_version_freeze_git_is_optional(local, monkeypatch, tmp_path):
    import config
    from modules.estimator_guide import export
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    assert export._git_enabled() is False            # local: never commit into an enclosing repository
    assert export._git_commit("fictional") == ""
    monkeypatch.setattr("shutil.which", lambda name: None)
    monkeypatch.delenv("OTP_LOCAL")
    assert export._git_enabled() is False            # no git installed: the freeze still completes, commit ""


def test_local_server_smoke_without_optional_packages():
    """Boot backend/local_server.py with psycopg unimportable; /api/health answers."""
    result = subprocess.run([sys.executable, str(ROOT / "scripts/ci/local_smoke.py"), "--block-optional",
                             "--timeout", "240"], capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-2000:]


@pytest.mark.anonymous
def test_main_app_local_seat_and_session_bootstrap(local, monkeypatch):
    monkeypatch.delenv("OTP_LOCAL")
    import main                                                       # imported as the hosted app
    client = TestClient(main.app)
    assert client.get("/api/me").status_code == 401                  # hosted: sign-in required, as before
    assert client.get("/api/local/session").status_code == 404
    monkeypatch.setenv("OTP_LOCAL", "1")
    me = client.get("/api/me")
    assert me.status_code == 200 and me.json()["role"] == "precon_manager"
    assert client.get("/api/me", headers={"Host": "attacker.example"}).status_code == 403
    monkeypatch.setenv("OTP_LOCAL_TOKEN", "fictional-token-456")
    fresh = TestClient(main.app)
    assert fresh.get("/api/me").status_code == 401                     # the token is required first
    assert fresh.get("/api/local/session?token=nope", follow_redirects=False).status_code == 403
    assert fresh.get("/api/local/session?token=fictional-token-456", follow_redirects=False).status_code == 403
    for target, expected in (("/projects", "/projects"), ("//evil.example", "/"), ("/\\evil.example", "/"),
                             ("https://evil.example", "/")):
        code = local_mode.issue_handoff(8765)
        response = fresh.get("/api/local/session", params={"code": code, "next": target},
                             follow_redirects=False)
        assert response.status_code == 303 and response.headers["location"] == expected
        assert "HttpOnly" in response.headers["set-cookie"] and "SameSite=strict" in response.headers["set-cookie"]
        assert "fictional-token-456" not in response.headers["set-cookie"]
        assert fresh.get("/api/local/session", params={"code": code}, follow_redirects=False).status_code == 403
    code = local_mode.issue_handoff(8765)
    monkeypatch.setenv("OTP_LOCAL_PORT", "8766")
    assert fresh.get("/api/local/session", params={"code": code}, follow_redirects=False).status_code == 403
    monkeypatch.setenv("OTP_LOCAL_PORT", "8765")
    assert fresh.get("/api/local/session", params={"code": code}, follow_redirects=False).status_code == 303
    assert fresh.get("/api/me").json()["name"] == local_mode.DEFAULT_USER_NAME


@pytest.mark.anonymous
def test_local_seat_is_the_company_admin_but_an_agent_token_is_not(local):
    from starlette.requests import Request as StarletteRequest
    import deps

    def request(headers=()):
        return StarletteRequest({"type": "http", "method": "GET", "path": "/", "client": ("127.0.0.1", 5000),
                                 "headers": [(b"host", b"127.0.0.1:8765"), *headers]})
    assert deps.is_real_manager(request()) is True
    assert deps.is_real_manager(request([(b"x-spline-agent-token", b"fictional")])) is False


def test_is_real_manager_unchanged_outside_local_mode(monkeypatch):
    from starlette.requests import Request as StarletteRequest
    import deps
    monkeypatch.delenv("OTP_LOCAL", raising=False)
    req = StarletteRequest({"type": "http", "method": "GET", "path": "/", "client": ("127.0.0.1", 5000),
                            "headers": [(b"host", b"127.0.0.1:8765")]})
    assert deps.is_real_manager(req) is False


def test_local_server_answers_billing_status_and_company_setup(tmp_path):
    """The SPA's BillingBoundary and the admin-only company setup both work in a real local-mode server."""
    import json
    import secrets
    import socket
    import time
    import urllib.request
    env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "OTP_COLLAB_STORE",
                                                             "OTP_ENV")}
    env.update(OTP_LOCAL="1", SPLINE_WORKSPACE=str(tmp_path / "ws"), OTP_CACHE_DIR=str(tmp_path / "cache"),
               SPLINE_SESSION_SECRET=secrets.token_hex(24), OTP_SECRET_KEY=secrets.token_hex(12), OTP_LOCAL_TOKEN=secrets.token_hex(16))
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = subprocess.Popen([sys.executable, str(ROOT / "backend/local_server.py"), "--port", str(port),
                               "--log-level", "warning"], cwd=ROOT / "backend", env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def get(path):
        try:
            request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers={"X-OTP-Local-Token": env["OTP_LOCAL_TOKEN"]})
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, json.loads(response.read() or b"null")
        except urllib.error.HTTPError as error:
            return error.code, None
    try:
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            try:
                if get("/api/health")[0] == 200:
                    break
            except OSError:
                time.sleep(0.3)
        status, body = get("/api/billing/status")
        assert status == 200 and body["access"] is True and body["enabled"] is False and body["readOnly"] is False
        status, _ = get("/api/company/setup")
        assert status == 200
    finally:
        server.terminate()
        server.wait(20)
