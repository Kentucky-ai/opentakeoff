"""Security fixes: SPA path-traversal confinement (C4) + admin route auth (C3)."""
from pathlib import Path

import pytest
from starlette.testclient import TestClient

import config
import main
import users


def test_spa_blocks_path_traversal(monkeypatch, tmp_path):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<html>app</html>")
    (static / "app.js").write_text("ok")
    (tmp_path / "secret.txt").write_text("SECRET — must never be served")
    monkeypatch.setattr(main, "STATIC_DIR", static)

    # a real static file is still served
    assert Path(main.spa("app.js").path).name == "app.js"
    # "../secret.txt" escapes the static root → must fall back to index, not the secret
    assert Path(main.spa("../secret.txt").path).name == "index.html"
    assert Path(main.spa("../../etc/hosts").path).name == "index.html"


@pytest.mark.anonymous
def test_admin_keys_denied_to_anonymous_and_non_managers(monkeypatch, persisted_test_seats):
    # Key fingerprints are sensitive: only a signed-in manager or the service token.
    monkeypatch.setattr(config, "AUTH_TOKEN", "svc-secret")
    client = TestClient(main.app)

    assert client.get("/api/admin/keys").status_code == 403          # anon → denied
    est = {"spline_session": users.make_token("Sam Estimator")}
    assert client.get("/api/me", cookies=est).json()["role"] == "estimator"
    assert client.get("/api/admin/keys", cookies=est).status_code == 403   # estimator → denied
    client.cookies.clear()
    ok = client.get("/api/admin/keys", headers={"Authorization": "Bearer svc-secret"})
    assert ok.status_code == 200                                     # service token → allowed
    assert "kentucky_ai" in ok.json() and "server_ai_keys_ignored" in ok.json()
