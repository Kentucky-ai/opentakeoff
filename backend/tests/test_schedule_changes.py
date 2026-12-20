"""Schedule changes an addendum makes and the takeoff that follows (revisions plan 3.4), and a person's two-point
alignment kept per sheet pair (plan 1.4, B13). Fictional clinic fixtures from e2e/revision_fixtures.py.

Pinned:
- Rev 2 A5.1: the room-finish schedule's "104 FLOOR VCT-1 → LVT-1" names the VCT-1 takeoff in room 104 and its 416 SF;
  "row 111 added" says room 111 has nothing measured; one click re-tags the 104 takeoff to LVT-1 (a new LVT-1 condition
  made from VCT-1), a person only.
- Addendum 3 A6.1: the door schedule (the open-source Doors Suite reader) lists door 112B added, 103 WIDTH 3'-0" → 3'-6"
  and 106 HDW SET HW-3 → HW-5; the doors and hardware sets that follow (+1 door; HW-2 +1, HW-3 −1, HW-5 +1).
- The plumbing fixture schedule on the same sheet is another trade's: the free answer names it (rows changed) without
  its rows, and its rows are 402 ``paid_feature_locked`` without the Plan Indexer. The free path never calls
  ``plan_reading.require``.
- A two-point alignment saved for a pair is what the compare uses next time (reported as ``saved``), "Use the frame"
  forgets it, an agent may not set it, and the pre-carry check names a misaligned pair.
"""
import importlib.util
import json
from pathlib import Path

import pytest

import kentucky_ai
import main
import plan_reading
from test_addenda import _agent, _upload, ws  # noqa: F401  (ws is a fixture)

pytestmark = pytest.mark.plan_reading_locked
ROOT = Path(__file__).resolve().parents[2]
BID, R2 = "clinic_bid_set.pdf", "revision_2_full_set.pdf"
DB, DA = "door_schedule_bid.pdf", "door_schedule_add3.pdf"


@pytest.fixture(scope="module")
def fx(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("revision_fixtures", ROOT / "e2e" / "revision_fixtures.py")
    rf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rf)
    out = tmp_path_factory.mktemp("fx")
    rf.write_bid(out)
    rf.write_rev2(out)
    rf.write_door_schedules(out)
    return out


def _free(monkeypatch):
    monkeypatch.setattr(plan_reading, "require", lambda *a, **k: pytest.fail("the free path asked the Plan Indexer"))


def _record(c, files, number, links):
    r = c.post("/api/projects/p1/addenda", json={"files": files, "kind": "addendum", "number": number, "date": "2026-12-07"})
    assert r.status_code == 200, r.text
    aid = r.json()["recorded"]["id"]
    for inc, base in links:
        r = c.post("/api/projects/p1/sheet-revisions/link", json={"sheet_id": inc, "revises": base})
        assert r.status_code == 200, r.text
    return aid


def _a11(x, y):   # world feet → page fractions on A1.1 (page_pt = (600, 520) + 9·(x, y))
    return [(600 + 9 * x) / 2592, (520 + 9 * y) / 1728]


def _seed(tmp):
    doc = {"schema": "spline.takeoff_canvas.v1", "project_id": "p1", "rev": 3, "units": "imperial",
           "sheets": [{"sheet_id": f"{BID}#2", "units_per_px": 1 / 18}],
           "conditions": [{"id": "vct", "finish_tag": "VCT-1", "measure_role": "floor_area", "color": "#123456"},
                          {"id": "cpt", "finish_tag": "CPT-1", "measure_role": "floor_area"}],
           "shapes": [{"id": "s104", "sheet_id": f"{BID}#2", "condition_id": "vct", "measure_role": "floor_area",
                       "verts_norm": [_a11(60, 0), _a11(86, 0), _a11(86, 16), _a11(60, 16)], "computed": {"area_sf": 416.0},
                       "origin": {"method": "human", "reviewed": True}},
                      # VCT-1 elsewhere (room 105) and another finish in 104: neither follows the 104 FLOOR change
                      {"id": "s105", "sheet_id": f"{BID}#2", "condition_id": "vct", "measure_role": "floor_area",
                       "verts_norm": [_a11(86, 0), _a11(100, 0), _a11(100, 16), _a11(86, 16)], "computed": {"area_sf": 224.0},
                       "origin": {"method": "human", "reviewed": True}},
                      {"id": "c104", "sheet_id": f"{BID}#2", "condition_id": "cpt", "measure_role": "floor_area",
                       "verts_norm": [_a11(61, 1), _a11(70, 1), _a11(70, 8), _a11(61, 8)], "computed": {"area_sf": 63.0},
                       "origin": {"method": "human", "reviewed": True}}],
           "markups": []}
    d = tmp / "p1" / "takeoff_canvas"
    d.mkdir(parents=True, exist_ok=True)
    (d / "annotations.json").write_text(json.dumps(doc))


@pytest.fixture
def project(ws, fx):
    c, tmp = ws
    for n in (BID, R2, DB, DA):
        _upload(c, n, (fx / n).read_bytes())
    r2 = _record(c, [R2], "2", [(f"{R2}#5", f"{BID}#4")])
    a3 = _record(c, [DA], "3", [(DA, DB)])
    _seed(tmp)
    return c, tmp, r2, a3


def test_room_finish_change_names_the_takeoff_that_follows_and_retags_it(project, monkeypatch):
    c, tmp, r2, _ = project
    _free(monkeypatch)
    r = c.get(f"/api/projects/p1/addenda/{r2}/schedule-changes")
    assert r.status_code == 200, r.text
    out = r.json()
    fin = [s for s in out["schedules"] if s["kind"] == "room_finish"]
    assert len(fin) == 1 and fin[0]["base"] == f"{BID}#4" and fin[0]["incoming"] == f"{R2}#5"
    ch = {(x["type"], x["key"], x.get("column")): x for x in fin[0]["changes"]}
    cell = ch[("cell", "104", "FLOOR")]
    assert (cell["before"], cell["after"]) == ("VCT-1", "LVT-1")
    f = cell["follow"]
    assert f["shape_ids"] == ["s104"] and f["qty"] == 416.0 and f["unit"] == "SF" and f["retag"] is True
    assert f["to_condition"] == "LVT-1" and f["to_exists"] is False
    assert ch[("row_added", "111", None)]["follow"]["measured"] is False
    assert ch[("row_added", "111", None)]["cells"]["FLOOR"] == "SC-1"
    # the paid trades never appear on this record (A5.1 has no other schedule)
    assert out["other"] == [] and out["other_locked"] is False

    # an agent may not re-tag
    a = _agent().post(f"/api/projects/p1/addenda/{r2}/schedule-changes/retag",
                      json={"shape_ids": ["s104"], "from_tag": "VCT-1", "to_tag": "LVT-1", "room": "104"})
    assert a.status_code == 403
    r = c.post(f"/api/projects/p1/addenda/{r2}/schedule-changes/retag",
               json={"shape_ids": ["s104"], "from_tag": "VCT-1", "to_tag": "LVT-1", "room": "104"})
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["made_condition"] is True and res["to_tag"] == "LVT-1" and res["area_sf"] == 416.0
    ann = json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    shapes = {s["id"]: s for s in ann["shapes"]}
    new = next(cd for cd in ann["conditions"] if cd["id"] == res["to_condition"])
    assert new["finish_tag"] == "LVT-1" and new["measure_role"] == "floor_area" and new["color"] == "#123456"
    assert shapes["s104"]["condition_id"] == new["id"] and shapes["s104"]["origin"]["retagged"]["from"] == "VCT-1"
    assert shapes["s105"]["condition_id"] == "vct" and shapes["c104"]["condition_id"] == "cpt"
    # done: the change now says the takeoff is on LVT-1 already (nothing left to re-tag), and a second click refuses
    again = c.get(f"/api/projects/p1/addenda/{r2}/schedule-changes").json()
    cell = next(x for s in again["schedules"] for x in s["changes"] if x.get("key") == "104" and x.get("column") == "FLOOR")
    assert cell["follow"]["shape_ids"] == [] and cell["follow"]["retag"] is False and cell["follow"]["to_exists"] is True
    r = c.post(f"/api/projects/p1/addenda/{r2}/schedule-changes/retag",
               json={"shape_ids": ["s104"], "from_tag": "VCT-1", "to_tag": "LVT-1"})
    assert r.status_code == 409



def test_a_retag_never_moves_a_floor_into_a_condition_of_another_measure(project, monkeypatch):
    # W2: a takeoff moves only to a condition that measures it — the new finish tag names a base (LF only) on this job
    c, tmp, r2, _ = project
    _free(monkeypatch)
    path = tmp / "p1" / "takeoff_canvas" / "annotations.json"
    doc = json.loads(path.read_text())
    doc["conditions"].append({"id": "lvt-base", "finish_tag": "LVT-1", "flooring_type": "base"})
    path.write_text(json.dumps(doc))
    r = c.post(f"/api/projects/p1/addenda/{r2}/schedule-changes/retag",
               json={"shape_ids": ["s104"], "from_tag": "VCT-1", "to_tag": "LVT-1", "room": "104"})
    assert r.status_code == 409 and "LF" in r.text, r.text
    shapes = {s["id"]: s for s in json.loads(path.read_text())["shapes"]}
    assert shapes["s104"]["condition_id"] == "vct"

def test_door_schedule_rows_and_hardware_that_follow_and_other_trades_are_paid(project, monkeypatch):
    c, _, _, a3 = project
    _free(monkeypatch)
    out = c.get(f"/api/projects/p1/addenda/{a3}/schedule-changes").json()
    door = [s for s in out["schedules"] if s["kind"] == "door"]
    assert len(door) == 1, out
    ch = {(x["type"], x["key"], x.get("column")): x for x in door[0]["changes"]}
    assert ("row_added", "112B", None) in ch and ch[("row_added", "112B", None)]["cells"]["HDW SET"] == "HW-2"
    assert (ch[("cell", "106", "HDW SET")]["before"], ch[("cell", "106", "HDW SET")]["after"]) == ("HW-3", "HW-5")
    assert (ch[("cell", "103", "WIDTH")]["before"], ch[("cell", "103", "WIDTH")]["after"]) == ("3'-0\"", "3'-6\"")
    assert len(door[0]["changes"]) == 3
    assert door[0]["follow"] == {"doors": 1, "hardware": {"HW-2": 1, "HW-3": -1, "HW-5": 1}}
    # the plumbing fixture schedule is named, never read, on the free path
    assert out["other_locked"] is True and len(out["other"]) == 1, out["other"]
    other = out["other"][0]
    assert "PLUMBING" in (other["title"] or "") and other["rows_changed"] == 1 and "changes" not in other

    def locked():
        raise kentucky_ai.PaidFeatureLocked(plan_reading.FEATURE, signed_in=False)
    monkeypatch.setattr(plan_reading, "require", locked)
    r = c.get(f"/api/projects/p1/addenda/{a3}/schedule-changes/other")
    assert r.status_code == 402 and r.json()["detail"]["code"] == "paid_feature_locked"


def test_other_trades_schedule_rows_with_the_plan_indexer(project, monkeypatch):
    c, _, _, a3 = project
    monkeypatch.setattr(plan_reading, "require", lambda *a, **k: None)
    out = c.get(f"/api/projects/p1/addenda/{a3}/schedule-changes/other").json()
    other = out["other"][0]
    assert out["other_locked"] is False
    assert [(x["key"], x["column"], x["before"], x["after"]) for x in other["changes"]] == \
        [("P-2", "DESCRIPTION", "LAVATORY, WALL HUNG", "LAVATORY, COUNTERTOP")]


def test_two_point_alignment_is_kept_per_pair_and_used_by_the_compare(project, monkeypatch):
    c, _, _, _ = project
    _free(monkeypatch)
    base, inc = f"{BID}#4", f"{R2}#5"
    q = {"base": base, "incoming": inc, "segments": "false", "ledger": "false"}
    r = c.get("/api/projects/p1/canvas/sheet-compare", params=q)
    assert r.status_code == 200 and "saved" not in r.json()["alignment"]
    assert _agent().put("/api/projects/p1/sheet-pairs/alignment", json={"base": base, "incoming": inc}).status_code == 403
    r = c.put("/api/projects/p1/sheet-pairs/alignment", json={"base": base, "incoming": inc, "dx": 4.0, "dy": -2.0,
                                                              "scale": 1.0, "rotation": 0.0,
                                                              "points": {"base": [[1, 2], [3, 4]], "incoming": [[5, 6], [7, 8]]}})
    assert r.status_code == 200, r.text
    al = c.get("/api/projects/p1/canvas/sheet-compare", params=q).json()["alignment"]
    # the person's points, settled on the linework (the compare refines a two-point alignment of vector sheets)
    assert al["saved"]["at"] and al["method"] == "manual_two_point"
    proj = json.loads((main.store.PROJECTS_DIR / "p1" / "project.json").read_text())
    assert proj["pair_alignments"][f"{base}|{inc}"]["points"]["base"] == [[1.0, 2.0], [3.0, 4.0]]
    # the pre-carry check reads the same compare (and says which pairs were aligned by a person)
    chk = c.post("/api/projects/p1/sheet-pairs/check", json={"pairs": [{"base": base, "incoming": inc}]}).json()
    assert chk["pairs"][0]["saved"] is True and chk["misaligned"] == []
    r = c.delete("/api/projects/p1/sheet-pairs/alignment", params={"base": base, "incoming": inc})
    assert r.status_code == 200 and r.json()["removed"] is True
    assert "saved" not in c.get("/api/projects/p1/canvas/sheet-compare", params=q).json()["alignment"]


def test_pre_carry_check_names_a_misaligned_pair(project, monkeypatch):
    c, _, _, _ = project
    _free(monkeypatch)
    # A5.1 against the door schedule sheet: two different drawings — little of the linework lines up
    base, inc = f"{BID}#4", DA
    chk = c.post("/api/projects/p1/sheet-pairs/check", json={"pairs": [{"base": f"{BID}#2", "incoming": f"{R2}#2"},
                                                                       {"base": base, "incoming": inc}]}).json()
    by = {p["incoming"]: p for p in chk["pairs"]}
    assert by[f"{R2}#2"]["warning"] != "misaligned"
    assert [p["incoming"] for p in chk["misaligned"]] == [p["incoming"] for p in chk["pairs"] if p["warning"] == "misaligned"]
    assert c.post("/api/projects/p1/sheet-pairs/check", json={"pairs": [{"base": base, "incoming": base}]}).status_code == 422


def test_misaligned_compare_never_says_nothing_changed_inside_a_cloud():
    import revision_api
    hints = [{"id": "hint-1", "kind": "cloud", "rev": "2", "empty": True, "region_ids": [], "summary": "revision cloud Δ2: no change found inside"},
             {"id": "hint-2", "kind": "cloud", "rev": "2", "empty": False, "region_ids": ["crg-1"], "summary": "revision cloud Δ2: 1 change inside"},
             {"id": "hint-3", "kind": "delta", "rev": "2", "empty": True, "region_ids": [], "summary": "delta Δ2 with no revision cloud"}]
    out = revision_api.unchecked_hints(hints)
    assert out[0]["unchecked"] is True and out[0]["empty"] is False
    assert out[0]["summary"] == "revision cloud Δ2: not checked — the sheets may be misaligned"
    assert "unchecked" not in out[1] and out[1]["summary"].endswith("1 change inside")
    assert "unchecked" not in out[2]


def test_proposal_sentence_names_acknowledged_and_priced_addenda_only():
    import addenda_ack
    assert addenda_ack._ranges([1, 2, 3]) == "1–3"
    assert addenda_ack._ranges([1, 3]) == "1 and 3"
    assert addenda_ack._ranges([1, 2, 4, 6, 7]) == "1–2, 4 and 6–7"

    def rec(n, priced=True, kind="addendum", date="2026-11-16"):
        return {"id": f"{kind}-{n}", "kind": kind, "number": str(n), "label": f"{kind.title()} {n}", "date": date,
                **({"priced": {"snapshot_id": f"s{n}"}} if priced else {})}
    project = {"addendum_records": [rec(1), rec(2), rec(3), rec(4, priced=False), rec(1, kind="asi")],
               "addenda": ["Addendum No. 1 dated 2026-11-16", "Addendum No. 2 dated 2026-11-16", "Addendum No. 3 dated 2026-11-16",
                           "Addendum No. 4 dated 2026-11-16"]}
    # Addendum 4 is acknowledged but not priced; the ASI is post-award: neither is "included"
    assert addenda_ack.included_sentence(project) == "Addenda 1–3 acknowledged and included."
    project["addenda"] = ["Addendum No. 2 dated 2026-11-16"]
    assert addenda_ack.included_sentence(project) == "Addendum 2 acknowledged and included."
    project["addenda"] = []
    assert addenda_ack.included_sentence(project) == ""


def test_inbox_pco_and_ccd_requests_are_change_documents(monkeypatch):
    import change_documents
    import change_orders
    orders = [{"id": "CO-001", "status": "draft", "title": "Add outlets in 111", "currency": "USD", "created_at": "2027-02-01",
               "totals": {"total": "1234.50"}, "request": {"kind": "pco", "number": "PCO-004", "respond_by": "2027-02-10"}},
              {"id": "CO-002", "status": "approved", "title": "Proceed with vestibule", "created_at": "2027-02-03",
               "totals": {"total": "800.00"}, "request": {"kind": "ccd", "number": "CCD-1"}},
              {"id": "CO-003", "status": "draft", "title": "Takeoff change", "created_at": "2027-02-04", "totals": {}},
              {"id": "CO-004", "status": "draft", "title": "GC request", "created_at": "2027-02-05", "request": {"kind": "request"}}]
    monkeypatch.setattr(change_orders, "list_orders", lambda pid: orders)
    docs = change_documents.change_requests("p1")
    assert [(d["id"], d["kind"], d["money_state"]) for d in docs] == [("CO-002", "ccd", "agreed"), ("CO-001", "pco", "pricing_requested")]
    assert docs[1]["number"] == "PCO-004" and docs[1]["total"] == "1234.50" and docs[1]["respond_by"] == "2027-02-10"
    assert all(d["phase"] == "post_award" for d in docs)
    monkeypatch.setattr(change_orders, "list_orders", lambda pid: (_ for _ in ()).throw(OSError("unreadable")))
    assert change_documents.change_requests("p1") == []


def test_the_title_blocks_revision_table_is_not_another_trades_schedule(ws, tmp_path_factory, monkeypatch):
    """H07 verify: Addendum 2's A2.1 adds a row to the title block's REVISIONS table (NO. / DESCRIPTION / DATE). That is
    the sheet's issue history (Compare's title-block section), not a trade schedule: it is never named as a paid
    "other trade" schedule."""
    spec = importlib.util.spec_from_file_location("revision_fixtures", ROOT / "e2e" / "revision_fixtures.py")
    rf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rf)
    out_dir = tmp_path_factory.mktemp("add12")
    rf.write_add1(out_dir)
    rf.write_add2(out_dir)
    c, _ = ws
    _free(monkeypatch)
    for n in ("addendum_01.pdf", "addendum_02.pdf"):
        _upload(c, n, (out_dir / n).read_bytes())
    aid = _record(c, ["addendum_02.pdf"], "2", [("addendum_02.pdf#2", "addendum_01.pdf#2")])
    out = c.get(f"/api/projects/p1/addenda/{aid}/schedule-changes").json()
    assert not [o for o in out["other"] if "REVISION" in str(o.get("title") or "").upper()], out["other"]
    assert out["other_locked"] is False


def test_revision_table_predicate():
    import schedule_changes as sc
    assert sc.is_revision_table("REVISIONS", {0: "NO.", 1: "DESCRIPTION", 2: "DATE"})
    assert sc.is_revision_table("", {0: "REV", 1: "DESCRIPTION", 2: "DATE"})
    assert not sc.is_revision_table("PLUMBING FIXTURE SCHEDULE", {0: "MARK", 1: "DESCRIPTION", 2: "QTY"})
    assert sc.is_revision_table("SHEET NO.", {0: "SHEET NO.", 1: "SHEET TITLE", 2: "BID"})
    assert sc.is_revision_table("SHEET INDEX", {0: "NO.", 1: "TITLE", 2: "REV 2"})
    assert not sc.is_revision_table("WINDOW SCHEDULE", {0: "MARK", 1: "WIDTH", 2: "HEIGHT"})
