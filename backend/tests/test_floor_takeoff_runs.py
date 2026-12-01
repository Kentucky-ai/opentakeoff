"""One floor takeoff run per sheet per turn (live 2026-10-26, Office Building A161A: the chat's repeat calls each re-ran the
2-3 minute takeoff, so the turn looped), Stop ending that run, the floor model's rooms previewed on the canvas while the
takeoff finishes, and one page parse serving every page-vector variant."""
import asyncio
import threading
import time

import pytest

import agent_tokens
import agent_tools
import floor_preview
import main
import pdf_fixtures as fitz
import sheet_image
from deps import AGENT_TOKEN_HEADER


class _Req:
    def __init__(self, token="turn_t1", gone=False):
        self.headers = {AGENT_TOKEN_HEADER: token}
        self._gone = gone

    async def is_disconnected(self):
        return self._gone


@pytest.fixture
def runs(monkeypatch):
    calls = {"n": 0, "release": None, "result": {"status": "done", "proposed_count": 3}}

    async def watched(project_id, body, request):
        calls["n"] += 1
        await calls["release"].wait()
        return dict(calls["result"])
    monkeypatch.setattr(main, "_floor_takeoff_watched", watched)
    monkeypatch.setattr(main, "_floor_result_on_canvas", lambda pid, out: calls.get("on_canvas", True))   # no canvas here
    monkeypatch.setattr(main, "FLOOR_STOP_POLL_S", 0.01)
    main._FLOOR_RUNS.clear()
    yield calls
    main._FLOOR_RUNS.clear()


def test_one_run_per_sheet_joined_across_turns_and_a_turn_never_runs_it_twice(runs):
    runs["result"] = {"status": "done", "proposed_count": 3, "proposed": [{"finish": "CPT-1", "rooms": ["101", "102"]}]}

    async def go():
        runs["release"] = asyncio.Event()
        body = main.FloorTakeoffBody(sheet_id="a.pdf#1")
        first = asyncio.create_task(main.agent_floor_takeoff("p1", body, _Req("turn_a")))
        await asyncio.sleep(0.05)
        second = asyncio.create_task(main.agent_floor_takeoff("p1", body, _Req("turn_b")))   # the next message's turn
        await asyncio.sleep(0.05)
        runs["release"].set()
        a, b = await first, await second
        again = await main.agent_floor_takeoff("p1", body, _Req("turn_a"))     # the same turn asks again
        later = await main.agent_floor_takeoff("p1", body, _Req("turn_c"))     # a later turn runs afresh
        return a, b, again, later
    a, b, again, later = asyncio.run(go())
    assert runs["n"] == 2 and a["proposed_count"] == b["proposed_count"] == 3
    assert "joined_run" not in a and "joined_run" in b
    assert again["proposed_count"] == 0 and again["already_on_canvas"] == ["101", "102"] and "nothing ran again" in again["next"]
    assert later["proposed_count"] == 3


def test_the_same_turn_runs_again_once_its_rooms_were_withdrawn(runs):
    """A repeat gets the earlier result only while it still describes the canvas: its rooms withdrawn, it runs again."""
    async def go():
        runs["release"] = asyncio.Event()
        runs["release"].set()
        body = main.FloorTakeoffBody(sheet_id="a.pdf#1")
        first = await main.agent_floor_takeoff("p1", body, _Req("turn_a"))
        runs["on_canvas"] = False
        return first, await main.agent_floor_takeoff("p1", body, _Req("turn_a"))
    first, again = asyncio.run(go())
    assert runs["n"] == 2 and first["proposed_count"] == again["proposed_count"] == 3


def test_a_result_its_caller_never_received_goes_to_the_next_call(runs):
    async def go():
        runs["release"] = asyncio.Event()
        body = main.FloorTakeoffBody(sheet_id="a.pdf#1")
        first = asyncio.create_task(main.agent_floor_takeoff("p1", body, _Req(gone=True)))
        await asyncio.sleep(0.05)
        runs["release"].set()
        await first                        # the client had hung up (the chat's call timed out)
        return await main.agent_floor_takeoff("p1", body, _Req())
    out = asyncio.run(go())
    assert runs["n"] == 1 and out["proposed_count"] == 3 and "joined_run" in out


def test_still_running_is_never_reused(runs):
    runs["result"] = {"status": "running", "job_id": "sh_1"}

    async def go():
        runs["release"] = asyncio.Event()
        runs["release"].set()
        body = main.FloorTakeoffBody(sheet_id="a.pdf#1")
        return [await main.agent_floor_takeoff("p1", body, _Req()) for _ in range(2)]
    outs = asyncio.run(go())
    # "running" is never handed back as a finished result; each such answer leaves the job collected in the background
    assert runs["n"] >= 2 and all(o["status"] == "running" and "joined_run" not in o and o.get("collecting") for o in outs)


def test_a_call_that_answers_running_leaves_the_job_collected_and_the_next_call_gets_its_rooms(runs, monkeypatch):
    """Live 2026-11-05: every floor_takeoff call hit its 55 s wait, answered running with nothing proposed, and the next
    call started over. The job is now collected in the background; the next call takes that run's result."""
    seen = []

    async def watched(project_id, body, request):
        seen.append(body.wait_s)
        if body.wait_s is None:
            return {"status": "running", "job_id": "sh_1"}
        return {"status": "done", "proposed_count": 7}
    monkeypatch.setattr(main, "_floor_takeoff_watched", watched)

    async def go():
        body = main.FloorTakeoffBody(sheet_id="a.pdf#1")
        first = await main.agent_floor_takeoff("p1", body, _Req())
        await asyncio.sleep(0.05)                       # the background collection answers meanwhile
        second = await main.agent_floor_takeoff("p1", body, _Req())
        return first, second
    first, second = asyncio.run(go())
    assert first["status"] == "running" and first["collecting"] is True and "joins the same run" in first["next"]
    assert second["status"] == "done" and second["proposed_count"] == 7 and "joined_run" in second
    assert seen == [None, main.FLOOR_BACKGROUND_WAIT_S]          # nothing started over


def test_stop_cancels_the_run(runs, monkeypatch):
    stop = threading.Event()
    agent_tokens.watch_stop("turn_t1", stop.is_set)
    cancelled = {}

    async def watched(project_id, body, request):
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled["yes"] = True
            raise
    monkeypatch.setattr(main, "_floor_takeoff_watched", watched)

    async def go():
        task = asyncio.create_task(main.agent_floor_takeoff("p1", main.FloorTakeoffBody(sheet_id="a.pdf#1"), _Req()))
        await asyncio.sleep(0.05)
        stop.set()
        out = await asyncio.wait_for(task, 5)
        await asyncio.sleep(0.05)
        return out
    try:
        out = asyncio.run(go())
    finally:
        agent_tokens.revoke_turn("turn_t1")
    assert out["status"] == "stopped" and cancelled.get("yes")
    assert agent_tokens.turn_stopped("turn_t1")             # a Stopped turn stays stopped after it ends


def test_stop_after_the_turn_ended_still_cancels_its_run_unless_another_turn_waits(runs, monkeypatch):
    stop_a = threading.Event()
    agent_tokens.watch_stop("turn_sa", stop_a.is_set)
    agent_tokens.watch_stop("turn_sb", lambda: False)
    cancelled = {}

    async def watched(project_id, body, request):
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled["yes"] = True
            raise
    monkeypatch.setattr(main, "_floor_takeoff_watched", watched)

    async def go(with_b):
        body = main.FloorTakeoffBody(sheet_id="a.pdf#2" if with_b else "a.pdf#3")
        a = asyncio.create_task(main.agent_floor_takeoff("p1", body, _Req("turn_sa")))
        b = asyncio.create_task(main.agent_floor_takeoff("p1", body, _Req("turn_sb"))) if with_b else None
        await asyncio.sleep(0.05)
        stop_a.set()
        agent_tokens.revoke_turn("turn_sa")         # the Stopped turn ends at once; its run must still see the Stop
        out = await asyncio.wait_for(a, 5)
        await asyncio.sleep(0.05)
        out["cancelled_while_running"] = bool(cancelled.pop("yes", False))   # before the loop's teardown cancels anything
        if b:
            b.cancel()
        return out
    try:
        res = asyncio.run(go(True))
        assert res["status"] == "stopped" and not res["cancelled_while_running"]   # turn b still waits: the run goes on
        res = asyncio.run(go(False))
        assert res["status"] == "stopped" and res["cancelled_while_running"]
    finally:
        agent_tokens.revoke_turn("turn_sb")


def test_floor_preview_holds_the_model_rooms_until_cleared(monkeypatch):
    floor_preview.clear("p1")
    floor_preview.put("p1", "a.pdf#1", [[[0, 0], [1, 0], [1, 1]], [[0, 0]], None])
    got = floor_preview.get("p1")
    assert got["sheet_id"] == "a.pdf#1" and got["rooms"] == [[[0, 0], [1, 0], [1, 1]]]
    assert floor_preview.has("p1", "a.pdf#1") and not floor_preview.has("p1", "b.pdf#1")
    monkeypatch.setattr(floor_preview, "TTL_S", 0)
    assert floor_preview.get("p1") is None
    monkeypatch.setattr(floor_preview, "TTL_S", 900)
    floor_preview.put("p1", "a.pdf#1", [[[0, 0], [1, 0], [1, 1]]])
    floor_preview.clear("p1")
    assert floor_preview.get("p1") is None


def test_one_page_parse_serves_every_page_vector_variant(tmp_path, monkeypatch):
    doc = fitz.open()
    page = doc.new_page(width=200, height=300)
    page.draw_rect(fitz.Rect(20, 30, 80, 90))
    page.draw_line(fitz.Point(10, 10), fitz.Point(150, 10))
    doc.save(tmp_path / "plan.pdf")
    doc.close()
    sheet_image._page_vectors_cached.cache_clear()
    parses = []
    real = sheet_image._page_vectors_cached.__wrapped__
    monkeypatch.setattr(sheet_image, "_page_vectors_cached",
                        __import__("functools").lru_cache(maxsize=4)(lambda *a: parses.append(a) or real(*a)))
    plain = sheet_image._page_vectors(tmp_path, "plan.pdf#1")
    lum = sheet_image._page_vectors(tmp_path, "plan.pdf#1", include_luminance=True)
    bare = sheet_image._page_vectors(tmp_path, "plan.pdf#1", include_luminance=True, image_frac=False)
    assert len(parses) == 1
    assert "lum" not in plain and len(lum["lum"]) == len(lum["flags"]) == len(plain["flags"]) > 0
    assert plain["segs"] == lum["segs"] and bare["image_frac"] is None and plain["image_frac"] is not None
    assert sheet_image.sheet_page_pt(tmp_path, "plan.pdf#1") == (200.0, 300.0, 0)


def test_the_plan_indexers_scale_read_answers_the_takeoff_without_reading_the_sheet(monkeypatch, tmp_path):
    """The scales come with the set's index (the Plan Indexer's drawings.scale_reads, kept per file content and page):
    the takeoff answers from them and nothing reads the sheet; a sheet it did not read has no offer."""
    import plan_indexer_client
    import scale_reads
    import store
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()
    record = {"source_files": [{"name": "set.pdf", "sha256": "a" * 64}]}
    monkeypatch.setattr(store, "get_project", lambda pid: record)
    got = {"label": '1/8" = 1\'-0"', "upp": 0.0556, "verified": True}
    plan_indexer_client.store_result("p1", tmp_path / "p1", {"schema": "kentucky.indexer.result.v1", "drawings": {
        "scale_reads": {"reads": {f"{'a' * 64}:26": got, f"{'a' * 64}:2": None}}}})   # 0-based pages
    assert main._plan_scale_offer("p1", "set.pdf#27") == {**got, "sheet_id": "set.pdf#27"}
    assert scale_reads.lookup("p1", "set.pdf#3") == (True, None)              # read: the sheet states none
    assert main._plan_scale_offer("p1", "set.pdf#4") is None                  # not read: no offer, nothing read here
    assert not hasattr(main, "_plan_scale_read") and not hasattr(scale_reads, "precompute")
    # a re-uploaded file (new content hash) needs the set indexed again
    record["source_files"][0]["sha256"] = "b" * 64
    assert scale_reads.lookup("p1", "set.pdf#27") == (False, None)


def test_the_preview_shows_the_model_rooms_not_its_assembled_faces():
    rows = [{"verts_norm": [[0, 0], [1, 0], [1, 1]], "source": "room"},
            {"verts_norm": [[0, 0], [9, 0], [9, 9]], "source": "face"},
            {"verts_norm": [[2, 2], [3, 2], [3, 3]]}]
    assert main._preview_rings(rows, "p1", "a.pdf#1") == [[[0, 0], [1, 0], [1, 1]], [[2, 2], [3, 2], [3, 3]]]


# ── a server run outlives its turn: its own run token (live 2026-10-27, Office Building A161A: the turn token was revoked at turn
# end while the floor run still wrote, so 31 rooms were found and 0 proposed) ──

def test_a_run_token_outlives_its_turn_and_stop_on_that_turn_still_ends_it(monkeypatch):
    import config
    monkeypatch.setitem(config.ROSTER, "Pat", "estimator")
    turn = agent_tokens.mint_turn("Pat", sheets=["a.pdf#1"])
    agent_tokens.lock_turn_sheets(turn, ["a.pdf#1"])
    run = agent_tokens.mint_run(turn)
    try:
        assert run != turn and agent_tokens.lookup(run) == "Pat"
        assert agent_tokens.turn_sheets(run) == ["a.pdf#1"] and agent_tokens.turn_lock(run) == ["a.pdf#1"]
        agent_tokens.add_turn_sheets(run, ["a.pdf#2"])          # a sheet the run opens is opened for its turn too
        assert agent_tokens.turn_sheets(turn) == ["a.pdf#1", "a.pdf#2"]
        agent_tokens.revoke_turn(turn)                            # the turn ends
        assert agent_tokens.lookup(turn) is None and agent_tokens.lookup(run) == "Pat"
    finally:
        agent_tokens.revoke_turn(run)
    assert agent_tokens.lookup(run) is None
    stop = threading.Event()
    turn = agent_tokens.mint_turn("Pat")
    agent_tokens.watch_stop(turn, stop.is_set)
    run = agent_tokens.mint_run(turn)
    stop.set()                                                    # Stop: the run's later writes are refused, as before
    assert agent_tokens.turn_stopped(run) and agent_tokens.lookup(run) is None
    agent_tokens.revoke_turn(turn)
    assert agent_tokens.mint_run("not-a-turn-token") == "not-a-turn-token"


def test_the_floor_run_writes_with_its_own_token_after_the_turn_ended(monkeypatch):
    import config
    from starlette.requests import Request
    monkeypatch.setitem(config.ROSTER, "Pat", "estimator")
    monkeypatch.setattr(main, "_floor_result_on_canvas", lambda pid, out: True)
    main._FLOOR_RUNS.clear()
    turn = agent_tokens.mint_turn("Pat", sheets=["a.pdf#1"])
    seen = {}
    gate = {}

    async def watched(project_id, body, request):
        await gate["release"].wait()
        tok = request.headers.get(AGENT_TOKEN_HEADER)
        seen.update(token=tok, acts_for=agent_tokens.lookup(tok), sheets=agent_tokens.turn_sheets(tok))
        return {"status": "done", "proposed_count": 1}
    monkeypatch.setattr(main, "_floor_takeoff_watched", watched)

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def go():
        gate["release"] = asyncio.Event()
        req = Request({"type": "http", "method": "POST", "path": "/", "query_string": b"",
                       "headers": [(AGENT_TOKEN_HEADER.lower().encode(), turn.encode())]}, receive)
        call = asyncio.create_task(main.agent_floor_takeoff("p1", main.FloorTakeoffBody(sheet_id="a.pdf#1"), req))
        await asyncio.sleep(0.05)
        live = main.floor_run_live("p1", "a.pdf#1")
        agent_tokens.revoke_turn(turn)          # the chat's turn ended while the run still works
        gate["release"].set()
        out = await call
        await asyncio.sleep(0)
        return out, live
    try:
        out, live = asyncio.run(go())
    finally:
        main._FLOOR_RUNS.clear()
    assert live and out["proposed_count"] == 1 and seen["token"] != turn
    assert seen["acts_for"] == "Pat" and seen["sheets"] == ["a.pdf#1"]   # the same person and pick, still valid
    assert agent_tokens.lookup(seen["token"]) is None                    # revoked once the run ended


# ── floor_takeoff never reports "done" for nothing ──

def test_a_repeat_of_a_run_that_proposed_nothing_says_so_and_keeps_its_refusals():
    out = main._floor_repeat({"status": "none_proposed", "sheet_id": "a.pdf#1", "proposed_count": 0, "proposed": [],
                              "refused": [{"room": "101", "why": "invalid agent token"}]})
    assert out["status"] == "none_proposed" and out["refused"] == [{"room": "101", "why": "invalid agent token"}]
    assert "proposed nothing" in out["next"] and "on the canvas as pencil" not in out["next"]
    done = main._floor_repeat({"status": "done", "proposed_count": 2, "proposed": [{"rooms": ["101", "102"]}]})
    assert done["status"] == "none_proposed" and "on the canvas as pencil" in done["next"]
    import floor_auto     # the automatic run counts a re-run whose rooms are all on the canvas, never refused writes
    assert floor_auto._floor_ok({"status": "done"}) and floor_auto._floor_ok({"status": "none_proposed",
                                                                              "already_on_canvas": ["101"]})
    assert not floor_auto._floor_ok({"status": "none_proposed"})
    assert not floor_auto._floor_ok({"status": "none_proposed", "already_on_canvas": ["101"], "refused": [{}]})


def test_a_condition_the_server_could_not_create_is_an_error_and_its_rooms_are_refused_not_untagged():
    from fastapi import HTTPException
    errors, failed = [], {}
    main._condition_failed(errors, "CPT-1", HTTPException(401, "invalid agent token"), failed)
    assert errors == [{"step": "add_condition", "code": "CPT-1", "why": "invalid agent token (401)"}] and failed
    assert main._floor_refused_next(0, [], []).startswith("NOTHING WAS PROPOSED")
    text = main._floor_refused_next(0, [{"room": "101"}], errors)
    assert "1 room(s) were not proposed" in text and "not untagged rooms" in text
    assert main._floor_refused_next(3, [], []) == ""


