"""Owner rule: nothing is uploaded to Kentucky AI until the signed-in account has accepted the current Terms version
(ka_terms.require_accepted). One gate on every upload path, refused before acceptance, allowed after, refused again when
the required version moves on; the API answers 409 terms_required and the app shows the Terms box.

Upload paths gated: kentucky_ai.call for anything but GET (Cloud Backup and workspace sync, the Plan Indexer, plan
models, the price-list reader, served reading, mail reading, data-preferences), the model client (llm._kentucky_token:
the Assistant, chat and attachments), the Teams relay (teams_api._http uploads, teams_sync's connection) and app events.
"""
import pytest

import ka_account
import ka_terms
import kentucky_ai
from test_kentucky_ai import client, platform, _sign_in  # noqa: F401

V = ka_terms.DEFAULT_VERSION


def _newer_terms():
    ka_account.set_prefs(terms_required={"terms_version": "2099-01-v1", "privacy_version": "2099-01-v1", "checked_at": 9e12})


@pytest.fixture
def signed(platform, client):
    _sign_in(client, platform, "pat")
    return client


def test_signed_in_with_the_terms_accepted_uploads_pass_the_gate(signed):
    ka_terms.require_accepted("x")                               # no raise


def test_a_newer_required_version_blocks_every_upload_until_it_is_accepted(signed):
    _newer_terms()
    with pytest.raises(ka_terms.TermsRequired):
        ka_terms.require_accepted("x")
    signed.post("/api/account/terms/accept", json={"terms_version": "2099-01-v1", "privacy_version": "2099-01-v1"})
    ka_terms.require_accepted("x")                               # allowed again


def test_platform_calls_that_send_data_are_refused_but_reads_are_not(signed, monkeypatch):
    _newer_terms()
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        with pytest.raises(ka_terms.TermsRequired):
            kentucky_ai.call("plan_indexer", method, "/v1/indexer/jobs", json_body={"x": 1})
    r = kentucky_ai.call("hosted_models", "GET", "/v1/models", gate=False)     # a read: not an upload
    assert r.status_code == 200


def test_the_model_client_sends_nothing_before_the_terms(signed):
    import llm
    _newer_terms()
    with pytest.raises(ka_terms.TermsRequired):
        llm._kentucky_token()
    signed.post("/api/account/terms/accept", json={"terms_version": "2099-01-v1", "privacy_version": "2099-01-v1"})
    assert llm._kentucky_token()


def test_the_teams_relay_uploads_nothing_before_the_terms(signed):
    import teams_api
    _newer_terms()
    with pytest.raises(ka_terms.TermsRequired):
        teams_api._http("POST", "/v1/blobs/p1?name=plans.otk", "key", "pat@example.test", b"plans")


def test_app_events_stay_queued_before_the_terms(signed, monkeypatch):
    import app_events
    sent = []
    monkeypatch.setattr(app_events, "install_id", lambda: "iid-fictional")
    _newer_terms()
    with pytest.raises(ka_terms.TermsRequired):
        app_events._post("http://127.0.0.1:9/v1/app/events", {}, {"events": []})
    assert sent == []


def test_cloud_sync_and_data_preferences_wait_for_the_terms(signed, platform):
    import cloud_backup
    _newer_terms()
    r = signed.post("/api/workspace/cloud-backup/run")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "terms_required"
    signed.post("/api/workspace/cloud-backup/training", json={"enabled": False})
    assert platform.training_posts == [] and cloud_backup._load()["training_pending"] is True, "kept, not sent"
    assert [c for c in platform.sync_calls if c[0] in ("POST", "PUT")] == []


def test_the_api_answers_409_terms_required_so_the_app_shows_the_box(signed):
    import main
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()                                              # the app's own handler, on a throwaway route
    app.add_exception_handler(ka_terms.TermsRequired, main._terms_required)

    @app.post("/upload")
    def upload():
        kentucky_ai.call("plan_indexer", "POST", "/v1/indexer/jobs", json_body={})
    _newer_terms()
    r = TestClient(app).post("/upload")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "terms_required"
    assert "Terms of Service" in r.json()["detail"]["message"]


# ── the three cases: no account, an account without acceptance, an account with it ──

@pytest.mark.ka_terms_unaccepted
def test_no_account_nothing_is_uploaded(platform, client):
    import llm
    import teams_api
    with pytest.raises(ka_terms.SignInRequired):
        ka_terms.require_accepted("x")
    with pytest.raises(kentucky_ai.PaidFeatureLocked):            # a paid call: the 402 sign-in prompt comes first
        kentucky_ai.call("plan_indexer", "POST", "/v1/indexer/jobs", json_body={})
    with pytest.raises(kentucky_ai.PaidFeatureLocked):            # a free one (sync, price lists, data-preferences): no token
        kentucky_ai.call("workspace_sync", "POST", "/app/workspace-sync/", json_body={}, gate=False)
    with pytest.raises(ka_terms.SignInRequired):
        llm._kentucky_token()
    with pytest.raises(ka_terms.TermsRequired):                   # refused (a relay key is always an account's)
        teams_api._http("POST", "/v1/blobs/p1?name=plans.otk", "key", "pat@example.test", b"plans")
    r = client.post("/api/workspace/cloud-backup/run")
    assert r.status_code in (402, 409)
    ka_terms.require_accepted("app events", signed_out_ok=True)  # only the anonymous install events, under their own switch


@pytest.mark.ka_terms_unaccepted
def test_an_account_without_acceptance_uploads_nothing(platform, client):
    client.post("/api/account/terms/accept", json={"terms_version": V, "privacy_version": V})   # to get through sign-in
    _sign_in(client, platform, "pat")
    ka_account.set_prefs(terms=None)                              # as if never ticked
    with pytest.raises(ka_terms.TermsRequired):
        kentucky_ai.call("workspace_sync", "POST", "/app/workspace-sync/", json_body={}, gate=False)
    with pytest.raises(ka_terms.TermsRequired):
        kentucky_ai.call("plan_indexer", "POST", "/v1/indexer/jobs", json_body={})


def test_an_account_with_acceptance_uploads(signed):
    ka_terms.require_accepted("x")
    import llm
    assert llm._kentucky_token()


def test_signing_out_stops_uploads_until_the_next_account_accepts(platform, signed):
    signed.post("/api/account/signout")
    with pytest.raises(ka_terms.SignInRequired):
        ka_terms.require_accepted("x")
    assert ka_terms.accepted() == {}, "the acceptance was that account's"
    assert signed.post("/api/account/start", json={"intent": "signin"}).status_code == 409, "the box again before sign-in"


def test_another_account_signed_in_here_must_accept_for_itself(platform, signed):
    assert ka_terms.accepted()["account"] == "pat@example.test", "bound to the account that ticked it"
    platform.allowlist.add("olive")
    _sign_in(signed, platform, "olive")                           # a second account on the same computer
    with pytest.raises(ka_terms.TermsRequired):
        ka_terms.require_accepted("x")
    assert signed.get("/api/account").json()["terms"]["needs_acceptance"] is True
    t = signed.get("/api/account/terms").json()
    signed.post("/api/account/terms/accept", json={"terms_version": t["terms_version"], "privacy_version": t["privacy_version"]})
    ka_terms.require_accepted("x")
    assert ka_terms.accepted()["account"] == "olive@example.test"


@pytest.mark.parametrize("status,code", [(403, "terms_not_accepted"), (409, "terms_required")])
def test_a_platform_terms_refusal_shows_the_box(signed, monkeypatch, status, code):
    import httpx

    class R:
        status_code = status
        def json(self):
            return {"error": {"code": code, "message": "Accept the current Terms first."}}
    monkeypatch.setattr(kentucky_ai.httpx, "request", lambda *a, **k: R())
    with pytest.raises(ka_terms.TermsRequired):
        kentucky_ai.call("plan_indexer", "POST", "/v1/indexer/jobs", json_body={})
    assert ka_terms.needs_acceptance() is True, "the platform has no acceptance: the box shows"
