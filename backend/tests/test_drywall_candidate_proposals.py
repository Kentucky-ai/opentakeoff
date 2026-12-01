"""Owned straight source runs become scoped pencils under existing authored inputs."""
import copy
import hashlib

import pytest
from fastapi.testclient import TestClient
import config
import main
import store
import suites
from agent_runtime import candidates
from modules.estimator_guide import pipeline
from pdf_fixtures import Document
from test_assembly_library import client
from test_assisted_drywall import authored

TOKEN = "owned-drywall-proposal-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
ROOT = "/api/projects/p1/canvas/agent-candidates"


@pytest.fixture
def prepared(client, monkeypatch):
    authored(client, priced=True)
    path = store.PROJECTS_DIR / "p1/source/A101.pdf"
    doc = Document(); page = doc.new_page(width=500,height=300)
    page.draw_line((50,150),(450,150),color=(0,0,0),width=1)
    doc.save(path)
    store.update_project("p1",source_files=[{"name":"A101.pdf","sha256":hashlib.sha256(path.read_bytes()).hexdigest()}])
    ann = main._read_annotations("p1")
    ann["shapes"] = []
    main._write_annotations("p1",ann,server_state=True)
    monkeypatch.setattr(config,"AGENT_TOKEN",TOKEN)
    agent = TestClient(main.app); agent.cookies.clear()
    return client, agent


def trace(agent):
    response = agent.post(ROOT+"/analyze/trace_line",json={"sheet_id":"A101.pdf","point":[.5,.5]},headers=HDR)
    response.raise_for_status()
    result = response.json()
    assert result["candidate_count"] == 1, result
    return result["candidate_id"]


def propose(agent, identity, **extra):
    return agent.post(ROOT+"/propose",json={"candidate_ids":[identity],"condition_id":"wall",**extra},headers=HDR)


def test_actual_traced_run_is_cited_pencil_then_uses_existing_human_acceptance_and_pricing(prepared):
    human, agent = prepared
    identity = trace(agent)
    before = pipeline.model_bytes("p1")
    response = propose(agent,identity)
    response.raise_for_status()
    result = response.json()
    assert result["pending_review"] is True and result["verification"] == "geometry_checked"
    assert result["quantities"][0]["area_sf"] == 160
    assert result["quantities"][0]["drywall_board_sf"] == 640
    assert pipeline.model_bytes("p1") == before
    ann = main._read_annotations("p1")
    wall = ann["shapes"][0]
    assert wall["measure_role"] == "surface_area" and wall["height_ft"] == 8
    assert wall["origin"]["candidate_id"] == identity and wall["origin"]["source_hash"]
    assert wall["origin"]["drywall_proposal"]["semantic_verification"] == "not_graded"
    assert "openings" in wall["origin"]["drywall_proposal"]["required_reviews"]
    assert propose(agent,identity).json()["replayed"]
    assert human.post("/api/projects/p1/canvas/commit").status_code == 409
    accepted = copy.deepcopy(ann)
    accepted["shapes"][0]["origin"]["reviewed"] = True
    accepted["shapes"][0]["drywall_openings"] = [{"id":"door","start_ft":2,"width_ft":3,"sill_ft":0,"head_ft":7}]
    human.put("/api/projects/p1/canvas/annotations",json={**accepted,"base_rev":ann["rev"]}).raise_for_status()
    human.post("/api/projects/p1/canvas/commit").raise_for_status()
    model = pipeline.load_model("p1")
    assert model.scope_items[0].measure.wall_sf == 139
    assert model.estimate_lines[0].qty == 20
    assert human.post("/api/projects/p1/priced-estimate").json()["lines"][0]["extended"] == 200


@pytest.mark.parametrize("fault",["suite_off","foreign_package","ownership","phase","height","inputs","source"])
def test_invalid_or_stale_selection_writes_nothing(prepared,fault):
    human, agent = prepared
    identity = trace(agent)
    ann = main._read_annotations("p1")
    if fault == "suite_off": suites.set_enabled({"flooring"})
    if fault == "foreign_package": ann["conditions"][0]["work_package_id"] = "other"
    if fault == "height": ann["conditions"][0]["height_ft"] = 0
    if fault == "inputs": ann["conditions"][0]["params"]["layers"] = 10
    if fault in ("ownership","phase"):
        record = store.get_project("p1")
        record["work_packages"][0]["scope_ownership" if fault=="ownership" else "phase"] = "by_others" if fault=="ownership" else "demolition"
        store.update_project("p1",work_packages=record["work_packages"])
    if fault == "source":
        path = store.PROJECTS_DIR / "p1/source/A101.pdf"
        path.write_bytes(path.read_bytes()+b"\n%new revision\n")
    main._write_annotations("p1",ann,server_state=True)
    original = main._read_annotations("p1")
    response = propose(agent,identity)
    assert response.status_code in (409,422), response.text
    assert main._read_annotations("p1") == original


def test_changed_authored_inputs_refuse_acceptance_without_erasing_proposal(prepared):
    human, agent = prepared
    propose(agent,trace(agent)).raise_for_status()
    ann = main._read_annotations("p1")
    changed = copy.deepcopy(ann)
    changed["conditions"][0]["height_ft"] = 10
    changed["shapes"][0]["origin"]["reviewed"] = True
    response = human.put("/api/projects/p1/canvas/annotations",json={**changed,"base_rev":ann["rev"]})
    assert response.status_code == 409 and "Wall inputs changed" in response.text
    assert main._read_annotations("p1") == ann


def test_bent_run_requires_separate_review(prepared):
    human, agent = prepared
    identity = trace(agent)
    ann = main._read_annotations("p1")
    ann[candidates.KEY][identity]["geometry"] = [[.1,.5],[.5,.5],[.9,.7]]
    main._write_annotations("p1",ann,server_state=True)
    response = propose(agent,identity)
    assert response.status_code == 422 and "straight" in response.text
    assert main._read_annotations("p1")["shapes"] == []


def cite_specification():
    path = store.PROJECTS_DIR / "p1/source/specifications.pdf"
    doc = Document(); doc.new_page().insert_text((50,50),"OWNED WALL REFERENCE: TYPE W1 - 8 FT")
    doc.save(path)
    record = store.get_project("p1")
    ref = {"file":"specifications.pdf","sheet_id":"specifications.pdf","page":1,"sha256":hashlib.sha256(path.read_bytes()).hexdigest()}
    store.update_project("p1",source_files=[*record["source_files"],{"name":ref["file"],"sha256":ref["sha256"]}])
    ann = main._read_annotations("p1")
    ann["conditions"][0]["parameter_metadata"]["height_ft"] = {"dimension":"length","unit":"ft","origin":"user","source_refs":[ref]}
    main._write_annotations("p1",ann,server_state=True)
    return path


def test_closed_specification_sheet_remains_cited_in_proposal_and_saved_quantities(prepared):
    human, agent = prepared
    path = cite_specification()
    propose(agent,trace(agent)).raise_for_status()
    ann = main._read_annotations("p1")
    wall = ann["shapes"][0]
    assert wall["origin"]["drywall_proposal"]["input_citations"]["height_ft"][0]["file"] == "specifications.pdf"
    wall["origin"]["reviewed"] = True
    human.put("/api/projects/p1/canvas/annotations",json={**ann,"base_rev":ann["rev"]}).raise_for_status()
    human.post("/api/projects/p1/canvas/commit").raise_for_status()
    measurement = pipeline.load_model("p1").scope_items[0].measure.wall_measurements[0]
    assert {ref.sheet_id for ref in measurement.source_refs} == {"A101.pdf","specifications.pdf"}
    result = human.get("/api/projects/p1/canvas/quantity-check").json()
    assert result["status"] == "passed"
    path.write_bytes(path.read_bytes()+b"\n%changed requirements\n")
    saved = human.get("/api/projects/p1/verification-artifacts/"+result["artifact_id"]).json()
    assert saved["freshness"] == "stale" and saved["completion_allowed"] is False
    assert human.get("/api/projects/p1/canvas/quantity-check").json()["status"] == "failed"


@pytest.mark.parametrize("when",["proposal","acceptance","publication"])
def test_changed_specification_refuses_dependent_work(prepared,when):
    human, agent = prepared
    path = cite_specification()
    identity = trace(agent)
    if when != "proposal": propose(agent,identity).raise_for_status()
    if when == "publication":
        ann = main._read_annotations("p1"); ann["shapes"][0]["origin"]["reviewed"] = True
        human.put("/api/projects/p1/canvas/annotations",json={**ann,"base_rev":ann["rev"]}).raise_for_status()
    before = main._read_annotations("p1")
    path.write_bytes(path.read_bytes()+b"\n%changed requirements\n")
    if when == "proposal": response = propose(agent,identity)
    elif when == "acceptance":
        ann = copy.deepcopy(before); ann["shapes"][0]["origin"]["reviewed"] = True
        response = human.put("/api/projects/p1/canvas/annotations",json={**ann,"base_rev":ann["rev"]})
    else: response = human.post("/api/projects/p1/canvas/commit")
    assert response.status_code == 409, response.text
    assert main._read_annotations("p1") == before


def test_raw_agent_append_cannot_bypass_disabled_assisted_suite(prepared):
    human, agent = prepared
    suites.set_enabled({"flooring"})
    before = main._read_annotations("p1")
    response = agent.post("/api/projects/p1/canvas/agent-shapes",headers=HDR,json={"shapes":[{
        "condition_id":"wall","sheet_id":"A101.pdf","measure_role":"surface_area","height_ft":8,
        "verts_norm":[[.1,.5],[.9,.5]]}]})
    assert response.status_code == 409
    assert main._read_annotations("p1") == before


def test_reference_page_must_agree_with_its_sheet_key(prepared):
    human, agent = prepared
    cite_specification()
    ann = main._read_annotations("p1")
    ann["conditions"][0]["parameter_metadata"]["height_ft"]["source_refs"][0]["page"] = 2
    main._write_annotations("p1",ann,server_state=True)
    response = propose(agent,trace(agent))
    assert response.status_code == 422 and "file/page" in response.text
    assert main._read_annotations("p1")["shapes"] == []
