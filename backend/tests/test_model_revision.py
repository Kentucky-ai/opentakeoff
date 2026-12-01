"""P1-T2: revisions come from disk, and polling never derives the estimate."""
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

import main
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Maple Clinic"}))
    return TestClient(main.app)


def test_revision_bumps_survives_reload_and_ignores_caller_counter(ws):
    model = WorksheetModel(project_id="p1")
    assert pipeline.save_model("p1", model, by="Dana") == 1
    first = pipeline.load_model("p1")
    assert first.rev == 1 and first.updated_by == "Dana" and first.updated_at
    stale = model.model_copy(deep=True)
    first.rev = 900
    assert pipeline.save_model("p1", first, by="Alex") == 2
    stale.rev = 0
    assert pipeline.save_model("p1", stale, by="Dana") == 3
    loaded = pipeline.load_model("p1")
    assert loaded.rev == 3 and loaded.updated_by == "Dana"
    assert loaded.updated_at >= first.updated_at


def test_revision_endpoint_matches_model_and_has_no_derivation_side_effects(ws, monkeypatch):
    pipeline.save_model("p1", WorksheetModel(project_id="p1"), by="Dana")
    model = ws.get("/api/projects/p1/model").json()
    def unexpected(*args):
        pytest.fail("revision polling loaded or derived the full model")
    monkeypatch.setattr(pipeline, "load_model", unexpected)
    response = ws.get("/api/projects/p1/model/rev")
    assert response.status_code == 200
    assert response.json() == {key: model[key] for key in ("rev", "updated_by", "updated_at")}


def test_legacy_model_without_revision_starts_from_zero(ws):
    path = pipeline.model_path("p1")
    path.write_text(json.dumps({"project_id": "p1"}))
    assert ws.get("/api/projects/p1/model/rev").json() == {"rev": 0, "updated_by": "", "updated_at": ""}
    model = pipeline.load_model("p1")
    assert model.rev == 0
    assert pipeline.save_model("p1", model) == 1


def test_concurrent_saves_get_consecutive_revisions(ws):
    def save(i):
        return pipeline.save_model("p1", WorksheetModel(project_id="p1"), by=f"Seat {i}")
    with ThreadPoolExecutor(max_workers=8) as pool:
        revisions = list(pool.map(save, range(40)))
    assert sorted(revisions) == list(range(1, 41))
    assert pipeline.load_model("p1").rev == 40


def test_missing_and_unsafe_projects_return_404(ws):
    assert ws.get("/api/projects/p1/model/rev").status_code == 404
    assert ws.get("/api/projects/unknown/model/rev").status_code == 404
    assert pipeline.model_revision("../outside") is None


@pytest.mark.anonymous
def test_revision_poll_requires_authentication(ws):
    pipeline.save_model("p1", WorksheetModel(project_id="p1"))
    assert ws.get("/api/projects/p1/model/rev").status_code == 401


def _own_revs(response, project_id="p1") -> list[int]:
    raw = response.headers.get("x-model-revs", "")
    return [int(rev) for pid, _, rev in (item.partition(":") for item in raw.split(",") if item) if pid == project_id]


def test_own_consecutive_whole_model_writes_advance_by_the_returned_revision(ws):
    """The #43 repro. One estimator changes container rounding, then attic stock, both from
    the revision the page held when the first field was focused. The server is right to
    refuse the second as stale; what was missing is a way for the tab to know that the
    revision in between was its OWN, so it can advance instead of showing an
    "Updated by <you>" banner and sending the stale baseline."""
    pipeline.save_model("p1", WorksheetModel(project_id="p1"), by="Dana")
    first = ws.post("/api/projects/p1/container-rounding", json={"mode": "job", "base_rev": 1})
    assert first.status_code == 200, first.text
    assert _own_revs(first) == [2] and first.json()["rev"] == 2
    stale = ws.post("/api/projects/p1/attic-stock", json={"requirements": [], "base_rev": 1})
    assert stale.status_code == 409 and stale.json()["detail"]["error"] == "stale_model_rev"
    assert "x-model-revs" not in stale.headers            # a refused write produced nothing
    second = ws.post("/api/projects/p1/attic-stock", json={"requirements": [], "base_rev": _own_revs(first)[-1]})
    assert second.status_code == 200 and _own_revs(second) == [3]


def test_revision_header_names_only_this_requests_saves(ws):
    pipeline.save_model("p1", WorksheetModel(project_id="p1"), by="Dana")
    assert "x-model-revs" not in ws.get("/api/projects/p1/model").headers   # reads produce no revision
    mine = ws.post("/api/projects/p1/edit", json={"target": "notes", "fields": {"notes": "mine"}, "base_rev": 1})
    pipeline.save_model("p1", pipeline.load_model("p1"), by="Alex")         # somebody else, outside any request
    theirs_then_mine = ws.post("/api/projects/p1/edit", json={"target": "notes", "fields": {"notes": "again"}})
    assert _own_revs(mine) == [2]
    assert _own_revs(theirs_then_mine) == [4]                             # rev 3 is Alex's, never reported as ours
