"""The sign-in callback says what happened when the person cancels or denies access on the platform's page
(``error=access_denied`` with no reason given): "cancelled or access was denied", with a way to try again — never "this
sign-in link has expired" (testers, build 90d2dcfa9) and never "your account can't use this app yet", which is the
platform's beta refusal and comes with its own reason. Only the words change: nothing is signed in either way."""
import urllib.parse

import pytest
from fastapi.testclient import TestClient

import ka_account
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
    ka_account.reset_for_tests()
    ka_account.set_token_store(None)
    kentucky_link.forget()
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


def _state_of(c):
    url = c.post("/api/account/start", json={"intent": "signin", "pressed": True}).json()["authorize_url"]
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))["state"]


def _cancelled(r):
    text = r.text.lower()
    assert "cancelled" in text and "denied" in text, r.text
    assert "expired" not in text and "can't use this app" not in text, r.text
    assert 'href="/auth/start' in r.text, "a way to try again"


def test_access_denied_on_a_live_sign_in_says_cancelled(platform, client):
    r = client.get("/auth/callback?" + urllib.parse.urlencode({"error": "access_denied", "state": _state_of(client)}))
    _cancelled(r)
    assert client.get("/api/account").json()["state"] != "signed_in"


def test_access_denied_without_a_known_state_says_cancelled_not_expired(platform, client):
    for q in ({"error": "access_denied"}, {"error": "access_denied", "state": "not-a-state-this-app-made"}):
        _cancelled(client.get("/auth/callback?" + urllib.parse.urlencode(q)))
    assert client.get("/api/account").json()["state"] != "signed_in"


def test_the_platforms_beta_refusal_keeps_its_own_words(platform, client):
    r = client.get("/auth/callback?" + urllib.parse.urlencode({
        "error": "access_denied", "state": _state_of(client),
        "error_description": "OpenTakeoff is in a private beta; this account is not on the list yet."}))
    assert "can't use this app yet" in r.text and "private beta" in r.text


def test_a_stale_link_without_an_error_still_says_expired(platform, client):
    r = client.get("/auth/callback?" + urllib.parse.urlencode({"code": "abc", "state": "not-a-state-this-app-made"}))
    assert "expired" in r.text
