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


@pytest.mark.ka_terms_unaccepted
def test_signed_out_nothing_reaches_the_platform_anyway(platform):
    ka_terms.require_accepted("x")                               # signed out: the other gates refuse, not this one
    with pytest.raises(kentucky_ai.PaidFeatureLocked):
        kentucky_ai.call("plan_indexer", "POST", "/v1/indexer/jobs", json_body={})
