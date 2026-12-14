"""GET /api/app/modules/analytics (app_modules_api.py): the platform's module manifest, asked with the app's sign-in, kept, checked, and
handed to the page only when the platform offers it; the CSP names the module's hosts once a manifest is kept, and the page is told to
load it only when the policy it was served with already had them."""
import pytest
from fastapi.testclient import TestClient

import app_modules_api
import ka_account
import main
import security

PLATFORM = "https://platform.example.test"
SRI = "sha384-" + "A" * 64
GOOD = {"eligible": True, "name": "analytics", "version": "1.0.0", "url": f"{PLATFORM}/ka/app/modules/analytics.0123456789abcdef.js",
        "sha256": "0" * 64, "integrity": SRI, "csp": {"script": [PLATFORM], "connect": ["https://ingest.example.test"]},
        "config": {"key": "k", "host": "https://ingest.example.test", "distinct_id": "42", "capture": "always", "signed_in": True,
                   "terms_accepted": True}}


class Store:
    def __init__(self, user="42"):
        self.record = {"profile": {"user_id": user, "email": "pat@example.test", "name": "Pat", "company": "Fictional Floors",
                                   "company_id": "co_1", "role": "owner"}}

    def load(self):
        return self.record


@pytest.fixture
def platform(monkeypatch):
    """A signed-in local app whose platform answers ``answer`` (status, body); counts the asks."""
    monkeypatch.setenv("OTP_LOCAL", "1")
    monkeypatch.setenv("KENTUCKY_AI_URL", PLATFORM)
    state = {"answer": (200, GOOD), "asks": 0, "signed_in": True, "store": Store(), "paths": [], "answers": {}}
    monkeypatch.setattr(ka_account, "signed_in", lambda: state["signed_in"])
    monkeypatch.setattr(ka_account, "token_store", lambda: state["store"])

    def authorized(method, path, body=None):
        assert method == "GET" and path in ("app/modules/analytics/", "app/modules/guide/")
        state["asks"] += 1
        state["paths"].append(path)
        answer = state["answers"].get(path, state["answer"])
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(ka_account, "authorized", authorized)
    app_modules_api.forget()
    yield state
    app_modules_api.forget()


def _client():
    return TestClient(main.app, base_url="http://127.0.0.1:8765")


def test_signed_out_there_is_no_module_and_the_platform_is_not_asked(platform):
    platform["signed_in"] = False
    assert _client().get("/api/app/modules/analytics").json() == {"load": False, "reason": "signed_out"}
    assert platform["asks"] == 0


def test_terms_not_accepted_means_no_module(platform):
    platform["answer"] = (403, {"error": {"code": "terms_not_accepted", "message": "Accept the current Terms first."}})
    assert _client().get("/api/app/modules/analytics").json() == {"load": False, "reason": "terms_not_accepted"}
    app_modules_api.forget()
    platform["answer"] = (200, {"eligible": False, "reason": "terms_not_accepted"})
    assert _client().get("/api/app/modules/analytics").json() == {"load": False, "reason": "terms_not_accepted"}
    assert security.module_sources() == {}


def test_the_module_is_offered_kept_and_ready_after_the_next_page(platform):
    c = _client()
    first = c.get("/api/app/modules/analytics").json()
    assert first["load"] is True and first["url"] == GOOD["url"] and first["integrity"] == SRI and first["version"] == "1.0.0"
    assert first["config"] == GOOD["config"] and first["person"]["email"] == "pat@example.test" and first["base"]["app_version"]
    assert first["consent"] == {"toggle": False}    # not the desktop app: no "What OpenTakeoff sends" switch
    assert first["ready"] is False                  # no page was served with the module's hosts yet
    csp = c.get("/").headers["content-security-policy"]
    script = next(d for d in csp.split("; ") if d.startswith("script-src"))
    connect = next(d for d in csp.split("; ") if d.startswith("connect-src"))
    assert PLATFORM in script.split() and "https://ingest.example.test" in connect.split()
    assert "https://ingest.example.test" not in script.split()
    again = c.get("/api/app/modules/analytics").json()
    assert again["ready"] is True and platform["asks"] == 1   # kept: asked once
    # an API response's policy does not change what the page runs under
    c.get("/api/health")
    assert c.get("/api/app/modules/analytics").json()["ready"] is True


@pytest.mark.parametrize("bad", [
    {"url": "https://elsewhere.example.test/analytics.js"},                         # not the platform's origin
    {"url": "javascript:alert(1)"},
    {"integrity": "md5-abc"},
    {"csp": {"script": ["https://*.example.test"], "connect": []}},                  # no wildcards
    {"csp": {"script": [], "connect": ["http://plain.example.test"]}},               # https only
    {"csp": {"script": [], "connect": ["https://ingest.example.test/path"]}},        # origins only
    {"csp": {"script": [], "connect": ["https://a.test; script-src *"]}},
    {"config": "x"},
    {"version": "1.0.0 <script>"},
])
def test_a_malformed_manifest_is_refused(platform, bad):
    platform["answer"] = (200, {**GOOD, **bad})
    assert _client().get("/api/app/modules/analytics").json() == {"load": False, "reason": "not_offered"}
    assert security.module_sources() == {}


def test_offline_keeps_what_was_kept_and_another_person_asks_again(platform):
    c = _client()
    assert c.get("/api/app/modules/analytics").json()["load"] is True
    platform["answer"] = ka_account.AccountError("offline", "Kentucky AI can't be reached right now.")
    app_modules_api._state["last_try"].clear()
    assert c.get("/api/app/modules/analytics").json()["load"] is True
    platform["store"] = Store(user="99")            # another person signed in: the kept answer is not theirs
    platform["answer"] = (200, {"eligible": False, "reason": "terms_not_accepted"})
    app_modules_api._state["last_try"].clear()
    assert c.get("/api/app/modules/analytics").json() == {"load": False, "reason": "terms_not_accepted"}


def test_the_switch_is_handed_to_the_module(platform, monkeypatch, tmp_path):
    import json
    settings = tmp_path / "desktop.json"
    settings.write_text(json.dumps({"send_install_id": True}))
    monkeypatch.setenv("OTP_DESKTOP_SETTINGS", str(settings))
    body = _client().get("/api/app/modules/analytics").json()
    assert body["consent"] == {"toggle": True} and body["base"]["channel"] == "stable"


@pytest.mark.anonymous
def test_the_route_needs_the_apps_own_sign_in():
    assert TestClient(main.app).get("/api/app/modules/analytics").status_code == 401


def test_no_module_hosts_outside_the_local_app(platform, monkeypatch):
    _client().get("/api/app/modules/analytics")
    monkeypatch.delenv("OTP_LOCAL")
    monkeypatch.setattr(security, "portal_origin", lambda: "")
    assert PLATFORM not in security.csp("/")


GUIDE = {"eligible": True, "name": "guide", "version": "1.0.0", "url": f"{PLATFORM}/ka/app/modules/guide.fedcba9876543210.js",
         "sha256": "1" * 64, "integrity": "sha384-" + "B" * 64, "csp": {"script": [PLATFORM], "connect": []},
         "config": {"signed_in": True, "terms_accepted": True}}


def test_each_module_is_asked_and_kept_on_its_own(platform):
    platform["answers"]["app/modules/guide/"] = (200, GUIDE)
    c = _client()
    guide = c.get("/api/app/modules/guide").json()
    assert guide == {"load": True, "ready": False, "url": GUIDE["url"], "integrity": GUIDE["integrity"], "version": "1.0.0",
                     "config": GUIDE["config"]}      # no person, consent or base: those are the analytics module's
    assert platform["paths"] == ["app/modules/guide/"]
    assert c.get("/api/app/modules/analytics").json()["load"] is True
    assert platform["paths"] == ["app/modules/guide/", "app/modules/analytics/"]
    # both kept: asked again for neither, and the CSP names what both need
    c.get("/api/app/modules/guide"), c.get("/api/app/modules/analytics")
    assert platform["asks"] == 2
    assert security.module_sources() == {"script": [PLATFORM], "connect": ["https://ingest.example.test"]}
    c.get("/")
    assert c.get("/api/app/modules/guide").json()["ready"] is True


def test_a_module_not_offered_leaves_the_other_alone(platform):
    platform["answers"]["app/modules/guide/"] = (200, {"eligible": False, "reason": "guide_off"})
    c = _client()
    assert c.get("/api/app/modules/guide").json() == {"load": False, "reason": "not_offered"}
    assert c.get("/api/app/modules/analytics").json()["load"] is True


def test_an_unknown_module_is_never_asked_for(platform):
    r = _client().get("/api/app/modules/payload")
    assert r.status_code == 404 and platform["asks"] == 0
    assert _client().get("/api/app/modules/..%2Fanalytics").status_code == 404


def test_an_older_kept_answer_still_reads_as_the_analytics_module(platform):
    import json
    import time
    app_modules_api._path().write_text(json.dumps({"module": {k: GOOD[k] for k in ("url", "integrity", "version", "csp", "config")},
                                                   "reason": "", "user": "42", "origin": PLATFORM, "at": time.time()}))
    assert _client().get("/api/app/modules/analytics").json()["load"] is True and platform["asks"] == 0
    assert app_modules_api.kept("guide", allow_fetch=False) == (None, "unavailable")
