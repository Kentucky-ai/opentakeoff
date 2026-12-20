"""Porterville ADU A3-101 (the sample project's real public-domain set, page 11): the doors & windows takeoff reads the
GROUND FLOOR PLAN only, never the GROUND FLOOR FINISH PLAN above it or the three porch details beside it (live
2026-12-03: door finds on all four, one floor counted several times); its door tags are the ovals, not the window
diamonds that print the same numbers 1-8; and the Schedules panel counts the tags the takeoff located.

The Plan Indexer's page-text answers are stood in by the sheet's own text layer (free_reading), with find_tags' views in
the hosted indexer's shape: no title extents (tx0 / tx1), as its recorded answers carry them."""
from __future__ import annotations

import sys

import httpx
import pytest
from fastapi.testclient import TestClient

import config
import door_detect
import doors_windows_takeoff as dwt
import main
import plan_views
import served_reading
import settings
import store
from modules import demo_tour

SHEET = demo_tour.sheet_key(demo_tour.FLOOR_PAGE)            # A3-101
GROUND_FLOOR_PLAN = [0.0, 0.398, 0.3969, 0.973]
W, H = 2592.0, 1728.0
TOKEN = "test-agent-token"
HDR = {"X-Spline-Agent-Token": TOKEN, "X-OTP-Model-Ok": "1"}
# the eight door tags (ovals) of the GROUND FLOOR PLAN, page fractions
DOOR_OVALS = [(0.135, 0.691), (0.259, 0.648), (0.285, 0.676), (0.32, 0.682), (0.282, 0.716), (0.249, 0.716),
              (0.269, 0.76), (0.249, 0.82)]
WINDOW_DIAMONDS = [(0.126, 0.626), (0.193, 0.544), (0.253, 0.544), (0.313, 0.544), (0.308, 0.837), (0.127, 0.797),
                   (0.127, 0.771), (0.127, 0.745)]
FINISH_PLAN_SHIFT = -0.4875                                  # the same floor drawn again above (GROUND FLOOR FINISH PLAN)
PORCH_DOORS = [(0.46, 0.52), (0.46, 0.70), (0.46, 0.87)]     # CRAFTSMAN / AGRARIAN / SPANISH PORCH


def _hosted_views(views):
    return [{k: v for k, v in x.items() if k not in ("tx0", "tx1")} for x in views]


def _hosted_standin(path, page_no, reader, body):
    if reader == "page-text":
        out = []
        for call in body["calls"]:
            got = served_reading._free_call(path, page_no, dict(call))
            if call.get("fn") == "find_tags":
                got = {**got, "views": _hosted_views(plan_views.local_views(path, page_no))}
            out.append(got)
        return {"results": out}
    raise served_reading.NotIndexed(f"{reader}: not read on this sheet")


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    monkeypatch.setattr(main, "TOOL_COUNT_MARKERS", True)
    c = TestClient(main.app)
    settings.update_settings(trades_in_scope=["flooring"])
    assert c.post("/api/demo/reset").json()["ok"]
    monkeypatch.setattr(served_reading, "STANDIN", _hosted_standin)
    return c


def _in(p, box=GROUND_FLOOR_PLAN):
    return box[0] <= p[0] <= box[2] and box[1] <= p[1] <= box[3]


def test_the_main_plan_box_is_read_off_the_page_whatever_views_the_indexer_answers(client, monkeypatch):
    source = store.PROJECTS_DIR / demo_tour.DEMO_ID / "source"
    assert dwt.main_plan_boxes(source, SHEET) == [{"title": "GROUND FLOOR PLAN (SHOWN W/CAL RANCH PORCH)", "box": GROUND_FLOOR_PLAN}]
    # the indexer's views alone (no title extents) never gave a box: the filter did nothing
    hosted = served_reading.find_tags(source / demo_tour.SAMPLE_PDF, demo_tour.FLOOR_PAGE - 1, [], linework=False)["views"]
    assert hosted and plan_views.main_plan_boxes(hosted) == []

    # a refused query (the sample project, a set not indexed yet) changes nothing either
    def refused(*a, **k):
        raise served_reading.NotIndexed("not indexed")
    monkeypatch.setattr(served_reading, "STANDIN", refused)
    assert dwt.main_plan_boxes(source, SHEET)[0]["box"] == GROUND_FLOOR_PLAN
    # a find on the finish plan or a porch detail is off the plan; the plan's own door is on it
    boxes = dwt.main_plan_boxes(source, SHEET)
    assert dwt.on_main_plan([(0.135, 0.691 + FINISH_PLAN_SHIFT), *PORCH_DOORS, DOOR_OVALS[0]], boxes) == [DOOR_OVALS[0]]


def _door_model(monkeypatch):
    """The door model in My models, answering doors on the plan, on the finish plan and on the three porch details."""
    finds = DOOR_OVALS + [(x, y + FINISH_PLAN_SHIFT) for x, y in DOOR_OVALS] + PORCH_DOORS

    def call(feature, method, path, *, json_body=None, **kw):
        if path == "/v1/tools":
            return httpx.Response(200, json={"tools": [{"slug": door_detect.slug(), "in_my_models": True}]})
        z = json_body["inputs"]["px_per_ft"] * 2.0 * demo_tour._UPP_STORED      # render px per PDF point
        doors = [{"subtype": "single_swing", "conf": 0.95, "cls_id": 0,
                  "bbox_pt": [(x * W - 18) * z, (y * H - 18) * z, (x * W + 18) * z, (y * H + 18) * z]} for x, y in finds]
        return httpx.Response(200, json={"outputs": {"doors": doors, "openings": [], "model": {"subtypes": [
            "single_swing", "double_swing", "sliding", "pocket", "bifold", "overhead", "cased_opening"]}}})

    class KA:
        class PaidFeatureLocked(Exception):
            pass

        def signed_in_now(self):
            return True

        def _profile(self):
            return {"owner_name": "Dana Owner"}

        def can_add_paid(self):
            return False

        def add_url(self, feature):
            return ""

        def call(self, *a, **k):
            return call(*a, **k)
    monkeypatch.setitem(sys.modules, "kentucky_ai", KA())
    monkeypatch.setenv("OTP_RECORD_DOORS", "on")
    monkeypatch.delenv("OTP_DOOR_DETECT", raising=False)
    # the Plan Indexer's placed door read has no A3-101 page (the sample's result reads pages 28-31 only)
    monkeypatch.setattr(door_detect, "indexed_doors", lambda *a, **k: None)
    door_detect._RUNS.clear()


def test_the_door_model_counts_only_the_ground_floor_plan(client, monkeypatch):
    _door_model(monkeypatch)
    got = door_detect.model_doors(demo_tour.DEMO_ID, SHEET)
    assert got["status"] == "ok", got
    assert len(got["doors"]) == 8 and all(_in(d["at_norm"]) for d in got["doors"]), got["doors"]
    assert got["left_out_of_plan"] == 11 and got["plan_drawing"] == "GROUND FLOOR PLAN (SHOWN W/CAL RANCH PORCH)"
    assert "GROUND FLOOR FINISH PLAN" in got["other_drawings"]


def test_the_doors_takeoff_on_a3_101_marks_the_plans_door_ovals_and_its_window_diamonds_once(client, monkeypatch):
    _door_model(monkeypatch)
    client.cookies.clear()
    r = client.post(f"/api/projects/{demo_tour.DEMO_ID}/canvas/doors-windows-takeoff", json={"sheet_id": SHEET}, headers=HDR)
    assert r.status_code == 200, r.text
    out = r.json()
    ann = client.get(f"/api/projects/{demo_tour.DEMO_ID}/canvas/annotations", headers=HDR).json()
    tags = {c["id"]: c["finish_tag"] for c in ann["conditions"]}
    marks = [(tags[s["condition_id"]], s["verts_norm"][0]) for s in ann["shapes"]
             if tags.get(s["condition_id"], "").startswith(("DR", "WN"))]
    assert marks and all(_in(at) for _t, at in marks), [m for m in marks if not _in(m[1])]
    near = lambda at, pts: any(abs(at[0] - x) <= 0.006 and abs(at[1] - y) <= 0.006 for x, y in pts)  # noqa: E731
    doors = [at for t, at in marks if t.startswith("DR-") and t != "DR-CHECK"]
    windows = [at for t, at in marks if t.startswith("WN-")]
    assert len(doors) == 8 and all(near(at, DOOR_OVALS) for at in doors), doors          # the ovals, not the diamonds
    assert len(windows) == 8 and all(near(at, WINDOW_DIAMONDS) for at in windows), windows
    dm = out["door_model"]
    assert dm["ran"] and dm.get("beside_a_tag") == 8 and not dm.get("placed"), dm        # nothing from the other drawings
    assert not [s for s in ann["shapes"] if tags.get(s["condition_id"]) == "DR-CHECK"]


def test_the_schedules_panel_counts_the_door_and_window_tags_the_takeoff_located(client, monkeypatch):
    rows = lambda r, title: next(t for t in r["tables"] if t["title"] == title)["rows"]  # noqa: E731
    pid = demo_tour.DEMO_ID
    # the index links no bare-number tag to these rows; before any takeoff ran (live 2026-12-14: every row "Not found on
    # plans") the panel locates the marks drawn in the door ovals and the window diamonds itself, and keeps what it read
    def check(recon):
        for title, pts in (("DOOR SCHEDULE", DOOR_OVALS), ("WINDOW SCHEDULE", WINDOW_DIAMONDS)):
            got = rows(recon, title)
            assert {k: v["plan"] for k, v in got.items()} == {str(i): 1 for i in range(1, 9)}, (title, got)
            for i, (x, y) in enumerate(pts, start=1):
                sheet, (x0, y0, x1, y1) = got[str(i)]["boxes"][0]
                assert sheet == SHEET and x0 <= x <= x1 and y0 <= y <= y1, (title, i, got[str(i)]["boxes"])
    assert not dwt._latest_kept(store.PROJECTS_DIR / pid)
    check(client.get(f"/api/projects/{pid}/schedule-reconciliation").json())
    assert list((store.PROJECTS_DIR / pid / "index" / "doors_windows").glob("tags-*.json"))
    main.doors_windows_analysis(pid, SHEET, one_sheet=True)
    check(client.get(f"/api/projects/{pid}/schedule-reconciliation").json())
