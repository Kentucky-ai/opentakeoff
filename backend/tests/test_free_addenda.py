"""Addenda, sheet Compare and the slip-sheet carry work FREE, by hand (owner, 2026-11-21): no account and no Plan Indexer.

Contract pinned here:
- signed out, recording an addendum answers 200 (it used to answer 402 because matching read the sheet numbers through
  the Plan Indexer): the free open-source reader reads each page's printed sheet number (AGENTS.md: sheet numbers are
  free; revisions plan 1.1), so a page whose number an earlier sheet carries is SUGGESTED over it (never linked: the
  person confirms), and the link targets are the earlier sheets, so the estimator confirms, re-pairs or marks it new;
- after linking, the whole flow runs with no 402: the superseded lineage, the slip-sheet plan, Compare, the carry
  (kept shapes move, shapes crossing a change wait as suggestions), and the "Before <addendum>" baseline in Revisions;
- Auto-match sheets (rematch) signed out re-suggests pairs from the free reader's numbers (plan 1.1; it used to answer
  402): suggestions only, every decided row kept, and the Plan Indexer is never asked;
- with the Plan Indexer (stubbed here) the same record pre-fills the links, unconfirmed, and the person reviews them;
- removing the addendum record takes its carry back: moved shapes and markups return to their sheets, the suggestions
  it made are dropped, the lineage is gone and the counted quantity is what it was before.
"""
import json

import pytest

import kentucky_ai
import plan_reading
import sheet_index
from test_slip_sheet import _ann, _apply, _long_run_plan, _n, _plan, _seed, _upload, ws  # noqa: F401  (ws is a fixture)

BID, ADD = "Bid Set.pdf", "ADD1.pdf"


@pytest.fixture
def signed_out(monkeypatch):
    def require(*a, **k):
        raise kentucky_ai.PaidFeatureLocked("plan_indexer", signed_in=False)
    monkeypatch.setattr(plan_reading, "require", require)
    # signed out, the free open-source readers answer (os_reading.use): test_slip_sheet's ws keeps its own tests on the
    # Plan Indexer's text path, so it is said here rather than left to the upload's pass locking the set in time
    import os_reading
    monkeypatch.setattr(os_reading, "use", lambda *a, **k: True)


def _pair(c, tmp, shift=(0.0, 0.0)):
    _upload(c, BID, _plan())
    _upload(c, ADD, _plan(east_wall_x=1900.0, shift=shift, title="LEVEL 1 FLOOR PLAN - ADD 1"))
    _seed(tmp)


def _record(c, **kw):
    r = c.post("/api/projects/p1/addenda", json={"files": [ADD], "kind": "addendum", "number": "1", "date": "2026-01-02", **kw})
    return r


def _link(c, body):
    return c.post("/api/projects/p1/sheet-revisions/link", json=body)


def test_signed_out_an_addendum_records_and_every_page_waits_to_be_paired_by_hand(ws, signed_out):
    c, tmp = ws
    _pair(c, tmp)
    r = _record(c)
    assert r.status_code == 200, r.text
    rec = r.json()["recorded"]
    assert rec["label"] == "Addendum 1" and rec["date"] == "2026-01-02" and rec["files"] == [ADD]
    (row,) = rec["pages"]
    # read free: A101 = A101, offered (this used to assert "unread … by hand"); nothing is linked until a person says so
    assert row["status"] == "suggested" and row["revises"] is None and row["sheet_no"] == "A101"
    assert row["candidates"][0]["sheet_id"] == BID and row["match"]["confirmed"] is False
    assert "confirm" in row["reason"]
    assert BID in {t["sheet_id"] for t in rec["link_targets"]}
    assert rec["baseline"], "the Before-addendum snapshot of the takeoff is banked in Revisions, free"
    # listing it again is free too
    assert c.get("/api/projects/p1/addenda").status_code == 200


def test_signed_out_a_person_pairs_the_page_or_marks_it_new_and_the_lineage_follows(ws, signed_out):
    c, tmp = ws
    _pair(c, tmp)
    _record(c)
    out = _link(c, {"sheet_id": ADD, "revises": BID})
    assert out.status_code == 200, out.text
    lin = out.json()["lineage"]
    assert lin[ADD]["revises"] == BID and lin[BID]["superseded_by"] == ADD and lin[ADD]["confirmed"] is True
    new = _link(c, {"sheet_id": ADD, "mark_new": True}).json()
    assert new["page"]["status"] == "new" and "marked a new sheet" in new["page"]["reason"]
    assert BID not in new["lineage"] or "superseded_by" not in new["lineage"][BID]      # a new sheet replaces nothing
    assert _link(c, {"sheet_id": ADD, "unlink": True}).json()["page"]["status"] == "unlinked"
    assert _link(c, {"sheet_id": ADD, "revises": BID}).status_code == 200


def test_signed_out_a_page_marked_new_is_not_asked_for_again_in_the_slip_sheet(ws, signed_out):
    c, tmp = ws
    _pair(c, tmp)
    _record(c)
    (pair,) = c.get("/api/projects/p1/canvas/slip-sheet/plan", params={"files": [ADD]}).json()["pairs"]
    assert pair["status"] == "unpaired"                                  # nobody has decided it yet
    _link(c, {"sheet_id": ADD, "mark_new": True})
    (pair,) = c.get("/api/projects/p1/canvas/slip-sheet/plan", params={"files": [ADD]}).json()["pairs"]
    assert pair["status"] == "new" and pair["base"] is None and "marked a new sheet" in pair["reason"], pair
    _link(c, {"sheet_id": ADD, "unlink": True})
    (pair,) = c.get("/api/projects/p1/canvas/slip-sheet/plan", params={"files": [ADD]}).json()["pairs"]
    assert pair["status"] == "new" and "unlinked" in pair["reason"], pair


def test_signed_out_compare_the_slip_sheet_and_the_takeoff_flags_all_work(ws, signed_out):
    c, tmp = ws
    _pair(c, tmp, shift=(24.0, -12.0))
    _record(c)
    _link(c, {"sheet_id": ADD, "revises": BID})
    plan = c.get("/api/projects/p1/canvas/slip-sheet/plan", params={"files": [ADD]})
    assert plan.status_code == 200, plan.text
    (pair,) = plan.json()["pairs"]
    assert pair["status"] == "paired" and pair["base"] == BID and pair["source"] == "addendum"
    cmp = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": BID, "incoming": ADD, "segments": True})
    assert cmp.status_code == 200 and cmp.json()["method"] == "vector"
    # one linework change (the east wall); the text-layer diff may also report the retitled sheet, and nothing else
    ink = [g for g in cmp.json()["regions"] if not g.get("text")]
    words = [t for g in cmp.json()["regions"] if g.get("text") for t in g["text_changes"]]
    assert len(ink) == 1, cmp.json()["regions"]
    assert all(t["after"] == "LEVEL 1 FLOOR PLAN - ADD 1" for t in words), words
    before = _ann(tmp)
    r = _apply(c)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["moved"] == 2 and out["flagged"] == 2 and out["markups_flagged"] == 0
    ann = _ann(tmp)
    by = {s["id"]: s for s in ann["shapes"]}
    assert by["room1"]["sheet_id"] == ADD and by["outlet"]["sheet_id"] == ADD            # untouched: moved
    assert by["room2"]["sheet_id"] == BID and by["base2"]["sheet_id"] == BID              # crossing the change: still counting there
    pending = [s for s in ann["shapes"] if (s.get("origin") or {}).get("reviewed") is False]
    assert {s["origin"]["replaces_shape_id"] for s in pending} == {"room2", "base2"}
    counted = lambda a: sum((s.get("computed") or {}).get("area_sf", 0) for s in a["shapes"] if (s.get("origin") or {}).get("reviewed") is not False)
    assert counted(ann) == counted(before)
    # the canvas lists the superseded sheet for its banner
    sheets = c.get("/api/projects/p1/canvas/sheets").json()
    assert sheets["page_revisions"][BID]["superseded_by"] == ADD


@pytest.mark.plan_reading_locked
def test_signed_out_auto_match_suggests_from_the_free_numbers_and_keeps_decisions(ws, monkeypatch):
    # revisions plan 1.1 (this used to assert 402 plan_indexer): without the Plan Indexer, Auto-match re-suggests pairs
    # from the free reader's printed numbers. It never links, never asks the Plan Indexer, and keeps what a person decided.
    c, tmp = ws
    _pair(c, tmp)
    monkeypatch.setattr(plan_reading, "require", lambda *a, **k: pytest.fail("the free path never asks the Plan Indexer"))
    aid = _record(c).json()["recorded"]["id"]
    r = c.post(f"/api/projects/p1/addenda/{aid}/rematch")
    assert r.status_code == 200, r.text
    (row,) = r.json()["addenda"][0]["pages"]
    assert row["status"] == "suggested" and row["revises"] is None and row["candidates"][0]["sheet_id"] == BID
    assert _link(c, {"sheet_id": ADD, "mark_new": True}).status_code == 200
    (row,) = c.post(f"/api/projects/p1/addenda/{aid}/rematch").json()["addenda"][0]["pages"]
    assert row["status"] == "new"                                          # the person's decision survives
    assert _link(c, {"sheet_id": ADD, "revises": BID}).status_code == 200
    rows = c.get("/api/projects/p1/addenda").json()["addenda"][0]["pages"]
    assert rows[0]["status"] == "linked"


def test_with_the_plan_indexer_the_same_record_prefills_the_links_for_review(ws, monkeypatch):
    c, tmp = ws
    _pair(c, tmp)

    def index_file(project_dir, name, sha, *a, **k):
        return [{"page": 1, "sheet_no": "A101", "title": "LEVEL 1 FLOOR PLAN", "page_pt": [2592.0, 1728.0], "read_by": "plan_index",
                 "rev_notes": [], "has_text": True}]
    monkeypatch.setattr(sheet_index, "index_file", index_file)
    r = _record(c)
    assert r.status_code == 200, r.text
    (row,) = r.json()["recorded"]["pages"]
    assert row["status"] == "linked" and row["revises"] == BID
    assert row["match"]["by"] == "sheet_no" and row["match"]["confirmed"] is False       # the person still reviews it
    assert _link(c, {"sheet_id": ADD, "confirm": True}).json()["page"]["match"]["confirmed"] is True


def test_removing_the_addendum_takes_its_carry_back(ws, signed_out):
    c, tmp = ws
    _pair(c, tmp, shift=(24.0, -12.0))
    doc = _ann(tmp)
    doc["markups"] = [{"id": "note", "sheet_id": BID, "type": "text", "at": _n(600, 600), "text": "verify finish"},
                      {"id": "cloud", "sheet_id": BID, "type": "cloud", "rect": [_n(1750, 400), _n(1850, 500)], "text": "moved wall"}]
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    before = _ann(tmp)
    aid = _record(c).json()["recorded"]["id"]
    _link(c, {"sheet_id": ADD, "revises": BID})
    assert _apply(c).status_code == 200
    mid = _ann(tmp)
    assert any(s["sheet_id"] == ADD for s in mid["shapes"]) and mid["slip_sheets"]
    r = c.delete(f"/api/projects/p1/addenda/{aid}")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["undone"]["moved_back"] == 2 and out["undone"]["suggestions_removed"] == 2 and out["undone"]["markups_moved_back"] == 2
    assert out["addenda"] == [] and ADD not in out["lineage"] and "superseded_by" not in out["lineage"].get(BID, {})
    after = _ann(tmp)
    assert not after.get("slip_sheets")
    assert not any((s.get("origin") or {}).get("reviewed") is False for s in after["shapes"])
    b = {s["id"]: s for s in before["shapes"]}
    for s in after["shapes"]:
        assert s["sheet_id"] == b[s["id"]]["sheet_id"]
        assert [v for p in s["verts_norm"] for v in p] == pytest.approx([v for p in b[s["id"]]["verts_norm"] for v in p], abs=1e-6)
        assert "carried" not in (s.get("origin") or {})
    for m in after["markups"]:
        assert m["sheet_id"] == BID and "carried" not in m
        ref = next(x for x in before["markups"] if x["id"] == m["id"])
        pts = lambda mk: [v for k in ("at",) for v in mk.get(k, [])] + [v for pr in mk.get("rect", []) for v in pr]
        assert pts(m) == pytest.approx(pts(ref), abs=1e-6)
    assert len(after["shapes"]) == len(before["shapes"])


# ── voided sheets (coordinator decision 2026-11-21): excluded from the bid, never deleted ────────────────────────────

def _bid_total(c):
    c.post("/api/projects/p1/canvas/commit")
    return c.post("/api/projects/p1/priced-estimate").json()["totals"]["bid_total"]


def _priced_setup(c, tmp):
    c.put("/api/library/costbook/items/fxfloor", json={"name": "Fictional floor", "unit": "sf", "unit_cost": 4.25})
    ann = _ann(tmp)
    ann["conditions"] = [{"id": "cpt", "name": "CPT", "finish_tag": "CPT-1", "measure_kind": "area",
                          "buildup": [{"key": "f", "item": "Fictional floor", "role": "finish", "basis": "area_sf", "unit": "sf",
                                       "coverage": 1, "cost_item_ref": "fxfloor", "cost_category": "material"}]}]
    for s in ann["shapes"]:
        s["condition_id"] = "cpt"
    r = c.put("/api/projects/p1/canvas/annotations", json={**ann, "base_rev": ann["rev"]})
    assert r.status_code == 200, r.text


def test_signed_out_voiding_a_sheet_drops_exactly_its_takeoff_from_the_bid_and_unvoiding_restores_it(ws, signed_out):
    c, tmp = ws
    _pair(c, tmp)
    _priced_setup(c, tmp)
    full = _bid_total(c)
    before = _ann(tmp)
    r = c.post("/api/projects/p1/sheets/void", json={"sheet_id": BID, "void": True, "reason": "deleted"})
    assert r.status_code == 200 and r.json()["takeoffs_not_counted"] >= 1, r.text
    voided_total = _bid_total(c)
    assert voided_total < full
    assert _ann(tmp)["shapes"] == before["shapes"]                       # never deleted, never edited
    note = c.get("/api/projects/p1/client-readiness").json()["notes"]
    assert [n["key"] for n in note] == ["voided_excluded"] and note[0]["count"] >= 1
    assert c.post("/api/projects/p1/sheets/void", json={"sheet_id": BID, "void": False}).status_code == 200
    assert _bid_total(c) == full                                          # to the cent
    assert c.get("/api/projects/p1/client-readiness").json()["notes"] == []


def test_signed_out_an_addendum_page_marked_void_voids_the_sheet_and_deleting_the_record_brings_it_back(ws, signed_out):
    c, tmp = ws
    _pair(c, tmp)
    _priced_setup(c, tmp)
    full = _bid_total(c)
    aid = _record(c).json()["recorded"]["id"]
    out = _link(c, {"sheet_id": ADD, "revises": BID, "void": True})
    assert out.status_code == 200, out.text
    assert c.get("/api/projects/p1/sheets/voided").json()["voided"][0]["source"] == "addendum"
    assert _bid_total(c) < full
    # a hand un-void of an addendum's void is refused: the decision lives on the addendum page
    assert c.post("/api/projects/p1/sheets/void", json={"sheet_id": BID, "void": False}).status_code == 409
    assert c.delete(f"/api/projects/p1/addenda/{aid}").status_code == 200
    assert c.get("/api/projects/p1/sheets/voided").json()["voided"] == []
    assert _bid_total(c) == full


def test_a_carry_on_the_same_page_moves_geometry_by_not_one_digit():
    import revision_compare as rc
    v = [[0.123456789012, 0.987654321098], [0.3, 0.4]]
    px = (5184.0, 3456.0)
    assert rc.carry_vertices(v, rc.identity(), px, px) == v and rc.uncarry_vertices(v, rc.identity(), px, px) == v
