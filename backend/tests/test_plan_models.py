"""Windows and Walls (plan_models.py, project_record/model_suites.py): the company's Kentucky AI window & storefront
detector and wall detector, called through the platform (POST /api/ka/v1/models/<slug>/predict, a fake platform here),
their answers read into one shape, kept per sheet, counted, and linked to the window schedule and the wall types where
the Plan Indexer has the set (a fictional indexed graph and record here). Free accounts get no model call and no panel."""
from __future__ import annotations

import json
import math
import sys

import httpx
import pytest

import plan_models
from project_record import model_suites

TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN}
PPF = 9.0     # 1/8" = 1'-0": PDF points per foot; units_per_px 1/18 at 2 canvas px per point


# ── the answers, read into one shape ────────────────────────────────────────────────────────────────────────────────
def test_window_boxes_are_read_from_the_door_shaped_contract_and_the_named_one():
    classes = plan_models.MODELS["windows"]["classes"]
    a = plan_models.read_boxes({"outputs": {"boxes": [[10, 20, 50, 26, 0.91, 0], [60, 20, 120, 28, 0.4, 1]]}}, classes)
    b = plan_models.read_boxes({"windows": [{"bbox": [50, 26, 10, 20], "confidence": 0.91, "subtype": "window"},
                                            {"box": [60, 20, 120, 28], "score": 0.4, "class": "storefront"}]}, classes)
    assert a == b == [[10, 20, 50, 26, 0.91, 0], [60, 20, 120, 28, 0.4, 1]]


@pytest.mark.parametrize("bad", [{"boxes": [[1, 2, 3, 4, 0.5]]}, {"boxes": [[1, 2, 3, 4, 0.5, 7]]}, {"boxes": "x"},
                                 {"boxes": [[1, 2, "nan", 4, 0.5, 0]]}, {}, [], {"windows": ["x"]}])
def test_a_window_answer_that_is_not_the_contract_is_refused_never_guessed(bad):
    with pytest.raises(plan_models.ModelError) as e:
        plan_models.read_boxes(bad, plan_models.MODELS["windows"]["classes"])
    assert e.value.status == 502


def test_wall_answers_as_centrelines_segments_or_outlines_read_the_same():
    classes = plan_models.MODELS["walls"]["classes"]
    lines = plan_models.read_walls({"walls": [{"points": [[0, 0], [240, 0], [240, 120]], "score": 0.8, "class": "interior"}]}, classes)
    assert lines[0]["cls"] == 0 and plan_models.polyline_length(lines[0]["points"]) == 360
    segs = plan_models.read_walls({"outputs": {"segments": [[0, 0, 240, 0, 0.7, 1, 12]]}}, classes)
    assert segs == [{"points": [[0, 0], [240, 0]], "score": 0.7, "cls": 1, "thickness_px": 12}]
    poly = plan_models.read_walls({"polygons": [{"points": [[0, -6], [240, -6], [240, 6], [0, 6]], "score": 0.9, "class": "existing"}]}, classes)
    assert poly[0]["cls"] == 2 and plan_models.polyline_length(poly[0]["points"]) == pytest.approx(240)
    assert poly[0]["thickness_px"] == pytest.approx(12)
    with pytest.raises(plan_models.ModelError):
        plan_models.read_walls({"walls": [{"points": [[0, 0]], "score": 0.8, "class": 0}]}, classes)
    with pytest.raises(plan_models.ModelError):
        plan_models.read_walls({"lines": []}, classes)


# ── linking (a fictional indexed set) ───────────────────────────────────────────────────────────────────────────────
SHEET = "plan.pdf"
READ = {"page_pt": [1224, 792], "fpp": 1 / PPF}


def _graph():
    sched = {"sheet": "plan.pdf#2", "title": "WINDOW SCHEDULE", "rows": [
        {"key": "A", "cells": {"MARK": {"text": "A"}, "TYPE": {"text": "FIXED"}, "WIDTH": {"text": "3'-0\""}, "HEIGHT": {"text": "4'-0\""}, "QTY": {"text": "2"}}},
        {"key": "B", "cells": {"MARK": {"text": "B"}, "TYPE": {"text": "CASEMENT"}, "WIDTH": {"text": "2'-0\""}, "HEIGHT": {"text": "4'-0\""}, "QTY": {"text": "1"}}},
        {"key": "SF1", "cells": {"MARK": {"text": "SF1"}, "TYPE": {"text": "STOREFRONT"}, "WIDTH": {"text": "12'-0\""}, "HEIGHT": {"text": "9'-0\""}}}]}
    tag = lambda text, x, y: {"sheet": SHEET, "text": text, "bbox": [x - 0.005, y - 0.005, x + 0.005, y + 0.005]}  # noqa: E731
    return {"tables": [sched], "tags": [tag("A", 0.20, 0.12), tag("A", 0.40, 0.12), tag("SF1", 0.60, 0.12),
                                        tag("WT-2", 0.30, 0.52), {**tag("A", 0.9, 0.9), "in_table": True}]}


def _windows_read():
    box = lambda x, w=0.02: [x - w / 2, 0.095, x + w / 2, 0.105]  # noqa: E731
    return {SHEET: {**READ, "windows": [
        {"box_norm": box(0.20), "kind": "window", "score": 0.93, "width_ft": 3.0},
        {"box_norm": box(0.40), "kind": "window", "score": 0.88, "width_ft": 3.0},
        {"box_norm": box(0.60, 0.08), "kind": "storefront", "score": 0.81, "width_ft": 12.0},
        {"box_norm": box(0.80), "kind": "window", "score": 0.31, "width_ft": 3.0}]}}


def test_windows_link_to_the_schedule_mark_tagged_beside_them_and_count_per_mark(tmp_path):
    s = model_suites.windows(tmp_path, _windows_read(), _graph())
    assert s["linking"] == "schedule"
    assert [w["mark"] for w in s["windows"]] == ["A", "A", "SF1", None]
    assert all(w["via"] == "tag" for w in s["windows"][:3])
    by = {t["mark"]: t for t in s["types"]}
    assert by["A"]["found"] == 2 and by["A"]["scheduled_qty"] == 2 and by["A"]["type"] == "FIXED"
    assert by["SF1"]["storefront"] and by["SF1"]["found"] == 1
    assert by["B"]["found"] == 0                                 # scheduled, not located yet
    assert s["totals"] == {"found": 4, "by_kind": {"window": 3, "storefront": 1}, "linked": 3, "untagged": 1, "low": 1,
                           "scheduled": 3, "located": 2, "left_out": 0}
    kinds = {q["id"]: q["kind"] for q in s["questions"]}
    assert kinds["schedule:B"] == "schedule_only" and kinds[f"window:{SHEET}:3"] == "plan_only"
    assert "qty:A" not in kinds                                  # 2 scheduled, 2 found


def test_a_tag_in_the_schedule_table_or_too_far_away_names_no_window(tmp_path):
    reads = {SHEET: {**READ, "windows": [{"box_norm": [0.88, 0.85, 0.90, 0.86], "kind": "window", "score": 0.9}]}}
    s = model_suites.windows(tmp_path, reads, _graph())
    assert s["windows"][0]["mark"] is None                       # the in-table "A" at (0.9, 0.9) is a schedule cell


def test_leaving_a_window_out_takes_it_out_of_the_counts_and_the_answer_can_be_changed(tmp_path):
    model_suites.save_answer(tmp_path, "windows", f"window:{SHEET}:3", "Not a window, leave out")
    model_suites.save_answer(tmp_path, "windows", "schedule:B", "Not in this phase, leave out")
    s = model_suites.windows(tmp_path, _windows_read(), _graph())
    assert s["totals"]["found"] == 3 and s["totals"]["left_out"] == 1 and s["totals"]["low"] == 0
    assert not any(q["id"] == "schedule:B" for q in s["questions"])
    assert next(q for q in s["questions"] if q["id"] == f"window:{SHEET}:3")["answer"] == "Not a window, leave out"
    model_suites.save_answer(tmp_path, "windows", f"window:{SHEET}:3", "")
    assert model_suites.windows(tmp_path, _windows_read(), _graph())["totals"]["found"] == 4


def test_without_the_plan_indexer_windows_are_counted_per_kind_and_nothing_is_linked(tmp_path):
    s = model_suites.windows(tmp_path, _windows_read(), None)
    assert s["linking"] == "no_index" and s["types"] == [] and all(w["mark"] is None for w in s["windows"])
    assert s["totals"]["by_kind"] == {"window": 3, "storefront": 1}
    assert [q["id"] for q in s["questions"]] == [f"window:{SHEET}:3"]      # only the low score is asked about


def _record():
    wt = lambda label, text, default=None: {"kind": "wall_type", "key": label, "facts": {  # noqa: E731
        "label": label, "text": text, "legend_sheet": "plan.pdf#3", "legend_title": "WALL TYPES", "default_for": default}}
    return {"entities": {"wall_type:WT-1": wt("WT-1", "3-5/8\" MTL STUD, 1 LAYER GWB EA SIDE", "interior"),
                         "wall_type:WT-2": wt("WT-2", "6\" MTL STUD, 2 LAYERS GWB EA SIDE")}}


def _walls_read():
    ft = lambda v: v / (1224 * READ["fpp"])  # noqa: E731 - feet across the sheet as a page fraction
    return {SHEET: {**READ, "walls": [
        {"points_norm": [[0.10, 0.50], [0.10 + ft(40), 0.50]], "kind": "interior", "score": 0.9, "length_ft": 40.0},
        {"points_norm": [[0.25, 0.53], [0.25 + ft(20), 0.53]], "kind": "interior", "score": 0.85, "length_ft": 20.0},
        {"points_norm": [[0.10, 0.80], [0.10 + ft(60), 0.80]], "kind": "exterior", "score": 0.95, "length_ft": 60.0},
        {"points_norm": [[0.10, 0.90], [0.10 + ft(15), 0.90]], "kind": "existing_poche", "score": 0.7, "length_ft": 15.0},
        {"points_norm": [[0.70, 0.30], [0.70, 0.35]], "kind": "interior", "score": 0.3, "length_ft": 7.0}]}}


def test_walls_take_the_type_tagged_on_them_or_the_sets_interior_default_and_sum_lf_per_type(tmp_path):
    s = model_suites.walls(tmp_path, _walls_read(), _graph(), _record())
    assert s["linking"] == "types" and s["default_type"] == "WT-1"
    assert [(w["type"], w["via"]) for w in s["walls"]] == [("WT-1", "note"), ("WT-2", "tag"), (None, None), (None, None), ("WT-1", "note")]
    by = {t["label"]: t for t in s["types"]}
    assert by["WT-2"]["lf"] == 20.0 and by["WT-2"]["by_tag"] == 20.0
    assert by["WT-1"]["lf"] == 47.0 and by["WT-1"]["by_note"] == 47.0
    t = s["totals"]
    assert t["lf"] == 127.0 and t["typed_lf"] == 67.0 and t["untyped_lf"] == 60.0 and t["existing_lf"] == 15.0
    assert t["by_kind"] == {"interior": 67.0, "exterior": 60.0, "existing_poche": 15.0} and t["low"] == 1
    kinds = sorted(q["kind"] for q in s["questions"])
    assert kinds == ["plan_only", "untyped"]


def test_without_the_plan_indexer_walls_are_lf_per_kind_with_no_types(tmp_path):
    s = model_suites.walls(tmp_path, _walls_read(), None, _record())
    assert s["linking"] == "no_index" and s["types"] == [] and all(w["type"] is None for w in s["walls"])
    assert s["totals"]["lf"] == 127.0 and not any(q["kind"] == "untyped" for q in s["questions"])


# ── the routes, against a fake platform ─────────────────────────────────────────────────────────────────────────────
class FakeKA:
    """The platform client's surface plan_models uses (backend/kentucky_ai.py)."""
    class PaidFeatureLocked(Exception):
        def __init__(self, feature="hosted_models", message="", **kw):
            super().__init__(message)
            self.feature = feature

        def detail(self, return_to=""):
            return {"code": "paid_feature_locked", "feature": self.feature}

    def __init__(self, answer=None, tools=None, signed_in=True, can_add=True, locked=False):
        self.calls, self.answer, self.signed_in, self.can_add, self.locked = [], answer, signed_in, can_add, locked
        self.tools = tools if tools is not None else [{"slug": "window-detector", "in_my_models": True},
                                                      {"slug": "wall-detector", "in_my_models": True}]

    def signed_in_now(self):
        return self.signed_in

    def _profile(self):
        return {"owner_name": "Dana Owner"}

    def can_add_paid(self):
        return self.can_add

    def add_url(self, feature):
        return "https://ka.invalid/ka/models/"

    def call(self, feature, method, path, *, json_body=None, content=None, headers=None, timeout=120.0):
        self.calls.append((feature, method, path, json_body))
        if self.locked:
            raise self.PaidFeatureLocked(feature, "Sign in to Kentucky AI")
        if path == "/v1/tools":
            return httpx.Response(200, json={"tools": self.tools})
        return self.answer(path, json_body)


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import config
    import main
    import pdf_fixtures as fitz
    import store
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    pdir = tmp_path / "projects" / "proj1"
    (pdir / "source").mkdir(parents=True)
    (pdir / "project.json").write_text(json.dumps({
        "id": "proj1", "name": "P", "source_files": [{"name": "plan.pdf"}], "active_work_package_id": "general",
        "work_packages": [{"id": "general", "label": "General", "trade": "general", "suite_id": None, "scope_ownership": "contractor"}]}))
    doc = fitz.Document()
    page = doc.new_page(width=1224, height=792)
    page.draw_rect((100, 100, 1100, 700), width=4)
    doc.save(pdir / "source" / "plan.pdf")
    monkeypatch.setattr(model_suites, "indexed_graph", lambda project_dir: None)   # no Plan Indexer unless a test says so
    plan_models.forget_status()
    yield TestClient(main.app)
    plan_models.forget_status()


def _scale(client):
    from conftest import put_ann
    r = put_ann(client, {"sheets": [{"sheet_id": "plan.pdf", "units_per_px": 1 / 18.0}], "conditions": [], "shapes": []}, "proj1")
    assert r.status_code == 200, r.text


def _ka(monkeypatch, ka):
    monkeypatch.setitem(sys.modules, "kentucky_ai", ka)
    plan_models.forget_status()
    return ka


def _window_answer(path, body):
    z = 20 / PPF          # render px per point at 20 px/ft
    return httpx.Response(200, json={"outputs": {"boxes": [[200 * z, 300 * z, 227 * z, 306 * z, 0.92, 0],
                                                           [500 * z, 300 * z, 608 * z, 307 * z, 0.66, 1]],
                                                 "model": {"version": "w8-e08-v1"}}, "charged_credits": 1.0})


def test_finding_windows_calls_the_platform_once_keeps_the_read_and_the_panel_reads_it_free(client, monkeypatch):
    ka = _ka(monkeypatch, FakeKA(answer=_window_answer))
    _scale(client)
    r = client.post("/api/projects/proj1/plan-models/windows/run", params={"sheet": "plan.pdf"})
    assert r.status_code == 200, r.text
    assert r.json() == {"status": "ok", "sheet_id": "plan.pdf", "found": 2, "model": "window-detector", "charged_credits": 1.0}
    predicts = [c for c in ka.calls if c[2].endswith("/predict")]
    assert len(predicts) == 1 and predicts[0][:3] == ("hosted_models", "POST", "/v1/models/window-detector/predict")
    assert predicts[0][3]["inputs"]["px_per_ft"] == 20.0 and predicts[0][3]["inputs"]["image_png_b64"]
    s = client.get("/api/projects/proj1/plan-models/windows").json()
    assert len([c for c in ka.calls if c[2].endswith("/predict")]) == 1          # reading the panel is no model call
    assert s["model"]["available"] and s["linking"] == "no_index"
    w = s["windows"]
    assert [x["kind"] for x in w] == ["window", "storefront"] and [x["score"] for x in w] == [0.92, 0.66]
    assert w[0]["box"] == pytest.approx([200 / 1224, 300 / 792, 227 / 1224, 306 / 792], abs=1e-5)
    assert w[0]["width_ft"] == pytest.approx(3.0) and w[1]["width_ft"] == pytest.approx(12.0)


def test_finding_walls_sends_the_wall_models_scale_and_sums_feet(client, monkeypatch):
    z = 24 / PPF

    def answer(path, body):
        assert path == "/v1/models/wall-detector/predict" and body["inputs"]["px_per_ft"] == 24.0
        return httpx.Response(200, json={"walls": [{"points": [[100 * z, 100 * z], [1000 * z, 100 * z]], "score": 0.9, "class": "exterior", "thickness_px": 12},
                                                   {"points": [[100 * z, 400 * z], [370 * z, 400 * z]], "score": 0.8, "subtype": "interior"}]})
    _ka(monkeypatch, FakeKA(answer=answer))
    _scale(client)
    assert client.post("/api/projects/proj1/plan-models/walls/run", params={"sheet": "plan.pdf"}).json()["found"] == 2
    s = client.get("/api/projects/proj1/plan-models/walls").json()
    assert [w["length_ft"] for w in s["walls"]] == [100.0, 30.0] and s["walls"][0]["thickness_in"] == 6.0
    assert s["totals"]["lf"] == 130.0 and s["totals"]["by_kind"] == {"exterior": 100.0, "interior": 30.0}



def test_the_stored_reads_can_be_read_without_waking_the_model(client, monkeypatch):
    """Run models' "Review walls (N left)" comes back after a reload from the stored reads (warm=0): the page load reads them
    without starting the model's service; opening the panel still wakes it."""
    z = 24 / PPF

    def answer(path, body):
        return httpx.Response(200, json={"walls": [{"points": [[100 * z, 100 * z], [1000 * z, 100 * z]], "score": 0.9, "class": "exterior", "thickness_px": 12}]})
    _ka(monkeypatch, FakeKA(answer=answer))
    _scale(client)
    assert client.post("/api/projects/proj1/plan-models/walls/run", params={"sheet": "plan.pdf"}).json()["found"] == 1
    woken = []
    monkeypatch.setattr(plan_models, "warm", lambda slug: woken.append(slug))
    s = client.get("/api/projects/proj1/plan-models/walls", params={"warm": "0"}).json()
    assert [w["length_ft"] for w in s["walls"]] == [100.0] and "plan.pdf" in s["sheets"] and s["model"]["available"]
    assert woken == []
    client.get("/api/projects/proj1/plan-models/walls")
    assert woken == ["wall-detector"]

def test_a_sheet_too_large_at_the_models_scale_is_read_downscaled_not_refused(client, monkeypatch):
    """Michael 2026-12-03: 1/16" and 1/32" sheets passed MAX_PIXELS at the wall model's 24 px/ft and got a 422 with no walls.
    The render is capped instead; the model is told the px/ft it really gets and feet stay right."""
    z = 12 / PPF                                                # half the model's 24 px/ft
    monkeypatch.setattr(plan_models, "MAX_PIXELS", int(1224 * z * 792 * z) + 1)

    def answer(path, body):
        assert body["inputs"]["px_per_ft"] == pytest.approx(12.0, abs=0.01)
        return httpx.Response(200, json={"walls": [{"points": [[100 * z, 100 * z], [1000 * z, 100 * z]], "score": 0.9, "class": "exterior", "thickness_px": 6}]})
    _ka(monkeypatch, FakeKA(answer=answer))
    _scale(client)
    r = client.post("/api/projects/proj1/plan-models/walls/run", params={"sheet": "plan.pdf"})
    assert r.status_code == 200, r.text
    assert r.json()["found"] == 1
    s = client.get("/api/projects/proj1/plan-models/walls").json()
    assert s["walls"][0]["length_ft"] == pytest.approx(100.0, abs=0.1) and s["walls"][0]["thickness_in"] == pytest.approx(6.0, abs=0.1)

def test_no_scale_not_added_signed_out_and_locked_say_so_and_never_call_the_model(client, monkeypatch):
    ka = _ka(monkeypatch, FakeKA(answer=_window_answer))
    r = client.post("/api/projects/proj1/plan-models/windows/run", params={"sheet": "plan.pdf"})
    assert r.json()["status"] == "no_scale"
    _scale(client)
    ka = _ka(monkeypatch, FakeKA(answer=_window_answer, tools=[]))
    r = client.post("/api/projects/proj1/plan-models/windows/run", params={"sheet": "plan.pdf"}).json()
    assert r["status"] == "not_added" and "Add it in My models" in r["message"] and r["add_url"]
    ka = _ka(monkeypatch, FakeKA(answer=_window_answer, tools=[], can_add=False))
    assert "Ask Dana Owner" in client.post("/api/projects/proj1/plan-models/windows/run", params={"sheet": "plan.pdf"}).json()["message"]
    ka = _ka(monkeypatch, FakeKA(answer=_window_answer, signed_in=False))
    assert client.post("/api/projects/proj1/plan-models/windows/run", params={"sheet": "plan.pdf"}).json()["status"] == "off"
    s = client.get("/api/projects/proj1/plan-models/windows").json()
    assert s["model"] == {"available": False, "reason": "signed_out", "model": "window-detector",
                          "message": "The window detector runs on your company's Kentucky AI models; sign in to use it."}
    assert s["windows"] == [] and s["questions"] == []
    assert not any(c[2].endswith("/predict") for c in ka.calls)


def test_a_platform_refusal_or_a_bad_answer_is_an_error_never_an_empty_read(client, monkeypatch):
    _scale(client)
    for answer, code in ((lambda p, b: httpx.Response(200, json={"boxes": [[1, 2, 3]]}), 502),
                         (lambda p, b: httpx.Response(404), 409),
                         (lambda p, b: httpx.Response(500), 502)):
        _ka(monkeypatch, FakeKA(answer=answer))
        r = client.post("/api/projects/proj1/plan-models/windows/run", params={"sheet": "plan.pdf"})
        assert r.status_code == code, r.text
    assert client.get("/api/projects/proj1/plan-models/windows").json()["windows"] == []

    class Locked(FakeKA):
        def call(self, feature, method, path, **kw):
            if path.endswith("/predict"):
                raise self.PaidFeatureLocked(feature, "Your company's spending limit stops this call.")
            return super().call(feature, method, path, **kw)
    _ka(monkeypatch, Locked())
    r = client.post("/api/projects/proj1/plan-models/windows/run", params={"sheet": "plan.pdf"})
    assert r.status_code == 402 and r.json()["detail"]["code"] == "paid_feature_locked"


def test_answers_and_unknown_kinds(client, monkeypatch):
    _ka(monkeypatch, FakeKA(answer=_window_answer))
    assert client.get("/api/projects/proj1/plan-models/doors").status_code == 404
    r = client.post("/api/projects/proj1/plan-models/windows/answer", json={"question": "window:plan.pdf:0", "answer": "Not a window, leave out"}).json()
    assert r == {"ok": True, "answers": {"window:plan.pdf:0": "Not a window, leave out"}}
    assert client.get("/api/projects/proj1/plan-models/windows/answers").json() == {"answers": {"window:plan.pdf:0": "Not a window, leave out"}}
    # the Doors suite keeps its answers, row checks and notes in the same place (lib/os/doorSuite.ts question ids)
    client.post("/api/projects/proj1/plan-models/doors/answer", json={"question": "check:101", "answer": "Needs a look"})
    client.post("/api/projects/proj1/plan-models/doors/answer", json={"question": "note:101", "answer": "x" * 450})
    got = client.get("/api/projects/proj1/plan-models/doors/answers").json()["answers"]
    assert got["check:101"] == "Needs a look" and len(got["note:101"]) == 450
    assert client.get("/api/projects/proj1/plan-models/nope/answers").status_code == 404
    import store
    assert model_suites.read_answers(store.PROJECTS_DIR / "proj1", "windows")["window:plan.pdf:0"]["answer"] == "Not a window, leave out"


def test_with_the_plan_indexer_the_route_links_found_windows_to_the_schedule(client, monkeypatch):
    _ka(monkeypatch, FakeKA(answer=_window_answer))
    _scale(client)
    graph = {"tables": _graph()["tables"], "tags": [{"sheet": "plan.pdf", "text": "A", "bbox": [220 / 1224, 0.39, 226 / 1224, 0.40]}]}
    monkeypatch.setattr(model_suites, "indexed_graph", lambda project_dir: graph)
    client.post("/api/projects/proj1/plan-models/windows/run", params={"sheet": "plan.pdf"})
    s = client.get("/api/projects/proj1/plan-models/windows").json()
    assert s["linking"] == "schedule" and [w["mark"] for w in s["windows"]] == ["A", None]
    assert {t["mark"]: t["found"] for t in s["types"]} == {"A": 1, "B": 0, "SF1": 0}


# ── row boxes: the window schedule and the wall-type legend, boxed in the split view ───────────────────────────────
def test_window_types_carry_their_schedule_rows_box_and_wall_types_their_legend_box(tmp_path):
    g = _graph()
    for i, r in enumerate(g["tables"][0]["rows"]):
        for j, c in enumerate(r["cells"].values()):
            c["bbox"] = [0.1 + j * 0.05, 0.2 + i * 0.02, 0.14 + j * 0.05, 0.21 + i * 0.02]
    s = model_suites.windows(tmp_path, _windows_read(), g)
    a = next(t for t in s["types"] if t["mark"] == "A")
    assert a["row_box"] == [0.1, 0.2, pytest.approx(0.34), 0.21] and a["row_sheet"] == "plan.pdf#2"
    rec = _record()
    rec["entities"]["wall_type:WT-2"]["sources"] = [{"sheet_id": "plan.pdf#3", "bbox_norm": [0.1, 0.4, 0.3, 0.42], "text": "WT-2"}]
    w = model_suites.walls(tmp_path, _walls_read(), _graph(), rec)
    assert next(t for t in w["types"] if t["label"] == "WT-2")["legend_box"] == [0.1, 0.4, 0.3, 0.42]


# ── floors: the floor model's areas, typed by the floor finish of the room tagged inside ───────────────────────────
def test_floor_answers_read_as_outlines_with_their_labels():
    a = plan_models.read_areas({"outputs": {"floors": [{"points": [[0, 0], [240, 0], [240, 240], [0, 240]], "score": 0.9, "finish": "cpt"}]}})
    assert a == [{"points": [[0, 0], [240, 0], [240, 240], [0, 240]], "score": 0.9, "label": "cpt"}]
    assert plan_models.polygon_area(a[0]["points"]) == 240 * 240
    assert plan_models.read_areas({"rooms": [{"polygon": [[0, 0], [1, 0], [1, 1]], "confidence": 0.5}]})[0]["label"] is None
    for bad in ({"floors": [{"points": [[0, 0], [1, 1]], "score": 0.5}]}, {"floors": [{"points": [[0, 0], [1, 0], [1, 1]]}]}, {"walls": []}):
        with pytest.raises(plan_models.ModelError):
            plan_models.read_areas(bad)


def test_floors_take_the_floor_finish_of_the_room_tagged_inside_them(tmp_path):
    fin = {"sheet": "plan.pdf#2", "title": "ROOM FINISH SCHEDULE", "rows": [
        {"key": "101", "cells": {"ROOM": {"text": "101"}, "FLOOR": {"text": "CPT-1"}, "BASE": {"text": "RB-1"}}},
        {"key": "102", "cells": {"ROOM": {"text": "102"}, "FLOOR": {"text": "LVT-2"}, "BASE": {"text": "RB-1"}}}]}
    graph = {"tables": [fin], "tags": [{"sheet": SHEET, "text": "101", "bbox": [0.19, 0.19, 0.21, 0.21]},
                                      {"sheet": SHEET, "text": "102", "bbox": [0.59, 0.19, 0.61, 0.21]}]}
    reads = {SHEET: {**READ, "floors": [
        {"points_norm": [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]], "kind": "floor", "score": 0.9, "area_sf": 300.0},
        {"points_norm": [[0.5, 0.1], [0.7, 0.1], [0.7, 0.3], [0.5, 0.3]], "kind": "floor", "score": 0.8, "area_sf": 200.0},
        {"points_norm": [[0.5, 0.6], [0.7, 0.6], [0.7, 0.8], [0.5, 0.8]], "kind": "floor", "score": 0.3, "area_sf": 50.0}]}}
    s = model_suites.floors(tmp_path, reads, graph)
    assert [(f["type"], f["via"], f["room"]) for f in s["floors"]] == [("CPT-1", "room", "101"), ("LVT-2", "room", "102"), (None, None, None)]
    assert {t["label"]: t["sf"] for t in s["types"]} == {"CPT-1": 300.0, "LVT-2": 200.0}
    assert s["totals"]["sf"] == 550.0 and s["totals"]["untyped_sf"] == 50.0 and [q["kind"] for q in s["questions"]] == ["plan_only"]
    assert model_suites.floors(tmp_path, reads, None)["linking"] == "no_index"


def test_no_floors_model_is_offered_and_nothing_calls_one(client, monkeypatch):
    """Owner 2026-12-01: there is no floors model yet. The routes refuse floors, nothing calls a floor model; the area
    reader and model_suites.floors stay ready for one (the tests above)."""
    ka = _ka(monkeypatch, FakeKA(answer=lambda p, b: httpx.Response(200, json={"floors": []}),
                                 tools=[{"slug": "floor-detector", "in_my_models": True}]))
    _scale(client)
    assert client.post("/api/projects/proj1/plan-models/floors/run", params={"sheet": "plan.pdf"}).status_code == 404
    assert client.get("/api/projects/proj1/plan-models/floors").status_code == 404
    assert client.get("/api/projects/proj1/plan-models/floors/answers").status_code == 404
    assert "floors" not in plan_models.MODELS and "floors" in plan_models.NOT_OFFERED
    assert not any("floor" in c[2] for c in ka.calls)


# ── the Doors suite, free: the open-source readers on this computer ─────────────────────────────────────────────────
def test_the_door_suite_reads_the_schedule_the_hardware_sets_and_each_doors_tag_free(client, monkeypatch, tmp_path):
    import store
    import door_suite_fixture
    import plan_reading
    monkeypatch.setattr(plan_reading, "allowed", lambda: False)       # no Plan Indexer: the Doors suite is free
    pdir = store.PROJECTS_DIR / "proj1"
    door_suite_fixture.plan_set(pdir / "source" / "plan.pdf")
    _scale(client)
    d = client.get("/api/projects/proj1/canvas/door-suite/docs")
    assert d.status_code == 200, d.text
    docs = d.json()
    assert docs["schedule"]["key"] == "plan.pdf#2" and [r["mark"] for r in docs["schedule"]["rows"]] == ["101", "102", "103"]
    assert [(x["set"], x["marks"]) for x in docs["sets"]] == [("1", ["101"]), ("2", ["102"])] and docs["setsKey"] == "plan.pdf#3"
    sh = client.get("/api/projects/proj1/canvas/door-suite/sheet", params={"sheet": "plan.pdf"}).json()
    assert len(sh["doors"]) == 3 and sorted(m for m in sh["marks"] if m) == ["101", "102"] and sh["marks"].count(None) == 1
    assert sh["fpp"] == pytest.approx(1 / PPF, rel=1e-3) and len(sh["points"]) == 3 and sh["rot"] == 0
    assert client.get("/api/projects/proj1/canvas/door-suite/sheet", params={"sheet": "nope.pdf"}).status_code == 404


# ── the wall model's own answer (the shape verified live 2026-12-01; fictional numbers) ─────────────────────────────
def _real_wall(poly, subtype="interior", conf=0.9, length_ft=None, thickness_in=6.0):
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    return {"subtype": subtype, "exterior": subtype == "exterior", "existing_poche": subtype == "existing_poche",
            "thickness_in": thickness_in, "length_ft": length_ft, "area_sf": 10.0, "conf": conf, "snapped": True,
            "remainder": False, "poly_pt": poly, "holes_pt": [], "bbox_pt": [min(xs), min(ys), max(xs), max(ys)]}


def test_the_wall_models_own_answer_reads_its_outline_conf_subtype_and_lengths():
    classes = plan_models.MODELS["walls"]["classes"]
    ans = {"walls": [_real_wall([[0, 0], [240, 0], [240, 6], [0, 6]], "exterior", 0.945, 10.0, 562.8)], "columns": [],
           "envelope_polys_pt": [], "door_lines_pt": [], "glass_polys_pt": [],
           "summary": {"wall_count": 1, "interior_lf": 0, "exterior_lf": 10.0, "existing_lf": 0, "column_count": 0},
           "billing_units": {"walls": 1}, "model": {"version": "r11-v1", "px_per_ft": 24.0}, "timing": {"run_s": 1.2}}
    w = plan_models.read_walls(ans, classes)[0]
    assert w["cls"] == 1 and w["score"] == 0.945 and w["length_ft"] == 10.0 and w["thickness_in"] == 562.8
    assert len(w["outline"]) == 4 and plan_models.polyline_length(w["points"]) == pytest.approx(240)
    with pytest.raises(plan_models.ModelError):
        plan_models.read_walls({"walls": [_real_wall([[0, 0], [1, 1]])]}, classes)
    with pytest.raises(plan_models.ModelError):
        plan_models.read_walls({"walls": [{**_real_wall([[0, 0], [1, 0], [1, 1]]), "subtype": "glass"}]}, classes)


def test_walls_from_the_real_answer_keep_the_models_length_and_outline_and_drop_an_envelope_thickness(client, monkeypatch):
    z = 24 / PPF                         # the image the model saw: render px at 24 px/ft

    def answer(path, body):
        L = [[100 * z, 300 * z], [1000 * z, 300 * z], [1000 * z, 304.5 * z], [100 * z, 304.5 * z]]          # a straight run
        corner = [[100 * z, 400 * z], [370 * z, 400 * z], [370 * z, 580 * z], [365 * z, 580 * z], [365 * z, 405 * z], [100 * z, 405 * z]]
        return httpx.Response(200, json={"walls": [_real_wall(L, "exterior", 0.95, 100.0, 562.8), _real_wall(corner, "interior", 0.42, 50.0, 4.9)],
                                          "columns": [], "summary": {"wall_count": 2}, "model": {"version": "r11-v1"}})
    _ka(monkeypatch, FakeKA(answer=answer))
    _scale(client)
    assert client.post("/api/projects/proj1/plan-models/walls/run", params={"sheet": "plan.pdf"}).json()["found"] == 2
    w = client.get("/api/projects/proj1/plan-models/walls").json()
    a, b = w["walls"]
    # measured along the wall's own centreline network (Michael 2026-12-01: the model's length_ft undercounts a connected
    # run); the model's figure kept beside it
    assert a["length_ft"] == pytest.approx(100.0, rel=0.01) and a["thickness_in"] is None   # 562.8 in is an envelope, not a wall
    assert b["length_ft"] == pytest.approx((270 + 180) / PPF, rel=0.03) and b["thickness_in"] == 4.9   # along the corner
    assert len(a["outline"]) == 4 and a["outline"][0] == pytest.approx([100 / 1224, 300 / 792], abs=1e-5)
    assert b["low"] and w["totals"]["lf"] == pytest.approx(a["length_ft"] + b["length_ft"], abs=0.11)


def test_a_wall_type_tag_inside_a_walls_outline_names_it(tmp_path):
    read = {**READ, "walls": [{"points_norm": [[0.1, 0.5], [0.4, 0.5]], "outline_norm": [[0.1, 0.49], [0.4, 0.49], [0.4, 0.51], [0.1, 0.51]],
                               "kind": "interior", "score": 0.9, "length_ft": 40.0}]}
    graph = {"tables": [], "tags": [{"sheet": SHEET, "text": "WT-2", "bbox": [0.249, 0.499, 0.251, 0.501]}]}
    s = model_suites.walls(tmp_path, {SHEET: read}, graph, _record())
    assert s["walls"][0]["type"] == "WT-2" and s["walls"][0]["via"] == "tag" and s["walls"][0]["outline"]


# ── a wall's takeoff line: its skeleton, made the model's length ───────────────────────────────────────────────────
def test_an_l_shaped_wall_is_drawn_along_its_corner_and_carries_the_models_length():
    F, t = 24.0, 12.0                                            # 24 px/ft, a 6" wall
    L = [[0, 0], [60 * F, 0], [60 * F, 30 * F], [60 * F - t, 30 * F], [60 * F - t, t], [0, t]]
    line = plan_models.centreline(L)
    assert len(line) == 3                                        # it turns the corner
    corner = line[1]
    assert corner[0] == pytest.approx(60 * F - t / 2, abs=t) and corner[1] == pytest.approx(t / 2, abs=t)   # within the wall
    assert plan_models.polyline_length(line) / F == pytest.approx(90, rel=0.02)      # a straight line would say ~67 ft
    made, ok = plan_models.match_length(line, 90 * F, t)
    assert ok and plan_models.polyline_length(made) / F == pytest.approx(90, abs=0.01)
    far, ok = plan_models.match_length(line, 140 * F, t)         # the model says something the outline cannot be
    assert not ok and far == line


def test_the_wall_run_route_draws_the_l_and_flags_a_length_it_cannot_match(client, monkeypatch):
    z = 24 / PPF
    t = 4.5 * z
    corner = [[100 * z, 400 * z], [640 * z, 400 * z], [640 * z, 670 * z], [640 * z - t, 670 * z], [640 * z - t, 400 * z + t], [100 * z, 400 * z + t]]

    def answer(path, body):
        return httpx.Response(200, json={"walls": [_real_wall(corner, "interior", 0.9, 90.0, 6.0), _real_wall(corner, "interior", 0.9, 160.0, 6.0)]})
    _ka(monkeypatch, FakeKA(answer=answer))
    _scale(client)
    client.post("/api/projects/proj1/plan-models/walls/run", params={"sheet": "plan.pdf"})
    a, b = client.get("/api/projects/proj1/plan-models/walls").json()["walls"]
    # the L is one run around its corner, measured along it whatever the model's own length says (90 or 160): no "drawn
    # line shorter or longer than the model's" warning any more (Michael 2026-12-01: it fired on almost every wall)
    for x in (a, b):
        assert len(x["points"]) == 3 and x["length_ft"] == pytest.approx(90.0, rel=0.03) and "length_matched" not in x
    assert a["model_length_ft"] == 90.0 and b["model_length_ft"] == 160.0


def test_a_wall_that_turns_a_corner_is_measured_along_the_wall_not_by_its_longest_side(client, monkeypatch):
    """Live 2026-12-01 (the clinic set, the real wall model): a U-shaped exterior wall about 164 ft along read 92.33 ft,
    its longest straight side, and the takeoff carried the shortfall. A bent wall's length is measured along it."""
    z = 24 / PPF
    t = 4.5 * z
    corner = [[100 * z, 400 * z], [640 * z, 400 * z], [640 * z, 670 * z], [640 * z - t, 670 * z], [640 * z - t, 400 * z + t], [100 * z, 400 * z + t]]

    def answer(path, body):           # 60 ft + 30 ft along the wall; the model says 60 ft (its long side)
        return httpx.Response(200, json={"walls": [_real_wall(corner, "exterior", 0.9, 60.0, 6.0)]})
    _ka(monkeypatch, FakeKA(answer=answer))
    _scale(client)
    client.post("/api/projects/proj1/plan-models/walls/run", params={"sheet": "plan.pdf"})
    (w,) = client.get("/api/projects/proj1/plan-models/walls").json()["walls"]
    assert w["length_ft"] == pytest.approx(90.0, rel=0.03) and len(w["points"]) == 3



def test_a_connected_run_of_walls_is_measured_whole_and_keeps_its_faces():
    """Michael 2026-12-01, a clinic plan (A1.0): a T or a row of offices kept ONE skeleton path (~280 ft of wall drawn as a
    119 ft line). Every branch is kept; a wall ring around a room gives its outer and inner faces."""
    T = [[0, 0], [600, 0], [600, 12], [306, 12], [306, 300], [294, 300], [294, 12], [0, 12]]      # 24 px/ft, a 6" T
    br, L = plan_models.wall_network(T)
    assert len(br) == 3 and L / 24 == pytest.approx((600 + 294) / 24, rel=0.03)
    ring = [[0, 0], [240, 0], [240, 240], [0, 240]]
    hole = [[12, 12], [228, 12], [228, 228], [12, 228]]
    br, L = plan_models.wall_network(ring, [hole])
    assert L / 24 == pytest.approx(4 * 228 / 24, rel=0.04)                 # around the room on the wall's centre
    faces = plan_models.wall_faces(ring, [hole])
    assert len(faces) == 2 and sum(plan_models.polyline_length(f) for f in faces) / 24 == pytest.approx((960 + 864) / 24)


def test_a_walls_read_change_never_makes_saved_window_reads_stale(tmp_path):
    """Walls moved to cache version 2 (their network and faces); saved window reads stay version 1 and still read
    (one shared number made every saved window read stale, and reading a sheet again is billed)."""
    import json as _json
    p = plan_models.cache_path(tmp_path, "windows")
    p.parent.mkdir(parents=True)
    p.write_text(_json.dumps({"version": 1, "sheets": {"a.pdf": {"windows": []}}}))
    assert plan_models.cached(tmp_path, "windows") == {"a.pdf": {"windows": []}}
    w = plan_models.cache_path(tmp_path, "walls")
    w.write_text(_json.dumps({"version": 1, "sheets": {"a.pdf": {"walls": []}}}))
    assert plan_models.cached(tmp_path, "walls") == {}          # an old walls read has no network: read again


# ── existing walls only where the sheet says so (review 2026-12-03, Taunton A101C: 352 LF "existing" on a new building) ──
def test_an_existing_or_demo_legend_is_read_from_the_sheet_text_and_a_general_note_is_not_one():
    for text in ("LEGEND\nEXISTING WALL TO REMAIN", "EXISTING PARTITION", "WALL TO BE REMOVED", "DEMOLITION PLAN",
                 "DEMO KEYNOTES", "(E) WALL", "existing\nconstruction"):
        assert plan_models.has_existing_legend(text), text
    for text in ("", "FLOOR PLAN - LEVEL 1", "VERIFY EXISTING CONDITIONS IN FIELD", "DEMOUNTABLE PARTITION", "NEW WALL"):
        assert not plan_models.has_existing_legend(text), text


def _poche_answer(z):
    def answer(path, body):
        return httpx.Response(200, json={"walls": [
            {"points": [[100 * z, 100 * z], [1000 * z, 100 * z]], "score": 0.9, "class": "exterior"},
            {"points": [[100 * z, 400 * z], [370 * z, 400 * z]], "score": 0.8, "subtype": "existing_poche"}]})
    return answer


def test_a_poched_wall_is_interior_unless_the_sheet_has_an_existing_or_demo_legend(client, monkeypatch, tmp_path):
    import pdf_fixtures as fitz
    import store
    _ka(monkeypatch, FakeKA(answer=_poche_answer(24 / PPF)))
    _scale(client)
    r = client.post("/api/projects/proj1/plan-models/walls/run", params={"sheet": "plan.pdf"}).json()
    assert r["found"] == 2 and r["existing_as_interior"] == 1 and "no existing/demolition legend" in r["existing_note"]
    s = client.get("/api/projects/proj1/plan-models/walls").json()
    assert [w["kind"] for w in s["walls"]] == ["exterior", "interior"]
    assert s["totals"]["existing_lf"] == 0 and s["totals"]["by_kind"] == {"exterior": 100.0, "interior": 30.0}
    # the same plan with a demolition legend: the model's "existing" stands
    doc = fitz.Document()
    page = doc.new_page(width=1224, height=792)
    page.draw_rect((100, 100, 1100, 700), width=4)
    page.insert_text((900, 740), "LEGEND: EXISTING WALL TO REMAIN", fontsize=8)
    doc.save(store.PROJECTS_DIR / "proj1" / "source" / "plan.pdf")
    r = client.post("/api/projects/proj1/plan-models/walls/run", params={"sheet": "plan.pdf"}).json()
    assert "existing_as_interior" not in r
    s = client.get("/api/projects/proj1/plan-models/walls").json()
    assert [w["kind"] for w in s["walls"]] == ["exterior", "existing_poche"] and s["totals"]["existing_lf"] == 30.0


def test_a_wall_read_stored_before_the_rule_gets_it_when_the_panel_is_built(client, monkeypatch):
    import store
    pdir = store.PROJECTS_DIR / "proj1"
    old = {"sheet": "plan.pdf", "walls": [{"points_norm": [[0.1, 0.5], [0.3, 0.5]], "kind": "existing_poche", "score": 0.9,
                                           "length_ft": 25.0}]}
    monkeypatch.setattr(plan_models, "cached", lambda project_dir, kind: {"plan.pdf": old} if kind == "walls" else {})
    s = model_suites.build(pdir, "walls")
    assert [w["kind"] for w in s["walls"]] == ["interior"] and s["totals"]["existing_lf"] == 0
    assert old["walls"][0]["kind"] == "existing_poche"                     # the stored read itself is not rewritten


# ── rectified architectural centrelines (2026-12-03, Michael: raw Zhang-Suen had knots, pinhole loops & crooked corners) ──
def test_wall_network_ignores_pinholes_and_hollow_slots_inside_a_wall():
    """Tiny hatch/stud pinholes and skinny hollow-core slots inside one wall polygon must not spawn fake loops or
    double parallel centrelines (A3.1.1 PT-2 & wall#13, A_102 wall#3)."""
    wall = [[0, 0], [300, 0], [300, 12], [0, 12]]
    pinholes = [
        [[50, 3], [58, 3], [58, 9], [50, 9]],
        [[140, 4], [190, 4], [190, 8], [140, 8]],
    ]
    br, L = plan_models.wall_network(wall, pinholes)
    assert len(br) == 1 and len(br[0]) == 2
    assert abs(br[0][0][1] - br[0][1][1]) < 1e-6                  # dead horizontal
    assert L == pytest.approx(300.0, rel=0.03)


def test_wall_network_squares_crossings_and_pilasters_while_keeping_angled_walls():
    """A 4-way + crossing contracts to one exact intersection; a pilaster bulge stays one straight line; a 45 deg
    wall stays cleanly diagonal without stair-stepping."""
    cross = [[294, 0], [306, 0], [306, 294], [600, 294], [600, 306], [306, 306],
             [306, 600], [294, 600], [294, 306], [0, 306], [0, 294], [294, 294]]
    br_c, L_c = plan_models.wall_network(cross)
    assert len(br_c) == 4 and all(len(b) == 2 for b in br_c)
    assert L_c == pytest.approx(1200.0, rel=0.02)
    # Every branch must be strictly horizontal or vertical
    for b in br_c:
        assert abs(b[0][0] - b[1][0]) < 1e-6 or abs(b[0][1] - b[1][1]) < 1e-6

    pilaster = [[0, 100], [200, 100], [200, 92], [230, 92], [230, 100], [500, 100],
                [500, 112], [230, 112], [230, 120], [200, 120], [200, 112], [0, 112]]
    br_p, L_p = plan_models.wall_network(pilaster)
    assert len(br_p) == 1 and len(br_p[0]) == 2 and abs(br_p[0][0][1] - br_p[0][1][1]) < 1e-6
    assert L_p == pytest.approx(500.0, rel=0.02)

    diag = [[0, 10], [10, 0], [210, 200], [200, 210]]
    br_d, L_d = plan_models.wall_network(diag)
    assert len(br_d) == 1 and len(br_d[0]) == 2
    assert L_d == pytest.approx(math.hypot(200, 200), rel=0.03)
    # Must stay ~45 deg, not snapped horizontal or vertical
    dx, dy = abs(br_d[0][1][0] - br_d[0][0][0]), abs(br_d[0][1][1] - br_d[0][0][1])
    assert dx > 100 and dy > 100 and abs(dx - dy) < 10


def test_cached_walls_refresh_centrelines_without_rebilling(tmp_path):
    """A walls read cached before CENTRELINE_VERSION is lazily rectified from its stored outline_norm at $0
    without busting cache_version or calling the model again."""
    import json as _json
    p = plan_models.cache_path(tmp_path, "walls")
    p.parent.mkdir(parents=True)
    # 1000 x 1000 render px (page 500x500 pt, fpp=1/12 -> z=24*(1/12)=2 -> Ww=1000, Hh=1000)
    outline_norm = [[0.1, 0.2], [0.5, 0.2], [0.5, 0.212], [0.1, 0.212]]
    crooked = [[0.1, 0.205], [0.2, 0.209], [0.3, 0.203], [0.4, 0.208], [0.5, 0.206]]
    old_read = {
        "sheet": "plan.pdf", "page_pt": [500.0, 500.0], "fpp": 1.0 / 12.0,
        "walls": [{"points_norm": crooked, "branches_norm": [crooked], "outline_norm": outline_norm,
                   "kind": "interior", "score": 0.9, "length_ft": 16.5}],
    }
    p.write_text(_json.dumps({"version": plan_models.cache_version("walls"), "sheets": {"plan.pdf": old_read}}))
    refreshed = plan_models.refresh_wall_centrelines(tmp_path, "plan.pdf", old_read)
    assert refreshed["centreline_v"] == plan_models.CENTRELINE_VERSION
    w = refreshed["walls"][0]
    assert len(w["branches_norm"]) == 1 and len(w["branches_norm"][0]) == 2
    assert abs(w["branches_norm"][0][0][1] - w["branches_norm"][0][1][1]) < 1e-6
    # Persisted in cache so subsequent opens skip recomputation
    saved = plan_models.cached(tmp_path, "walls")["plan.pdf"]
    assert saved["centreline_v"] == plan_models.CENTRELINE_VERSION
