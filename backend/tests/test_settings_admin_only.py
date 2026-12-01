"""Company settings are shared by every seat, so only a company admin may write them."""
from fastapi.testclient import TestClient

import main
import users


def test_admin_can_save_company_settings():
    c = TestClient(main.app)   # conftest: signed in as the manager seat
    assert c.post("/api/settings", json={"default_waste_pct": 7}).status_code == 200


def test_estimator_cannot_save_company_settings():
    c = TestClient(main.app)
    c.cookies.set("spline_session", users.make_token("Sam Estimator"))
    assert c.get("/api/settings").status_code == 200
    assert c.post("/api/settings", json={"default_waste_pct": 99}).status_code == 403
