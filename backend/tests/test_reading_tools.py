"""Actual upload/index reading APIs, word provenance and read-only snapshot deltas."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
import plan_index
import store
from reading import settings, tools
from reading.settings import ReadingSettings

ROOT=Path(__file__).resolve().parents[2]


@pytest.fixture
def project(tmp_path,monkeypatch):
    if not plan_index.available():
        pytest.skip("actual Node/frontend reader dependencies required")
    monkeypatch.setattr(store,"PROJECTS_DIR",tmp_path)
    folder=tmp_path/"reading-test";folder.mkdir()
    (folder/"project.json").write_text(json.dumps({"id":"reading-test","name":"Fictional Reading","source_files":[]}))
    env={name:"off" for name in settings.ENGINE_VARIABLES.values()}
    env.update(OTP_READ_VECTORGRID="on",OTP_READ_VISIBLE="on")
    config=ReadingSettings.from_env(env)
    monkeypatch.setattr(settings,"SETTINGS",config);monkeypatch.setattr(tools,"SETTINGS",config)
    for key,value in env.items():monkeypatch.setenv(key,value)
    plan_index._reading_suffix.cache_clear()
    client=TestClient(main.app)
    data=(ROOT/"backend/tests/fixtures/synthetic-schedule.pdf").read_bytes()
    result=client.post("/api/projects/reading-test/upload",files=[("files",("fictional.pdf",data,"application/pdf"))])
    assert result.status_code==200 and result.json()["added"]==1,result.text
    plan_index.build("reading-test")
    yield client,folder
    plan_index._reading_suffix.cache_clear()


def test_own_title_block_has_actual_word_box_citation(project):
    client,folder=project
    from pdf_fixtures import Document
    doc=Document();page=doc.new_page()
    page.insert_text((400,580),"SHEET TITLE",fontsize=9)
    page.insert_text((400,604),"FIRST FLOOR PLAN",fontsize=12)
    page.insert_text((510,735),"A-101",fontsize=16)
    response=client.post("/api/projects/reading-test/upload",files=[("files",("title.pdf",doc.tobytes(),"application/pdf"))])
    assert response.status_code==200
    plan_index.build("reading-test")
    named=client.get("/api/projects/reading-test/reading/name-sheets").json()
    result=next(sheet for sheet in named["sheets"] if sheet["sheet"]=="title.pdf")
    assert result["title"]=="FIRST FLOOR PLAN"
    citation=result["title_citations"][0]
    assert citation["source"]=="premium_title_block" and citation["sheet"]=="title.pdf"
    assert .60<citation["bbox"][0]<citation["bbox"][2]<1


def test_title_is_not_cited_from_removed_words_or_ambiguous_boxes():
    page={"items":[["FIRST FLOOR PLAN",.7,.7,.9,.72]],"lines":[["FIRST FLOOR PLAN",[[0,0,16]]]]}
    assert tools.cited_title_block(page,"FIRST FLOOR PLAN")["bbox"]==[.7,.7,.9,.72]
    assert tools.cited_title_block(page,"SECOND FLOOR PLAN") is None
    page["items"].append(["FIRST FLOOR PLAN",.7,.8,.9,.82]);page["lines"].append(["FIRST FLOOR PLAN",[[1,0,16]]])
    assert tools.cited_title_block(page,"FIRST FLOOR PLAN") is None


def test_a_two_line_title_is_cited_past_plan_text_beside_the_title_block():
    # SET04-03 G-002: "REMAIN" from the site plan sits between the title's two lines in page order.
    page={"items":[["LEGEND, GEN. NOTES, AND",.903,.847,.97,.854],["REMAIN",.848,.851,.86,.856],
                   ["ABBREVIATIONS",.903,.856,.95,.863]],
          "lines":[["LEGEND, GEN. NOTES, AND",[[0,0,23]]],["REMAIN",[[1,0,6]]],["ABBREVIATIONS",[[2,0,13]]]]}
    cited=tools.cited_title_block(page,"LEGEND, GEN. NOTES, AND ABBREVIATIONS")
    assert cited and cited["bbox"]==[.903,.847,.97,.863]
    assert tools.cited_title_block(page,"LEGEND, GEN. NOTES, AND REMAIN") is None


def test_indexed_words_preserve_sources_and_line_caps(project):
    client,folder=project
    result=client.get("/api/projects/reading-test/canvas/sheet-lines",params={"sheet":"fictional.pdf","ocr":"auto","max_lines":1})
    assert result.status_code==200,result.text
    body=result.json();assert body["line_count"]==1 and body["truncated"]
    assert body["words"] and all(word["source"]=="text" for word in body["words"])
    assert body["coverage"]["complete"] is False
    invalid=client.get("/api/projects/reading-test/canvas/sheet-lines",params={"sheet":"fictional.pdf","ocr":"maybe"})
    assert invalid.status_code==422


def test_missing_or_stale_index_never_claims_schedule_absence(project,monkeypatch):
    client,folder=project
    monkeypatch.setattr(plan_index,"graph",lambda *_:None)
    result=client.get("/api/projects/reading-test/reading/find-schedule").json()
    # no index: schedules come from the sheets' own text layer (2026-11-21), never claimed complete
    assert not result["coverage"]["complete"]
    assert result["coverage"]["failed"] and not result["coverage"]["absence_claimed"]


def test_saved_takeoff_comparison_is_read_only_and_unknown_is_not_zero(project):
    client,folder=project
    condition={"id":"c1","finish_tag":"TEST-1","multiplier":1,"buildup":[]}
    payload=lambda value:{"units":"imperial","conditions":[condition],"shapes":[{
        "id":"s1","condition_id":"c1","sheet_id":"fictional.pdf","measure_role":"floor_area","computed":{"area_sf":value}}],"markups":[]}
    before=main._write_revision("reading-test","Fictional before",payload(100))
    after=main._write_revision("reading-test","Fictional after",payload(125))
    directory=main._rev_dir("reading-test");bytes_before={path.name:path.read_bytes() for path in directory.iterdir()}
    result=client.get("/api/projects/reading-test/reading/compare-takeoffs",params={"before":before["id"],"after":after["id"]})
    assert result.status_code==200,result.text
    body=result.json();assert body["changes"][0]["delta"]["floor_sf"]==25
    assert body["coverage"]["complete"]
    assert {path.name:path.read_bytes() for path in directory.iterdir()}==bytes_before
    unknown=payload(125);del unknown["shapes"][0]["computed"]
    missing=main._write_revision("reading-test","Fictional unknown",unknown)
    result=client.get("/api/projects/reading-test/reading/compare-takeoffs",params={"before":before["id"],"after":missing["id"]}).json()
    assert result["changes"][0]["delta"] is None and not result["coverage"]["complete"]
    assert client.get("/api/projects/reading-test/reading/compare-takeoffs",params={"before":"../../foreign","after":after["id"]}).status_code==404


@pytest.mark.anonymous
@pytest.mark.parametrize("route",["query-table?row_key=101","find-schedule","name-sheets","sheet-references","schedule-plan-match",
                                    "compare-takeoffs?before=rev_a_b&after=rev_c_d"])
def test_reading_routes_require_authentication(route):
    assert TestClient(main.app).get("/api/projects/missing/reading/"+route).status_code==401


def test_without_an_indexed_read_the_route_runs_no_local_reader(project,monkeypatch):
    """Ink and OCR come with the set's index (the Plan Indexer): a sheet without an indexed read answers the served text
    and says the indexed read is unavailable; no reader sidecar starts here."""
    client,folder=project
    from pdf_fixtures import Document
    from reading import launch
    started=[]
    monkeypatch.setattr(launch,"run_json",lambda *a,**k:started.append(a) or {})
    doc=Document();page=doc.new_page()
    page.insert_text((60,130),"101 OFFICE",fontsize=12)
    path=folder/"source"/"plain.pdf";doc.save(path)
    result=client.get("/api/projects/reading-test/canvas/sheet-lines",params={"sheet":"plain.pdf","ocr":"on"})
    assert result.status_code==200,result.text
    body=result.json()
    assert body["reading_source"]=="legacy_text_fallback" and started==[]
    assert {"sheet":"plain.pdf","reason":"indexed_read_unavailable"} in body["coverage"]["not_searched"]
    assert "101 OFFICE" in [line["text"] for line in body["lines"]]
    # a cached page read before OCR was enabled still does not satisfy ocr:on
    context={"pages":[{"key":"plain.pdf","page":{"items":[],"lines":[]}}]}
    assert tools.indexed_sheet_text(context,"plain.pdf",ocr="on") is None


def test_reading_routes_apply_project_acl_and_allow_owner_reads(project):
    client,folder=project
    import users
    foreign=TestClient(main.app);foreign.cookies.set("spline_session",users.make_token("Sam Estimator"))
    owner=TestClient(main.app);owner.cookies.set("spline_session",users.make_token("Olive Owner"))
    for route in ("query-table?row_key=101","find-schedule","name-sheets","sheet-references","schedule-plan-match"):
        assert foreign.get("/api/projects/reading-test/reading/"+route).status_code==403
        assert owner.get("/api/projects/reading-test/reading/"+route).status_code==200


def test_sheet_lines_with_every_reader_off_is_the_legacy_answer(project,monkeypatch):
    """Reading features off must behave exactly as before: same lines, boxes and keys as sheet_image."""
    client,folder=project
    import sheet_image
    off={name:"off" for name in settings.ENGINE_VARIABLES.values()}
    config=ReadingSettings.from_env(off)
    monkeypatch.setattr(settings,"SETTINGS",config);monkeypatch.setattr(tools,"SETTINGS",config)
    legacy=sheet_image.extract_sheet_text(folder/"source","fictional.pdf",crop=(0,0,1,1),q="",max_lines=sheet_image.MAX_TEXT_LINES)
    result=client.get("/api/projects/reading-test/canvas/sheet-lines",params={"sheet":"fictional.pdf"})
    assert result.status_code==200
    data=result.json()
    identity=data.pop('source_identity')
    assert identity['source_sha256']==__import__('hashlib').sha256((folder/'source'/'fictional.pdf').read_bytes()).hexdigest()
    assert all(line.pop('evidence_id').startswith('line_') for line in data['lines'])
    assert data==legacy


def test_rebuilding_index_does_not_claim_missing_sheet(project,monkeypatch):
    client,_=project
    monkeypatch.setattr(tools,'project_context',lambda *a,**k:{'pages':[],'graph':{},'coverage':{
        'complete':False,'failed':[],'not_searched':[{'file':'fictional.pdf','reason':'not_indexed'}]}})
    response=client.get('/api/projects/reading-test/reading/query-table',params={'sheet_id':'fictional.pdf#1','row_key':'101'})
    assert response.status_code==409
    assert response.json()['detail']['code']=='source_index_unavailable'
    assert response.json()['detail']['absence_claimed'] is False
