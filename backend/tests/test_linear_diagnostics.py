"""Linear candidate observations retain source bindings and never connect runs."""
import copy
import json

import pytest
from starlette.requests import Request

import main
from agent_runtime import candidates, receipts
from agent_runtime.contracts import validate_domain
from test_agent_candidates import environment
from test_agent_shapes import HDR, ws
from test_geometry_diagnostics import _cands, rect

ROOT = "/api/projects/p1/canvas/agent-candidates"


def lines(environment, *paths):
    _, root = environment
    ann = main._read_annotations("p1")
    request = Request({"type":"http", "headers":[(b"x-spline-agent-token",HDR["X-Spline-Agent-Token"].encode())]})
    owner = receipts.owner(request,{"role":"agent"})
    ids = []
    for path in paths:
        result = candidates.register("p1", ann, {"sheet":"plan.pdf#16", "points_norm":path},
            "trace_line", owner, candidates.capture("p1",ann), main._candidate_metrics)
        ids.append(result["candidate_id"])
    main._write_annotations("p1", ann, server_state=True)
    return ids


def inspect(client, cid, **kw):
    response = client.get(ROOT+"/"+cid, headers=HDR, params={"diagnostics":"true", **kw})
    response.raise_for_status()
    validate_domain("get_candidate",response.json())
    return response.json()["linear_diagnostics"]


def test_duplicate_runs_and_explicit_scope_quantities_are_read_only(environment):
    client, _ = environment
    a,b = lines(environment, [[.1,.2],[.5,.2]], [[.1,.2],[.5,.2]])
    scope = _cands((*environment, {}), rect(.2,.1,.4,.3))[0]
    before = copy.deepcopy(main._read_annotations("p1"))
    result = inspect(client,a,compare_candidate_ids=b,scope_candidate_id=scope)
    assert result["selected_length_ft"] == 16
    assert result["unique_length_ft"] == 8 and result["repeated_length_ft"] == 8
    assert result["within_scope_length_ft"] == 4 and result["outside_scope_length_ft"] == 4
    assert result["finding_counts"]["shared_length"] == 1
    assert result["finding_counts"]["outside_scope"] == 4
    assert "area_sf" not in json.dumps(result) and "verts_norm" not in json.dumps(result)
    assert result["semantic_verification"] == "not_graded" and not result["completion_allowed"]
    assert main._read_annotations("p1") == before


def test_crossings_and_explicit_endpoint_gaps_are_distinct(environment):
    client, _ = environment
    a,b,c = lines(environment, [[.1,.2],[.5,.2]], [[.3,.1],[.3,.3]], [[.51,.2],[.7,.2]])
    result = inspect(client,a,compare_candidate_ids=b+","+c)
    assert result["finding_counts"]["crossing"] == 1
    assert result["finding_counts"]["endpoint_gap"] == 0
    assert result["repeated_length_ft"] == 0
    result = inspect(client,a,compare_candidate_ids=b+","+c,near_distance_ft=.25)
    gap = next(r for r in result["findings"] if r["kind"] == "endpoint_gap")
    assert gap["distance_ft"] == .2 and gap["candidate_ids"] == [a,c]
    assert gap["endpoints_norm"][0] == pytest.approx([.5,.2])
    assert gap["endpoints_norm"][1] == pytest.approx([.51,.2])


def test_backtracking_and_short_runs_are_visible(environment):
    client, _ = environment
    a,b = lines(environment, [[.1,.1],[.5,.1],[.2,.1]], [[.7,.1],[.701,.1]])
    result = inspect(client,a,compare_candidate_ids=b)
    row = result["candidate_summaries"][0]
    assert row["length_ft"] == 14 and row["unique_length_ft"] == 8
    assert row["repeated_length_ft"] == 6 and not row["is_simple"]
    assert result["finding_counts"]["self_intersection"] == 1
    assert result["finding_counts"]["short_run"] == 1


def test_area_scope_holes_exclude_line_length_and_junction_is_not_a_gap(environment):
    client, _ = environment
    a,b = lines(environment, [[.1,.2],[.3,.2]], [[.3,.2],[.3,.4]])
    outer,hole = _cands((*environment,{}), rect(.1,.1,.3,.3), rect(.15,.15,.25,.25))
    clipped = client.post(ROOT+"/combine",headers=HDR,json={"op":"difference","candidate_ids":[outer,hole]})
    clipped.raise_for_status()
    scope = clipped.json()["repair"]["result_candidate_ids"][0]
    result = inspect(client,a,scope_candidate_id=scope)
    assert result["within_scope_length_ft"] == 2 and result["outside_scope_length_ft"] == 2
    result = inspect(client,a,compare_candidate_ids=b,near_distance_ft=.25)
    assert result["finding_counts"]["junction"] == 1 and result["finding_counts"]["endpoint_gap"] == 0


def test_closed_path_seam_is_not_an_endpoint_junction(environment):
    client, _ = environment
    loop,line = lines(environment, [[.1,.1],[.3,.1],[.3,.3],[.1,.3],[.1,.1]], [[0,0],[.2,.2]])
    result = inspect(client,loop,compare_candidate_ids=line,near_distance_ft=.25)
    assert result["candidate_summaries"][0]["is_closed"]
    assert result["finding_counts"]["crossing"] == 1
    assert result["finding_counts"]["junction"] == 0 and result["finding_counts"]["endpoint_gap"] == 0


def test_dense_duplicate_result_fits_model_allowance(environment):
    from agent_tools import result_text
    client, _ = environment
    ids = lines(environment, *[[[.1,.2],[.5,.2]] for _ in range(49)])
    response = client.get(ROOT+"/"+ids[0], headers=HDR,
        params={"diagnostics":"true", "compare_candidate_ids":",".join(ids[1:])})
    response.raise_for_status()
    result = json.loads(result_text(response.json(),20000))["linear_diagnostics"]
    assert len(result["candidate_summaries"]) == 49
    assert result["finding_count"] == 1176 and len(result["findings"]) == 20 and result["truncated"]
    assert result["unique_length_ft"] == 8 and result["repeated_length_ft"] == 384


@pytest.mark.parametrize("fault", ["scope_is_line", "mixed_roles", "near_distance", "calibration", "owner", "vertices"])
def test_unsupported_or_stale_diagnostics_fail_without_writing(environment, monkeypatch, fault):
    client, _ = environment
    a,b = lines(environment, [[.1,.2],[.5,.2]], [[.1,.2],[.5,.2]])
    args = {"diagnostics":"true", "compare_candidate_ids":b}
    if fault == "scope_is_line": args["scope_candidate_id"] = b
    if fault == "mixed_roles": args["compare_candidate_ids"] = _cands((*environment,{}),rect(.1,.1,.4,.4))[0]
    if fault == "near_distance": args["near_distance_ft"] = 2.1
    if fault == "owner": monkeypatch.setattr(main,"_require_agent",lambda req:{"name":"agent:other","role":"agent","on_behalf_of":"Other"})
    if fault in ("calibration", "vertices"):
        ann=main._read_annotations("p1")
        if fault == "calibration": ann["sheets"][0]["units_per_px"] *= 2
        else: ann[candidates.KEY][a]["geometry"] = [[.1+i*.0001,.2] for i in range(1001)]
        main._write_annotations("p1",ann,server_state=True)
    before=copy.deepcopy(main._read_annotations("p1"))
    assert client.get(ROOT+"/"+a, headers=HDR, params=args).status_code in (404,409,422)
    assert main._read_annotations("p1") == before
