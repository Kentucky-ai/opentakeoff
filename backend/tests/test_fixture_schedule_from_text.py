"""Plumbing fixtures counted when the overall plan tags none (field test 2026-12-04: zero water closets and lavatories).
With no Plan Indexer read, the fixture schedule's marks are read off its sheet's own text, the enlarged plan's tags are
counted, and the schedule's own rows are never counted as fixtures. A fictional three-sheet set."""
import pytest
from fastapi.testclient import TestClient

import pdf_fixtures as fitz
import main
import store
from test_os_free_readers import AGENT, _account, _agent


def _set(path):
    doc = fitz.open()
    # P1.01 overall plan: the toilet room drawn, no fixture tags
    p = doc.new_page(width=1224, height=792)
    p.insert_text((1080, 760), "P1.01", fontsize=18)
    p.insert_text((1000, 735), "PLUMBING - LEVEL 1 PLAN", fontsize=8)
    for x in (300, 360):
        p.draw_circle((x, 300), 8, width=0.6)
        p.draw_rect(fitz.Rect(x + 20, 290, x + 36, 306), width=0.6)
    # P4.01 enlarged plan: the same room, tagged
    p = doc.new_page(width=1224, height=792)
    p.insert_text((1080, 760), "P4.01", fontsize=18)
    p.insert_text((1000, 735), "PLUMBING - ENLARGED PLAN", fontsize=8)
    for x in (300, 500):
        p.insert_text((x, 300), "WC-1", fontsize=8)
        p.insert_text((x, 400), "L-1", fontsize=8)
    p.insert_text((700, 300), "FD-1", fontsize=8)
    # P6.01 schedule sheet: rows begin with their marks
    p = doc.new_page(width=1224, height=792)
    p.insert_text((1080, 760), "P6.01", fontsize=18)
    p.insert_text((100, 100), "PLUMBING FIXTURE SCHEDULE", fontsize=12)
    for i, row in enumerate(("WC-1 WATER CLOSET, FLOOR MOUNTED", "L-1 LAVATORY, COUNTERTOP", "FD-1 FLOOR DRAIN 3")):
        p.insert_text((100, 130 + 14 * i), row, fontsize=8)
    doc.save(path)
    return path


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("OTP_MARKETPLACE_OPEN", "0")
    import config
    monkeypatch.setattr(config, "AGENT_TOKEN", AGENT)
    c = TestClient(main.app)
    c.pid = store.create_project("Fixture schedule", "", "", "")["id"]
    with open(_set(tmp_path / "set.pdf"), "rb") as fh:
        r = c.post(f"/api/projects/{c.pid}/upload", files={"files": ("plumbing.pdf", fh, "application/pdf")})
    assert r.status_code == 200, r.text
    return c


def test_schedule_marks_are_read_off_the_sheets_text(client):
    marks, schedules = main._trade_marks_from_text(client.pid, main._TRADE_SCHEDULES["plumbing"])
    assert [m["mark"] for m in marks] == ["WC-1", "L-1", "FD-1"]
    assert marks[0]["description"].startswith("WATER CLOSET")
    assert schedules == [{"sheet": "plumbing.pdf#3", "title": "PLUMBING FIXTURE SCHEDULE (read from the sheet's text)",
                          "table": None}]


@pytest.mark.plan_reading_locked
def test_untagged_overall_plan_still_gets_fixtures_from_the_schedule_and_enlarged_plan(client, monkeypatch):
    _account(monkeypatch, False)
    # the free reader titles the schedule 'SCHEDULE' and reads no rows from it (as on the field-test set)
    real = main._plan_graph
    monkeypatch.setattr(main, "_plan_graph", lambda d: {**real(d), "tables": []})
    r = client.post(f"/api/projects/{client.pid}/canvas/trade-takeoff", json={"trade": "plumbing"},
                    headers=_agent(client))
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["status"] == "done", got
    assert got["totals"] == {"WC-1": 2, "L-1": 2, "FD-1": 1}, got["totals"]
    assert all(s["sheet_id"] != "plumbing.pdf#3" for s in got["sheets"])        # the schedule's rows are not fixtures
