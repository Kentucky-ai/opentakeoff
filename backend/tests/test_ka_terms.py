"""The Kentucky AI Terms of Service and Privacy Policy box (ka_terms.py) against the fake platform.

Pinned: signing in or creating an account needs the box ticked; the acceptance is recorded here at once and sent to the
platform, queued and retried while the platform answers 404 or cannot be reached; a newer required version asks again,
once; the hosted pages' addresses come from config.
"""
import pytest

import ka_account
import ka_terms
from test_kentucky_ai import client, platform, _sign_in  # noqa: F401  (the fake platform + a signed-in local app)

V = ka_terms.DEFAULT_VERSION


@pytest.mark.ka_terms_unaccepted
def test_sign_in_needs_the_box_ticked(platform, client):
    t = client.get("/api/account").json()["terms"]
    assert t["needs_acceptance"] is True and t["updated"] is False
    assert t["terms_url"] == "https://kentucky-ai.com/terms" and t["privacy_url"] == "https://kentucky-ai.com/privacy"
    for intent in ("signin", "create"):
        r = client.post("/api/account/start", json={"intent": intent})
        assert r.status_code == 409 and r.json()["detail"]["code"] == "terms_required", "no sign-in without the box"
    assert client.get("/auth/start", follow_redirects=False).headers["location"] == "/"
    r = client.post("/api/account/terms/accept", json={"terms_version": "2020-01-v1", "privacy_version": V})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "terms_changed", "a box ticked for another version"
    t = client.post("/api/account/terms/accept", json={"terms_version": V, "privacy_version": V}).json()
    assert t["needs_acceptance"] is False and t["accepted_terms_version"] == V
    assert t["pending_send"] is True, "signed out: recorded here, sent after sign-in"
    assert client.post("/api/account/start", json={"intent": "signin"}).json()["authorize_url"].startswith(platform.base)


@pytest.mark.ka_terms_unaccepted
def test_a_404_is_tolerated_and_the_acceptance_is_sent_later(platform, client, monkeypatch):
    monkeypatch.setenv("OTP_APP_VERSION", "1.2.3")
    platform.terms = None                                     # the platform does not serve /api/ka/app/terms/ yet
    client.post("/api/account/terms/accept", json={"terms_version": V, "privacy_version": V})
    _sign_in(client, platform, "pat")
    v = client.get("/api/account", params={"refresh": "true"}).json()
    assert v["state"] == "signed_in" and v["terms"]["needs_acceptance"] is False, "a 404 keeps the built-in version"
    assert v["terms"]["pending_send"] is True and platform.terms_accepts == []
    rec = ka_terms.accepted()
    assert rec["tries"] >= 1 and rec["next_try_at"] > 0 and rec["last_status"] == 404
    platform.terms = {"terms_version": V, "privacy_version": V}  # the route lands
    assert client.get("/api/account").json()["terms"]["pending_send"] is True, "waits its turn: no call on every look"
    ka_account.set_prefs(terms={**ka_terms.accepted(), "next_try_at": 0})
    assert client.get("/api/account").json()["terms"]["pending_send"] is False
    (sent,) = platform.terms_accepts
    assert sent == {"terms_version": V, "privacy_version": V, "app_version": "1.2.3", "user": "pat"}, "the platform's fields"


@pytest.mark.ka_terms_unaccepted
def test_offline_the_acceptance_stays_queued(platform, client, monkeypatch):
    client.post("/api/account/terms/accept", json={"terms_version": V, "privacy_version": V})
    _sign_in(client, platform, "pat")
    ka_account.set_prefs(terms={**ka_terms.accepted(), "sent": False, "next_try_at": 0})

    def offline(*a, **k):
        raise ka_account.AccountError("offline", "Kentucky AI can't be reached right now.")
    monkeypatch.setattr(ka_account, "authorized", offline)
    assert ka_terms.send_pending() is False and ka_terms.accepted()["sent"] is False
    assert ka_terms.view()["needs_acceptance"] is False, "offline does not lock anyone out"


def test_a_newer_required_version_asks_again_once(platform, client):
    _sign_in(client, platform, "pat")                         # accepted the current version earlier (conftest)
    platform.terms = {"terms_version": V, "privacy_version": V}
    assert client.get("/api/account", params={"refresh": "true"}).json()["terms"]["needs_acceptance"] is False
    platform.terms = {"terms_version": "2027-01-v1", "privacy_version": V}
    t = client.get("/api/account", params={"refresh": "true"}).json()["terms"]
    assert t["needs_acceptance"] is True and t["updated"] is True and t["terms_version"] == "2027-01-v1"
    assert client.post("/api/account/start", json={"intent": "signin"}).status_code == 409
    t = client.post("/api/account/terms/accept", json={"terms_version": "2027-01-v1", "privacy_version": V}).json()
    assert t["needs_acceptance"] is False and t["pending_send"] is False
    assert platform.terms_accepts[-1]["terms_version"] == "2027-01-v1"
    assert client.get("/api/account", params={"refresh": "true"}).json()["terms"]["needs_acceptance"] is False, "once"
    platform.terms = {"terms_version": V, "privacy_version": V}  # an older answer never asks again
    assert client.get("/api/account", params={"refresh": "true"}).json()["terms"]["needs_acceptance"] is False


def test_the_hosted_pages_come_from_config(monkeypatch, client):
    monkeypatch.setenv("KENTUCKY_AI_TERMS_URL", "https://example.test/terms")
    monkeypatch.setenv("KENTUCKY_AI_PRIVACY_URL", "https://example.test/privacy")
    t = client.get("/api/account/terms").json()
    assert t["terms_url"] == "https://example.test/terms" and t["privacy_url"] == "https://example.test/privacy"


def test_versions_compare_by_their_numbers():
    assert ka_terms.newer("2026-12-v2", "2026-12-v1") and ka_terms.newer("2027-01-v1", "2026-12-v9")
    assert ka_terms.newer("2026-12-v10", "2026-12-v9")
    assert not ka_terms.newer("2026-12-v1", "2026-12-v1") and not ka_terms.newer("2026-11-v1", "2026-12-v1")
    assert ka_terms.newer("v-b", "v-a") and ka_terms.newer("2026-12-v1", "") and not ka_terms.newer("", "2026-12-v1")


def test_the_terms_page_links_the_hosted_documents(client):
    page = client.get("/terms").text
    assert '<a href="https://kentucky-ai.com/terms"' in page and '<a href="https://kentucky-ai.com/privacy"' in page
    assert "sync to your Kentucky AI account" in page and "used to train and improve Kentucky AI models" in page


def test_the_learning_consent_text_keeps_only_what_it_can_promise():
    import learning_events
    text = learning_events.CONSENT_TEXT
    assert "No model training" not in text and "sharing with other companies" not in text
    assert "Records expire within the company-selected 7–90 day window." in text
    assert "pause, export or delete" in text and learning_events.CONSENT_VERSION == "learning-2"


@pytest.mark.ka_terms_unaccepted
def test_an_acceptance_the_platform_already_has_counts_here(platform, client):
    platform.terms = {"terms_version": V, "privacy_version": V}
    platform.terms_accepts.append({"terms_version": V, "privacy_version": V, "app_version": "1.0.0", "user": "pat"})
    client.post("/api/account/terms/accept", json={"terms_version": V, "privacy_version": V})   # to get through sign-in
    _sign_in(client, platform, "pat")
    ka_account.set_prefs(terms=None, terms_required={"terms_version": V, "privacy_version": V, "checked_at": 0})
    assert ka_terms.needs_acceptance() is True, "as on a second computer: nothing recorded here"
    t = client.get("/api/account", params={"refresh": "true"}).json()["terms"]
    assert t["needs_acceptance"] is False and t["pending_send"] is False, "accepted on another computer"


def test_a_version_mismatch_shows_the_box_again(platform, client):
    _sign_in(client, platform, "pat")
    platform.terms = {"terms_version": "2027-02-v1", "privacy_version": "2027-02-v1"}
    ka_account.set_prefs(terms={**ka_terms.accepted(), "sent": False, "next_try_at": 0})
    assert ka_terms.send_pending() is False
    assert ka_terms.view(look=False)["needs_acceptance"] is True and ka_terms.required()["terms_version"] == "2027-02-v1"
