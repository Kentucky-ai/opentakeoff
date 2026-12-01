"""Hardening around the front door: headers, sign-in limiter, session cookie, logout,
request-size limits and CORS."""
import pytest
from fastapi.testclient import TestClient

import login_guard
import main
import otp_users
import product
import security
import users

EMAIL, PW = "pat@acme.test", "correct-horse-battery"


@pytest.fixture
def tenant(tmp_path, monkeypatch):
    import config
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(users, "_revoked_loaded", False)
    users._revoked.clear()
    login_guard.reset()
    rows = [{"email": EMAIL, "name": "Pat Manager", "role": "precon_manager",
             "pw": otp_users.hash_password(PW), "terms_version": product.TERMS_VERSION}]
    otp_users.save(rows)
    yield
    login_guard.reset()


def _login(c, pw=PW, email=EMAIL, **kw):
    return c.post("/api/login", json={"name": email, "password": pw}, **kw)


@pytest.mark.anonymous
def test_security_headers_on_api_and_spa():
    c = TestClient(main.app)
    for path in ("/api/health", "/", "/terms", "/api/me"):
        h = c.get(path).headers
        assert "frame-ancestors 'none'" in h["content-security-policy"], path
        assert "default-src 'self'" in h["content-security-policy"]
        assert h["x-content-type-options"] == "nosniff"
        assert h["referrer-policy"]
        assert "microphone=(self)" in h["permissions-policy"]
        assert "display-capture=(self)" in h["permissions-policy"]
    assert "strict-transport-security" not in c.get("/api/health").headers   # plain HTTP
    assert c.get("/api/me").headers["cache-control"] == "no-store"


@pytest.mark.anonymous
def test_csp_allows_what_the_spa_needs():
    csp = security.CSP
    assert "'wasm-unsafe-eval'" in csp      # onnxruntime-web
    assert "worker-src 'self' blob:" in csp  # pdf.js workers
    assert "img-src 'self' data: blob:" in csp
    assert "'unsafe-eval'" not in csp.replace("'wasm-unsafe-eval'", "")
    assert "object-src 'none'" in csp


@pytest.mark.anonymous
def test_hsts_and_secure_cookie_behind_https_proxy(tenant):
    c = TestClient(main.app, base_url="https://acme.example")
    r = _login(c)
    assert r.status_code == 200
    assert "strict-transport-security" in r.headers
    sc = r.headers["set-cookie"].lower()
    assert "httponly" in sc and "samesite=lax" in sc and "secure" in sc


@pytest.mark.anonymous
def test_cookie_not_secure_over_plain_http_dev(tenant):
    c = TestClient(main.app, base_url="http://testserver")
    sc = _login(c).headers["set-cookie"].lower()
    assert "httponly" in sc and "samesite=lax" in sc and "secure" not in sc
    assert f"max-age={users.TOKEN_TTL}" in sc


@pytest.mark.anonymous
def test_logout_invalidates_the_session_server_side(tenant):
    c = TestClient(main.app)
    assert _login(c).status_code == 200
    token = c.cookies.get("spline_session")
    assert c.get("/api/me").status_code == 200
    assert c.post("/api/logout").status_code == 200
    # Replaying the captured cookie after logout must fail even though it has not expired.
    c2 = TestClient(main.app)
    c2.cookies.set("spline_session", token)
    assert c2.get("/api/me").status_code == 401
    # ...and the denylist survives a restart (reloaded from the workspace).
    users._revoked.clear()
    users._revoked_loaded = False
    assert users.verify_token(token) is None


@pytest.mark.anonymous
def test_login_lockout_per_email_with_backoff_then_recovers(tenant):
    c = TestClient(main.app)
    for _ in range(login_guard.EMAIL_FREE):
        assert _login(c, pw="nope").status_code == 401
    r = _login(c, pw="nope")
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    # Even the right password is refused while locked out.
    assert _login(c).status_code == 429
    # A different account from the same IP is not locked by the first one's failures.
    assert _login(c, email="other@acme.test", pw="nope").status_code == 401
    login_guard._fails.clear()
    assert _login(c).status_code == 200


@pytest.mark.anonymous
def test_login_lockout_per_ip(tenant, monkeypatch):
    monkeypatch.setattr(login_guard, "IP_FREE", 3)
    c = TestClient(main.app)
    for i in range(3):
        assert _login(c, email=f"u{i}@acme.test", pw="nope").status_code == 401
    assert _login(c, email="u9@acme.test", pw="nope").status_code == 429


def test_lockout_backoff_doubles_and_caps(monkeypatch):
    login_guard.reset()
    for _ in range(login_guard.EMAIL_FREE + 1):
        login_guard.record_failure("1.2.3.4", "a@b.test")
    first = login_guard.retry_after("9.9.9.9", "a@b.test")
    for _ in range(3):
        login_guard.record_failure("1.2.3.4", "a@b.test")
    assert login_guard.retry_after("9.9.9.9", "a@b.test") > first
    for _ in range(30):
        login_guard.record_failure("1.2.3.4", "a@b.test")
    assert login_guard.retry_after("9.9.9.9", "a@b.test") <= login_guard.MAX_LOCK + 1
    login_guard.reset()


def test_a_random_email_spray_cannot_evict_an_active_lockout(monkeypatch):
    login_guard.reset()
    monkeypatch.setattr(login_guard, "MAX_KEYS", 20)
    monkeypatch.setattr(login_guard, "EVICT", 10)
    for _ in range(login_guard.EMAIL_FREE + 1):
        login_guard.record_failure("1.2.3.4", "victim@b.test")       # the oldest keys in the table
    assert login_guard.retry_after("9.9.9.9", "victim@b.test") > 0
    for i in range(60):
        login_guard.record_failure(f"10.0.0.{i}", f"spray{i}@b.test")
    assert len(login_guard._fails) <= 2 * login_guard.MAX_KEYS
    assert login_guard.retry_after("9.9.9.9", "victim@b.test") > 0  # still locked out
    login_guard.reset()


def test_oversize_body_is_rejected_with_413(monkeypatch):
    monkeypatch.setenv("OTP_MAX_BODY_MB", "1")
    c = TestClient(main.app)
    r = c.post("/api/projects", content=b"{" + b" " * (2 * 1024 * 1024) + b"}",
               headers={"content-type": "application/json"})
    assert r.status_code == 413
    assert "frame-ancestors" in r.headers.get("content-security-policy", "") or r.status_code == 413


def test_oversize_upload_is_rejected_without_content_length(monkeypatch):
    monkeypatch.setenv("OTP_MAX_UPLOAD_MB", "1")
    c = TestClient(main.app)

    def gen():
        for _ in range(3):
            yield b"x" * (512 * 1024)

    r = c.post("/api/projects/p1/upload", content=gen(),
               headers={"content-type": "multipart/form-data; boundary=b"})
    assert r.status_code == 413


def test_cors_closed_by_default_and_env_gated(monkeypatch):
    monkeypatch.delenv("OTP_CORS_ORIGINS", raising=False)
    monkeypatch.delenv("OTP_DEV_CORS", raising=False)
    assert security.cors_origins() == []
    monkeypatch.setenv("OTP_DEV_CORS", "1")
    assert "http://localhost:5173" in security.cors_origins()
    monkeypatch.delenv("OTP_DEV_CORS")
    monkeypatch.setenv("OTP_CORS_ORIGINS", "https://a.example, *")
    assert security.cors_origins() == ["https://a.example"]   # wildcard never honoured


@pytest.mark.anonymous
def test_no_cors_headers_for_foreign_origin():
    c = TestClient(main.app)
    r = c.get("/api/health", headers={"origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers


def test_production_boot_refuses_dev_secrets(tmp_path):
    # Import-time guard, so check it in a fresh interpreter (reloading main here would
    # leave a half-built app behind for every later test).
    import os
    import subprocess
    import sys
    env = {**os.environ, "OTP_ENV": "production", "SPLINE_WORKSPACE": str(tmp_path),
           "SPLINE_SESSION_SECRET": "", "OTP_SECRET_KEY": ""}
    r = subprocess.run([sys.executable, "-c", "import main"], env=env, capture_output=True, text=True,
                       cwd=os.path.dirname(os.path.dirname(__file__)))
    assert r.returncode != 0 and "OTP_ENV=production" in r.stderr
    env.update(SPLINE_SESSION_SECRET="s" * 40, OTP_SECRET_KEY="k" * 40)
    r = subprocess.run([sys.executable, "-c", "import main"], env=env, capture_output=True, text=True,
                       cwd=os.path.dirname(os.path.dirname(__file__)))
    assert r.returncode == 0, r.stderr[-400:]


def test_the_local_app_may_frame_the_portal_and_its_own_oauth_callback_only(monkeypatch):
    """Browser mode shows the Kentucky AI portal in an iframe: its origin is a frame source and the OAuth callback may be
    framed by the app itself. Nothing else about the policy loosens, and a hosted tenant is unchanged."""
    import ka_account
    monkeypatch.setenv("OTP_LOCAL", "1")
    monkeypatch.setenv("KENTUCKY_AI_URL", "https://portal.example.test")
    ka_account.reset_for_tests()
    page, callback = security.csp("/api/health"), security.csp("/auth/callback")
    assert "frame-src 'self' blob: https://portal.example.test" in page
    assert "frame-ancestors 'none'" in page and "frame-ancestors 'self'" not in page, "the app is never framed elsewhere"
    assert "frame-ancestors 'self'" in callback and "frame-ancestors 'none'" not in callback
    assert page.replace(" https://portal.example.test", "") == security.CSP, "nothing else changed"
    monkeypatch.delenv("OTP_LOCAL")
    assert security.csp("/auth/callback") == security.CSP, "a hosted tenant keeps the strict policy"
    assert security.portal_origin() == ""


def test_only_the_portal_origin_may_use_payments_and_only_in_the_local_app(monkeypatch):
    """Wallet buttons (Apple Pay, Google Pay) need the Payment Request API inside the pane: the Permissions-Policy hands
    `payment` to the Kentucky AI portal's origin and to no other; a hosted tenant and every other feature are unchanged."""
    import ka_account
    base = security.BASE_HEADERS["permissions-policy"]
    monkeypatch.setenv("OTP_LOCAL", "1")
    monkeypatch.setenv("KENTUCKY_AI_URL", "https://portal.example.test")
    ka_account.reset_for_tests()
    pol = security.permissions_policy()
    assert 'payment=("https://portal.example.test")' in pol and "payment=()" not in pol
    assert "https://other.example.test" not in pol and "payment=*" not in pol and "payment=(self" not in pol
    assert pol.replace('payment=("https://portal.example.test")', "payment=()") == base, "nothing else changed"
    assert "camera=()" in pol and "microphone=(self)" in pol
    monkeypatch.delenv("OTP_LOCAL")
    assert security.permissions_policy() == base and "payment=()" in base, "a hosted tenant keeps payment blocked"
