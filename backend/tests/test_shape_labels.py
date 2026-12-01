"""Shape labels (phase/area) — pricing-inert by construction + capture field.

Labels are organizational: `shape.label` plus the project-level `shape_labels`
vocabulary ride the annotations payload (schema-light passthrough) and group
reports client-side. The commit path reads only known fields, so a labeled
takeoff must price EXACTLY like its unlabeled twin. The capture layer banks the
label as an additive `shape_label` row field — deliberately absent from
_fingerprint, so a label edit never re-hashes (and re-captures) the corpus.
No Claude, no network.
"""
import json

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
from conftest import put_ann
from modules.estimator_guide.engines import takeoff as takeoff_engine
from modules.estimator_guide.model import (
    FlooringType, Measure, ScopeItem, ScopeStatus, WorksheetModel,
)


def _fixture_model(pid: str) -> WorksheetModel:
    m = WorksheetModel(project_id=pid, project_name="Maple")
    m.scope_items = [
        ScopeItem(id="SI-lvt", finish_tag="LVT-1", flooring_type=FlooringType.lvt,
                  status=ScopeStatus.present, measure=Measure(area_sf=10)),
    ]
    takeoff_engine.run_takeoff(m)
    return m


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    # two identical projects: p1 commits the LABELED twin, p2 the unlabeled one
    for pid in ("p1", "p2"):
        (tmp_path / pid).mkdir()
        (tmp_path / pid / "project.json").write_text(json.dumps({"id": pid, "name": "Maple"}))
        import pdfdoc
        source = tmp_path / pid / 'source'
        source.mkdir()
        with pdfdoc.open() as pdf:
            pdf.new_page(width=400, height=450)
            pdf.save(source/'A1.pdf')
        (tmp_path / pid / "model.json").write_text(
            json.dumps(_fixture_model(pid).model_dump(by_alias=True)))
    return TestClient(main.app), tmp_path


def _ann(labeled: bool) -> dict:
    """Identical geometry/conditions either way; `labeled` adds shape.label +
    the shape_labels vocabulary and NOTHING else."""
    shapes = [
        {"id": "s1", "condition_id": "c1", "sheet_id": "A1.pdf", "measure_role": "floor_area",
         "verts_norm": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3], [0.1, 0.3]],
         "computed": {"area_sf": 300, "perimeter_lf": 70}},
        {"id": "s2", "condition_id": "c1", "sheet_id": "A1.pdf", "measure_role": "deduct",
         "verts_norm": [[0.2, 0.15], [0.3, 0.15], [0.3, 0.25], [0.2, 0.25]],
         "computed": {"area_sf": 50}},
        {"id": "s3", "condition_id": "c1", "sheet_id": "A1.pdf", "measure_role": "count",
         "verts_norm": [[0.5, 0.5]], "computed": {"count": 1}},
    ]
    if labeled:
        shapes[0]["label"] = "Phase 1"
        shapes[1]["label"] = "Phase 2"
        # s3 deliberately unlabeled — mixed takeoffs are the normal case
    return {
        "units": "imperial",
        "sheets": [{"sheet_id": "A1.pdf", "units_per_px": 1/12}],
        "conditions": [{"id": "c1", "finish_tag": "LVT-1", "flooring_type": "lvt",
                        "substrate": "concrete"}],
        **({"shape_labels": ["Phase 1", "Phase 2"]} if labeled else {}),
        "shapes": shapes,
    }


def _rows(tmp, pid="p1"):
    p = tmp / pid / "takeoff_labels.jsonl"
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


def _measures(tmp, pid):
    saved = json.loads((tmp / pid / "model.json").read_text())
    return sorted(
        (s["finish_tag"], s["measure"].get("area_sf"), s["measure"].get("perimeter_lf"),
         s["measure"].get("count"))
        for s in saved["scope_items"]
    )


def test_labeled_and_unlabeled_twins_commit_identical_totals(client):
    """The pricing-inert guarantee: labels must never move a number."""
    c, tmp = client
    assert put_ann(c, _ann(labeled=True)).status_code == 200
    assert c.put("/api/projects/p2/canvas/annotations", json=_ann(labeled=False)).status_code == 200
    r1 = c.post("/api/projects/p1/canvas/commit")
    r2 = c.post("/api/projects/p2/canvas/commit")
    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.json()["committed"] == r2.json()["committed"]
    # and the persisted worksheets agree measure-for-measure
    assert _measures(tmp, "p1") == _measures(tmp, "p2")
    # sanity: the labeled twin really committed the deduction math (300−50, 1 EA)
    committed = {x["finish_tag"]: x for x in r1.json()["committed"]}
    assert committed["LVT-1"]["area_sf"] == 250 and committed["LVT-1"]["count"] == 1


def test_annotations_round_trip_carries_shape_labels(client):
    """shape_labels + per-shape label survive PUT → GET (passthrough store)."""
    c, _ = client
    put_ann(c, _ann(labeled=True))
    got = c.get("/api/projects/p1/canvas/annotations").json()
    assert got["shape_labels"] == ["Phase 1", "Phase 2"]
    by_id = {s["id"]: s for s in got["shapes"]}
    assert by_id["s1"]["label"] == "Phase 1" and by_id["s2"]["label"] == "Phase 2"
    assert "label" not in by_id["s3"]
    assert got["units"] == "imperial"   # buildPayload's non-negotiable key


def test_capture_row_carries_shape_label(client):
    """Every captured row banks the label additively; unlabeled/garbage → ''."""
    c, tmp = client
    ann = _ann(labeled=True)
    ann["shapes"].append({  # whitespace label — backend stays defensive even though the UI can't produce it
        "id": "s4", "condition_id": "c1", "sheet_id": "A1.pdf", "measure_role": "count",
        "verts_norm": [[0.6, 0.6]], "computed": {"count": 1}, "label": "   "})
    r = put_ann(c, ann)
    assert r.status_code == 200 and r.json()["captured"] == 4
    by_id = {row["shape_id"]: row for row in _rows(tmp)}
    assert by_id["s1"]["shape_label"] == "Phase 1"
    assert by_id["s2"]["shape_label"] == "Phase 2"
    assert by_id["s3"]["shape_label"] == ""      # unlabeled shape
    assert by_id["s4"]["shape_label"] == ""      # whitespace-only never reaches the corpus


def test_label_edit_never_refingerprints(client):
    """The do-NOT-fingerprint rule: labeling an already-captured shape appends
    nothing — otherwise every label edit would one-time re-capture the corpus."""
    c, tmp = client
    put_ann(c, _ann(labeled=False))
    n = len(_rows(tmp))
    assert n == 3
    r = put_ann(c, _ann(labeled=True))
    assert r.json()["captured"] == 0
    assert len(_rows(tmp)) == n
