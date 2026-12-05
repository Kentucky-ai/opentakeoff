"""In-app sign-up and sign-in with an email and password (ka_account.password_auth; owner decision: no browser hop), against
the fake platform. Fictional accounts and passwords only.

Pinned: the Terms box first; the tokens are the browser sign-in's (refreshed and revoked alike); the password is never
stored; every refusal is said in words with its own code (never a 401 from this app's API); the authenticator code is
asked in the app; a platform without the routes yet sends people to the browser sign-in.
"""
from pathlib import Path

import pytest

import config
import ka_account
import ka_terms
from test_kentucky_ai import client, platform  # noqa: F401

V = ka_terms.DEFAULT_VERSION
NEW_PW = "fictional-long-passphrase"


def _tick(client):
    client.post("/api/account/terms/accept", json={"terms_version": V, "privacy_version": V})


@pytest.mark.ka_terms_unaccepted
def test_creating_an_account_needs_the_terms_box(platform, client):
    r = client.post("/api/account/signup", json={"email": "new.person@example.test", "password": NEW_PW})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "terms_required"
    assert platform.auth_calls == [], "nothing sent before the box is ticked"
    r = client.post("/api/account/login", json={"email": "pat@example.test", "password": "fictional-pass-1"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "terms_required"


@pytest.mark.ka_terms_unaccepted
def test_create_an_account_in_the_app_and_confirm_the_email(platform, client):
    _tick(client)
    r = client.post("/api/account/signup", json={"email": "new.person@example.test", "password": NEW_PW})
    assert r.status_code == 200, r.text
    assert r.json() == {"verification_required": True, "email": "new.person@example.test"}, "no token before the code"
    assert not ka_account.signed_in()
    (sent,) = platform.auth_calls
    assert sent["accept_terms_version"] == V and sent["accept_privacy_version"] == V and sent["client_id"] == "opentakeoff"
    assert sent["password_len"] == len(NEW_PW)
    assert ka_terms.view(look=False)["pending_send"] is False, "the signup carried the acceptance"
    r = client.post("/api/account/verify", json={"email": "new.person@example.test", "code": "000000"})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "invalid_code"
    assert "send a new code" in r.json()["detail"]["message"]
    assert client.post("/api/account/resend", json={"email": "new.person@example.test"}).json()["sent"] is True
    code = platform.unverified["new_person"]
    r = client.post("/api/account/verify", json={"email": "new.person@example.test", "code": code})
    assert r.status_code == 200 and r.json()["state"] == "signed_in" and r.json()["profile"]["email"] == "new.person@example.test"
    t = ka_terms.view(look=False)
    assert t["needs_acceptance"] is False and ka_terms.accepted()["account"] == "new.person@example.test"


def test_an_unconfirmed_email_signing_in_is_sent_a_code(platform, client):
    platform.unverified["pat"] = "135790"
    r = client.post("/api/account/login", json={"email": "pat@example.test", "password": "fictional-pass-1"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "email_not_verified"
    r = client.post("/api/account/verify", json={"email": "pat@example.test", "code": "135 790"})
    assert r.status_code == 200 and r.json()["state"] == "signed_in"


def test_a_passkey_account_is_sent_to_the_browser(platform, client):
    platform.passkey_only.add("pat")
    r = client.post("/api/account/login", json={"email": "pat@example.test", "password": "fictional-pass-1"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "browser_sign_in_required"
    assert "browser" in r.json()["detail"]["message"]


def test_the_password_is_never_stored(platform, client):
    r = client.post("/api/account/login", json={"email": "pat@example.test", "password": "fictional-pass-1"})
    assert r.status_code == 200, r.text
    record = ka_account.token_store().load()
    assert "fictional-pass-1" not in repr(record)
    for f in Path(config.WORKSPACE_DIR).rglob("*"):
        if f.is_file():
            assert b"fictional-pass-1" not in f.read_bytes(), f"the password is in {f}"


def test_the_tokens_are_the_browser_sign_ins_refreshed_and_revoked_alike(platform, client):
    client.post("/api/account/login", json={"email": "pat@example.test", "password": "fictional-pass-1"})
    first = ka_account.access_token()
    assert ka_account.access_token(force_refresh=True) != first, "refreshed through the OAuth token endpoint"
    rt = ka_account.token_store().load()["refresh_token"]
    client.post("/api/account/signout")
    assert rt[:6] in platform.revoked and not ka_account.signed_in()


@pytest.mark.parametrize("email,password,code,status", [
    ("not-an-email", NEW_PW, "invalid_email", 400),
    ("new.person@example.test", "short", "weak_password", 400),      # caught here before anything is sent
    ("new.person@example.test", "12345678", "weak_password", 400),   # the platform's own rule
    ("pat@example.test", NEW_PW, "email_in_use", 409),
])
def test_signup_refusals_are_said_in_words(platform, client, email, password, code, status):
    r = client.post("/api/account/signup", json={"email": email, "password": password})
    assert r.status_code == status and r.json()["detail"]["code"] == code
    assert r.json()["detail"]["message"] == ka_account.AUTH_MESSAGES[code]


def test_a_wrong_password_is_a_400_with_one_message_for_email_or_password(platform, client):
    for email in ("pat@example.test", "nobody@example.test"):
        r = client.post("/api/account/login", json={"email": email, "password": "wrong-password"})
        assert r.status_code == 400 and r.json()["detail"]["code"] == "invalid_credentials", "never a 401 from this app"
        assert r.json()["detail"]["message"] == "That email and password don't match a Kentucky AI account."


def test_the_authenticator_code_is_asked_in_the_app(platform, client):
    platform.otp_users["pat"] = "246810"
    r = client.post("/api/account/login", json={"email": "pat@example.test", "password": "fictional-pass-1"})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "otp_required"
    r = client.post("/api/account/login", json={"email": "pat@example.test", "password": "fictional-pass-1", "otp": "111111"})
    assert r.json()["detail"]["code"] == "otp_invalid"
    r = client.post("/api/account/login", json={"email": "pat@example.test", "password": "fictional-pass-1", "otp": "246 810"})
    assert r.status_code == 200 and r.json()["state"] == "signed_in"


def test_an_account_not_on_the_list_is_told_so(platform, client):
    platform.allowlist.discard("olive")
    r = client.post("/api/account/login", json={"email": "olive@example.test", "password": "fictional-pass-2"})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "not_allowed"


def test_too_many_tries_and_no_network(platform, client, monkeypatch):
    real = platform.auth_route
    monkeypatch.setattr(platform, "auth_route", lambda path, doc: (429, {"error": {"code": "rate_limited", "retry_after_s": 120}}))
    r = client.post("/api/account/login", json={"email": "pat@example.test", "password": "fictional-pass-1"})
    assert r.status_code == 429 and r.json()["detail"]["retry_after_s"] == 120 and r.json()["detail"]["code"] == "too_many_attempts"
    monkeypatch.setattr(platform, "auth_route", real)

    def offline(*a, **k):
        raise ka_account.AccountError("offline", "Kentucky AI can't be reached right now.")
    monkeypatch.setattr(ka_account, "_http", offline)
    r = client.post("/api/account/login", json={"email": "pat@example.test", "password": "fictional-pass-1"})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "offline"


def test_a_platform_without_in_app_sign_in_yet_offers_the_browser(platform, client):
    platform.auth_on = False
    r = client.post("/api/account/login", json={"email": "pat@example.test", "password": "fictional-pass-1"})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "not_available"
    assert "browser" in r.json()["detail"]["message"]


def test_the_reset_page_is_on_the_platform(platform, client):
    assert client.get("/api/account").json()["password_reset_url"] == platform.base + "/user/password/reset/"


@pytest.mark.ka_terms_unaccepted
def test_an_acceptance_sent_with_a_signup_is_that_accounts_only(platform, client):
    _tick(client)
    client.post("/api/account/signup", json={"email": "new.person@example.test", "password": NEW_PW})
    assert ka_terms.accepted()["account"] == "new.person@example.test"
    r = client.post("/api/account/login", json={"email": "pat@example.test", "password": "fictional-pass-1"})
    assert r.status_code == 200
    assert r.json()["terms"]["needs_acceptance"] is True, "pat signed in here accepts for itself"
