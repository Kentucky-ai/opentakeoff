"""derive_base on a dense sheet (eval 2026-10-20, Delta #5, 62 rooms): the figure ran 149 s inside the async route, so the
server's event loop answered nothing else and the turn's next calls failed "did not answer within 30s"; the canvas lock
was held for all of it. The figure now runs on a worker thread with the canvas unlocked, and the write re-checks it."""
import asyncio
import json
import threading

import httpx
import pytest

import agent_tools
import main
from project_lock import project_write_lock
from test_derive_base import _derive, _read_doc, _room, ws  # noqa: F401  (fixture)


def test_the_figure_runs_off_the_event_loop_and_outside_the_canvas_lock(ws, monkeypatch):  # noqa: F811
    """A room drawn while the figure runs is figured in under the write lock, never lost."""
    client, tmp = ws
    real = main._base_room_cuts
    seen = []

    def cuts(project_id, s, room, *a, **kw):
        try:
            asyncio.get_running_loop()
            on_loop = True
        except RuntimeError:
            on_loop = False
        free = []

        def probe():                # another thread could take the canvas lock now: nothing holds it
            lock = project_write_lock(project_id)
            got = lock.acquire(blocking=False)
            if got:
                lock.release()
            free.append(got)
        t = threading.Thread(target=probe)
        t.start()
        t.join()
        seen.append((s["id"], on_loop, free[0]))
        if len(seen) == 1:          # the estimator draws another room while the figure runs
            doc = _read_doc(tmp)
            doc["shapes"].append(_room("shp-room-3", perimeter=12.0, label="CLOSET 102"))
            (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
        return real(project_id, s, room, *a, **kw)

    monkeypatch.setattr(main, "_base_room_cuts", cuts)
    r = _derive(client, propose=True)
    assert r.status_code == 200, r.text
    first = seen[:2]                                   # the figure made outside the lock
    assert [x[0] for x in first] == ["shp-room-1", "shp-room-2"]
    assert all(not on_loop and free for _sid, on_loop, free in first)
    rooms = {x["source_shape_id"] for x in r.json()["rooms"]}
    assert rooms == {"shp-room-1", "shp-room-2", "shp-room-3"}       # the room drawn meanwhile is in
    assert r.json()["proposed"] == 3 and r.json()["total_lf"] == 78
    runs = [s for s in _read_doc(tmp)["shapes"] if s.get("condition_id") == "c2"]
    assert len(runs) == 3


from test_assistant_tools import text_block


def test_on_the_stream_a_floor_takeoff_call_has_room_for_its_own_work(monkeypatch):
    """Each call waits up to wait_s for the model and then does the sheet's own work (Delta: past 150 s): its client limit
    covers both, and the segment clock does not run while it waits."""
    from agent_runtime.budget import ExecutionBudget, budget_scope
    monkeypatch.setattr(__import__("floor_model"), "mode", lambda: "gateway")
    real_client = httpx.Client
    limits = []

    def client(**kw):
        limits.append(kw["timeout"])
        return real_client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"status": "done"})), **kw)
    monkeypatch.setattr(httpx, "Client", client)
    with budget_scope(ExecutionBudget(10.0, 24, 64, clock=lambda: 0.0, streamed=True)):
        agent_tools.run_tool("p1", "floor_takeoff", {"sheet_id": "plan.pdf#16"}, "http://local")
    assert limits == [55.0 + agent_tools.FLOOR_STREAM_AFTER_S]
    limits.clear()
    with budget_scope(ExecutionBudget(500.0, 24, 64, clock=lambda: 0.0)):              # the blocking route: as before
        agent_tools.run_tool("p1", "floor_takeoff", {"sheet_id": "plan.pdf#16"}, "http://local")
    assert limits == [agent_tools.BY_NAME["floor_takeoff"]["timeout"]]


def test_a_timeout_reports_the_real_wait(monkeypatch):
    """The message said "within 30s" for a call that waited 149 s (and for reads that failed at once behind it)."""
    real_client = httpx.Client

    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    monkeypatch.setattr(httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(slow), **kw))
    ticks = iter([100.0, 249.0])
    monkeypatch.setattr(agent_tools.time, "monotonic", lambda: next(ticks))
    with pytest.raises(agent_tools.ToolError) as error:
        agent_tools._loopback("derive_base", "POST", "/api/projects/p1/canvas/derive-base", "http://local", "t",
                              body={}, timeout=30.0)
    text = str(error.value)
    assert "did not answer after 149s" in text and "limit was 30s" in text and "may still be working" in text
