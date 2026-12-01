import copy

import pytest

import main
from agent_runtime.tracing import recommend
from agent_runtime import candidates
from test_wall_fills import Ink, _room_with_door, norm
from test_agent_trace import ws, HDR, SHEET


DEP = {"upp": .05, "source_hash": "a" * 64, "calibration": {"support":"uniform_sheet", "confirmation":"confirmed"}}


def test_observed_painted_walls_select_fills_but_text_blocks_do_not():
    ink = _room_with_door(Ink()).payload()
    before = copy.deepcopy(ink)
    answer = recommend(ink, DEP, "trace_room", seed=norm(200,200))
    assert answer["engine"] == "fills" and answer["evidence"]["wall_fill_count"] == 5
    assert ink == before
    blocks = Ink()
    for x in range(4): blocks.rect(100+x*30,100,120+x*30,120,filled=True)
    assert recommend(blocks.payload(), DEP, "trace_room")["engine"] == "net"


def test_linework_uses_existing_single_and_batch_engines():
    ink = Ink().rect(100,100,300,250,width=1).payload()
    assert recommend(ink, DEP, "trace_room")["engine"] == "net"
    assert recommend(ink, DEP, "detect_rooms")["engine"] == "cells"
    assert recommend(ink, {**DEP,"upp":0}, "trace_room")["reason"] == "no_physical_scale"
    assert recommend(Ink().payload(), DEP, "trace_room")["reason"] == "no_vector_ink"


@pytest.mark.parametrize("fill_rgb", [None, [1, 1, 1]])
def test_disconnected_compound_fill_uses_mask_tracer(fill_rgb):
    ink = Ink().rect(100,100,300,250,filled=True).rect(110,110,290,240,filled=True).payload()
    # One PDF path carries two disconnected loops; flattening them into a
    # single polygon can paint the room interior as wall.
    ink["subpaths"][0]["i1"] = ink["subpaths"][1]["i1"]
    ink["subpaths"] = ink["subpaths"][:1]
    if fill_rgb is not None:
        ink["subpaths"][0]["fill_rgb"] = fill_rgb
    for tool in ("trace_room", "detect_rooms"):
        result = recommend(ink, DEP, tool, seed=norm(200,180))
        assert result["engine"] == "flood"
        assert result["reason"] == "compound_fill_topology_requires_mask_tracer"
        assert result["evidence"]["ambiguous_filled_paths"] == 1


def test_unsupported_scale_never_uses_global_scale_to_classify_walls():
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        recommend(Ink().payload(), {**DEP,"calibration":{"support":"unsupported_regions_or_axes"}}, "trace_room")


def test_candidate_api_defaults_to_source_routing_and_preserves_explicit_engine(ws, monkeypatch):
    client, root = ws
    seen = []
    async def trace(project_id, body, request):
        seen.append(body.engine)
        return {"status":"open", "note":"fixture refusal"}
    monkeypatch.setattr(main,"agent_trace_room",trace)
    url = "/api/projects/p1/canvas/agent-candidates/analyze/trace_room"
    body = {"sheet_id":SHEET,"seed_norm":[.325,.3]}
    r = client.post(url,json=body,headers=HDR)
    assert r.status_code == 200, r.text
    assert seen == ["net"] and r.json()["tracing_recommendation"]["evidence"]["source_hash"]
    r = client.post(url,json={**body,"engine":"flood"},headers=HDR)
    assert r.status_code == 200 and seen == ["net","flood"]
    assert "tracing_recommendation" not in r.json()
    assert not main._read_annotations("p1").get(candidates.KEY)
