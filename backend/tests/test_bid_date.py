# Bid due date on projects — powers the bid board calendar on the estimator dashboard.
# create_project persists it; update_project (the /bid-date endpoint's path) changes it.
import pytest
from fastapi.testclient import TestClient

import config
import main
import store


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    (tmp_path / "projects").mkdir()
    return TestClient(main.app)


def test_create_project_persists_bid_due_date(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    rec = store.create_project("Bid Board Test", gc="Northside", bid_due_date="2026-07-22")
    assert rec["bid_due_date"] == "2026-07-22"
    # survives the round-trip to disk
    assert store.get_project(rec["id"])["bid_due_date"] == "2026-07-22"


def test_create_project_defaults_empty_bid_date(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    rec = store.create_project("No Date")
    assert rec["bid_due_date"] == ""          # optional — blank when not given


def test_set_bid_date_updates_project(tmp_path, monkeypatch):
    # the /projects/{id}/bid-date endpoint uses update_project(bid_due_date=...)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    rec = store.create_project("Editable")
    up = store.update_project(rec["id"], bid_due_date="2026-08-01")
    assert up["bid_due_date"] == "2026-08-01"
    up2 = store.update_project(rec["id"], bid_due_date="")   # clearable
    assert up2["bid_due_date"] == ""


def test_iso_bid_date_normalizes():
    assert main._iso_bid_date("2026-07-22") == "2026-07-22"
    assert main._iso_bid_date("2026-07-22T17:00:00Z") == "2026-07-22"   # bid feed datetime
    assert main._iso_bid_date(" 2026-07-22 05:00 ") == "2026-07-22"
    assert main._iso_bid_date("July 22") == ""                          # garbage → no date
    assert main._iso_bid_date("2026-7-2") == ""                         # not zero-padded ISO
    assert main._iso_bid_date("") == ""


def test_bid_date_endpoint_validates(client):
    pid = client.post("/api/projects", json={"name": "Val"}).json()["id"]
    ok = client.post(f"/api/projects/{pid}/bid-date", json={"bid_due_date": "2026-08-01"})
    assert ok.status_code == 200 and ok.json()["bid_due_date"] == "2026-08-01"
    bad = client.post(f"/api/projects/{pid}/bid-date", json={"bid_due_date": "next friday"})
    assert bad.status_code == 400
    cleared = client.post(f"/api/projects/{pid}/bid-date", json={"bid_due_date": ""})
    assert cleared.status_code == 200 and cleared.json()["bid_due_date"] == ""


def test_create_normalizes_a_datetime_due_date(client):
    # A date pasted with a time on it lands on the TOP-LEVEL field as a bare ISO date
    # (canonical, calendar-plotted).
    body = {"name": "Due Date Flow", "bid_due_date": "2026-07-30T17:00:00Z"}
    pid = client.post("/api/projects", json=body).json()["id"]
    proj = client.get(f"/api/projects/{pid}").json()
    assert proj["bid_due_date"] == "2026-07-30"


def test_iso_bid_date_refuses_days_not_on_the_calendar():
    # the shape matches but there is no 30 February; the calendar keys on this string (sweep-04)
    assert main._iso_bid_date("2026-02-30") == ""
    assert main._iso_bid_date("2026-13-01") == ""
    assert main._iso_bid_date("2026-00-10") == ""
    assert main._iso_bid_date("2026-04-31T09:00:00Z") == ""
    assert main._iso_bid_date("2028-02-29") == "2028-02-29"             # a real leap day stays


def test_bid_date_endpoint_rejects_impossible_day(client):
    pid = client.post("/api/projects", json={"name": "Date Check"}).json()["id"]
    r = client.post(f"/api/projects/{pid}/bid-date", json={"bid_due_date": "2026-02-30"})
    assert r.status_code == 400
    assert client.get(f"/api/projects/{pid}").json().get("bid_due_date", "") == ""
