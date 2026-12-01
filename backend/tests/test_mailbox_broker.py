"""Connect Gmail without a Google client in the workspace: Kentucky AI holds it, the app signs in and refreshes through
the platform (mailboxes/oauth.py, platform mail_oauth.py). No secret ever reaches the app."""
import base64
import hashlib
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from mailboxes import http as mhttp, oauth, store as mstore, tokens
from tests.test_mailboxes import ACCESS_1, ACCESS_2, REFRESH, env  # noqa: F401 - the shared fixture

PLATFORM = "platform.example.test"


@pytest.fixture
def brokered(env, monkeypatch):    # noqa: F811
    client, fake, first = env
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID")
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_SECRET")
    monkeypatch.setenv("KENTUCKY_AI_URL", f"https://{PLATFORM}")
    monkeypatch.delenv("KENTUCKY_AI_API_BASE", raising=False)
    monkeypatch.setitem(oauth._BROKER, "at", 0.0)
    monkeypatch.setitem(oauth._BROKER, "providers", {})
    platform = {"challenge": None, "calls": [], "refreshes": 0}
    gmail = mhttp.TRANSPORT

    def route(request: httpx.Request) -> httpx.Response:
        if request.url.host != PLATFORM:
            return gmail.handle_request(request)
        platform["calls"].append(request.url.path)
        if request.url.path == "/api/ka/mail/oauth/providers":
            return httpx.Response(200, json={"gmail": True, "outlook": False})
        if request.url.path == "/api/ka/mail/oauth/token":
            form = parse_qs(request.content.decode())
            assert "client_secret" not in form and form["provider"] == ["gmail"]
            if form["grant_type"] == ["authorization_code"]:
                verifier = form["code_verifier"][0]
                ok = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode() == platform["challenge"]
                if form["code"] != ["handoff-1"] or not ok:
                    return httpx.Response(400, json={"error": "invalid_grant"})
                return httpx.Response(200, json={"access_token": ACCESS_1, "refresh_token": REFRESH, "expires_in": 3599, "scope": "s"})
            platform["refreshes"] += 1
            return httpx.Response(200, json={"access_token": ACCESS_2, "expires_in": 3599})
        return httpx.Response(404)
    monkeypatch.setattr(mhttp, "TRANSPORT", httpx.MockTransport(route))
    return client, fake, platform


def test_connect_goes_through_kentucky_ai_and_refreshes_there(brokered):
    client, fake, platform = brokered
    status = client.get("/api/mailbox").json()
    assert status["providers"] == {"gmail": {"configured": True}, "outlook": {"configured": False}}
    r = client.post("/api/mailbox/connect", json={"provider": "gmail"})
    assert r.status_code == 200, r.text
    url = urlsplit(r.json()["url"])
    q = parse_qs(url.query)
    assert url.netloc == PLATFORM and url.path == "/mail/oauth/google/start"
    assert q["redirect_uri"] == ["https://acme.example.test/api/mailbox/oauth/callback"] and q["code_challenge_method"] == ["S256"]
    assert "client_id" not in q
    platform["challenge"] = q["code_challenge"][0]
    back = client.get(f"/api/mailbox/oauth/callback?code=handoff-1&state={q['state'][0]}", follow_redirects=False)
    assert back.status_code == 303 and "mailbox=connected" in back.headers["location"], back.headers.get("location")
    row = mstore.all_rows()[-1]
    assert row["address"] == "estimator@fictional-floors.example" and tokens.load(row["id"])["refresh_token"] == REFRESH
    tokens.save(row["id"], {**tokens.load(row["id"]), "expires_at": time.time() - 5})
    assert oauth.access_token(row) == ACCESS_2 and platform["refreshes"] == 1 and fake.refreshes == 0


def test_an_own_google_client_still_wins(brokered, monkeypatch):
    client, _fake, platform = brokered
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "fictional-google-id")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "fictional-google-secret")
    url = urlsplit(client.post("/api/mailbox/connect", json={"provider": "gmail"}).json()["url"])
    assert url.netloc == "accounts.google.com" and not platform["calls"]
