"""Where the app finds Kentucky AI's OAuth provider (ka_account.oauth_issuer / endpoints): at the site root, from the
API base's origin, through the discovery document, whose issuer must be the one asked for. When sign-in can't be found
nothing opens in the browser: the app says "Kentucky AI sign-in isn't available right now" and offers Retry.

The platform serves OAuth at the site root (/oauth/authorize/, /oauth/token/, /oauth/.well-known/openid-configuration,
issuer https://<host>/oauth); the API lives under /api/ka. The fake platform (tests/fake_ka_platform.py) serves exactly
those root paths."""
import urllib.parse

import pytest
from fastapi.testclient import TestClient

import ka_account
import kentucky_link
from tests.fake_ka_platform import serve

UNREACHABLE = "http://127.0.0.1:9"     # nothing listens on the discard port


@pytest.fixture
def env(monkeypatch):
    for k in ("KENTUCKY_AI_URL", "KENTUCKY_AI_API_BASE", "KENTUCKY_AI_OAUTH_ISSUER", "KENTUCKY_AI_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    monkeypatch.setenv("OTP_SECRET_KEY", "fictional-install-secret-for-tests")
    ka_account.reset_for_tests()
    ka_account.set_token_store(None)
    kentucky_link.forget()
    yield monkeypatch
    ka_account.reset_for_tests()
    kentucky_link.forget()


@pytest.fixture
def platform(env):
    p, srv = serve()
    # The API base points at the fake; the site URL points nowhere: OAuth must come from the API base's origin.
    env.setenv("KENTUCKY_AI_API_BASE", p.base + "/api/ka")
    env.setenv("KENTUCKY_AI_URL", UNREACHABLE)
    yield p
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def client(env):
    import main
    env.setenv("OTP_LOCAL", "1")
    return TestClient(main.app, base_url="http://127.0.0.1:8765")


# ── the issuer, from the API base ──

@pytest.mark.parametrize("api_base, site, issuer", [
    (None, None, "https://app.kentucky-ai.com/oauth"),                                      # the defaults
    ("https://app.kentucky-ai.com/api/ka", None, "https://app.kentucky-ai.com/oauth"),       # the API base: its path dropped
    ("http://ka-staging.example.test:8443/api/ka", None, "http://ka-staging.example.test:8443/oauth"),   # a port is kept
    ("https://ka.example.test/api/ka/", None, "https://ka.example.test/oauth"),             # a trailing slash
    ("https://ka.example.test/", None, "https://ka.example.test/oauth"),
    (None, "https://site.example.test/", "https://site.example.test/oauth"),                 # only the site URL set
    (None, "http://[::1]:8000", "http://[::1]:8000/oauth"),
    ("https://ka.example.test:443/api/ka", None, "https://ka.example.test/oauth"),           # a default port left out
    ("HTTPS://KA.Example.Test/api/ka", None, "https://ka.example.test/oauth"),               # as a browser's URL.origin
])
def test_the_issuer_is_the_site_origin_of_the_api_base(env, api_base, site, issuer):
    if api_base is not None:
        env.setenv("KENTUCKY_AI_API_BASE", api_base)
    if site is not None:
        env.setenv("KENTUCKY_AI_URL", site)
    assert ka_account.oauth_issuer() == issuer
    assert "/api/ka" not in ka_account.oauth_issuer()


def test_an_explicit_issuer_wins(env):
    env.setenv("KENTUCKY_AI_API_BASE", "https://ka.example.test/api/ka")
    env.setenv("KENTUCKY_AI_OAUTH_ISSUER", "https://login.ka.example.test/oauth/")
    assert ka_account.oauth_issuer() == "https://login.ka.example.test/oauth"


def test_no_hard_coded_oauth_under_the_api_base():
    """Nowhere in the app is OAuth asked for under /api/ka."""
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2]
    hits = []
    for folder, pattern in (("backend", "*.py"), ("frontend/src", "*.js*"), ("mcp/app", "*.js"), ("desktop/src-tauri/src", "*.rs")):
        for f in (root / folder).rglob(pattern):
            if "tests" in f.parts or "node_modules" in f.parts:
                continue
            text = f.read_text(errors="ignore")
            for needle in ("api/ka/oauth", "api_base()}/oauth", "apiBase(this.env)}/oauth"):
                if needle in text:
                    hits.append(f"{f.relative_to(root)}: {needle}")
    assert hits == []


# ── discovery ──

def test_the_whole_pkce_loopback_flow_runs_against_the_root_oauth_paths(platform, client):
    url = client.post("/api/account/start", json={"intent": "signin"}).json()["authorize_url"]
    assert url.startswith(platform.base + "/oauth/authorize/?") and platform.discovery_hits == 1
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert q["client_id"] == "opentakeoff" and q["code_challenge_method"] == "S256"
    assert q["redirect_uri"] == "http://127.0.0.1:8765/auth/callback"
    back = urllib.parse.urlsplit(platform.approve(url))
    assert (back.netloc, back.path) == ("127.0.0.1:8765", "/auth/callback")
    page = client.get(f"/auth/callback?{back.query}")
    assert page.status_code == 200 and "Signed in as Pat Estimator" in page.text
    view = client.get("/api/account").json()
    assert view["state"] == "signed_in" and view["profile"]["company"] == "Fictional Floors LLC"
    assert ka_account.access_token(force_refresh=True)       # the refresh goes to the discovered token endpoint
    record = ka_account.token_store().load()
    client.post("/api/account/signout")
    assert platform.revoked == [record["refresh_token"][:6]]   # and the revoke to the discovered one
    assert platform.discovery_hits == 1                        # the document is asked for once, then cached


def test_the_endpoints_the_document_names_are_used(platform, client):
    platform.discovery = {"authorization_endpoint": platform.base + "/oauth/authorize/?tenant=fictional"}
    url = client.post("/api/account/start", json={"intent": "create"}).json()["authorize_url"]
    assert url.startswith(platform.base + "/oauth/authorize/?tenant=fictional?")
    assert dict(urllib.parse.parse_qsl(url.split("?", 2)[2]))["prompt"] == "create"


def test_endpoints_left_out_of_the_document_fall_back_to_the_documented_paths(platform, client):
    platform.discovery = {"revocation_endpoint": None}
    page = client.get("/auth/callback?" + urllib.parse.urlsplit(platform.approve(
        client.post("/api/account/start", json={"intent": "signin"}).json()["authorize_url"])).query)
    assert page.status_code == 200
    assert ka_account.endpoints()["revocation_endpoint"] == platform.base + "/oauth/revoke/"
    client.post("/api/account/signout")
    assert len(platform.revoked) == 1


def _unavailable(client, intent):
    r = client.post("/api/account/start", json={"intent": intent})
    assert r.status_code == 503, r.text
    assert r.json()["detail"] == {"code": "unavailable", "message": ka_account.SIGNIN_UNAVAILABLE}
    assert "authorize_url" not in r.text
    tab = client.get(f"/auth/start?intent={intent}", follow_redirects=False)
    assert tab.status_code == 503 and "location" not in tab.headers
    assert "sign-in isn't available right now" in tab.text and "Everything free still works." in tab.text
    assert f'href="/auth/start?intent={intent}">Retry' in tab.text
    assert ka_account._pending == {}      # nothing was started


@pytest.mark.parametrize("intent", ["signin", "create"])
def test_an_issuer_mismatch_is_not_trusted(platform, client, intent):
    platform.discovery = {"issuer": "https://elsewhere.example.test/oauth"}
    _unavailable(client, intent)
    assert "issuer mismatch" in ka_account._discovery["last_problem"]


@pytest.mark.parametrize("key", ["authorization_endpoint", "token_endpoint"])
def test_an_endpoint_on_another_host_is_not_trusted(platform, client, key):
    platform.discovery = {key: "https://elsewhere.example.test/oauth/x/"}
    _unavailable(client, "signin")


@pytest.mark.parametrize("intent", ["signin", "create"])
def test_a_discovery_404_opens_nothing(platform, client, intent):
    platform.discovery = 404
    _unavailable(client, intent)
    platform.discovery = None             # the platform deployed: Retry works
    assert client.post("/api/account/start", json={"intent": intent}).json()["authorize_url"].startswith(platform.base + "/oauth/authorize/")


@pytest.mark.parametrize("intent", ["signin", "create"])
def test_an_unreachable_platform_opens_nothing(env, client, intent):
    env.setenv("KENTUCKY_AI_API_BASE", UNREACHABLE + "/api/ka")
    _unavailable(client, intent)


def test_the_old_api_base_paths_are_never_asked_for(platform, client, monkeypatch):
    asked = []
    real = ka_account._http

    def spy(method, url, **kw):
        asked.append(url)
        return real(method, url, **kw)
    monkeypatch.setattr(ka_account, "_http", spy)
    client.post("/api/account/start", json={"intent": "signin"})
    assert asked == [platform.base + "/oauth/.well-known/openid-configuration"]
