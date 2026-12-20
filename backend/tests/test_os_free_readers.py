"""Free plan reading (owner decision 2026-11-24): the merged app loses nothing the open-source OpenTakeoff app does.

Without the Plan Indexer, what the open-source app reads for free is read here by the open-source code itself
(os_reading.py over frontend/src/lib/os, run by mcp/scripts/os_read_cli.mjs): set-wide search, sheet numbers, the printed
scale, the sheet graph with find_schedule and resolve_tag, and every drawn door swing. With the Plan Indexer the same
routes answer from it, exactly as before. Fictional sheets only."""
import shutil
from pathlib import Path

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import kentucky_ai
import main
import os_reading
import plan_index
import plan_reading
import store

FIXTURES = Path(__file__).resolve().parent / "fixtures"
AGENT = "agent-secret-for-tests-0123456789"


def _account(monkeypatch, indexer: bool):
    monkeypatch.setattr(kentucky_ai, "me", lambda force=False: {
        "signed_in": indexer, "account": None, "features": {n: indexer and n == "plan_indexer" for n in kentucky_ai.FEATURES},
        "teams": None, "error": None})
    plan_reading.forget()


def _plan(path: Path) -> Path:
    """A fictional floor plan: title block A-101 with its scale note, two named rooms and one door swing."""
    doc = fitz.open()
    p = doc.new_page(width=1224, height=792)
    p.insert_text((1080, 760), "A-101", fontsize=18)
    p.insert_text((1000, 735), 'SCALE: 1/4" = 1\'-0"', fontsize=8)
    p.insert_text((200, 300), "OFFICE", fontsize=8)
    p.insert_text((205, 312), "101", fontsize=8)
    p.insert_text((500, 300), "LOBBY", fontsize=8)
    p.insert_text((505, 312), "102", fontsize=8)
    p.insert_text((200, 600), "SEE 3/A-601 FOR FINISHES", fontsize=8)
    # a 3'-0" door at 1/4" = 1'-0" (18 pt per foot): leaf 54 pt, quarter-circle swing, wall on both sides
    hx, hy, r, k = 400.0, 400.0, 54.0, 0.5523
    for y in (hy, hy + 6):
        p.draw_line((250, y), (hx, y), width=1.2)
        p.draw_line((hx + r, y), (hx + r + 150, y), width=1.2)
    p.draw_line((hx, hy), (hx, hy + 6), width=1.2)
    p.draw_line((hx + r, hy), (hx + r, hy + 6), width=1.2)
    p.draw_line((hx, hy), (hx, hy - r), width=0.6)
    p.draw_bezier((hx, hy - r), (hx + k * r, hy - r), (hx + r, hy - k * r), (hx + r, hy), width=0.4)
    doc.save(path)
    return path


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("OTP_MARKETPLACE_OPEN", "0")
    import config
    monkeypatch.setattr(config, "AGENT_TOKEN", AGENT)
    c = TestClient(main.app)
    c.pid = store.create_project("Free reading", "", "", "")["id"]
    for name, src in (("plan.pdf", _plan(tmp_path / "plan-src.pdf")), ("schedule.pdf", FIXTURES / "synthetic-schedule.pdf")):
        with open(src, "rb") as fh:
            r = c.post(f"/api/projects/{c.pid}/upload", files={"files": (name, fh, "application/pdf")})
        assert r.status_code == 200, r.text
    return c


def _agent(c):
    c.cookies.clear()
    return {"X-Spline-Agent-Token": AGENT, "X-OTP-Connector": "opentakeoff-mcp/1.0.0"}


# ── no Plan Indexer: the open-source readers answer ──────────────────────────────────────────────────────────────────
@pytest.mark.plan_reading_locked
def test_set_search_is_free_without_the_plan_indexer(client, monkeypatch):
    _account(monkeypatch, False)
    r = client.get(f"/api/projects/{client.pid}/canvas/plan-search", params={"q": "CPT-1"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["source"] == os_reading.SOURCE
    assert [h["sheet_id"] for h in out["hits"]] == ["schedule.pdf"] and out["hits"][0]["text"] == "CPT-1"
    assert all(0 <= v <= 1 for v in out["hits"][0]["bbox_norm"])
    r = client.get(f"/api/projects/{client.pid}/canvas/plan-search", params={"q": "office"})
    assert {h["sheet_id"] for h in r.json()["hits"]} == {"plan.pdf", "schedule.pdf"}
    # the agent's search_drawings route too
    r = client.get(f"/api/projects/{client.pid}/canvas/plan-search", params={"q": "LOBBY", "drawings_only": True}, headers=_agent(client))
    assert r.status_code == 200 and r.json()["count"] >= 1, r.text


@pytest.mark.plan_reading_locked
def test_sheet_numbers_and_printed_scale_are_free_without_the_plan_indexer(client, monkeypatch):
    _account(monkeypatch, False)
    os_reading.pages(client.pid)            # the background read the summary starts, done here
    s = client.get(f"/api/projects/{client.pid}/plan-index").json()
    assert s["state"] == "locked" and s["locked"]["feature"] == "plan_indexer"     # the indexing service stays paid
    assert s["free_reading"]["source"] == os_reading.SOURCE
    by = {x["sheet_id"]: x for x in s["sheets"]}
    assert by["plan.pdf"]["sheet_no"] == "A-101" and by["schedule.pdf"]["sheet_no"] == "A-601"
    assert by["plan.pdf"]["scale"]["label"] == '1/4" = 1\'-0"' and by["plan.pdf"]["scale"]["set_by"] == "printed"
    assert by["plan.pdf"]["title"] == "plan p.1"            # titles are not read by the open-source reader
    r = client.get(f"/api/projects/{client.pid}/canvas/plan-scale", params={"sheet_id": "plan.pdf"})
    assert r.status_code == 200 and r.json()["suggestion"]["label"] == '1/4" = 1\'-0"', r.text
    assert r.json()["suggestion"]["source"] == os_reading.SOURCE
    r = client.get(f"/api/projects/{client.pid}/reading/name-sheets", headers=_agent(client))
    assert r.status_code == 200, r.text
    assert {x["sheet"]: x["number"] for x in r.json()["sheets"]} == {"plan.pdf": "A-101", "schedule.pdf": "A-601"}


@pytest.mark.plan_reading_locked
def test_sheet_graph_find_schedule_and_resolve_tag_are_free_without_the_plan_indexer(client, monkeypatch):
    _account(monkeypatch, False)
    h = _agent(client)
    r = client.get(f"/api/projects/{client.pid}/sheet-graph", headers=h)
    assert r.status_code == 200, r.text
    g = r.json()
    assert g["state"] == "ready" and g["summary"]["available"] and g["summary"]["tables_by_kind"] == {"room-finish": 1}
    assert g["tables"][0]["sheet"] == "schedule.pdf" and g["tables"][0]["rows"] == 3
    rooms = client.get(f"/api/projects/{client.pid}/sheet-graph", params={"part": "rooms"}, headers=h).json()["items"]
    assert {(x["tag"], x["name"], x["sheet"]) for x in rooms} >= {("101", "OFFICE", "plan.pdf"), ("102", "LOBBY", "plan.pdf")}
    assert all(0 <= v <= 1 for x in rooms for v in x["bbox"])                       # page fractions, as the app's graph
    r = client.get(f"/api/projects/{client.pid}/reading/find-schedule", params={"kind": "room finish"}, headers=h)
    assert r.status_code == 200, r.text
    assert [(x["kind"], x["sheet"], x["rows"], x["sheet_no"]) for x in r.json()["schedules"]] == [("room-finish", "schedule.pdf", 3, "A-601")]
    r = client.get(f"/api/projects/{client.pid}/resolve-tag", params={"tag": "101"}, headers=h)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "resolved" and out["source"] == os_reading.SOURCE
    assert {f["surface"]: f["code"] for f in out["finishes"]} == {"FLOOR": "CPT-1", "BASE": "RB-1"}
    assert out["room"]["sheet"] == "plan.pdf" and all(f["source"]["sheet"] == "schedule.pdf" for f in out["finishes"])
    r = client.get(f"/api/projects/{client.pid}/resolve-tag", params={"tag": "999"}, headers=h)
    assert r.json()["status"] == "unresolved" and r.json()["reason"]                # refusal over guessing


@pytest.mark.plan_reading_locked
def test_the_open_source_door_reader_and_scale_read_the_open_source_demo_plan_free(client, monkeypatch):
    """Parity with the open-source app on its own bundled demo plan (demo/sample-finish-plan.pdf, a publicly bid VA
    set): its tests pin 81 door swings, 2 pairs, read at the drawing's 1/8" scale, and the scale note auto-detects."""
    demo = FIXTURES / "os" / "sample-finish-plan.pdf"
    if not demo.exists():       # a real plan set (public, from the open-source repo): private repository only
        pytest.skip("the open-source demo plan: private repository only")
    _account(monkeypatch, False)
    with open(demo, "rb") as fh:
        assert client.post(f"/api/projects/{client.pid}/upload", files={"files": ("demo.pdf", fh, "application/pdf")}).status_code == 200
    h = _agent(client)
    r = client.get(f"/api/projects/{client.pid}/canvas/drawn-doors", params={"sheet": "demo.pdf"}, headers=h)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["source"] == os_reading.SOURCE and out["scale_source"] == "arcs"
    assert out["count"] == 81 and "committed" not in out and out["saved"] is False and sum(1 for d in out["doors"] if d["pair"]) == 2
    assert abs(1 / out["ft_per_pdf_point"] - 9) < 0.1 and abs(out["scale"]["units_per_px"] * 2 - out["ft_per_pdf_point"]) < 1e-5                                            # 9 pt per foot
    assert all(0 <= v <= 1 for d in out["doors"] for v in d["bbox_norm"]) and all(d["width_ft"] for d in out["doors"])
    r = client.get(f"/api/projects/{client.pid}/canvas/plan-scale", params={"sheet_id": "demo.pdf"}, headers=h)
    assert (r.json()["suggestion"] or {}).get("label") == '1/8" = 1\'-0"', r.text


@pytest.mark.plan_reading_locked
def test_the_mcp_reading_tools_answer_free_through_the_tool_registry(client, monkeypatch):
    """The app's MCP tools (agent_tools.TOOLS, the MCP server's catalog) run end to end without the Plan Indexer:
    the open-source MCP's free reading tools read_sheet_text, find_text, sheet_graph, resolve_tag, find_schedule and
    the detected scale, plus search and the drawn doors."""
    import agent_tools
    from agent_runtime.transport import backend_transport
    _account(monkeypatch, False)
    app = TestClient(main.app)

    class InProcess:
        def __init__(self, **_kw):
            pass

        def __enter__(self):
            return app

        def __exit__(self, *exc):
            return False

    def call(name, args):
        with backend_transport(InProcess):
            out = agent_tools.run_tool(client.pid, name, args, "http://testserver", AGENT)
        assert not out.get("is_error"), (name, out)
        return out["json"]

    assert "OFFICE" in str(call("read_sheet_text", {"sheet_id": "plan.pdf"}))
    assert call("find_text", {"sheet_id": "plan.pdf", "q": "LOBBY"}).get("count", 0) >= 1
    assert call("search_drawings", {"q": "CPT-1"})["count"] >= 1
    assert "room-finish" in str(call("get_sheet_graph", {}))
    assert call("resolve_tag", {"tag": "102"})["status"] == "resolved"
    assert "room-finish" in str(call("find_schedule", {"kind": "room finish"}))
    assert call("read_printed_scale", {"sheet_id": "plan.pdf"})["suggestion"]["label"] == '1/4" = 1\'-0"'
    assert "doors" in call("read_drawn_doors", {"sheet_id": "plan.pdf"})


def test_the_free_path_reads_no_plan_indexer_code():
    """The free readers are the open-source code only: nothing of the Plan Indexer stand-in, the private readers, the
    project record or the spec books is imported or run by them."""
    src = (Path(os_reading.__file__)).read_text()
    cli = (Path(os_reading.__file__).resolve().parent.parent / "mcp" / "scripts" / "os_read_cli.mjs").read_text()
    for banned in ("indexer_standin", "project_record", "specifications.tool", "plan_indexer_client", "reading.sidecar",
                   "legend_index", "sheet_index", "scale_reads", "door_detect"):
        assert banned not in src.replace("specifications.roles", ""), banned
    for line in cli.splitlines():
        if "import(" in line or line.startswith("import "):
            assert "frontend/src/lib/reading" not in line and "indexer_standin" not in line, line
    assert 'path.resolve(here, "../../frontend/src/lib/os")' in cli
    os_dir = Path(os_reading.__file__).resolve().parent.parent / "frontend" / "src" / "lib" / "os"
    upstream = Path("/home/user/osmain/web/src/lib")
    if upstream.is_dir():                                   # verbatim copies of the open-source files
        for f in os_dir.rglob("*.[jt]s"):
            assert f.read_bytes() == (upstream / f.relative_to(os_dir)).read_bytes(), f


# ── with the Plan Indexer: unchanged, it answers ─────────────────────────────────────────────────────────────────────
def test_with_the_plan_indexer_the_routes_answer_from_it_as_before(client, monkeypatch):
    _account(monkeypatch, True)
    # the Plan Indexer answered this set (its fictional plans have no recorded job: an unanswered start is now the set's
    # failure, which the free readers answer, test_plan_index_start_fails)
    import time
    import plan_indexer_client as pic
    d = store.PROJECTS_DIR / client.pid
    for _ in range(200):                     # the upload's own pass has finished: it writes the ledger too
        if not plan_index.running(client.pid):
            break
        time.sleep(0.05)
    live = [f for f in plan_index.plan_files(d, store.get_project(client.pid)) if not f.get("superseded_by")]
    led = pic.ledger(d)
    led["sets"] = {pic.set_key(live): {"state": "ready", "uid": "job_fictional", "at": 1.0}}
    pic._save_ledger(d, led)
    monkeypatch.setattr(plan_index, "schedule", lambda *a, **k: False)
    ran = []
    monkeypatch.setattr(os_reading, "run", lambda *a, **k: ran.append(a[0]) or {})
    import plan_search
    monkeypatch.setattr(plan_search, "search_plan_set", lambda *a, **k: {"q": "x", "hits": [], "count": 0, "from": "indexer"})
    r = client.get(f"/api/projects/{client.pid}/canvas/plan-search", params={"q": "CPT-1"})
    assert r.status_code == 200 and r.json().get("from") == "indexer", r.text
    monkeypatch.setattr(plan_index, "graph", lambda d: None)
    r = client.get(f"/api/projects/{client.pid}/sheet-graph")
    assert r.status_code == 200 and r.json().get("source") != os_reading.SOURCE, r.text
    s = client.get(f"/api/projects/{client.pid}/plan-index").json()
    assert s["state"] != "locked" and "free_reading" not in s
    r = client.get(f"/api/projects/{client.pid}/canvas/plan-scale", params={"sheet_id": "plan.pdf"})
    assert r.status_code == 200 and r.json().get("source") != os_reading.SOURCE
    assert ran == [], f"the free readers ran with the Plan Indexer on: {ran}"
    assert os_reading.use() is False


def _materials(path: Path) -> Path:
    """A fictional finish/material schedule sheet (A-602): CODE / MATERIAL / MANUFACTURER / COLOR, three rows."""
    doc = fitz.open()
    p = doc.new_page(width=1224, height=792)
    p.insert_text((60, 60), "FINISH SCHEDULE", fontsize=12)
    for x, h in ((60, "CODE"), (160, "MATERIAL"), (360, "MANUFACTURER"), (560, "COLOR")):
        p.insert_text((x, 100), h, fontsize=9)
    for y, row in ((130, ("CPT-1", "CARPET TILE", "ACME FLOORS", "GREY")), (155, ("LVT-1", "LUXURY VINYL TILE", "ACME FLOORS", "OAK")),
                   (180, ("RB-1", "RUBBER BASE", "ACME BASE", "BLACK"))):
        for x, v in zip((60, 160, 360, 560), row):
            p.insert_text((x, y), v, fontsize=9)
    p.insert_text((1080, 760), "A-602", fontsize=18)
    doc.save(path)
    return path


@pytest.mark.plan_reading_locked
def test_import_from_schedule_reads_the_box_with_the_open_source_reader_free(client, monkeypatch):
    """Import from schedule (the marquee) runs the open-source schedule reader with OpenTakeoff #527 (each code's
    "on the plans?") and #529 (glued headers, key cells): rows and the set's search index, free."""
    _account(monkeypatch, False)
    with open(_materials(Path(str(store.PROJECTS_DIR)) / "materials-src.pdf"), "rb") as fh:
        assert client.post(f"/api/projects/{client.pid}/upload", files={"files": ("materials.pdf", fh, "application/pdf")}).status_code == 200
    r = client.post(f"/api/projects/{client.pid}/canvas/schedule-import",
                    json={"sheet_id": "materials.pdf", "crop": {"x0": 0.03, "y0": 0.06, "x1": 0.6, "y1": 0.26}})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["source"] == os_reading.SOURCE and out["route"]["kind"] == "rows", out["route"]
    rows = {row["finish_tag"]: row for row in out["route"]["rows"]}
    assert set(rows) == {"CPT-1", "LVT-1", "RB-1"}, list(rows)
    assert rows["CPT-1"]["manufacturer"] == "ACME FLOORS" and rows["LVT-1"]["spec_color"] == "OAK"
    ps = out["plan_set"]
    assert ps["sourceKey"] == "materials.pdf" and set(ps["keys"]) == {"plan.pdf", "schedule.pdf", "materials.pdf"}
    assert ps["boxTerms"].get("CPT-1", 0) >= 1
    by = {ix["key"]: ix for ix in ps["indexes"]}
    assert by["schedule.pdf"]["terms"].get("CPT-1", 0) >= 1 and "spans" not in by["plan.pdf"]   # CPT-1 is on the room schedule
    # the room finish schedule is not a finish/material schedule: the canvas goes on to its own room-finish read
    r = client.post(f"/api/projects/{client.pid}/canvas/schedule-import",
                    json={"sheet_id": "schedule.pdf", "crop": {"x0": 0, "y0": 0, "x1": 1, "y1": 0.4}})
    assert r.status_code == 200 and r.json()["route"]["kind"] != "rows", r.text
    assert isinstance(by["plan.pdf"]["pictures"], list)          # measured: a vector sheet with no picture is checked
    r = client.post(f"/api/projects/{client.pid}/canvas/schedule-import",
                    json={"sheet_id": "plan.pdf", "crop": {"x0": 0.9, "y0": 0.0, "x1": 1, "y1": 0.05}})
    assert r.status_code == 200 and r.json()["route"]["kind"] in ("ocr", "message"), r.text   # nothing there: no rows
    assert client.post(f"/api/projects/{client.pid}/canvas/schedule-import",
                       json={"sheet_id": "nope.pdf", "crop": {"x0": 0, "y0": 0, "x1": 1, "y1": 1}}).status_code == 404
    assert client.post(f"/api/projects/{client.pid}/canvas/schedule-import",
                       json={"sheet_id": "plan.pdf", "crop": {"x0": 0}}).status_code == 400


@pytest.mark.plan_reading_locked
def test_page_text_find_text_and_one_click_are_free_without_the_plan_indexer(client, monkeypatch):
    """The open-source MCP's read_sheet_text, find_text and one_click (OS parity, docs/MCP_PARITY.md): the page's own
    text layer and the open-source vector flood, free. The demo plan's four rooms trace to their wall faces."""
    _account(monkeypatch, False)
    with open(FIXTURES / "os" / "sample-plan.pdf", "rb") as fh:
        assert client.post(f"/api/projects/{client.pid}/upload", files={"files": ("sample-plan.pdf", fh, "application/pdf")}).status_code == 200
    h = _agent(client)
    r = client.get(f"/api/projects/{client.pid}/canvas/sheet-text", params={"sheet": "plan.pdf", "q": "office"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["source"] == os_reading.SOURCE and [x["text"] for x in r.json()["hits"]] == ["OFFICE"]
    r = client.get(f"/api/projects/{client.pid}/canvas/sheet-lines", params={"sheet": "plan.pdf"}, headers=h)
    assert r.status_code == 200, r.text
    lines = [x["text"] for x in r.json()["lines"]]
    assert "A-101" in lines and any("LOBBY" in x for x in lines), lines
    r = client.get(f"/api/projects/{client.pid}/canvas/sheet-lines", params={"sheet": "plan.pdf", "q": "see 3/a-601", "y1": 0.9}, headers=h)
    assert [x["text"] for x in r.json()["lines"]] == ["SEE 3/A-601 FOR FINISHES"]
    seeds = [[600 / 2448, 464 / 1584], [600 / 2448, 1084 / 1584], [1600 / 2448, 464 / 1584], [1640 / 2448, 1084 / 1584]]
    r = client.post(f"/api/projects/{client.pid}/canvas/agent-one-click", json={"sheet_id": "sample-plan.pdf", "seeds_norm": seeds}, headers=h)
    assert r.status_code == 200, r.text
    rings = r.json()["results"]
    assert [x["status"] for x in rings] == ["ok"] * 4
    for x in rings:   # each room is 980 × 580 px between the wall centre lines (sample-plan.pdf), corners snapped to them
        xs, ys = [p[0] * 2448 for p in x["verts_norm"]], [p[1] * 1584 for p in x["verts_norm"]]
        assert abs(max(xs) - min(xs) - 980) <= 2 and abs(max(ys) - min(ys) - 580) <= 2, x
    assert "area_sf" not in rings[0] and r.json()["warning"]   # no scale yet: rings only


def test_an_agent_edits_an_annotation_s_text_only(client, monkeypatch):
    """edit_annotation (OS parity): the text changes, nothing else; an RFI-linked note is the estimator's register."""
    h = _agent(client)
    client.post(f"/api/projects/{client.pid}/canvas/agent-open-sheet", json={"sheet_id": "plan.pdf"}, headers=h)
    r = client.post(f"/api/projects/{client.pid}/canvas/agent-markups", json={"sheet_id": "plan.pdf", "type": "text", "text": "check base", "at": [0.2, 0.2]}, headers=h)
    assert r.status_code == 200, r.text
    mid = r.json()["id"]
    r = client.post(f"/api/projects/{client.pid}/canvas/agent-markups/edit", json={"annotation_id": mid, "text": "check base at doors"}, headers=h)
    assert r.status_code == 200 and r.json()["was"] == "check base", r.text
    m = next(x for x in main._read_annotations(client.pid)["markups"] if x["id"] == mid)
    assert m["text"] == "check base at doors" and m["at"] == [0.2, 0.2] and m["type"] == "text"
    ann = main._read_annotations(client.pid)
    next(x for x in ann["markups"] if x["id"] == mid)["rfi_id"] = "RFI-1"
    main._write_annotations(client.pid, ann)
    assert client.post(f"/api/projects/{client.pid}/canvas/agent-markups/edit", json={"annotation_id": mid, "text": "x"}, headers=h).status_code == 409
    assert client.post(f"/api/projects/{client.pid}/canvas/agent-markups/edit", json={"annotation_id": "nope", "text": "x"}, headers=h).status_code == 404


@pytest.mark.plan_reading_locked
def test_page_text_and_find_text_are_free_with_no_plan_indexer_read(client, monkeypatch):
    """read_sheet_text and find_text answer from the open-source reader without the Plan Indexer, and never ask it (platform
    e2e 2026-11-24: both answered 402 against the live platform; the suite's served-answers stand-in hid it)."""
    import served_reading

    def no_indexer(*_a, **_k):
        raise AssertionError("asked the Plan Indexer while the account has none")
    monkeypatch.setattr(served_reading, "STANDIN", no_indexer)
    _account(monkeypatch, False)
    r = client.get(f"/api/projects/{client.pid}/canvas/sheet-text", params={"sheet": "plan.pdf", "q": "lobby"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["source"] == os_reading.SOURCE and out["count"] == 1 and out["hits"][0]["text"] == "LOBBY"
    r = client.get(f"/api/projects/{client.pid}/canvas/sheet-lines", params={"sheet": "plan.pdf"})
    assert r.status_code == 200, r.text
    texts = [ln["text"] for ln in r.json()["lines"]]
    assert "OFFICE" in texts and "A-101" in texts and all(0 <= v <= 1 for ln in r.json()["lines"] for v in ln["bbox"])
    r = client.get(f"/api/projects/{client.pid}/canvas/sheet-lines", params={"sheet": "plan.pdf", "q": "lob", "x1": 0.6})
    assert [ln["text"] for ln in r.json()["lines"]] == ["LOBBY"]
    r = client.get(f"/api/projects/{client.pid}/canvas/sheet-lines", params={"sheet": "plan.pdf", "x0": 0.7})
    assert "OFFICE" not in [ln["text"] for ln in r.json()["lines"]]


def test_walls_and_drawn_doors_are_not_read_off_a_reflected_ceiling_plan(client, monkeypatch, tmp_path):
    # review 2026-12-03 (Taunton Woods): framing_takeoff read 43 of 65 wall runs off the RCPs, read_drawn_doors counted
    # doors there too. A sheet whose every plan is a ceiling plan says so; the floor plan is read as before.
    import plan_views
    _account(monkeypatch, False)
    doc = fitz.open()
    p = doc.new_page(width=1224, height=792)
    p.draw_rect(fitz.Rect(100, 100, 800, 600))
    p.insert_text((120, 640), "A1", fontsize=14)
    p.insert_text((160, 640), "FIRST FLOOR REFLECTED CEILING PLAN", fontsize=14)
    p.insert_text((160, 656), 'SCALE: 1/4" = 1\'-0"', fontsize=8)
    for i in range(12):                                  # the small print a sheet carries (notes, room names)
        p.insert_text((200, 150 + 30 * i), "ACT-1 GYP BD CEILING AT 9'-0\" AFF", fontsize=6)
    doc.save(tmp_path / "rcp-src.pdf")
    with open(tmp_path / "rcp-src.pdf", "rb") as fh:
        assert client.post(f"/api/projects/{client.pid}/upload", files={"files": ("rcp.pdf", fh, "application/pdf")}).status_code == 200
    r = client.get(f"/api/projects/{client.pid}/canvas/drawn-doors", params={"sheet": "rcp.pdf"}, headers=_agent(client))
    assert r.status_code == 422 and "reflected ceiling plan" in r.text and "floor plan" in r.text, r.text
    assert main._ceiling_plan_refusal(client.pid, "rcp.pdf", "walls").startswith("rcp.pdf is a reflected ceiling plan")
    assert main._ceiling_plan_refusal(client.pid, "plan.pdf", "walls") == ""
    # a sheet with a floor plan beside its RCP is a floor plan sheet: the main-plan boxes keep the reading to it
    assert not plan_views.ceiling_plans_only([{"kind": "plan", "title": "REFLECTED CEILING PLAN"},
                                              {"kind": "plan", "title": "GROUND FLOOR PLAN"}])


def test_read_drawn_doors_names_its_scale_in_the_sheet_scales_unit_and_claims_no_save(monkeypatch):
    """Review 2026-12-03: the reply said fpp 0.0556 beside the sheet's units_per_px 0.0278 and "committed": 26 on a
    read-only tool. The reader's feet per PDF point is 2 x the canvas units_per_px (2 canvas px per point); both are
    reported, labelled, and widths use the sheet's own scale when it is set. Nothing claims to be committed."""
    seen = {}

    def fake_run(mode, job, timeout_s=None):
        seen.update(job)
        # one 3'-0" door at 1/4" = 1'-0" (18 pt per foot): jambs 54 pt apart
        return {"page_pt": [1224, 792], "fpp": job.get("fpp"), "scaleSource": "given", "arcs": 1, "committed": 1, "withheld": 0,
                "doors": [{"box": [100, 100, 154, 154], "jambLine": [[100, 100], [154, 100]], "confidence": 1}]}
    monkeypatch.setattr(os_reading, "files", lambda pid: [{"name": "plan.pdf", "path": "/nowhere/plan.pdf"}])
    monkeypatch.setattr(os_reading, "run", fake_run)
    upp = 1 / 36                                   # the sheet's stored scale: feet per canvas px at 1/4"
    out = os_reading.doors("p1", "plan.pdf#1", upp * 2.0)
    assert abs(seen["fpp"] - 1 / 18) < 1e-9
    assert out["scale"]["units_per_px"] == round(upp, 6) and out["ft_per_pdf_point"] == round(1 / 18, 6)
    assert out["scale"]["from"] == "the sheet's scale"
    assert out["doors"][0]["width_ft"] == 3.0
    assert "committed" not in out and "fpp" not in out and out["saved"] is False


def test_an_rcp_sheet_named_only_in_its_title_block_and_file_is_not_framed(client, monkeypatch, tmp_path):
    # review 2026-12-03 (Taunton A104C): the RCP was framed at 2,264 LF because its view titles did not say RCP (a KEY PLAN
    # in the title block, an unlabelled unit drawing). The sheet's own name (title block, one-page file name) says it;
    # framing_takeoff refuses before any scale read, Decision or write, propose:false included.
    import plan_views
    _account(monkeypatch, False)
    doc = fitz.open()
    p = doc.new_page(width=1224, height=792)
    p.draw_rect(fitz.Rect(100, 100, 800, 600))
    p.insert_text((120, 640), "1", fontsize=14)
    p.insert_text((160, 640), "KEY PLAN", fontsize=14)             # left of the title block: read as a plan view
    p.insert_text((1110, 700), "REFLECTED CEILING PLAN", fontsize=8)  # the title block's sheet name
    for i in range(12):
        p.insert_text((200, 150 + 30 * i), "ACT-1 GYP BD CEILING AT 9'-0\" AFF", fontsize=6)
    doc.save(tmp_path / "rcp2-src.pdf")
    name = "A104C-BUILDING-C-FIRST-FLOOR-RCP-Rev.1.pdf"
    with open(tmp_path / "rcp2-src.pdf", "rb") as fh:
        assert client.post(f"/api/projects/{client.pid}/upload", files={"files": (name, fh, "application/pdf")}).status_code == 200
    assert main._ceiling_plan_refusal(client.pid, name, "walls").startswith(f"{name} is a reflected ceiling plan")

    async def no_decisions(*a, **k):
        raise AssertionError("a refused framing run raised a Decision")
    monkeypatch.setattr(main, "_raise_framing_decisions", no_decisions)
    r = client.post(f"/api/projects/{client.pid}/canvas/framing-takeoff", json={"sheet_id": name, "propose": False},
                    headers=_agent(client))
    assert r.status_code == 422 and "reflected ceiling plan" in r.text, r.text
    # a floor plan sheet whose title block also names the RCP (FLOOR PLAN AND RCP) is still a floor plan sheet
    assert not plan_views.ceiling_plans_only([], ("FLOOR PLAN AND REFLECTED CEILING PLAN",))
    assert plan_views.ceiling_plans_only([{"kind": "plan", "title": "KEY PLAN"}], ("FIRST FLOOR REFLECTED CEILING PLAN",))
    assert not plan_views.ceiling_plans_only([{"kind": "plan", "title": "FIRST FLOOR PLAN"}], ("REFLECTED CEILING PLAN",))
    assert main._ceiling_plan_refusal(client.pid, "plan.pdf", "walls") == ""


def _taunton_rcp_page(path, lines):
    """One 36x24 sheet with a drawn plan, the given texts placed where a sheet prints them, and a title block strip."""
    doc = fitz.open()
    p = doc.new_page(width=2592, height=1728)
    p.draw_rect(fitz.Rect(150, 150, 2000, 1400))
    for i in range(12):
        p.insert_text((300, 250 + 40 * i), "ACT-1 GYP BD CEILING AT 9'-0\" AFF", fontsize=8)
    for (x, y), text, size in lines:
        p.insert_text((x, y), text, fontsize=size)
    doc.save(path)


@pytest.mark.parametrize("name, lines", [
    # Michael 2026-12-03, Taunton Woods Bldg C as printed: A104C's view title says RCP; the file name never does
    ("A104C-FIRST-FLOOR-REFLECTED-CEILING-PLAN-Rev.1.pdf",
     [((200, 1460), "1", 16), ((240, 1460), "GROUND LEVEL RCP", 16), ((2100, 300), "RCP LEGEND", 10),
      ((2100, 900), "REFLECTED", 10), ((2380, 1500), "CEILING PLAN", 10)]),
    # A105C: RCP only in the legend heading, no "... RCP" view title, the file name says REFLECTED-CEILING-PLAN
    ("A105C-SECOND-AND-THIRD-FLOOR-REFLECTED-CEILING-PLAN-Rev.1.pdf",
     [((2100, 300), "RCP LEGEND", 10), ((2100, 700), "REFLECTED CEILING GENERAL NOTES", 10),
      ((2380, 1500), "CEILING PLAN", 10)]),
])
def test_taunton_rcp_sheets_are_not_framed_as_one_page_files_or_inside_a_set(client, monkeypatch, tmp_path, name, lines):
    import plan_views
    _account(monkeypatch, False)
    _taunton_rcp_page(tmp_path / "src.pdf", lines)
    with open(tmp_path / "src.pdf", "rb") as fh:
        assert client.post(f"/api/projects/{client.pid}/upload", files={"files": (name, fh, "application/pdf")}).status_code == 200
    assert main._ceiling_plan_refusal(client.pid, name, "walls").startswith(f"{name} is a reflected ceiling plan")
    # the same sheet as page 2 of a combined set: no file name to go on, only what the sheet prints
    doc = fitz.open()
    doc.new_page(width=2592, height=1728).insert_text((2380, 1500), "FIRST FLOOR PLAN", fontsize=10)
    doc.insert_pdf(fitz.open(tmp_path / "src.pdf"))
    doc.save(tmp_path / "set.pdf")
    with open(tmp_path / "set.pdf", "rb") as fh:
        assert client.post(f"/api/projects/{client.pid}/upload", files={"files": ("Taunton-set.pdf", fh, "application/pdf")}).status_code == 200
    assert main._ceiling_plan_refusal(client.pid, "Taunton-set.pdf#2", "walls").startswith("Taunton-set.pdf#2 is a reflected ceiling plan")
    assert main._ceiling_plan_refusal(client.pid, "Taunton-set.pdf#1", "walls") == ""
    assert plan_views.ceiling_plans_only([], ("A105C SECOND AND THIRD FLOOR REFLECTED CEILING",))
