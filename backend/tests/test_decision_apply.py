"""Apply a question's answer to the takeoff and the estimate (decision_apply, audit #28): the preview names the shapes
that move and, for kept ones, the estimate lines and dollars that change; applying moves them (or dismisses a
suggestion the answer leaves out) and is refused when there is nothing to apply. Fictional fixtures only."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import config
import decision_apply
import main
import pricing
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateLine, Measure, ScopeItem, WorksheetModel

SHEET = "Fixture-Clinic.pdf#2"
CITE = [{"sheet_id": SHEET, "sheet_label": "A161", "bbox_norm": [0.1, 0.1, 0.3, 0.3]}]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(pricing, "load_pricing", lambda *a, **k: {"source": "fixture", "items": {"cpt-1 carpet": 4, "rf-2 rubber": 9}})
    return TestClient(main.app)


def _lines(model):
    """A stand-in takeoff engine: one finish line per scope item, priced per SF."""
    model.estimate_lines = [EstimateLine(id=f"EL-{i}", scope_item_ref=s.id, finish_tag=s.finish_tag,
                                         item=f"{s.finish_tag} {'carpet' if s.finish_tag == 'CPT-1' else 'rubber'}",
                                         role="finish", unit="sf", qty=s.measure.area_sf)
                            for i, s in enumerate(model.scope_items)]
    return model


def _setup(client, monkeypatch, *, reviewed=True):
    from modules.estimator_guide.engines import takeoff as takeoff_engine
    monkeypatch.setattr(takeoff_engine, "run_takeoff", _lines)
    pid = client.post("/api/projects", json={"name": "Apply fixture"}).json()["id"]
    model = WorksheetModel(project_id=pid, labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0, freight_rate_pct=0,
                           scope_items=[ScopeItem(id="s1", finish_tag="CPT-1", measure=Measure(area_sf=300)),
                                        ScopeItem(id="s2", finish_tag="RF-2", measure=Measure(area_sf=100))])
    pipeline.save_model(pid, _lines(model))
    with main.project_write_lock(pid), main._ANN_LOCK:
        ann = main._read_annotations(pid)
        ann["conditions"] = [{"id": "c-cpt", "finish_tag": "CPT-1"}, {"id": "c-rf", "finish_tag": "RF-2"}]
        ann["shapes"] = [{"id": "shp-1", "sheet_id": SHEET, "condition_id": "c-cpt", "measure_role": "floor_area",
                          "verts_norm": [[.1, .1], [.3, .1], [.3, .3], [.1, .3]], "computed": {"area_sf": 120},
                          **({} if reviewed else {"origin": {"reviewed": False}})}]
        main._write_annotations(pid, ann, server_state=True)
    body = {"title": "Floor finish for room 104: the hatch reads as RF-2", "context": "hatch read below the bar",
            "options": [{"label": "CPT-1", "citations": CITE}, {"label": "RF-2", "citations": CITE},
                        {"label": "Not in scope (existing)", "citations": CITE}],
            "relates_to": {"sheets": [SHEET], "shapes": ["shp-1"], "option_codes": ["CPT-1", "RF-2", "-"],
                           "option_conditions": ["c-cpt", "", ""]}}
    q = client.post(f"/api/projects/{pid}/questions", json=body).json()["question"]
    return pid, q["id"]


def test_the_preview_shows_the_lines_and_dollars_a_kept_move_changes(client, monkeypatch):
    pid, qid = _setup(client, monkeypatch)
    out = client.get(f"/api/projects/{pid}/questions/{qid}/apply", params={"choice": "B"}).json()
    assert out["applicable"] and out["option"] == "RF-2" and out["carried"] == "A"
    assert out["moves"] == [{"shape_id": "shp-1", "sheet_id": SHEET, "unit": "SF", "qty": 120.0, "kept": True,
                             "from": {"condition_id": "c-cpt", "tag": "CPT-1"}, "to": {"condition_id": "c-rf", "tag": "RF-2"}}]
    est = out["estimate"]
    by_item = {line["item"]: line for line in est["lines"]}
    assert by_item["CPT-1 carpet"]["qty_after"] == 180 and by_item["RF-2 rubber"]["qty_after"] == 220
    assert est["delta"] == pytest.approx(120 * (9 - 4))
    # nothing changed yet
    assert main._read_annotations(pid)["shapes"][0]["condition_id"] == "c-cpt"


def test_applying_moves_the_shape_and_a_second_apply_has_nothing_to_do(client, monkeypatch):
    pid, qid = _setup(client, monkeypatch)
    monkeypatch.setattr(main, "_commit_annotations", lambda *a, **k: {})
    r = client.post(f"/api/projects/{pid}/questions/{qid}/apply", json={"choice": "B"})
    assert r.status_code == 200, r.text
    assert r.json()["moved"] == 1 and r.json()["target"] == {"condition_id": "c-rf", "tag": "RF-2"}
    assert main._read_annotations(pid)["shapes"][0]["condition_id"] == "c-rf"
    again = client.get(f"/api/projects/{pid}/questions/{qid}/apply", params={"choice": "B"}).json()
    assert again["applicable"] is False and again["already"]
    assert client.post(f"/api/projects/{pid}/questions/{qid}/apply", json={"choice": "B"}).status_code == 409


def test_a_kept_move_is_sent_to_the_estimate_through_the_canvas_commit(client, monkeypatch):
    """No stub for the commit: the moved kept quantity reaches the estimate the way the canvas sends it."""
    pid, qid = _setup(client, monkeypatch)
    r = client.post(f"/api/projects/{pid}/questions/{qid}/apply", json={"choice": "B"})
    assert r.status_code == 200, r.text
    model = pipeline.load_model(pid)
    by_tag = {s.finish_tag: s.measure.area_sf for s in model.scope_items}
    assert by_tag.get("RF-2") == pytest.approx(120)          # the canvas now carries RF-2's 120 SF, committed
    assert r.json()["bid_total_after"] is not None


def test_a_suggestion_moves_without_touching_the_estimate_and_leave_out_dismisses_it(client, monkeypatch):
    pid, qid = _setup(client, monkeypatch, reviewed=False)
    out = client.get(f"/api/projects/{pid}/questions/{qid}/apply", params={"choice": "B"}).json()
    assert out["estimate"] == {"changes": False, "lines": [],
                               "note": "These are still suggestions: the estimate changes when you keep them."}
    out = client.get(f"/api/projects/{pid}/questions/{qid}/apply", params={"choice": "C"}).json()
    assert out["applicable"] and out["leave_out"]
    assert client.post(f"/api/projects/{pid}/questions/{qid}/apply", json={"choice": "C"}).json()["dismissed"] == 1
    assert main._read_annotations(pid)["shapes"] == []


def test_a_kept_item_is_never_deleted_by_an_answer_and_an_unanswered_question_asks_first(client, monkeypatch):
    pid, qid = _setup(client, monkeypatch)
    out = client.get(f"/api/projects/{pid}/questions/{qid}/apply", params={"choice": "C"}).json()
    assert out["applicable"] is False and "already kept" in out["why"]
    assert client.get(f"/api/projects/{pid}/questions/{qid}/apply").status_code == 409     # no answer, no choice


def test_an_agent_cannot_apply_an_answer(client, monkeypatch):
    pid, qid = _setup(client, monkeypatch)
    monkeypatch.setattr(config, "AGENT_TOKEN", "tok-agent", raising=False)
    agent = TestClient(main.app)
    agent.cookies.clear()
    agent.headers.update({"x-spline-agent-token": "tok-agent"})
    assert agent.post(f"/api/projects/{pid}/questions/{qid}/apply", json={"choice": "B"}).status_code == 403
    assert decision_apply.plan({"shapes": [], "conditions": []}, type("Q", (), {"relates_to": {}})(), 0)["applicable"] is False


def test_an_answer_that_removes_a_placeholder_row_takes_it_off_the_condition(client, monkeypatch):
    # Retest 2026-11-21: "Not needed on this job / by others — remove the placeholder" told the estimator to change the
    # estimate by hand. A question about a condition's build-up row now applies: the row comes off the condition.
    pid, _ = _setup(client, monkeypatch)
    with main.project_write_lock(pid), main._ANN_LOCK:
        ann = main._read_annotations(pid)
        ann["conditions"][0]["buildup"] = [{"key": "bld-fin", "item": "Fictional carpet", "role": "finish"},
                                           {"key": "bld-adh", "item": "Adhesive — not named", "role": "adhesive"}]
        main._write_annotations(pid, ann, server_state=True)
    body = {"title": "Adhesive for the carpet — product unresolved", "context": "no product named",
            "options": [{"label": "Name the product on the condition", "citations": CITE},
                        {"label": "Not needed on this job / by others", "citations": CITE},
                        {"label": "Ask the architect (RFI)", "citations": CITE}],
            "relates_to": {"rows": ["bld-adh"], "conditions": ["c-cpt"]}}
    qid = client.post(f"/api/projects/{pid}/questions", json=body).json()["question"]["id"]
    keep = client.get(f"/api/projects/{pid}/questions/{qid}/apply", params={"choice": "A"}).json()
    assert keep["applicable"] is False                                          # carrying the row changes nothing
    pre = client.get(f"/api/projects/{pid}/questions/{qid}/apply", params={"choice": "B"}).json()
    assert pre["applicable"] is True and pre["remove"][0]["row_key"] == "bld-adh"
    r = client.post(f"/api/projects/{pid}/questions/{qid}/apply", json={"choice": "B"})
    assert r.status_code == 200, r.text
    assert r.json()["removed"] == ["Adhesive — not named"]
    with main.project_write_lock(pid), main._ANN_LOCK:
        rows = [x["key"] for x in main._read_annotations(pid)["conditions"][0]["buildup"]]
    assert rows == ["bld-fin"]


def test_an_answer_never_moves_an_area_into_a_base_condition(client, monkeypatch):
    # W2: a takeoff moves only to a condition that measures it — a floor outline answered as the base RB-1 (LF only)
    pid, qid = _setup(client, monkeypatch)
    with main.project_write_lock(pid), main._ANN_LOCK:
        ann = main._read_annotations(pid)
        ann["conditions"][1] = {"id": "c-rf", "finish_tag": "RF-2", "flooring_type": "base"}
        main._write_annotations(pid, ann, server_state=True)
    out = client.get(f"/api/projects/{pid}/questions/{qid}/apply", params={"choice": "B"}).json()
    assert out["applicable"] is False and "RF-2" in out["why"] and "LF" in out["why"], out
    r = client.post(f"/api/projects/{pid}/questions/{qid}/apply", json={"choice": "B"})
    assert r.status_code == 409, r.text
    assert main._read_annotations(pid)["shapes"][0]["condition_id"] == "c-cpt"
