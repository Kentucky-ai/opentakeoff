"""The door model (door_detect.py / door_detect_core.py, phase 5): the OpenTakeoff detector's tiling and decoding ported
to numpy (tiles.ts cases, unchanged), its fusion with the Plan Indexer's door read, and the model as part of the normal
doors takeoff and doors count against a fake Kentucky AI platform: with the model in My models, doors only the model
found come in as pencil suggestions labelled "check"; without it, one line says the Marketplace model exists. When
OTP_DOOR_MODEL_PATH names the pinned model file, the real model reads a drawn plan whose three doors exist only in a
scanned patch (the indexer cannot see them; the model must)."""
from __future__ import annotations

import io
import json
import math
import os

import httpx
import numpy as np
import pytest

import door_detect_core as core

S = core.SETTINGS
PPF = 9.0   # 1/8" = 1'-0": points per foot


# ── tiles.ts cases ──────────────────────────────────────────────────────────

def test_tiles_a_stride_apart_the_last_flush_with_the_far_edge():
    assert [t[0] for t in core.tile_origins(1600, 640, 640, 480)] == [0, 480, 960]
    assert core.tile_origins(500, 500, 640, 480) == [(0, 0)]
    assert [t[0] for t in core.tile_origins(1300, 640, 640, 480)] == [0, 480, 660]


def test_tiles_off_page_is_white_and_an_inkless_tile_is_blank():
    gray = np.full((100, 100), 255, dtype=np.uint8)
    assert core.cut_tile(gray, 0, 0, 640, 240)[1] is True
    gray[50, 50] = 0
    px, blank = core.cut_tile(gray, 0, 0, 640, 240)
    assert blank is False and px[50, 50] == 0 and px[200, 200] == 255


def test_tiles_the_input_is_three_normalized_channels_of_the_resized_tile():
    x = core.tile_tensor(np.full((4, 4), 255, dtype=np.uint8), 8)
    assert x.shape == (1, 3, 8, 8)
    assert x[0, 0, 0, 0] == pytest.approx((1 - 0.485) / 0.229, abs=1e-5)
    assert x[0, 1, 0, 0] == pytest.approx((1 - 0.456) / 0.224, abs=1e-5)
    assert x[0, 2, 0, 0] == pytest.approx((1 - 0.406) / 0.225, abs=1e-5)


def test_tiles_the_resize_matches_bilinear_with_aligned_centres():
    px = np.array([[0, 255], [255, 0]], dtype=np.uint8)
    v = core.tile_tensor(px, 4)[0, 0] * 0.229 + 0.485          # back to 0..1
    assert np.round(v * 255).astype(int).tolist() == [[0, 64, 191, 255], [64, 96, 159, 191], [191, 159, 96, 64], [255, 191, 64, 0]]


def test_decode_keeps_scores_at_or_over_the_floor_and_ignores_the_extra_column():
    logit = lambda p: math.log(p / (1 - p))  # noqa: E731
    logits = [logit(0.9), logit(0.05), logit(0.99), logit(0.1), logit(0.3), logit(0.01)]
    dets = [0.5, 0.5, 0.2, 0.1, 0.25, 0.25, 0.1, 0.1]
    out = core.decode_tile(dets, logits, 3, 2, 640, 0.2, 300)
    assert [b[5] for b in out] == [0, 1]
    assert out[0][4] == pytest.approx(0.9)
    assert [round(v) for v in out[0][:4]] == [256, 288, 384, 352]


def test_merge_one_door_one_box_and_strip_classes_can_compete_only_with_strips():
    a, b, strip = [0, 0, 30, 30, 0.9, 0], [2, 2, 30, 30, 0.8, 0], [0, 20, 30, 30, 0.7, 7]
    assert len(core.merge_boxes([b, a], 0.4)) == 1 and core.merge_boxes([b, a], 0.4)[0][4] == 0.9
    assert len(core.merge_boxes([a, strip], 0.4)) == 1
    assert len(core.merge_boxes([a, strip], 0.4, [7])) == 2
    assert core.to_page_points([[20, 40, 60, 80, 0.87654, 6]], 20 / 9) == [[9, 18, 27, 36, 0.8765, 6]]


def test_shipped_settings_pin_the_round_4_model_unchanged_from_open_source():
    assert S["detect"]["strip_separate"] == [] and len(S["model"]["sha256"]) == 64 and len(S["model"]["classes"]) == 8
    assert S["model"]["repo"] == "Kentucky-ai/opentakeoff-door-detector"
    assert "5" not in S["fusion"]["class_minimums"] and "2" not in S["fusion"]["class_minimums"]


# ── fusion ──────────────────────────────────────────────────────────────────

def test_fusion_adds_only_at_class_minimums_away_from_reader_doors_never_elevators_or_pockets():
    reader = [core.reader_box((100, 100), 36, PPF)]
    det = [[400, 100, 430, 106, 0.6, 6],    # cased opening over its minimum: added
           [600, 100, 630, 106, 0.4, 6],    # under it
           [100, 80, 127, 100, 0.95, 6],    # on the reader door
           [800, 100, 830, 130, 0.99, 5],   # elevator: never
           [900, 100, 930, 106, 0.99, 2],   # pocket: never
           [1000, 100, 1040, 106, 0.75, 1]]  # sliding over its minimum
    out = core.fuse(reader, det, PPF)
    assert sorted(b[5] for b in out["added"]) == [1, 6]


def test_fusion_adds_a_confident_swing_box_where_no_reader_door_is_and_counts_agreement():
    reader = [core.reader_box((100, 100), 36, PPF)]
    det = [[100, 75, 127, 102, 0.95, 0],    # the reader's own door: agreement, not an addition
           [500, 75, 527, 102, 0.9, 0],     # a swing the reader has no door for
           [700, 75, 727, 102, 0.5, 0],     # below swing_box.min
           [502, 77, 525, 100, 0.8, 0]]     # the same door again
    out = core.fuse(reader, det, PPF)
    assert [b[:2] for b in out["added"]] == [[500, 75]] and out["agreed"] == [0]


# ── fixtures: a drawn plan with three doors in a scanned patch ─────────────

F = 9.0


def _wall(p, x0, y0, x1, y1):
    if y0 == y1:
        p.draw_line((x0, y0), (x1, y1), width=0.6)
        p.draw_line((x0, y0 + 4.5), (x1, y1 + 4.5), width=0.6)
    else:
        p.draw_line((x0, y0), (x1, y1), width=0.6)
        p.draw_line((x0 + 4.5, y0), (x1 + 4.5, y1), width=0.6)


def _door(p, x, y, down):
    r, s = 3 * F, (1 if down else -1)
    yy = y + (4.5 if down else 0)
    p.draw_line((x, yy), (x, yy + s * r), width=0.3)
    pts = [(x + r * math.cos(math.radians(90 * k / 16)), yy + s * r * math.sin(math.radians(90 * k / 16))) for k in range(17)]
    for a, b in zip(pts, pts[1:]):
        p.draw_line(a, b, width=0.25)


def _plan(page, doors, draw=None):
    xs = [100] + [d for x in sorted(doors) for d in (x, x + 3 * F)] + [1100]
    for a, b in zip(xs[0::2], xs[1::2]):
        _wall(page, a, 300, b, 300)
    _wall(page, 100, 120, 1100, 120)
    _wall(page, 100, 480, 1100, 480)
    for x in (100, 300, 500, 700, 900, 1100):
        _wall(page, x, 120, x, 300)
    _wall(page, 100, 300, 100, 480)
    _wall(page, 1100, 300, 1100, 480)
    order = sorted(doors)
    for x in (draw if draw is not None else doors):
        _door(page, x, 300, down=order.index(x) % 2 == 0)


VECTOR, SCANNED = [150, 550, 950], [350, 750, 1040]


def patched_plan(tmp_path) -> bytes:
    import pdf_fixtures as fitz
    import pdfdoc
    from PIL import Image
    full = fitz.Document()
    _plan(full.new_page(width=1224, height=792), VECTOR + SCANNED)
    full.save(tmp_path / "full.pdf")
    raster = Image.open(io.BytesIO(pdfdoc.render_png(tmp_path / "full.pdf", 1, scale=4.0))).convert("L")
    doc = fitz.Document()
    p = doc.new_page(width=1224, height=792)
    _plan(p, VECTOR + SCANNED, draw=VECTOR)
    # a fictional title block, so the Plan Indexer takes it for the floor plan it is
    p.insert_text((520, 560), "FIRST FLOOR PLAN", fontsize=14)
    p.insert_text((520, 578), "SCALE: 1/8\" = 1'-0\"", fontsize=9)
    p.insert_text((1100, 760), "A101", fontsize=18)
    for x in SCANNED:                                   # an addendum paste-in: these doors exist only as pixels
        r = (x - 12, 262, x + 42, 344)
        b = io.BytesIO()
        raster.crop(tuple(int(v * 4) for v in r)).save(b, format="PNG")
        p.draw_rect(r, width=0, color=(1, 1, 1), fill=(1, 1, 1))
        p.insert_image(r, stream=b.getvalue())
    doc.save(tmp_path / "patched.pdf")
    return (tmp_path / "patched.pdf").read_bytes()


TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
ASK = dict(HDR)                                   # a run with no OK from the person (no approval header)
HDR = {**HDR, "X-OTP-Model-Ok": "1"}               # the person approved model costs this turn


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import config
    import main
    import store
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    monkeypatch.setattr(main, "TOOL_COUNT_MARKERS", True)        # the marker-placement path (off by default since 2026-10-18)
    (tmp_path / "projects" / "proj1").mkdir(parents=True)
    (tmp_path / "projects" / "proj1" / "project.json").write_text(json.dumps({     # a current project: General is its trade
        "id": "proj1", "name": "P", "source_files": [], "active_work_package_id": "general",
        "work_packages": [{"id": "general", "label": "General", "trade": "general", "suite_id": None, "scope_ownership": "contractor"}]}))
    return TestClient(main.app)


def _seed(client, tmp_path, scale=True, index=True):
    import store
    from conftest import put_ann
    data = patched_plan(tmp_path)
    assert client.post("/api/projects/proj1/upload", files=[("files", ("plan.pdf", data, "application/pdf"))]).status_code == 200
    sheets = [{"sheet_id": "plan.pdf", "units_per_px": 1 / 18.0}] if scale else []     # 1/8" = 1'-0" at 2 px per pt
    assert put_ann(client, {"sheets": sheets, "conditions": [], "shapes": []}, "proj1").status_code == 200
    if index:   # the Plan Indexer's door read of the sheet: served (the stand-in, or its recording in the public build)
        import plan_index
        import served_reading
        import time
        deadline = time.monotonic() + 120               # the upload's index pass: its text is what the door read cites
        while plan_index.running("proj1") and time.monotonic() < deadline:
            time.sleep(0.1)
        read = served_reading.placed(store.PROJECTS_DIR / "proj1" / "source" / "plan.pdf", 0, "doors", 1 / 9.0)
        assert read and read.get("doors") is not None


def _not_indexed(monkeypatch):
    """The Plan Indexer has not read the set: its placed doors raise NotIndexed, as served_reading does."""
    import served_reading

    def placed(*a, **kw):
        raise served_reading.NotIndexed("not indexed yet")
    monkeypatch.setattr(served_reading, "placed", placed)


class FakeKA:
    """The platform client's surface door_detect uses (backend/kentucky_ai.py on the strip branch)."""
    class PaidFeatureLocked(Exception):
        def detail(self):
            return {"code": "paid_feature_locked"}

    def __init__(self, predict=None, tools=None, signed_in=True, can_add=False, owner="Dana Owner"):
        self.calls, self._predict, self.signed_in, self.can_add, self.owner = [], predict, signed_in, can_add, owner
        self.tools = tools if tools is not None else [{"slug": "kai-door-detector", "in_my_models": True}]

    def signed_in_now(self):
        return self.signed_in

    def _profile(self):
        return {"owner_name": self.owner}

    def can_add_paid(self):
        return self.can_add

    def add_url(self, feature):
        return "https://ka.invalid/ka/models/"

    def call(self, feature, method, path, *, json_body=None, content=None, headers=None, timeout=120.0):
        self.calls.append((feature, method, path, json_body))
        if path == "/v1/tools":
            return httpx.Response(200, json={"tools": self.tools})
        return self._predict(path, json_body)


def _platform(monkeypatch, ka):
    import sys
    monkeypatch.setitem(sys.modules, "kentucky_ai", ka)
    monkeypatch.setenv("OTP_RECORD_DOORS", "on")
    monkeypatch.delenv("OTP_DOOR_DETECT", raising=False)   # as installed: the door model through the platform
    return ka


def _takeoff(client, **extra):
    client.cookies.clear()          # the Assistant's call: agent header only
    r = client.post("/api/projects/proj1/canvas/doors-windows-takeoff", json={"sheet_id": "plan.pdf", **extra}, headers=HDR)
    assert r.status_code == 200, r.text
    return r.json()


def _shapes(client):
    from conftest import put_ann  # noqa: F401 — same app, read back through the canvas route
    return client.get("/api/projects/proj1/canvas/annotations", headers=HDR).json()


def _boxes(z):
    # what the pinned model answered on this plan (scripts/door_detect_local.py, CPU), in render px: all six swings,
    # three of them only in the scanned patch, plus a strip box on the first swing
    return [[x0 * z, y0 * z, x1 * z, y1 * z, sc, c] for x0, y0, x1, y1, sc, c in (
        (149.6, 304.6, 176.9, 331.4, 0.96, 0), (350.0, 273.0, 377.4, 299.8, 0.907, 0),
        (549.7, 304.8, 576.9, 331.4, 0.956, 0), (749.7, 305.2, 777.0, 331.4, 0.94, 0),
        (949.7, 304.6, 976.9, 331.3, 0.962, 0), (1039.7, 272.9, 1067.2, 300.0, 0.96, 0),
        (146.7, 295.4, 178.7, 309.3, 0.743, 7))]


def _predict(path, body):
    return httpx.Response(200, json={"outputs": {"boxes": _boxes(20 / PPF), "timing": {"run_s": 7.6}}, "charged_credits": 0.2})


def test_the_doors_takeoff_runs_the_model_in_my_models_and_adds_only_doors_the_plan_read_missed_as_check(client, tmp_path, monkeypatch):
    ka = _platform(monkeypatch, FakeKA(predict=_predict))
    monkeypatch.setenv("OTP_DOOR_DETECT_MODEL", "acme-door-detector")
    ka.tools = [{"name": "acme_door_detector_predict", "in_my_models": True}]     # the dynamic tool catalogue's name
    _seed(client, tmp_path)
    out = _takeoff(client)
    feature, method, path, body = ka.calls[-1]
    assert (feature, method, path) == ("hosted_models", "POST", "/v1/models/acme-door-detector/predict")
    import base64
    assert base64.b64decode(body["inputs"]["image_png_b64"])[:8] == b"\x89PNG\r\n\x1a\n" and body["inputs"]["px_per_ft"] == 20
    dm = out["door_model"]
    assert dm["ran"] and dm["found"] == 3 and dm["placed"] == 3 and dm["sheets"][0]["status"] == "ok", dm
    assert "DR-CHECK" in out["conditions_created"] and "labelled 'check'" in out["next"]
    # the reply names the trade the work went to (the Conditions panel's trade filter is strict)
    assert out["booked_to"] == ["Doors"] and "Booked to the Doors trade" in out["next"]
    doc = _shapes(client)
    check = [s for s in doc["shapes"] if s["condition_id"] == out["conditions"]["DR-CHECK"]]
    plan_read = [s for s in doc["shapes"] if s["condition_id"] == out["conditions"]["DR 3-0"]]
    assert len(plan_read) == 3                                            # the indexer's three vector swings
    assert sorted(round(s["verts_norm"][0][0] * 1224) for s in check) == [364, 763, 1053]   # the three scanned doors
    assert all(s["label"] == "check" and s["origin"]["reviewed"] is False for s in check)     # pencil, awaiting Accept
    assert all(s["origin"]["sweep"]["method"] == "door_model:swing" for s in check)
    # each find keeps the box the model matched, around its marker, so the canvas can outline the door, not only a dot
    for s in check:
        x0, y0, x1, y1 = s["origin"]["sweep"]["box_norm"]
        x, y = s["verts_norm"][0]
        assert x0 < x1 and y0 < y1 and x0 - 0.02 <= x <= x1 + 0.02 and y0 - 0.02 <= y <= y1 + 0.02
    again = _takeoff(client)                                              # a second run: the same doors, never twice
    assert again["door_model"]["already_on_canvas"] == 3 and "placed" not in again["door_model"]
    assert len([s for s in _shapes(client)["shapes"] if s["condition_id"] == out["conditions"]["DR-CHECK"]]) == 3
    # takeoff(doors) asks only="doors": a door read off its swing is tagged "DR 3-0" (no type), still a door
    doors_only = _takeoff(client, only="doors")
    assert doors_only["conditions"].get("DR 3-0") == out["conditions"]["DR 3-0"]
    assert len([s for s in _shapes(client)["shapes"] if s["condition_id"] == out["conditions"]["DR 3-0"]]) == 3


def test_without_the_model_the_doors_takeoff_runs_the_plan_read_alone_and_says_why(client, tmp_path, monkeypatch):
    import sys
    _seed(client, tmp_path)
    monkeypatch.setenv("OTP_RECORD_DOORS", "on")
    monkeypatch.delenv("OTP_DOOR_DETECT", raising=False)
    for ka in (None, FakeKA(tools=[]), FakeKA(signed_in=False)):         # no platform client / not in My models / signed out
        monkeypatch.setitem(sys.modules, "kentucky_ai", ka)
        out = _takeoff(client)
        assert out["door_model"] == {"ran": False, "note": out["door_model"]["note"]}
        assert out["door_model"]["note"]
        assert out["door_model"]["note"] in out["next"] and "DR-CHECK" not in out["conditions"]
        assert not any(c[2].endswith("/predict") for c in getattr(ka, "calls", []))   # nothing paid was called
    assert not [s for s in _shapes(client)["shapes"] if s.get("label") == "check"]


def test_a_sheet_the_model_cannot_read_is_said_per_sheet_and_nothing_is_guessed(client, tmp_path, monkeypatch):
    ka = _platform(monkeypatch, FakeKA(predict=lambda path, body: httpx.Response(404)))
    _seed(client, tmp_path)
    out = _takeoff(client)
    assert out["door_model"]["sheets"] == [{"sheet_id": "plan.pdf", "status": "error", "why": out["door_model"]["sheets"][0]["why"]}]
    assert "Ask Dana Owner to add this" in out["door_model"]["sheets"][0]["why"]
    assert out["door_model"]["found"] == 0 and "DR-CHECK" not in out["conditions"]
    ka._predict = _predict
    _not_indexed(monkeypatch)                    # the indexer has not read the sheet: the model's finds stand alone
    out = _takeoff(client)
    assert out["door_model"]["sheets"][0]["status"] == "ok" and out["door_model"]["found"] >= 1


def test_model_doors_says_off_not_added_no_scale_and_not_indexed(client, tmp_path, monkeypatch):
    import sys
    import door_detect
    monkeypatch.setitem(sys.modules, "kentucky_ai", None)                 # a build without the platform client
    monkeypatch.delenv("OTP_DOOR_DETECT", raising=False)
    _seed(client, tmp_path, scale=False, index=False)
    find = lambda: door_detect.model_doors("proj1", "plan.pdf")  # noqa: E731
    assert find()["status"] == "off"
    ka = _platform(monkeypatch, FakeKA(tools=[]))
    assert find()["status"] == "not_added" and "Ask Dana Owner to add this" in find()["message"]
    ka.can_add = True
    assert "add_url" in find() and "Add it in My models" in find()["message"]
    ka.tools = [{"slug": "kai-door-detector", "in_my_models": True}]
    assert find()["status"] == "no_scale"
    from conftest import put_ann
    assert put_ann(client, {"sheets": [{"sheet_id": "plan.pdf", "units_per_px": 1 / 18.0}], "conditions": [], "shapes": []}, "proj1").status_code == 200
    assert not any(c[2].endswith("/predict") for c in ka.calls)            # nothing was called before the scale
    ka._predict = _predict
    _not_indexed(monkeypatch)
    alone = find()                                                         # no indexer read: the model runs alone
    assert alone["status"] == "ok" and alone["reader_doors"] == 0 and "no Plan Indexer read" in alone["note"]
    assert door_detect.tool_name() == "kai_door_detector_predict"


def test_a_doors_count_runs_the_model_too_and_another_trade_never_does(client, tmp_path, monkeypatch):
    ka = _platform(monkeypatch, FakeKA(predict=_predict))
    _seed(client, tmp_path)
    client.cookies.clear()
    url = "/api/projects/proj1/canvas/count-takeoff"
    r = client.post(url, json={"sheet_id": "plan.pdf", "trade": "plumbing", "marks": [{"mark": "P-1"}]}, headers=HDR)
    assert r.status_code == 200, r.text
    assert "door_model" not in r.json() and not any(c[2].endswith("/predict") for c in ka.calls)
    r = client.post(url, json={"sheet_id": "plan.pdf", "trade": "doors", "marks": [{"mark": "101"}]}, headers=HDR)
    assert r.status_code == 200, r.text
    dm = r.json()["door_model"]
    assert dm["ran"] and dm["placed"] == 3            # merged with the indexer's read: only the doors it missed
    assert "DR-CHECK" in r.json()["conditions_created"]
    assert r.json()["booked_to"] == ["Doors"] and "Booked to the Doors trade" in r.json()["next"]


# ── the door model is Kentucky AI's door detector v2, through the platform (owner 2026-12-01) ────────────────────────

def _v2_predict(path, body):
    """V2's answer as the platform passes it through (its doors and cased openings in render px, its subtypes) for the
    same six swings as _boxes: the scanned three among them."""
    z = 20 / PPF
    doors = [{"subtype": "single_swing", "bbox_pt": [b[0], b[1], b[2], b[3]], "conf": b[4], "cls_id": 0, "width_ft": 3.0}
             for b in _boxes(z) if b[5] == 0]
    return httpx.Response(200, json={"outputs": {"predictions": [], "doors": doors, "openings": [], "boxes": _boxes(z),
                                                 "model": {"version": "r12-e01-v1", "subtypes": V2_SUBTYPES}}, "charged_credits": 1.0})


V2_SUBTYPES = ["single_swing", "double_swing", "sliding", "pocket", "bifold", "overhead", "cased_opening"]


def test_the_shipped_default_is_the_v2_model_through_the_platform_and_signed_out_is_off(monkeypatch):
    import sys
    import door_detect
    monkeypatch.delenv("OTP_DOOR_DETECT", raising=False)          # the app as installed: no setting at all
    monkeypatch.setitem(sys.modules, "kentucky_ai", FakeKA())
    assert door_detect.mode() == "platform" and door_detect.slug() == "kai-door-detector"
    monkeypatch.setitem(sys.modules, "kentucky_ai", FakeKA(signed_in=False))
    assert door_detect.mode() == "off"                            # nothing runs or downloads on this computer
    assert not hasattr(door_detect, "predict_local") and not hasattr(door_detect, "ensure_model")


def test_v2_answer_its_doors_are_read_with_their_subtypes_and_fused_with_the_door_read(client, tmp_path, monkeypatch):
    import door_detect
    _platform(monkeypatch, FakeKA(predict=_v2_predict))
    _seed(client, tmp_path)
    out = door_detect.model_doors("proj1", "plan.pdf")
    assert out["status"] == "ok" and out["model"] == "kai-door-detector" and out["charged_credits"] == 1.0, out
    assert {d["detected_as"] for d in out["doors"]} == {"single_swing"} and {d["kind"] for d in out["doors"]} == {"swing"}
    assert len(out["doors"]) == 3                                  # only the scanned three the indexer's read missed


def test_find_doors_with_no_plan_indexer_places_check_suggestions(client, tmp_path, monkeypatch):
    _platform(monkeypatch, FakeKA(predict=_v2_predict))
    _seed(client, tmp_path, index=False)
    _not_indexed(monkeypatch)                                # the Plan Indexer never ran
    client.cookies.clear()
    r = client.post("/api/projects/proj1/canvas/find-doors", json={"sheet_id": "plan.pdf"}, headers=HDR)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "ok" and out["proposed_count"] >= 6 and "DR-CHECK" in out["conditions_created"], out
    check = [s for s in _shapes(client)["shapes"] if s.get("label") == "check"]
    assert len(check) == out["proposed_count"] and all(s["origin"]["reviewed"] is False for s in check)   # pencil
    again = client.post("/api/projects/proj1/canvas/find-doors", json={"sheet_id": "plan.pdf"}, headers=HDR).json()
    assert again["proposed_count"] == 0                      # the same doors are never placed twice


def test_find_doors_runs_when_the_plan_indexer_is_locked(client, tmp_path, monkeypatch):
    # live 2026-11-21: asking the Plan Indexer for its door read raised PaidFeatureLocked; the door model runs alone
    _platform(monkeypatch, FakeKA(predict=_v2_predict))
    _seed(client, tmp_path, index=False)
    import served_reading

    class PaidFeatureLocked(Exception):
        pass

    def locked(*a, **k):
        raise PaidFeatureLocked("plan_indexer")
    monkeypatch.setattr(served_reading, "placed", locked)
    client.cookies.clear()
    r = client.post("/api/projects/proj1/canvas/find-doors", json={"sheet_id": "plan.pdf"}, headers=HDR)
    assert r.status_code == 200 and r.json()["proposed_count"] >= 6, r.text


def test_find_more_doors_on_the_canvas_writes_nothing_and_adds_only_what_the_drawn_door_reader_missed(client, tmp_path, monkeypatch):
    """The canvas's Find more doors with no Plan Indexer: the door model's finds are fused with the open-source door
    reader's drawn doors, so only the three doors pasted in as pixels come back; nothing is placed on the canvas."""
    import door_detect
    _platform(monkeypatch, FakeKA(predict=_v2_predict))
    _seed(client, tmp_path, index=False)
    _not_indexed(monkeypatch)
    before = len(_shapes(client)["shapes"])
    r = client.post("/api/projects/proj1/canvas/more-doors", params={"sheet": "plan.pdf"}, headers=HDR)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "ok" and out["fused_with"] == "open_source_reader", out
    assert sorted(round((d["box_norm"][0] + d["box_norm"][2]) / 2 * 1224) for d in out["doors"]) == [364, 763, 1053]
    assert "did not find drawn" in out["note"]
    assert len(_shapes(client)["shapes"]) == before                       # read-only: the person checks each find
    assert door_detect.model_doors("proj1", "plan.pdf")["fused_with"] == "none"
    assert client.post("/api/projects/nope/canvas/more-doors", params={"sheet": "plan.pdf"}, headers=HDR).status_code == 404


def test_without_the_persons_ok_the_doors_takeoff_never_runs_the_paid_door_model(client, tmp_path, monkeypatch):
    """Live 2026-12-01: a windows quote of $1 ran the $1 door model too. Without X-OTP-Model-Ok the model is said, not run."""
    ka = _platform(monkeypatch, FakeKA(predict=_predict))
    _seed(client, tmp_path)
    client.cookies.clear()
    r = client.post("/api/projects/proj1/canvas/count-takeoff",
                    json={"sheet_id": "plan.pdf", "trade": "doors", "marks": [{"mark": "101"}]}, headers=ASK)
    assert r.status_code == 200, r.text
    dm = r.json()["door_model"]
    assert dm["ran"] is False and dm["needs_ok"] and "approves its cost" in dm["note"]
    assert not any(c[2].endswith("/predict") for c in ka.calls)


# ── triage 2026-12-02, an EOC plan A100 (a /Rotate 90 sheet at 1/8"): the model saw 48 doors, 47 already read ───────

def test_the_readers_unrotated_boxes_are_turned_onto_the_drawn_page():
    import door_detect
    b = [0.1, 0.2, 0.3, 0.5]                              # fractions of the unrotated page
    assert door_detect.turn_box_norm(b, 0) == b
    assert door_detect.turn_box_norm(b, 90) == pytest.approx([0.5, 0.1, 0.8, 0.3])      # (u, v) -> (1 - v, u)
    assert door_detect.turn_box_norm(b, 180) == pytest.approx([0.7, 0.5, 0.9, 0.8])
    assert door_detect.turn_box_norm(b, 270) == pytest.approx([0.2, 0.7, 0.5, 0.9])     # (u, v) -> (v, 1 - u)
    for r in (0, 90, 180, 270):                                                         # a box stays a box
        x0, y0, x1, y1 = door_detect.turn_box_norm(b, r)
        assert x0 < x1 and y0 < y1
    # four turns are the identity
    t = b
    for _ in range(4):
        t = door_detect.turn_box_norm(t, 90)
    assert t == pytest.approx(b)


def test_the_platform_wrapped_answer_reads_the_models_subtypes_under_endpoint(monkeypatch):
    """The platform answers with its slug as "model" and the model's own description under endpoint.model: the subtypes
    must still be read (A100: v2's single swings were fused as the v1 detector's doorway strips)."""
    import sys
    import door_detect

    def wrapped(path, body):
        return httpx.Response(200, json={"model": "kai-door-detector", "classes": list(core.SETTINGS["model"]["classes"]),
                                          "doors": [{"subtype": "single_swing", "bbox_pt": [0, 0, 60, 60], "conf": 0.96, "cls_id": 7},
                                                    {"subtype": "double_swing", "bbox_pt": [100, 0, 220, 60], "conf": 0.9, "cls_id": 0}],
                                          "openings": [{"subtype": "cased_opening", "bbox_pt": [300, 0, 400, 20], "conf": 0.74, "cls_id": 6}],
                                          "boxes": [], "endpoint": {"model": {"version": "r12-e01-v1", "subtypes": V2_SUBTYPES}}})
    monkeypatch.setitem(sys.modules, "kentucky_ai", FakeKA(predict=wrapped))
    out = door_detect.predict(b"png", 20)
    assert out["classes"] == V2_SUBTYPES
    assert [out["classes"][b[5]] for b in out["boxes"]] == ["single_swing", "double_swing", "cased_opening"]
    assert door_detect.v2_settings(out["classes"])["fusion"]["class_minimums"]["0"] == door_detect.V2_MIN_SCORE


def test_a_door_sits_on_its_opening_line_not_the_swing_box(monkeypatch):
    """The detector's box covers a swing's arc, in the room the door swings into; the answer's p1-p2 is the opening, jamb
    to jamb on the wall. The door is placed on the opening, half a foot either side (a multifamily door plan, 2026-12-03)."""
    import sys
    import door_detect

    def answer(path, body):
        return httpx.Response(200, json={"doors": [{"subtype": "single_swing", "bbox_pt": [100, 100, 160, 160], "conf": 0.9,
                                                    "cls_id": 0, "p1": [100, 100], "p2": [160, 100]}],
                                          "openings": [], "boxes": [],
                                          "endpoint": {"model": {"version": "r12-e01-v1", "subtypes": V2_SUBTYPES}}})
    monkeypatch.setitem(sys.modules, "kentucky_ai", FakeKA(predict=answer))
    b = door_detect.predict(b"png", 20)["boxes"][0]
    assert b[:4] == pytest.approx([90, 90, 170, 110])      # 0.5 ft = 10 px at 20 px/ft, around the opening line


def test_find_more_doors_says_how_many_the_model_saw_and_how_many_were_already_found(client, tmp_path, monkeypatch):
    import door_detect
    _platform(monkeypatch, FakeKA(predict=_v2_predict))
    _seed(client, tmp_path, index=False)
    _not_indexed(monkeypatch)
    out = client.post("/api/projects/proj1/canvas/more-doors", params={"sheet": "plan.pdf"}, headers=HDR).json()
    assert out["detector_boxes"] >= len(out["doors"]) and out["already_found"] == out["detector_boxes"] - len(out["doors"]), out


# ── 2026-12-02: the first door run waited 214 s on a cold model service, the next 6.5 s ────────────────────────────────

def test_the_quote_starts_waking_the_door_models_service_and_runs_nothing(client, tmp_path, monkeypatch):
    """When the doors takeoff asks for the person's ok, the app asks the platform to wake the model's service at the same
    time, so it boots while they read the quote. Nothing is predicted or billed."""
    class Warming(FakeKA):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self.warmed = []

        def warm_model(self, slug):
            self.warmed.append(slug)

    ka = _platform(monkeypatch, Warming(predict=_predict))
    _seed(client, tmp_path)
    client.cookies.clear()
    r = client.post("/api/projects/proj1/canvas/count-takeoff",
                    json={"sheet_id": "plan.pdf", "trade": "doors", "marks": [{"mark": "101"}]}, headers=ASK)
    assert r.status_code == 200, r.text
    assert r.json()["door_model"]["needs_ok"]
    assert ka.warmed == ["kai-door-detector"]
    assert not any(c[2].endswith("/predict") for c in ka.calls)


def test_a_warm_up_that_fails_never_breaks_the_quote(client, tmp_path, monkeypatch):
    class Broken(FakeKA):
        def warm_model(self, slug):
            raise RuntimeError("platform down")

    _platform(monkeypatch, Broken(predict=_predict))
    _seed(client, tmp_path)
    client.cookies.clear()
    r = client.post("/api/projects/proj1/canvas/count-takeoff",
                    json={"sheet_id": "plan.pdf", "trade": "doors", "marks": [{"mark": "101"}]}, headers=ASK)
    assert r.status_code == 200, r.text and r.json()["door_model"]["needs_ok"]


def test_warm_model_posts_in_the_background_once_a_minute(monkeypatch):
    import threading
    import kentucky_ai
    sent, done = [], threading.Event()

    def call(feature, method, path, **kw):
        sent.append((feature, method, path))
        done.set()

    monkeypatch.setattr(kentucky_ai, "call", call)
    monkeypatch.setattr(kentucky_ai, "_warm_sent", {})
    assert kentucky_ai.warm_model("kai-door-detector") is True
    assert done.wait(5)
    assert sent == [("hosted_models", "POST", "/v1/models/kai-door-detector/warm")]
    assert kentucky_ai.warm_model("kai-door-detector") is False        # within the minute: not sent again
    assert kentucky_ai.warm_model("../tools") is False and kentucky_ai.warm_model("") is False


def test_a_bad_box_is_refused_and_a_good_one_is_cleaned():
    import main
    assert main._box_norm([0.1, 0.2, 0.3, 0.4]) == [0.1, 0.2, 0.3, 0.4]
    assert main._box_norm([-0.1, 0.2, 1.4, 0.4]) == [0.0, 0.2, 1.0, 0.4]
    assert main._box_norm([0.3, 0.2, 0.1, 0.4]) is None
    assert main._box_norm(None) is None and main._box_norm(["a", 1, 2, 3]) is None
