"""Floor review: what is still wrong with a floor takeoff right after the floor model (owner 2026-10-19: "check after
the cv model runs to make quick fixes so it looks like it one shotted the floor takeoff")."""
import floor_review as R

COND = [{"id": "t3", "finish_tag": "T-03"}, {"id": "t2", "finish_tag": "T-02"}, {"id": "u", "finish_tag": "UNASSIGNED FLOOR"}]


def sq(sid, x0, y0, x1, y1, cond="t3"):
    return {"id": sid, "condition_id": cond, "measure_role": "floor_area",
            "verts_norm": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]}


def plan(prefix, dx, cond="t3"):
    """Three rooms side by side (one drawing), shifted dx across the sheet."""
    return [sq(f"{prefix}{i}", 0.05 + dx + 0.1 * i, 0.2, 0.15 + dx + 0.1 * i, 0.4, cond) for i in range(3)]


def test_the_same_floor_drawn_twice_keeps_the_copy_with_the_tags():
    """AU Associates #9: a finish plan (tags, callouts) beside a floor pattern plan of the same floor; both taken off."""
    tags = [{"tag": t, "name": "", "x": 0.1 + 0.1 * i, "y": 0.3} for i, t in enumerate(("201", "202", "203"))]
    out = R.review(plan("a", 0.0) + plan("b", 0.5), COND, tags, {}, [], 1000.0, "UNASSIGNED FLOOR")
    [dup] = [f for f in out["flags"] if f["kind"] == "duplicate_drawing"]
    assert sorted(dup["shape_ids"]) == ["b0", "b1", "b2"] and sorted(dup["keep_shape_ids"]) == ["a0", "a1", "a2"]
    assert dup["clear"] and dup["iou"] > 0.9 and out["actionable"] == 1
    # no tags or words to tell them apart: still flagged, but not clear (the chat decides; the background run leaves it)
    out = R.review(plan("a", 0.0) + plan("b", 0.5), COND, [], {}, [], 1000.0, "UNASSIGNED FLOOR")
    assert [f["clear"] for f in out["flags"] if f["kind"] == "duplicate_drawing"] == [False]


def test_two_floors_with_one_outline_are_not_the_same_floor_drawn_twice():
    """Kamai bench sheet_08 (2026-10-31): a townhouse's first floor (one open room + a garage) beside its second floor
    (three bedrooms) shares the building outline; both are real floor, so neither copy is withdrawn."""
    first = [sq("f0", 0.05, 0.2, 0.35, 0.3), sq("f1", 0.05, 0.3, 0.35, 0.4)]                  # two rooms, split across
    second = [sq(f"s{i}", 0.55 + 0.1 * i, 0.2, 0.65 + 0.1 * i, 0.4) for i in range(3)]          # three rooms, split along
    out = R.review(first + second, COND, [], {}, [], 1000.0, "UNASSIGNED FLOOR")
    assert not [f for f in out["flags"] if f["kind"] == "duplicate_drawing"]


def test_a_small_group_away_from_the_plan_is_detached():
    """Sierra A8.1: the truck dock and yard pieces above the building came back as floor."""
    shapes = plan("a", 0.0) + [sq("dock", 0.8, 0.8, 0.83, 0.82)]
    out = R.review(shapes, COND, [], {}, [], 1000.0, "UNASSIGNED FLOOR")
    assert [(f["kind"], f["shape_ids"]) for f in out["flags"]] == [("detached", ["dock"])]


def test_a_room_tag_with_another_floor_code_inside_a_shape_is_flagged():
    """Ice Cream Shop A115: Back of Line 115 (its tag stack reads T-02) inside the T-03 dining open area."""
    shapes = [sq("dining", 0.1, 0.1, 0.5, 0.5, "t3")]
    tags = [{"tag": "110", "name": "DINING", "x": 0.2, "y": 0.2}, {"tag": "115", "name": "BACK OF LINE", "x": 0.4, "y": 0.45}]
    out = R.review(shapes, COND, tags, {"110": "T-03", "115": "T-02"}, [], 1000.0, "UNASSIGNED FLOOR")
    [f] = out["flags"]
    assert f["kind"] == "tag_code_differs" and f["tag"] == "115" and f["code"] == "T-02" and f["shape_finish"] == "T-03"


def test_unassigned_shapes_are_reported_not_actionable():
    out = R.review(plan("a", 0.0, cond="u"), COND, [], {}, [], 1000.0, "UNASSIGNED FLOOR")
    assert [f["kind"] for f in out["flags"]] == ["no_finish"] and out["actionable"] == 0
    assert out["flags"][0]["sf"] == round(3 * 0.1 * 0.2 * 1000.0, 1)


def test_a_clean_takeoff_has_no_flags():
    tags = [{"tag": "201", "name": "", "x": 0.1, "y": 0.3}]
    out = R.review(plan("a", 0.0), COND, tags, {"201": "T-03"}, [], 1000.0, "UNASSIGNED FLOOR")
    assert out["flags"] == [] and out["actionable"] == 0 and out["totals"] == {"T-03": 60.0}       # 3 rooms x 20 SF


def test_the_automatic_run_withdraws_a_clear_duplicate_drawing_and_leaves_the_rest_to_the_chat():
    import floor_auto
    posts = []

    class Caller:
        def tool(self, name, args):
            return {"status": "done", "proposed_count": 6, "review": {"actionable": 2, "flags": [
                {"kind": "duplicate_drawing", "shape_ids": ["b0", "b1"], "keep_shape_ids": ["a0", "a1"], "sf": 120.0, "clear": True},
                {"kind": "detached", "shape_ids": ["dock"], "sf": 40.0}]}}

        def post(self, name, path, body, timeout=60.0):
            posts.append((name, body))
            return {"withdrawn": len(body["shape_ids"])}
    out = floor_auto._floor_sheet(Caller(), "set.pdf#9")
    assert [(n, b["shape_ids"]) for n, b in posts] == [("withdraw_proposal", ["b0", "b1"])]
    assert "drawn a second time" in posts[0][1]["reason"]
    assert out["review_fixed"] == [{"kind": "duplicate_drawing", "withdrawn": 2, "sf": 120.0}]


def test_a_room_inside_the_buildings_walls_is_not_detached():
    """Live 2026-10-20, Retail Store A3.1: the toilet inside the store room, whose floor was withdrawn as existing, was flagged
    detached and the answer to "can you do the wall base now?" was about the flag."""
    class Inside:
        def outside_norm(self, verts, holes=None):
            return 0.0 if verts[0][0] < 0.9 else 1.0
    shapes = plan("a", 0.0) + [sq("toilet", 0.8, 0.8, 0.83, 0.82)]
    out = R.review(shapes, COND, [], {}, [], 1000.0, "UNASSIGNED FLOOR", Inside())
    assert out["flags"] == []
    shapes = plan("a", 0.0) + [sq("yard", 0.95, 0.8, 0.98, 0.82)]
    out = R.review(shapes, COND, [], {}, [], 1000.0, "UNASSIGNED FLOOR", Inside())
    assert [f["kind"] for f in out["flags"]] == ["detached"]


def test_a_finished_room_in_front_of_the_building_line_is_not_outside():
    """Guard replay 2026-10-20: Mixed-Use A1's VESTIBULE 101 ("C 3" carpet box) sits in front of a storefront the wall pipeline
    does not close, so the review called it outside the building and the guard let DeepSeek withdraw it (the key has it).
    Sierra A8.1's open bay holds only the EGRESS HALL 115 leader tag: still outside."""
    class Front:
        def outside_norm(self, verts, holes=None):
            return 1.0 if verts[0][1] >= 0.4 else 0.0

    def word(text, x, y):
        return {"text": text, "bbox": [x - 0.005, y - 0.005, x + 0.005, y + 0.005]}
    rooms = plan("a", 0.0)
    words = [word("C", 0.1, 0.3), word("2", 0.11, 0.3), word("C", 0.2, 0.3), word("1", 0.21, 0.3)]
    vest = sq("vest", 0.15, 0.4, 0.2, 0.45)
    tags = [{"tag": "101", "name": "VESTIBULE", "x": 0.17, "y": 0.41}]
    callout = [word("VESTIBULE", 0.17, 0.41), word("101", 0.17, 0.42), word("C", 0.17, 0.43), word("3", 0.18, 0.43)]
    out = R.review(rooms + [vest], COND, tags, {}, words + callout, 1000.0, "UNASSIGNED FLOOR", Front())
    assert not [f for f in out["flags"] if f["kind"] == "outside_building"]
    bay = sq("bay", 0.15, 0.4, 0.2, 0.45)
    tags = [{"tag": "115", "name": "EGRESS HALL", "x": 0.17, "y": 0.41}]
    leader = [word("EGRESS", 0.17, 0.41), word("HALL", 0.18, 0.41), word("115", 0.17, 0.42)]
    out = R.review(rooms + [bay], COND, tags, {}, words + leader, 1000.0, "UNASSIGNED FLOOR", Front())
    assert [f["shape_ids"] for f in out["flags"] if f["kind"] == "outside_building"] == [["bay"]]
    # a callout no room inside the building carries (a site note) does not make a room
    out = R.review(rooms + [bay], COND, tags, {}, words + leader + [word("PAD", 0.17, 0.43)], 1000.0,
                   "UNASSIGNED FLOOR", Front())
    assert [f["shape_ids"] for f in out["flags"] if f["kind"] == "outside_building"] == [["bay"]]


def test_the_totals_line_names_the_base_runs_in_lf(monkeypatch):
    """Live 2026-10-20, Retail Store: base runs were proposed and the answer named no base length."""
    import main
    import sheet_image
    monkeypatch.setattr(sheet_image, "sheet_page_pt", lambda src, sid: (100.0, 100.0, 0))
    ann = {"sheets": [{"sheet_id": "a.pdf", "units_per_px": 0.05}],          # 10 ft per page width
           "conditions": [{"id": "rb", "finish_tag": "RB-1"}, {"id": "t", "finish_tag": "T-1"}],
           "shapes": [{"id": "r1", "sheet_id": "a.pdf", "condition_id": "rb", "measure_role": "linear",
                       "verts_norm": [[0, 0], [0.5, 0], [0.5, 0.5]]},
                      {"id": "r2", "sheet_id": "a.pdf", "condition_id": "rb", "measure_role": "linear",
                       "verts_norm": [[0, 0], [1, 0]], "origin": {"derived": {"openings_lf": 3}}},
                      {"id": "r3", "sheet_id": "a.pdf", "condition_id": "rb", "measure_role": "linear",
                       "verts_norm": [[0, 0], [1, 0]], "origin": {"rejected": True}},
                      {"id": "f", "sheet_id": "a.pdf", "condition_id": "t", "measure_role": "floor_area",
                       "verts_norm": [[0, 0], [1, 0], [1, 1]]}]}
    assert main._linear_totals("p1", ann, ["a.pdf"]) == {"RB-1": 17.0}      # 5 + 5, and 10 less 3 of openings


def test_the_review_reports_what_is_still_pencil():
    shapes = plan("a", 0.0)
    for s in shapes[:2]:
        s["origin"] = {"reviewed": False}
    out = R.review(shapes, COND, [], {}, [], 1000.0, "UNASSIGNED FLOOR")
    assert out["totals"] == {"T-03": 60.0} and out["pencil_sf"] == 40.0


def _sq(sid, cond, x0, y0, x1, y1):
    return {"id": sid, "condition_id": cond, "verts_norm": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]}


def _ring_around_pocket():
    # Set E A101 (sandbox 2026-11-08): Hallway north, RR 1 / RR 2 south, Janitor east, Conference west, with 0.5 ft walls,
    # around an untagged sink alcove of 10 x 8 ft that no shape covered. 100 ft per page fraction both ways.
    w = 0.005
    return [_sq("hall", "c-rf1", 0.0, 0.0, 0.30, 0.10 - w),
            _sq("conf", "c-cpt", 0.0, 0.10, 0.10 - w, 0.18),
            _sq("jan", "c-rf2", 0.20 + w, 0.10, 0.30, 0.18),
            _sq("rr1", "c-rt1", 0.0, 0.18 + w, 0.15, 0.30),
            _sq("rr2", "c-rt1", 0.15, 0.18 + w, 0.30, 0.30)]


CONDS = [{"id": "c-rf1", "finish_tag": "RF-1"}, {"id": "c-cpt", "finish_tag": "CPTT-1"},
         {"id": "c-rf2", "finish_tag": "RF-2"}, {"id": "c-rt1", "finish_tag": "RT-1"}]


def test_enclosed_gap_finds_the_untagged_alcove_between_the_rooms():
    flag = R.enclosed_gap_flag(_ring_around_pocket(), CONDS, 100.0, 100.0, [])
    assert flag and flag["kind"] == "enclosed_gap" and "enclosed_gap" in R.ACTIONABLE
    (gap,) = flag["gaps"]
    assert 80 <= gap["sf"] <= 100   # 10 x 8 ft alcove; measured between the room outlines, so walls count (trace measures faces)
    assert 0.10 < gap["at"][0] < 0.20 and 0.10 < gap["at"][1] < 0.18
    assert gap["beside_condition_id"] == "c-rf1" and gap["beside_finish"] == "RF-1"   # longest shared side: the hallway


def test_enclosed_gap_skips_a_chase_and_a_covered_sheet():
    words = [{"text": "CHASE", "bbox": [0.14, 0.13, 0.16, 0.14]}]
    assert R.enclosed_gap_flag(_ring_around_pocket(), CONDS, 100.0, 100.0, words) is None
    covered = _ring_around_pocket() + [_sq("alcove", "c-rt1", 0.10, 0.10, 0.20, 0.18)]
    assert R.enclosed_gap_flag(covered, CONDS, 100.0, 100.0, []) is None


def test_stop_at_rooms_gives_the_trace_the_rooms_around_the_gap_and_the_review_names_the_gap():
    import main
    sheet = "set.pdf#13"
    shapes = [{**s, "sheet_id": sheet, "measure_role": "floor_area"} for s in _ring_around_pocket()]
    shapes.append({**_sq("far", "c-cpt", 0.85, 0.85, 0.95, 0.95), "sheet_id": sheet, "measure_role": "floor_area"})
    shapes.append({**_sq("gone", "c-cpt", 0.1, 0.1, 0.2, 0.18), "sheet_id": sheet, "measure_role": "floor_area",
                   "origin": {"rejected": True}})
    rings = main._room_rings_near({"shapes": shapes}, sheet, [0.15, 0.14], 40)
    assert len(rings) == 5 and all(r[0] == r[-1] for r in rings)          # the 5 rooms around it, closed; not far / rejected
    assert len(main._room_rings_near({"shapes": shapes}, sheet, [0.15, 0.14], 2)) == 2
    flag = R.enclosed_gap_flag(_ring_around_pocket(), CONDS, 100.0, 100.0, [])
    text = main._review_flag_text(flag)
    assert text.startswith("enclosed_gap (at [") and "beside_condition_id c-rf1 (RF-1)" in text
    assert "stop_at_rooms:true" in main.REVIEW_NEXT and "enclosed_gap" in main.REVIEW_NEXT
