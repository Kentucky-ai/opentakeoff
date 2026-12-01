"""Recover committed proposals without repeating effects, including lost replies."""
import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient

import agent_tools
import main
from agent_runtime import receipts
from conftest import put_ann
from test_agent_shapes import HDR, VERTS, _append, _read_doc, ws


def body():
    return {"shapes": [{"sheet_id": "plan.pdf#16", "condition_id": "c1", "verts_norm": VERTS}]}


def test_repeated_request_returns_original_after_other_writes_and_restart(ws, monkeypatch):
    client, tmp = ws
    headers = {**HDR, "X-Agent-Operation-ID": "proposal-one"}
    first = client.post("/api/projects/p1/canvas/agent-shapes", json=body(), headers=headers)
    assert first.status_code == 200
    assert first.json()["operation_id"] == "proposal-one"
    _append(client, body()["shapes"])
    # Replay reads persisted state, not an in-memory request cache.
    second = TestClient(main.app)
    second.cookies.clear()
    replay = second.post("/api/projects/p1/canvas/agent-shapes", json=body(), headers=headers).json()
    assert replay["replayed"] is True
    assert replay["shape_ids"] == first.json()["shape_ids"]
    assert replay["rev"] == first.json()["rev"]
    assert len(_read_doc(tmp)["shapes"]) == 2
    receipt = second.get("/api/projects/p1/canvas/agent-operations/proposal-one", headers=HDR).json()
    assert receipt["status"] == "committed" and receipt["result"]["shape_ids"] == replay["shape_ids"]
    assert "owner" not in json.dumps(receipt) and HDR["X-Spline-Agent-Token"] not in json.dumps(receipt)


def test_id_reuse_with_different_payload_is_conflict_and_does_not_write(ws):
    client, tmp = ws
    headers = {**HDR, "X-Agent-Operation-ID": "same"}
    client.post("/api/projects/p1/canvas/agent-shapes", json=body(), headers=headers).raise_for_status()
    changed = body()
    changed["shapes"][0]["label"] = "A different room"
    assert client.post("/api/projects/p1/canvas/agent-shapes", json=changed, headers=headers).status_code == 409
    assert len(_read_doc(tmp)["shapes"]) == 1


def test_concurrent_identical_requests_commit_once(ws):
    client, tmp = ws
    headers = {**HDR, "X-Agent-Operation-ID": "racing"}
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: client.post("/api/projects/p1/canvas/agent-shapes", json=body(), headers=headers), range(8)))
    assert all(r.status_code == 200 for r in results)
    assert len({r.json()["shape_ids"][0] for r in results}) == 1
    assert sum(not r.json()["replayed"] for r in results) == 1
    assert len(_read_doc(tmp)["shapes"]) == 1


def test_failed_batch_commits_neither_shapes_nor_receipt(ws):
    client, tmp = ws
    payload = body()
    payload["shapes"].append({**payload["shapes"][0], "condition_id": "missing"})
    response = client.post("/api/projects/p1/canvas/agent-shapes", json=payload,
                           headers={**HDR, "X-Agent-Operation-ID": "bad"})
    assert response.status_code == 422
    assert _read_doc(tmp)["shapes"] == [] and receipts.KEY not in _read_doc(tmp)


def test_browser_cannot_forge_or_delete_receipts(ws):
    client, tmp = ws
    client.post("/api/projects/p1/canvas/agent-shapes", json=body(), headers={**HDR, "X-Agent-Operation-ID": "real"}).raise_for_status()
    human = TestClient(main.app)
    url = "/api/projects/p1/canvas/annotations"
    doc = human.get(url).json()
    assert receipts.KEY not in doc
    doc[receipts.KEY] = {"forged": {"result": {"shape_ids": ["fake"]}}}
    put_ann(human, doc).raise_for_status()
    assert set(_read_doc(tmp)[receipts.KEY]) == {"real"}
    assert human.get("/api/projects/p1/canvas/agent-operations/real").status_code == 403
    missing = client.get("/api/projects/p1/canvas/agent-operations/missing", headers=HDR)
    assert missing.status_code == 404 and "may still be running" in missing.json()["detail"]


def test_credential_and_project_scopes_are_enforced(ws, monkeypatch):
    client, tmp = ws
    client.post("/api/projects/p1/canvas/agent-shapes", json=body(), headers={**HDR, "X-Agent-Operation-ID": "owned"}).raise_for_status()
    monkeypatch.setattr(main, "_require_agent", lambda request: {"name": "agent:mcp", "role": "agent", "on_behalf_of": "Sam Estimator"})
    assert client.get("/api/projects/p1/canvas/agent-operations/owned", headers=HDR).status_code == 404
    assert client.post("/api/projects/p1/canvas/agent-shapes", json=body(), headers={**HDR, "X-Agent-Operation-ID": "owned"}).status_code == 409
    assert len(_read_doc(tmp)["shapes"]) == 1


def test_personal_actor_scope_survives_turn_credential_renewal():
    from starlette.requests import Request

    def request(token):
        return Request({"type": "http", "headers": [(b"x-spline-agent-token", token.encode())]})

    person = {"name": "agent:mcp", "role": "agent", "on_behalf_of_id": "seat-123", "on_behalf_of": "Sam Estimator"}
    first = receipts.owner(request("old-turn"), person)
    assert receipts.owner(request("new-turn"), {**person, "on_behalf_of": "Renamed seat"}) == first
    assert receipts.owner(request("new-turn"), {**person, "on_behalf_of_id": "other-seat"}) != first
    assert receipts.owner(request("shared-A"), {"role": "agent"}) != receipts.owner(request("shared-B"), {"role": "agent"})


def test_lost_response_is_recoverable_through_real_tool_and_receipt(ws, monkeypatch):
    client, tmp = ws
    original_httpx = httpx.Client
    op_id = []

    def network(request):
        op_id.append(request.headers["X-Agent-Operation-ID"])
        response = client.post(request.url.path, json=json.loads(request.content), headers=dict(request.headers))
        assert response.status_code == 200
        raise httpx.ReadTimeout("reply lost after commit", request=request)

    monkeypatch.setattr(httpx, "Client", lambda **kw: original_httpx(transport=httpx.MockTransport(network), **kw))
    with pytest.raises(agent_tools.ToolError, match="outcome unknown") as error:
        agent_tools.run_tool("p1", "propose_takeoff", body(), "http://testserver", HDR["X-Spline-Agent-Token"])
    assert op_id[0] in str(error.value) and "never generate a new ID" in str(error.value)
    assert len(_read_doc(tmp)["shapes"]) == 1
    monkeypatch.setattr(httpx, "Client", original_httpx)
    recovery = client.get(f"/api/projects/p1/canvas/agent-operations/{op_id[0]}", headers=HDR)
    recovery.raise_for_status()
    retry = client.post("/api/projects/p1/canvas/agent-shapes", json=body(), headers={**HDR, "X-Agent-Operation-ID": op_id[0]})
    assert retry.json()["shape_ids"] == recovery.json()["result"]["shape_ids"]
    assert len(_read_doc(tmp)["shapes"]) == 1


def test_write_failure_rolls_back_receipt_and_corpus_failure_keeps_it(ws, monkeypatch):
    client, tmp = ws
    original = main._write_annotations
    monkeypatch.setattr(main, "_write_annotations", lambda *a, **kw: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        client.post("/api/projects/p1/canvas/agent-shapes", json=body(), headers={**HDR, "X-Agent-Operation-ID": "write-failed"})
    assert _read_doc(tmp)["shapes"] == [] and receipts.KEY not in _read_doc(tmp)
    monkeypatch.setattr(main, "_write_annotations", original)

    async def failed_capture(*a, **kw):
        raise OSError("capture unavailable after commit")

    monkeypatch.setattr(main, "_bank_capture", failed_capture)
    with pytest.raises(OSError):
        client.post("/api/projects/p1/canvas/agent-shapes", json=body(), headers={**HDR, "X-Agent-Operation-ID": "committed"})
    response = client.get("/api/projects/p1/canvas/agent-operations/committed", headers=HDR)
    assert response.status_code == 200 and response.json()["status"] == "committed"
    assert len(_read_doc(tmp)["shapes"]) == 1


def test_corrupt_document_cannot_turn_a_retry_into_a_new_write(ws):
    client, tmp = ws
    path = tmp / "p1" / "takeoff_canvas" / "annotations.json"
    path.write_text("{broken")
    response = client.post("/api/projects/p1/canvas/agent-shapes", json=body(), headers={**HDR, "X-Agent-Operation-ID": "retry"})
    assert response.status_code == 503
    assert path.read_text() == "{broken"


def test_a_proposed_shape_carries_its_quantity_without_a_canvas_save(ws, monkeypatch):
    """send_takeoff_to_estimate sums shape.computed, which only a browser canvas save used to fill: an agent-only
    workflow (propose, approve on the review page, send) put null quantities in the estimate (MCP sweep-15). The
    shared ruler itself is proved on a real sheet by mcp/test/e2e.test.mjs (431.39 SF); this fixture has no PDF."""
    import canvas_metrics
    seen = []

    def ruler(project_id, annotations):
        for shape in annotations["shapes"]:
            seen.append(shape["id"])
            shape["computed"] = {"area_sf": 12.5, "perimeter_lf": 14}
    monkeypatch.setattr(canvas_metrics, "recompute", ruler)
    client, tmp = ws
    ids = client.post("/api/projects/p1/canvas/agent-shapes", json=body(), headers=HDR).json()["shape_ids"]
    assert seen == ids
    assert _read_doc(tmp)["shapes"][0]["computed"] == {"area_sf": 12.5, "perimeter_lf": 14}


def test_a_ruler_that_cannot_answer_does_not_lose_the_proposal(ws, monkeypatch):
    import canvas_metrics
    from fastapi import HTTPException

    def down(project_id, annotations):
        raise HTTPException(503, "no ruler")
    monkeypatch.setattr(canvas_metrics, "recompute", down)
    client, tmp = ws
    assert client.post("/api/projects/p1/canvas/agent-shapes", json=body(), headers=HDR).status_code == 200
    assert "computed" not in _read_doc(tmp)["shapes"][0]
