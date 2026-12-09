"""Free sheet identity and revision-aware addenda (revisions plan 0.9, 0.10, 0.11 server side, 0.12, 1.1, 1.2, 1.3, 1.6).

Pinned here, all on an account WITHOUT the Plan Indexer (``plan_reading_locked``) unless a test says otherwise:
- 1.1 / B02 / B34: the free open-source reader reads each page's printed sheet number; equal numbers are SUGGESTED
  (match.by "sheet_number (open-source reader)"), never linked or confirmed; "confirm" accepts one; rows, link targets and
  the slip-sheet carry the numbers; nothing on the path asks the Plan Indexer (``plan_reading.require`` fails the test).
- 0.9 / B25 / B47: the bid set can never be an addendum's file (422); narrative pages are never link targets.
- 1.2 / B26: revision-check names the numbers an upload re-uses; a staged file is out of the plan set (canvas sheets,
  plan search, the next record's targets) until recorded (then it joins) or added as new sheets.
- 0.10 / B09 / B10: records are ordered by issue date: Addendum 1 deleted and recorded again sits before Addendum 2
  again; undoing a pairing a later record builds on is refused with the sheet number and the record's name.
- 1.3 / B06 / B49: /plan-index rows carry the addendum lineage: superseded pages leave the current count, each current
  sheet says its issue, a superseded one names the tip of its chain.
- 1.6: a record with no file, items saved and validated, read / subs-notified ticks (person only), progress, a sketch
  attaches without superseding, free item suggestions from typed text.
- 0.12 / B41: AI takeoff without the Plan Indexer is the paid lock (402), not a wait.
"""
import json

import pytest

import plan_reading
from test_addenda import _agent, _letter_pdf, _sheet_pdf, _upload, ws  # noqa: F401  (ws is a fixture)

pytestmark = pytest.mark.plan_reading_locked

BID = "clinic_bid_set.pdf"
ADD1, ADD2 = "addendum_01.pdf", "addendum_02.pdf"


@pytest.fixture(autouse=True)
def never_the_indexer(monkeypatch):
    monkeypatch.setattr(plan_reading, "require", lambda *a, **k: pytest.fail("the free path asked the Plan Indexer"))


def _bid(c):
    _upload(c, BID, _sheet_pdf([("A0.1", "COVER"), ("A1.1", "FLOOR PLAN"), ("A2.1", "ENLARGED PLAN - EXAM SUITE")]))


def _record(c, files, **kw):
    r = c.post("/api/projects/p1/addenda", json={"files": files, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def _link(c, **body):
    return c.post("/api/projects/p1/sheet-revisions/link", json=body)


def _proj(tmp):
    return json.loads((tmp / "p1" / "project.json").read_text())


def test_free_numbers_suggest_pairs_and_one_click_confirms_them(ws):
    c, tmp = ws
    _bid(c)
    _upload(c, ADD2, _sheet_pdf([("A2.1", "ENLARGED PLAN - EXAM SUITE"), ("A1.1", "FLOOR PLAN"), ("A2.2", "ENLARGED TOILET PLAN")]))
    out = _record(c, [ADD2], number="2", date="2026-11-23")
    rows = {r["sheet_id"]: r for r in out["recorded"]["pages"]}
    assert {k: r["status"] for k, r in rows.items()} == {ADD2: "suggested", f"{ADD2}#2": "suggested", f"{ADD2}#3": "new"}
    for k in (ADD2, f"{ADD2}#2"):
        assert rows[k]["revises"] is None and rows[k]["match"]["by"] == "sheet_number (open-source reader)"
        assert rows[k]["match"]["confirmed"] is False and rows[k]["read_by"] == "open_source_reader"
    assert rows[ADD2]["candidates"][0] == {"sheet_id": f"{BID}#3", "sheet_no": "A2.1", "title": None,
                                           "confidence": rows[ADD2]["candidates"][0]["confidence"]}
    # nothing is superseded until a person says so
    assert not any(n.get("superseded_by") for n in out["lineage"].values())
    # the link targets and the rows are named by their numbers (B02: "— · clinic_bid_set p.3" before)
    targets = {t["sheet_id"]: t["sheet_no"] for t in out["recorded"]["link_targets"]}
    assert targets == {BID: "A0.1", f"{BID}#2": "A1.1", f"{BID}#3": "A2.1"}
    r = _link(c, sheet_id=ADD2, confirm=True)
    assert r.status_code == 200, r.text
    assert r.json()["page"]["status"] == "linked" and r.json()["page"]["match"]["confirmed"] is True
    # a confirmed suggestion keeps how it was found (not "paired by hand"; verify-a H01 replay) and who confirmed it
    assert r.json()["page"]["match"]["by"] == "sheet_number (open-source reader)"
    assert r.json()["page"]["match"]["actor"]
    assert r.json()["lineage"][f"{BID}#3"]["superseded_by"] == ADD2


def test_the_slip_sheet_names_free_numbers_but_does_not_pair_by_them(ws):
    c, _ = ws
    _bid(c)
    _upload(c, ADD1, _sheet_pdf([("A2.1", "ENLARGED PLAN - EXAM SUITE")]))
    _record(c, [ADD1], number="1")
    plan = c.get("/api/projects/p1/canvas/slip-sheet/plan", params={"files": [ADD1]}).json()
    (pair,) = plan["pairs"]
    assert pair["sheet_no"] == "A2.1" and pair["status"] == "unpaired" and "Documents › Addenda" in pair["reason"]
    assert plan["free_numbers"] is True
    assert {o["key"]: o["sheet_no"] for o in plan["base_options"]}[f"{BID}#3"] == "A2.1"


def test_the_slip_sheet_leaves_out_an_addendums_narrative_pages(ws):
    """The record classed the narrative a document: the Slip-sheet neither lists it as a new sheet ("the Plan Indexer
    has not read this file") nor offers it as an earlier sheet (verify-a, H02 replay)."""
    c, _ = ws
    _bid(c)
    _upload(c, ADD1, _letter_pdf(1))
    _record(c, [ADD1], number="1")
    _upload(c, ADD2, _sheet_pdf([("A2.1", "ENLARGED PLAN - EXAM SUITE")]))
    _record(c, [ADD2], number="2")
    plan = c.get("/api/projects/p1/canvas/slip-sheet/plan", params={"files": [ADD1, ADD2]}).json()
    assert [r["incoming"] for r in plan["pairs"]] == [ADD2]
    assert ADD1 not in {o["key"] for o in plan["base_options"]}
    assert not any("Plan Indexer" in (r.get("reason") or "") for r in plan["pairs"])
    assert plan["free"] is True


def test_a_numbered_page_is_not_new_while_an_earlier_drawing_has_no_number(ws):
    """A scanned bid sheet has no number to read: an addendum's A1.1 may replace it, so the record asks instead of
    marking the page a new sheet (verify-a, H03 replay); with every earlier page numbered, an unknown number is new."""
    c, _ = ws
    _upload(c, BID, _sheet_pdf([None]))
    _upload(c, ADD1, _sheet_pdf([("A1.1", "FLOOR PLAN")]))
    rec = _record(c, [ADD1], number="1")["recorded"]
    (row,) = rec["pages"]
    assert row["sheet_no"] == "A1.1" and row["status"] == "unread", row
    assert "no number read" in row["reason"]
    _upload(c, ADD2, _sheet_pdf([("A9.9", "NEW SHEET")]))
    c.post("/api/projects/p1/sheet-revisions/link", json={"sheet_id": ADD1, "revises": BID})
    rec2 = _record(c, [ADD2], number="2")["recorded"]
    assert rec2["pages"][0]["status"] == "new", rec2["pages"]


def test_the_bid_set_is_never_an_addendums_file_and_a_narrative_is_never_a_target(ws):
    c, _ = ws
    _bid(c)
    _upload(c, ADD1, _letter_pdf(1))
    r = c.post("/api/projects/p1/addenda", json={"files": [BID]})
    assert r.status_code == 422 and "bid set" in r.json()["detail"]
    files = {f["name"]: f for f in c.get("/api/projects/p1/addenda").json()["files"]}
    assert files[BID]["base"] is True and files[ADD1]["base"] is False
    rec = _record(c, [ADD1], number="1")["recorded"]
    assert [p["status"] for p in rec["pages"]] == ["document"]
    _upload(c, ADD2, _sheet_pdf([("A2.1", "ENLARGED PLAN - EXAM SUITE")]))
    rec2 = _record(c, [ADD2], number="2")["recorded"]
    assert ADD1 not in {t["sheet_id"] for t in rec2["link_targets"]}       # B47


def test_revision_check_and_staging_keep_a_reissue_out_of_the_plan_set_until_recorded(ws):
    c, tmp = ws
    _bid(c)
    _upload(c, ADD2, _sheet_pdf([("A2.1", "ENLARGED PLAN - EXAM SUITE"), ("A9.9", "NEW SHEET")]))
    chk = c.get("/api/projects/p1/revision-check", params={"files": [ADD2]}).json()
    (f,) = chk["files"]
    assert chk["looks_like_revision"] is True and f["reused"] == 1 and f["numbers"] == ["A2.1"]
    assert f["rows"][0]["replaces"] == [f"{BID}#3"] and f["rows"][1]["replaces"] == []
    st = c.post("/api/projects/p1/documents/staging", json={"files": [ADD2], "staged": True})
    assert st.status_code == 200 and st.json()["staged"] == [ADD2]
    # a staged file is not a live sheet: the bid set re-uses nothing then
    assert c.get("/api/projects/p1/revision-check", params={"files": [BID]}).json()["looks_like_revision"] is False
    names = {s["name"] for s in c.get("/api/projects/p1/canvas/sheets").json()["sheets"]}
    assert ADD2 not in names and BID in names                                   # not in the gallery / header picker
    import plan_search
    assert ADD2 not in {f["name"] for f in plan_search.plan_files(_proj(tmp), tmp / "p1" / "source")}
    assert {f["name"]: f["staged"] for f in c.get("/api/projects/p1/addenda").json()["files"]}[ADD2] is True
    _record(c, [ADD2], kind="revision", number="2")
    assert ADD2 in {s["name"] for s in c.get("/api/projects/p1/canvas/sheets").json()["sheets"]}   # recorded: it joins
    assert not any(e.get("staged") for e in _proj(tmp)["source_files"])


def test_add_as_new_sheets_unstages_and_remembers_the_choice(ws):
    c, tmp = ws
    _bid(c)
    _upload(c, ADD1, _sheet_pdf([("A2.1", "ENLARGED PLAN - EXAM SUITE")]))
    c.post("/api/projects/p1/documents/staging", json={"files": [ADD1], "staged": True})
    r = c.post("/api/projects/p1/documents/staging", json={"files": [ADD1], "staged": False, "choice": "sheets"})
    assert r.status_code == 200 and r.json()["staged"] == []
    entry = next(e for e in _proj(tmp)["source_files"] if e["name"] == ADD1)
    assert entry["revision_choice"]["choice"] == "sheets"
    assert ADD1 in {s["name"] for s in c.get("/api/projects/p1/canvas/sheets").json()["sheets"]}
    assert {f["name"]: f.get("revision_choice") for f in c.get("/api/projects/p1/addenda").json()["files"]}[ADD1] == "sheets"
    assert c.post("/api/projects/p1/documents/staging", json={"files": [ADD1], "choice": "maybe", "staged": False}).status_code == 422


def test_a_rerecorded_addendum_goes_back_to_its_place_in_the_chain(ws):
    # B09: Add 1 deleted and recorded again used to become the newest record: it offered Add 2's pages as sheets to
    # replace and Add 2 could no longer pair over it
    c, _ = ws
    _bid(c)
    _upload(c, ADD1, _sheet_pdf([("A2.1", "ENLARGED PLAN - EXAM SUITE")]))
    _upload(c, ADD2, _sheet_pdf([("A2.1", "ENLARGED PLAN - EXAM SUITE ADD 2")]))
    a1 = _record(c, [ADD1], number="1", date="2026-11-16")["recorded"]["id"]
    _record(c, [ADD2], number="2", date="2026-11-23")
    assert c.delete(f"/api/projects/p1/addenda/{a1}").status_code == 200
    again = _record(c, [ADD1], number="1", date="2026-11-16")
    rec1 = next(a for a in again["addenda"] if a["files"] == [ADD1])
    assert ADD2 not in {t["sheet_id"] for t in rec1["link_targets"]}           # a later issue is not a sheet it replaces
    assert _link(c, sheet_id=ADD1, revises=f"{BID}#3").status_code == 200
    rec2 = next(a for a in c.get("/api/projects/p1/addenda").json()["addenda"] if a["files"] == [ADD2])
    assert ADD1 in {t["sheet_id"] for t in rec2["link_targets"]}               # Add 2 pairs over Add 1 again
    r = _link(c, sheet_id=ADD2, revises=ADD1)
    assert r.status_code == 200, r.text
    lin = r.json()["lineage"]
    assert lin[ADD2]["rev"] == 3 and lin[f"{BID}#3"]["superseded_by"] == ADD1 and lin[ADD1]["superseded_by"] == ADD2


def test_undoing_a_pairing_a_later_record_builds_on_is_refused(ws):
    # B10: Undo used to split the chain into two current sheets (and leave the carry behind)
    c, _ = ws
    _bid(c)
    _upload(c, ADD1, _sheet_pdf([("A2.1", "ENLARGED PLAN - EXAM SUITE")]))
    _upload(c, ADD2, _sheet_pdf([("A2.1", "ENLARGED PLAN - EXAM SUITE ADD 2")]))
    _record(c, [ADD1], number="1", date="2026-11-16")
    _record(c, [ADD2], number="2", date="2026-11-23")
    assert _link(c, sheet_id=ADD1, revises=f"{BID}#3").status_code == 200
    assert _link(c, sheet_id=ADD2, revises=ADD1).status_code == 200
    for body in ({"unlink": True}, {"mark_new": True}, {"revises": f"{BID}#2"}):
        r = _link(c, sheet_id=ADD1, **body)
        assert r.status_code == 409, body
        assert r.json()["detail"].startswith("Addendum 2 replaces this A2.1") and "undo that pairing" in r.json()["detail"]
    # and Delete record says the same thing (B51 wording: the sheet number, not the storage key)
    d = c.delete("/api/projects/p1/addenda/addendum-1")
    assert d.status_code == 409 and "Addendum 2 replaces this A2.1" in d.json()["detail"]
    # the later pairing undone first, the earlier one may go
    assert _link(c, sheet_id=ADD2, unlink=True).status_code == 200
    assert _link(c, sheet_id=ADD1, unlink=True).status_code == 200


def test_the_plan_set_counts_current_sheets_and_names_each_issue(ws):
    c, _ = ws
    _bid(c)
    _upload(c, ADD1, _sheet_pdf([("A2.1", "ENLARGED PLAN - EXAM SUITE")]))
    _upload(c, ADD2, _sheet_pdf([("A2.1", "ENLARGED PLAN - EXAM SUITE ADD 2")]))
    _record(c, [ADD1], number="1", date="2026-11-16")
    _record(c, [ADD2], number="2", date="2026-11-23")
    _link(c, sheet_id=ADD1, confirm=True)
    _link(c, sheet_id=ADD2, revises=ADD1)
    rows = {s["sheet_id"]: s for s in c.get("/api/projects/p1/plan-index", params={"sheets": True}).json()["sheets"]}
    current = [k for k, s in rows.items() if not s.get("superseded_by")]
    assert sorted(current) == sorted([BID, f"{BID}#2", ADD2])                  # 3 current sheets, not 5 (B06)
    old = rows[f"{BID}#3"]
    assert old["superseded_by"] == ADD1 and old["current"] == ADD2 and old["superseded_in"] == "Addendum 1"   # B49
    assert rows[ADD2]["rev"] == 3 and rows[ADD2]["addendum_label"] == "Addendum 2" and rows[ADD2]["addendum_date"] == "2026-11-23"
    assert rows[ADD2]["addendum_status"] == "linked"     # the plan set's chip tells a paired page from a suggested one


def test_a_record_with_no_file_items_progress_and_marks(ws):
    c, _ = ws
    _bid(c)
    out = _record(c, [], number="3", date="2026-12-01", description="Bid date moved to 12/18",
                  items=[{"kind": "date_change", "text": "Bid date moved to 12/18"}])
    rec = out["recorded"]
    assert rec["files"] == [] and rec["pages"] == [] and rec["ack"] == "pending"
    assert rec["items"][0]["kind"] == "date_change" and rec["items"][0]["source"] == "person"
    assert [s["step"] for s in rec["progress"]] == ["received", "read", "priced", "subs_notified", "acknowledged"]
    assert [s["done"] for s in rec["progress"]] == [True, False, False, False, False] and rec["next_step"] == "read"
    r = c.patch(f"/api/projects/p1/addenda/{rec['id']}", json={"marks": {"read": True, "subs_notified": True}})
    assert r.status_code == 200, r.text
    got = next(a for a in r.json()["addenda"] if a["id"] == rec["id"])
    assert [s["done"] for s in got["progress"]] == [True, True, False, True, False]
    bad = c.patch(f"/api/projects/p1/addenda/{rec['id']}", json={"items": [{"kind": "memo"}]})
    assert bad.status_code == 422
    assert c.patch(f"/api/projects/p1/addenda/{rec['id']}", json={"marks": {"priced": True}}).status_code == 422
    items = [{"kind": "spec_section", "text": "ADD Article 2.3(A)(7)", "spec_sections": ["088000"]},
             {"kind": "drawing", "text": "Revised Keynote 6", "sheets": ["A-111"], "impacts_takeoff": True}]
    r = c.patch(f"/api/projects/p1/addenda/{rec['id']}", json={"items": items})
    got = next(a for a in r.json()["addenda"] if a["id"] == rec["id"])
    assert [i["spec_sections"] for i in got["items"]] == [["08 80 00"], []] and got["items"][1]["sheets"] == ["A-111"]
    # acknowledging stays the estimator's act on the proposal: nothing here ticked it
    assert got["ack"] == "pending"


def test_free_item_suggestions_from_typed_text(ws):
    c, _ = ws
    _bid(c)
    text = "Section 088000 – GLAZING\na. ADD Article 2.3(A)(7)\n\nA-111 – Revised Keynote 6"
    r = c.post("/api/projects/p1/addenda/suggest-items", json={"text": text})
    assert r.status_code == 200, r.text
    out = r.json()
    assert "08 80 00" in [s["section"] for s in out["spec_sections"]]
    assert "A-111" in [s["number"] for s in out["sheets"]]
    assert out["source"] == "regex" and out["items"]


def test_a_sketch_attaches_without_superseding(ws):
    c, _ = ws
    _bid(c)
    _upload(c, "SK-1.pdf", _sheet_pdf([("A2.1", "ENLARGED PLAN - EXAM SUITE")]))
    rec = _record(c, ["SK-1.pdf"], kind="sketch", number="1")
    (row,) = rec["recorded"]["pages"]
    assert row["status"] == "attached" and row["attaches_to"] == f"{BID}#3" and row["revises"] is None
    assert not rec["lineage"].get(f"{BID}#3", {}).get("superseded_by")


def test_an_agent_cannot_tick_progress(ws):
    c, _ = ws
    _bid(c)
    rec = _record(c, [], number="4", description="Q&A")["recorded"]
    r = _agent().patch(f"/api/projects/p1/addenda/{rec['id']}", json={"marks": {"read": True}})
    assert r.status_code == 403


def test_ai_takeoff_without_the_plan_indexer_is_the_paid_lock(ws, monkeypatch):
    # B41: it used to say "The plans aren't read yet… starts once reading finishes" for ever on a free account
    import kentucky_ai
    c, _ = ws
    _bid(c)

    def locked(*a, **k):
        raise kentucky_ai.PaidFeatureLocked("plan_indexer", signed_in=False)
    monkeypatch.setattr(plan_reading, "require", locked)
    r = c.get("/api/projects/p1/ai-takeoff/scope")
    assert r.status_code == 402 and r.json()["detail"]["code"] == "paid_feature_locked"


def test_the_free_identity_module_has_no_paid_reader():
    import pathlib
    src = (pathlib.Path(__file__).resolve().parent.parent / "sheet_identity.py").read_text()
    for banned in ("plan_indexer_client", "plan_reading.require", "sheet_index.index_file", "served_reading", "kentucky_ai.call"):
        assert banned not in src, banned
