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
