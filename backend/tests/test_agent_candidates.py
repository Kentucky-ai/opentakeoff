"""ID selections resolve server geometry, and stale/duplicate/forged selections fail safely."""
import copy
import json
from datetime import datetime, timezone

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import agent_tools
import main
from agent_runtime import candidates
from conftest import put_ann
from test_agent_shapes import HDR, VERTS, _read_doc, ws

ROOT = "/api/projects/p1/canvas/agent-candidates"
SHEET = "plan.pdf#16"


@pytest.fixture
def environment(ws, monkeypatch):
    client, root = ws
    source = root / "p1" / "source"
    source.mkdir()
    doc = fitz.open()
    for _ in range(16):
        page = doc.new_page(width=200, height=300)
        page.draw_rect(fitz.Rect(20, 30, 80, 90))
    doc.save(source / "plan.pdf")
    doc.close()

    async def detected(*a, **kw):
        return {"sheet": SHEET, "calibrated": True, "rooms": [
            {"room": "114", "verts_norm": copy.deepcopy(VERTS), "seed_norm": [.2, .2], "area_sf": 999}],
            "remaining": ["115"], "unmatched": ["116"], "skipped": {"withheld": 2}}

    monkeypatch.setattr(main, "agent_detect_rooms", detected)
    return client, root


def detect(client):
    response = client.post(ROOT + "/analyze/detect_rooms", json={"sheet_id": SHEET}, headers=HDR)
    response.raise_for_status()
    return response.json()


def propose(client, ids, condition="c1", **args):
    return client.post(ROOT + "/propose", json={"candidate_ids": ids, "condition_id": condition, **args}, headers=HDR)


def test_detect_returns_compact_ids_and_coverage_with_shared_quantity_preview(environment):
    client, root = environment
    output = detect(client)
    assert "verts_norm" not in json.dumps(output)
    assert output["rooms"][0]["area_sf"] == 36  # actual geometry, not the engine's bad 999 preview
    assert output["remaining"] == ["115"] and output["unmatched"] == ["116"] and output["skipped"]["withheld"] == 2
    candidate_id = output["rooms"][0]["candidate_id"]
    record = _read_doc(root)[candidates.KEY][candidate_id]
    assert record["geometry"] == VERTS and record["project_id"] == "p1"
    meta = client.get(ROOT + "/" + candidate_id, headers=HDR).json()["candidate"]
    assert meta["preview"]["area_sf"] == 36 and meta["evidence"]["source_hash"]
    assert "geometry" not in meta and "owner" not in meta
    picture = client.get(ROOT + "/" + candidate_id + "/image", headers=HDR)
    assert picture.status_code == 200 and picture.content.startswith(b"\x89PNG\r\n\x1a\n")
    assert _read_doc(root)["shapes"] == []


def test_low_score_issued_symbol_match_retains_its_lane_and_engine_label(environment,monkeypatch):
    client,_=environment
    monkeypatch.setattr(main,'agent_symbol_sweep',lambda *a,**kw:{
        'seed':{'thin':False,'engine':'v2'},
        'sheets':[{'sheet_id':SHEET,'source':False,'matches':[
            {'at_norm':[.6,.3],'score':.581,'symbol_label':'FC-02'}]}],
        'totals':{'matches':1,'withheld':120}})
    out=client.post(ROOT+'/analyze/symbol_sweep',headers=HDR,
        json={'sheet_id':SHEET,'seed':{'rect':[.2,.1,.3,.9]},'engine':'v2','affine':True}).json()
    assert out['candidate_count']==1
    candidate_id=out['sheets'][0]['matches'][0]['candidate_id']
    public=client.get(ROOT+'/'+candidate_id,headers=HDR).json()['candidate']
    from agent_runtime.contracts import validate_domain
    validate_domain('get_candidate',{'candidate':public})
    assert public['label']=='FC-02' and public['preview']['score']==.581
    assert public['evidence']['placement']=='matched_instance'
    assert public['evidence']['symbol_label']=='FC-02'
    assert public['point_norm']==[.6,.3] and public['submitted'] is False
    assert public['evidence'].get('verified') is not True


def test_symbol_seed_review_covers_whole_fixture_not_just_centroid(environment,monkeypatch):
    client,root=environment
    box=[.2,.1,.3,.9]
    monkeypatch.setattr(main,'agent_symbol_sweep',lambda *a,**kw:{
        'seed':{'center_norm':[.27,.5],'rect_norm':box,'segments':80,'thin':False,'engine':'v2'},
        'sheets':[{'sheet_id':SHEET,'source':True,'matches':[]}],
        'totals':{'matches':0,'with_seed':1}})
    out=client.post(ROOT+'/analyze/symbol_sweep',headers=HDR,
                    json={'sheet_id':SHEET,'seed':{'rect':box},'engine':'v2','affine':True}).json()
    candidate_id=out['seed']['candidate_id']
    public=client.get(ROOT+'/'+candidate_id,headers=HDR).json()['candidate']
    from agent_runtime.contracts import validate_domain
    validate_domain('get_candidate',{'candidate':public})
    assert public['evidence']['symbol_bounds_norm']==box
    assert public['evidence']['placement']=='seed_instance'
    assert public['point_norm']==[.27,.5]
    page=client.get(f"/api/projects/p1/canvas/agent-candidate-analyses/{out['analysis_id']}?limit=20",headers=HDR).json()
    assert page['candidates'][0]['point_norm']==[.27,.5]
    assert 'geometry' not in page['candidates'][0]
    assert _read_doc(root)[candidates.KEY][candidate_id]['geometry']==[[.27,.5]]
    assert 'whole symbol' in public['evidence']['marker_note']
    seen={}
    def render(*a,**kw):
        seen.update(kw)
        return b'picture',{}
    import sheet_image
    monkeypatch.setattr(sheet_image,'render_sheet_image',render)
    assert client.get(ROOT+'/'+candidate_id+'/image',headers=HDR).status_code==200
    assert seen['crop']==pytest.approx([.175,.075,.325,.925])
    assert _read_doc(root)[candidates.KEY][candidate_id]['geometry']==[[.27,.5]]
    assert _read_doc(root)['shapes']==[]
    ann=_read_doc(root)
    ann['conditions'][0].update(trade='general',measure_kind='count')
    main._write_annotations('p1',ann,server_state=True)
    response=propose(client,[candidate_id])
    response.raise_for_status()
    assert _read_doc(root)['shapes'][0].get('label','')==''
    assert _read_doc(root)[candidates.KEY][candidate_id]['label']=='seed instance'


@pytest.mark.parametrize('reason',['timeout','memory_limit','raster_only','region_too_large'])
def test_analysis_failure_keeps_specific_reason_coverage_and_manual_fallback(environment,monkeypatch,reason):
    client,root=environment
    async def stopped(*args,**kwargs):
        return dict(sheet=SHEET,rooms=[],partial=True,reason=reason,message='Analysis stopped.',
                    coverage={'analyzed_fraction':.25},next='Keep prior work; use a smaller region.')
    monkeypatch.setattr(main,'agent_detect_rooms',stopped)
    output=detect(client)
    assert output['candidate_count']==0 and output['partial'] and output['reason']==reason
    assert output['coverage']['analyzed_fraction']==.25
    assert 'Keep prior work' in output['next'] and 'manually' in output['next']
    assert _read_doc(root)['shapes']==[]


def test_empty_analysis_is_not_an_empty_success(environment,monkeypatch):
    client,root=environment
    async def empty(*args,**kwargs):return dict(sheet=SHEET,rooms=[],status='no_vectors')
    monkeypatch.setattr(main,'agent_detect_rooms',empty)
    output=detect(client)
    assert output['partial'] and output['reason']=='no_vector_geometry'
    assert 'manually' in output['next'] and not output['coverage']['absence_claimed']


@pytest.mark.parametrize('tool,args',[
    ('detect_rooms',{}),('trace_room',{'seed_norm':[.2,.2]}),
    ('trace_line',{'point':[.2,.2]}),('symbol_sweep',{'seed':{'point':[.2,.2]}}),
])
@pytest.mark.parametrize('detail,reason',[
    ('engine timed out','timeout'),('no vector linework (scan)','raster_only'),
    ('sheet scale is missing','no_scale'),('region too large','region_too_large'),
])
def test_each_candidate_tool_failure_returns_reason_and_manual_next_step(environment,monkeypatch,tool,args,detail,reason):
    from fastapi import HTTPException
    client,root=environment
    async def stopped(*a,**k):raise HTTPException(502,detail)
    def stopped_sync(*a,**k):raise HTTPException(502,detail)
    monkeypatch.setattr(main,'agent_'+tool,stopped_sync if tool=='symbol_sweep' else stopped)
    response=client.post(ROOT+'/analyze/'+tool,json={'sheet_id':SHEET,**args},headers=HDR)
    response.raise_for_status();output=response.json()
    assert output['partial'] and output['reason']==reason and output['candidate_count']==0
    assert output['message']==detail and 'manually' in output['next']
    assert not output['coverage']['absence_claimed'] and _read_doc(root)['shapes']==[]


def test_id_proposal_uses_exact_geometry_and_repeated_selection_replays(environment):
    client, root = environment
    cid = detect(client)["rooms"][0]["candidate_id"]
    first = propose(client, [cid])
    first.raise_for_status()
    result = first.json()
    assert result["pending_review"] is True and result["verification"] == "geometry_checked"
    assert result["quantities"][0]["area_sf"] == 36
    shape = _read_doc(root)["shapes"][0]
    assert result["candidate_shape_map"] == {cid: shape["id"]}
    assert shape["verts_norm"] == VERTS and shape["computed"]["area_sf"] == 36
    assert shape["origin"]["reviewed"] is False and shape["origin"]["candidate_id"] == cid
    assert shape["origin"]["source_hash"]
    second = propose(client, [cid])
    assert second.json()["replayed"] is True and second.json()["shape_ids"] == result["shape_ids"]
    assert second.json()["candidate_shape_map"] == result["candidate_shape_map"]
    assert len(_read_doc(root)["shapes"]) == 1
    assert propose(client, [cid], operation_id="another-operation").status_code == 409
    assert client.get(ROOT + "/" + cid, headers=HDR).json()["candidate"]["shape_id"] == shape["id"]


def test_reanalysis_cannot_create_duplicate_takeoff_by_minting_new_ids(environment):
    client, root = environment
    first = detect(client)["rooms"][0]["candidate_id"]
    propose(client, [first]).raise_for_status()
    second = detect(client)["rooms"][0]["candidate_id"]
    assert first != second
    response = propose(client, [second])
    assert response.status_code == 409 and "already exists" in response.text
    assert len(_read_doc(root)["shapes"]) == 1


def test_distinct_ids_for_equivalent_geometry_cannot_duplicate_one_batch(environment):
    client, root = environment
    first = detect(client)["rooms"][0]["candidate_id"]
    second = detect(client)["rooms"][0]["candidate_id"]
    assert propose(client, [first, second]).status_code == 409
    assert _read_doc(root)["shapes"] == []


@pytest.mark.parametrize("extra", [{"verts_norm": VERTS}, {"shapes": [{}]}, {"measure_role": "count"}])
def test_model_cannot_replace_geometry_or_role(environment, extra):
    client, root = environment
    cid = detect(client)["rooms"][0]["candidate_id"]
    assert propose(client, [cid], **extra).status_code == 422
    assert _read_doc(root)["shapes"] == []


def test_duplicates_or_unknown_ids_fail_the_complete_batch(environment):
    client, root = environment
    cid = detect(client)["rooms"][0]["candidate_id"]
    assert propose(client, [cid, cid]).status_code == 422
    assert propose(client, [cid, "missing-candidate"]).status_code == 404
    assert _read_doc(root)["shapes"] == [] and not _read_doc(root)[candidates.KEY][cid]["submitted"]


@pytest.mark.parametrize("change", ["scale", "source", "expiry", "condition", "work_package"])
def test_stale_expired_and_dimension_incompatible_candidates_cannot_write(environment, change):
    client, root = environment
    cid = detect(client)["rooms"][0]["candidate_id"]
    with main.project_write_lock("p1"), main._ANN_LOCK:
        ann = main._read_annotations("p1")
        if change == "scale":
            ann["sheets"][0]["units_per_px"] = .1
        elif change == "expiry":
            ann[candidates.KEY][cid]["expires_at"] = "2000-01-01T00:00:00+00:00"
        elif change == "condition":
            ann["conditions"][0].update(trade="electrical", measure_kind="count")
        main._write_annotations("p1", ann, server_state=True)
    if change == "source":
        file = root / "p1" / "source" / "plan.pdf"
        doc = fitz.open()
        page = doc.new_page(width=200, height=300)
        page.draw_rect(fitz.Rect(20, 30, 80, 90))
        page.insert_text((10, 20), "revised source")
        doc.save(str(file) + ".new")
        doc.close()
        file.with_suffix(".pdf.new").replace(file)
    elif change == "work_package":
        import store
        store.update_project("p1", active_work_package_id="general", work_package_version=1,
            work_packages=[{"id": "general", "label": "General", "trade": "general"}])
    response = propose(client, [cid])
    assert response.status_code in (409, 422)
    assert _read_doc(root)["shapes"] == []


def test_replay_after_expiration_returns_the_original_effect(environment):
    client, root = environment
    cid = detect(client)["rooms"][0]["candidate_id"]
    first = propose(client, [cid]).json()
    ann = main._read_annotations("p1")
    ann[candidates.KEY][cid]["expires_at"] = "2000-01-01T00:00:00+00:00"
    main._write_annotations("p1", ann, server_state=True)
    repeat = propose(client, [cid]).json()
    assert repeat["replayed"] is True and repeat["shape_ids"] == first["shape_ids"]
    assert len(_read_doc(root)["shapes"]) == 1


def test_source_change_during_detection_does_not_get_a_new_hash_for_old_geometry(environment, monkeypatch):
    client, root = environment

    async def changed(*a, **kw):
        ann = main._read_annotations("p1")
        ann["sheets"][0]["units_per_px"] = .1
        main._write_annotations("p1", ann)
        return {"sheet": SHEET, "rooms": [{"room": "114", "verts_norm": VERTS}], "skipped": {}}

    monkeypatch.setattr(main, "agent_detect_rooms", changed)
    response = client.post(ROOT + "/analyze/detect_rooms", json={"sheet_id": SHEET}, headers=HDR)
    assert response.status_code == 409
    assert not _read_doc(root).get(candidates.KEY) and _read_doc(root)["shapes"] == []


def test_coordinate_batch_shortcut_is_refused(environment):
    client, root = environment
    response = client.post(ROOT + "/analyze/detect_rooms", json={"sheet_id": SHEET, "propose": True, "condition_id": "c1"}, headers=HDR)
    assert response.status_code == 422 and _read_doc(root)["shapes"] == []


def test_artifacts_are_protected_from_client_saves_and_other_actors(environment, monkeypatch):
    client, root = environment
    cid = detect(client)["rooms"][0]["candidate_id"]
    human = TestClient(main.app)
    ann = human.get("/api/projects/p1/canvas/annotations").json()
    assert candidates.KEY not in ann
    ann[candidates.KEY] = {}
    put_ann(human, ann).raise_for_status()
    assert cid in _read_doc(root)[candidates.KEY]
    monkeypatch.setattr(main, "_require_agent", lambda req: {"name": "agent:mcp", "role": "agent", "on_behalf_of": "Sam Estimator"})
    assert client.get(ROOT + "/" + cid, headers=HDR).status_code == 404
    assert propose(client, [cid]).status_code == 404
    assert _read_doc(root)["shapes"] == []


def test_cloned_document_does_not_transfer_candidate_project_scope(environment):
    client, root = environment
    cid = detect(client)["rooms"][0]["candidate_id"]
    (root / "p2").mkdir()
    (root / "p2" / "project.json").write_text(json.dumps({"id": "p2", "name": "Other synthetic project"}))
    main._write_annotations("p2", main._read_annotations("p1"), server_state=True)
    response = client.post("/api/projects/p2/canvas/agent-candidates/propose", json={"candidate_ids": [cid], "condition_id": "c1"}, headers=HDR)
    assert response.status_code == 404


def test_quantity_verification_failure_commits_neither_shapes_nor_consumption(environment, monkeypatch):
    client, root = environment
    cid = detect(client)["rooms"][0]["candidate_id"]
    monkeypatch.setattr(main, "_candidate_metrics", lambda *a: [])
    assert propose(client, [cid]).status_code == 503
    assert _read_doc(root)["shapes"] == [] and not _read_doc(root)[candidates.KEY][cid]["submitted"]


def test_shared_contract_rejects_legacy_coords_before_dispatch():
    with pytest.raises(agent_tools.ToolError, match="invalid"):
        agent_tools.run_tool("p1", "propose_candidates", {"candidate_ids": ["cand_one"], "condition_id": "c1", "verts_norm": VERTS}, "http://unused")


def test_candidate_pages_survive_summary_limits_without_losing_handles(environment, monkeypatch):
    client, root = environment

    async def many(*a, **kw):
        return {"sheet": SHEET, "rooms": [{"room": str(i), "verts_norm": VERTS} for i in range(25)],
                "skipped": {"withheld": 3}, "remaining": ["next-room"]}

    monkeypatch.setattr(main, "agent_detect_rooms", many)
    out = detect(client)
    brief = json.loads(agent_tools.result_text(out, 1000))
    assert brief["summary_only"] is True and brief["candidate_count"] == 25 and brief["skipped"]["withheld"] == 3
    path = f"/api/projects/p1/canvas/agent-candidate-analyses/{brief['analysis_id']}"
    all_ids, offset = [], 0
    while True:
        page = client.get(path, params={"limit": 10, "offset": offset}, headers=HDR).json()
        all_ids.extend(c["candidate_id"] for c in page["candidates"])
        assert page["total"] == 25
        if not page["has_more"]:
            break
        offset = page["next_offset"]
    assert len(all_ids) == len(set(all_ids)) == 25
    assert set(all_ids) == set(_read_doc(root)[candidates.KEY])


def test_model_namespace_uses_ids_and_cannot_reintroduce_coordinate_proposals():
    advertised = {s["name"]: s for s in agent_tools.schemas()}
    assert "propose_candidates" in advertised and "list_candidates" in advertised
    assert "propose_takeoff" not in advertised and "propose_symbol_count" not in advertised
    # a pending proposal is reshaped in place (owner 2026-10-19): corners the server checks against the linework, or a
    # candidate's outline; new free-form shapes still come only from candidate IDs
    revise = advertised["revise_proposal"]["input_schema"]["properties"]
    assert "verts_norm" in revise and "candidate_id" in revise
    assert "propose" not in advertised["trace_room"]["input_schema"]["properties"]
    assert "detect_rooms" not in advertised and "one_click" not in advertised   # the flood is gated off the agent surface
    assert "propose_takeoff" in {s["name"] for s in agent_tools.schemas(include_legacy_geometry=True)}


def test_proposal_summary_never_prints_empty_label_placeholders():
    """Unlabeled candidates (traced runs, swept matches) must not render as "proposed (, )"."""
    result = {"json": {"proposed": 2, "labels": ["", ""], "shape_ids": ["a", "b"], "pending_review": True, "replayed": False}}
    text = agent_tools.summarize("propose_candidates", {}, result)
    assert text == "propose_candidates — 2 shape(s) proposed, pencil awaiting Accept", text
    named = {"json": {"proposed": 2, "labels": ["Room 1", "", "Room 2"], "replayed": False}}
    assert "(Room 1, Room 2)" in agent_tools.summarize("propose_candidates", {}, named)


def test_replayed_proposal_adds_no_canvas_card_count():
    """A replayed receipt put no new shapes on the canvas; the "N shapes proposed" card must not count it again."""
    fresh = {"json": {"proposed": 2, "sheet_ids": ["plan.pdf"], "replayed": False}}
    again = {"json": {"proposed": 2, "sheet_ids": ["plan.pdf"], "replayed": True}}
    assert agent_tools.ui_link("propose_candidates", {}, fresh) == {"kind": "canvas", "count": 2, "sheet_id": "plan.pdf"}
    assert agent_tools.ui_link("propose_candidates", {}, again) is None


def test_one_invalid_engine_polygon_does_not_discard_valid_candidates(environment, monkeypatch):
    client, root = environment
    async def detected(*args, **kwargs):
        return {"sheet": SHEET, "rooms": [
            {"room": "good", "verts_norm": copy.deepcopy(VERTS)},
            {"room": "bad", "verts_norm": [[.1,.1],[.4,.4],[.1,.4],[.4,.1]]}]}
    monkeypatch.setattr(main, "agent_detect_rooms", detected)
    output = detect(client)
    assert output["candidate_count"] == 1
    assert output["partial"] and output["reason"] == "invalid_geometry"
    assert output["coverage"]["absence_claimed"] is False
    assert "not simple" in output["rooms"][1]["withheld_reason"]
    assert "candidate_id" not in output["rooms"][1]
    assert "manually" in output["next"]
    assert _read_doc(root)["shapes"] == []


def test_an_unopened_plan_page_is_registered_for_the_analysis_without_a_scale(environment,monkeypatch):
    """Live 2026-10-17, Restaurant plumbing: every P-sheet was 'sheet_not_registered', so no count could land. The server
    now registers a real source page the assistant analyses (unscaled, as opening it would); measuring still needs a
    confirmed scale."""
    client,root=environment
    doc=_read_doc(root);doc['sheets']=[]
    (root/'p1/takeoff_canvas/annotations.json').write_text(json.dumps(doc))
    async def found(*args,**kwargs):
        return {'sheet':SHEET,'rooms':[{'room':'101','verts_norm':VERTS}],'partial':False}
    monkeypatch.setattr(main,'agent_detect_rooms',found)
    detect(client)
    assert [s for s in _read_doc(root)['sheets'] if s['sheet_id']==SHEET]==[{'sheet_id':SHEET}]     # no scale was set


def test_unregistered_source_names_the_gate_and_does_not_advertise_inspectable_ids(environment,monkeypatch):
    client,root=environment
    doc=_read_doc(root);doc['sheets']=[]
    (root/'p1/takeoff_canvas/annotations.json').write_text(json.dumps(doc))
    monkeypatch.setattr(main,'_register_source_sheets',lambda project_id,keys:[])     # a page the server cannot open
    async def found(*args,**kwargs):
        return {'sheet':SHEET,'rooms':[{'room':'101','verts_norm':VERTS}],'partial':False}
    monkeypatch.setattr(main,'agent_detect_rooms',found)
    result=detect(client)
    assert result['candidate_count']==0 and not result['candidate_inspection_available']
    assert result['reason']=='sheet_not_registered'
    assert 'wait' in result['next'] and 'Do not list this empty analysis' in result['next']
    assert 'not a scale' in result['message']


def test_unavailable_seed_placeholders_are_not_reported_as_measured_zeroes(environment, monkeypatch):
    client, root = environment
    monkeypatch.setattr(main, 'agent_symbol_sweep', lambda *a, **kw: {
        'seed': {'thin': True, 'segments': 0, 'length_px': 0, 'measurement_available': False,
                 'engine': 'v2', 'affine': True}, 'sheets': [],
        'totals': {'matches': 0, 'withheld': 0}, 'partial': True, 'reason': 'timeout',
        'message': 'Seed measurements unavailable at the analysis budget.'})
    response = client.post(ROOT + '/analyze/symbol_sweep', headers=HDR,
        json={'sheet_id': SHEET, 'seed': {'rect': [.1, .1, .2, .2]}, 'engine': 'v2', 'affine': True})
    assert response.status_code == 200, response.text
    out = response.json()
    assert out['candidate_count'] == 0 and out['seed']['measurement_available'] is False
    assert not {'thin', 'segments', 'length_px'} & out['seed'].keys()
    assert 'not determined' in out['seed']['note']
    assert 'do not call list_candidates' in out['next']
    assert _read_doc(root)['shapes'] == []


def test_linear_candidate_removes_only_identical_consecutive_endpoints():
    from fastapi import HTTPException
    from agent_runtime.candidates import _geometry
    assert _geometry([[.1,.2],[.1,.2],[.3,.2]], 'linear') == [[.1,.2],[.3,.2]]
    assert _geometry([[.1,.2],[.3,.2],[.3,.2],[.3,.4]], 'linear') == [[.1,.2],[.3,.2],[.3,.4]]
    with pytest.raises(HTTPException, match='zero length'):
        _geometry([[.1,.2],[.1,.2]], 'linear')


@pytest.mark.parametrize('height,metadata,points,status', [
    (10, None, [[.1,.1],[.3,.1]], 200),
    (10, {'dimension':'length','unit':'ft','origin':'user','state':'resolved'}, [[.1,.1],[.3,.1]], 200),
    (None, None, [[.1,.1],[.3,.1]], 422),
    (0, None, [[.1,.1],[.3,.1]], 422),
    (True, None, [[.1,.1],[.3,.1]], 422),
    (10, {'dimension':'length','unit':'ft','origin':'inferred','state':'unresolved'}, [[.1,.1],[.3,.1]], 422),
    (10, {'dimension':'length','unit':'m','origin':'user','state':'resolved'}, [[.1,.1],[.3,.1]], 422),
    (10, {'dimension':'length','unit':'ft','origin':'user','state':'resolved'}, [[.1,.1],[.2,.1],[.3,.2]], 422),
])
def test_general_wall_candidate_uses_frozen_run_and_explicit_usable_height(environment, monkeypatch, height, metadata, points, status):
    client, root = environment
    ann = _read_doc(root)
    cond = ann['conditions'][0]
    cond.update(trade='paint', measure_kind='area', params={} if height is None else {'height_ft':height})
    if metadata is not None:
        cond['parameter_metadata'] = {'height_ft':metadata}
    main._write_annotations('p1', ann, server_state=True)
    async def trace(*args, **kwargs):
        return {'sheet':SHEET, 'points_norm':points}
    monkeypatch.setattr(main, 'agent_trace_line', trace)
    output = client.post(ROOT+'/analyze/trace_line', json={'sheet_id':SHEET,'point':[.2,.1]}, headers=HDR).json()
    cid = output['candidate_id']
    response = propose(client, [cid])
    assert response.status_code == status, response.text
    shapes = _read_doc(root)['shapes']
    if status == 200:
        assert len(shapes) == 1 and shapes[0]['verts_norm'] == points
        assert shapes[0]['height_ft'] == 10 and shapes[0]['measure_role'] == 'surface_area'
        assert shapes[0]['origin']['reviewed'] is False
        assert 'drywall_proposal' not in shapes[0]['origin']
        assert shapes[0]['computed']['area_sf'] == pytest.approx((.3-.1) * 200 * 2 * .05 * 10)
    else:
        assert shapes == []


def test_sorted_candidate_selection_returns_identity_map_not_request_positions(environment, monkeypatch):
    client, root = environment
    async def two_rooms(*args, **kwargs):
        return {"sheet": SHEET, "status": "ok", "rooms": [
            {"room": "114", "verts_norm": copy.deepcopy(VERTS)},
            {"room": "115", "verts_norm": [[x+.4,y] for x,y in VERTS]}]}
    monkeypatch.setattr(main,"agent_detect_rooms",two_rooms)
    ids=[r["candidate_id"] for r in detect(client)["rooms"]]
    request_order=sorted(ids,reverse=True)
    result=propose(client,request_order).json()
    shapes={s["id"]:s for s in _read_doc(root)["shapes"]}
    assert result["candidate_ids"]==sorted(ids) and result["candidate_ids"]!=request_order
    assert set(result["candidate_shape_map"])==set(ids)
    for candidate, shape_id in result["candidate_shape_map"].items():
        assert shapes[shape_id]["origin"]["candidate_id"]==candidate
    replay=propose(client,list(reversed(request_order))).json()
    assert replay["replayed"] and replay["candidate_shape_map"]==result["candidate_shape_map"]
    assert len(_read_doc(root)["shapes"])==2


def test_candidate_cannot_be_booked_to_another_active_package(environment,monkeypatch):
    client,root=environment
    original=main.store.get_project
    monkeypatch.setattr(main.store,'get_project',lambda pid:{**original(pid),'active_work_package_id':'flooring'})
    cid=detect(client)['rooms'][0]['candidate_id']
    response=propose(client,[cid])
    assert response.status_code==409 and 'different work package' in response.json()['detail']
    assert not _read_doc(root)['shapes']


def test_candidate_can_be_booked_to_matching_active_package(environment,monkeypatch):
    client,root=environment
    original=main.store.get_project
    monkeypatch.setattr(main.store,'get_project',lambda pid:{**original(pid),'active_work_package_id':'flooring'})
    cid=detect(client)['rooms'][0]['candidate_id']
    ann=_read_doc(root);ann['conditions'][0]['work_package_id']='flooring'
    record=ann[candidates.KEY][cid]
    resolved=candidates.resolve('p1',ann,[cid],'c1',record['owner'],main._candidate_metrics)
    assert resolved[0]['shape']['condition_id']=='c1'


def _general_active_with_flooring(root):
    """Live 2026-10-18 Multi-Trade shape: General + Flooring + Drywall enabled, General active; c1 is a Flooring condition."""
    main.store.update_project('p1', active_work_package_id='general', work_package_version=1, work_packages=[
        {'id': 'general', 'label': 'General takeoff', 'trade': 'general'},
        {'id': 'flooring', 'label': 'Flooring', 'trade': 'flooring', 'suite_id': 'flooring'},
        {'id': 'drywall', 'label': 'Drywall', 'trade': 'drywall', 'suite_id': 'drywall'}])
    ann = _read_doc(root)
    ann['conditions'][0]['work_package_id'] = 'flooring'
    main._write_annotations('p1', ann, server_state=True)


def test_with_general_active_the_models_selection_books_to_any_enabled_package(environment):
    """General takeoff runs every enabled suite's tools (project_scope.capabilities), so the model's own selection books
    to them too (tester 2026-10-23: "the general suite gets access to everything"; audit 2026-10-22: on the demo, General
    active, nothing the assistant measured under a Flooring condition ever landed)."""
    client, root = environment
    _general_active_with_flooring(root)
    cid = detect(client)['rooms'][0]['candidate_id']
    response = propose(client, [cid])
    assert response.status_code == 200, response.text
    assert [s['condition_id'] for s in _read_doc(root)['shapes']] == ['c1']


def test_with_general_active_even_a_package_the_project_does_not_list_books(environment):
    """Live 2026-10-29: a General project's floor_takeoff made Flooring conditions the project never listed, and every
    room it measured was refused (tester: "General has the ability to do anything!")."""
    client, root = environment
    _general_active_with_flooring(root)
    ann = _read_doc(root)
    ann['conditions'][0]['work_package_id'] = 'concrete'          # not one of the project's packages
    main._write_annotations('p1', ann, server_state=True)
    cid = detect(client)['rooms'][0]['candidate_id']
    response = propose(client, [cid])
    assert response.status_code == 200, response.text
    assert [s['condition_id'] for s in _read_doc(root)['shapes']] == ['c1']


def test_with_another_trade_active_the_assistant_still_books_to_an_enabled_package(environment):
    """Owner rule 2026-12-04 ("nothing should ever result in a failed takeoff with models and the assistant turned on"):
    Drywall active, the Assistant's Flooring selection books to its Flooring condition because Flooring is enabled on
    the project. (Was: refused 409 "different work package" - the old trade isolation.)"""
    client, root = environment
    _general_active_with_flooring(root)
    main.store.update_project('p1', active_work_package_id='drywall')
    cid = detect(client)['rooms'][0]['candidate_id']
    response = propose(client, [cid])
    assert response.status_code == 200, response.text
    assert [s['condition_id'] for s in _read_doc(root)['shapes']] == ['c1']
    assert main.store.get_project('p1')['active_work_package_id'] == 'drywall'   # the active package does not move


def test_a_package_the_project_does_not_enable_is_still_refused(environment):
    """Isolation that stays: a condition filed under a catalog trade the project has no package for is refused, with or
    without a suite package named. (Was test_a_suite_tool_books_explicitly_to_its_own_package: with Drywall active the
    enabled Flooring package was refused unless suite_packages named it.)"""
    client, root = environment
    _general_active_with_flooring(root)
    main.store.update_project('p1', active_work_package_id='drywall')
    ann = _read_doc(root)
    cid = detect(client)['rooms'][0]['candidate_id']
    ann = _read_doc(root)
    owner = ann[candidates.KEY][cid]['owner']
    assert candidates.resolve('p1', ann, [cid], 'c1', owner, main._candidate_metrics)[0]['shape']['condition_id'] == 'c1'
    ann['conditions'][0]['work_package_id'] = 'electrical'          # a real trade, not one of the project's packages
    with pytest.raises(main.HTTPException) as refused:
        candidates.resolve('p1', ann, [cid], 'c1', owner, main._candidate_metrics, suite_packages=frozenset({'drywall'}))
    assert refused.value.status_code == 409 and 'does not enable' in refused.value.detail


def test_floor_takeoff_books_its_rooms_to_the_flooring_package_while_general_is_active(environment):
    """floor_takeoff's proposals (_propose_ids) land on the Flooring condition through the same pencil path."""
    import asyncio
    from starlette.requests import Request
    client, root = environment
    _general_active_with_flooring(root)
    cid = detect(client)['rooms'][0]['candidate_id']
    request = Request({'type': 'http', 'method': 'POST', 'path': '/api/projects/p1/canvas/floor-takeoff', 'query_string': b'',
                       'headers': [(k.lower().encode(), v.encode()) for k, v in HDR.items()], 'path_params': {'project_id': 'p1'}})
    user = main._require_agent(request)
    done, failed = asyncio.run(main._propose_ids('p1', [cid], 'c1', request, user))
    assert done == [cid] and failed == []
    shapes = _read_doc(root)['shapes']
    assert len(shapes) == 1 and shapes[0]['condition_id'] == 'c1' and shapes[0]['origin']['reviewed'] is False
    assert main.store.get_project('p1')['active_work_package_id'] == 'general'


def test_floor_takeoff_books_with_general_active_without_a_flooring_package(environment):
    import asyncio
    from starlette.requests import Request
    client, root = environment
    main.store.update_project('p1', active_work_package_id='general', work_package_version=1, work_packages=[
        {'id': 'general', 'label': 'General takeoff', 'trade': 'general'},
        {'id': 'paint', 'label': 'Paint', 'trade': 'paint'}])
    ann = _read_doc(root)
    ann['conditions'][0]['work_package_id'] = 'paint'
    main._write_annotations('p1', ann, server_state=True)
    cid = detect(client)['rooms'][0]['candidate_id']
    request = Request({'type': 'http', 'method': 'POST', 'path': '/api/projects/p1/canvas/floor-takeoff', 'query_string': b'',
                       'headers': [(k.lower().encode(), v.encode()) for k, v in HDR.items()], 'path_params': {'project_id': 'p1'}})
    done, failed = asyncio.run(main._propose_ids('p1', [cid], 'c1', request, main._require_agent(request)))
    assert done == [cid] and failed == []
    assert [s['condition_id'] for s in _read_doc(root)['shapes']] == ['c1']


def test_a_partial_detect_with_nothing_closed_yet_answers_instead_of_500(environment, monkeypatch):
    """Live 2026-10-17 (Office A100): a detect_rooms pass stopped by its budget with no room closed returned a bare
    dict from _agent_detect_rooms_work; agent_detect_rooms unpacks three values, so the person saw 'internal error (500)'."""
    import bounded_analysis
    import sheet_image
    stopped = {"sheet": SHEET, "rooms": [], "partial": True, "reason": "timeout", "message": "Analysis stopped.",
               "coverage": {"analyzed_fraction": .3}, "next": "Use a smaller region."}
    monkeypatch.setattr(bounded_analysis, "run", lambda job, timeout=0: dict(stopped))
    monkeypatch.setattr(sheet_image, "extract_sheet_text", lambda source_dir, sheet_id: {"lines": [], "page_pt": [200, 300]})
    monkeypatch.setattr(main, "_candidate_tracing_scale", lambda rec, body, request: 0.1)
    result = main._agent_detect_rooms_work("p1", main.AgentDetectRoomsBody(sheet_id=SHEET, engine="cells"), None)
    assert isinstance(result, tuple) and len(result) == 3
    out, rooms, res = result
    assert rooms is None and out["partial"] and out["reason"] == "timeout"


def test_a_package_added_after_detection_does_not_make_the_candidates_stale(environment):
    """Live 2026-10-29: a General project's floor takeoff detected 24 rooms, then its new Flooring condition added a
    Flooring package; every room was refused as "candidate source, calibration or sheet settings changed"."""
    client, root = environment
    _general_active_with_flooring(root)
    cid = detect(client)['rooms'][0]['candidate_id']
    project = main.store.get_project('p1')
    main.store.update_project('p1', work_packages=[*project['work_packages'],
                                                   {'id': 'paint', 'label': 'Paint', 'trade': 'paint'}],
                              work_package_version=project['work_package_version'] + 1)
    response = propose(client, [cid])
    assert response.status_code == 200, response.text
    assert [s['condition_id'] for s in _read_doc(root)['shapes']] == ['c1']


def test_switching_the_active_package_after_detection_still_makes_the_candidates_stale(environment):
    client, root = environment
    _general_active_with_flooring(root)
    cid = detect(client)['rooms'][0]['candidate_id']
    main.store.update_project('p1', active_work_package_id='drywall')
    response = propose(client, [cid])
    assert response.status_code == 409   # refused: Drywall active, a Flooring condition
    assert not _read_doc(root)['shapes']


def test_a_catch_all_package_named_everything_books_general_conditions(environment):
    """Live 2026-10-31 (Office Building A161A): the active package was "Everything" (no single trade) and the floor conditions
    CPT-1, CPT-2, LVT-1 were filed under General; all 28 rooms were refused ("CPT-2 is in General and Everything is
    active"). General — and any catch-all package — books to everything (owner: "General is supposed to access
    everything")."""
    client, root = environment
    main.store.update_project('p1', active_work_package_id='pkg-everything', work_package_version=1, work_packages=[
        {'id': 'pkg-everything', 'label': 'Everything', 'trade': 'everything'},
        {'id': 'general', 'label': 'General', 'trade': 'general'}])
    ann = _read_doc(root)
    ann['conditions'][0]['work_package_id'] = 'general'
    main._write_annotations('p1', ann, server_state=True)
    cid = detect(client)['rooms'][0]['candidate_id']
    response = propose(client, [cid])
    assert response.status_code == 200, response.text
    assert [s['condition_id'] for s in _read_doc(root)['shapes']] == ['c1']


def test_a_large_symbol_sweep_reaches_the_model_compact_and_its_handle_places_every_match(environment, monkeypatch):
    """Electrical trade check 2026-11-21 (set 004, E-104): a sweep listed every match, the list was cut at the model's
    result allowance, and the model proposed 30 of 33 data outlets (or, for 100 duplexes, nothing). The result now
    leads with totals and a handle; propose_symbol_count(handle=...) places every sure match, listed or not."""
    client, root = environment
    doc = _read_doc(root)
    doc["conditions"].append({"id": "c-dup", "finish_tag": "E-DUP", "trade": "electrical", "measure_kind": "count"})
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    at = [[.05 + (i % 10) * .09, .05 + (i // 10) * .15] for i in range(60)]
    monkeypatch.setattr(main, "agent_symbol_sweep", lambda *a, **kw: {
        "seed": {"thin": False, "engine": "v2"},
        "sheets": [{"sheet_id": SHEET, "source": False,
                    "matches": [{"at_norm": p, "score": .97, "rotation": 90 * (i % 4)} for i, p in enumerate(at)],
                    "withheld": [{"index": i, "at_norm": [.5, .9], "reason": "richer variant"} for i in range(12)]}],
        "totals": {"matches": 60, "withheld": 12}})
    out = client.post(ROOT + "/analyze/symbol_sweep", headers=HDR,
                      json={"sheet_id": SHEET, "seed": {"rect": [.01, .01, .04, .04]}}).json()
    assert list(out)[:3] == ["summary", "handle", "next"]
    assert out["summary"] == {"sure": 60, "to_check": 12, "sheets": 1, "listed": 25}
    row = out["per_sheet"][0]
    assert len(row["locations"]) == 25 and row["locations_not_listed"] == 35
    assert sum(v["sure"] for v in row["by_region"].values()) == 60
    assert "propose_symbol_count" in out["next"] and out["handle"] in out["next"]
    from agent_core import loop
    seen = loop._clip({"json": out})
    assert len(seen) <= loop.RESULT_CHARS and json.loads(seen)["handle"] == out["handle"]   # whole, valid JSON
    path, _q, body = agent_tools._build(agent_tools.BY_NAME["propose_symbol_count"], "p1",
                                        {"handle": out["handle"], "condition_id": "c-dup"})
    r = client.post(path, headers=HDR, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["proposed"] == 60
    pencil = [s for s in _read_doc(root)["shapes"] if s.get("condition_id") == "c-dup"]
    assert len(pencil) == 60 and all(s["origin"]["reviewed"] is False for s in pencil)
    assert client.post(path, headers=HDR, json=body).status_code in (200, 404)   # a repeat never doubles them
    assert len([s for s in _read_doc(root)["shapes"] if s.get("condition_id") == "c-dup"]) == 60


def test_the_model_never_gets_a_blind_cut_through_a_result():
    from agent_core import loop
    big = {"json": {"rows": [{"id": i, "text": "x" * 80} for i in range(400)]}}
    seen = loop._clip(big)
    assert len(seen) <= loop.RESULT_CHARS
    json.loads(seen)   # valid JSON, with its omissions named
    assert "omit" in seen


def test_a_second_sweep_placed_through_candidates_does_not_double_the_devices(environment, monkeypatch):
    """Live 2026-12-04, an electrical plan: two passes of the same electrical count booked every device twice (28 -> 56) because the
    canvas_dupes repeat check ran only on coordinate proposals. A fresh sweep's matches that sit on markers already under
    the same condition are skipped and reported as already_on_canvas; a new one still lands."""
    client, root = environment
    doc = _read_doc(root)
    doc["conditions"].append({"id": "c-et", "finish_tag": "ET", "trade": "electrical", "measure_kind": "count"})
    (root / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    at = [[.1 + i * .08, .2] for i in range(5)]
    state = {"at": at}
    monkeypatch.setattr(main, "agent_symbol_sweep", lambda *a, **kw: {
        "seed": {"thin": False, "engine": "v2"},
        "sheets": [{"sheet_id": SHEET, "source": False, "withheld": [],
                    "matches": [{"at_norm": p, "score": .97, "rotation": 0} for p in state["at"]]}],
        "totals": {"matches": len(state["at"]), "withheld": 0}})

    def sweep_and_place():
        out = client.post(ROOT + "/analyze/symbol_sweep", headers=HDR,
                          json={"sheet_id": SHEET, "seed": {"rect": [.01, .01, .04, .04]}}).json()
        path, _q, body = agent_tools._build(agent_tools.BY_NAME["propose_symbol_count"], "p1",
                                            {"handle": out.get("handle") or out["analysis_id"], "condition_id": "c-et"})
        r = client.post(path, headers=HDR, json=body)
        assert r.status_code == 200, r.text
        return r.json()

    assert sweep_and_place()["proposed"] == 5
    state["at"] = [[p[0] + .001, p[1] - .001] for p in at] + [[.8, .8]]   # the same five, within tolerance, plus one new
    second = sweep_and_place()
    assert second["proposed"] == 1 and second["already_on_canvas"] == 5
    assert len([s for s in _read_doc(root)["shapes"] if s.get("condition_id") == "c-et"]) == 6
    state["at"] = at
    third = sweep_and_place()
    assert third["proposed"] == 0 and third["already_on_canvas"] == 5
    assert len([s for s in _read_doc(root)["shapes"] if s.get("condition_id") == "c-et"]) == 6
