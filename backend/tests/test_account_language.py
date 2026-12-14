"""The language setting (i18n): one choice on the Kentucky AI account, shared by the app and the platform.

POST /api/account/language keeps it on this computer always and on the account when signed in; GET /api/account carries
it (signed out from the local preference, signed in on the profile from /api/ka/app/me/); the portal pane passes it as
?lang=. Against the fake platform in tests/fake_ka_platform.py."""
import urllib.parse

import pytest

import ka_account
from tests.test_ka_account import _sign_in, client, platform  # noqa: F401  (fixtures)


@pytest.fixture(autouse=True)
def _fresh_prefs():
    ka_account._prefs_path().unlink(missing_ok=True)
    yield
    ka_account._prefs_path().unlink(missing_ok=True)


@pytest.mark.parametrize("raw, want", [
    ("es", "es"), ("FR", "fr"), (" fr ", "fr"), ("pt_br", "pt-BR"), ("zh-Hant", "zh-Hant"), ("zh-hans", "zh-Hans"), ("pt-br", "pt-BR"), ("", ""),
    (None, None), ("spanish!", None), ("e", None), ("es-", None), ("<script>", None),
])
def test_clean_language_accepts_codes_only(raw, want):
    assert ka_account.clean_language(raw) == want


def test_signed_out_the_choice_is_kept_on_this_computer(platform, client):
    assert client.get("/api/account").json()["language"] == ""
    r = client.post("/api/account/language", json={"language": "es"})
    assert r.status_code == 200 and r.json() == {"language": "es", "synced": False}
    assert client.get("/api/account").json()["language"] == "es"
    assert platform.language_calls == []                 # no account to send it to
    # "" goes back to the browser's language
    assert client.post("/api/account/language", json={"language": ""}).json() == {"language": "", "synced": False}
    assert client.get("/api/account").json()["language"] == ""


def test_a_bad_code_is_refused_and_changes_nothing(platform, client):
    client.post("/api/account/language", json={"language": "fr"})
    r = client.post("/api/account/language", json={"language": "not a language"})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "bad_language"
    assert client.get("/api/account").json()["language"] == "fr"
    assert client.post("/api/account/language", json={"language": "es", "extra": 1}).status_code == 422


def test_signed_in_the_choice_reaches_the_account_and_the_profile(platform, client):
    _sign_in(client, platform)
    view = client.get("/api/account").json()
    assert view["state"] == "signed_in" and view["profile"]["language"] == ""
    r = client.post("/api/account/language", json={"language": "fr"})
    assert r.status_code == 200 and r.json() == {"language": "fr", "synced": True}
    assert platform.language_calls == [{"user": "pat", "language": "fr"}]
    assert platform.users["pat"]["language"] == "fr"
    view = client.get("/api/account").json()
    assert view["language"] == "fr" and view["profile"]["language"] == "fr"


def test_a_language_chosen_on_the_platform_arrives_with_the_profile(platform, client):
    platform.users["pat"]["language"] = "es"
    _sign_in(client, platform)
    assert ka_account.fetch_profile()["language"] == "es"
    assert client.get("/api/account").json()["profile"]["language"] == "es"


def test_regional_and_script_codes_round_trip_with_the_platform(platform, client):
    # the app spells them "pt-BR" and "zh-Hans" (its locale files); the platform stores Django's lower case
    _sign_in(client, platform)
    for code, stored in (("pt-BR", "pt-br"), ("zh-Hans", "zh-hans"), ("de", "de")):
        r = client.post("/api/account/language", json={"language": code})
        assert r.status_code == 200 and r.json() == {"language": code, "synced": True}
        assert platform.users["pat"]["language"] == stored
        assert ka_account.fetch_profile()["language"] == code


def test_the_platform_refusing_a_language_is_an_error_not_a_silent_sync(platform, client):
    _sign_in(client, platform)
    r = client.post("/api/account/language", json={"language": "sv"})      # a code, but not one the platform offers
    assert r.status_code == 400
    assert platform.language_calls == [] and platform.users["pat"].get("language", "") == ""


def test_offline_the_choice_is_kept_and_reported_unsynced(platform, client, monkeypatch):
    _sign_in(client, platform)

    def offline(*a, **k):
        raise ka_account.AccountError("offline", "Kentucky AI is not reachable.")
    monkeypatch.setattr(ka_account, "authorized", offline)
    assert client.post("/api/account/language", json={"language": "es"}).json() == {"language": "es", "synced": False}
    assert ka_account.prefs()["language"] == "es"


def test_the_portal_pane_carries_the_language(platform, client):
    r = client.post("/api/portal/open", json={"next": "/ka/", "lang": "fr", "theme": "dark"}).json()
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r["url"]).query))
    assert r["signed_in"] is False and q["lang"] == "fr" and q["theme"] == "dark"
    r = client.post("/api/portal/open", json={"next": "/ka/?lang=es", "lang": "fr"}).json()
    assert dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r["url"]).query))["lang"] == "es"   # an explicit one wins
    r = client.post("/api/portal/open", json={"next": "/ka/", "lang": "<x>"}).json()
    assert "lang" not in dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r["url"]).query))
