"""Independent rectangle arithmetic through candidate, source and shared-ruler APIs."""
import copy
import json

import pytest

import main
from agent_runtime import candidates
from agent_runtime.contracts import validate_domain
from test_agent_shapes import HDR, _read_doc, ws
from test_agent_candidates import environment
from agent_runtime import receipts
from starlette.requests import Request
LEFT = [[.1,.1],[.3,.1],[.3,.3],[.1,.3],[.1,.1]]
RIGHT = [[.31,.1],[.5,.1],[.5,.3],[.31,.3],[.31,.1]]
INNER = [[.15,.15],[.25,.15],[.25,.25],[.15,.25],[.15,.15]]

@pytest.fixture
def env(environment):
    return (*environment, {})

def _cands(env, *polys):
    client, root, _ = env
    ann = main._read_annotations("p1")
    request = Request({"type":"http", "headers":[(b"x-spline-agent-token",HDR["X-Spline-Agent-Token"].encode())]})
    owner = receipts.owner(request,{"role":"agent"})
    output = candidates.register("p1",ann,{"sheet":"plan.pdf#16","rooms":[
        {"room":"Fixture", "verts_norm":p[:-1] if p[0]==p[-1] else p} for p in polys]},
        "combine_candidates",owner,candidates.capture("p1",ann),main._candidate_metrics)
    main._write_annotations("p1",ann,server_state=True)
    return [r["candidate_id"] for r in output["rooms"]]

def combine(client, **body):
    return client.post(ROOT+"/combine",json=body,headers=HDR)

ROOT = "/api/projects/p1/canvas/agent-candidates"


def rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]


def inspect(client, cid, **kw):
    return client.get(f"{ROOT}/{cid}", params={"diagnostics": "true", **kw}, headers=HDR)


def test_overlap_gap_locations_and_explicit_scope_are_read_only(env):
    client, root, _ = env
    a, b, scope = _cands(env, rect(.1, .1, .4, .4), rect(.3, .1, .5, .4), rect(.1, .1, .6, .4))
    before = copy.deepcopy(_read_doc(root))
    response = inspect(client, a, compare_candidate_ids=b, scope_candidate_id=scope)
    response.raise_for_status()
    validate_domain("get_candidate", response.json())
    d = response.json()["diagnostics"]
    # Page is 20 x 30 feet: overlap .1*.3*600=18, union .4*.3*600=72.
    assert d["covered_area_sf"] == 72 and d["uncovered_area_sf"] == 18
    assert d["scope_area_sf"] == 90 and d["outside_scope_area_sf"] == 0
    overlap = next(f for f in d["findings"] if f["kind"] == "overlap")
    assert overlap["area_sf"] == 18 and overlap["candidate_ids"] == [a, b]
    assert overlap["bbox_norm"] == pytest.approx([.3, .1, .4, .4])
    assert [r["area_sf"] for r in d["candidate_summaries"]] == [54, 36]
    comparison = d["comparisons"][0]
    assert comparison["candidate_id"] == b and comparison["shared_area_sf"] == 18
    assert comparison["intersection_over_union"] == .25
    assert comparison["target_only"]["area_sf"] == 36
    assert comparison["compared_only"]["area_sf"] == 18
    assert comparison["compared_only"]["bbox_norm"] == pytest.approx([.4,.1,.5,.4])
    assert "verts_norm" not in json.dumps(response.json())
    assert d["completion_allowed"] is False and d["semantic_verification"] == "not_graded"
    assert d["dependency_hash"] and d["source_hash"]
    assert _read_doc(root) == before
    d = inspect(client, a, compare_candidate_ids=b).json()["diagnostics"]
    assert d["uncovered_area_sf"] is None and d["coverage"] == "selected_candidates_only"


def test_touching_is_not_overlap_holes_are_uncovered_and_outside_is_reported(env):
    client, root, _ = env
    a, hole, adjacent, scope = _cands(env, LEFT, INNER, rect(.3,.1,.5,.3), rect(.1,.1,.25,.3))
    out = combine(client, op="difference", candidate_ids=[a, hole]).json()
    cut = out["rooms"][0]["candidate_id"]
    d = inspect(client, cut, compare_candidate_ids=adjacent, scope_candidate_id=a).json()["diagnostics"]
    assert not [f for f in d["findings"] if f["kind"] == "overlap"]
    assert d["uncovered_area_sf"] == 6 and d["outside_scope_area_sf"] == 24
    d = inspect(client, a, scope_candidate_id=scope).json()["diagnostics"]
    assert d["outside_scope_area_sf"] == 6 and d["covered_area_sf"] == 18


def test_suspected_sliver_and_output_cap_remain_diagnostics(env):
    client, root, _ = env
    ids = _cands(env, rect(.1,.1,.101,.4), *[LEFT for _ in range(8)])
    d = inspect(client, ids[0], compare_candidate_ids=",".join(ids[1:])).json()["diagnostics"]
    assert any(f["kind"] == "suspected_sliver" for f in d["findings"])
    assert d["finding_count"] > 20 and len(d["findings"]) == 20 and d["truncated"]
    assert _read_doc(root)["shapes"] == []


def test_overlap_noise_does_not_hide_explicit_scope_findings(env):
    client, _, _ = env
    ids = _cands(env, *[LEFT for _ in range(9)], rect(.1,.1,.5,.3))
    response = inspect(client, ids[0], compare_candidate_ids=",".join(ids[1:-1]), scope_candidate_id=ids[-1])
    response.raise_for_status()
    validate_domain("get_candidate", response.json())
    result = response.json()["diagnostics"]
    assert result["finding_counts"]["overlap"] == 36
    assert result["finding_counts"]["uncovered"] == 1
    assert result["omitted_finding_counts"]["uncovered"] == 0
    assert result["omitted_finding_counts"]["overlap"] == 17
    assert len(result["findings"]) == 20
    assert any(f["kind"] == "uncovered" and f["area_sf"] == 24 for f in result["findings"])


def test_region_details_are_bounded_and_omitted_area_stays_explicit(env):
    from agent_tools import result_text
    client, _, _ = env
    ids = _cands(env, rect(.1,.2,.5,.3), *[rect(.2,.1,.3,.4) for _ in range(48)])
    response = inspect(client, ids[0], compare_candidate_ids=",".join(ids[1:]))
    response.raise_for_status()
    validate_domain("get_candidate", response.json())
    result = json.loads(result_text(response.json(), 20000))["diagnostics"]
    differences = [r[side] for r in result["comparisons"] for side in ("target_only", "compared_only")]
    assert sum(len(r["regions"]) for r in differences) == 8
    assert all(r["region_count"] == 2 for r in differences)
    for r in differences:
        assert len(r["regions"]) + r["omitted_region_count"] == r["region_count"]
        assert sum(p["area_sf"] for p in r["regions"]) + r["omitted_area_sf"] == pytest.approx(r["area_sf"])
    assert any(r["omitted_area_sf"] == r["area_sf"] for r in differences)
    assert "verts_norm" not in json.dumps(result)


def test_comparisons_are_bounded_and_identical_geometries_have_no_changed_location(env):
    client, _, _ = env
    ids = _cands(env, *[LEFT for _ in range(10)])
    response = inspect(client, ids[0], compare_candidate_ids=",".join(ids[1:]))
    validate_domain("get_candidate", response.json())
    result = response.json()["diagnostics"]
    assert len(result["candidate_summaries"]) == 10
    assert len(result["comparisons"]) == 8 and result["comparison_count"] == 9
    assert result["comparisons_truncated"]
    assert all(row["intersection_over_union"] == 1 and row["target_only"] is None
               and row["compared_only"] is None for row in result["comparisons"])


def test_maximum_selection_fits_the_model_result_budget(env):
    from agent_tools import result_text
    client, _, _ = env
    ids = _cands(env, *[LEFT for _ in range(49)])
    response = inspect(client, ids[0], compare_candidate_ids=",".join(ids[1:]))
    response.raise_for_status()
    result = json.loads(result_text(response.json(), 20000))
    assert len(result["diagnostics"]["candidate_summaries"]) == 49
    assert len(result["diagnostics"]["comparisons"]) == 8
    assert result["diagnostics"]["comparisons_truncated"]


def test_skipped_wall_check_is_unknown_in_each_candidate_summary(env, monkeypatch):
    client, _, _ = env
    cid = _cands(env, LEFT)[0]
    monkeypatch.setattr("sheet_image.extract_sheet_ink", lambda *args: {"flags":[4]*100001})
    result = inspect(client, cid).json()["diagnostics"]
    assert result["source_wall_check"]["status"] == "segment_budget"
    assert result["candidate_summaries"][0]["possible_wall_overlap_sf"] is None


def test_candidate_preview_rechecks_dependencies_after_rendering(env, monkeypatch):
    client, _, _ = env
    cid = _cands(env, LEFT)[0]

    def changed_during_render(*args, **kwargs):
        ann = main._read_annotations("p1")
        ann["sheets"][0]["units_per_px"] *= 2
        main._write_annotations("p1", ann, server_state=True)
        return b"image from stale source", {}

    monkeypatch.setattr("sheet_image.render_sheet_image", changed_during_render)
    assert client.get(ROOT + "/" + cid + "/image", headers=HDR).status_code == 409


def test_simple_painted_strip_overlap_is_advisory_source_evidence(env, monkeypatch):
    client, root, _ = env
    a = _cands(env, rect(.1,.1,.4,.4))[0]
    ink = {"page_pt":[100,100], "flags":[4]*4,
           "segs":[.1,.1,.4,.1, .4,.1,.4,.12, .4,.12,.1,.12, .1,.12,.1,.1],
           "subpaths":[{"filled":True,"i0":0,"i1":4,"x0":.1,"y0":.1,"x1":.4,"y1":.12}]}
    monkeypatch.setattr("sheet_image.extract_sheet_ink", lambda *args: ink)
    response = inspect(client, a)
    response.raise_for_status()
    validate_domain("get_candidate", response.json())
    result = response.json()["diagnostics"]
    finding = next(f for f in result["findings"] if f["kind"] == "possible_wall_overlap")
    assert finding["area_sf"] == pytest.approx(3.6)
    assert finding["candidate_ids"] == [a]
    assert result["source_wall_check"]["strip_count"] == 1
    assert result["semantic_verification"] == "not_graded"
    assert _read_doc(root)["shapes"] == []


def test_cached_floor_model_cutouts_reach_proposal_and_quantity_check(env, monkeypatch):
    client, root, _ = env

    async def cached_room(project_id, body, request):
        return {"status":"ok", "sheet":"plan.pdf#16", "engine":"it33b",
                "verts_norm":LEFT[:-1], "holes_norm":[INNER[:-1]]}

    monkeypatch.setattr(main, "agent_trace_room", cached_room)
    response = client.post(ROOT+"/analyze/trace_room", headers=HDR,
                           json={"sheet_id":"plan.pdf#16", "seed_norm":[.12,.12], "engine":"it33b"})
    response.raise_for_status()
    candidate_id = response.json()["candidate_id"]
    assert response.json()["candidate_count"] == 1
    client.post(ROOT+"/propose", headers=HDR,
                json={"candidate_ids":[candidate_id],"condition_id":"c1"}).raise_for_status()
    result = client.get("/api/projects/p1/canvas/quantity-check", headers=HDR).json()
    assert result["status"] == "passed"
    assert result["shape_checks"][0]["quantities"]["area_sf"] == 18
    assert len(_read_doc(root)["shapes"][0]["verts_norm_holes"]) == 1


@pytest.mark.parametrize("fault", ["duplicate", "scope_is_target", "unknown", "expired", "calibration", "other_actor"])
def test_diagnostics_reject_ambiguous_or_stale_inputs(env, monkeypatch, fault):
    client, root, _ = env
    a, b = _cands(env, LEFT, RIGHT)
    kw = {"compare_candidate_ids": b}
    if fault == "duplicate": kw["compare_candidate_ids"] = a
    if fault == "scope_is_target": kw["scope_candidate_id"] = a
    if fault == "unknown": kw["compare_candidate_ids"] = "cand_missing"
    ann = main._read_annotations("p1")
    if fault == "expired": ann[candidates.KEY][b]["expires_at"] = "2000-01-01T00:00:00Z"
    if fault == "calibration": ann["sheets"][0]["units_per_px"] = .7
    main._write_annotations("p1", ann, server_state=True)
    if fault == "other_actor": monkeypatch.setattr(main, "_require_agent", lambda req: {"name":"agent:other","role":"agent","on_behalf_of":"Other"})
    assert inspect(client, a, **kw).status_code in (404,409,422)
    assert _read_doc(root)["shapes"] == []


def test_repair_effect_matches_saved_geometry_and_persists_lineage(env):
    client, root, _ = env
    a, b = _cands(env, LEFT, INNER)
    out = combine(client, op="difference", candidate_ids=[a,b]).json()
    d = out["repair"]
    assert (d["before_area_sf"], d["after_area_sf"], d["removed_area_sf"], d["added_area_sf"]) == (24,18,6,0)
    assert d["delta_area_sf"] == -6 and d["source_candidate_ids"] == [a,b]
    assert d["location"]["bbox_norm"] == pytest.approx([.15, .15, .25, .25])
    assert d["added"] is None
    assert d["removed"]["region_count"] == 1
    assert d["removed"]["regions"][0]["area_sf"] == 6
    cid = d["result_candidate_ids"][0]
    assert client.get(f"{ROOT}/{cid}", headers=HDR).json()["candidate"]["repair"] == d
    # Previously saved candidates have no region details. They remain readable
    # without fabricating locations that were never stored in their receipt.
    ann = main._read_annotations("p1")
    legacy = {key:value for key,value in d.items() if key not in ("added", "removed")}
    ann[candidates.KEY][cid]["repair"] = legacy
    main._write_annotations("p1", ann, server_state=True)
    response = client.get(f"{ROOT}/{cid}", headers=HDR)
    validate_domain("get_candidate", response.json())
    assert response.json()["candidate"]["repair"] == legacy
    p = client.post(ROOT+"/propose", json={"candidate_ids":[cid],"condition_id":"c1"}, headers=HDR)
    p.raise_for_status()
    r = client.get("/api/projects/p1/canvas/quantity-check", headers=HDR).json()
    assert r["status"] == "passed" and r["shape_checks"][0]["quantities"]["area_sf"] == 18
    assert r["pending_review"] and not r["completion_allowed"]


def test_gap_repair_discloses_added_wall_strip_and_empty_difference(env):
    client, root, _ = env
    a,b = _cands(env, LEFT, RIGHT)
    d = combine(client, op="union", candidate_ids=[a,b], gap_ft=.5).json()["repair"]
    assert d["before_area_sf"] == pytest.approx(46.8)
    assert d["added_area_sf"] == pytest.approx(1.2) and d["after_area_sf"] == 48
    out = combine(client, op="difference", candidate_ids=[a, _cands(env, LEFT)[0]]).json()
    assert out["candidate_count"] == 0 and out["repair"]["after_area_sf"] == 0
    assert out["slivers_dropped"] == 0 and out["repair"]["dropped_sliver_area_sf"] == 0
    assert combine(client, op="difference", candidate_ids=[a,b], gap_ft=.1).status_code == 422


def test_intersection_clips_holes_and_records_the_actual_removed_area(env):
    client, _, _ = env
    a,hole,mask = _cands(env, LEFT, INNER, rect(.2,.1,.4,.3))
    cut = combine(client, op="difference", candidate_ids=[a,hole]).json()["repair"]["result_candidate_ids"][0]
    response = combine(client,op="intersection",candidate_ids=[cut,mask])
    response.raise_for_status()
    validate_domain("combine_candidates",response.json())
    repair = response.json()["repair"]
    assert repair["before_area_sf"] == 18 and repair["after_area_sf"] == 9
    assert repair["removed_area_sf"] == 9 and repair["added_area_sf"] == 0
    assert combine(client, op="intersection", candidate_ids=[a,mask], gap_ft=.1).status_code == 422


def test_duplicate_comparison_respects_holes_and_strict_repair_arguments(env):
    client, root, _ = env
    a,b = _cands(env, LEFT, INNER)
    assert combine(client, op="union", candidate_ids=[a,b], gap_ft=True).status_code == 422
    assert combine(client, op="union", candidate_ids=[a,b], arbitrary=True).status_code == 422
    cut1 = combine(client, op="difference", candidate_ids=[a,b]).json()["rooms"][0]["candidate_id"]
    cut2 = combine(client, op="difference", candidate_ids=[a,b]).json()["rooms"][0]["candidate_id"]
    # An uncut exterior and a polygon with that exterior and a real cutout
    # are distinct. Reissuing the SAME cutout under a new ID is a duplicate.
    for cid in (a,cut1):
        client.post(ROOT+"/propose",json={"candidate_ids":[cid],"condition_id":"c1"},headers=HDR).raise_for_status()
    assert client.post(ROOT+"/propose",json={"candidate_ids":[cut2],"condition_id":"c1"},headers=HDR).status_code == 409


def test_repair_refreshes_explicit_scope_coverage_including_empty_result(env):
    client, root, _ = env
    a, b, scope = _cands(env, LEFT, INNER, LEFT)
    before = inspect(client,a,compare_candidate_ids=b,scope_candidate_id=scope).json()["diagnostics"]
    assert before["uncovered_area_sf"] == 0
    result = combine(client,op="difference",candidate_ids=[a,b],scope_candidate_id=scope)
    result.raise_for_status()
    validate_domain("combine_candidates",result.json())
    coverage = result.json()["repair"]["scope_after"]
    assert coverage["scope_area_sf"] == 24 and coverage["covered_area_sf"] == 18 and coverage["uncovered_area_sf"] == 6
    assert coverage["selected_candidate_ids"] == result.json()["repair"]["result_candidate_ids"]
    assert not coverage["completion_allowed"]
    result = combine(client,op="difference",candidate_ids=[a,b,scope])
    result.raise_for_status()
    assert result.json()["candidate_count"] == 0
    assert combine(client,op="difference",candidate_ids=[a,b],scope_candidate_id=a).status_code == 422


def test_empty_repair_rechecks_dependencies_before_reporting(env, monkeypatch):
    from agent_runtime import geometry_diagnostics
    client, root, _ = env
    a, b = _cands(env, LEFT, LEFT)
    original = geometry_diagnostics.area_records

    def changed(project_id, ann, ids, owner):
        captured = original(project_id, ann, ids, owner)
        ann["sheets"][0]["units_per_px"] *= 2
        return captured

    monkeypatch.setattr(geometry_diagnostics, "area_records", changed)
    before = copy.deepcopy(_read_doc(root))
    response = combine(client, op="difference", candidate_ids=[a, b])
    assert response.status_code == 409
    assert _read_doc(root) == before
