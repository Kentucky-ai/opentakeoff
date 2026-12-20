"""After the person signs the app out, nothing signs it back in until they press Sign in (ka_account.sign_out, begin).

Bug: signed out from the account menu, then /marketplace opened: the page started a sign-in by itself, the platform
(still signed in in that browser) sent the code straight back, and within seconds /api/account read signed_in again, as
whoever the browser was signed in as. The sign-out holds now, also across a restart of the server: a sign-in that nobody
pressed is refused, and one begun before the sign-out can no longer finish."""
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


def _start(c, **body):
    return c.post("/api/account/start", json={"intent": "signin", **body})


def _finish(c, p, url):
    return c.get("/auth/callback?" + urllib.parse.urlsplit(p.approve(url)).query)


def _state(c):
    return c.get("/api/account").json()["state"]


def test_a_fresh_install_starts_a_sign_in_without_a_press(platform, client):
    """The first sign-in keeps its behaviour: the Marketplace may open the sign-in on a fresh install."""
    r = _start(client)
    assert r.status_code == 200 and r.json()["authorize_url"].startswith(platform.base + "/oauth/authorize/")
    assert client.get("/api/account").json()["signed_out_by_user"] is False


def test_after_sign_out_only_a_press_starts_a_sign_in(platform, client):
    assert _finish(client, platform, _start(client).json()["authorize_url"]).status_code == 200
    assert _state(client) == "signed_in"
    view = client.post("/api/account/signout").json()
    assert view["state"] == "signed_out" and view["signed_out_by_user"] is True
    # the Marketplace (or any other page) asking on its own: refused, nothing started, still signed out
    r = _start(client)
    assert r.status_code == 401 and r.json()["detail"]["code"] == "signed_out"
    assert "authorize_url" not in r.text and ka_account._pending == {}
    assert _start(client, intent="create").status_code == 401
    assert _state(client) == "signed_out"
    # the person presses Sign in: the sign-in starts, and finishing it lifts the signed-out state
    url = _start(client, pressed=True).json()["authorize_url"]
    assert _finish(client, platform, url).status_code == 200
    view = client.get("/api/account").json()
    assert view["state"] == "signed_in" and view["signed_out_by_user"] is False
    assert _start(client).status_code == 200


def test_the_signed_out_state_survives_a_restart(platform, client):
    _finish(client, platform, _start(client).json()["authorize_url"])
    client.post("/api/account/signout")
    ka_account.reset_for_tests()            # the server restarts: nothing in memory is left
    assert client.get("/api/account").json()["signed_out_by_user"] is True
    assert _start(client).status_code == 401
    assert _state(client) == "signed_out"


def test_a_sign_in_begun_before_the_sign_out_cannot_finish_after_it(platform, client):
    left_open = _start(client).json()["authorize_url"]       # e.g. a tab still on the platform's authorize page
    _finish(client, platform, _start(client).json()["authorize_url"])
    client.post("/api/account/signout")
    page = _finish(client, platform, left_open)
    assert page.status_code == 400
    assert _state(client) == "signed_out"


def test_a_tab_opened_at_auth_start_is_the_person_asking(platform, client):
    """/auth/start is only ever a tab the person opened (its Retry link): it counts as pressing Sign in."""
    _finish(client, platform, _start(client).json()["authorize_url"])
    client.post("/api/account/signout")
    tab = client.get("/auth/start", follow_redirects=False)
    assert tab.status_code == 302 and tab.headers["location"].startswith(platform.base + "/oauth/authorize/")


# ── Sign in after a sign-out asks who is signing in ──
# Bug: after signing out, Sign in (or Create a free account) signed straight back in as the previous platform user, with
# no password and no choice of account: the authorize URL carried no prompt, and the platform, still signed in in the
# browser, approved at once. After a sign-out the next sign-in sends OIDC prompt=login.

def _prompt(url):
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query)).get("prompt")


def test_the_first_sign_in_sends_no_prompt_and_create_asks_for_sign_up(platform, client):
    assert _prompt(_start(client).json()["authorize_url"]) is None
    assert _prompt(_start(client, intent="create").json()["authorize_url"]) == "create"


def test_sign_in_after_a_sign_out_asks_the_platform_to_log_in_again(platform, client):
    _finish(client, platform, _start(client).json()["authorize_url"])
    client.post("/api/account/signout")
    assert _prompt(_start(client, pressed=True).json()["authorize_url"]) == "login"
    assert _prompt(_start(client, pressed=True, intent="create").json()["authorize_url"]) == "create"
    assert _prompt(client.get("/auth/start", follow_redirects=False).headers["location"]) == "login"
    ka_account.reset_for_tests()            # a restart in between changes nothing
    url = _start(client, pressed=True).json()["authorize_url"]
    assert _prompt(url) == "login"
    # signed in again: the next sign-in (after the session ends some other way) is a plain one again
    _finish(client, platform, url)
    assert _prompt(_start(client, pressed=True).json()["authorize_url"]) is None
