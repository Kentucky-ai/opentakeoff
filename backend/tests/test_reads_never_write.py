"""A READ never writes (sweep 06). get_annotations used to book every condition to a work package on every read, which
moved the rev: any read (a second tab, an agent, the MCP server) made the next canvas save a 409 that nobody caused.
The booking is now shown on the copy a read returns and stored by the next write (the one seam, _write_annotations)."""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store

TOKEN = "test-agent-token"
AGENT = {"X-Spline-Agent-Token": TOKEN}
URL = "/api/projects/p1/canvas/annotations"
PACKAGES = [{"id": "general", "label": "General", "trade": "general"},
            {"id": "walls", "label": "Walls", "trade": "drywall", "suite_id": "drywall"}]


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps(
        {"id": "p1", "name": "Maple Clinic", "work_packages": PACKAGES, "active_work_package_id": "general"}))
    return TestClient(main.app)


def _seed(client):
    """A document whose conditions carry no work package (made by an import, an agent or an older version)."""
    conditions = [{"id": "c1", "finish_tag": "PT-1", "trade": "drywall"}, {"id": "c2", "finish_tag": "CPT-1", "trade": "general"}]
    main._ann_path("p1").parent.mkdir(parents=True, exist_ok=True)
    main._ann_path("p1").write_text(json.dumps({"schema": main._ANN_SCHEMA, "project_id": "p1", "sheets": [], "shapes": [],
                                                "conditions": conditions, main._ANN_REV_KEY: 1}))


def _disk(client):
    return json.loads(main._ann_path("p1").read_text())


def test_fifty_reads_leave_the_rev_alone_and_the_next_save_goes_through(ws):
    _seed(ws)
    rev = ws.get(URL).json()["rev"]
    for _ in range(50):
        doc = ws.get(URL).json()
        assert doc["rev"] == rev
        assert ws.get(URL + "/rev").json()["rev"] == rev
    assert ws.get(URL + "/rev").json()["rev"] == rev
    # the booking is on what a read returns, but nothing was written
    assert {c["id"]: c["work_package_id"] for c in doc["conditions"]} == {"c1": "walls", "c2": "general"}
    assert not any(c.get("work_package_id") for c in _disk(ws).get("conditions", []))
    saved = ws.put(URL, json={**doc, "base_rev": rev, "shapes": []})
    assert saved.status_code == 200, saved.text          # no 409 after any number of reads
    assert saved.json()["rev"] == rev + 1
    # and the save stored the booking
    assert {c["id"]: c["work_package_id"] for c in _disk(ws)["conditions"]} == {"c1": "walls", "c2": "general"}


def test_agent_reads_and_the_estimate_do_not_move_the_rev(ws):
    _seed(ws)
    rev = ws.get(URL).json()["rev"]
    for route in ("/api/projects/p1/model", "/api/projects/p1/priced-estimate", "/api/projects/p1/canvas/sheets",
                  "/api/projects/p1/capabilities", "/api/projects/p1/state"):
        ws.get(route, headers=AGENT)
    for _ in range(5):
        assert ws.get(URL, headers=AGENT).json()["rev"] == rev
    assert ws.get(URL + "/rev").json()["rev"] == rev
    assert ws.put(URL, json={"base_rev": rev, "conditions": ws.get(URL).json()["conditions"], "shapes": []}).status_code == 200


def test_a_save_books_a_new_unbooked_condition_without_a_second_write(ws):
    _seed(ws)
    doc = ws.get(URL).json()
    doc["conditions"].append({"id": "c3", "finish_tag": "PT-2", "trade": "drywall"})
    r = ws.put(URL, json={**doc, "base_rev": doc["rev"]})
    assert r.status_code == 200
    assert ws.get(URL + "/rev").json()["rev"] == r.json()["rev"]
    assert {c["id"]: c["work_package_id"] for c in _disk(ws)["conditions"]}["c3"] == "walls"
