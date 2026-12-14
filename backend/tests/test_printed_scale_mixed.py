"""read_printed_scale on a sheet that prints several scales (Michael 2026-12-03, bug 2): the suggestion is the main
views' scale, every scale found comes back with its count, and set_scale neither warns about nor refuses (409) the
scale the main views print. Fictional sheets only."""
import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import main
import os_reading
import store
from test_os_free_readers import AGENT, _account, _agent

EIGHTH, HALF, QUARTER = '1/8" = 1\'-0"', '1/2" = 1\'-0"', '1/4" = 1\'-0"'


def _elevations(path):
    """A fictional elevations sheet: a 1/2" detail first, four elevations at 1/8", one enlarged view at 1/4"."""
    doc = fitz.open()
    p = doc.new_page(width=1224, height=792)
    p.insert_text((80, 120), "WALL DETAIL", fontsize=10)
    p.insert_text((80, 132), 'SCALE: 1/2" = 1\'-0"', fontsize=7)
    for i, (x, y) in enumerate(((400, 120), (800, 120), (400, 420), (800, 420))):
        p.insert_text((x, y), f"ELEVATION {i + 1}", fontsize=10)
        p.insert_text((x, y + 12), 'SCALE: 1/8" = 1\'-0"', fontsize=7)
    p.insert_text((80, 420), "ENLARGED ENTRY", fontsize=10)
    p.insert_text((80, 432), 'SCALE: 1/4" = 1\'-0"', fontsize=7)
    p.insert_text((1080, 760), "A-200", fontsize=18)
    doc.save(path)
    return path


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("OTP_MARKETPLACE_OPEN", "0")
    import config
    monkeypatch.setattr(config, "AGENT_TOKEN", AGENT)
    c = TestClient(main.app)
    c.pid = store.create_project("Mixed scales", "", "", "")["id"]
    with open(_elevations(tmp_path / "src.pdf"), "rb") as fh:
        r = c.post(f"/api/projects/{c.pid}/upload", files={"files": ("elev.pdf", fh, "application/pdf")})
    assert r.status_code == 200, r.text
    return c


def test_main_scale_prefers_a_plan_title_then_the_most_printed():
    notes = [{"label": HALF, "count": 1, "plan_views": 0}, {"label": EIGHTH, "count": 4, "plan_views": 0}]
    assert os_reading._main_scale(notes, HALF)["label"] == EIGHTH
    notes = [{"label": QUARTER, "count": 1, "plan_views": 1}, {"label": EIGHTH, "count": 4, "plan_views": 0}]
    assert os_reading._main_scale(notes, None)["label"] == QUARTER
    # a tie goes to the smaller drawing scale (details are drawn larger)
    notes = [{"label": HALF, "count": 2, "plan_views": 0}, {"label": EIGHTH, "count": 2, "plan_views": 0}]
    assert os_reading._main_scale(notes, None)["label"] == EIGHTH
    assert os_reading._main_scale([], HALF) is None


@pytest.mark.plan_reading_locked
def test_mixed_sheet_suggests_the_majority_scale_and_set_scale_accepts_it(client, monkeypatch):
    _account(monkeypatch, False)
    r = client.get(f"/api/projects/{client.pid}/canvas/plan-scale", params={"sheet_id": "elev.pdf"})
    assert r.status_code == 200, r.text
    got = r.json()["suggestion"]
    assert got["label"] == EIGHTH and got["multi"] is True
    assert {row["label"]: row["count"] for row in got["found_scales"]} == {EIGHTH: 4, HALF: 1, QUARTER: 1}
    h = _agent(client)
    r = client.post(f"/api/projects/{client.pid}/canvas/agent-scale", json={"sheet_id": "elev.pdf", "label": EIGHTH}, headers=h)
    assert r.status_code == 200 and "warning" not in r.json(), r.text
    r = client.post(f"/api/projects/{client.pid}/canvas/agent-scale",
                    json={"sheet_id": "elev.pdf", "label": EIGHTH, "confirm": True}, headers=h)
    assert r.status_code == 200 and r.json()["confirmed_by"] == "agent", r.text
    # a scale the sheet does not print at all is still refused
    r = client.post(f"/api/projects/{client.pid}/canvas/agent-scale",
                    json={"sheet_id": "elev.pdf", "label": '3/16" = 1\'-0"', "confirm": True}, headers=h)
    assert r.status_code == 409, r.text
