"""The portal pane's sign-in link: the real platform answers POST app/portal-session with 201 Created and the link,
not 200. A 2xx with a link is a link; the pane used to show "Kentucky AI answered 201." after a good sign-in."""
import pytest

import ka_account


@pytest.mark.parametrize("status", [200, 201])
def test_web_link_takes_any_success_answer_with_a_link(monkeypatch, status):
    base = ka_account.platform_url()
    seen = []

    def fake(method, path, body=None, *a, **k):
        seen.append((method, path))
        return status, {"url": base + "/ka/sso/one-time"}

    monkeypatch.setattr(ka_account, "authorized", fake)
    assert ka_account.web_link("/ka/models/") == base + "/ka/sso/one-time"
    assert seen == [("POST", "app/portal-session")]


def test_web_link_sends_the_pane_proof_to_both_endpoints(monkeypatch):
    """An older platform has no portal-session: the web-link fallback gets the same pane_proof (and ignores it if it does
    not know it: the person is then asked "Continue as ...?" as before)."""
    base = ka_account.platform_url()
    seen = []

    def fake(method, path, body=None, *a, **k):
        seen.append((path, body))
        return (404, {}) if path == "app/portal-session" else (201, {"url": base + "/user/app-sign-in/t/"})

    monkeypatch.setattr(ka_account, "authorized", fake)
    assert ka_account.web_link("/ka/models/", pane_proof="ab" * 32) == base + "/user/app-sign-in/t/"
    assert seen == [("app/portal-session", {"next": "/ka/models/", "pane_proof": "ab" * 32}),
                    ("app/web-link/", {"next": "/ka/models/", "pane_proof": "ab" * 32})]
    seen.clear()
    ka_account.web_link("/ka/models/")
    assert seen[-1] == ("app/web-link/", {"next": "/ka/models/"}), "no proof: the request is as before"
    secret, digest = ka_account.pane_proof()
    import hashlib
    assert len(secret) >= 32 and digest == hashlib.sha256(secret.encode()).hexdigest() and secret != ka_account.pane_proof()[0]


def test_web_link_still_refuses_a_link_to_another_site(monkeypatch):
    monkeypatch.setattr(ka_account, "authorized", lambda *a, **k: (201, {"url": "https://example.invalid/ka/sso/x"}))
    with pytest.raises(ka_account.AccountError):
        ka_account.web_link("/ka/models/")
