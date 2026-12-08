"""The "Help improve OpenTakeoff" choice (desktop_usage_api.py): the page reads and changes the shell's settings file."""
import json
import uuid

import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("OTP_DESKTOP_SETTINGS", str(tmp_path / "desktop.json"))
    return TestClient(main.app)


def read(tmp_path):
    return json.loads((tmp_path / "desktop.json").read_text())


def test_not_available_outside_the_desktop_app(monkeypatch):
    monkeypatch.delenv("OTP_DESKTOP_SETTINGS", raising=False)
    client = TestClient(main.app)
    assert client.get("/api/desktop/usage").json() == {"available": False, "send_install_id": False, "notice_seen": False}
    # asking to turn it on does nothing: there is no file, no ID, nothing sent
    assert client.post("/api/desktop/usage", json={"send_install_id": True}).json()["available"] is False


def test_on_by_default_and_never_returns_the_id(client, tmp_path):
    assert client.get("/api/desktop/usage").json() == {"available": True, "send_install_id": True, "notice_seen": False}
    body = client.post("/api/desktop/usage", json={"send_install_id": True}).json()
    assert set(body) == {"available", "send_install_id", "notice_seen"}, "only the choice, never the ID"
    assert read(tmp_path)["install_id"] not in json.dumps(body)
    assert str(uuid.UUID(read(tmp_path)["install_id"], version=4))


def test_off_deletes_the_id_and_keeps_the_shells_other_settings(client, tmp_path):
    (tmp_path / "desktop.json").write_text(json.dumps({"workspace": "/w", "beta_updates": True, "last_platform_check": 5,
                                                       "install_id": str(uuid.uuid4())}))
    off = client.post("/api/desktop/usage", json={"send_install_id": False}).json()
    assert off["send_install_id"] is False
    data = read(tmp_path)
    assert "install_id" not in data and data["send_install_id"] is False
    assert data["workspace"] == "/w" and data["beta_updates"] is True and data["last_platform_check"] == 5
    # back on: a new ID, not the old one
    client.post("/api/desktop/usage", json={"send_install_id": True})
    again = read(tmp_path)
    assert "send_install_id" not in again and uuid.UUID(again["install_id"], version=4)


def test_the_first_run_notice_is_remembered(client, tmp_path):
    assert client.post("/api/desktop/usage", json={"notice_seen": True}).json()["notice_seen"] is True
    assert client.get("/api/desktop/usage").json()["notice_seen"] is True
    assert "install_id" not in read(tmp_path), "seeing the notice does not make an ID by itself"


def test_unknown_fields_are_refused(client):
    assert client.post("/api/desktop/usage", json={"install_id": "x"}).status_code == 422


def test_the_analytics_route_answers_none_without_the_analytics_module(monkeypatch):
    """The open-source app has no product-analytics module: the route says there is nothing to send and the CSP adds no host."""
    import sys

    import security
    monkeypatch.setitem(sys.modules, "analytics_config", None)     # an import of it now fails as it does in the open-source app
    monkeypatch.setenv("OTP_LOCAL", "1")
    client = TestClient(main.app, base_url="http://127.0.0.1:8765")
    assert client.get("/api/analytics/config").json() == {"consent": False, "capture": None}
    assert security._analytics() is None and security.analytics_sources() == {} and security._extra("connect") == ""
