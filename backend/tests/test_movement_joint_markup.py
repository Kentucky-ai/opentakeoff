"""The movement-joint markup — a line the agent can draw on the plan.

TCNA EJ171 movement joints have to be SHOWN on the marked set, not just carried
in the bid — the installer works from the drawing. Every markup the agent could place was a
region or a point — cloud, highlight, text, callout — so there was no way to say
WHERE a joint runs, which is the entire instruction to the installer.
"""
import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import canvas_export
import config
import main
import store


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(config, "AGENT_TOKEN", "tok-agent", raising=False)
    return TestClient(main.app)


HDR = {"x-spline-agent-token": "tok-agent"}


def _project(client):
    pid = client.post("/api/projects", json={"name": "Joint markup"}).json()["id"]
    client.put(f"/api/projects/{pid}/canvas/annotations",
               json={"sheets": [{"sheet_id": "S1"}], "conditions": [], "shapes": []})
    return pid


def _post(client, pid, **body):
    # The agent calls: its own client with the token header and no human session
    # (a session cookie would win over the header and make this a human call).
    agent = TestClient(main.app)
    agent.cookies.clear()
    return agent.post(f"/api/projects/{pid}/canvas/agent-markups",
                       json={"sheet_id": "S1", **body}, headers=HDR)


def test_a_joint_records_both_ends_and_is_dashed(client):
    pid = _project(client)
    r = _post(client, pid, type="joint", text="EJ171", **{"from": [0.2, 0.4], "to": [0.8, 0.4]})
    assert r.status_code == 200, r.text
    assert r.json()["type"] == "joint"
    m = client.get(f"/api/projects/{pid}/canvas/annotations").json()["markups"][-1]
    assert m["from"] == [0.2, 0.4] and m["to"] == [0.8, 0.4]
    assert m["line_style"] == "dashed"      # a joint is dashed on every set that draws one


def test_a_joint_without_both_ends_is_refused(client):
    pid = _project(client)
    r = _post(client, pid, type="joint", **{"from": [0.2, 0.4]})
    assert r.status_code == 422
    assert "from" in r.json()["detail"] and "to" in r.json()["detail"]


def test_a_zero_length_joint_is_refused(client):
    """It would draw nothing — a misfire, not a joint."""
    pid = _project(client)
    r = _post(client, pid, type="joint", **{"from": [0.3, 0.3], "to": [0.3, 0.3]})
    assert r.status_code == 422


def test_a_joint_end_off_the_sheet_is_refused_not_clamped(client):
    pid = _project(client)
    r = _post(client, pid, type="joint", **{"from": [0.2, 0.4], "to": [1.4, 0.4]})
    assert r.status_code == 422
    assert "off-sheet" in r.json()["detail"]


def test_the_marked_set_burns_the_joint(tmp_path):
    """Carried in the bid but absent from the marked set is not 'on the plan'."""
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    ctx = canvas_export._PageCtx(page, dark=False, units="imperial")
    before = len(page.get_drawings())
    canvas_export._draw_markup(
        ctx, {"type": "joint", "from": [0.2, 0.5], "to": [0.8, 0.5], "text": "EJ171"})
    after = page.get_drawings()
    assert len(after) > before                      # the shaft + two end ticks landed
    assert "EJ171" in page.get_text()               # and it is labelled
    doc.close()


def test_the_marked_set_labels_an_untexted_joint_EJ(tmp_path):
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    ctx = canvas_export._PageCtx(page, dark=False, units="imperial")
    canvas_export._draw_markup(ctx, {"type": "joint", "from": [0.2, 0.5], "to": [0.8, 0.5]})
    assert "EJ" in page.get_text()
    doc.close()
