"""The Schedules workspace's server half: a person's review of indexed schedule cells (who, when, against which source
text; a re-read cell reports its review stale rather than carrying it over) and the per-row reconciliation of drawn
tag observations, which never become counts."""
import pytest
from fastapi.testclient import TestClient

import config
import main
import otp_users
import schedule_review
import store
from conftest import TEST_ROSTER
from reading import schedule_reconcile, source_links


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("OTP_COLLAB_STORE", "files")
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(otp_users, "roster", lambda: dict(TEST_ROSTER))
    pid = store.create_project("Fictional Schedule Fixture")["id"]
    store.update_project(pid, owner="Pat Manager")
    return TestClient(main.app), pid


def test_a_cell_review_keeps_who_when_and_the_source_text(env):
    client, pid = env
    item = {"sheet": "a.pdf#4", "table_title": "Door Schedule", "row_key": "D101", "column": "HW SET", "state": "verified", "fingerprint": "3"}
    reply = client.post(f"/api/projects/{pid}/schedule-review", json={"items": [item]})
    assert reply.status_code == 200, reply.text
    k = schedule_review.key("a.pdf#4", "Door Schedule", "D101", "HW SET")
    cell = reply.json()["cells"][k]
    assert cell["state"] == "verified" and cell["fingerprint"] == "3" and cell["actor"] == "Pat Manager"
    corrected = client.post(f"/api/projects/{pid}/schedule-review", json={"items": [{**item, "state": None, "value": "3A"}]}).json()
    assert corrected["cells"][k]["value"] == "3A" and corrected["cells"][k]["state"] == "verified"
    assert [h.get("value", h.get("state")) for h in corrected["history"][k]] == ["verified", "3A"]
    cleared = client.post(f"/api/projects/{pid}/schedule-review", json={"items": [{**item, "state": "clear", "value": ""}]}).json()
    assert k not in cleared["cells"] and len(cleared["history"][k]) == 3
    assert client.get(f"/api/projects/{pid}/schedule-review").json()["history"][k][-1]["state"] == "clear"


def test_a_row_can_be_excluded_and_restored_and_bad_items_are_refused(env):
    client, pid = env
    row = {"sheet": "a.pdf#4", "table_title": "Door Schedule", "row_key": "D102", "excluded": True, "reason": "NIC"}
    rk = schedule_review.key("a.pdf#4", "Door Schedule", "D102")
    assert client.post(f"/api/projects/{pid}/schedule-review", json={"items": [row]}).json()["rows"][rk]["reason"] == "NIC"
    assert rk not in client.post(f"/api/projects/{pid}/schedule-review", json={"items": [{**row, "excluded": False}]}).json()["rows"]
    assert client.post(f"/api/projects/{pid}/schedule-review", json={"items": [{**row, "column": "WIDTH"}]}).status_code == 422
    assert client.post(f"/api/projects/{pid}/schedule-review", json={"items": [{"sheet": "a.pdf", "row_key": "D1", "column": "A"}]}).status_code == 422
    assert client.post(f"/api/projects/{pid}/schedule-review", json={"items": [{"sheet": "a.pdf", "row_key": "D1", "column": "A", "state": "bogus"}]}).status_code == 422
    assert client.post(f"/api/projects/{pid}/schedule-review", json={"items": []}).status_code == 422


def _index():
    rows = [{"kind": "row", "id": f"r{k}", "sheet": "a.pdf#4", "table_id": "t1", "row_key": k, "table_title": "DOOR SCHEDULE"} for k in ("D101", "D102", "D103")]
    tags = [
        {"kind": "tag", "id": "g1", "sheet": "a.pdf#2", "text": "D101", "location": "plan", "bbox": [.1, .1, .12, .12], "recognition": "shared_tag_census"},
        {"kind": "tag", "id": "g2", "sheet": "a.pdf#3", "text": "D101", "location": "plan", "bbox": [.3, .3, .32, .32], "multiplier": 2},
        {"kind": "tag", "id": "g3", "sheet": "a.pdf#4", "text": "D101", "location": "table"},
        {"kind": "tag", "id": "g4", "sheet": "a.pdf#2", "text": "D104", "location": "plan", "bbox": [.5, .5, .52, .52]},
        {"kind": "tag", "id": "g5", "sheet": "a.pdf#2", "text": "W7", "location": "plan"},
        {"kind": "tag", "id": "g6", "sheet": "a.pdf#2", "text": "D102", "location": "plan"},
    ]
    nodes = [{"kind": "table", "id": "t1", "sheet": "a.pdf#4", "text": "DOOR SCHEDULE"}, *rows, *tags]
    links = [
        {"kind": "tag_definition", "source": "g1", "targets": ["rD101"], "status": "resolved"},
        {"kind": "tag_definition", "source": "g2", "targets": ["rD101"], "status": "resolved"},
        {"kind": "tag_definition", "source": "g3", "targets": ["rD101"], "status": "resolved"},
        {"kind": "tag_definition", "source": "g4", "targets": [], "status": "unresolved"},
        {"kind": "tag_definition", "source": "g5", "targets": [], "status": "unresolved"},
        {"kind": "tag_definition", "source": "g6", "targets": ["rD102", "rD103"], "status": "ambiguous"},
    ]
    return {"version": source_links.VERSION, "nodes": nodes, "links": links}


def test_reconciliation_counts_plan_observations_per_row_never_table_mentions():
    out = schedule_reconcile.summarize(_index())
    assert out["available"] and "not counted quantities" in out["note"]
    table = out["tables"][0]
    assert table["title"] == "DOOR SCHEDULE"
    d101 = table["rows"]["D101"]
    assert d101["plan"] == 3 and d101["by_sheet"] == {"a.pdf#2": 1, "a.pdf#3": 2} and len(d101["boxes"]) == 2
    assert table["rows"]["D102"]["plan"] == 0 and table["rows"]["D102"]["ambiguous"] == 1
    assert table["rows"]["D103"]["plan"] == 0
    # an ambiguous tag names the other rows it could be, for a specific reason on screen (UX audit #10)
    assert table["rows"]["D102"]["ambiguous_with"] == [{"row": "D103", "table": "DOOR SCHEDULE", "sheet": "a.pdf#4"}]
    assert "ambiguous_with" not in table["rows"]["D101"]
    # a plan tag shaped like this table's rows but in no row is a candidate to check; another shape is not
    assert [u["tag"] for u in table["unscheduled"]] == ["D104"]


def test_reconciliation_without_an_index_says_so():
    assert schedule_reconcile.summarize(None) == {"tables": [], "available": False,
                                                  "note": "The source-links index is not built for the current drawings; rebuild the plan index."}
