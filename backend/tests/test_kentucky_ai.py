"""Paid features through the Kentucky AI account (kentucky_ai.py over ka_account and kentucky_link): which features the
company has, who may add them (company.can_add_paid), the 402 locked state, and the paid call made with the account's
token. Runs against the fake platform (tests/fake_ka_platform.py); nothing leaves the test."""
import json
import urllib.parse

import pytest
from fastapi.testclient import TestClient

import ka_account
import kentucky_ai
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
    kentucky_ai.forget()
    yield p
    ka_account.reset_for_tests()
    kentucky_ai.forget()
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def client(monkeypatch):
    import main
    monkeypatch.setenv("OTP_LOCAL", "1")
    return TestClient(main.app, base_url="http://127.0.0.1:8765")


def _sign_in(c, p, user="pat"):
    url = c.post("/api/account/start", json={"intent": "signin"}).json()["authorize_url"]
    back = urllib.parse.urlsplit(p.approve(url, user))
    r = c.get(f"/auth/callback?{back.query}")
    assert r.status_code == 200, r.text
    c.get("/api/account", params={"refresh": "true"})
    kentucky_ai.forget()


def test_signed_out_every_paid_feature_is_locked(platform, client):
    v = kentucky_ai.view()
    assert v["signed_in"] is False and not any(v["features"].values())
    with pytest.raises(kentucky_ai.PaidFeatureLocked) as e:
        kentucky_ai.call("plan_indexer", "POST", "/v1/indexer/jobs")
    d = e.value.detail()
    assert d["code"] == "paid_feature_locked" and d["signed_in"] is False and d["title"] == "Sign in to Kentucky AI"
    r = client.get("/api/library/intake/in_fictional")           # importing a company's price lists is estimating: free
    assert r.status_code != 402 and "paid_feature_locked" not in r.text


def test_features_follow_the_companys_extensions_and_every_member_may_use_them(platform, client):
    _sign_in(client, platform, "pat")                               # a member: may use, may not add
    v = kentucky_ai.view()
    assert v["signed_in"] and v["features"]["plan_indexer"] and v["features"]["teams"] and v["features"]["hosted_models"]
    assert v["features"]["mail_ingestion"] and "company_inbox" not in v["features"]     # free: on unless the company removed it
    assert v["can_add_features"] is False and v["account"]["owner_name"] == "Olive Owner"
    with pytest.raises(kentucky_ai.PaidFeatureLocked) as e:
        kentucky_ai.require("cloud_backup")
    assert e.value.detail()["can_add_paid"] is False and e.value.detail()["add_url"].endswith("/ka/extensions/cloud-backup/")
    platform.extensions.pop("mail-ingestion")                       # removed in My models: the app stops reading mail with AI
    kentucky_ai.forget()
    assert kentucky_ai.view()["features"]["mail_ingestion"] is False
    platform.extensions["mail-ingestion"] = {}
    platform.extensions.pop("plan-indexer")
    kentucky_ai.forget()
    assert kentucky_ai.has("plan_indexer") is False


def test_the_owner_may_add_paid_features(platform, client):
    platform.allowlist.add("olive")
    _sign_in(client, platform, "olive")
    assert kentucky_ai.view()["can_add_features"] is True


def test_a_paid_call_carries_the_account_token(platform, client, monkeypatch):
    _sign_in(client, platform, "pat")
    seen = {}

    class R:
        status_code = 200

        def json(self):
            return {"ok": True}

    def request(method, url, json=None, content=None, headers=None, timeout=None):
        seen.update(method=method, url=url, auth=headers.get("Authorization", ""))
        return R()
    monkeypatch.setattr(kentucky_ai.httpx, "request", request)
    kentucky_ai.call("plan_indexer", "POST", "/v1/indexer/jobs", json_body={})
    assert seen["url"] == f"{platform.base}/api/ka/v1/indexer/jobs"
    assert seen["auth"].startswith("Bearer ") and seen["auth"] != "Bearer "


def test_no_key_route_exists():
    import main
    paths = {getattr(x, "path", "") for x in main.app.routes}
    assert not any(p.startswith(("/api/settings/ai-key", "/api/settings/kentucky-key", "/api/ka/key")) for p in paths)


def test_add_plan_indexer_url_is_the_platforms_own_page(monkeypatch):
    """Platform e2e 2026-11-24 (O9): /api/kentucky/extensions sent app.kentucky-ai.com as the place to add the Plan
    Indexer even when the app signed in to another platform. It is the page the platform's catalogue names for it (its
    /v1/models row's page_url), on the platform this app uses; before a row is seen, that platform's extension page."""
    import kentucky_link
    monkeypatch.setenv("KENTUCKY_AI_URL", "http://127.0.0.1:8080")
    monkeypatch.setattr(kentucky_link, "_rows_seen", [])
    assert kentucky_link.add_plan_indexer_url() == "http://127.0.0.1:8080/ka/extensions/plan-indexer/"
    monkeypatch.setattr(kentucky_link, "_rows_seen", [{"id": "plan-indexer", "page_url": "/ka/marketplace/plan-indexer/"}])
    assert kentucky_link.add_plan_indexer_url() == "http://127.0.0.1:8080/ka/marketplace/plan-indexer/"
    monkeypatch.setattr(kentucky_link, "_rows_seen", [{"id": "plan-indexer", "page_url": "https://elsewhere.invalid/x"}])
    assert kentucky_link.add_plan_indexer_url().startswith("http://127.0.0.1:8080/")   # never another host


def test_a_money_refusal_is_held_so_the_next_pages_do_not_ask_again(platform, client, monkeypatch):
    """A spending-limit / card refusal (402 payment_required, spend_limit) is said with the platform's words and code,
    and for REFUSAL_HOLD_S the next paid calls are refused here without a request (no 402 storm across a takeoff's
    pages); a sign-in by someone else, or the card working again, lets the next call ask."""
    _sign_in(client, platform, "pat")
    kentucky_ai.clear_refusals()
    sent = []

    class R:
        status_code = 402
        headers = {}

        def json(self):
            return {"error": {"code": "spend_limit", "message": "Monthly spending limit reached."}}

    def request(method, url, **k):
        sent.append(url)
        return R()
    monkeypatch.setattr(kentucky_ai.httpx, "request", request)
    for _ in range(3):
        with pytest.raises(kentucky_ai.PaidFeatureLocked) as e:
            kentucky_ai.call("plan_indexer", "POST", "/v1/indexer/jobs", json_body={})
        assert e.value.code == "spend_limit" and "spending limit" in e.value.message
        assert kentucky_ai.money_refusal(e.value)
    assert len([u for u in sent if "/v1/indexer/jobs" in u]) == 1
    kentucky_ai._REFUSED["plan_indexer"] = (kentucky_ai._REFUSED["plan_indexer"][0] - kentucky_ai.REFUSAL_HOLD_S, "", "spend_limit")
    with pytest.raises(kentucky_ai.PaidFeatureLocked):
        kentucky_ai.call("plan_indexer", "POST", "/v1/indexer/jobs", json_body={})   # the hold passed: asked again
    assert len([u for u in sent if "/v1/indexer/jobs" in u]) == 2
    import ka_account
    ka_account.forget_billing(person_changed=True)
    assert kentucky_ai._REFUSED == {}


def test_a_feature_refusal_is_not_held(platform, client, monkeypatch):
    """Only money is held: a 403 for a feature the company has not added asks again next time (it may have been added)."""
    _sign_in(client, platform, "pat")
    kentucky_ai.clear_refusals()

    class R:
        status_code = 403
        headers = {}

        def json(self):
            return {"error": {"code": "extension_required", "message": "Add the Plan Indexer."}}
    monkeypatch.setattr(kentucky_ai.httpx, "request", lambda *a, **k: R())
    with pytest.raises(kentucky_ai.PaidFeatureLocked):
        kentucky_ai.call("plan_indexer", "POST", "/v1/indexer/jobs", json_body={})
    assert kentucky_ai._REFUSED == {}


def test_a_model_run_forgets_the_cached_free_count(platform, client, monkeypatch):
    """QA 2026-12-15: the Run models pill said "2 left" after the platform said 1 left, and a reload read the same answer
    (GET /api/marketplace/billing without fresh is kept a minute). A model job submitted, polled or predicted forgets it."""
    _sign_in(client, platform, "pat")

    class R:
        status_code = 200

        def json(self):
            return {"ok": True}
    monkeypatch.setattr(kentucky_ai.httpx, "request", lambda *a, **k: R())
    for method, path, changes in (("POST", "/v1/models/kai-floors/jobs", True), ("GET", "/v1/models/kai-floors/jobs/j1", True),
                                  ("POST", "/v1/models/kai-hvac/predict", True), ("GET", "/v1/models", False),
                                  ("POST", "/v1/chat/completions", False)):
        monkeypatch.setattr(ka_account, "_billing", {"at": 123.0, "value": {"card_on_file": False,
                                                                            "starter": {"model_sheets": {"left": 2}}}})
        kentucky_ai.call("hosted_models", method, path, json_body={}, gate=False)
        assert (ka_account._billing["at"] == 0.0) is changes, path
        assert ka_account._billing["value"]["starter"]["model_sheets"]["left"] == 2   # kept to show until the platform answers
