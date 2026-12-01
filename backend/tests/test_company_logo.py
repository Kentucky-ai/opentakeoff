"""Company logo setting (Settings → Company): stored only as a small image data URL."""
import settings


PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="


def test_logo_round_trips_and_clears():
    assert settings.get_settings()["company_logo"] == ""
    assert settings.update_settings(company_logo=PNG)["company_logo"] == PNG
    assert settings.get_settings()["company_logo"] == PNG
    assert settings.update_settings(company_logo="")["company_logo"] == ""


def test_logo_refuses_non_images_and_oversize():
    settings.update_settings(company_logo=PNG)
    for bad in ("javascript:alert(1)", "https://example.test/logo.png", "data:text/html;base64,PGI+", "data:image/png;base64," + "A" * settings.LOGO_MAX_CHARS):
        assert settings.update_settings(company_logo=bad)["company_logo"] == PNG   # unchanged


def test_logo_is_not_coerced_to_a_number():
    assert "company_logo" not in settings._NUMERIC


def test_settings_endpoint_accepts_logo():
    from fastapi.testclient import TestClient
    from main import app
    client = TestClient(app)
    r = client.post("/api/settings", json={"company_logo": PNG})
    assert r.status_code == 200 and r.json()["company_logo"] == PNG


def test_settings_endpoint_refuses_an_invalid_company_email_by_field():
    # QA 2026-11-30: an invalid company email was dropped while the page said "Saved."
    from fastapi.testclient import TestClient
    from main import app
    client = TestClient(app)
    assert client.post("/api/settings", json={"company_email": "bids@example.test"}).status_code == 200
    r = client.post("/api/settings", json={"company_email": "not-an-email", "company_phone": "555-0100"})
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert detail["code"] == "invalid_fields" and "company_email" in detail["fields"] and detail["message"]
    s = settings.get_settings()
    assert s["company_email"] == "bids@example.test" and s.get("company_phone", "") != "555-0100", "nothing saved"
    long_name = client.post("/api/settings", json={"company_name": "A" * 121})
    assert long_name.status_code == 422 and "company_name" in long_name.json()["detail"]["fields"]
    assert client.post("/api/settings", json={"company_email": ""}).status_code == 200   # clearing is allowed
    assert settings.get_settings()["company_email"] == ""
