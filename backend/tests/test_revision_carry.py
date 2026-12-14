"""Carrying takeoff across revisions (plan 0.4, 0.5, 0.8, 1.8, 2.4, 2.5, 2.6) on the fictional Maple Street Clinic set
(e2e/revision_fixtures.py, drawn in-test: about half a second).

Contract pinned here:
- re-fit (2.6): a carried room follows its moved wall (Addendum 1: 104 320 → 416 SF, 105 320 → 224 SF, state ``refit``),
  a new wall splits a room and the other piece is proposed under its own number (Addendum 2: 109 540 → 270 SF + new 111
  270 SF), a vestibule cuts a room (ASI 001: 101 480 → 400 SF), a footing grows with its outline (Revision 2: C-3
  16 → 25 SF); a takeoff on no linework stays ``moved``, never silently re-fitted; a count whose symbol is gone is
  ``removed``; the counted symbols the new sheet adds are listed as possible new items;
- quantities are measured by the shared ruler on the new sheet, never copied from the earlier sheet (2.5);
- a person's carry onto a sheet at the same size confirms the scale it carries (0.8, B03): the canvas commit answers
  200, not "an agent set this sheet's scale";
- chains (2.4, B05): a second carry reaches takeoff still counting two issues back and re-bases the suggestions an
  earlier carry left on the page it supersedes; the plan and the compare count the same takeoffs (B52);
- the ledger groups by condition in its priced unit and keeps "before" when carried shapes are deleted (B31, B32);
- one carry is undone by its id, exactly, and the record and the pairing stay (1.8, B30);
- carried suggestions are never "double counts" nor "AI draft" (0.4, B20).
"""
import importlib.util
import json
import math
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import config
import kentucky_ai
import plan_reading
import main
import store

ROOT = Path(__file__).resolve().parents[2]
W, H = 2592.0, 1728.0
UPP = 1 / 18
BID, ADD1, ADD2, REV2, ASI = "clinic_bid_set.pdf", "addendum_01.pdf", "addendum_02.pdf", "revision_2_full_set.pdf", "asi_01.pdf"


@pytest.fixture(scope="module")
def fx(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("revision_fixtures", ROOT / "e2e" / "revision_fixtures.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    out = tmp_path_factory.mktemp("clinic")
    m.write_bid(out); m.write_add1(out); m.write_add2(out); m.write_rev2(out); m.write_asi(out)
    bid, a2 = m.fitz.open(out / BID), m.fitz.open(out / ADD2)
    m.raster_from(bid[1], 150, -0.15, 1.0, (0, 0), 1, out / "scanned_bid_A1.1.pdf")
    m.raster_from(a2[2], 200, 0.7, 1.015, (30, 18), 2, out / "scanned_rev_A1.1.pdf")
    return out


@pytest.fixture
def ws(tmp_path, monkeypatch, fx):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "AGENT_TOKEN", "test-agent-token")
    monkeypatch.setenv("OTP_COMPARE_POOL", "0")

    def locked(*a, **k):      # a free, signed-out app: the Plan Indexer is never reached
        raise kentucky_ai.PaidFeatureLocked("plan_indexer", signed_in=False)
    monkeypatch.setattr(plan_reading, "require", locked)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps(
        {"id": "p1", "name": "Maple Street Clinic", "status": "in_review", "source_files": []}))
    return TestClient(main.app), tmp_path, fx


def key(f, page):
    return f if page == 1 else f"{f}#{page}"


def a1(x, y):      # A1.1 / E1.1 / S1.1 world feet → page fraction
    return [round((600 + 9 * x) / W, 7), round((520 + 9 * y) / H, 7)]


def a2(x, y):      # A2.1 world feet → page fraction
    return [round((700 + 9 * (x - 60)) / W, 7), round((480 + 9 * y) / H, 7)]


def rect(f, x0, y0, x1, y1):
    return [f(x0, y0), f(x1, y0), f(x1, y1), f(x0, y1)]


def upload(c, fx, *names):
    for n in names:
        r = c.post("/api/projects/p1/upload", files=[("files", (n, (fx / n).read_bytes(), "application/pdf"))])
        assert r.status_code == 200, r.text


def record(c, f, number, links, kind="addendum"):
    r = c.post("/api/projects/p1/addenda", json={"files": [f], "kind": kind, "number": number, "date": "2026-11-16"})
    assert r.status_code == 200, r.text
    for inc, base in links.items():
        r = c.post("/api/projects/p1/sheet-revisions/link", json={"sheet_id": inc, "revises": base})
        assert r.status_code == 200, r.text


def shape(sid, sheet, verts, cond="flr", role="floor_area", label=None, **kw):
    return {"id": sid, "sheet_id": sheet, "condition_id": cond, "measure_role": role, "verts_norm": verts,
            "origin": {"method": "human", "reviewed": True}, **({"label": label} if label else {}), **kw}


def seed(tmp, shapes, sheets, conditions=None, confirmed=True):
    doc = {"schema": "spline.takeoff_canvas.v1", "project_id": "p1", "rev": 3, "units": "imperial",
           "sheets": [{"sheet_id": s, "units_per_px": UPP, "scale_label": "1/8\" = 1'-0\"",
                       **({"scale_origin": {"confirmed": True, "actor": "Local estimator", "method": "standard_select"}} if confirmed else {})}
                      for s in sheets],
           "conditions": conditions or [{"id": "flr", "name": "FLR-1"}, {"id": "ftg", "name": "FTG-F2"},
                                        {"id": "fixa", "name": "FIX-A"}, {"id": "allow", "name": "ALLOW-1"}],
           "shapes": shapes, "markups": []}
    d = tmp / "p1" / "takeoff_canvas"
    d.mkdir(parents=True, exist_ok=True)
    (d / "annotations.json").write_text(json.dumps(doc))
    # measure the seeded shapes with the shared ruler, as a canvas save does
    from canvas_metrics import recompute
    recompute("p1", doc)
    (d / "annotations.json").write_text(json.dumps(doc))
    return doc


def ann(tmp):
    return json.loads((tmp / "p1" / "takeoff_canvas" / "annotations.json").read_text())


def carry(c, pairs, **kw):
    r = c.post("/api/projects/p1/canvas/slip-sheet/apply", json={"pairs": [{"base": b, "incoming": i} for b, i in pairs], **kw})
    assert r.status_code == 200, r.text
    return r.json()


def suggestions(doc, replaces=None):
    out = [s for s in doc["shapes"] if (s.get("origin") or {}).get("reviewed") is False]
    return {s["origin"].get("replaces_shape_id") or s["id"]: s for s in out} if replaces is None else \
        next(s for s in out if s["origin"].get("replaces_shape_id") == replaces)


def area(s):
    return (s.get("computed") or {}).get("area_sf")


def near(a, b, pct=1.0):
    return a is not None and abs(a - b) <= b * pct / 100


# ── 2.6 re-fit ────────────────────────────────────────────────────────────────

def test_an_area_drawn_over_two_rooms_is_not_split_by_the_wall_that_moves_inside_it(ws):
    """verify-b, H05: SLAB-1 over 104 + 105 (one outline across the bid's 104/105 wall) was split at the moved wall into
    416 SF and a "new room 105" of 224 SF. The earlier sheet's own wall already ran across it, so the moved wall moves
    none of its edges: it stays one 640 SF slab at 11.85 CY, and every proposal reads in the unit it is priced in."""
    c, tmp, fx = ws
    upload(c, fx, BID, ADD1)
    conds = [{"id": "slab", "name": "SLAB-1", "measure_kind": "volume", "depth_ft": 0.5},
             {"id": "gwb", "name": "GWB-1", "measure_kind": "linear", "trade": "drywall", "height_ft": 9, "params": {"height_ft": 9}},
             {"id": "flr", "name": "FLR-1"}]
    seed(tmp, [shape("slab", key(BID, 3), rect(a2, 60, 0, 100, 16), cond="slab"),
               shape("gwb", key(BID, 3), [a2(80, 0), a2(80, 16)], cond="gwb", role="linear"),
               shape("r104", key(BID, 3), rect(a2, 60, 0, 80, 16), label="104")], [key(BID, 3)], conditions=conds)
    record(c, ADD1, "1", {key(ADD1, 2): key(BID, 3)})
    out = carry(c, [(key(BID, 3), key(ADD1, 2))])
    doc = ann(tmp)
    pending = [s for s in doc["shapes"] if (s.get("origin") or {}).get("reviewed") is False]
    slabs = [s for s in pending if s["condition_id"] == "slab"]
    assert len(slabs) <= 1 and not any((s["origin"].get("refit") or {}).get("state") == "new" for s in pending), \
        [(s["condition_id"], s["origin"].get("refit")) for s in pending]
    slab = slabs[0] if slabs else next(s for s in doc["shapes"] if s["id"] == "slab")
    assert near(area(slab), 640), area(slab)
    if slabs:
        fit = slab["origin"]["refit"]
        assert fit["state"] == "moved", fit
        assert fit["before"] == {"qty": pytest.approx(11.8519, abs=0.001), "unit": "CY"}
        assert fit["after"]["unit"] == "CY" and fit["after"]["qty"] == pytest.approx(11.8519, abs=0.001)
    # the run on the moved wall is re-fitted, and its proposal is in wall SF like its before (16 LF × 9 ft)
    run = suggestions(doc, "gwb")["origin"]["refit"]
    assert run["before"]["unit"] == "SF" and run["after"] == {"qty": pytest.approx(144, abs=0.5), "unit": "SF"}, run
    # the room on its own still follows the wall (unchanged rule)
    assert near(area(suggestions(doc, "r104")), 416)
    assert out["fit"].get("new", 0) == 0, out["fit"]


def test_addendum_1_refits_104_and_105_to_the_moved_wall(ws):
    c, tmp, fx = ws
    upload(c, fx, BID, ADD1)
    seed(tmp, [shape("r104", key(BID, 3), rect(a2, 60, 0, 80, 16), label="104"),
               shape("r105", key(BID, 3), rect(a2, 80, 0, 100, 16), label="105"),
               shape("r108", key(BID, 3), rect(a2, 60, 22, 90, 40), label="108")], [key(BID, 3)])
    record(c, ADD1, "1", {key(ADD1, 2): key(BID, 3)})
    out = carry(c, [(key(BID, 3), key(ADD1, 2))])
    assert out["moved"] == 1 and out["flagged"] == 2, out
    doc = ann(tmp)
    s104, s105 = suggestions(doc, "r104"), suggestions(doc, "r105")
    assert s104["origin"]["refit"]["state"] == "refit", s104["origin"]["refit"]
    assert s105["origin"]["refit"]["state"] == "refit", s105["origin"]["refit"]
    assert near(area(s104), 416) and near(area(s105), 224), (area(s104), area(s105))
    # the earlier outline rides along for the canvas to draw beside the proposal; the before is the earlier quantity
    assert s104["origin"]["refit"]["before"]["qty"] == pytest.approx(320, rel=0.01)
    assert s104["origin"]["refit"]["old_verts_norm"]
    # the untouched room moved as it was, with its quantity measured on the new sheet
    r108 = next(s for s in doc["shapes"] if s["id"] == "r108")
    assert r108["sheet_id"] == key(ADD1, 2) and near(area(r108), 540)
    # the compare's hits say after and state (B40)
    cmp = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": key(BID, 3), "incoming": key(ADD1, 2)}).json()
    h = {x["shape_id"]: x for x in cmp["hits"]}
    assert h["r104"]["state"] == "refit" and h["r104"]["after"] == pytest.approx(416, rel=0.01)
    assert h["r105"]["after"] == pytest.approx(224, rel=0.01)


def test_a_compare_before_any_carry_says_what_each_hit_would_measure(ws):
    """H08-B8: an agent's compare_sheets (the same route) gives each takeoff on changed ink its proposed quantity on
    the new sheet before anything is carried: 104 320 → 416 SF, 105 320 → 224 SF; nothing is written."""
    c, tmp, fx = ws
    upload(c, fx, BID, ADD1)
    seed(tmp, [shape("r104", key(BID, 3), rect(a2, 60, 0, 80, 16), label="104"),
               shape("r105", key(BID, 3), rect(a2, 80, 0, 100, 16), label="105"),
               shape("r108", key(BID, 3), rect(a2, 60, 22, 90, 40), label="108")], [key(BID, 3)])
    record(c, ADD1, "1", {key(ADD1, 2): key(BID, 3)})
    before = ann(tmp)
    cmp = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": key(BID, 3), "incoming": key(ADD1, 2)}).json()
    hits = {h["shape_id"]: h for h in cmp["hits"]}
    assert set(hits) == {"r104", "r105"}, sorted(hits)
    assert near(hits["r104"]["proposed"], 416) and hits["r104"]["proposed_unit"] == "SF" and near(hits["r104"]["proposed_delta"], 96)
    assert near(hits["r105"]["proposed"], 224) and abs(hits["r105"]["proposed_delta"] + 96) < 2
    assert hits["r104"]["after"] is None and hits["r104"]["proposed_state"] == "refit"
    assert ann(tmp)["shapes"] == before["shapes"]          # a compare writes nothing


def test_a_staged_reissue_still_has_its_text_compared(ws):
    """H08 verify: an upload set aside as a revision ("Decide later") stays out of the plan set, but a compare that
    names its page (an agent's compare_sheets) still reads its text: the retyped dimension is reported."""
    c, tmp, fx = ws
    upload(c, fx, BID, ADD1)
    r = c.post("/api/projects/p1/documents/staging", json={"files": [ADD1], "staged": True})
    assert r.status_code == 200, r.text
    cmp = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": key(BID, 3), "incoming": key(ADD1, 2)}).json()
    texts = [(t.get("before"), t.get("after")) for rg in cmp["regions"] for t in rg.get("text_changes") or []]
    assert ("20'-0\"", "26'-0\"") in texts, texts
def test_a_carried_wall_run_keeps_its_drawn_length_beside_its_priced_wall_area(ws):
    """A wall run is drawn in LF and priced in SF (height 9 ft): the suggestion's trail keeps both, so the canvas says
    "16 LF", never "16 LF (was 144)" (verify-a, H01 replay)."""
    c, tmp, fx = ws
    upload(c, fx, BID, ADD1)
    seed(tmp, [shape("w80", key(BID, 3), [a2(80, 0), a2(80, 16)], cond="wall", role="linear")], [key(BID, 3)],
         conditions=[{"id": "wall", "name": "WALL-1", "trade": "general", "measure_kind": "linear", "params": {"height_ft": 9}, "height_ft": 9}])
    record(c, ADD1, "1", {key(ADD1, 2): key(BID, 3)})
    carry(c, [(key(BID, 3), key(ADD1, 2))])
    sug = suggestions(ann(tmp), "w80")
    fit = sug["origin"]["refit"]
    assert fit["before"] == {"qty": pytest.approx(144, rel=0.01), "unit": "SF"}, fit
    assert fit["before_measure"]["unit"] == "LF" and fit["before_measure"]["qty"] == pytest.approx(16, rel=0.01), fit
    assert sug["origin"]["carried"]["before_measure"]["unit"] == "LF"


def test_addendum_2_splits_109_and_proposes_the_new_room_111(ws):
    c, tmp, fx = ws
    upload(c, fx, BID, ADD2)
    seed(tmp, [shape("r109", key(BID, 2), rect(a1, 90, 22, 120, 40), label="109")], [key(BID, 2)])
    record(c, ADD2, "2", {key(ADD2, 3): key(BID, 2)})
    out = carry(c, [(key(BID, 2), key(ADD2, 3))])
    assert out["new"] == 1, out
    doc = ann(tmp)
    s109 = suggestions(doc, "r109")
    assert s109["origin"]["refit"]["state"] == "refit", s109["origin"]["refit"]
    assert near(area(s109), 270), area(s109)
    (new,) = [s for s in doc["shapes"] if (s.get("origin") or {}).get("refit", {}).get("state") == "new"]
    assert new["label"] == "111" and near(area(new), 270) and new["condition_id"] == "flr"
    assert "replaces_shape_id" not in new["origin"] and new["origin"]["reviewed"] is False


def test_keeping_both_pieces_of_a_split_room_keeps_the_ledger_whole(ws):
    """H07 verify: after the estimator keeps 109 (270 SF) and the new 111 (270 SF), the ledger's condition row reads
    540 → 540, as the canvas and the estimate do — not 540 → 270 (both pieces were folded into one line)."""
    c, tmp, fx = ws
    upload(c, fx, BID, ADD2)
    seed(tmp, [shape("r109", key(BID, 2), rect(a1, 90, 22, 120, 40), label="109")], [key(BID, 2)])
    record(c, ADD2, "2", {key(ADD2, 3): key(BID, 2)})
    carry(c, [(key(BID, 2), key(ADD2, 3))])
    doc = ann(tmp)
    ids = [s["id"] for s in doc["shapes"] if (s.get("origin") or {}).get("reviewed") is False]
    assert len(ids) == 2, ids
    r = c.post("/api/projects/p1/canvas/shape-review", json={"op": "keep", "shape_ids": ids, "reason": "test"})
    assert r.status_code == 200, r.text
    led = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": key(BID, 2), "incoming": key(ADD2, 3)}).json()["ledger"]
    (row,) = [r for r in led["reconciliation"] if r["condition"] == "FLR-1"]
    assert row["before"] == pytest.approx(540, rel=0.01) and row["after"] == pytest.approx(540, rel=0.01), row
    lines = [ln for e in led["entries"] for ln in e.get("lines") or []]
    assert any(ln.get("before") == 0 and ln.get("after") == pytest.approx(270, rel=0.01) for ln in lines), lines


def test_asi_vestibule_cuts_101_to_400(ws):
    c, tmp, fx = ws
    upload(c, fx, BID, ASI)
    seed(tmp, [shape("r101", key(BID, 2), rect(a1, 0, 0, 30, 16), label="101")], [key(BID, 2)])
    record(c, ASI, "1", {key(ASI, 2): key(BID, 2)}, kind="asi")
    carry(c, [(key(BID, 2), key(ASI, 2))])
    s101 = suggestions(ann(tmp), "r101")
    assert s101["origin"]["refit"]["state"] == "refit", s101["origin"]["refit"]
    assert near(area(s101), 400), area(s101)


def test_revision_2_footing_grows_to_f3_and_a_freehand_area_is_never_silently_refit(ws):
    c, tmp, fx = ws
    upload(c, fx, BID, REV2)
    seed(tmp, [shape("c3", key(BID, 6), rect(a1, 58, 38, 62, 42), cond="ftg", label="C-3"),
               # an allowance drawn on nothing, across the footing's change
               shape("allow", key(BID, 6), rect(a1, 56.3, 36.7, 61.1, 39.4), cond="allow")], [key(BID, 6)])
    record(c, REV2, "2", {key(REV2, 7): key(BID, 6)}, kind="revision")
    carry(c, [(key(BID, 6), key(REV2, 7))])
    doc = ann(tmp)
    c3 = suggestions(doc, "c3")
    assert c3["origin"]["refit"]["state"] == "refit" and near(area(c3), 25), (c3["origin"]["refit"], area(c3))
    al = suggestions(doc, "allow")
    assert al["origin"]["refit"]["state"] in ("moved", "uncertain"), al["origin"]["refit"]
    assert al["verts_norm"] == next(s for s in doc["shapes"] if s["id"] == "allow")["verts_norm"]


def test_counts_a_removed_symbol_and_the_symbols_an_addendum_adds(ws):
    c, tmp, fx = ws
    upload(c, fx, BID, ADD2, REV2)
    A = [(22.5, 11), (7.5, 5), (94, 27)]
    B = [(5, 19), (15, 19)]
    shapes = [shape(f"a{i}", key(BID, 5), [a1(x, y)], cond="fixa", role="count") for i, (x, y) in enumerate(A)]
    shapes += [shape(f"b{i}", key(BID, 5), [a1(x, y)], cond="fixb", role="count") for i, (x, y) in enumerate(B)]
    conds = [{"id": "fixa", "name": "FIX-A"}, {"id": "fixb", "name": "FIX-B"}]
    seed(tmp, shapes, [key(BID, 5)], conditions=conds)
    # Addendum 2 E1.1: 4 type A in 111 and 2 type B in the corridor, none counted yet (B15)
    cmp = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": key(BID, 5), "incoming": key(ADD2, 4)}).json()
    got = {}
    for x in cmp.get("possible_new") or []:
        got[x["condition_id"]] = got.get(x["condition_id"], 0) + x["n"]
    assert got == {"fixa": 4, "fixb": 2}, cmp.get("possible_new")
    led = cmp["ledger"]
    assert led["possible_new"] == 6
    rows = {r["condition_id"]: r for r in led["reconciliation"]}
    assert rows["fixa"]["possible_new"] == 4 and rows["fixb"]["possible_new"] == 2
    # two count conditions are two rows (B31)
    assert rows["fixa"]["unit"] == rows["fixb"]["unit"] == "EA"
    # Revision 2 E1.1 removes the type A at (22.5, 11)
    record(c, REV2, "2", {key(REV2, 6): key(BID, 5)}, kind="revision")
    carry(c, [(key(BID, 5), key(REV2, 6))])
    gone = suggestions(ann(tmp), "a0")
    assert gone["origin"]["refit"]["state"] == "removed", gone["origin"]["refit"]


def test_a_count_under_a_room_tag_that_moves_stays_counted(ws):
    """H07 verify: the type A troffer at (90, 8) sits under room 105's tag; Addendum 2 moves the tag 3 ft east (the
    wall moved), not the troffer. The count stays ``moved``, never "symbol gone"."""
    c, tmp, fx = ws
    upload(c, fx, BID, ADD2)
    A = [(90, 8), (74, 8), (96, 8)]
    shapes = [shape(f"a{i}", key(BID, 5), [a1(x, y)], cond="fixa", role="count") for i, (x, y) in enumerate(A)]
    seed(tmp, shapes, [key(BID, 5)], conditions=[{"id": "fixa", "name": "FIX-A"}])
    record(c, ADD2, "2", {key(ADD2, 4): key(BID, 5)})
    carry(c, [(key(BID, 5), key(ADD2, 4))])
    sugg = suggestions(ann(tmp))
    assert "a0" in sugg, sorted(sugg)          # the troffer sits in the changed region of the moved wall
    for i in range(len(A)):
        s = sugg.get(f"a{i}")
        if s is not None:      # absent: it crosses no changed ink and moved as it was
            assert s["origin"]["refit"]["state"] == "moved", (A[i], s["origin"]["refit"])


def test_a_persons_carry_confirms_the_scale_and_the_message_names_who_set_one(ws):
    c, tmp, fx = ws
    upload(c, fx, BID, ADD1)
    seed(tmp, [shape("r104", key(BID, 3), rect(a2, 60, 0, 80, 16))], [key(BID, 3)])
    record(c, ADD1, "1", {key(ADD1, 2): key(BID, 3)})
    out = carry(c, [(key(BID, 3), key(ADD1, 2))])
    rec = next(s for s in ann(tmp)["sheets"] if s["sheet_id"] == key(ADD1, 2))
    assert rec["scale_origin"]["confirmed"] is True and rec["scale_origin"]["method"] == "slip_sheet", rec
    assert "the same scale holds" in out["runs"][0]["scale_note"]
    from agent_runtime import calibration
    import fastapi
    with pytest.raises(fastapi.HTTPException) as e:
        calibration.require_supported({"calibration": calibration.context(
            {"scale_origin": {"confirmed": False, "method": "slip_sheet", "actor": "Local estimator",
                              "carried_from": key(BID, 3)}})}, "floor_area")
    assert "an agent" not in e.value.detail and "carried from" in e.value.detail and "Local estimator" in e.value.detail
    # it says why it asks and where a person confirms it, not the agent's set_scale path (verify-a, H03 replay)
    assert "set_scale" not in e.value.detail and "Scale chip" in e.value.detail
    with pytest.raises(fastapi.HTTPException) as e:
        calibration.require_supported({"calibration": calibration.context(
            {"scale_origin": {"confirmed": False, "method": "slip_sheet", "actor": "Local estimator", "carried_from": key(BID, 3),
                              "why": "the new sheet is drawn at 0.986× the earlier one"}})}, "floor_area")
    assert "drawn at 0.986× the earlier one" in e.value.detail


def test_758_a_carry_keeps_who_confirmed_the_scale(ws):
    """An agent-confirmed scale stays the agent's on the revised sheet; a person's stays that person's; the carrier is
    recorded beside it (owner 2026-12-11: always know who confirmed a scale)."""
    import json
    c, tmp, fx = ws
    upload(c, fx, BID, ADD1)
    seed(tmp, [shape("r104", key(BID, 3), rect(a2, 60, 0, 80, 16))], [key(BID, 3)])
    path = tmp / "p1" / "takeoff_canvas" / "annotations.json"
    doc = json.loads(path.read_text())
    base = next(s for s in doc["sheets"] if s["sheet_id"] == key(BID, 3))
    base["scale_origin"] = {**(base.get("scale_origin") or {}), "confirmed": True, "actor": "agent", "via": "mcp/agent",
                            "confirmed_by": "agent", "on_behalf_of": "Pat"}
    path.write_text(json.dumps(doc))
    record(c, ADD1, "1", {key(ADD1, 2): key(BID, 3)})
    out = carry(c, [(key(BID, 3), key(ADD1, 2))])
    o = next(s for s in ann(tmp)["sheets"] if s["sheet_id"] == key(ADD1, 2))["scale_origin"]
    assert o["confirmed"] is True and o["confirmed_by"] == "agent" and o["via"] == "mcp/agent", o
    assert o["on_behalf_of"] == "Pat" and o["carried_by"] and o["carried_by"] != "agent", o
    assert "confirmed by an agent" in out["runs"][0]["scale_note"]
    import main
    assert main._agent_confirmed(o) and not main._person_confirmed(o)


def test_a_second_carry_reaches_takeoff_two_issues_back_and_rebases_waiting_suggestions(ws):
    c, tmp, fx = ws
    upload(c, fx, BID, ADD1, ADD2)
    seed(tmp, [shape("r104", key(BID, 3), rect(a2, 60, 0, 80, 16), label="104"),
               shape("r105", key(BID, 3), rect(a2, 80, 0, 100, 16), label="105"),
               shape("r108", key(BID, 3), rect(a2, 60, 22, 90, 40), label="108")], [key(BID, 3)])
    record(c, ADD1, "1", {key(ADD1, 2): key(BID, 3)})
    carry(c, [(key(BID, 3), key(ADD1, 2))])            # 104, 105 wait as suggestions on Add 1 A2.1; 108 moved
    record(c, ADD2, "2", {key(ADD2, 2): key(ADD1, 2)})
    plan = c.get("/api/projects/p1/canvas/slip-sheet/plan", params={"files": [ADD2]}).json()
    row = next(r for r in plan["pairs"] if r["incoming"] == key(ADD2, 2))
    assert row["base"] == key(ADD1, 2) and row["shapes_on_base"] == 3 and row["chain"] == [{"key": key(BID, 3), "shapes": 2}]
    cmp = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": key(ADD1, 2), "incoming": key(ADD2, 2)}).json()
    assert cmp["shapes_to_carry"] == row["shapes_on_base"]          # Compare and the Slip-sheet say one number (B52)
    out = carry(c, [(key(ADD1, 2), key(ADD2, 2))])
    assert out["rebased"] == 2, out
    doc = ann(tmp)
    pend = [s for s in doc["shapes"] if (s.get("origin") or {}).get("reviewed") is False]
    assert not [s for s in pend if s["sheet_id"] in (key(ADD1, 2), key(BID, 3))], "no suggestion left on a superseded page"
    by = {s["origin"].get("replaces_shape_id"): s for s in pend if s["origin"].get("replaces_shape_id")}
    assert set(by) >= {"r104", "r105"} and all(by[k]["sheet_id"] == key(ADD2, 2) for k in ("r104", "r105"))
    assert near(area(by["r104"]), 416) and near(area(by["r105"]), 224)
    assert next(s for s in doc["shapes"] if s["id"] == "r108")["sheet_id"] == key(ADD2, 2)


def test_undo_a_carry_returns_the_takeoff_exactly_and_keeps_the_record(ws):
    c, tmp, fx = ws
    upload(c, fx, BID, ADD1)
    seed(tmp, [shape("r104", key(BID, 3), rect(a2, 60, 0, 80, 16)), shape("r108", key(BID, 3), rect(a2, 60, 22, 90, 40))],
         [key(BID, 3)])
    record(c, ADD1, "1", {key(ADD1, 2): key(BID, 3)})
    before = ann(tmp)
    out = carry(c, [(key(BID, 3), key(ADD1, 2))])
    r = c.post("/api/projects/p1/canvas/slip-sheet/undo", json={"carry_id": out["carry_id"]})
    assert r.status_code == 200, r.text
    assert r.json()["moved_back"] == 1 and r.json()["suggestions_removed"] == 1
    after = ann(tmp)
    strip = lambda d: sorted((s["id"], s["sheet_id"], json.dumps(s["verts_norm"]), json.dumps(s.get("computed"), sort_keys=True))
                             for s in d["shapes"])
    assert strip(after) == strip(before)
    assert not after.get("slip_sheets")
    assert c.get("/api/projects/p1/addenda").json()["addenda"], "the record stays"
    (rec,) = c.get("/api/projects/p1/addenda").json()["addenda"]
    assert any(p.get("revises") == key(BID, 3) for p in rec["pages"]), "the pairing stays"
    # a second undo of the same carry has nothing to do
    assert c.post("/api/projects/p1/canvas/slip-sheet/undo", json={"carry_id": out["carry_id"]}).status_code == 409


def test_ledger_is_per_condition_and_keeps_before_when_carried_shapes_are_redrawn(ws):
    c, tmp, fx = ws
    upload(c, fx, BID, ADD1)
    seed(tmp, [shape("r104", key(BID, 3), rect(a2, 60, 0, 80, 16), label="104"),
               shape("r105", key(BID, 3), rect(a2, 80, 0, 100, 16), label="105"),
               shape("roof", key(BID, 3), rect(a2, 60, 22, 90, 40), cond="roof")], [key(BID, 3)],
         conditions=[{"id": "flr", "name": "VCT-1"}, {"id": "roof", "name": "ROOF-1"}])
    record(c, ADD1, "1", {key(ADD1, 2): key(BID, 3)})
    carry(c, [(key(BID, 3), key(ADD1, 2))])
    # the estimator deletes the originals and their suggestions and redraws 104 / 105 at the new size (B32)
    doc = ann(tmp)
    doc["shapes"] = [s for s in doc["shapes"] if s["id"] not in ("r104", "r105") and not (s.get("origin") or {}).get("replaces_shape_id")]
    doc["shapes"] += [shape("n104", key(ADD1, 2), rect(a2, 60, 0, 86, 16)), shape("n105", key(ADD1, 2), rect(a2, 86, 0, 100, 16))]
    from canvas_metrics import recompute
    recompute("p1", doc)
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    led = c.get("/api/projects/p1/canvas/sheet-compare", params={"base": key(BID, 3), "incoming": key(ADD1, 2)}).json()["ledger"]
    rows = {r["condition"]: r for r in led["reconciliation"]}
    assert set(rows) == {"VCT-1", "ROOF-1"}                            # two rows, not one SF sum (B31)
    assert rows["VCT-1"]["before"] == pytest.approx(640, rel=0.01) and rows["VCT-1"]["after"] == pytest.approx(640, rel=0.01)
    assert abs(rows["VCT-1"]["delta"]) < 1 and rows["VCT-1"]["reconciles"]


def test_carried_suggestions_are_not_double_counts_nor_ai_drafts(ws):
    c, tmp, fx = ws
    upload(c, fx, BID, ADD1)
    seed(tmp, [shape("r104", key(BID, 3), rect(a2, 60, 0, 80, 16)), shape("r105", key(BID, 3), rect(a2, 80, 0, 100, 16))],
         [key(BID, 3)])
    record(c, ADD1, "1", {key(ADD1, 2): key(BID, 3)})
    carry(c, [(key(BID, 3), key(ADD1, 2))])
    r = c.get("/api/projects/p1/overlaps").json()
    assert r["summary"]["open"] == 0, r["summary"]
    assert "AI draft" not in json.dumps(r)
    for p in r["overlaps"]:
        assert not p["older"]["ai"] and not p["newer"]["ai"]
    # a genuine duplicate drawn by hand on the new sheet over a kept takeoff still flags
    doc = ann(tmp)
    sug = suggestions(doc, "r104")
    sug["origin"]["reviewed"] = True
    doc["shapes"] = [s for s in doc["shapes"] if s["id"] != "r104"]
    doc["shapes"].append(shape("dup", key(ADD1, 2), rect(a2, 62, 2, 84, 14)))
    doc["rev"] += 1
    from canvas_metrics import recompute
    recompute("p1", doc)
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    r = c.get("/api/projects/p1/overlaps").json()
    assert any(p["status"] == "open" and "dup" in (p["older"]["shape_id"], p["newer"]["shape_id"]) for p in r["overlaps"]), r


# ── 2.8 whole-addendum compare report ─────────────────────────────────────────

def test_addendum_2_compare_report_lists_its_changed_and_new_sheets_and_saves_tiles(ws):
    c, tmp, fx = ws
    upload(c, fx, BID, ADD2)
    seed(tmp, [shape("r109", key(BID, 2), rect(a1, 90, 22, 120, 40), label="109")], [key(BID, 2)])
    record(c, ADD2, "2", {key(ADD2, 2): key(BID, 3), key(ADD2, 3): key(BID, 2), key(ADD2, 4): key(BID, 5)})
    assert c.post("/api/projects/p1/sheet-revisions/link", json={"sheet_id": key(ADD2, 5), "mark_new": True}).status_code == 200
    (rec,) = c.get("/api/projects/p1/addenda").json()["addenda"]
    r = c.get(f"/api/projects/p1/addenda/{rec['id']}/compare-report")
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["summary"]["changed_sheets"] == 3 and rep["summary"]["new_sheets"] == 1, rep["summary"]
    words = " | ".join(x["summary"] for s in rep["sheets"] for x in s["regions"])
    assert "door" in words and "wall" in words, words
    a11 = next(s for s in rep["sheets"] if s["incoming"] == key(ADD2, 3))
    assert any(t["shape_id"] == "r109" for t in a11["takeoffs"])
    # the record keeps a tile per compared sheet
    (rec,) = c.get("/api/projects/p1/addenda").json()["addenda"]
    tiles = rec["saved_compares"]
    assert len(tiles) == 3 and all(t["changes"] >= 1 and t["words"] for t in tiles)
    csv_r = c.get(f"/api/projects/p1/addenda/{rec['id']}/compare-report", params={"format": "csv"})
    assert csv_r.status_code == 200 and "Outside any cloud" in csv_r.text and key(ADD2, 5) in csv_r.text
    pdf = c.get(f"/api/projects/p1/addenda/{rec['id']}/compare-report", params={"format": "pdf"})
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"



def test_a_scan_re_plotted_at_another_size_still_asks_for_its_scale_and_says_re_measure(ws):
    c, tmp, fx = ws
    upload(c, fx, "scanned_bid_A1.1.pdf", "scanned_rev_A1.1.pdf")
    seed(tmp, [shape("r104s", "scanned_bid_A1.1.pdf", rect(a1, 60, 0, 80, 16))], ["scanned_bid_A1.1.pdf"])
    record(c, "scanned_rev_A1.1.pdf", "2", {"scanned_rev_A1.1.pdf": "scanned_bid_A1.1.pdf"})
    out = carry(c, [("scanned_bid_A1.1.pdf", "scanned_rev_A1.1.pdf")])
    rec = next(s for s in ann(tmp)["sheets"] if s["sheet_id"] == "scanned_rev_A1.1.pdf")
    # drawn 1.5 % larger: the carried scale is not proven, so the person confirms it (H03, plan 0.8)
    assert rec["scale_origin"]["confirmed"] is False, rec
    assert "confirm it on the sheet" in out["runs"][0]["scale_note"]
    sug = suggestions(ann(tmp), "r104s")
    assert sug["origin"]["refit"]["state"] == "remeasure"          # a scan has no linework to re-fit on
    assert "computed" not in sug or not sug["computed"].get("area_sf") or sug.get("quantity_status")


def test_slip_sheet_names_pages_and_leaves_document_pages_out(ws):
    """verify-b H04/H05: the Slip-sheet listed the addendum's narrative letter as a sheet to pair ("— addendum_01 p.1",
    "the Plan Indexer has not read this file") and offered other records' narratives as earlier sheets; the carry's scale
    note named raw keys ("clinic_bid_set.pdf#3"); a sheet whose scale was picked on the canvas carried no scale name, so
    the Plan set said "calibrated · set by hand" on the new sheet."""
    c, tmp = ws[0], ws[1]
    fx = ws[2]
    upload(c, fx, BID, ADD1)
    doc = seed(tmp, [shape("r108", key(BID, 3), rect(a2, 60, 22, 90, 40), label="108")], [key(BID, 3)])
    # the scale picked on the canvas: its name lives on the origin only
    doc["sheets"][0].pop("scale_label")
    doc["sheets"][0]["scale_origin"]["selected_label"] = "1/8\" = 1'-0\""
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    record(c, ADD1, "1", {key(ADD1, 2): key(BID, 3)})
    rec = c.get("/api/projects/p1/addenda").json()["addenda"][0]
    docs = {p["sheet_id"] for p in rec["pages"] if p["status"] == "document"}
    assert docs == {ADD1}, rec["pages"]
    plan = c.get("/api/projects/p1/canvas/slip-sheet/plan", params={"files": [ADD1]}).json()
    assert [r["incoming"] for r in plan["pairs"]] == [key(ADD1, 2)], plan["pairs"]
    assert not docs & {o["key"] for o in plan["base_options"]}
    assert all("Plan Indexer" not in (r.get("reason") or "") for r in plan["pairs"])
    out = carry(c, [(key(BID, 3), key(ADD1, 2))])
    note = out["runs"][0]["scale_note"]
    assert ".pdf" not in note and "clinic_bid_set p.3" in note, note
    sheet = next(s for s in ann(tmp)["sheets"] if s["sheet_id"] == key(ADD1, 2))
    assert sheet["scale_origin"]["selected_label"] == "1/8\" = 1'-0\"" and sheet["scale_origin"]["confirmed"] is True


# ── review fixes (PR #1112): the carry's re-base, undo and quantities ────────────────────────────────────────────────

def test_deleting_an_addendum_takes_its_carry_back_and_restores_the_suggestions_it_rebased(ws):
    import revision_api
    c, tmp, fx = ws
    upload(c, fx, BID, ADD1, ADD2)
    seed(tmp, [shape("r104", key(BID, 3), rect(a2, 60, 0, 80, 16), label="104"),
               shape("r105", key(BID, 3), rect(a2, 80, 0, 100, 16), label="105")], [key(BID, 3)])
    record(c, ADD1, "1", {key(ADD1, 2): key(BID, 3)})
    carry(c, [(key(BID, 3), key(ADD1, 2))])
    waiting = {s["id"] for s in ann(tmp)["shapes"] if (s.get("origin") or {}).get("reviewed") is False}
    assert len(waiting) == 2
    record(c, ADD2, "2", {key(ADD2, 2): key(ADD1, 2)})
    assert carry(c, [(key(ADD1, 2), key(ADD2, 2))])["rebased"] == 2
    revision_api.undo_carries("p1", {key(ADD2, 2)})
    doc = ann(tmp)
    back = {s["id"]: s for s in doc["shapes"] if s["id"] in waiting}
    assert set(back) == waiting and all(s["sheet_id"] == key(ADD1, 2) for s in back.values())
    assert not doc.get("carry_rebased")


def test_undo_moves_an_edited_carried_shape_back_through_the_alignment_not_to_its_old_outline(ws):
    c, tmp, fx = ws
    upload(c, fx, BID, ADD1)
    seed(tmp, [shape("r108", key(BID, 3), rect(a2, 60, 22, 90, 40))], [key(BID, 3)])
    record(c, ADD1, "1", {key(ADD1, 2): key(BID, 3)})
    before = next(s for s in ann(tmp)["shapes"] if s["id"] == "r108")["verts_norm"]
    out = carry(c, [(key(BID, 3), key(ADD1, 2))])
    doc = ann(tmp)
    s = next(s for s in doc["shapes"] if s["id"] == "r108")
    assert s["origin"]["carried"]["to_hash"]
    s["verts_norm"] = [[x + 0.01, y] for x, y in s["verts_norm"]]       # the estimator nudged it on the new sheet
    (tmp / "p1" / "takeoff_canvas" / "annotations.json").write_text(json.dumps(doc))
    assert c.post("/api/projects/p1/canvas/slip-sheet/undo", json={"carry_id": out["carry_id"]}).status_code == 200
    after = next(s for s in ann(tmp)["shapes"] if s["id"] == "r108")
    assert after["sheet_id"] == key(BID, 3)
    assert after["verts_norm"] != before                                  # the edit comes back with it
    assert after["verts_norm"][0][0] == pytest.approx(before[0][0] + 0.01, abs=0.003)


def test_only_a_suggestion_whose_original_this_carry_carries_is_rebased():
    import revision_api as ra
    doc = {"shapes": [
        {"id": "orig-a", "sheet_id": "bid.pdf#3"},
        {"id": "orig-b", "sheet_id": "other.pdf#2"},
        {"id": "sug-a", "sheet_id": "add1.pdf#2", "origin": {"reviewed": False, "replaces_shape_id": "orig-a",
                                                             "carried": {"from_sheet": "bid.pdf#3"}}},
        {"id": "sug-b", "sheet_id": "add1.pdf#2", "origin": {"reviewed": False, "replaces_shape_id": "orig-b",
                                                             "carried": {"from_sheet": "other.pdf#2"}}},
        {"id": "kept", "sheet_id": "add1.pdf#2", "origin": {"reviewed": True, "replaces_shape_id": "orig-a",
                                                            "carried": {"from_sheet": "bid.pdf#3"}}},
    ]}
    superseded = {"add1.pdf#2", "bid.pdf#3"}
    assert ra._stale_suggestions(doc, superseded, {"bid.pdf#3", "add1.pdf#2"}) == {"sug-a"}
    assert ra._stale_suggestions(doc, superseded, {"add1.pdf#2"}) == set()     # a hand-picked pair: nothing dropped


def test_a_wall_surface_proposal_is_its_new_run_times_its_height_never_the_copied_wall_sf():
    import revision_api as ra
    upp = 0.1
    src = {"id": "w1", "sheet_id": "b.pdf", "condition_id": "c1", "measure_role": "surface_area",
           "verts_norm": [[0.1, 0.5], [0.2, 0.5]], "computed": {"wall_sf": 999.0, "wall_sf_net": 999.0, "area_sf": 999.0}}
    ann_ = {"shapes": [src], "conditions": [{"id": "c1", "height_ft": 9, "sides": 2}]}
    out = {"hits": [{"shape_id": "w1", "qty": 999.0, "unit": "SF"}]}
    fits = {"w1": {"state": "refit", "verts": [[0.1, 0.5], [0.3, 0.5]]}}   # page fractions
    ra._hits_proposed(out, fits, ann_, (1000.0, 1000.0), upp)
    (h,) = out["hits"]
    assert h["proposed_unit"] == "SF" and h["proposed"] == pytest.approx(200 * upp * 9 * 2)


def test_metric_lengths_are_metres_from_the_feet_scale():
    import revision_classify as rcl
    assert rcl.fmt_length(100, 1.0, "metric") == "30.48 m"
    assert rcl.fmt_length(12, 1.0) == "12'-0\""


def test_door_and_touch_passes_skip_a_huge_region():
    import revision_classify as rcl
    arcs = [(i * 10.0, 0.0, i * 10.0 + 5, 5.0) for i in range(rcl.TOUCH_MAX + 1)]
    keys = {rcl._seg_key(s, 1.0) for s in arcs}
    assert rcl.find_doors(arcs, keys) == 0


def test_the_bucketed_line_queries_find_every_line_the_all_pairs_scan_found():
    import random
    import revision_refit as rr
    rnd = random.Random(7)
    lines = []
    for _ in range(600):
        th = rnd.choice([0.0, math.pi / 2, math.radians(rnd.uniform(0, 180))]) + math.radians(rnd.uniform(-2, 2))
        x, y, L = rnd.uniform(0, 5000), rnd.uniform(0, 3500), rnd.uniform(20, 800)
        ln = rr.Line.of_seg((x, y, x + L * math.cos(th), y + L * math.sin(th)))
        if ln is not None:
            lines.append(ln)
    ls = rr.LineSet(lines)
    for q in lines[:150]:
        for tol in (2.0, 25.0):
            want = {id(o) for o in ls.parallel(q.th) if abs(rr._in_frame(o, q.th, None)[0] - q.c) <= tol}
            got = {id(o) for o in ls.near(q.th, q.c, tol)}
            assert want <= got
    # the centre lines are the ones the all-pairs scan found
    faces = [rr.Line(0.0, 100.0 + 9 * (i % 2), 0, 400) for i in range(2)] + lines[:200]
    got = sorted((round(x.c, 3), round(x.t0, 3), round(x.t1, 3)) for x in rr.centre_lines(faces, 18.0))
    assert (round(104.5, 3), 0.0, 400.0) in got


def test_scale_confirmer_and_revision_carrier_are_distinct_people(ws):
    c, tmp, fx = ws
    upload(c, fx, BID, ADD1)
    seed(tmp, [shape("r104", key(BID, 3), rect(a2, 60, 0, 80, 16))], [key(BID, 3)])
    path = tmp / "p1" / "takeoff_canvas" / "annotations.json"
    doc = json.loads(path.read_text())
    base = next(s for s in doc["sheets"] if s["sheet_id"] == key(BID, 3))
    base["scale_origin"] = {"confirmed": True, "actor": "Reviewer", "confirmed_by": "Reviewer"}
    path.write_text(json.dumps(doc))
    record(c, ADD1, "1", {key(ADD1, 2): key(BID, 3)})
    out = carry(c, [(key(BID, 3), key(ADD1, 2))])
    origin = next(s for s in ann(tmp)["sheets"] if s["sheet_id"] == key(ADD1, 2))["scale_origin"]
    assert origin["confirmed_by"] == "Reviewer" and origin["carried_by"] != "Reviewer"
    assert "confirmed by Reviewer" in out["runs"][0]["scale_note"]
    import main
    assert main._person_confirmed(origin) and not main._agent_confirmed(origin)
