"""An access token that expired before the app's own clock said so (15 minutes; a sleep, clock skew, a revoked family's
sibling): the platform answers 403 {"error": {"code": "unauthorized", "message": "Invalid or expired access token.
Refresh it..."}} (401 is accepted too). Every Kentucky AI client refreshes the token once and sends the call again: the
account calls (ka_account.authorized), the paid APIs (kentucky_ai.call: the Plan Indexer, served reading, Cloud Backup),
the model list (kentucky_link) and the AI's chat completions. Any other 403 (not on the beta list, forbidden) is the
platform's answer and never triggers a refresh.

The fake platform answers exactly that 403 for an expired token (tests/fake_ka_platform.py unauthorized)."""
import pytest

import ka_account
import kentucky_ai
import kentucky_link
from test_ka_account import _sign_in, client, platform  # noqa: F401  (the fake platform + a local app)


def _refreshes(p):
    return [c for c in p.token_calls if c.get("grant_type") == "refresh_token"]


def _expired_under_us(p):
    """The platform no longer takes the access tokens; the app's record still thinks its token has minutes left."""
    p.expire_access()
    record = ka_account.token_store().load()
    assert record["access_expires_at"] > __import__("time").time() + 60
    return record["access_token"]


@pytest.fixture
def signed_in(platform, client):  # noqa: F811
    assert _sign_in(client, platform).status_code == 200
    platform.request_log.clear()
    kentucky_link.forget()
    return platform


def _answers(p, path):
    return [s for m, pth, s in p.request_log if pth == path]


@pytest.mark.parametrize("expired_status", [403, 401])
def test_the_account_call_refreshes_once_and_succeeds(signed_in, expired_status):
    p = signed_in
    p.expired_status = expired_status
    old = _expired_under_us(p)
    before = len(_refreshes(p))
    status, body = ka_account.authorized("GET", "/app/me/")
    assert status == 200 and body
    assert _answers(p, "/api/ka/app/me/") == [expired_status, 200]
    assert len(_refreshes(p)) == before + 1
    assert ka_account.token_store().load()["access_token"] != old


def test_a_paid_api_call_refreshes_once_and_succeeds(signed_in):
    p = signed_in
    _expired_under_us(p)
    before = len(_refreshes(p))
    r = kentucky_ai.call("plan_indexer", "GET", "/v1/models", gate=False)
    assert r.status_code == 200
    assert _answers(p, "/api/ka/v1/models") == [403, 200]
    assert len(_refreshes(p)) == before + 1


def test_the_model_list_refreshes_once_and_succeeds(signed_in):
    p = signed_in
    _expired_under_us(p)
    before = len(_refreshes(p))
    view = kentucky_link.extensions(force=True)
    assert view["connected"] is True and view["error"] is None and "plan-indexer" in view["extensions"]
    assert _answers(p, "/api/ka/v1/models") == [403, 200]
    assert len(_refreshes(p)) == before + 1


def test_chat_completions_refresh_once_and_succeed(signed_in):
    import llm
    p = signed_in
    llm._kentucky_client.cache_clear()
    kentucky_link.extensions()          # the model list is fresh: the chat call is the first to meet the expired token
    p.request_log.clear()
    _expired_under_us(p)
    before = len(_refreshes(p))
    reply = llm.complete(llm.Task.SUMMARIZE, system="Answer briefly.", max_tokens=50, messages=[{"role": "user", "content": "Hi"}])
    assert reply.content[-1].text == "fictional reply"
    assert _answers(p, "/api/ka/v1/chat/completions") == [403, 200]
    assert len(_refreshes(p)) == before + 1


def test_another_403_is_the_platforms_answer_and_never_refreshes(signed_in):
    p = signed_in
    p.allowlist.discard("pat")                      # off the beta list: 403, but not "unauthorized"
    before = len(_refreshes(p))
    status, body = ka_account.authorized("GET", "/app/me/")
    assert status == 403 and "beta list" in str(body)
    with pytest.raises(kentucky_ai.PaidFeatureLocked):
        kentucky_ai.call("plan_indexer", "GET", "/v1/models", gate=False)
    assert len(_refreshes(p)) == before
    assert _answers(p, "/api/ka/app/me/") == [403] and _answers(p, "/api/ka/v1/models") == [403]


def test_the_rule(signed_in):
    assert ka_account.expired_token(401)
    assert ka_account.expired_token(403, {"error": {"code": "unauthorized", "message": "Invalid or expired access token."}})
    assert ka_account.expired_token(403, {"code": "unauthorized"})                 # the OpenAI SDK hands over the inner object
    for body in ({"error": {"code": "forbidden"}}, {"error": {"code": "cancel_not_allowed"}},
                 {"detail": "Your plan does not include this."}, {}, None, "unauthorized"):
        assert not ka_account.expired_token(403, body)
    assert not ka_account.expired_token(402, {"error": {"code": "unauthorized"}})


def test_the_floor_model_client_refreshes_on_an_expired_token(monkeypatch):
    import httpx

    import claude
    import floor_model
    tokens = iter(["at_old", "at_new"])
    current = {"t": next(tokens)}
    monkeypatch.setattr(kentucky_ai, "has", lambda feature: feature == "hosted_models")
    monkeypatch.setattr(claude, "hosted_url", lambda: "https://ka.example.test/api/ka/v1/models")
    monkeypatch.setattr(claude, "hosted_token", lambda: current["t"])
    monkeypatch.setattr(ka_account, "refreshed_token", lambda: current.update(t=next(tokens)) or current["t"])
    seen = []

    def platform(request):
        seen.append(request.headers["authorization"])
        if request.headers["authorization"] == "Bearer at_old":
            return httpx.Response(403, json={"error": {"code": "unauthorized", "message": "Invalid or expired access token."}})
        return httpx.Response(200, json={"id": "sh_1", "status": "done", "rooms": {"features": []}})
    out = floor_model.status("sh_1", transport=httpx.MockTransport(platform))
    assert out["status"] == "done" and seen == ["Bearer at_old", "Bearer at_new"]


def test_the_floor_model_panel_cache_key_survives_a_token_rotation(monkeypatch, tmp_path):
    """The key names the endpoint, not the credential: with the 15-minute token in it, a processed sheet looked new after
    every rotation (its job and rooms lost, the sheet offered for processing again)."""
    import claude
    import floor_model_cache as f
    monkeypatch.setattr(f.config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(kentucky_ai, "has", lambda feature: feature == "hosted_models")
    monkeypatch.setattr(claude, "hosted_url", lambda: "https://ka.example.test/api/ka/v1/models")
    monkeypatch.setattr(f, "source_context", lambda p, s, a: ({"source_hash": "fixture", "upp": .05, "rotation": 0}, 10))
    keys = set()
    for token in ("at_one", "at_two", "at_three"):
        monkeypatch.setattr(claude, "hosted_token", lambda token=token: token)
        keys.add(f.identity("p1", "plan.pdf#1", {})[0])
    assert len(keys) == 1


def test_the_teams_relay_http_refreshes_once_and_another_403_does_not(monkeypatch):
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from fastapi import HTTPException

    import teams_api
    import teams_sync
    seen = []

    class Relay(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):  # noqa: N802
            auth = self.headers.get("Authorization")
            seen.append((self.path, auth))
            if self.path == "/v1/forbidden":
                code, body = 403, {"error": {"code": "forbidden", "message": "Not a member of this team."}}
            elif auth == "Bearer at_old":
                code, body = 403, {"error": {"code": "unauthorized", "message": "Invalid or expired access token."}}
            else:
                code, body = 200, {"ok": True}
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Relay)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
        monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
        monkeypatch.setattr(teams_sync, "relay_url", lambda: f"ws://127.0.0.1:{srv.server_address[1]}")
        refreshed = []
        monkeypatch.setattr(teams_api, "_refreshed_key", lambda: refreshed.append(1) or "at_new")
        assert json.loads(teams_api._http("GET", "/v1/plans", "at_old", "pat@example.test")) == {"ok": True}
        assert seen == [("/v1/plans", "Bearer at_old"), ("/v1/plans", "Bearer at_new")] and refreshed == [1]
        with pytest.raises(HTTPException) as refused:
            teams_api._http("GET", "/v1/forbidden", "at_new", "pat@example.test")
        assert refused.value.status_code == 403 and refreshed == [1]          # never refreshed for that one
    finally:
        srv.shutdown()
        srv.server_close()


def test_the_portal_session_link_refreshes_once_and_opens(signed_in):
    """The portal pane's sign-in link (POST /api/ka/app/portal-session, portal-in-app) is an account call: an access token
    the platform no longer takes is refreshed once and the link is made, never "Kentucky AI answered 403"."""
    p = signed_in
    p.portal_session_on = True
    _expired_under_us(p)
    before = len(_refreshes(p))
    url = ka_account.web_link("/ka/models/")
    assert url.startswith(p.base + "/ka/sso/")
    assert _answers(p, "/api/ka/app/portal-session") == [403, 200]
    assert len(_refreshes(p)) == before + 1
