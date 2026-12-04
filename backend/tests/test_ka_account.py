"""Signing the local app in to Kentucky AI (ka_account.py): the loopback PKCE flow against a fake platform, refresh
rotation, reuse refusal, the beta allowlist, sign-out, offline tolerance, the account token in kentucky_link, the
Marketplace view and the Assistant running on the account or on an OpenAI-compatible endpoint."""
import json
import time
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
    monkeypatch.delenv("KENTUCKY_AI_API_KEY", raising=False)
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
    import main     # imported as hosted (module-level boot checks); local mode is read per request
    monkeypatch.setenv("OTP_LOCAL", "1")
    return TestClient(main.app, base_url="http://127.0.0.1:8765")


def _sign_in(c, p, user="pat"):
    url = c.post("/api/account/start", json={"intent": "signin"}).json()["authorize_url"]
    back = urllib.parse.urlsplit(p.approve(url, user))
    assert back.netloc == "127.0.0.1:8765" and back.path == "/auth/callback"
    return c.get(f"/auth/callback?{back.query}")


def _expire_access():
    store = ka_account.token_store()
    record = store.load()
    record["access_expires_at"] = time.time() - 1
    store.save(record)


def test_pkce_loopback_sign_in_stores_tokens_encrypted_and_never_returns_them(platform, client):
    first = client.get("/api/account").json()
    assert first["state"] == "signed_out" and first["first_run"] is True
    url = client.post("/api/account/start", json={"intent": "signin"}).json()["authorize_url"]
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert url.startswith(platform.base + "/oauth/authorize/")
    assert q["client_id"] == "opentakeoff" and q["code_challenge_method"] == "S256" and len(q["code_challenge"]) == 43
    assert q["redirect_uri"] == "http://127.0.0.1:8765/auth/callback" and set(q["scope"].split()) == {"openid", "profile", "org", "marketplace", "api"}
    assert "code_verifier" not in q
    page = client.get("/auth/callback?" + urllib.parse.urlsplit(platform.approve(url)).query)
    assert page.status_code == 200 and "Signed in as Pat Estimator" in page.text
    view = client.get("/api/account").json()
    assert view["state"] == "signed_in" and view["profile"]["company"] == "Fictional Floors LLC" and view["first_run"] is False
    assert view["profile"]["can_add_paid"] is False and view["profile"]["owner_name"] == "Olive Owner"
    assert view["profile"]["role"] == "member" and view["profile"]["email_verified"] is True
    record = ka_account.token_store().load()
    sealed = ka_account.token_store().path.read_bytes()
    assert record["refresh_token"].encode() not in sealed and record["access_token"].encode() not in sealed
    for body in (view, client.get("/api/marketplace").json()):
        text = str(body)
        assert record["refresh_token"] not in text and record["access_token"] not in text
    # the state is single use: replaying the callback is refused
    assert client.get("/auth/callback?" + urllib.parse.urlsplit(platform.approve(url)).query).status_code == 400


def test_create_account_asks_for_the_sign_up_page(platform, client):
    url = client.post("/api/account/start", json={"intent": "create"}).json()["authorize_url"]
    assert dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))["prompt"] == "create"


def test_a_wrong_verifier_or_forged_state_is_refused(platform, client):
    url = client.post("/api/account/start", json={}).json()["authorize_url"]
    back = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(platform.approve(url)).query))
    assert client.get(f"/auth/callback?code={back['code']}&state=forged").status_code == 400
    state = back["state"]
    ka_account._pending[state]["verifier"] = "not-the-verifier"
    r = client.get(f"/auth/callback?code={back['code']}&state={state}")
    assert r.status_code == 400 and "PKCE" in r.text
    assert client.get("/api/account").json()["state"] == "signed_out"


def test_refresh_rotates_and_a_reused_refresh_token_signs_out(platform, client):
    _sign_in(client, platform)
    old = ka_account.token_store().load()["refresh_token"]
    _expire_access()
    token = ka_account.access_token()
    new = ka_account.token_store().load()["refresh_token"]
    assert token.startswith("at_") and new != old and platform.refresh[old]["used"] is True
    # someone replays the old refresh token: the platform kills the family; our next refresh is refused -> signed out
    assert platform.token({"grant_type": "refresh_token", "refresh_token": old, "client_id": "opentakeoff"})[0] == 400
    _expire_access()
    with pytest.raises(ka_account.AccountError) as e:
        ka_account.access_token()
    assert e.value.code == "session_ended"
    view = client.get("/api/account").json()
    assert view["state"] == "signed_out" and view["reason"] == "session_ended" and view["last_name"] == "Pat Estimator"
    assert ka_account.token_store().load() is None


def test_concurrent_refreshes_spend_the_refresh_token_once(platform, client):
    import threading
    _sign_in(client, platform)
    _expire_access()
    results, errors = [], []

    def go():
        try:
            results.append(ka_account.access_token())
        except Exception as error:  # noqa: BLE001
            errors.append(error)
    threads = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and len(set(results)) == 1
    assert sum(1 for c in platform.token_calls if c["grant_type"] == "refresh_token") == 1


def test_beta_allowlist_refusal_reads_as_cant_use_the_app_yet(platform, client):
    page = _sign_in(client, platform, user="olive")      # olive is not on the fake's beta list
    assert page.status_code == 400 and "can't use this app yet" in page.text and "private beta" in page.text
    view = client.get("/api/account").json()
    assert view["state"] == "not_allowed" and "private beta" in view["message"]
    # removed from the list after signing in: the next refresh is refused the same way
    platform.allowlist.add("olive")
    _sign_in(client, platform, user="olive")
    platform.allowlist.discard("olive")
    _expire_access()
    assert client.get("/api/account?refresh=true").json()["state"] == "not_allowed"


def test_sign_out_revokes_and_forgets(platform, client):
    _sign_in(client, platform)
    rt = ka_account.token_store().load()["refresh_token"]
    view = client.post("/api/account/signout").json()
    assert view["state"] == "signed_out" and view["first_run"] is False
    assert platform.revoked and rt not in platform.refresh and ka_account.token_store().load() is None
    assert client.get("/api/marketplace").json()["extensions"][0]["on"] is False


def test_offline_keeps_the_last_profile_and_extensions(platform, client, monkeypatch):
    _sign_in(client, platform)
    assert client.post("/api/kentucky/refresh").json()["plan_indexer"] is True
    monkeypatch.setenv("KENTUCKY_AI_URL", "http://127.0.0.1:9")      # nothing listens: unreachable
    ka_account._discovery.clear()
    kentucky_link.forget()
    _expire_access()
    view = client.get("/api/account?refresh=true").json()
    assert view["state"] == "offline" and view["profile"]["name"] == "Pat Estimator"
    link = client.get("/api/kentucky/extensions").json()
    assert link["plan_indexer"] is True and link["offline"] is True
    assert ka_account.token_store().load() is not None          # still signed in: nothing was refused
    monkeypatch.setenv("KENTUCKY_AI_URL", platform.base)
    ka_account._discovery.clear()
    assert client.get("/api/account?refresh=true").json()["state"] == "signed_in"


def test_kentucky_link_uses_only_the_account_token(platform, client, monkeypatch):
    monkeypatch.setenv("KENTUCKY_AI_API_KEY", "ka_" + "e" * 30)      # a key in the environment is never used
    assert kentucky_link.credential() == ("", "") and kentucky_link.view()["connected"] is False
    _sign_in(client, platform)
    kentucky_link.forget()
    v = client.get("/api/kentucky/extensions").json()
    assert v["source"] == "account" and v["plan_indexer"] is True and v["teams"]["seats"] == 3
    # an add on the platform shows on the next focus refresh, no five-minute wait
    platform.extensions.pop("plan-indexer")
    kentucky_link._last_force = 0
    assert client.post("/api/kentucky/refresh").json()["plan_indexer"] is False


def test_marketplace_prices_added_extensions_from_the_platform_catalogue(platform, client):
    """Cloud Backup and Mail ingestion are not in the app's own list: their price comes from the platform's /v1/models row
    (``price_month_usd`` a monthly fee, ``price_per_message_usd`` per message), not "" (app e2e 2026-11-25)."""
    _sign_in(client, platform)
    platform.extensions["cloud-backup"] = {"name": "Cloud Backup", "price_month_usd": "4.00", "storage": {"state": "active"}}
    platform.extensions["mail-ingestion"] = {"name": "Mail ingestion", "price_per_message_usd": "0.02",
                                             "usage": {"period": "2026-11", "messages": 3, "charge_usd": "0.060000"}}
    kentucky_link._last_force = 0
    client.post("/api/kentucky/refresh")
    prices = {e["id"]: e["price"] for e in client.get("/api/marketplace").json()["extensions"]}
    assert prices["cloud-backup"] == "$4 / month" and prices["mail-ingestion"] == "$0.02 per message", prices
    platform.extensions["mail-ingestion"]["price_per_message_usd"] = "0.015"   # read from the catalogue, never a fixed string
    kentucky_link._last_force = 0
    client.post("/api/kentucky/refresh")
    prices = {e["id"]: e["price"] for e in client.get("/api/marketplace").json()["extensions"]}
    assert prices["mail-ingestion"] == "$0.015 per message"


def test_marketplace_signed_out_shows_prices_signed_in_shows_the_stack(platform, client, monkeypatch):
    import hosted_workspace
    monkeypatch.setattr(hosted_workspace, "enabled", lambda: True)   # Teams is listed in a hosted workspace only
    out = client.get("/api/marketplace").json()
    assert out["account"]["state"] == "signed_out" and out["can_add"] is False
    prices = {e["id"]: e["price"] for e in out["extensions"]}
    assert prices == {"plan-indexer": "5¢ a drawing page, 3¢ a spec page, $2 minimum per upload", "teams": "$10 a seat a month"}
    _sign_in(client, platform)
    m = client.get("/api/marketplace").json()
    pi = next(e for e in m["extensions"] if e["id"] == "plan-indexer")
    teams = next(e for e in m["extensions"] if e["id"] == "teams")
    assert pi["on"] and pi["pages_used"] == 1240 and teams["seats"] == 3
    models = {x["id"]: x for x in m["models"]}
    assert models["floor-rooms-v3"]["powers"][0].startswith("Floor takeoff")
    assert models["floor-rooms-v3"]["path"] == "/ka/models/42/" and models["claude-sonnet-5-5"]["path"] == "/ka/models/hosted/claude-sonnet-5-5/"
    assert m["can_add"] is False and m["ask_owner"] == "Ask Olive Owner to add this."
    assert m["assistant"]["provider"] == "kentucky"


def test_outside_a_hosted_workspace_the_marketplace_does_not_offer_teams(platform, client):
    """Teams is offered in hosted workspaces. The app on someone's own computer (hosted_workspace.enabled()
    False, the default) lists no Teams, signed out or signed in, even on an account that has it; the account still says it has it."""
    out = client.get("/api/marketplace").json()
    assert [e["id"] for e in out["extensions"]] == ["plan-indexer"]
    _sign_in(client, platform)
    m = client.get("/api/marketplace").json()
    assert "teams" not in {e["id"] for e in m["extensions"]} and "plan-indexer" in {e["id"] for e in m["extensions"]}
    assert client.get("/api/auth/config").json()["hosted_workspace"] is False


def test_any_extension_the_company_added_shows_in_the_stack_even_one_this_app_does_not_know(platform, client, monkeypatch):
    # owner 2026-11-24: anything added in the Marketplace, now or later, shows up in the app ready, with no app update
    import hosted_workspace
    import kentucky_link
    monkeypatch.setattr(hosted_workspace, "enabled", lambda: True)
    _sign_in(client, platform)
    real = kentucky_link.rows
    monkeypatch.setattr(kentucky_link, "rows", lambda: real() + [
        {"id": "cloud-backup", "object": "model", "kind": "extension", "name": "Cloud Backup", "page_url": "/ka/extensions/cloud-backup/"},
        {"id": "estimating-plus", "object": "model", "kind": "extension", "name": "Estimating Plus", "description": "A future add-on."}])
    m = client.get("/api/marketplace").json()
    ext = {e["id"]: e for e in m["extensions"]}
    assert ext["cloud-backup"]["on"] and ext["cloud-backup"]["name"] == "Cloud Backup" and ext["cloud-backup"]["path"] == "/ka/extensions/cloud-backup/"
    assert ext["estimating-plus"]["on"] and ext["estimating-plus"]["what"] == "A future add-on."
    assert {"plan-indexer", "teams"} <= set(ext)
    assert not any(x["id"] in ("cloud-backup", "estimating-plus") for x in m["models"]), "an extension is not listed as a model"


def test_web_link_opens_the_platform_or_says_ask_the_owner(platform, client):
    _sign_in(client, platform)
    r = client.post("/api/account/web-link", json={"next": "/ka/extensions/plan-indexer/"})
    assert r.status_code == 403 and r.json()["detail"] == {"code": "ask_owner", "message": "Ask Olive Owner to add this."}
    ok = client.post("/api/account/web-link", json={"next": "/ka/models/"})
    assert ok.status_code == 200 and ok.json()["url"].startswith(platform.base + "/user/app-sign-in/")
    assert client.post("/api/account/web-link", json={"next": "//evil.example/"}).status_code == 400
    # the same rule as /api/portal/open (ka_account.valid_portal_path): only /ka/ pages, nothing that climbs out of it
    for bad in ("/ka/../admin/", "/ka/%2e%2e/admin/", "/ka//evil.test/", "/ka/x\r\nSet-Cookie: a=b", "/admin/", "/user/settings/", "/kaboom/"):
        assert client.post("/api/account/web-link", json={"next": bad}).status_code == 400, bad


def test_continue_without_an_account(platform, client):
    view = client.post("/api/account/skip").json()
    assert view["first_run"] is False and view["skipped"] is True and view["state"] == "signed_out"


# ── every in-app AI task runs through Kentucky AI; the app takes no user AI key ──────────────────────────────────


PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="


def test_extraction_runs_on_the_signed_in_account_with_the_tasks_model_and_images(platform, client):
    import claude
    import llm
    assert claude.is_configured() is False and claude.get_client() is None      # local, signed out, no key: no AI
    extract_model = llm.route(llm.Task.EXTRACT)[1]       # what the call sends (llm._ROUTES, read at import)
    platform.models.append({"id": extract_model, "kind": "llm", "name": "Extraction model"})
    _sign_in(client, platform)
    llm._kentucky_client.cache_clear()
    assert claude.account_choice() == "kentucky" and claude.is_configured() is True
    reply = llm.complete(llm.Task.EXTRACT, system="Read the title block.", max_tokens=200, messages=[{"role": "user", "content": [
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": PNG}},
        {"type": "text", "text": "What is the sheet number?"}]}])
    assert reply.content[-1].text == "fictional reply"
    sent = platform.chat_requests[-1]
    assert sent["model"] == extract_model and sent["stream"] is True        # the task's own model, on the account
    user = sent["messages"][-1]["content"]
    assert user[0]["type"] == "image_url" and user[0]["image_url"]["url"].startswith("data:image/png;base64,")
    assert ka_account.token_store().load()["access_token"] not in json.dumps(platform.chat_requests)


def test_assistant_runs_on_the_account_with_no_key(platform, client):
    import llm
    from agent_runtime import provider_settings
    assert llm.assistant_configured() is False and llm.assistant_client() is None
    _sign_in(client, platform)
    llm._kentucky_client.cache_clear()
    assert provider_settings.selection()["provider"] == "kentucky"
    c = llm.assistant_client()
    assert c.provider == "kentucky" and c.base_url == platform.base + "/api/ka/v1" and llm.assistant_configured()
    # only the model, chosen from the company's Marketplace LLMs, is a setting
    r = client.put("/api/settings/assistant-provider", json={"provider": "kentucky", "model": "claude-sonnet-5-5"})
    assert r.status_code == 200 and r.json()["model"] == "claude-sonnet-5-5" and r.json()["kentucky"]["source"] == "account"


def test_every_ai_task_routes_to_the_account_even_with_an_old_anthropic_key_and_choice(platform, client):
    import claude
    import config
    import llm
    from agent_runtime import provider_settings
    secrets_dir = config.WORKSPACE_DIR / "secrets"
    secrets_dir.mkdir(parents=True, exist_ok=True)
    for name in ("anthropic_key.enc", "cerebras_key.enc"):                   # files an older version saved
        (secrets_dir / name).write_bytes(b"sealed-by-an-older-version")
    provider_settings._path().write_text('{"version": 1, "provider": "anthropic"}')
    assert claude.is_configured() is False                     # signed out: the old key runs nothing
    assert claude.no_ai_message().startswith("Sign in to Kentucky AI to use AI features.")
    _sign_in(client, platform)
    llm._kentucky_client.cache_clear()
    assert provider_settings.selection()["provider"] == "kentucky" and claude.account_choice() == "kentucky"
    for task in llm.Task:
        if task == llm.Task.QUESTION:
            continue                                            # the hosted gateway's tier only
        provider, model = llm.route(task)
        client_for = llm.assistant_client() if task == llm.Task.ASSISTANT else claude.get_client()
        assert client_for.provider == "kentucky", task
    removed = provider_settings.clear_legacy_ai_keys()
    assert set(removed) == {"anthropic", "cerebras", "provider_choice"}
    assert not (secrets_dir / "anthropic_key.enc").exists() and not (secrets_dir / "cerebras_key.enc").exists()


def test_the_app_takes_no_ai_key_and_has_no_endpoint_routes(platform, client):
    assert client.put("/api/settings/ai-key", json={"key": "x" * 40}).status_code in (404, 405)   # no such route
    for body in ({"provider": "anthropic"}, {"provider": "cerebras", "key": "fictional-cerebras-key-1234"},
                 {"provider": "kentucky", "key": "fictional-key-1234567890"}):
        assert client.put("/api/settings/assistant-provider", json=body).status_code == 409, body
    for body in ({"provider": "openai_compatible", "base_url": "http://127.0.0.1:11434/v1"}, {"provider": "subscription"}):
        assert client.put("/api/settings/assistant-provider", json=body).status_code in (409, 422), body
    assert client.post("/api/settings/assistant-provider/probe", json={"base_url": "http://127.0.0.1:11434/v1"}).status_code in (404, 405)
    assert client.delete("/api/settings/assistant-provider/endpoint-key").status_code in (404, 405)
    status = client.get("/api/settings/assistant-provider").json()
    assert status["label"] == "Kentucky AI" and status["configured"] is False


def test_the_app_takes_no_api_key_at_all(platform, client, monkeypatch):
    """The sign-in token is the app's only credential: no pasted key, no key from the environment."""
    import claude
    monkeypatch.setenv("KENTUCKY_AI_API_KEY", platform._issue("pat", "env-family")["access_token"])
    assert claude.is_configured() is False and claude.get_client() is None
    paths = {getattr(r, "path", "") for r in client.app.routes}
    assert not any(p.startswith(("/api/settings/kentucky-key", "/api/settings/ai-key", "/api/ka/key")) for p in paths)
    assert client.put("/api/settings/kentucky-key", json={"key": "ka_" + "k" * 30}).status_code in (404, 405)


def test_signed_out_ai_says_sign_in(platform, client):
    import llm
    import main
    with pytest.raises(RuntimeError, match="Sign in to Kentucky AI to use AI features"):
        llm.complete(llm.Task.EXTRACT, system="s", max_tokens=50, messages=[{"role": "user", "content": "hi"}])
    assert main._ai_unavailable_message().startswith("Sign in to Kentucky AI to use AI features.")


def test_a_task_model_not_in_my_models_uses_the_chosen_model(platform, client):
    """The platform takes only slugs in My models: a task's own model id it lacks falls back to the chosen model."""
    import llm
    _sign_in(client, platform)
    llm._kentucky_client.cache_clear()
    reply = llm.complete(llm.Task.SUMMARIZE, system="s", max_tokens=50, messages=[{"role": "user", "content": "hi"}],
                         _model="claude-not-on-this-account")
    assert reply.content[-1].text == "fictional reply" and platform.chat_requests[-1]["model"] == "claude-sonnet-5-5"


def test_pdfs_go_as_file_parts_and_tools_in_the_openai_shape(platform, client):
    import base64
    import claude
    import llm
    _sign_in(client, platform)
    llm._kentucky_client.cache_clear()
    c = claude.get_client()
    pdf = base64.b64encode(b"%PDF-1.7 fictional").decode()
    payload = c.messages.payload({"model": "claude-sonnet-5-5", "max_tokens": 100, "system": "s",
                                  "tools": [{"name": "read", "description": "d", "input_schema": {"type": "object", "properties": {}}}],
                                  "messages": [{"role": "user", "content": [
                                      {"type": "document", "title": "A-101.pdf", "source": {"type": "base64", "media_type": "application/pdf", "data": pdf}},
                                      {"type": "text", "text": "List the rooms."}]}]})
    part = payload["messages"][-1]["content"][0]
    assert part == {"type": "file", "file": {"filename": "A-101.pdf", "file_data": f"data:application/pdf;base64,{pdf}"}}
    assert payload["tools"][0]["type"] == "function" and payload["tools"][0]["function"]["name"] == "read"
    assert payload["max_tokens"] == 100 and payload["model"] == "claude-sonnet-5-5"


def test_model_rows_page_url_and_source_win_over_the_fallbacks(platform, client):
    import ka_account_api as api
    base = platform.base
    assert api._model_path({"id": "x", "page_url": f"{base}/ka/models/7/"}) == "/ka/models/7/"
    assert api._model_path({"id": "x", "page_url": "/ka/models/hosted/x/"}) == "/ka/models/hosted/x/"
    assert api._model_path({"id": "x", "page_url": "https://evil.example/ka/models/7/", "model_id": 9}) == "/ka/models/9/"
    assert api._model_path({"id": "slug-1", "source": "hosted", "model_id": 9}) == "/ka/models/hosted/slug-1/"
    assert api._model_path({"id": "slug-1", "model_id": "12"}) == "/ka/models/12/"


def test_extension_rows_are_not_models_and_carry_their_page(platform, client, monkeypatch):
    import hosted_workspace
    monkeypatch.setattr(hosted_workspace, "enabled", lambda: True)
    _sign_in(client, platform)
    m = client.get("/api/marketplace").json()
    assert {x["id"] for x in m["models"]} == {"claude-sonnet-5-5", "floor-rooms-v3"}       # no extension listed as a model
    assert {x["id"]: x["path"] for x in m["extensions"]} == {"plan-indexer": "/ka/extensions/plan-indexer/", "teams": "/ka/extensions/teams/",
                                                                 "mail-ingestion": "/ka/extensions/mail-ingestion/"}
    assert {x["id"]: x["own"] for x in m["models"]} == {"claude-sonnet-5-5": False, "floor-rooms-v3": True}


def test_naming_the_next_user_does_not_put_them_on_the_beta_list(platform, client):
    """The fake's /__test/user hook only chooses who signs in; ?allow=1 is what adds them to the beta list. A user off
    the list is refused by the app (e2e/account-marketplace.mjs step 6: Olive, the owner, is not on it)."""
    import urllib.request
    said = json.loads(urllib.request.urlopen(platform.base + "/__test/user?name=olive").read())
    assert said == {"user": "olive", "allowed": False}
    page = _sign_in(client, platform, user=None)
    assert page.status_code == 400 and "can't use this app yet" in page.text
    assert client.get("/api/account").json()["state"] == "not_allowed"
    assert ka_account.token_store().load() is None
    said = json.loads(urllib.request.urlopen(platform.base + "/__test/user?name=olive&allow=1").read())
    assert said == {"user": "olive", "allowed": True}
    assert _sign_in(client, platform, user=None).status_code == 200
    assert client.get("/api/account").json()["profile"]["role"] == "owner"


def test_plain_questions_and_openrouter_models_reach_chat_completions_with_their_own_model(platform, client):
    """Task.QUESTION (gpt-oss) and an OpenRouter-named Assistant model go to /api/ka/v1/chat/completions like every
    model: the platform serves no /v1/models/cerebras/v1 or /v1/models/openrouter/v1."""
    import claude
    import llm
    for model in (claude.MODEL_QUESTION, *claude.OPENROUTER_MODELS):
        platform.models.append({"id": model, "kind": "llm", "name": model})
    _sign_in(client, platform)
    llm._kentucky_client.cache_clear()
    assert llm.route(llm.Task.QUESTION) == ("kentucky", claude.MODEL_QUESTION)
    reply = llm.complete(llm.Task.QUESTION, system="Answer briefly.", max_tokens=50,
                         messages=[{"role": "user", "content": "How many rooms are on A101?"}])
    assert reply.content[-1].text == "fictional reply"
    assert platform.chat_requests[-1]["model"] == claude.MODEL_QUESTION
    model = claude.OPENROUTER_MODELS[0]
    assert client.put("/api/settings/assistant-provider", json={"provider": "kentucky", "model": model}).status_code == 200
    llm._kentucky_client.cache_clear()
    assert llm.route(llm.Task.ASSISTANT) == ("kentucky", model)
    llm.complete(llm.Task.ASSISTANT, system="Answer briefly.", max_tokens=50, messages=[{"role": "user", "content": "Hi"}])
    assert platform.chat_requests[-1]["model"] == model
    assert len(platform.chat_requests) == 2


def test_no_per_family_model_routes_anywhere():
    """The platform serves /api/ka/v1/chat/completions and /api/ka/v1/messages only: no app code builds a per-family
    route (the old {platform}/api/ka/v1/models/cerebras/v1 and /models/openrouter/v1)."""
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2]
    hits = []
    for folder, pattern in (("backend", "*.py"), ("frontend/src", "*.js*"), ("mcp/app", "*.js")):
        for f in (root / folder).rglob(pattern):
            if "tests" in f.parts or "node_modules" in f.parts:
                continue
            text = f.read_text(errors="ignore")
            hits += [f"{f.relative_to(root)}: {n}" for n in ("/models/cerebras", "/models/openrouter", "/cerebras/v1",
                                                              "/openrouter/v1", "/models/anthropic", '}/anthropic"') if n in text]
    assert hits == []
def test_sign_in_remembers_the_page_to_return_to(platform, client):
    """Signing in from a portal page comes back to it: the callback page's link is the in-app path the sign-in started from
    (never a URL), and a bad one is dropped."""
    back = "/marketplace?next=%2Fka%2Fmodels%2F"
    url = client.post("/api/account/start", json={"intent": "signin", "next": back}).json()["authorize_url"]
    state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))["state"]
    assert ka_account._pending[state]["next"] == back
    page = client.get("/auth/callback?" + urllib.parse.urlsplit(platform.approve(url)).query)
    assert page.status_code == 200 and 'href="/marketplace?next=%2Fka%2Fmodels%2F"' in page.text
    for bad in ("https://evil.example/", "//evil.example", "javascript:alert(1)", "/ok\nSet-Cookie: x", "/a\\b"):
        assert ka_account._safe_next(bad) == "", bad
    plain = client.post("/api/account/start", json={"intent": "signin"}).json()["authorize_url"]
    again = client.get("/auth/callback?" + urllib.parse.urlsplit(platform.approve(plain)).query)
    assert 'href="/"' in again.text, "no next: the app's home"


def test_sign_in_is_required_when_the_app_opens(platform, client, monkeypatch):
    # owner 2026-11-21: "sign-in is required when the app opens" — no "continue without an account"
    monkeypatch.setenv("OTP_REQUIRE_SIGN_IN", "1")
    view = client.get("/api/account").json()
    assert view["required"] is True and view["state"] == "signed_out"
    r = client.post("/api/account/skip")
    assert r.status_code == 409 and "Kentucky AI account" in r.json()["detail"]
    _sign_in(client, platform)
    assert client.get("/api/account").json()["state"] == "signed_in"
    monkeypatch.setenv("OTP_REQUIRE_SIGN_IN", "0")   # a developer checkout / self-host without an account
    assert client.get("/api/account").json()["required"] is False
    assert client.post("/api/account/skip").status_code == 200


def test_the_desktop_app_requires_an_account_by_default(platform, client, monkeypatch):
    # founder 2026-12-04: "Okay lets start requiring an account": the desktop app (OTP_DESKTOP=1) keeps the welcome card
    # until it is signed in, with no skip; OTP_REQUIRE_SIGN_IN=0 stated still turns it off (e2e, a developer's shell)
    monkeypatch.delenv("OTP_REQUIRE_SIGN_IN", raising=False)
    monkeypatch.setenv("OTP_DESKTOP", "1")
    view = client.get("/api/account").json()
    assert view["required"] is True and view["state"] == "signed_out"
    assert client.post("/api/account/skip").status_code == 409
    for off in ("0", "no", "false", "off"):
        monkeypatch.setenv("OTP_REQUIRE_SIGN_IN", off)
        assert client.get("/api/account").json()["required"] is False, off
    monkeypatch.setenv("OTP_REQUIRE_SIGN_IN", "maybe")   # not a stated off: the desktop default holds
    assert client.get("/api/account").json()["required"] is True


def test_free_use_needs_no_account_outside_the_desktop_app(platform, client, monkeypatch):
    # a browser, developer checkout or self-hosted install (no OTP_DESKTOP): with OTP_REQUIRE_SIGN_IN unset the welcome
    # card is asked once and "Continue without an account" works; only a stated 1 keeps the gate
    monkeypatch.delenv("OTP_REQUIRE_SIGN_IN", raising=False)
    monkeypatch.delenv("OTP_DESKTOP", raising=False)
    view = client.get("/api/account").json()
    assert view["required"] is False and view["state"] == "signed_out" and view["first_run"] is True
    after = client.post("/api/account/skip")
    assert after.status_code == 200 and after.json()["first_run"] is False and after.json()["skipped"] is True
    for off in ("", "0", "no", "maybe"):
        monkeypatch.setenv("OTP_REQUIRE_SIGN_IN", off)
        assert client.get("/api/account").json()["required"] is False, off
    for on in ("1", "true", "on"):
        monkeypatch.setenv("OTP_REQUIRE_SIGN_IN", on)
        assert client.get("/api/account").json()["required"] is True, on


@pytest.mark.ka_signed_out_mcp
def test_mcp_account_gate_honours_sign_in_off(monkeypatch):
    """OTP_REQUIRE_SIGN_IN=0 (developer checkout, e2e, self-host) turns the app's sign-in off; the MCP gate follows it
    instead of refusing every agent call with "sign in" while the app itself asks for nothing."""
    import connectors
    import ka_account
    monkeypatch.setattr(ka_account, "signed_in", lambda: False)
    monkeypatch.setattr(ka_account, "available", lambda: True)
    monkeypatch.setenv("OTP_REQUIRE_SIGN_IN", "0")
    assert connectors.account_refusal() is None
    monkeypatch.setenv("OTP_REQUIRE_SIGN_IN", "1")
    assert connectors.account_refusal() == connectors.SIGN_IN


@pytest.mark.parametrize("status", [429, 408, 404, 409])
def test_a_refresh_answer_that_is_not_a_refusal_keeps_the_sign_in(platform, client, monkeypatch, status):
    """2026-12-03: an unrecognised answer to a refresh (a rate limit, a proxy's 408 or 404) ended the session and deleted the
    stored sign-in; the door model then read the person as signed out mid-takeoff. Only a refused refresh signs out."""
    _sign_in(client, platform)
    _expire_access()
    real = ka_account._http
    monkeypatch.setattr(ka_account, "_http", lambda method, url, **kw: (status, {"detail": "slow down"})
                        if url == ka_account.endpoints()["token_endpoint"] else real(method, url, **kw))
    with pytest.raises(ka_account.AccountError) as e:
        ka_account.access_token()
    assert e.value.code == "offline"
    assert ka_account.token_store().load()["refresh_token"]          # still signed in
    monkeypatch.setattr(ka_account, "_http", real)
    assert ka_account.access_token().startswith("at_")              # and the next refresh works
