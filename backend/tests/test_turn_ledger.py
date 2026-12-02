"""The per-turn change ledger: what an assistant turn changed is diffed in code and never silent (2026-11-06).

Fictional fixtures only. What broke on the hosted app (Coffee Shop, a new customer's run, 2026-11-05):
- asked for four fixes it did one, and changed an unrelated base (FTB-2 79 -> 159 LF) without mentioning it;
- a later turn left a duplicate base set (16 runs on 8 walls);
- eight prices in one message: one applied, seven dropped, nothing said.
"""
import turn_ledger as tl

SQ = [[0.1, 0.1], [0.4, 0.1], [0.4, 0.4], [0.1, 0.4]]
EAST = [[0.4, 0.1], [0.6, 0.1], [0.6, 0.4], [0.4, 0.4]]
WALL = [[0.1, 0.1], [0.4, 0.1]]
WALL2 = [[0.4, 0.1], [0.4, 0.4]]

CONDS = [{"id": "c-ft1", "finish_tag": "FT-1", "name": "Porcelain"},
         {"id": "c-ft2", "finish_tag": "FT-2", "name": "Quarry"},
         {"id": "c-ftb1", "finish_tag": "FTB-1", "name": "Cove base"},
         {"id": "c-ftb2", "finish_tag": "FTB-2", "name": "Cove base"},
         {"id": "c-wt3", "finish_tag": "WT-3", "name": "Wall tile"}]


def shape(sid, cid, verts, *, sf=None, lf=None, role="floor_area", pending=True, **kw):
    computed = {"area_sf": sf} if sf is not None else {"perimeter_lf": lf}
    return {"id": sid, "condition_id": cid, "sheet_id": "s1", "measure_role": role, "verts_norm": verts,
            "computed": computed, "origin": {"reviewed": False} if pending else {}, **kw}


def ann(*shapes):
    return {"conditions": CONDS, "shapes": list(shapes), "sheets": []}


BEFORE = ann(shape("f1", "c-ft1", SQ, sf=900), shape("f2", "c-ft2", EAST, sf=300),
             shape("b1", "c-ftb1", WALL, lf=30, role="linear"), shape("b2", "c-ftb2", WALL2, lf=79, role="linear"))


def snap(a, priced=None):
    s = tl.snapshot_of(a, priced)
    s["_ann"] = a
    return s


# ── the ledger ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_quantities_per_condition_count_pencil_skip_rejected_and_subtract_free_deducts():
    a = ann(shape("f1", "c-ft1", SQ, sf=900), shape("f1b", "c-ft1", EAST, sf=100, pending=False),
            shape("x", "c-ft1", EAST, sf=500, origin={"rejected": True}),
            shape("d", "c-ft1", SQ, sf=50, role="deduct"), shape("d2", "c-ft1", SQ, sf=40, role="deduct", cuts_shape_id="f1"),
            shape("b2", "c-ftb2", WALL2, lf=79, role="linear"))
    q = tl.takeoff_quantities(a)
    assert q["c-ft1|SF"]["qty"] == 950 and q["c-ft1|SF"]["pending"] == 3 and q["c-ft1|SF"]["shapes"] == 4
    assert q["c-ftb2|LF"]["qty"] == 79 and q["c-ftb2|LF"]["label"] == "FTB-2 Cove base"


def test_the_diff_names_every_moved_quantity_and_estimate_line():
    def priced(price, total):
        return {"lines": [{"id": "EL-1", "scope_item_ref": "ft1", "finish_tag": "FT-1", "item": "Porcelain", "role": "finish",
                           "unit": "sf", "qty": 900, "unit_price": price, "extended": round(900 * price, 2)},
                          {"id": "EL-2", "scope_item_ref": "ft2", "finish_tag": "FT-2", "item": "Quarry", "role": "finish",
                           "unit": "sf", "qty": 300, "unit_price": 2.0, "extended": 600.0}],
                "totals": {"bid_total": total}}
    after = ann(shape("f1", "c-ft1", SQ, sf=900), shape("f2", "c-ft2", EAST, sf=300),
                shape("b1", "c-ftb1", WALL, lf=30, role="linear"), shape("b2", "c-ftb2", WALL2, lf=159, role="linear"),
                shape("w3", "c-wt3", WALL, lf=40, role="surface_area"))
    changes = tl.diff(snap(BEFORE, priced(2.0, 2400.0)), snap(after, priced(2.28, 2652.0)))
    by = {c["label"]: c for c in changes}
    assert by["FTB-2 Cove base"]["before"] == 79 and by["FTB-2 Cove base"]["after"] == 159
    assert by["WT-3 Wall tile"]["new"] is True
    line = by["FT-1 Porcelain"]
    assert line["kind"] == "estimate_line" and line["unit_price_before"] == 2.0 and line["unit_price_after"] == 2.28
    assert by["Estimate total"]["after"] == 2652.0
    assert "FT-2 Quarry" not in by and "FT-1 Porcelain" in by        # an unchanged line is not a change
    assert tl.fmt_change(by["FTB-2 Cove base"]) == "FTB-2 Cove base 79 -> 159 LF"


# ── nothing the person did not ask for is silent ────────────────────────────────────────────────────────────────

COFFEE_SHOP_ASK = ("Add room 103 to FT-2, split the dining room so the strip behind the counter is FT-2, carry WT-3 at 7'-6\", "
              "and take WT-1/WT-2 off the A610 elevations.")


def _after_wall_tile_only():
    # the turn did one of the four: WT-3, and moved FTB-2 79 -> 159 LF nobody asked about
    return ann(shape("f1", "c-ft1", SQ, sf=900), shape("f2", "c-ft2", EAST, sf=300),
               shape("b1", "c-ftb1", WALL, lf=30, role="linear"), shape("b2", "c-ftb2", WALL2, lf=159, role="linear"),
               shape("w3", "c-wt3", WALL, lf=388.4, role="surface_area"))


def test_an_unrequested_change_the_reply_leaves_out_is_named_in_code():
    reply = "WT-3 is carried at 7'-6\": 388.4 SF gross."
    text, ledger = tl.finish(snap(BEFORE), snap(_after_wall_tile_only()), "Carry WT-3 at 7'-6\" from the schedule", reply, [])
    assert text.startswith(reply)
    assert "which you did not ask for: FTB-2 Cove base 79 -> 159 LF" in text
    asked = {c["label"]: c["asked"] for c in ledger["changes"]}
    assert asked == {"FTB-2 Cove base": "unrequested", "WT-3 Wall tile": "requested"}
    assert ledger["added_to_reply"] and ledger["duplicates"] == []


def test_a_change_the_reply_already_names_with_its_new_figure_is_not_repeated():
    reply = "WT-3 is carried at 7'-6\": 388.4 SF. I also re-derived FTB-2: it is now 159 LF."
    text, ledger = tl.finish(snap(BEFORE), snap(_after_wall_tile_only()), "Carry WT-3 at 7'-6\"", reply, [])
    assert text == reply and ledger["added_to_reply"] == []
    # naming the finish without its new figure is not naming the change
    text, _ = tl.finish(snap(BEFORE), snap(_after_wall_tile_only()), "Carry WT-3 at 7'-6\"", "WT-3 done; FTB-2 looks off.", [])
    assert "FTB-2 Cove base 79 -> 159 LF" in text


def test_a_broad_ask_names_nothing_extra_and_room_work_names_its_follow_on():
    text, ledger = tl.finish(snap(BEFORE), snap(_after_wall_tile_only()), "do the flooring and tile takeoff", "Done.", [])
    assert text == "Done." and {c["asked"] for c in ledger["changes"]} == {"requested"}
    split = ann(shape("f1", "c-ft1", SQ, sf=780), shape("f2", "c-ft2", EAST, sf=300), shape("f3", "c-ft2", EAST, sf=120),
                shape("b1", "c-ftb1", WALL, lf=26, role="linear"), shape("b2", "c-ftb2", WALL2, lf=79, role="linear"))
    text, ledger = tl.finish(snap(BEFORE), snap(split), "split the dining room so the strip behind the counter is FT-2",
                             "FT-2 is now 420 SF.", [])
    asked = {c["label"]: c["asked"] for c in ledger["changes"]}
    # the base on the sheet whose floor was re-cut follows it; base moved with no floor change would be unrequested
    assert asked == {"FT-1 Porcelain": "implied", "FT-2 Quarry": "requested", "FTB-1 Cove base": "implied"}
    assert "Changed along with it: FT-1 Porcelain 900 -> 780 SF" in text and "did not ask" not in text


# ── requested vs done ────────────────────────────────────────────────────────────────────────────────────────────

def test_four_asks_one_done_lists_each_with_its_reason():
    items = tl.requested_items(COFFEE_SHOP_ASK)
    assert [i["codes"] for i in items] == [["FT2"], ["FT2"], ["WT3"], ["WT1", "WT2"]]
    text, ledger = tl.finish(snap(BEFORE), snap(_after_wall_tile_only()), COFFEE_SHOP_ASK, "WT-3 at 7'-6\": 388.4 SF.", [])
    status = [(r["text"][:12], r["status"]) for r in ledger["requested"]]
    assert status == [("Add room 103", "not_done"), ("split the di", "not_done"), ("carry WT-3 a", "done"),
                      ("take WT-1/WT", "not_done")]
    assert "Done 1 of 4 things you asked; not done:" in text and "nothing on WT1, WT2 changed this turn" in text
    # FTB-2 was moved by none of the four asks: it is named as unrequested too
    assert "FTB-2 Cove base 79 -> 159 LF" in text


def test_eight_prices_one_card_carrying_one_lists_the_seven_left_out():
    msg = ("FT-1 $2.20 per square foot, FT-2 $1.95 per square foot; FTB-1 $7.40 per piece, FTB-2 $2.50 per piece; labor "
           "floor tile $5.00 per square foot, cove base $2.25 per linear foot, wall tile $5.50 per square foot, setting "
           "materials $0.45 per square foot.")
    card = {"tool": "propose_estimate_changes", "summary": "awaiting your approval", "carried": ["$2.20 per square foot"],
            "link": {"kind": "approval", "approval_id": "ap1"}}
    text, ledger = tl.finish(snap(BEFORE), snap(BEFORE), msg, "Here is the FT-1 price change for approval.", [card])
    status = [r["status"] for r in ledger["requested"]]
    assert status == ["awaiting_approval"] + ["not_done"] * 7
    assert "Done 1 of 8 things you asked" in text and "$5.00 per square foot" in text
    # every one carried: nothing added
    card["carried"] = [i["text"] for i in tl.requested_items(msg)]
    text, ledger = tl.finish(snap(BEFORE), snap(BEFORE), msg, "All eight are on one card.", [card])
    assert text == "All eight are on one card." and {r["status"] for r in ledger["requested"]} == {"awaiting_approval"}


# ── duplicates ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_duplicate_shapes_added_this_turn_are_flagged_and_old_ones_are_not():
    dup = ann(*BEFORE["shapes"], shape("b2x", "c-ftb2", WALL2, lf=79, role="linear"),
              shape("f2x", "c-ft2", EAST, sf=300),            # the same room drawn again under its own condition
              shape("w3", "c-wt3", WALL, lf=30, role="surface_area"))   # another condition on the same wall: legitimate
    found = tl.duplicates(dup, {"b2x", "f2x", "w3"})
    assert sorted(d["label"] for d in found) == ["FT-2 Quarry", "FTB-2 Cove base"]
    base = next(d for d in found if d["label"] == "FTB-2 Cove base")
    assert sorted(base["shape_ids"]) == ["b2", "b2x"] and base["pairs"] == 1
    # a pair that was already on the canvas before the turn is not this turn's
    assert tl.duplicates(dup, set()) == [] and tl.duplicates(dup, {"w3"}) == []
    text, ledger = tl.finish(snap(BEFORE), snap(dup), "do the base", "Base is done.", [])
    assert "Duplicate shapes added this turn: " in text and len(ledger["duplicates"]) == 2


def test_the_ledger_is_off_with_its_switch(monkeypatch):
    monkeypatch.setenv("OTP_TURN_LEDGER", "0")
    assert tl.snapshot("anything") is None
    assert tl.finish(None, None, "x", "reply", []) == ("reply", None)


def test_a_saved_turn_keeps_its_ledger_bounded():
    import assistant_history
    text, ledger = tl.finish(snap(BEFORE), snap(_after_wall_tile_only()), COFFEE_SHOP_ASK, "WT-3 done.", [])
    saved = assistant_history._clean_turn({"id": "t1", "reply": text, "changes": ledger})
    assert [c["asked"] for c in saved["changes"]["changes"]] == ["unrequested", "requested"]
    assert [r["status"] for r in saved["changes"]["requested"]] == ["not_done", "not_done", "done", "not_done"]
    assert "changes" not in assistant_history._clean_turn({"id": "t2", "reply": "x"})


def test_uncomputed_shapes_measure_from_their_vertices(monkeypatch):
    """Coffee Shop run B 2026-11-06: proposed base runs had no `computed`, the change list said "new: 0 LF"."""
    import sys
    import types
    import turn_ledger
    fake_main = types.SimpleNamespace(store=types.SimpleNamespace(PROJECTS_DIR=__import__("pathlib").Path("/nonexistent")))
    fake_img = types.SimpleNamespace(sheet_page_pt=lambda root, sid: (50.0, 50.0, 0))
    monkeypatch.setitem(sys.modules, "main", fake_main)
    monkeypatch.setitem(sys.modules, "sheet_image", fake_img)
    # 50 pt * 2 * 0.1 ft/px = 10 ft frame on each axis
    ann = {"sheets": [{"sheet_id": "a#1", "units_per_px": 0.1}],
           "conditions": [{"id": "c1", "finish_tag": "FTB-1"}, {"id": "c2", "finish_tag": "FT-1"}],
           "shapes": [{"id": "s1", "sheet_id": "a#1", "condition_id": "c1", "measure_role": "linear",
                       "verts_norm": [[0, 0], [1, 0], [1, 1]]},
                      {"id": "s2", "sheet_id": "a#1", "condition_id": "c2", "measure_role": "floor_area",
                       "verts_norm": [[0, 0], [1, 0], [1, 1], [0, 1]]}]}
    turn_ledger.measure_from_vertices("p", ann)
    q = turn_ledger.takeoff_quantities(ann)
    assert q["c1|LF"]["qty"] == 20.0
    assert q["c2|SF"]["qty"] == 100.0


def test_a_finish_named_by_its_kind_is_asked():
    """Coffee Shop run B: "Redo the base so it follows both floor zones, and do the wall tile WT-1…" listed base as unasked."""
    import turn_ledger
    ch = [{"kind": "quantity", "tag": "FTB-1", "label": "FTB-1 Astronomy cove", "roles": ["linear"], "sheets": ["a#20"]},
          {"kind": "quantity", "tag": "FTB-2", "label": "FTB-2 Quarry cove", "roles": ["linear"], "sheets": ["a#20"]}]
    out = turn_ledger.classify(ch, "Redo the base so it follows both floor zones, and do the wall tile WT-1, WT-2 and WT-3")
    assert [c["asked"] for c in out] == ["requested", "requested"]
    out = turn_ledger.classify(ch, "do the wall tile WT-1 off the elevations")
    assert [c["asked"] for c in out] == ["unrequested", "unrequested"]


def test_two_sentences_are_two_asks():
    """Coffee Shop run B turn 5: neither ask was done and the turn never said "Done 0 of 2"."""
    import turn_ledger
    items = tl.requested_items("Deduct the 108 door. WT-2 looks low: check every elevation on A610 and A611 "
                                        "where WT-2 is tagged and add all the runs, not just one view.")
    assert [(i["codes"], i["rooms"]) for i in items] == [([], ["108"]), (["WT2"], [])]
    out = turn_ledger.check_requested(items, [], [])
    assert [o["status"] for o in out] == ["not_done", "not_done"]


def test_elevation_face_measures_run_times_height(monkeypatch):
    import sys
    import types
    import turn_ledger
    monkeypatch.setitem(sys.modules, "main", types.SimpleNamespace(store=types.SimpleNamespace(PROJECTS_DIR=__import__("pathlib").Path("/x"))))
    monkeypatch.setitem(sys.modules, "sheet_image", types.SimpleNamespace(sheet_page_pt=lambda r, s: (50.0, 50.0, 0)))
    ann = {"sheets": [{"sheet_id": "e#1", "units_per_px": 0.1}], "conditions": [{"id": "w", "finish_tag": "WT-1"}],
           "shapes": [{"id": "s", "sheet_id": "e#1", "condition_id": "w", "measure_role": "surface_area",
                       "height_ft": 6.8333, "verts_norm": [[0, 1], [1, 1]]}]}
    turn_ledger.measure_from_vertices("p", ann)
    assert abs(turn_ledger.takeoff_quantities(ann)["w|SF"]["qty"] - 68.33) < 0.01


def test_a_price_mention_does_not_ask_for_a_remeasure():
    """Coffee Shop run B pricing turn: WT-2 139 -> 79.5 SF was listed as asked because the message priced WT-2."""
    import turn_ledger
    msg = ("Deduct the 108 door, then price it out. Material: FT-1 $2.20/SF, 17.6 SF per carton. WT-2 $4.00/SF. "
           "Labor: wall tile $6.00/SF.")
    ch = [{"kind": "quantity", "tag": "WT-2", "label": "WT-2 Color Wheel", "roles": ["surface_area"], "sheets": ["e#1"],
           "before": 139.34, "after": 79.5, "unit": "SF"}]
    assert turn_ledger.classify(ch, msg)[0]["asked"] == "unrequested"
    items = [i for i in tl.requested_items(msg) if i["kind"] == "change"]
    out = turn_ledger.check_requested(items, ch, [])
    assert out[0]["rooms"] == ["108"] and out[0]["status"] == "not_done"


def test_a_room_ask_is_done_when_a_shape_labelled_with_that_room_changed():
    """Coffee Shop run D: "re-trace 102 DRIVE THRU" was re-traced, and the check said "no change this turn names 102"."""
    import turn_ledger
    cond = [{"id": "c", "finish_tag": "FT-2"}]
    before = {"quantities": turn_ledger.takeoff_quantities({"conditions": cond, "shapes": [
        {"id": "a", "condition_id": "c", "computed": {"area_sf": 58}, "label": "102 DRIVE THRU"}]})}
    after = {"quantities": turn_ledger.takeoff_quantities({"conditions": cond, "shapes": [
        {"id": "a", "condition_id": "c", "computed": {"area_sf": 58}, "label": "102 DRIVE THRU"},
        {"id": "b", "condition_id": "c", "computed": {"area_sf": 511}, "label": "102 DRIVE THRU"}]})}
    ch = turn_ledger.diff(before, after)
    assert ch[0]["rooms"] == ["102 DRIVE THRU"]
    items = [i for i in tl.requested_items("Re-trace 102 DRIVE THRU on A110 off the wall lines.") if i["kind"] == "change"]
    assert turn_ledger.check_requested(items, ch, [])[0]["status"] == "done"


def test_a_zero_computed_wall_run_is_measured_from_its_ring(monkeypatch):
    """Coffee Shop run D: a WT-1 wall run written with area_sf 0 (its floor had no perimeter yet) read as 0 SF."""
    import sys
    import types
    import turn_ledger
    monkeypatch.setitem(sys.modules, "main", types.SimpleNamespace(store=types.SimpleNamespace(PROJECTS_DIR=__import__("pathlib").Path("/x"))))
    monkeypatch.setitem(sys.modules, "sheet_image", types.SimpleNamespace(sheet_page_pt=lambda r, s: (50.0, 50.0, 0)))
    ann = {"sheets": [{"sheet_id": "p#8", "units_per_px": 0.1}], "conditions": [{"id": "w", "finish_tag": "WT-1"}],
           "shapes": [{"id": "s", "sheet_id": "p#8", "condition_id": "w", "measure_role": "surface_area", "height_ft": 9,
                       "computed": {"area_sf": 0, "wall_sf": 0, "perimeter_lf": 0, "openings": []},
                       "verts_norm": [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]}]}
    turn_ledger.measure_from_vertices("p", ann)
    assert turn_ledger.takeoff_quantities(ann)["w|SF"]["qty"] == 360.0


# ── asks vs statements (live 2026-11-08, Proof 2: a statement of context listed as NOT DONE) ─────────────────────────

import pytest  # noqa: E402

ASKS = [
    "Take PWT-1 off the four restroom walls on A461A at that height instead",
    "Deduct the 108 door from WT-2",
    "please split room 104 into FT-1 and FT-2",
    "can you add base to the corridor",
    "go ahead and remove the duplicate FT-3 piece in 112",
    "Now set FT-1 to LVT-2 in the dining room",
    "Also trace the vestibule 101",
    "I need you to measure WT-3 in the restrooms",
    "Let's carry RB-1 in the storage rooms",
    "Check every elevation for WT-2",
    "Make sure to include the closet in room 210",
    "A102 needs PTB-1 base",
    "the base should follow the new outline in 104",
    "I want the kitchen on QT-1",
    "Fix the A103 outline",
    "Yes, use FT-2 in room 115",
]
STATEMENTS = [
    "The elevations put the tile at 4'-0\" on the restroom walls",
    "I added a Flooring work package to the project",
    "Kept everything",
    "The canvas trade is on Flooring now",
    "Yes, PBT-1 is a typo for PTB-1",
    "The finish plan shows FT-1 in the dining room",
    "WT-2 runs to the ceiling in the restrooms per the elevations",
    "Room 104 is carpet on the schedule",
    "I set the scale on A461A already",
    "The GC moved the 108 door last week",
]


@pytest.mark.parametrize("text", ASKS)
def test_a_sentence_that_asks_for_a_change_is_an_ask(text):
    assert tl.is_ask(text)


@pytest.mark.parametrize("text", STATEMENTS)
def test_a_statement_of_fact_or_context_is_not_an_ask(text):
    assert not tl.is_ask(text)


def test_a_statement_before_the_request_is_not_listed_as_a_second_ask():
    msg = ("The elevations put the tile at 4'-0\" on the restroom walls. Take PWT-1 off the four restroom walls on "
           "A461A at that height instead.")
    items = tl.requested_items(msg)
    assert [i["text"] for i in items] == ["Take PWT-1 off the four restroom walls on A461A at that height instead"]
    assert tl.requested_items("I added a Flooring work package to the project. Kept everything.") == []
    # a verbless lead joined to its ask still counts ("WT-2 looks low: check every elevation")
    assert len(tl.requested_items("WT-2 looks low: check every elevation for it")) == 1


def test_a_derive_ask_is_tracked():
    """Proof 1 (2026-11-07): "Derive the PTB-1 cove base from the four restroom floors now" was a request the ledger
    never listed, so a turn that derived nothing reported nothing undone."""
    import turn_ledger
    items = turn_ledger.requested_items("I added a Flooring work package to the project. Derive the PTB-1 cove base "
                                        "from the four restroom floors now, with the door openings read off the plan.")
    assert len(items) == 1 and "Derive the PTB-1 cove base" in str(items[0])
