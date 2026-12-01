"""The Kentucky AI portal inside the app (ka_account_api.py /api/portal/*): the address the pane opens (a one-time portal
login link when signed in, the portal's own page when not), the portal-session swap with the web-link fallback, the
reachability and framing probe, and the OAuth callback page telling a framing pane that the app is signed in."""
import http.cookiejar
import urllib.error
import urllib.parse
import urllib.request

import pytest
from fastapi.testclient import TestClient

import ka_account
import ka_account_api
import kentucky_link
from tests.fake_ka_platform import serve


@pytest.fixture
def platform(monkeypatch):
    p, srv = serve()
    monkeypatch.setenv("KENTUCKY_AI_URL", p.base)
    monkeypatch.delenv("KENTUCKY_AI_API_BASE", raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    monkeypatch.setenv("OTP_SECRET_KEY", "fictional-install-secret-for-tests")
    monkeypatch.delenv("KENTUCKY_AI_API_KEY", raising=False)
    ka_account.reset_for_tests()
    ka_account.set_token_store(None)
    kentucky_link.forget()
    ka_account_api._PORTAL_PROBE.update(at=0.0, value=None)
    yield p
    ka_account.reset_for_tests()
    kentucky_link.forget()
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def client(monkeypatch):
    import main
    monkeypatch.setenv("OTP_LOCAL", "1")
    return TestClient(main.app, base_url="http://127.0.0.1:8765")


def sign_in(c, p, user="pat"):
    url = c.post("/api/account/start", json={"intent": "signin"}).json()["authorize_url"]
    return c.get(f"/auth/callback?{urllib.parse.urlsplit(p.approve(url, user)).query}")


def test_signed_out_the_pane_gets_the_portals_own_page(platform, client):
    r = client.post("/api/portal/open", json={"next": "/ka/models/"}).json()
    assert r == {"url": platform.base + "/ka/models/", "origin": platform.base, "signed_in": False}


def test_signed_in_the_pane_opens_signed_in_through_a_one_time_portal_login(platform, client):
    platform.portal_session_on = True
    sign_in(client, platform)
    r = client.post("/api/portal/open", json={"next": "/ka/billing/"}).json()
    assert r["signed_in"] is True and r["url"].startswith(platform.base + "/ka/sso/")
    assert urllib.parse.parse_qs(urllib.parse.urlsplit(r["url"]).query) == {"next": ["/ka/billing/"]}
    assert platform.portal_calls == [{"portal_session": "/ka/billing/"}]
    assert platform.web_links == [], "portal-session answered, so the older link was not used"
    # the link is single use and sets the portal's session
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    page = opener.open(r["url"]).read().decode()
    assert "Kentucky AI (fake): /ka/billing/" in page and any(c.name == "ka_portal" for c in jar)
    with pytest.raises(urllib.error.HTTPError) as gone:
        urllib.request.urlopen(r["url"])
    assert gone.value.code == 410


def test_without_portal_session_on_the_platform_the_web_link_is_used(platform, client):
    assert platform.portal_session_on is False       # the platform has no portal-session yet: 404
    sign_in(client, platform)
    r = client.post("/api/portal/open", json={"next": "/ka/team/"}).json()
    assert r["signed_in"] is True and "/user/app-sign-in/" in r["url"]
    assert platform.web_links == ["/ka/team/"]


def test_the_pane_gets_a_proof_and_the_platform_only_its_hash(platform, client):
    """The platform asks "Continue as ...?" before a one-time link signs a browser in (login CSRF). The app's own pane skips
    it with a proof: a fresh secret per link, whose SHA-256 the platform got when the link was minted; the desktop shell
    hands the secret to the platform as a cookie (desktop portal.rs valid_proof)."""
    import hashlib
    import re
    sign_in(client, platform)
    first = client.post("/api/portal/open", json={"next": "/ka/team/"}).json()
    second = client.post("/api/portal/open", json={"next": "/ka/team/"}).json()
    for r, sent in zip((first, second), platform.web_link_proofs):
        assert re.fullmatch(r"[A-Za-z0-9_-]{32,128}", r["proof"]), "url-safe, the shape the shell accepts"
        assert sent == hashlib.sha256(r["proof"].encode()).hexdigest(), "the platform gets the hash, never the secret"
        assert r["proof"] not in r["url"], "the secret is not in the link (a link can be copied; the cookie cannot be set by anyone else)"
    assert first["proof"] != second["proof"], "one secret per link"
    # signed out there is no link and no proof
    client.post("/api/account/signout")
    assert "proof" not in client.post("/api/portal/open", json={"next": "/ka/"}).json()


def test_a_person_who_may_not_add_paid_features_gets_the_platforms_ask_the_owner(platform, client):
    platform.portal_session_on = True
    sign_in(client, platform)       # pat: a member who cannot add paid features
    r = client.post("/api/portal/open", json={"next": "/ka/extensions/teams/"})
    assert r.status_code == 403 and "Ask Olive Owner" in r.json()["detail"]["message"]


@pytest.mark.parametrize("bad", ["/marketplace", "https://evil.test/ka/", "//evil.test/ka/", "ka/", "", "/ka/\\evil", "/kaboom"])
def test_only_portal_pages_can_be_opened(platform, client, bad):
    r = client.post("/api/portal/open", json={"next": bad})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "bad_state"


def test_the_theme_goes_to_the_portal(platform, client):
    r = client.post("/api/portal/open", json={"next": "/ka/", "theme": "dark"}).json()
    assert urllib.parse.parse_qs(urllib.parse.urlsplit(r["url"]).query) == {"theme": ["dark"]}
    assert "theme" not in client.post("/api/portal/open", json={"next": "/ka/", "theme": "sepia"}).json()["url"]


def test_the_pane_opens_the_portal_in_app_mode_with_the_apps_theme_and_language(platform, client):
    """The pane's address carries ?app=opentakeoff (the portal's app mode, kept for the session), signed out and signed in."""
    q = lambda r: urllib.parse.parse_qs(urllib.parse.urlsplit(r["url"]).query)  # noqa: E731
    r = client.post("/api/portal/open", json={"next": "/ka/", "app": "opentakeoff", "theme": "dark", "lang": "fr"}).json()
    assert r["url"].startswith(platform.base + "/ka/?") and q(r) == {"app": ["opentakeoff"], "theme": ["dark"], "lang": ["fr"]}
    # the #hash stays last
    r = client.post("/api/portal/open", json={"next": "/ka/#extensions", "app": "opentakeoff"}).json()
    assert r["url"] == platform.base + "/ka/?app=opentakeoff#extensions"
    # only the app mode the portal knows
    assert "app=" not in client.post("/api/portal/open", json={"next": "/ka/", "app": "elsewhere"}).json()["url"]
    sign_in(client, platform)
    r = client.post("/api/portal/open", json={"next": "/ka/billing/", "app": "opentakeoff", "theme": "light"}).json()
    assert r["signed_in"] is True and "/user/app-sign-in/" in r["url"] and q(r) == {"app": ["opentakeoff"], "theme": ["light"]}
    assert platform.web_links[-1] == "/ka/billing/"


def test_a_link_to_another_site_from_the_platform_is_never_opened(platform, client, monkeypatch):
    sign_in(client, platform)
    monkeypatch.setattr(ka_account, "authorized", lambda *a, **k: (200, {"url": "https://evil.test/ka/sso/x"}))
    r = client.post("/api/portal/open", json={"next": "/ka/"})
    assert r.status_code == 400 and "another site" in r.json()["detail"]["message"]


def test_the_portal_probe_says_reachable_and_whether_it_can_be_framed(platform, client):
    info = client.get("/api/portal/info?fresh=true").json()
    assert info["reachable"] is True and info["frameable"] is True and info["origin"] == platform.base
    assert info["available"] is True and info["desktop"] is False
    platform.deny_frames = True
    assert client.get("/api/portal/info?fresh=true").json()["frameable"] is False


def test_an_unreachable_portal_is_reported_not_raised(platform, client, monkeypatch):
    monkeypatch.setenv("KENTUCKY_AI_URL", "http://127.0.0.1:9")      # nothing listens there
    ka_account_api._PORTAL_PROBE.update(at=0.0, value=None)
    info = client.get("/api/portal/info?fresh=true").json()
    assert info["reachable"] is False


def test_the_desktop_shell_is_told_apart(platform, client, monkeypatch):
    monkeypatch.setenv("OTP_DESKTOP", "1")
    assert client.get("/api/portal/info").json()["desktop"] is True


def test_the_callback_page_is_frameable_by_the_app_and_runs_no_script(platform, client):
    page = sign_in(client, platform)
    assert page.status_code == 200 and "You're signed in" in page.text
    assert "<script" not in page.text, "the app's CSP allows no inline script: the pane polls the account instead"


@pytest.mark.parametrize("bad", ["/ka//evil.test/", "/ka/../admin/", "/ka/%2e%2e/admin/", "/ka/%252e%252e/x", "/ka/x\r\nSet-Cookie: a=b",
                                 "/ka/\x00", "/ka/a b", "/ka\\x", "/kaboom/", "https://evil.test/ka/"])
def test_the_server_refuses_what_is_not_a_portal_page(platform, client, bad):
    # same rule as the page's validNext (lib/portal.js), plus ".." that would climb out of /ka/
    assert ka_account_api._portal_path(bad) is None
    assert client.post("/api/portal/open", json={"next": bad}).status_code == 400


def test_portal_pages_with_queries_are_still_allowed(platform, client):
    for ok in ("/ka", "/ka/", "/ka/billing/?tab=usage", "/ka/extensions/plan-indexer/#caps", "/ka/models/hosted/some-model/"):
        assert ka_account_api._portal_path(ok) == ok


@pytest.mark.parametrize("sources,port,framed", [
    (["'self'", "http://127.0.0.1:*", "http://localhost:*"], 8765, True),
    (["http://127.0.0.1:8765"], 8765, True),
    (["http://localhost"], 8765, True),
    (["*"], 8765, True), (["http:"], 8765, True),
    (["https://*.kentucky.ai"], 8765, False),        # a wildcard subdomain is not a wildcard
    (["http://127.0.0.1:9999"], 8765, False),        # another loopback port
    (["'self'"], 8765, False), (["'none'"], 8765, False),
    (["https://app.example.com/127.0.0.1"], 8765, False),
    (["https://evil127.0.0.1.test"], 8765, False),
])
def test_frame_ancestors_are_read_by_whole_source(sources, port, framed):
    assert ka_account_api._allows_loopback(sources, port) is framed


def test_the_probe_uses_the_apps_own_port(platform, client):
    platform.frame_ancestors = "'self' https://*.kentucky.ai"
    assert client.get("/api/portal/info?fresh=true").json()["frameable"] is False
