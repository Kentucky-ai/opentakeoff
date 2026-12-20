"""Hosted floor model: tools hidden until configured, one page sent with the canvas scale, finished rooms become
candidate IDs under the start-time dependency snapshot, holes withheld, click returns one candidate."""
import json

import httpx
import pdf_fixtures as fitz
import pytest

import agent_tools
import floor_model
import main
from conftest import write_annotations_file
from agent_runtime import candidates
from test_agent_shapes import HDR, _read_doc, ws  # noqa: F401 — ws is a fixture

SHEET = "plan.pdf#16"
BASE = "/api/projects/p1/canvas/floor-model"
SQUARE = [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3], [0.1, 0.3], [0.1, 0.1]]
HOLED = [[[0.5, 0.5], [0.9, 0.5], [0.9, 0.9], [0.5, 0.9], [0.5, 0.5]], [[0.6, 0.6], [0.7, 0.6], [0.7, 0.7], [0.6, 0.7], [0.6, 0.6]]]


def fc(*polys, source="room"):
    return {"type": "FeatureCollection", "properties": {"model": "it33b-2026-10-15", "total_sf": 123.4, "frame": "visual_norm"},
            "features": [{"type": "Feature", "geometry": {"type": "Polygon", "coordinates": p},
                          "properties": {"index": i, "area_sf": 50.0, "source": source}} for i, p in enumerate(polys)]}


def _hosted(monkeypatch, token="fictional-account-token"):
    """Kentucky AI hosted models on the signed-in account: the floor model's only path."""
    import claude
    monkeypatch.setattr(floor_model, "mode", lambda: "gateway")
    monkeypatch.setattr(claude, "hosted_url", lambda: "https://floor.test")
    monkeypatch.setattr(claude, "hosted_token", lambda: token)


class _WatchedStatus(dict):
    """The service's answers. A job's own watcher stores a finished job by itself (a status poll no longer writes), so
    when a test flips a job to done here it waits for that, the way the product's next poll would find it stored."""

    def __init__(self, root):
        super().__init__()
        self.root = root

    def __setitem__(self, job_id, value):
        super().__setitem__(job_id, value)
        if isinstance(value, dict) and value.get("status") == "done":
            import time
            end = time.time() + 10
            while time.time() < end:
                rec = (_read_doc(self.root).get(floor_model.JOBS_KEY) or {}).get(job_id) or {}
                if rec.get("published") or rec.get("refused"):
                    return
                time.sleep(0.05)


@pytest.fixture
def env(ws, monkeypatch):  # noqa: F811
    client, root = ws
    monkeypatch.setattr(main, "FLOOR_MODEL_STATUS_WAIT_S", 0.0)     # answer at once; the wait has its own test
    monkeypatch.setattr(main, "FLOOR_MODEL_STATUS_POLL_S", 0.05)    # the job's own watcher looks often
    source = root / "p1" / "source"
    source.mkdir()
    doc = fitz.open()
    for _ in range(16):
        doc.new_page(width=200, height=300).draw_rect(fitz.Rect(20, 30, 80, 90))
    doc.save(source / "plan.pdf")
    doc.close()
    _hosted(monkeypatch)
    calls = {"start": [], "status": _WatchedStatus(root), "click": None}

    def start(path, page, ppf, transport=None, project_id=None):
        calls["start"].append((path.name, page, ppf))
        return {"id": "sh_1", "status": "queued", "position": 2}

    monkeypatch.setattr(floor_model, "start", start)
    monkeypatch.setattr(floor_model, "status", lambda job_id, transport=None: calls["status"][job_id])
    monkeypatch.setattr(floor_model, "click", lambda job_id, x, y, transport=None: calls["click"])
    return client, root, calls


def test_the_floor_model_tools_wait_for_the_service(monkeypatch):
    """2026-11-07: with the model unplugged, floor_model_start was offered and every call was a wasted round."""
    monkeypatch.setattr(floor_model, "mode", lambda: "off")
    jobs = {"floor_model_status", "floor_model_click"}
    names = jobs | {"floor_model_start", "floor_takeoff"}
    assert not any(agent_tools._service_ready(agent_tools.BY_NAME[n]) for n in names)
    assert not any(agent_tools.BY_NAME[n].get("suite") for n in names)              # room detection is never suite-gated
    monkeypatch.setattr(floor_model, "mode", lambda: "gateway")
    assert all(agent_tools._service_ready(agent_tools.BY_NAME[n]) for n in names)


def test_start_sends_the_page_with_canvas_scale_and_remembers_the_job(env):
    client, root, calls = env
    r = client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR)
    assert r.status_code == 200, r.text
    assert r.json()["job_id"] == "sh_1" and r.json()["queue_position"] == 2
    assert calls["start"] == [("plan.pdf", 15, pytest.approx(10.0))]        # units_per_px .05 ft/px -> 10 pt/ft
    job = _read_doc(root)[floor_model.JOBS_KEY]["sh_1"]
    assert job["sheet_id"] == SHEET and job["before"][SHEET]["upp"] == 0.05


def test_uncalibrated_sheet_is_refused(env):
    client, root, calls = env
    doc = _read_doc(root)
    doc["sheets"][0]["units_per_px"] = 0
    write_annotations_file(root / "p1" / "takeoff_canvas" / "annotations.json", doc)
    r = client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR)
    assert r.status_code == 422 and "scale" in r.text and calls["start"] == []


def _wait_stored(root, job_id, seconds=15):
    import time
    end = time.time() + seconds
    while time.time() < end:
        rec = (_read_doc(root).get(floor_model.JOBS_KEY) or {}).get(job_id) or {}
        if rec.get("published"):
            return rec
        time.sleep(0.05)
    raise AssertionError("the finished job was not stored by its watcher")


def test_a_status_poll_never_writes_and_a_finished_job_is_stored_without_one(env, monkeypatch):
    import floor_notches
    monkeypatch.setattr(floor_notches, "fill_sheet_rows", lambda *a, **k: [])
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    calls["status"]["sh_1"] = {"status": "running"}
    rev = _read_doc(root)["rev"]
    for _ in range(20):
        assert client.get(BASE + "/sh_1", headers=HDR).json()["status"] == "running"
    assert _read_doc(root)["rev"] == rev                          # twenty polls of a running job: no write
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQUARE], HOLED), "created": 10.0, "started": 12.0,
                               "finished": 49.0, "seconds": 36.9, "charged_usd": 0.5}
    stored = _wait_stored(root, "sh_1")                           # lands with no poll at all
    assert stored["charged_usd"] == 0.5 and len(stored["published"]["rooms"]) == 2
    rev = _read_doc(root)["rev"]
    ids = [r["candidate_id"] for r in stored["published"]["rooms"]]
    for _ in range(20):
        out = client.get(BASE + "/sh_1", headers=HDR).json()
        assert out["status"] == "done" and [r["candidate_id"] for r in out["rooms"]] == ids   # the same rooms every time
    assert _read_doc(root)["rev"] == rev                          # twenty polls of a finished job: no write, no 409


def test_done_job_becomes_candidates_with_holes_and_is_proposable(env, monkeypatch):
    import floor_notches
    monkeypatch.setattr(floor_notches, "fill_sheet_rows", lambda *a, **k: [])    # this one pins the withheld-hole contract
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    calls["status"]["sh_1"] = {"status": "running"}
    assert client.get(BASE + "/sh_1", headers=HDR).json()["status"] == "running"
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQUARE], HOLED), "created": 10.0, "started": 12.0,
                               "finished": 49.0, "seconds": 36.9}
    _wait_stored(root, "sh_1")      # nobody polls: the job's watcher stores the finished rooms by itself
    out = client.get(BASE + "/sh_1", headers=HDR).json()
    assert out["status"] == "done" and out["rooms_found"] == 2 and out["withheld"] == 0 and out["candidate_count"] == 2
    assert out["timing"] == {"model_s": 36.9, "queue_s": 2.0, "wall_s": 39.0}   # the service's own clock for this sheet
    assert "verts_norm" not in json.dumps(out) and "holes_norm" not in json.dumps(out)
    # 200 x 300 pt page at .05 ft/px (.1 ft/pt): the square is 6 x 6 ft; the holed room 8 x 12 ft minus a 2 x 3 ft cutout
    assert sorted(r["area_sf"] for r in out["rooms"]) == [36, 90]
    ids = [r["candidate_id"] for r in sorted(out["rooms"], key=lambda r: r["area_sf"])]   # [square, holed room]
    recs = _read_doc(root)[candidates.KEY]
    assert recs[ids[0]]["kind"] == "floor_model" and recs[ids[0]]["geometry"] == SQUARE[:-1] and recs[ids[0]]["evidence"]["engine"] == "it33b"
    assert recs[ids[1]]["holes"] == [HOLED[1][:-1]]
    p = client.post("/api/projects/p1/canvas/agent-candidates/propose", json={"candidate_ids": ids, "condition_id": "c1"}, headers=HDR)
    assert p.status_code == 200, p.text
    shapes = {s["origin"]["candidate_id"]: s for s in _read_doc(root)["shapes"]}
    assert all(s["origin"]["reviewed"] is False for s in shapes.values())
    assert shapes[ids[0]]["verts_norm"] == SQUARE[:-1] and "verts_norm_holes" not in shapes[ids[0]]
    assert shapes[ids[1]]["verts_norm_holes"] == [HOLED[1][:-1]] and shapes[ids[1]]["computed"]["area_sf"] == 90
    img = client.get("/api/projects/p1/canvas/agent-candidates/" + ids[1] + "/image", headers=HDR)
    assert img.status_code == 200 and img.content.startswith(b"\x89PNG")


def test_invalid_hole_is_withheld_not_proposed(env):
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    outside = [HOLED[0], [[0.95, 0.95], [0.97, 0.95], [0.97, 0.97], [0.95, 0.95]]]
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc(outside)}
    out = client.get(BASE + "/sh_1", headers=HDR).json()
    assert out["candidate_count"] == 0 and "not valid" in out["rooms"][0]["withheld_reason"]


def test_scale_change_while_running_is_refused(env):
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    doc = _read_doc(root)
    doc["sheets"][0]["units_per_px"] = 0.1
    write_annotations_file(root / "p1" / "takeoff_canvas" / "annotations.json", doc)
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQUARE])}
    r = client.get(BASE + "/sh_1", headers=HDR)
    assert r.status_code == 409 and "floor_model_start again" in r.text


def test_unknown_job_and_failed_job(env):
    client, root, calls = env
    assert client.get(BASE + "/sh_nope", headers=HDR).status_code == 404
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    calls["status"]["sh_1"] = {"status": "failed", "error": "memory cap 40 GB"}
    out = client.get(BASE + "/sh_1", headers=HDR).json()
    assert out["error"] == "memory cap 40 GB" and out["engine"] == "none" and "memory cap 40 GB" in out["fallback_reason"]
    assert out["candidate_ids"] == [] and "wall lines" in out["message"]


def test_click_returns_one_candidate_and_flags_a_face(env):
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    calls["click"] = {"source": "face", "feature": fc([SQUARE], source="face")["features"][0]}
    out = client.post(BASE + "/sh_1/click", json={"x": 0.2, "y": 0.2}, headers=HDR).json()
    assert out["found"] is True and out["source"] == "face" and out["candidate_count"] == 1
    assert any("check it is floor" in w for r in out["rooms"] for w in r.get("warnings", []))
    calls["click"] = {"source": None, "feature": None}
    assert client.post(BASE + "/sh_1/click", json={"x": 0.9, "y": 0.9}, headers=HDR).json()["found"] is False


def test_a_click_on_the_sheet_frame_face_is_not_a_room(env):
    """College A-101 (2026-10-27): a click at demolition note tags came back as the frame face, 84% of the sheet, and was
    proposed as a 54,755 SF room. The model's own rows already drop it; a click drops it too."""
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    frame = [[0.04, 0.02], [0.91, 0.02], [0.91, 0.97], [0.04, 0.97]]
    calls["click"] = {"source": "face", "feature": fc([frame], source="face")["features"][0]}
    out = client.post(BASE + "/sh_1/click", json={"x": 0.5, "y": 0.5}, headers=HDR).json()
    assert out["found"] is False and out["candidate_count"] == 0 and "frame" in out["message"]


def test_client_sends_one_page_key_header_and_maps_errors(tmp_path, monkeypatch):
    _hosted(monkeypatch, "fictional-token-abc")
    doc = fitz.open()
    for _ in range(3):
        doc.new_page(width=200, height=300)
    doc.save(tmp_path / "set.pdf")
    doc.close()
    seen = {}

    def handler(request: httpx.Request):
        seen["auth"] = request.headers["authorization"]
        path = request.url.path.removeprefix("/floor-rooms")
        if path == "/jobs":
            body = request.read()
            seen["body"] = body
            seen["ppf"] = request.url.params.get("ppf")
            return httpx.Response(202, json={"id": "sh_9", "status": "queued", "position": 0})
        if path == "/jobs/sh_9":
            seen["frame"] = request.url.params.get("frame")
            return httpx.Response(429, json={"error": {"code": "rate_limited", "message": "limit 50 sheets per hour reached", "retry_after_s": 120}})
        return httpx.Response(404)

    t = httpx.MockTransport(handler)
    assert floor_model.start(tmp_path / "set.pdf", 2, 9.0, transport=t)["id"] == "sh_9"
    assert seen["auth"] == "Bearer fictional-token-abc" and seen["ppf"] == "9.000000"
    assert fitz.open(stream=seen["body"], filetype="pdf").page_count == 1
    with pytest.raises(floor_model.FloorModelError, match="try again in 120"):
        floor_model.status("sh_9", transport=t)
    assert seen["frame"] == "visual_norm"


def test_holes_cannot_be_typed_into_a_direct_proposal(env):
    client, root, calls = env
    shape = {"sheet_id": SHEET, "condition_id": "c1", "verts_norm": HOLED[0][:-1], "verts_norm_holes": [HOLED[1][:-1]]}
    r = client.post("/api/projects/p1/canvas/agent-shapes", json={"shapes": [shape]}, headers=HDR)
    assert r.status_code == 422 and "candidate analysis" in r.text
    assert _read_doc(root)["shapes"] == []


def test_page_extraction_is_byte_identical(tmp_path):
    """the service dedupes on the PDF's sha256: the same page must give the same bytes every time"""
    doc = fitz.open()
    for _ in range(3):
        doc.new_page(width=200, height=300).draw_rect(fitz.Rect(20, 30, 80, 90))
    doc.save(tmp_path / "set.pdf")
    doc.close()
    assert floor_model.page_pdf(tmp_path / "set.pdf", 1) == floor_model.page_pdf(tmp_path / "set.pdf", 1)


def test_a_page_whose_streams_pypdf_cannot_decode_still_goes_to_the_model(tmp_path, monkeypatch):
    """live 2026-10-19, Restaurant A110: deduping decoded a JBIG2 image ("jbig2dec binary is not available"): a 500 on every
    floor takeoff of the sheet. The page goes without the dedupe, still byte-identical per call."""
    import pypdf
    doc = fitz.open()
    doc.new_page(width=200, height=300).draw_rect(fitz.Rect(20, 30, 80, 90))
    doc.save(tmp_path / "set.pdf")
    doc.close()

    def boom(self, **kw):
        raise pypdf.errors.DependencyError("jbig2dec binary is not available.")
    monkeypatch.setattr(pypdf.PdfWriter, "compress_identical_objects", boom)
    a = floor_model.page_pdf(tmp_path / "set.pdf", 0)
    assert a.startswith(b"%PDF") and a == floor_model.page_pdf(tmp_path / "set.pdf", 0)


def test_running_status_reports_elapsed_minutes(env):
    import time
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    calls["status"]["sh_1"] = {"status": "running", "created": time.time() - 300}
    out = client.get(BASE + "/sh_1", headers=HDR).json()
    assert 4.9 <= out["running_min"] <= 5.2 and "5.0 min so far" in out["message"]


def test_one_invalid_room_is_withheld_not_the_whole_sheet(env):
    """a self-intersecting ring used to 422 the whole analysis (seen on a real sheet with detect_rooms)"""
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    bowtie = [[[0.5, 0.5], [0.9, 0.9], [0.9, 0.5], [0.5, 0.9], [0.5, 0.5]]]
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQUARE], bowtie)}
    out = client.get(BASE + "/sh_1", headers=HDR).json()
    assert out["candidate_count"] == 1 and out["withheld"] == 1
    assert "not simple" in [r for r in out["rooms"] if r.get("withheld_reason")][0]["withheld_reason"]


# ── combine_candidates: the chat's way to fix a room (join / cut) without typing coordinates ──
LEFT = [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3], [0.1, 0.1]]           # 4 x 6 ft at .1 ft/pt on a 200x300 pt page
RIGHT = [[0.31, 0.1], [0.5, 0.1], [0.5, 0.3], [0.31, 0.3], [0.31, 0.1]]       # 0.2 ft wall gap to LEFT
INNER = [[0.15, 0.15], [0.25, 0.15], [0.25, 0.25], [0.15, 0.25], [0.15, 0.15]]
# A room with a room inside it: both above floor_edges.SLIVER_SF (20 SF), which drops a covered piece below it as the
# model's hatch fragment. 8 x 12 ft holding 4 x 6 ft.
OUTER_BIG = [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.1, 0.5], [0.1, 0.1]]
INNER_BIG = [[0.2, 0.2], [0.4, 0.2], [0.4, 0.4], [0.2, 0.4], [0.2, 0.2]]


def _cands(env, *polys):
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc(*[[p] for p in polys])}
    out = client.get(BASE + "/sh_1", headers=HDR).json()
    return [r["candidate_id"] for r in out["rooms"]]


def combine(client, **body):
    return client.post("/api/projects/p1/canvas/agent-candidates/combine", json=body, headers=HDR)


def test_union_across_a_wall_joins_rooms_and_is_proposable(env):
    client, root, calls = env
    a, b = _cands(env, LEFT, RIGHT)
    two = combine(client, op="union", candidate_ids=[a, b]).json()
    assert two["pieces"] == 2 and "gap_ft" in two["note"]
    one = combine(client, op="union", candidate_ids=[a, b], gap_ft=0.5).json()
    assert one["pieces"] == 1 and one["candidate_count"] == 1 and "verts_norm" not in json.dumps(one)
    # 4 x 6 + 3.8 x 6 + the 0.2 x 6 wall strip closed = 48 SF
    assert abs(one["rooms"][0]["area_sf"] - 48) < 0.5
    cid = one["rooms"][0]["candidate_id"]
    assert _read_doc(root)[candidates.KEY][cid]["kind"] == "combine_candidates"
    p = client.post("/api/projects/p1/canvas/agent-candidates/propose", json={"candidate_ids": [cid], "condition_id": "c1"}, headers=HDR)
    assert p.status_code == 200, p.text


def _no_straightening(monkeypatch):
    """INNER is 6 SF: below floor_edges.SLIVER_SF, so edge straightening drops it as a hatch fragment the room covers
    (fac61ac). The combine/cut tests are about the candidate geometry, so they run without straightening."""
    import floor_edges
    monkeypatch.setattr(floor_edges, "straighten_sheet_rows", lambda *a, **k: [])


def test_a_small_piece_inside_a_room_is_dropped_by_straightening_as_a_fragment(env):
    """The behaviour the two cut tests step around, pinned: the 6 SF inner piece does not come back as a candidate."""
    assert len(_cands(env, LEFT, INNER)) == 1


def test_difference_cuts_a_piece_out(env, monkeypatch):
    _no_straightening(monkeypatch)
    client, root, calls = env
    a, b = _cands(env, OUTER_BIG, INNER_BIG)
    out = combine(client, op="difference", candidate_ids=[a, b]).json()
    assert out["pieces"] == 1 and abs(out["rooms"][0]["area_sf"] - (96 - 24)) < 0.5    # the inner piece becomes a hole
    rec = _read_doc(root)[candidates.KEY][out["rooms"][0]["candidate_id"]]
    assert len(rec["holes"]) == 1


def test_combine_refuses_bad_input(env):
    client, root, calls = env
    a, b = _cands(env, LEFT, RIGHT)
    assert combine(client, op="xor", candidate_ids=[a, b]).status_code == 422
    assert combine(client, op="union", candidate_ids=[a]).status_code == 422
    assert combine(client, op="union", candidate_ids=[a, "cand_forged"]).status_code in (404, 422)
    assert combine(client, op="union", candidate_ids=[a, b], gap_ft=5).status_code == 422


def _vector(monkeypatch):
    seen = []

    async def detect(project_id, body, request):
        seen.append(body.sheet_id)
        return {"sheet": body.sheet_id, "calibrated": True, "rooms": [{"room": "101", "verts_norm": SQUARE[:-1]}]}
    monkeypatch.setattr(main, "agent_detect_rooms", detect)
    return seen


@pytest.mark.parametrize("why", ["unset", "credits", "network"])
def test_start_answers_at_once_with_a_reason_and_never_runs_the_detector(env, monkeypatch, why):
    """2026-11-07 bench: the flood detector fallback spent its 20 s budget on every call and returned keynote tags."""
    client, root, calls = env
    seen = _vector(monkeypatch)
    if why == "unset":
        monkeypatch.setattr(floor_model, "mode", lambda: "off")
    elif why == "credits":
        import kentucky_ai

        def refuse(*a, **k):   # what floor_model._raise turns a 402 into: the paid-feature lock, not a FloorModelError
            raise kentucky_ai.PaidFeatureLocked("hosted_models", "You've used this month's AI credits.", signed_in=True,
                                                code="credits_exhausted")
        monkeypatch.setattr(floor_model, "start", refuse)
    else:
        def down(*a, **k):
            raise httpx.ConnectError("down")
        monkeypatch.setattr(floor_model, "start", down)
    out = client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).json()
    assert seen == [] and out["engine"] == "none" and out["candidate_ids"] == [] and out["status"] == "fallback"
    assert {"unset": "not set up", "credits": "AI credits", "network": "did not answer"}[why] in out["fallback_reason"]
    assert not (_read_doc(root).get(candidates.KEY) or {})
    assert "propose_floor_from_walls" in out["message"] and "trace_open_area" in out["message"]


def test_gateway_mode_holds_no_floor_key_and_meters_the_sheet(tmp_path, monkeypatch):
    import ai_log
    monkeypatch.setattr(floor_model, "mode", lambda: "gateway")
    monkeypatch.setattr(__import__("claude"), "hosted_url", lambda: str("https://ai.example.test").rstrip("/")); monkeypatch.setattr(__import__("claude"), "hosted_enabled", lambda: True)
    monkeypatch.setattr(__import__("claude"), "hosted_token", lambda: "ctl-token")
    monkeypatch.setattr(ai_log, "LOG_PATH", tmp_path / "ai_calls.jsonl")
    doc = fitz.open()
    doc.new_page(width=200, height=300)
    doc.save(tmp_path / "one.pdf")
    doc.close()
    seen = []

    def handler(request: httpx.Request):
        seen.append(request)
        if request.url.path == "/floor-rooms/jobs":
            return httpx.Response(202, json={"id": "sh_2", "status": "queued", "deduplicated": False, "position": 0,
                                             "charge": "measured when the job ends", "reserved_credits": 6.0})
        if request.url.path.rstrip("/") == "/floor-rooms":
            return httpx.Response(200, json={"configured": True, "ok": True, "model": "it33b-2026-10-15", "typical_sheet_credits": 1.73})
        return httpx.Response(404)

    t = httpx.MockTransport(handler)
    assert floor_model.mode() == "gateway" and floor_model.configured()
    out = floor_model.start(tmp_path / "one.pdf", 0, 6.75, transport=t, project_id="p1")
    assert out["reserved_credits"] == 6.0
    r = seen[0]
    assert str(r.url).startswith("https://ai.example.test/floor-rooms/jobs") and r.url.params["ppf"] == "6.750000"
    assert r.headers["authorization"] == "Bearer ctl-token" and r.headers["content-type"] == "application/pdf"
    assert r.read().startswith(b"%PDF") and "k33" not in json.dumps(dict(r.headers))
    assert ai_log.read_recent(days=1) == []                     # nothing is charged until the job ends
    ann = {floor_model.JOBS_KEY: {"sh_2": {"created": 0}}}
    st = {"status": "done", "charged_usd": 0.2388, "charged_credits": 1.9104, "created": 100.0, "started": 104.5,
          "finished": 141.5, "seconds": 36.8}
    assert floor_model.timing(st) == {"model_s": 36.8, "queue_s": 4.5, "wall_s": 41.5}
    assert floor_model.charged(ann, "sh_2", st, "p1") is True
    assert floor_model.charged(ann, "sh_2", st, "p1") is False  # status polled again: logged once
    [rec] = ai_log.read_recent(days=1)
    assert rec["kind"] == "floor_model" and rec["usd"] == 0.2388 and ai_log.record_cost(rec) == 0.2388
    assert rec["latency_ms"] == 36800                           # the model's own run time, not 0
    assert floor_model.health(transport=t)["status"] == "on"


def test_health_reports_off_with_the_fallback(monkeypatch):
    monkeypatch.setattr(floor_model, "mode", lambda: "off")
    h = floor_model.health()
    assert h["mode"] == "off" and h["status"] == "off" and "traced from the wall lines" in h["reason"]


def test_progress_events_until_done(env, monkeypatch):
    """The progress stream's own answers: it failed under -n 4 as ['progress', 'done'] because the three answers were one
    shared iterator that other pollers drew from too, the job's own watcher (_floor_job_watch, started with the job) and
    a wait loop an earlier test left polling job sh_1 (with asyncio.sleep patched to a no-op for the whole process, such
    a loop spun through them). Here the job id is this test's own, its watcher is not started (the stream is what is
    tested; the watcher has its own tests), asyncio.sleep is left alone (the interval is pinned below and run at 0), and
    a thread polling sh_1 the whole time shows a leftover poller takes nothing."""
    import main
    client, root, calls = env
    job = "sh_events_only"
    monkeypatch.setattr(main, "_floor_job_watch", lambda project_id, job_id, owner: None)
    monkeypatch.setattr(floor_model, "start", lambda path, page, ppf, transport=None, project_id=None:
                        {"id": job, "status": "queued", "position": 1})
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    answers = {job: iter([{"status": "queued", "position": 1, "created": 0}, {"status": "running", "created": 0},
                          {"status": "done", "seconds": 281.3, "rooms": fc([SQUARE], HOLED)}])}
    other = floor_model.status
    monkeypatch.setattr(floor_model, "status", lambda job_id, transport=None:
                        next(answers[job_id]) if job_id in answers else other(job_id, transport))
    assert 0 < main.FLOOR_MODEL_PROGRESS_S <= 10            # an event at least every 10 s while a job runs
    monkeypatch.setattr(main, "FLOOR_MODEL_PROGRESS_S", 0.0)
    import threading
    stop = threading.Event()

    def leftover():                                     # what an earlier test's wait loop did on the same worker
        while not stop.is_set():
            try:
                floor_model.status("sh_1")
            except Exception:  # noqa: BLE001
                pass
    poller = threading.Thread(target=leftover, daemon=True)
    poller.start()
    try:
        r = client.get(BASE + f"/{job}/events", headers=HDR)
    finally:
        stop.set()
        poller.join(5)
    events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    assert [e["kind"] for e in events] == ["progress", "progress", "done"]
    assert events[0]["queue_position"] == 1 and events[2]["rooms_found"] == 2
    assert client.get(BASE + "/sh_nope/events", headers=HDR).status_code == 404


def test_a_self_touching_outline_is_repaired_when_the_area_holds(env):
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    # two squares meeting at one corner, traced as one ring: invalid, but its area is unambiguous
    # the shape the model returned on A-102: the outline runs into the room and touches itself, enclosing a hole
    pinch = [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.3, 0.5], [0.4, 0.3], [0.2, 0.3], [0.3, 0.5], [0.1, 0.5], [0.1, 0.1]]
    bowtie = [[0.6, 0.6], [0.8, 0.8], [0.8, 0.6], [0.6, 0.8], [0.6, 0.6]]          # crossing: repair changes the area
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([pinch], [bowtie])}
    out = client.get(BASE + "/sh_1", headers=HDR).json()
    assert out["candidate_count"] == 1 and out["withheld"] == 1
    kept = next(r for r in out["rooms"] if r.get("candidate_id"))
    assert any("outline repaired" in w for w in kept.get("warnings", [])) or "outline repaired" in json.dumps(kept)


def test_a_repair_that_make_valid_nests_still_keeps_the_room(env):
    """Live 2026-10-17, Set G A130: make_valid returned GeometryCollection(MultiPolygon, LineString) for the
    11,941 SF open gym; only top-level Polygons were looked at, so the room (79% of the floor) was withheld."""
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    # a room touching a tiny loop at one corner, plus an out-and-back spike: valid area, nested make_valid output
    nested = [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.31, 0.3], [0.31, 0.31], [0.3, 0.3], [0.3, 0.5], [0.3, 0.55],
              [0.3, 0.5], [0.1, 0.5], [0.1, 0.1]]
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([nested])}
    out = client.get(BASE + "/sh_1", headers=HDR).json()
    assert out["candidate_count"] == 1 and not out.get("withheld")
    assert "outline repaired" in json.dumps(out["rooms"][0])


def test_a_room_whose_island_hole_crosses_itself_is_repaired_not_withheld(env):
    """Live 2026-10-19, Restaurant A120 on a fresh trial upload: the kitchen (1,063 SF) and dining room (716 SF) each came
    with a casework-island hole whose ring crossed itself; both were withheld, 90 % of the floor."""
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    room = [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.1, 0.5], [0.1, 0.1]]
    island = [[0.2, 0.2], [0.3, 0.3], [0.3, 0.2], [0.2, 0.3], [0.2, 0.2]]          # a bow-tie: crosses itself
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([room, island])}
    out = client.get(BASE + "/sh_1", headers=HDR).json()
    assert out["candidate_count"] == 1 and not out.get("withheld")
    assert "outline repaired" in json.dumps(out["rooms"][0])


def test_progress_route_follows_a_job_without_publishing_or_falling_back(env):
    # The chat's progress card polls this; it must never register candidates or run the vector fallback.
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    progress = "/api/projects/p1/floor-model/jobs/"
    calls["status"]["sh_1"] = {"status": "running", "position": 0}
    out = client.get(progress + "sh_1", headers=HDR).json()
    assert out["status"] == "running" and out["sheet_id"] == SHEET and out["elapsed_s"] >= 0
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQUARE], HOLED)}
    out = client.get(progress + "sh_1", headers=HDR).json()
    assert out == {**out, "status": "done", "rooms_found": 2} and "verts_norm" not in json.dumps(out)
    calls["status"]["sh_1"] = {"status": "failed", "error": "memory cap 40 GB"}
    out = client.get(progress + "sh_1", headers=HDR).json()
    assert out["status"] == "failed" and out["error"] == "memory cap 40 GB" and "engine" not in out
    assert client.get(progress + "sh_nope", headers=HDR).status_code == 404
    # a traversal id is never followed: the route's own 404, or the agent allow-list's 403 (it is more than one path segment)
    assert client.get(progress + "..%2Fx", headers=HDR).status_code in (403, 404)


def test_started_job_gives_the_chat_a_progress_link():
    res = {"json": {"job_id": "sh_1", "sheet_id": SHEET, "status": "queued"}}
    assert agent_tools.ui_link("floor_model_start", {"sheet_id": SHEET}, res, "p1") == \
        {"kind": "floor_job", "project_id": "p1", "job_id": "sh_1", "sheet_id": SHEET}
    done = {"json": {"job_id": "sh_1", "status": "done", "rooms_found": 3}}
    assert agent_tools.ui_link("floor_model_status", {"job_id": "sh_1"}, done, "p1") is None


def test_status_rooms_carry_boxes_and_the_chat_view_lists_withheld_rooms_first(env):
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    bowtie = [[[0.5, 0.5], [0.9, 0.9], [0.9, 0.5], [0.5, 0.9], [0.5, 0.5]]]
    grid = [[[[x, y], [x + 0.02, y], [x + 0.02, y + 0.02], [x, y + 0.02], [x, y]]]
            for x in (0.03 * i for i in range(15)) for y in (0.03 * j for j in range(10))]     # 150 rooms: the real 138-room sheet overflowed
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc(*grid, bowtie)}
    out = client.get(BASE + "/sh_1", headers=HDR).json()
    assert out["rooms"][0]["box"] == [0.0, 0.0, 0.02, 0.02]
    view = agent_tools._view_floor_model_status(out, {})
    assert view["withheld_rooms"] == [{"index": 150, "model_sf": 50.0, "reason": "candidate polygon is not simple and nonzero",
                                       "box": [0.5, 0.5, 0.9, 0.9]}]
    assert len(view["candidates"]["rows"]) == 150 and view["candidates"]["rows"][0].split("|")[8:] == ["0.0", "0.0", "0.02", "0.02"]
    text = agent_tools.result_text(view, agent_tools.BY_NAME["floor_model_status"]["result_limit"])
    assert "not simple" in text and all(r.split("|")[0] in text for r in view["candidates"]["rows"]), "every id and the withheld room reach the chat"


def test_a_finished_job_is_published_once_and_repeat_polls_return_the_same_ids(env, monkeypatch):
    """Every status poll after "done" used to register a NEW analysis (new candidate IDs for the same rooms) and rewrite
    the annotations; the chat then held several live ID sets for one sheet. The first publish is reused while current."""
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQUARE], HOLED)}
    first = client.get(BASE + "/sh_1", headers=HDR).json()
    count = len(_read_doc(root)[candidates.KEY])
    calls["status"]["sh_1"] = None          # a second remote read would fail loudly
    again = client.get(BASE + "/sh_1", headers=HDR).json()
    assert again["analysis_id"] == first["analysis_id"] and again["repeat"] is True
    assert sorted(r["candidate_id"] for r in again["rooms"]) == sorted(r["candidate_id"] for r in first["rooms"])
    assert len(_read_doc(root)[candidates.KEY]) == count
    # a scale change makes the published IDs stale. A poll only reads: it says so and writes nothing; the way forward
    # is to start the page again (the service answers a page it already ran at once)
    doc = _read_doc(root)
    doc["sheets"][0]["units_per_px"] = 0.1
    write_annotations_file(root / "p1" / "takeoff_canvas" / "annotations.json", doc)
    rev = _read_doc(root)["rev"]
    expired = client.get(BASE + "/sh_1", headers=HDR).json()
    assert expired["status"] == "expired" and "Start the floor model again" in expired["message"]
    assert _read_doc(root)["rev"] == rev


def test_status_fills_a_hole_on_no_wall_and_says_so(env, monkeypatch):
    """Live 2026-10-18 (Office AE-102): hatch-gap notches/holes on no wall are filled before the rooms become candidates."""
    import floor_notches
    client, root, calls = env
    monkeypatch.setattr(floor_notches, "wall_index", lambda *a, **k: (floor_notches.WallIndex([], [], 20.0, 30.0), 20.0, 30.0))
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQUARE], HOLED)}
    out = client.get(BASE + "/sh_1", headers=HDR).json()
    assert sorted(r["area_sf"] for r in out["rooms"]) == [36, 96] and out["notches_filled"] == {"rooms": 1, "sf": 6.0}


def test_a_job_published_by_older_code_is_published_afresh(env, monkeypatch):
    """Live 2026-10-17, Set G A130: after the open-area repair shipped, the re-run returned the job's old answer
    (the 11,941 SF gym still withheld) because the published answer was reused. A new PUBLISH_VERSION publishes again."""
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQUARE], HOLED)}
    first = client.get(BASE + "/sh_1", headers=HDR).json()
    assert client.get(BASE + "/sh_1", headers=HDR).json()["repeat"] is True
    monkeypatch.setattr(floor_model, "PUBLISH_VERSION", floor_model.PUBLISH_VERSION + 1)
    rev = _read_doc(root)["rev"]
    assert client.get(BASE + "/sh_1", headers=HDR).json()["status"] == "expired"      # a poll reads; it does not republish
    assert _read_doc(root)["rev"] == rev
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()   # the page runs again at once
    _wait_stored(root, "sh_1")
    again = client.get(BASE + "/sh_1", headers=HDR).json()
    assert "repeat" not in again or again["analysis_id"] != first["analysis_id"]
    assert again["analysis_id"] != first["analysis_id"] and again["status"] == "done"
    assert client.get(BASE + "/sh_1", headers=HDR).json()["analysis_id"] == again["analysis_id"], "then reused again"


def test_a_one_tag_room_carries_its_tag_as_the_candidate_label(env, monkeypatch):
    import plan_index
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {"tables": [], "rooms": [
        {"tag": "104", "name": "CORRIDOR", "sheet": SHEET, "bbox": [0.2, 0.15, 0.3, 0.25]}]})
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQUARE], HOLED)}
    out = client.get(BASE + "/sh_1", headers=HDR).json()
    by_label = {r.get("room"): r for r in out["rooms"]}
    assert "104" in by_label and by_label["104"]["check"]["verdict"] == "room"
    rec = _read_doc(root)[candidates.KEY][by_label["104"]["candidate_id"]]
    assert rec["label"] == "104"
    row = next(r for r in agent_tools._view_floor_model_status(out, {})["candidates"]["rows"] if r.startswith(rec["candidate_id"]))
    assert row.split("|")[2] == "104 CORRIDOR"          # the view adds the plan's room name


def test_an_unconfirmed_scale_is_refused_before_the_paid_run(env):
    """An agent-set (unconfirmed) scale withholds every room at publish; refuse before spending credits."""
    client, root, calls = env
    doc = _read_doc(root)
    doc["sheets"][0]["scale_origin"] = {"confirmed": False, "source": "agent"}
    write_annotations_file(root / "p1" / "takeoff_canvas" / "annotations.json", doc)
    r = client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "calibration_unconfirmed"
    assert "no credits" in r.json()["detail"]["message"] and calls["start"] == []


def test_status_waits_server_side_for_a_short_job(env, monkeypatch):
    """The doctrine used to ask for polling every ~20 s for ~3 min inside a 75 s turn with no wait primitive; one
    status call now waits (bounded by what the turn can spare) and sees a short job finish."""
    import main
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    import threading
    finished = threading.Event()
    monkeypatch.setattr(floor_model, "status", lambda job_id, transport=None: {"status": "done", "rooms": fc([SQUARE])}
                        if finished.is_set() else {"status": "running", "created": 0})
    monkeypatch.setattr(main, "FLOOR_MODEL_STATUS_POLL_S", 0.01)
    monkeypatch.setattr(main, "FLOOR_MODEL_STATUS_WAIT_S", 5.0)
    threading.Timer(0.3, finished.set).start()
    out = client.get(BASE + "/sh_1", params={"wait_s": 5}, headers=HDR).json()
    assert out["status"] == "done" and out["candidate_count"] == 1
    # without a wait it answers at once, and a still-running job tells the model what to do instead of polling
    monkeypatch.setattr(floor_model, "status", lambda job_id, transport=None: {"status": "running", "created": 0})
    doc = _read_doc(root)
    doc.pop(floor_model.JOBS_KEY)        # a sheet with no earlier job (a finished one is reused, not started again)
    write_annotations_file(root / "p1" / "takeoff_canvas" / "annotations.json", doc)
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR)
    running = client.get(BASE + "/sh_1", params={"wait_s": 0}, headers=HDR).json()
    assert running["status"] == "running" and "Never restart it" in running["message"] and "back to back" not in running["message"]


def test_the_wait_never_eats_the_time_the_turn_needs_to_answer():
    from agent_runtime.budget import ExecutionBudget, budget_scope
    clock = [0.0]
    with budget_scope(ExecutionBudget(75.0, 24, 64, clock=lambda: clock[0])):
        assert agent_tools.floor_model_wait() == 25
        clock[0] = 40.0
        assert agent_tools.floor_model_wait() == 15
        clock[0] = 60.0
        assert agent_tools.floor_model_wait() == 0
    assert agent_tools.floor_model_wait() == 0


def test_floor_takeoff_waits_only_what_the_turn_has_left_and_then_answers_running():
    # live 2026-10-19, Restaurant A120 on a fresh trial upload: with 16 s left in the turn floor_takeoff waited its 55 s default,
    # the request timed out and the chat showed the takeoff as failed while the job ran on
    from agent_runtime.budget import ExecutionBudget, budget_scope
    spec = next(t for t in agent_tools.TOOLS if t["name"] == "floor_takeoff")
    clock = [0.0]
    with budget_scope(ExecutionBudget(120.0, 24, 64, clock=lambda: clock[0])):
        assert agent_tools._build(spec, "p1", {"sheet_id": SHEET})[2]["wait_s"] == 55.0
        clock[0] = 104.0                                      # 16 s left: answer "running" at once, never time out
        assert agent_tools._build(spec, "p1", {"sheet_id": SHEET})[2]["wait_s"] == 0.0
    assert "wait_s" not in agent_tools._build(spec, "p1", {"sheet_id": SHEET})[2]   # no turn: the route's own default


def test_one_labelled_picture_shows_a_batch_of_candidates(env):
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQUARE], HOLED)}
    ids = [r["candidate_id"] for r in client.get(BASE + "/sh_1", headers=HDR).json()["rooms"]]
    r = client.get("/api/projects/p1/canvas/agent-candidates-image", params={"ids": ids, "px": 600}, headers=HDR)
    assert r.status_code == 200 and r.content.startswith(b"\x89PNG")
    assert json.loads(r.headers["x-sheet-labels"]) == {"1": ids[0], "2": ids[1]}
    x0, y0, x1, y1 = (float(v) for v in r.headers["x-sheet-crop"].split(","))
    assert x0 <= 0.1 and y0 <= 0.1 and x1 >= 0.9 and y1 >= 0.9
    assert client.get("/api/projects/p1/canvas/agent-candidates-image", params={"ids": ["cand_nope"]}, headers=HDR).status_code == 404
    single = client.get("/api/projects/p1/canvas/agent-candidates/" + ids[0] + "/image", headers=HDR)
    assert single.headers["x-sheet-crop"].count(",") == 3


def test_the_candidates_picture_reaches_the_model_with_its_legend(monkeypatch):
    import types
    resp = types.SimpleNamespace(headers={"x-sheet-id": "a.pdf", "x-sheet-crop": "0.1,0.1,0.5,0.5",
                                          "x-sheet-labels": '{"1":"cand_a"}', "content-type": "image/png"},
                                 content=b"\x89PNG", status_code=200)
    monkeypatch.setattr(agent_tools, "_loopback", lambda *a, **k: resp)
    out = agent_tools.run_tool("p1", "get_candidates_image", {"candidate_ids": ["cand_a"]}, "http://x", token="t")
    assert out["json"]["labels"] == {"1": "cand_a"} and out["json"]["crop"] == "0.1,0.1,0.5,0.5" and out["image"]["data"]


def test_a_clicked_room_gets_the_same_notch_fill_and_straightening(env, monkeypatch):
    """Live 2026-10-18 (Office Conference 200.05): floor_model_click skipped the cleanup the sheet's rooms get, so a clicked
    room came back with 289 vertices along the hatch; it now goes through floor_notches then floor_edges like the rest."""
    import floor_edges
    import floor_notches
    seen = []
    monkeypatch.setattr(floor_notches, "fill_sheet_rows", lambda src, sheet, rows, fpp: seen.append(("notch", sheet, len(rows))) or [])

    def straighten(src, sheet, rows, fpp):
        seen.append(("edges", sheet, len(rows)))
        rows[0]["verts_norm"] = [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]]
        return [{"index": 0, "vertices": [5, 4], "sf": 1.5}]

    monkeypatch.setattr(floor_edges, "straighten_sheet_rows", straighten)
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    calls["click"] = {"source": "room", "feature": fc([SQUARE])["features"][0]}
    out = client.post(BASE + "/sh_1/click", json={"x": 0.2, "y": 0.2}, headers=HDR).json()
    assert seen == [("notch", SHEET, 1), ("edges", SHEET, 1)]
    assert out["found"] is True and out["edges_straightened"] == {"rooms": 1, "sf": 1.5} and "notches_filled" not in out
    assert out["rooms"][0]["area_sf"] == 24          # the straightened ring was published (the raw square is 36 SF)


def test_a_space_the_plan_marks_as_someone_elses_reads_as_not_ours():
    # live 2026-10-19, Coffee Shop I104: the hatched "ADJACENT TENANT" band below the store came back as 287 SF of floor
    for text in ("ADJACENT TENANT", "N.I.C.", "NIC", "NOT IN CONTRACT", "BY OTHERS", "EXISTING TENANT SPACE"):
        assert main.NOT_OURS_TEXT.search(text), text
    for text in ("MECHANICAL", "TENANT LOBBY", "OTHERS SHALL", "PANIC HARDWARE", "CONTRACTOR"):
        assert not main.NOT_OURS_TEXT.search(text), text


def test_by_others_after_an_item_is_about_the_item_not_the_floor():
    # Kamai bench sheet_09 (2026-11-01): an insulation note ending "(PROVIDED BY OTHERS)" took 7 second-floor rooms out
    import hatch_match
    for text in ("BY OTHERS", "(BY OTHERS)", "FLOORING BY OTHERS", "AREA BY OTHERS", "TENANT AREA - BY OTHERS"):
        assert hatch_match.by_others_marks_space(text) and hatch_match._scope_note(text), text
    for text in ("INSULATE UNDERNEATH SECOND FLR. PER ENERGY CALCS (PROVIDED BY OTHERS)", "MILLWORK BY OTHERS",
                 "APPLIANCES FURNISHED BY OTHERS", "EQUIPMENT INSTALLED BY OTHERS"):
        assert not hatch_match.by_others_marks_space(text) and not hatch_match._scope_note(text), text
    for text in ("CROSS HATCH INDICATES AREAS NOT PART OF SCOPE.", "N.I.C.", "AREA N.I.C. - PROVIDED BY OTHERS"):
        assert hatch_match._scope_note(text), text


def test_a_scope_note_broken_over_two_lines_reads_as_not_ours():
    # QA 2026-10-29, Coffee Shop Goshen #5: "AREA NOT WITHIN" over "PROJECT SCOPE, U.N.O." (the sheet's own text-layer lines and
    # boxes) inside an out-of-scope area the floor model filled: 1,129 SF proposed as UNASSIGNED FLOOR
    lines = [{"text": "AREA NOT WITHIN", "bbox": [0.6606, 0.5757, 0.6931, 0.5812]},
             {"text": "PROJECT SCOPE, U.N.O.", "bbox": [0.6548, 0.5823, 0.6986, 0.5877]},
             {"text": "ACCESSIBLE", "bbox": [0.6606, 0.6200, 0.6931, 0.6255]}]       # further down: not the same note
    assert not any(main.NOT_OURS_TEXT.search(ln["text"]) for ln in lines)
    joined = main._stacked_lines(lines)
    assert [j["text"] for j in joined] == ["AREA NOT WITHIN PROJECT SCOPE, U.N.O."]
    assert main.NOT_OURS_TEXT.search(joined[0]["text"]) and main.STRONG_NOT_OURS.search(joined[0]["text"])
    assert joined[0]["bbox"] == [0.6548, 0.5757, 0.6986, 0.5877]


def test_a_plan_titled_by_a_room_type_is_a_supplemental_view_and_a_floor_plan_is_not():
    # QA 2026-10-29, Coffee Shop Goshen #5: "RESTROOM PLAN" beside "FINISH FLOOR PLAN", both N.T.S.: no scale to compare
    for text in ("RESTROOM PLAN", "TOILET ROOM PLAN", "ENLARGED RESTROOM PLAN", "KITCHEN PLAN", "STAIR PLAN", "DETAIL"):
        assert main.SUPPLEMENTAL_VIEW.search(text), text
    for text in ("FINISH FLOOR PLAN", "FIRST FLOOR PLAN", "UNIT S-a PLAN & ELEVATIONS", "FLOOR PLAN - RESTROOMS NOTED",
                 "PARTIAL FIRST FLOOR PLAN - ZONE 5"):
        assert not main.SUPPLEMENTAL_VIEW.search(text), text


def test_a_scope_marker_inside_a_room_takes_it_out_but_by_others_alone_does_not():
    # QA 2026-10-27, BRI ID101: hatched areas labelled NOT IN SCOPE came back as TL1 rooms (+1,095 SF); a room the check
    # calls a room still goes on these phrases when the schedule gives it no floor code, never on "BY OTHERS" alone
    for text in ("NOT IN SCOPE", "AREAS NOT PART OF SCOPE.", "NOT IN CONTRACT", "N.I.C.", "OUTSIDE OF SCOPE", "ADJACENT TENANT"):
        assert main.STRONG_NOT_OURS.search(text), text
    for text in ("MILLWORK BY OTHERS", "BY OTHERS", "SCOPE OF WORK", "TENANT LOBBY"):
        assert not main.STRONG_NOT_OURS.search(text), text


def test_an_elevator_chase_or_shaft_names_a_space_with_no_floor():
    # live 2026-10-19, Bank A-1.0: both elevator cars were proposed as floor (the owner's scope: cut them)
    for text in ("ELEV", "ELEV.", "ELEVATOR", "ELEVATOR 122", "CHASE", "PIPE CHASE", "SHAFT", "ELEV SHAFT",
                 "LOBBY (BELOW)", "(BELOW)", "(OPEN TO BELOW)", "OPEN TO BELOW",      # AU Associates #9, 2026-10-19
                 "DOCK", "DOCK 116", "LOADING DOCK", "TRUCK DOCK", "DOCKS", "RECEIVING DOCK", "LOADING DOCK AREA"):
        assert main.NO_FLOOR_SPACE.match(text), text   # owner 2026-10-20: "truck docks arent in scope"
    for text in ("EL EQ", "ELEV. LOBBY", "ELEVATOR MACHINE ROOM", "PURCHASE", "SEE SHAFT DETAIL", "ELEVATION",
                 "BELOW", "SEE BELOW", "LOBBY BELOW CEILING", "DOCKSIDE BLUE SW7601", "DOCK LEVELER", "RECEIVING",
                 "LOADING", "DOCK OFFICE"):
        assert not main.NO_FLOOR_SPACE.match(text), text


# ── the chat reshapes the floor model's proposals (owner 2026-10-19: "sonnet is supposed to check and fix and sonnet
#    should be allowed to alter and manipulate proposed shapes as well as accepted shapes") ─────────────────────────────

REVISE = "/api/projects/p1/canvas/agent-shapes/revise"
WITHDRAW = "/api/projects/p1/canvas/agent-shapes/withdraw"


def _proposed(env, *polys):
    client = env[0]
    ids = _cands(env, *polys)
    p = client.post("/api/projects/p1/canvas/agent-candidates/propose", json={"candidate_ids": ids, "condition_id": "c1"}, headers=HDR)
    assert p.status_code == 200, p.text
    return [p.json()["candidate_shape_map"][c] for c in ids]


def _shape(root, sid):
    return next(s for s in _read_doc(root)["shapes"] if s["id"] == sid)


def test_the_chat_moves_corners_of_a_model_room_only_onto_the_drawing(env):
    client, root, calls = env
    sid, = _proposed(env, SQUARE)          # the fixture page draws exactly this rectangle
    on_line = [[0.1, 0.1], [0.25, 0.1], [0.4, 0.1], [0.4, 0.3], [0.1, 0.3]]
    r = client.post(REVISE, json={"shape_id": sid, "verts_norm": on_line}, headers=HDR)
    assert r.status_code == 200, r.text
    s = _shape(root, sid)
    assert s["verts_norm"] == on_line and s["origin"]["reviewed"] is False and s["origin"]["agent_edits"] == 1
    assert s["origin"]["proposed_verts_norm"] == on_line                  # the person grades what they will see
    off = [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3], [0.25, 0.2], [0.1, 0.3]]   # (0.25, 0.2) is 3 ft from every line
    r = client.post(REVISE, json={"shape_id": sid, "verts_norm": off}, headers=HDR)
    assert r.status_code == 422 and "corner 3" in r.text and "get_sheet_vectors" in r.text
    assert _shape(root, sid)["verts_norm"] == on_line                     # nothing written
    batch = client.post(REVISE, json={"revisions": [{"shape_id": sid, "verts_norm": off}, {"shape_id": sid, "label": "Lobby"}]},
                        headers=HDR).json()
    assert batch["count"] == 1 and batch["refused"][0]["status"] == 422   # the off-drawing item is refused, the rest lands


def test_a_merge_by_shape_ids_reshapes_one_room_and_then_the_other_can_go(env):
    client, root, calls = env
    a, b = _proposed(env, LEFT, RIGHT)
    assert client.post(WITHDRAW, json={"shape_ids": [b]}, headers=HDR).json()["results"][b] == "refused_model_floor"
    one = combine(client, op="union", candidate_ids=[a, b], gap_ft=0.5)
    assert one.status_code == 200, one.text
    cid = one.json()["rooms"][0]["candidate_id"]
    r = client.post(REVISE, json={"shape_id": a, "candidate_id": cid}, headers=HDR)
    assert r.status_code == 200, r.text
    s = _shape(root, a)
    assert abs(s["computed"]["area_sf"] - 48) < 0.5 and s["origin"]["reviewed"] is False
    doc = _read_doc(root)
    assert doc[candidates.KEY][cid]["submitted"] is True and doc[candidates.KEY][cid]["shape_id"] == a
    # the candidate is now that shape: it cannot become a second one
    assert client.post("/api/projects/p1/canvas/agent-candidates/propose", json={"candidate_ids": [cid], "condition_id": "c1"},
                       headers=HDR).status_code == 409
    w = client.post(WITHDRAW, json={"shape_ids": [b]}, headers=HDR).json()
    assert w["results"][b] == "withdrawn"                                 # covered by the merged room: a replacement


def test_a_cut_by_shape_ids_keeps_the_hole_and_works_on_accepted_shapes(env, monkeypatch):
    _no_straightening(monkeypatch)
    client, root, calls = env
    outer, inner = _proposed(env, OUTER_BIG, INNER_BIG)
    cut = combine(client, op="difference", candidate_ids=[outer, inner]).json()
    r = client.post(REVISE, json={"shape_id": outer, "candidate_id": cut["rooms"][0]["candidate_id"]}, headers=HDR)
    assert r.status_code == 200, r.text
    s = _shape(root, outer)
    assert len(s["verts_norm_holes"]) == 1 and len(s["origin"]["proposed_verts_norm_holes"]) == 1
    # accept it, then the same fix on accepted geometry. Agent fixes to kept takeoff are off by default (UI rewrite
    # 2026-10-30, audit #27): a manager's live grant turns them on, and the fix arrives as a suggestion that replaces
    # the kept room only when the estimator keeps it.
    doc = _read_doc(root)
    for x in doc["shapes"]:
        if x["id"] == outer:
            x["origin"] = {**x["origin"], "reviewed": True, "accepted_ts": "2026-10-19T12:00:00Z"}
    from datetime import datetime, timedelta, timezone
    doc["agent_correction_permission"] = {"enabled": True, "authorized_by": "Pat Manager",
                                          "expires_ts": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()}
    main._write_annotations("p1", doc)
    whole = combine(client, op="union", candidate_ids=[outer, inner]).json()["rooms"][0]["candidate_id"]
    rev = _read_doc(root)["rev"]
    r = client.post("/api/projects/p1/canvas/agent-shapes/correct", headers=HDR, json={
        "base_rev": rev, "reason": "the inner room is the same floor", "source": "A-121 linework",
        "changes": [{"shape_id": outer, "candidate_id": whole}]})
    assert r.status_code == 200, r.text
    kept = _shape(root, outer)
    assert len(kept["verts_norm_holes"]) == 1 and kept["origin"]["reviewed"] is True     # the kept room is untouched
    fix = _shape(root, r.json()["suggested"][outer])
    assert "verts_norm_holes" not in fix and abs(fix["computed"]["area_sf"] - 96) < 0.5
    assert fix["origin"]["reviewed"] is False and fix["origin"]["replaces_shape_id"] == outer
    assert _read_doc(root)["agent_correction_history"][-1]["changes"][0]["before"]["verts_norm_holes"]


def test_the_floor_takeoff_start_time_is_never_reused_for_a_room_tag():
    """Live 2026-10-19 (found by the open-model eval on Bank A-121): a room found through its stacked tag rebound ``t0``,
    the route's start time, so the run's "seconds" raised TypeError and the whole takeoff ended in a 500."""
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(main._floor_takeoff_on).lstrip())   # the route's body (it picks the finish plan)
    stores = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == "t0" and isinstance(n.ctx, ast.Store)]
    assert len(stores) == 1


def test_a_room_number_read_by_eye_is_not_a_floor_code():
    """Live 2026-10-30, Set E demo A101 in production: the vision read gave the untagged hallway "104" (room 104's tag) and
    a condition "104" was made; a set that numbers its finishes keeps its numeric codes."""
    import main
    tags = [{"tag": "104", "x": 0.1, "y": 0.1}, {"tag": "101", "x": 0.2, "y": 0.2}]
    schedule = {"104": {"floor": "RT-1"}, "101": {"floor": "RF-1"}}
    assert main._room_tag_not_floor("104", tags, schedule)
    assert not main._room_tag_not_floor("RF-1", tags, schedule)
    assert not main._room_tag_not_floor("CPT-9", tags, schedule)          # not a room: left to the printed-on-sheet check
    numbered = {"133": {"floor": "131"}, "131": {"floor": "133"}}
    assert not main._room_tag_not_floor("131", [{"tag": "131"}], numbered)  # a finish number that is also a room number


def test_a_closet_sized_untagged_piece_is_proposed_and_a_sliver_is_not(monkeypatch):
    # live 2026-11-01: 40+ small model pieces per residential sheet were held back for a review nobody made; on the GUARD dev
    # halves pieces 4-20 SF and >= 2 ft wide are 88-92% the owner's floor (runs/envx/SMALLPIECES-*.jsonl)
    from shapely.geometry import box
    import sheet_image
    monkeypatch.setattr(sheet_image, "sheet_page_pt", lambda src, sid: (1000.0, 1000.0, 0))
    # upp 0.5 -> 1 ft per page point; page fractions * 1000 = feet
    closet = box(0.100, 0.100, 0.103, 0.104)      # 3 ft x 4 ft = 12 SF
    sliver = box(0.200, 0.200, 0.2015, 0.208)     # 1.5 ft x 8 ft = 12 SF, too narrow to be a closet
    monkeypatch.setattr(main, "_floor_takeoff_geometry", lambda pid, ids: {"c": closet, "s": sliver})
    assert main._closet_sized("p", "s.pdf", ["c", "s"], 0.5) == {"c"}
    assert main.CLOSET_MIN_SF == 4.0 and main.CLOSET_MIN_WIDTH_FT == 2.0 and main.UNTAGGED_MIN_SF == 20.0


def test_available_probes_once_and_a_down_model_offers_no_model_tools(monkeypatch):
    """2026-11-08: the floor model's host was taken out while the gateway stayed configured; every floor takeoff spent
    10 s on a 502. available() asks the model, caches the answer, and a down model takes the model tools away."""
    import httpx
    import agent_tools
    monkeypatch.delenv("OTP_FLOOR_MODEL_ASSUME_UP", raising=False)
    _hosted(monkeypatch)
    monkeypatch.setattr(floor_model, "_AVAILABLE", {"ok": None, "until": 0.0})
    hits = []

    def down(request):
        hits.append(request.url.path)
        return httpx.Response(502, json={"detail": "bad gateway"})
    t = httpx.MockTransport(down)
    assert floor_model.available(t) is False and floor_model.available(t) is False
    assert [h.rstrip("/") for h in hits] == ["/floor-rooms"]                                          # cached: one probe
    assert not agent_tools._service_ready(agent_tools.BY_NAME["floor_takeoff"])
    monkeypatch.setattr(floor_model, "_AVAILABLE", {"ok": None, "until": 0.0})
    up = httpx.MockTransport(lambda r: httpx.Response(200, json={"ok": True, "model": "it38"}))
    assert floor_model.available(up) is True
    floor_model.mark_down()                                                # a failed start counts at once
    assert floor_model.available(up) is False


def test_a_fragment_inside_a_room_is_dropped_and_reported_as_dropped(env):
    """The cleanup drops a piece under floor_edges.SLIVER_SF lying wholly inside a room (a hatch fragment), and the status
    reports it as dropped, not as a straightened room."""
    import floor_edges
    client, root, calls = env
    tiny = [[0.15, 0.15], [0.25, 0.15], [0.25, 0.25], [0.15, 0.25], [0.15, 0.15]]          # 2 x 3 ft = 6 SF
    assert 6 < floor_edges.SLIVER_SF
    client.post(BASE + "/start", json={"sheet_id": SHEET}, headers=HDR).raise_for_status()
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([LEFT], [tiny])}
    out = client.get(BASE + "/sh_1", headers=HDR).json()
    assert len(out["rooms"]) == 1 and abs(out["rooms"][0]["area_sf"] - 24) < 0.5
    assert "edges_straightened" not in out and out["fragments_dropped"] == {"rooms": 1, "sf": 6.0}
