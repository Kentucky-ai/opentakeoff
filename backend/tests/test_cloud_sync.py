"""Google Drive / Microsoft 365 project sync (cloud_sync.py; the open-source app's Drive and OneDrive sync): dark until a
deployment names its own OAuth apps, and then the CSP opens exactly that provider's hosts and the config route hands the
browser the public ids — free for every account."""
from fastapi.testclient import TestClient

import cloud_sync
import main
import security

ENV = ("OTP_GOOGLE_CLIENT_ID", "OTP_GOOGLE_HD", "OTP_MSAL_CLIENT_ID", "OTP_MSAL_TENANT", "OTP_GRAPH_DRIVE_ID", "OTP_GRAPH_FOLDER_ID")


def _clear(monkeypatch):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)


def test_off_by_default_and_the_csp_is_unchanged(monkeypatch):
    _clear(monkeypatch)
    assert cloud_sync.config() == {"google": None, "microsoft": None}
    assert "googleapis" not in security.csp() and "graph.microsoft.com" not in security.csp()
    r = TestClient(main.app).get("/api/cloud-sync/config")
    assert r.status_code == 200 and r.json() == {"google": None, "microsoft": None}


def test_google_configured_opens_only_googles_hosts(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("OTP_GOOGLE_CLIENT_ID", "fictional-client.apps.example")
    cfg = cloud_sync.config()
    assert cfg["google"]["client_id"] == "fictional-client.apps.example" and cfg["microsoft"] is None
    csp = dict(d.split(" ", 1) for d in security.csp().split("; "))
    assert "https://accounts.google.com" in csp["script-src"]
    assert "https://www.googleapis.com" in csp["connect-src"]
    assert "graph.microsoft.com" not in security.csp()
    assert TestClient(main.app).get("/api/cloud-sync/config").json()["google"]["client_id"] == "fictional-client.apps.example"


def test_microsoft_needs_a_client_and_a_library(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("OTP_MSAL_CLIENT_ID", "00000000-0000-0000-0000-000000000000")
    assert cloud_sync.config()["microsoft"] is None          # no document library named: still off
    monkeypatch.setenv("OTP_GRAPH_DRIVE_ID", "b!fictional-drive")
    ms = cloud_sync.config()["microsoft"]
    assert ms == {"client_id": "00000000-0000-0000-0000-000000000000", "tenant": "organizations", "drive_id": "b!fictional-drive", "folder_id": "root"}
    csp = dict(d.split(" ", 1) for d in security.csp().split("; "))
    assert "https://graph.microsoft.com" in csp["connect-src"] and "https://login.microsoftonline.com" in csp["frame-src"]
    assert "accounts.google.com" not in security.csp()
