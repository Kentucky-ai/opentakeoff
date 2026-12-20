"""Free open-source reading, paid Plan Indexer beyond it (owner decisions 2026-11-21 and 2026-11-24).

Free: uploading, opening and rendering a plan, page counts and sizes, writing exports, a page's own text layer, and
everything the open-source OpenTakeoff app reads for free (os_reading.py: set search, sheet numbers, the printed scale,
the sheet graph with find_schedule and resolve_tag, drawn door swings; test_os_free_readers.py). Paid (the Plan
Indexer): the whole-set index pass and what it stores (pages, sheet titles, the indexed graph, legends), the reading
sidecar and its children, the project record, spec books. A locked paid read answers 402 ``paid_feature_locked``
(feature ``plan_indexer``), never a quietly empty answer, and the sheet list names each page by its file name and page
number. Fictional sheets only."""
from pathlib import Path

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import kentucky_ai
import main
import pdfdoc
import plan_index
import plan_reading
import store

pytestmark = pytest.mark.plan_reading_locked


@pytest.fixture(autouse=True)
def _no_plan_indexer(monkeypatch):
    monkeypatch.setattr(kentucky_ai, "me", lambda force=False: {
        "signed_in": False, "account": None, "features": {n: False for n in kentucky_ai.FEATURES}, "teams": None,
        "error": None})
    plan_reading.forget()


def _plan(path: Path) -> Path:
    doc = fitz.open()
    for no in ("A-101", "A-102"):
        p = doc.new_page(width=1224, height=792)
        p.insert_text((1080, 760), no, fontsize=18)
        p.insert_text((200, 300), "OFFICE 104", fontsize=8)
        p.draw_line((300, 400), (600, 400))
    doc.save(path)
    return path


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    c = TestClient(main.app)
    c.pid = store.create_project("Locked", "", "", "")["id"]
    return c


def test_reading_a_pages_own_text_is_free_with_the_plan_indexer_locked(tmp_path, monkeypatch):
    # owner 2026-11-21: every MCP action is free through the person's own agent; a 402 on a manual action is a bug.
    # A PDF's own text layer (words, lines, search) is local work, not the Plan Indexer.
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1" / "source").mkdir(parents=True)
    path = _plan(tmp_path / "p1" / "source" / "set.pdf")
    with pdfdoc.open_pdf(path) as doc:
        assert doc.page_count == 2
        page = doc[0]
        assert pdfdoc.page_rect(page).width > 0
        assert pdfdoc.render(page, zoom=0.25)                       # thumbnails and the canvas picture stay free
        assert pdfdoc.drawings(page)                                # vector linework is geometry: free (snapping, sweep)
        assert pdfdoc.words(page) and "OFFICE" in pdfdoc.text(page) and pdfdoc.search(page, "OFFICE")
    assert pdfdoc.page_words(path, 1)
    assert "OFFICE" in "".join(pdfdoc.raw_text_pages(path))


def test_estimating_files_read_freely_when_locked(tmp_path):
    """The gate keys on purpose (plan sheets and spec books), never on "it is a PDF": a company's price list, labor
    rates or vendor quote is estimating and reads without the Plan Indexer."""
    quote = tmp_path / "fictional-vendor-quote.pdf"
    doc = fitz.open()
    doc.new_page(width=612, height=792).insert_text((72, 72), "CARPET TILE 24x24  12.50 / SY")
    doc.save(quote)
    with pdfdoc.open_pdf(quote) as d:
        assert "CARPET TILE" in pdfdoc.text(d[0])
    assert "CARPET TILE" in "".join(pdfdoc.raw_text_pages(quote))
    with open(quote, "rb") as fh:                                    # opened from bytes (an upload): free too
        with pdfdoc.open(stream=fh.read()) as d:
            assert "CARPET TILE" in pdfdoc.text(d[0])


def test_a_project_plan_sources_text_reads_like_an_upload_of_the_same_bytes(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    plan = _plan(tmp_path / "p1" / "source" / "set.pdf") if (tmp_path / "p1" / "source").mkdir(parents=True) is None else None
    with pdfdoc.open_pdf(plan) as d:
        assert "OFFICE" in pdfdoc.text(d[0])


def test_the_library_importer_and_setup_import_are_free(client, tmp_path):
    r = client.get("/api/library/intake/in_fictional")
    assert r.status_code != 402
    doc = fitz.open()
    doc.new_page(width=612, height=792).insert_text((72, 72), "OVERHEAD 10%")
    doc.save(tmp_path / "old-proposal.pdf")
    with open(tmp_path / "old-proposal.pdf", "rb") as fh:
        r = client.post("/api/company/setup/import", files={"file": ("old-proposal.pdf", fh, "application/pdf")})
    assert r.status_code != 402, r.text


def test_an_export_reads_its_own_output_freely():
    doc = pdfdoc.new_pdf()
    page = doc.new_page(width=200, height=200)
    page.insert_text((20, 40), "PROPOSAL")
    assert "PROPOSAL" in page.get_text()


def test_no_reader_child_starts_without_the_plan_indexer():
    from reading import launch
    with pytest.raises(kentucky_ai.PaidFeatureLocked):
        launch.run_json("grid", "reading.sidecar.model_regions", ("x.pdf", "1"), timeout_s=5)
    with pytest.raises(kentucky_ai.PaidFeatureLocked):
        plan_reading.child_env()


def test_the_index_pass_reads_nothing_and_lists_pages_by_file_name(client, tmp_path, monkeypatch):
    ran = []
    import plan_indexer_client      # the app reads nothing itself: only the Plan Indexer's job could, and it is locked
    monkeypatch.setattr(plan_indexer_client, "STANDIN", lambda *a, **k: ran.append("job"))
    with open(_plan(tmp_path / "upload.pdf"), "rb") as fh:
        r = client.post(f"/api/projects/{client.pid}/upload", files={"files": ("Fictional Set.pdf", fh, "application/pdf")})
    assert r.status_code == 200, r.text                            # uploading a plan is free
    plan_index._build(client.pid)
    assert ran == []
    project_dir = store.PROJECTS_DIR / client.pid
    assert not list((project_dir / "index").glob("pages/*")), "no page was read or stored"
    s = client.get(f"/api/projects/{client.pid}/plan-index").json()
    assert s["state"] == "locked" and s["locked"]["feature"] == "plan_indexer"
    assert s["locked"]["title"] == "Add Plan Indexer"
    assert [(x["sheet_id"], x["title"], x["sheet_no"]) for x in s["sheets"]] == [
        ("Fictional Set.pdf", "Fictional Set p.1", ""), ("Fictional Set.pdf#2", "Fictional Set p.2", "")]
    assert s["graph"] is None and s["legends"] is None
    assert plan_index.is_stale(project_dir, store.get_project(client.pid)) is False   # never re-run while locked


def test_search_and_the_sheet_graph_are_the_free_open_source_readers_when_locked(client, tmp_path):
    # owner 2026-11-24: the merged app loses nothing the open-source app reads for free. Without the Plan Indexer, search
    # and the sheet graph answer from the open-source readers (os_reading.py), never from the index (still paid, below).
    import os_reading
    with open(_plan(tmp_path / "upload.pdf"), "rb") as fh:
        client.post(f"/api/projects/{client.pid}/upload", files={"files": ("set.pdf", fh, "application/pdf")})
    plan_index._build(client.pid)
    r = client.get(f"/api/projects/{client.pid}/canvas/plan-search", params={"q": "OFFICE"})
    assert r.status_code == 200 and r.json()["source"] == os_reading.SOURCE, r.text[:200]
    assert {h["sheet_id"] for h in r.json()["hits"]} == {"set.pdf", "set.pdf#2"}
    r = client.get(f"/api/projects/{client.pid}/sheet-graph")
    assert r.status_code == 200 and r.json()["source"] == os_reading.SOURCE, r.text[:200]
    assert not list((store.PROJECTS_DIR / client.pid / "index").glob("pages/*")), "the index stays unread (paid)"


def test_saved_reading_results_are_locked_too(tmp_path):
    with pytest.raises(kentucky_ai.PaidFeatureLocked):
        plan_index.pages_for(tmp_path, "0" * 64)
    with pytest.raises(kentucky_ai.PaidFeatureLocked):
        plan_index.graph(tmp_path)
    import legend_index
    import scale_reads
    with pytest.raises(kentucky_ai.PaidFeatureLocked):
        legend_index.read(tmp_path)
    assert scale_reads.lookup("p1", "set.pdf") == (False, None)     # a scale read off the sheet's own text is free


def test_with_the_plan_indexer_reading_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(kentucky_ai, "me", lambda force=False: {
        "signed_in": True, "account": {"email": "", "name": "", "company": "", "company_id": "", "can_add_features": False},
        "features": {n: n == "plan_indexer" for n in kentucky_ai.FEATURES}, "teams": None, "error": None})
    plan_reading.forget()
    with pdfdoc.open_pdf(_plan(tmp_path / "set.pdf")) as doc:
        assert "OFFICE" in pdfdoc.text(doc[0])


def test_the_locked_sheet_list_shows_the_scale_the_estimator_set_on_the_canvas(client, tmp_path):
    """Roofing trade check 2026-11-21: a sheet scaled by hand read "Scale not read" in Documents. The person's own
    canvas scale is theirs to see (nothing is read from the plan); an unscaled page still has none."""
    import json
    with open(_plan(tmp_path / "upload.pdf"), "rb") as fh:
        client.post(f"/api/projects/{client.pid}/upload", files={"files": ("Fictional Set.pdf", fh, "application/pdf")})
    canvas = store.PROJECTS_DIR / client.pid / "takeoff_canvas"
    canvas.mkdir(parents=True, exist_ok=True)
    (canvas / "annotations.json").write_text(json.dumps({"sheets": [
        {"sheet_id": "Fictional Set.pdf", "units_per_px": 0.0556, "scale_origin": {"selected_label": "1/8\" = 1'-0\""}},
        {"sheet_id": "Fictional Set.pdf#2"}]}))
    s = client.get(f"/api/projects/{client.pid}/plan-index").json()
    by = {x["sheet_id"]: x["scale"] for x in s["sheets"]}
    # one source (plan_index._hand_scales); a person's own canvas scale is confirmed (Documents marks only suggestions)
    assert by["Fictional Set.pdf"] == {"label": "1/8\" = 1'-0\"", "set_by": "hand", "confirmed": True}
    assert by["Fictional Set.pdf#2"] is None


def test_the_agents_text_tools_and_count_takeoff_answer_without_the_plan_indexer(client, tmp_path, monkeypatch):
    # HVAC demo 2026-11-21 items 3-5: read_sheet_text (sheet-lines), find_text (sheet-text) and count_takeoff answered
    # 402 "Reading your plans is the Plan Indexer" though they only read the PDF's own text. Free now: locked, signed
    # out, the Marketplace closed.
    import config
    monkeypatch.setenv("OTP_MARKETPLACE_OPEN", "0")
    monkeypatch.setattr(config, "AGENT_TOKEN", "agent-secret-for-tests-0123456789")
    with open(_plan(tmp_path / "upload.pdf"), "rb") as fh:
        client.post(f"/api/projects/{client.pid}/upload", files={"files": ("set.pdf", fh, "application/pdf")})
    base = f"/api/projects/{client.pid}/canvas"
    r = client.get(f"{base}/sheet-lines", params={"sheet": "set.pdf#1"})
    assert r.status_code == 200 and "OFFICE" in r.text, r.text[:300]
    r = client.get(f"{base}/sheet-text", params={"sheet": "set.pdf#1", "q": "OFFICE"})
    assert r.status_code == 200 and r.json().get("count", len(r.json().get("hits", []))) >= 1, r.text[:300]
    client.cookies.clear()
    h = {"X-Spline-Agent-Token": "agent-secret-for-tests-0123456789", "X-OTP-Connector": "opentakeoff-mcp/1.0.0"}
    r = client.post(f"{base}/count-takeoff", headers=h, json={"sheet_id": "set.pdf#1", "trade": "plumbing", "marks": [{"mark": "104"}]})
    assert r.status_code != 402, r.text[:300]


def test_the_room_finish_schedule_and_elevation_wall_area_answer_without_the_plan_indexer(client, tmp_path, monkeypatch):
    # FLOOR demo 2026-11-21 items 1-2: both answered 402. The schedule is read from the sheet's own text layer, and
    # elevation_wall_area with regions the agent supplies is pure measuring.
    import config
    monkeypatch.setenv("OTP_MARKETPLACE_OPEN", "0")
    monkeypatch.setattr(config, "AGENT_TOKEN", "agent-secret-for-tests-0123456789")
    with open(_plan(tmp_path / "upload.pdf"), "rb") as fh:
        client.post(f"/api/projects/{client.pid}/upload", files={"files": ("set.pdf", fh, "application/pdf")})
    client.cookies.clear()
    h = {"X-Spline-Agent-Token": "agent-secret-for-tests-0123456789", "X-OTP-Connector": "opentakeoff-mcp/1.0.0"}
    base = f"/api/projects/{client.pid}/canvas"
    r = client.post(f"{base}/room-finish-schedule", headers=h, json={"sheet_id": "set.pdf"})
    assert r.status_code != 402, r.text[:300]
    r = client.post(f"{base}/elevation-wall-area", headers=h, json={"sheet_id": "set.pdf", "condition": "WT-1", "propose": False,
                    "regions": [{"verts_norm": [[0.2, 0.4], [0.5, 0.4], [0.5, 0.6], [0.2, 0.6]], "label": "north"}]})
    assert r.status_code != 402, r.text[:300]


def test_every_page_read_route_answers_locked_and_signed_out(client, tmp_path, monkeypatch):
    # owner 2026-11-21: "If Claude or Codex can do something, then the indexer isn't gated." None of these may answer
    # 402 for the Plan Indexer, signed in or not: they read the sheet's own text and vectors on this computer.
    import config
    monkeypatch.setenv("OTP_MARKETPLACE_OPEN", "0")
    monkeypatch.setattr(config, "AGENT_TOKEN", "agent-secret-for-tests-0123456789")
    with open(_plan(tmp_path / "upload.pdf"), "rb") as fh:
        client.post(f"/api/projects/{client.pid}/upload", files={"files": ("set.pdf", fh, "application/pdf")})
    base = f"/api/projects/{client.pid}/canvas"
    from conftest import put_ann
    assert put_ann(client, {"sheets": [{"sheet_id": "set.pdf", "units_per_px": 1 / 18.0}], "conditions": [], "shapes": []}, client.pid).status_code == 200
    got = {}
    got["sheet-lines"] = client.get(f"{base}/sheet-lines", params={"sheet": "set.pdf"}).status_code
    got["sheet-text"] = client.get(f"{base}/sheet-text", params={"sheet": "set.pdf", "q": "OFFICE"}).status_code
    client.cookies.clear()
    h = {"X-Spline-Agent-Token": "agent-secret-for-tests-0123456789", "X-OTP-Connector": "opentakeoff-mcp/1.0.0"}
    calls = {
        "count-takeoff": {"sheet_id": "set.pdf", "trade": "plumbing", "marks": [{"mark": "104"}]},
        "room-finish-schedule": {"sheet_id": "set.pdf"},
        "doors-windows-takeoff": {"sheet_id": "set.pdf"},
        "elevation-wall-area": {"sheet_id": "set.pdf", "condition": "WT-1", "propose": False,
                                "regions": [{"verts_norm": [[0.2, 0.4], [0.5, 0.4], [0.5, 0.6], [0.2, 0.6]]}]},
        "base-door-openings": {},
        # owner 2026-12-03 (the free reader): the one-call trade takeoffs run on the sheets' own text layer too
        "trade-takeoff": {"trade": "plumbing"},
        "painter-trim-takeoff": {"sheet_id": "set.pdf"},
        "plan-finishes": {},
        "wall-finish-takeoff": {"sheet_id": "set.pdf"},
        "ceiling-takeoff": {"sheet_id": "set.pdf"},
        "roof-takeoff": {"sheet_id": "set.pdf", "pitch_in_12": 6},
    }
    for route, body in calls.items():
        got[route] = client.post(f"{base}/{route}", headers=h, json=body).status_code
    got["systems"] = client.get(f"{base}/systems", headers=h, params={"sheet": "set.pdf"}).status_code
    paid = {r: s for r, s in got.items() if s == 402}
    assert not paid, f"402 for the Plan Indexer on local page reads: {paid} (all: {got})"


def test_base_door_openings_reads_the_door_swings_when_the_indexer_is_locked(client, tmp_path, monkeypatch):
    # owner 2026-11-21: base minus doors works free from the sheet's own door swings (no record, no 402)
    # conftest as pytest loaded it: importing it again as tests.conftest re-ran its module code, which grants plan reading
    # (OTP_PLAN_READING_GRANTED=1) and unlocked this locked test (platform e2e 2026-11-24, O8)
    from conftest import put_ann
    with open(_plan(tmp_path / "upload.pdf"), "rb") as fh:
        client.post(f"/api/projects/{client.pid}/upload", files={"files": ("set.pdf", fh, "application/pdf")})
    ring = [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3], [0.1, 0.1]]
    assert put_ann(client, {"sheets": [{"sheet_id": "set.pdf", "units_per_px": 1 / 18.0}],
                            "conditions": [{"id": "c-base", "finish_tag": "RB-1", "flooring_type": "base", "measure_kind": "linear"}],
                            "shapes": [{"id": "s1", "sheet_id": "set.pdf", "condition_id": "c-base", "measure_role": "linear",
                                        "verts_norm": ring}]}, client.pid).status_code == 200
    asked = []
    monkeypatch.setattr(main, "_swing_openings", lambda pid, sheet, floors: asked.append(floors[0]["id"]) or
                        {floors[0]["id"]: [{"mark": "door 1 (swing)", "w_ft": 3.0}]})
    r = client.post(f"/api/projects/{client.pid}/canvas/base-door-openings", json={})
    assert r.status_code == 200, r.text
    out = r.json()
    assert asked == ["s1"] and out["openings_lf"] == 3.0 and out["results"][0]["deducted"]


def test_the_room_schedule_tools_fall_back_quietly_when_the_index_is_locked(monkeypatch, caplog):
    """Platform e2e 2026-11-24 (O9): the expected PaidFeatureLocked logged a full traceback at WARNING each time."""
    import logging

    def locked(_project_dir):
        raise kentucky_ai.PaidFeatureLocked("plan_indexer", signed_in=False)
    monkeypatch.setattr(plan_index, "graph", locked)
    with caplog.at_level(logging.INFO):
        assert main._indexed_room_graph("p1") is None
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING or r.exc_info]
