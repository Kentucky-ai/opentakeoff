"""API auth: anonymous refusal, the service Bearer token, and email + password seats.

Every client here starts signed out. Pinned:

- an anonymous caller is 401 everywhere behind the gate;
- the service Bearer token (SPLINE_AUTH_TOKEN) is a principal of its own; a wrong
  Bearer is 401, never a fall-through to anything else;
- /api/login takes a seat's email + password from ``otp_users.json``: a wrong
  password and an unknown email get the SAME refusal (no seat enumeration), a
  disabled seat cannot sign in, and a seat that has not accepted the current Terms
  is held at 412 until it does;
- a successful login sets the session cookie that identifies that seat.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import config
import main
import otp_users

pytestmark = pytest.mark.anonymous

PW = "correct horse battery"


@pytest.fixture
def gated_client(monkeypatch):
    monkeypatch.setattr(config, "AUTH_TOKEN", "test-token")
    return TestClient(main.app)


@pytest.fixture
def seats(monkeypatch):
    # The cookie is set without `secure` so the plain-http TestClient sends it back.
    monkeypatch.setattr(main, "SECURE_COOKIES", False)
    h = otp_users.hash_password(PW)
    otp_users.save([
        {"email": "pat@acme.test", "name": "Pat Manager", "role": "precon_manager", "pw": h},
        {"email": "sam@acme.test", "name": "Sam Estimator", "role": "estimator", "pw": h,
         "terms_version": "v-old"},
        {"email": "olive@acme.test", "name": "Olive Owner", "role": "estimator", "pw": h,
         "disabled": True},
    ])
    return TestClient(main.app)


def _login(client, email, pw, accept=True):
    return client.post("/api/login", json={"name": email, "password": pw, "accept_terms": accept})


def test_anonymous_is_refused(gated_client):
    assert gated_client.get("/api/projects").status_code == 401
    assert gated_client.get("/api/me").status_code == 401
    assert gated_client.post("/api/projects", json={"name": "X"}).status_code == 401


def test_wrong_service_token_is_refused(gated_client):
    r = gated_client.get("/api/projects", headers={"Authorization": "Bearer nope"})
    assert r.status_code == 401


def test_service_token_is_accepted(gated_client):
    r = gated_client.get("/api/me", headers={"Authorization": "Bearer test-token"})
    assert r.status_code == 200
    assert r.json() == {"name": "service", "role": "service"}


def test_unset_service_token_never_matches(monkeypatch):
    monkeypatch.setattr(config, "AUTH_TOKEN", "")
    r = TestClient(main.app).get("/api/projects", headers={"Authorization": "Bearer "})
    assert r.status_code == 401


def test_seat_login_sets_a_session_for_that_seat(seats):
    r = _login(seats, "PAT@acme.test", PW)   # email match is case-insensitive
    assert r.status_code == 200, r.text
    assert r.json() == {"name": "Pat Manager", "role": "precon_manager"}
    assert seats.get("/api/me").json() == {"name": "Pat Manager", "role": "precon_manager"}
    assert seats.get("/api/projects").status_code == 200


def test_cookie_uses_the_persisted_role_and_enabled_state(seats):
    _login(seats, "pat@acme.test", PW).raise_for_status()
    rows = otp_users.load()
    rows[0]["role"] = "estimator"
    otp_users.save(rows)
    assert seats.get("/api/me").json()["role"] == "estimator"
    assert seats.get("/api/admin/keys").status_code == 403
    rows[0]["disabled"] = True
    otp_users.save(rows)
    assert seats.get("/api/me").status_code == 401


@pytest.mark.parametrize("remove_file", [False, True])
def test_cookie_loses_access_if_the_roster_disappears(seats, remove_file):
    _login(seats, "pat@acme.test", PW).raise_for_status()
    if remove_file:
        otp_users.users_path().unlink()
    else:
        otp_users.save([])
    assert seats.get("/api/me").status_code == 401


def test_cookie_follows_the_seat_id_when_display_names_change(seats):
    _login(seats, "sam@acme.test", PW).raise_for_status()
    rows = otp_users.load()
    rows[1]["name"] = "Renamed Estimator"
    rows[0]["name"] = "Sam Estimator"
    otp_users.save(rows)
    assert seats.get("/api/me").json() == {"name": "Renamed Estimator", "role": "estimator"}
    otp_users.save([rows[0]])
    assert seats.get("/api/me").status_code == 401


def test_password_change_replaces_the_current_cookie_and_ends_other_sessions(seats):
    _login(seats, "pat@acme.test", PW).raise_for_status()
    other_browser = TestClient(main.app)
    _login(other_browser, "pat@acme.test", PW).raise_for_status()
    old_cookie = seats.cookies.get("spline_session")
    new_password = "replacement sample password"
    seats.post("/api/account/password", json={"current": PW, "new": new_password}).raise_for_status()
    assert seats.cookies.get("spline_session") != old_cookie
    seats.get("/api/me").raise_for_status()
    assert other_browser.get("/api/me").status_code == 401
    other_browser.cookies.clear()
    other_browser.cookies.set("spline_session", old_cookie)
    assert other_browser.get("/api/me").status_code == 401
    assert _login(other_browser, "pat@acme.test", PW).status_code == 401
    _login(other_browser, "pat@acme.test", new_password).raise_for_status()


def test_cli_reset_ends_existing_sessions_for_that_seat(seats):
    _login(seats, "pat@acme.test", PW).raise_for_status()
    sam = TestClient(main.app)
    _login(sam, "sam@acme.test", PW).raise_for_status()
    script = Path(__file__).resolve().parents[2] / "scripts" / "otp_user.py"
    subprocess.run([sys.executable, str(script), "reset", "pat@acme.test"],
                   env={**os.environ, "SPLINE_WORKSPACE": str(config.WORKSPACE_DIR)},
                   check=True, stdout=subprocess.DEVNULL)
    assert seats.get("/api/me").status_code == 401
    sam.get("/api/me").raise_for_status()


def test_wrong_password_and_unknown_email_are_the_same_refusal(seats):
    wrong = _login(seats, "pat@acme.test", "nope")
    unknown = _login(seats, "nobody@acme.test", PW)
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert "spline_session" not in seats.cookies
    assert seats.get("/api/projects").status_code == 401


def test_disabled_seat_cannot_sign_in(seats):
    assert _login(seats, "olive@acme.test", PW).status_code == 401
    assert "spline_session" not in seats.cookies


def test_terms_must_be_accepted_before_a_session(seats):
    r = _login(seats, "sam@acme.test", PW, accept=False)
    assert r.status_code == 412
    assert "spline_session" not in seats.cookies
    r = _login(seats, "sam@acme.test", PW, accept=True)
    assert r.status_code == 200 and r.json()["name"] == "Sam Estimator"
    # the acceptance is recorded, so the next sign-in needs no box ticked
    seats.cookies.clear()
    assert _login(seats, "sam@acme.test", PW, accept=False).status_code == 200


def test_logout_ends_the_session(seats):
    assert _login(seats, "pat@acme.test", PW).status_code == 200
    assert seats.post("/api/logout").status_code == 200
    assert seats.get("/api/projects").status_code == 401


def test_lead_and_owner_seats_keep_their_role(tmp_path, monkeypatch):
    import config
    import otp_users
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    otp_users.save([
        {"email": "lee@acme.test", "name": "Lee Lead", "role": "lead", "pw": otp_users.hash_password("x" * 12)},
        {"email": "olive@acme.test", "name": "Olive Owner", "role": "owner", "pw": otp_users.hash_password("x" * 12)},
        {"email": "odd@acme.test", "name": "Odd Role", "role": "superuser", "pw": otp_users.hash_password("x" * 12)},
    ])
    assert otp_users.roster() == {"Lee Lead": "lead", "Olive Owner": "owner", "Odd Role": "estimator"}


def test_session_seat_skips_malformed_replica_rows(monkeypatch):
    import otp_users
    monkeypatch.setattr(otp_users, "load", lambda: [
        "not-a-dict",
        {"name": "Missing Email", "role": "estimator"},
        {"email": 12345, "name": "Bad Email", "role": "estimator"},
        {"email": "noname@acme.test", "name": None, "role": "estimator"},
        {"email": "pat@acme.test", "name": "Pat Manager", "role": "precon_manager"},
    ])
    seat = otp_users.session_seat("Pat Manager", "pat@acme.test")
    assert seat is not None and seat["email"] == "pat@acme.test"
    assert otp_users.session_seat("Pat Manager") is not None
    assert otp_users.session_seat("Missing", "missing@acme.test") is None


def test_otp_users_locked_serializes_threads_in_replica_mode(monkeypatch):
    import threading
    import time
    from contextlib import nullcontext
    import otp_users
    from collab import workspace

    class _FakeReplica:
        def locked(self, _name):
            return nullcontext()

    monkeypatch.setenv("OTP_MULTI_REPLICA", "1")
    monkeypatch.setattr(workspace, "_replica", lambda: _FakeReplica())

    active = 0
    max_active = 0
    guard = threading.Lock()
    entered_first = threading.Event()

    def worker(signal_first: bool):
        nonlocal active, max_active
        with otp_users.locked():
            with guard:
                active += 1
                max_active = max(max_active, active)
            if signal_first:
                entered_first.set()
            time.sleep(0.05)
            with guard:
                active -= 1

    t1 = threading.Thread(target=worker, args=(True,))
    t2 = threading.Thread(target=worker, args=(False,))
    t1.start()
    assert entered_first.wait(timeout=2)
    t2.start()
    t1.join(timeout=5)
    t2.join(timeout=5)
    assert max_active == 1
