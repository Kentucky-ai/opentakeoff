"""RFIs and alternates on a manual project: a takeoff drawn by hand, no parsed documents, so no estimate model on disk.
They answered 404 "no model - run parse first" (MCP sweep-15). A blank model is read for an existing project and seeded
by the first write, as the canvas's Send to estimate does; an unknown project is still a 404."""
import json

import pytest
from fastapi.testclient import TestClient

import main
import store
from modules.estimator_guide import pipeline


@pytest.fixture
def manual(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Clinic"}))
    assert pipeline.load_model("p1") is None            # no parse, no model
    return TestClient(main.app)


def test_reads_are_empty_not_404(manual):
    empty = manual.get("/api/projects/p1/rfis").json()
    assert empty["rfis"] == [] and empty["rev"] == 0
    alts = manual.get("/api/projects/p1/alternates")
    assert alts.status_code == 200
    assert alts.json()["alternates"] == [] and alts.json()["base_bid_total"] == 0
    assert pipeline.load_model("p1") is None             # reading creates nothing


def test_an_rfi_can_be_raised_listed_resolved_and_packaged(manual):
    assert manual.get("/api/projects/p1/rfi-package").status_code == 404      # nothing open yet, said so
    made = manual.post("/api/projects/p1/rfi", json={"title": "Corridor LVT-1 or LVT-2?", "rationale": "plan and schedule differ"})
    assert made.status_code == 200, made.text
    rfis = manual.get("/api/projects/p1/rfis").json()["rfis"]
    assert [r["title"] for r in rfis] == ["Corridor LVT-1 or LVT-2?"]
    assert pipeline.load_model("p1") is not None         # the first write seeded the model
    package = manual.get("/api/projects/p1/rfi-package")
    assert package.status_code == 200 and "Corridor LVT-1 or LVT-2?" in package.json()["body"]
    resolved = manual.patch(f"/api/projects/p1/rfi/{rfis[0]['id']}", json={"status": "resolved", "resolution_note": "LVT-1"})
    assert resolved.status_code == 200
    assert manual.get("/api/projects/p1/rfis").json()["rfis"][0]["status"] == "resolved"
    assert manual.get("/api/projects/p1/rfi-package").status_code == 404     # none open any more


def test_an_alternate_can_be_recorded_and_updated_by_label(manual):
    made = manual.post("/api/projects/p1/alternates", json={"label": "ALT 1", "description": "Upgrade corridor", "kind": "add"})
    assert made.status_code == 200, made.text
    assert made.json()["id"] == "alt-1"
    again = manual.post("/api/projects/p1/alternates", json={"label": "ALT 1", "kind": "deduct"})   # the label updates it, no twin
    assert [(a["id"], a["kind"]) for a in again.json()["alternates"]] == [("alt-1", "deduct")]
    assert manual.post("/api/projects/p1/alternates", json={"kind": "add"}).status_code == 422          # a label is required
    assert manual.post("/api/projects/p1/alternates", json={"label": "ALT 2", "kind": "sideways"}).status_code == 422


def test_unknown_project_and_unknown_rfi_are_still_404(manual):
    assert manual.get("/api/projects/nope/rfis").status_code == 404
    assert manual.get("/api/projects/nope/alternates").status_code == 404
    assert manual.post("/api/projects/nope/rfi", json={"title": "x"}).status_code == 404
    assert manual.patch("/api/projects/p1/rfi/RFI-none", json={"status": "resolved"}).status_code == 404
    assert manual.delete("/api/projects/p1/rfi/RFI-none").status_code == 404
