"""Revisions P0 — addenda as records, page-level lineage by sheet number,
baseline snapshots (no Claude, no network).

Contract pinned here:
- the server reads a page's sheet number off its title block (port of the
  canvas's extractSheetNumber, glyph runs re-joined), and REFUSES a
  sheet-number-shaped token too small to be one (AU p9's legend tag CPT-3);
- an addendum page links to the prior page with the same sheet number only when
  exactly one live prior page carries it AND the pair is corroborated (page size
  or title); duplicates on either side are AMBIGUOUS and never linked; every
  auto-link starts confirmed:false; a document-size page with no number is the
  narrative, not an unread drawing;
- recording an addendum banks a "Before <label>" snapshot of the stored takeoff
  and acknowledges it on the proposal; marking the bid submitted banks an
  "As submitted" snapshot — both carry exactly the canvas revision keys;
- a person's link/confirm lands confirmed:true; an agent's link lands
  confirmed:false and an agent cannot confirm; a page already superseded
  cannot be superseded twice; rematch keeps decided rows;
- nothing moves a quantity: the annotations doc is byte-identical after an
  addendum is recorded and linked.

The PDFs here are built in-test with PyMuPDF (the test_sheet_image pattern) —
the real-sheet proof (Regal ADD1, AU Common Space) is the eval in
backend/evals/run_addendum_match.py against a LOCAL workspace copy.
"""
import json

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import config
import main
import sheet_index
import store

TOKEN = "test-agent-token"
AGENT = {"X-Spline-Agent-Token": TOKEN}


def _agent():
    """The MCP agent: token header and no human session (a cookie would win)."""
    c = TestClient(main.app)
    c.cookies.clear()
    c.headers.update(AGENT)
    return c


W, H = 2592.0, 1728.0        # 36 × 24 in sheet


def _sheet_pdf(pages):
    """pages: [(sheet_no, title)] or None for a blank drawing page. The sheet
    number is drawn big in the lower-right title block under "SHEET TITLE:"."""
    doc = fitz.open()
    for spec in pages:
        pg = doc.new_page(width=W, height=H)
        pg.insert_text((200, 300), "LEVEL 1 FLOOR PLAN NOTES", fontsize=9)
        if spec:
            no, title = spec
            pg.insert_text((W - 300, H - 260), "SHEET TITLE:", fontsize=8)
            pg.insert_text((W - 300, H - 230), title, fontsize=15)
            pg.insert_text((W - 300, H - 90), "SHEET NO.:", fontsize=8)
            pg.insert_text((W - 200, H - 50), no, fontsize=32)
    return doc.tobytes()


def _letter_pdf(n=2):
    doc = fitz.open()
    for _ in range(n):
        pg = doc.new_page(width=612, height=792)
        pg.insert_text((72, 72), "ADDENDUM NO. 1 — NARRATIVE", fontsize=12)
    return doc.tobytes()


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", TOKEN)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps(
        {"id": "p1", "name": "Maple", "status": "in_review", "source_files": [], "addenda": ["Addendum 0 (typed)"]}))
    c = TestClient(main.app)
    return c, tmp_path


def _upload(c, name, data):
    r = c.post("/api/projects/p1/upload", files=[("files", (name, data, "application/pdf"))])
    assert r.status_code == 200, r.text
    return r.json()


def _seed_takeoff(tmp):
    doc = {"schema": "spline.takeoff_canvas.v1", "project_id": "p1", "rev": 3, "units": "imperial",
           "sheets": [{"sheet_id": "Bid Set.pdf#2", "units_per_px": 0.05}],
           "conditions": [{"id": "c1", "finish_tag": "CPT-1"}],
           "shapes": [{"id": "s1", "sheet_id": "Bid Set.pdf#2", "condition_id": "c1", "measure_role": "floor_area",
                       "verts_norm": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3]], "computed": {"area_sf": 812.5}}],
           "markups": [], "session": {"x": 1}}
    d = tmp / "p1" / "takeoff_canvas"
    d.mkdir(parents=True, exist_ok=True)
    (d / "annotations.json").write_text(json.dumps(doc))
    return doc


def _base_and_addendum(c):
    _upload(c, "Bid Set.pdf", _sheet_pdf([("A101", "LEVEL 1 FLOOR PLAN"), ("A102", "LEVEL 1 FINISH PLAN"),
                                          ("A601", "ENLARGED RESTROOM PLANS")]))
    # the addendum arrives RENAMED — CO-1's same-name link cannot see it
    up = _upload(c, "ADD1-DRAWINGS-2026-09-11.pdf", _sheet_pdf([("A-102", "LEVEL 1 FINISH PLAN"),
                                                                ("A201", "LEVEL 2 FLOOR PLAN"), None]))
    assert up["revised"] == []
    _upload(c, "ADD1-NARRATIVE.pdf", _letter_pdf())


# ── READ ─────────────────────────────────────────────────────────────────────

def test_norm_sheet_no_folds_dashes_not_dots():
    n = sheet_index.norm_sheet_no
    assert n("A-101") == n("a 101") == n("A101")
    assert n("A1.01") != n("A101")


# ── MATCH ────────────────────────────────────────────────────────────────────

def _pg(sid, no, title="FINISH PLAN", pt=(W, H), **kw):
    return {"sheet_id": sid, "sheet_no": no, "title": title, "page_pt": list(pt), "read_by": "text", **kw}


def test_match_statuses():
    pool = [_pg("bid.pdf", "A101"), _pg("bid.pdf#2", "A102", "LEVEL 1 FINISH PLAN"),
            _pg("bid.pdf#3", "A601"), _pg("pkg.pdf", "A601"),                      # A601 twice → ambiguous
            _pg("bid.pdf#4", "A700", "REFLECTED CEILING PLAN", pt=(1728, 1224))]
    new = [_pg("add.pdf", "A-102", "LEVEL 1 FINISH PLAN"),                      # linked
           _pg("add.pdf#2", "A601"),                                             # ambiguous (pool)
           _pg("add.pdf#3", "A201"),                                             # new
           _pg("add.pdf#4", None, None),                                         # unread drawing
           _pg("add.pdf#5", None, None, pt=(612, 792)),                          # narrative
           _pg("add.pdf#6", "A700", "DOOR SCHEDULE"),                            # suggested: size + title disagree
           _pg("add.pdf#7", "A101"), _pg("add.pdf#8", "A101")]                   # ambiguous (addendum)
    rows = {r["sheet_id"]: r for r in sheet_index.match_pages(new, pool)}
    assert rows["add.pdf"]["status"] == "linked" and rows["add.pdf"]["revises"] == "bid.pdf#2"
    assert rows["add.pdf"]["match"] == {"by": "sheet_no", "confidence": 0.99, "confirmed": False}
    assert rows["add.pdf#2"]["status"] == "ambiguous" and rows["add.pdf#2"]["revises"] is None
    assert {c["sheet_id"] for c in rows["add.pdf#2"]["candidates"]} == {"bid.pdf#3", "pkg.pdf"}
    assert rows["add.pdf#3"]["status"] == "new"
    assert rows["add.pdf#4"]["status"] == "unread"
    assert rows["add.pdf#5"]["status"] == "document"
    assert rows["add.pdf#6"]["status"] == "suggested" and rows["add.pdf#6"]["revises"] is None
    assert rows["add.pdf#6"]["confidence"] <= sheet_index.AUTO_LINK_ABOVE
    assert rows["add.pdf#7"]["status"] == rows["add.pdf#8"]["status"] == "ambiguous"


def test_a_bare_number_match_needs_corroboration():
    # same number, no title on either side, page size only "close" → not auto
    rows = sheet_index.match_pages([_pg("n.pdf", "A1", None, pt=(2592, 1700))], [_pg("o.pdf", "A1", None)])
    assert rows[0]["status"] == "suggested"


def test_ambiguous_candidates_put_the_inked_page_first():
    rows = sheet_index.match_pages([_pg("n.pdf", "A601")], [_pg("a.pdf", "A601"), _pg("b.pdf", "A601")],
                                   inked={"b.pdf"})
    assert [c["sheet_id"] for c in rows[0]["candidates"]] == ["b.pdf", "a.pdf"]


# ── RECORD → LINEAGE → DECIDE ────────────────────────────────────────────────

def test_record_addendum_matches_pages_snapshots_and_moves_nothing(ws):
    c, tmp = ws
    _base_and_addendum(c)
    doc = _seed_takeoff(tmp)
    before = (tmp / "p1" / "takeoff_canvas" / "annotations.json").read_bytes()

    r = c.post("/api/projects/p1/addenda", json={"files": ["ADD1-DRAWINGS-2026-09-11.pdf", "ADD1-NARRATIVE.pdf"],
                                                 "date": "2026-09-11", "description": "Drawings + narrative"})
    assert r.status_code == 200, r.text
    rec = r.json()["recorded"]
    assert (rec["id"], rec["label"], rec["number"], rec["kind"]) == ("addendum-1", "Addendum 1", "1", "addendum")
    st = {row["sheet_id"]: row["status"] for row in rec["pages"]}
    assert st == {"ADD1-DRAWINGS-2026-09-11.pdf": "linked", "ADD1-DRAWINGS-2026-09-11.pdf#2": "new",
                  "ADD1-DRAWINGS-2026-09-11.pdf#3": "unread",
                  "ADD1-NARRATIVE.pdf": "document", "ADD1-NARRATIVE.pdf#2": "document"}
    assert rec["pages"][0]["revises"] == "Bid Set.pdf#2"
    assert rec["summary"]["linked"] == 1 and rec["summary"]["confirmed"] == 0

    # lineage: page level, rev counted, logical = the chain root
    lin = r.json()["lineage"]
    assert lin["Bid Set.pdf#2"]["superseded_by"] == "ADD1-DRAWINGS-2026-09-11.pdf"
    assert lin["ADD1-DRAWINGS-2026-09-11.pdf"].items() >= {"revises": "Bid Set.pdf#2", "rev": 2,
                                                           "logical": "Bid Set.pdf#2", "confirmed": False}.items()
    assert "Bid Set.pdf" not in lin            # A101 was not re-issued
    sheets = c.get("/api/projects/p1/canvas/sheets").json()
    assert sheets["page_revisions"]["Bid Set.pdf#2"]["superseded_by"] == "ADD1-DRAWINGS-2026-09-11.pdf"

    # baseline: exactly the canvas revision keys, taken from the stored doc
    snap = c.get(f"/api/projects/p1/canvas/revisions/{rec['baseline']['id']}").json()
    assert snap["name"] == "Before Addendum 1 (auto)" and snap["auto"] == "before_addendum"
    assert snap["payload"] == {k: doc[k] for k in ("units", "conditions", "shapes", "markups")}
    listed = c.get("/api/projects/p1/canvas/revisions").json()["revisions"]
    takeoff_base = next(x for x in listed if x["auto"] == "before_addendum")
    assert takeoff_base["addendum_id"] == "addendum-1"
    # the takeoff had no estimate yet: one is seeded from the canvas and banked too, so "before" is never empty by
    # accident (research plan 3.1 / D08 test 1)
    assert rec["estimate_baseline"]["auto"] == "before_addendum_estimate"

    # NOT acknowledged on the proposal: recording only files it, the estimator acknowledges it (research plan 0.2, B07;
    # this used to assert the record ticked it). The acknowledgement is pending, the estimator's own line untouched.
    proj = json.loads((tmp / "p1" / "project.json").read_text())
    assert proj["addenda"] == ["Addendum 0 (typed)"]
    assert c.get("/api/projects/p1/addenda").json()["addenda"][0]["ack"] == "pending"
    # NOTHING moved: the canvas doc is byte-identical
    assert (tmp / "p1" / "takeoff_canvas" / "annotations.json").read_bytes() == before


def test_record_refuses_unknown_attachment_or_claimed_files(ws):
    c, _ = ws
    _base_and_addendum(c)
    assert c.post("/api/projects/p1/addenda", json={"files": ["nope.pdf"]}).status_code == 404
    # a record with NO file is a real addendum (bid date moved, Q&A; revisions plan 1.6 — this used to be a 400)
    assert c.post("/api/projects/p1/addenda", json={"files": [], "description": "Bid date moved to 12/18"}).status_code == 200
    # the project's bid set is never a file an addendum delivered (plan 0.9, B25)
    assert c.post("/api/projects/p1/addenda", json={"files": ["Bid Set.pdf"]}).status_code == 422
    assert c.post("/api/projects/p1/addenda", json={"files": ["ADD1-NARRATIVE.pdf"], "kind": "memo"}).status_code == 400
    assert c.post("/api/projects/p1/addenda", json={"files": ["ADD1-NARRATIVE.pdf"]}).status_code == 200
    assert c.post("/api/projects/p1/addenda", json={"files": ["ADD1-NARRATIVE.pdf"]}).status_code == 409


def test_no_takeoff_no_baseline(ws):
    c, _ = ws
    _base_and_addendum(c)
    rec = c.post("/api/projects/p1/addenda", json={"files": ["ADD1-DRAWINGS-2026-09-11.pdf"]}).json()["recorded"]
    assert rec["baseline"] is None


def test_person_confirms_agent_proposes(ws):
    c, _ = ws
    _base_and_addendum(c)
    c.post("/api/projects/p1/addenda", json={"files": ["ADD1-DRAWINGS-2026-09-11.pdf"]})
    url = "/api/projects/p1/sheet-revisions/link"
    # an agent cannot confirm…
    r = _agent().post(url, json={"sheet_id": "ADD1-DRAWINGS-2026-09-11.pdf", "confirm": True})
    assert r.status_code == 403
    # …a person can
    r = c.post(url, json={"sheet_id": "ADD1-DRAWINGS-2026-09-11.pdf", "confirm": True})
    assert r.status_code == 200 and r.json()["page"]["match"]["confirmed"] is True
    assert r.json()["lineage"]["ADD1-DRAWINGS-2026-09-11.pdf"]["confirmed"] is True
    # an agent's link lands unconfirmed (A201 is new; the agent says it re-issues A101)
    r = _agent().post(url, json={"sheet_id": "ADD1-DRAWINGS-2026-09-11.pdf#2", "revises": "Bid Set.pdf"})
    assert r.status_code == 200
    assert r.json()["page"]["match"].items() >= {"by": "agent", "confirmed": False, "actor": "agent:mcp"}.items()
    # a page already superseded cannot be superseded twice
    r = c.post(url, json={"sheet_id": "ADD1-DRAWINGS-2026-09-11.pdf#3", "revises": "Bid Set.pdf#2"})
    assert r.status_code == 409
    # a target outside the live prior pool (the addendum's own page) is refused
    r = c.post(url, json={"sheet_id": "ADD1-DRAWINGS-2026-09-11.pdf#3", "revises": "ADD1-DRAWINGS-2026-09-11.pdf"})
    assert r.status_code == 404
    # manual link of the unread page, then unlink the agent's
    r = c.post(url, json={"sheet_id": "ADD1-DRAWINGS-2026-09-11.pdf#3", "revises": "Bid Set.pdf#3"})
    assert r.status_code == 200 and r.json()["page"]["match"]["confirmed"] is True
    r = c.post(url, json={"sheet_id": "ADD1-DRAWINGS-2026-09-11.pdf#2", "unlink": True})
    assert r.json()["page"]["status"] == "unlinked"
    assert "superseded_by" not in r.json()["lineage"].get("Bid Set.pdf", {})
    assert c.post(url, json={"sheet_id": "nope.pdf", "confirm": True}).status_code == 404


def test_rematch_keeps_decisions(ws):
    c, _ = ws
    _base_and_addendum(c)
    c.post("/api/projects/p1/addenda", json={"files": ["ADD1-DRAWINGS-2026-09-11.pdf"]})
    c.post("/api/projects/p1/sheet-revisions/link", json={"sheet_id": "ADD1-DRAWINGS-2026-09-11.pdf#3",
                                                           "revises": "Bid Set.pdf#3"})
    r = c.post("/api/projects/p1/addenda/addendum-1/rematch")
    assert r.status_code == 200
    rows = {x["sheet_id"]: x for x in r.json()["addenda"][0]["pages"]}
    assert rows["ADD1-DRAWINGS-2026-09-11.pdf#3"]["revises"] == "Bid Set.pdf#3"
    assert rows["ADD1-DRAWINGS-2026-09-11.pdf"]["status"] == "linked"


def test_second_addendum_supersedes_the_first_not_the_bid_set(ws):
    c, _ = ws
    _base_and_addendum(c)
    c.post("/api/projects/p1/addenda", json={"files": ["ADD1-DRAWINGS-2026-09-11.pdf"]})
    _upload(c, "ADD2.pdf", _sheet_pdf([("A102", "LEVEL 1 FINISH PLAN")]))
    r = c.post("/api/projects/p1/addenda", json={"files": ["ADD2.pdf"]})
    rec = r.json()["recorded"]
    assert rec["id"] == "addendum-2" and rec["pages"][0]["revises"] == "ADD1-DRAWINGS-2026-09-11.pdf"
    lin = r.json()["lineage"]
    assert lin["ADD2.pdf"]["rev"] == 3 and lin["ADD2.pdf"]["logical"] == "Bid Set.pdf#2"
    # the first record cannot be deleted from under the second
    assert c.delete("/api/projects/p1/addenda/addendum-1").status_code == 409
    assert c.delete("/api/projects/p1/addenda/addendum-2").status_code == 200
    assert c.delete("/api/projects/p1/addenda/addendum-1").status_code == 200
    assert c.get("/api/projects/p1/addenda").json()["addenda"] == []


def test_mark_submitted_banks_an_as_submitted_baseline_once(ws):
    c, tmp = ws
    doc = _seed_takeoff(tmp)
    r = c.post("/api/projects/p1/status", json={"status": "submitted"})
    assert r.status_code == 200
    base = r.json()["submitted_baseline"]
    assert base["auto"] == "as_submitted" and base["name"].startswith("As submitted")
    snap = c.get(f"/api/projects/p1/canvas/revisions/{base['id']}").json()
    assert snap["payload"] == {k: doc[k] for k in ("units", "conditions", "shapes", "markups")}
    assert snap["ann_rev"] == 3
    # re-marking an already-submitted bid does not bank a duplicate
    c.post("/api/projects/p1/status", json={"status": "submitted"})
    assert len(c.get("/api/projects/p1/canvas/revisions").json()["revisions"]) == 1


def test_stale_canvas_put_cannot_touch_the_records(ws):
    from conftest import put_ann
    c, tmp = ws
    _base_and_addendum(c)
    c.post("/api/projects/p1/addenda", json={"files": ["ADD1-DRAWINGS-2026-09-11.pdf"]})
    put_ann(c, {"conditions": [], "shapes": [], "addendum_records": [], "sheet_revisions": {}}, project_id="p1")
    assert len(c.get("/api/projects/p1/addenda").json()["addenda"]) == 1


def test_signed_out_records_an_addendum_and_links_its_pages_by_hand(ws, monkeypatch):
    # owner decision (2026-11-21): a free user records addenda and links revised sheets to the old ones by hand; the
    # Plan Indexer only automates the matching. Signed out, recording answered 402 and nothing could be recorded.
    import plan_reading
    c, tmp = ws
    _base_and_addendum(c)
    monkeypatch.setattr(plan_reading, "allowed", lambda: False)
    monkeypatch.setattr(sheet_index, "read_file", lambda *a, **k: pytest.fail("nothing reads a title block signed out"), raising=False)
    r = c.post("/api/projects/p1/addenda", json={"files": ["ADD1-DRAWINGS-2026-09-11.pdf", "ADD1-NARRATIVE.pdf"]})
    assert r.status_code == 200, r.text
    rec = r.json()["recorded"]
    st = {row["sheet_id"]: row["status"] for row in rec["pages"]}
    # the free open-source reader reads the printed sheet numbers (AGENTS.md: free; revisions plan 1.1, B02 — this used
    # to assert every drawing page "unread"): A-102 is SUGGESTED over the bid A102 (never linked: a person confirms),
    # A201 is a new sheet, the page with no number waits for a hand link, letter pages are the narrative
    assert st == {"ADD1-DRAWINGS-2026-09-11.pdf": "suggested", "ADD1-DRAWINGS-2026-09-11.pdf#2": "new",
                  "ADD1-DRAWINGS-2026-09-11.pdf#3": "unread",
                  "ADD1-NARRATIVE.pdf": "document", "ADD1-NARRATIVE.pdf#2": "document"}
    sug = rec["pages"][0]
    assert sug["revises"] is None and sug["candidates"][0]["sheet_id"] == "Bid Set.pdf#2"
    assert sug["match"] == {"by": "sheet_number (open-source reader)", "confidence": sug["match"]["confidence"], "confirmed": False}
    assert not c.get("/api/projects/p1/addenda").json()["lineage"].get("Bid Set.pdf#2", {}).get("superseded_by")
    link = c.post("/api/projects/p1/sheet-revisions/link",
                  json={"sheet_id": "ADD1-DRAWINGS-2026-09-11.pdf", "revises": "Bid Set.pdf#2"})
    assert link.status_code == 200, link.text
    assert link.json()["page"]["status"] == "linked" and link.json()["page"]["match"]["confirmed"] is True
    lin = c.get("/api/projects/p1/addenda").json()["lineage"]
    assert lin["Bid Set.pdf#2"]["superseded_by"] == "ADD1-DRAWINGS-2026-09-11.pdf"

def test_signed_out_an_addendum_keeps_its_before_snapshot_and_can_be_acknowledged(ws, monkeypatch):
    """Owner decision 2026-11-21 (concrete trade check): recording an addendum answered 402 signed out. Recording,
    the "Before" snapshot, the proposal acknowledgement and linking pages by hand are free; the Plan Indexer only
    automates reading the sheet numbers. Without it every page is recorded unread."""
    import addenda
    import kentucky_ai
    c, tmp = ws
    _base_and_addendum(c)
    _seed_takeoff(tmp)

    def locked(*_a, **_k):
        raise kentucky_ai.PaidFeatureLocked("plan_reading", signed_in=False)
    monkeypatch.setattr(addenda, "file_pages", locked)
    r = c.post("/api/projects/p1/addenda", json={"files": ["ADD1-DRAWINGS-2026-09-11.pdf"], "kind": "addendum"})
    assert r.status_code == 200, r.text
    rec = r.json()["recorded"]
    assert [(p["sheet_id"], p["status"]) for p in rec["pages"]] == [
        ("ADD1-DRAWINGS-2026-09-11.pdf", "unread"), ("ADD1-DRAWINGS-2026-09-11.pdf#2", "unread"),
        ("ADD1-DRAWINGS-2026-09-11.pdf#3", "unread")]
    assert rec["baseline"]["id"]
    # recording never acknowledges (research plan 0.2); acknowledging is free and the estimator's own act
    assert json.loads((tmp / "p1" / "project.json").read_text())["addenda"] == ["Addendum 0 (typed)"]
    ack = c.post("/api/projects/p1/addenda/addendum-1/acknowledge", json={"acknowledged": True})
    assert ack.status_code == 200, ack.text
    assert json.loads((tmp / "p1" / "project.json").read_text())["addenda"][-1] == "Addendum No. 1"
    link = c.post("/api/projects/p1/sheet-revisions/link", json={"sheet_id": "ADD1-DRAWINGS-2026-09-11.pdf", "revises": "Bid Set.pdf#2"})
    assert link.status_code == 200, link.text
    assert link.json()["page"]["match"]["confirmed"] is True
    assert link.json()["lineage"]["Bid Set.pdf#2"]["superseded_by"] == "ADD1-DRAWINGS-2026-09-11.pdf"
@pytest.mark.plan_reading_locked
def test_signed_out_records_an_addendum_and_links_its_sheet_by_hand(ws):
    """Owner decision 2026-11-21: free users record addenda and link revised sheets to old ones by hand; the Plan
    Indexer only automates the match. A painter's revised finish plan was refused 402 when recording it signed out."""
    c, tmp = ws
    _upload(c, "Bid Set.pdf", _sheet_pdf([("A101", "LEVEL 1 FLOOR PLAN"), ("A102", "LEVEL 1 FINISH PLAN")]))
    _upload(c, "REV1.pdf", _sheet_pdf([("A102", "LEVEL 1 FINISH PLAN")]))
    r = c.post("/api/projects/p1/addenda", json={"files": ["REV1.pdf"], "kind": "revision", "date": "2026-11-21"})
    assert r.status_code == 200, r.text
    rec = r.json()["recorded"]
    # the free reader read the number (plan 1.1; this used to be "unread"): offered, not linked, and nothing asked the
    # Plan Indexer (the account has none: plan_reading_locked)
    assert [(row["sheet_id"], row["status"], row["read_by"]) for row in rec["pages"]] == [("REV1.pdf", "suggested", "open_source_reader")]
    assert rec["pages"][0]["candidates"][0]["sheet_id"] == "Bid Set.pdf#2" and rec["pages"][0]["revises"] is None
    assert rec["label"] == "Revision 1" and rec["kind"] == "revision"
    link = c.post("/api/projects/p1/sheet-revisions/link", json={"sheet_id": "REV1.pdf", "revises": "Bid Set.pdf#2"})
    assert link.status_code == 200, link.text
    lin = c.get("/api/projects/p1/addenda").json()["lineage"]
    assert lin["Bid Set.pdf#2"]["superseded_by"] == "REV1.pdf"


@pytest.mark.plan_reading_locked
def test_signed_out_a_tabloid_drawing_waits_to_be_linked_not_hidden_as_a_document(ws):
    # an 11×17 revised finish plan, recorded signed out, was classed "document page" and hidden from the link table
    c, _ = ws
    def tabloid(note):
        doc = fitz.open()
        doc.new_page(width=1224, height=792).insert_text((72, 72), note, fontsize=12)
        return doc.tobytes()
    _upload(c, "Plan.pdf", tabloid("FINISH PLAN"))
    _upload(c, "Plan-REV1.pdf", tabloid("FINISH PLAN REV 1"))
    resp = c.post("/api/projects/p1/addenda", json={"files": ["Plan-REV1.pdf"], "kind": "revision"})
    assert resp.status_code == 200, resp.text
    rec = resp.json()["recorded"]
    assert [(r["status"], "by hand" in r["reason"]) for r in rec["pages"]] == [("unread", True)]
    r = c.post("/api/projects/p1/sheet-revisions/link", json={"sheet_id": "Plan-REV1.pdf", "revises": "Plan.pdf"})
    assert r.status_code == 200, r.text


def test_an_addendum_uploaded_later_is_not_a_prior_sheet_of_the_one_being_recorded(ws):
    """Bid day: Addendum 1 and 2 arrive together. Recording 1 must pair its A102 with the bid set's A102, not call it
    ambiguous against the not-yet-recorded Addendum 2 (and the picker must not offer ADD2's page as an earlier sheet)."""
    c, _ = ws
    _base_and_addendum(c)
    _upload(c, "ADD2.pdf", _sheet_pdf([("A102", "LEVEL 1 FINISH PLAN")]))          # uploaded, not recorded
    r = c.post("/api/projects/p1/addenda", json={"files": ["ADD1-DRAWINGS-2026-09-11.pdf"]})
    assert r.status_code == 200, r.text
    rec = r.json()["recorded"]
    assert rec["pages"][0]["status"] == "linked" and rec["pages"][0]["revises"] == "Bid Set.pdf#2", rec["pages"][0]
    assert "ADD2.pdf" not in {t["sheet_id"] for t in rec["link_targets"]}
    # recorded in its own turn, Addendum 2 replaces Addendum 1's page, as before
    r2 = c.post("/api/projects/p1/addenda", json={"files": ["ADD2.pdf"]})
    assert r2.json()["recorded"]["pages"][0]["revises"] == "ADD1-DRAWINGS-2026-09-11.pdf"


def test_a_renumbered_sheet_is_offered_its_twin_never_linked():
    pool = [_pg("bid.pdf", "A201", "DEMO EXTERIOR ELEVATION"), _pg("bid.pdf#2", "A202", "NEW EXTERIOR ELEVATION"),
            _pg("bid.pdf#3", "A301", "WALL SECTIONS"), _pg("bid.pdf#4", "A302", "WALL SECTIONS"),
            _pg("bid.pdf#5", "A101", "LEVEL 1 FLOOR PLAN")]
    new = [_pg("add.pdf", "A-201A", "DEMO EXTERIOR ELEVATION"),                  # renumbered: the lone twin of A201
           _pg("add.pdf#2", "A-202", "NEW EXTERIOR ELEVATION"),                  # re-issued under its own number: linked
           _pg("add.pdf#3", "A-203", "NEW EXTERIOR ELEVATION"),                  # twin A202 is re-issued above: a new sheet
           _pg("add.pdf#4", "A-303", "WALL SECTIONS"),                           # two twins: no guess
           _pg("add.pdf#5", "A-9", "NEW STAIR"),                                 # a title with one word is no evidence
           _pg("add.pdf#6", "A-501", "DEMO EXTERIOR ELEVATION", pt=(1728, 1224)),   # other size: not a twin
           _pg("add.pdf#7", "A-110", "LEVEL 2 FLOOR PLAN")]                     # LEVEL 1 FLOOR PLAN is another sheet
    rows = {r["sheet_id"]: r for r in sheet_index.match_pages(new, pool)}
    assert rows["add.pdf"]["status"] == "suggested" and rows["add.pdf"]["revises"] is None
    assert [c["sheet_id"] for c in rows["add.pdf"]["candidates"]] == ["bid.pdf"] and "renumbered" in rows["add.pdf"]["reason"]
    assert rows["add.pdf#2"]["status"] == "linked"
    for sid in ("add.pdf#3", "add.pdf#4", "add.pdf#5", "add.pdf#6", "add.pdf#7"):
        assert rows[sid]["status"] == "new", (sid, rows[sid])
