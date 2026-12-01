

def test_a_bare_callout_stack_marks_a_zone_when_the_schedule_names_the_code_as_floor():
    """Office Building finish plan (2026-11-01): "PTL-1 / WD-1 / CPT-2" stacks carry no material word, so the CPT-2 break room
    and collaborative area were never split from the LVT-1 corridor they open onto. The schedule's floor codes let the
    bare code count; a wall code (PTL-1) printed in the same stack still does not."""
    from shapely.geometry import box
    import finish_zones as FZ
    room = box(0.1, 0.1, 0.5, 0.3)
    words = [{"text": "PTL-1", "bbox": [0.15, 0.18, 0.18, 0.19]}, {"text": "WD-1", "bbox": [0.15, 0.195, 0.18, 0.205]},
             {"text": "LVT-1", "bbox": [0.15, 0.21, 0.18, 0.22]},
             {"text": "PTL-1", "bbox": [0.40, 0.18, 0.43, 0.19]}, {"text": "CPT-2", "bbox": [0.40, 0.21, 0.43, 0.22]}]
    assert FZ.floor_labels(room, words) == []                                            # no material word: as before
    labs = FZ.floor_labels(room, words, floor_codes={"LVT-1", "CPT-2"})
    assert sorted(l["code"] for l in labs) == ["CPT-2", "LVT-1"]                       # the schedule's floor codes count
    assert not any(l["code"] == "PTL-1" for l in labs)                                   # a wall code never does


def test_labels_printed_close_together_find_the_transition_line_across_the_whole_room():
    """Office Building finish plan (2026-11-01): LVT-1 and CPT-2 callouts sit 25 pt apart in a 31 ft room, so no hatch change
    fits between them; the real boundary is a drawn transition line 10 ft away where the hatch changes. The cut goes there.
    Without a drawn line at the edge the hatch change alone does not cut (the labels may be notes)."""
    from shapely.geometry import box
    import finish_zones as FZ
    W, H, fpp = 1000.0, 1000.0, 0.1                # 10 pt per ft
    room = box(0.1, 0.1, 0.5, 0.3)                 # 40 ft x 20 ft
    words = [{"text": "LVT-1", "bbox": [0.40, 0.18, 0.43, 0.19]}, {"text": "CPT-2", "bbox": [0.44, 0.18, 0.47, 0.19]}]
    # hatch: dense x marks on the left 0.1-0.3, none on the right
    segs = []
    for xi in range(0, 20):
        for yi in range(0, 20):
            x, y = 0.1 + xi * 0.01, 0.1 + yi * 0.01
            segs += [[x, y, x + 0.004, y + 0.004], [x, y + 0.004, x + 0.004, y]]
    assert FZ.zones([[0.1, 0.1], [0.5, 0.1], [0.5, 0.3], [0.1, 0.3]], words, segs, W, H, fpp, floor_codes={"LVT-1", "CPT-2"}) == []
    segs.append([0.3, 0.11, 0.3, 0.29])            # the transition line at the hatch edge, 18 of 20 ft tall
    z = FZ.zones([[0.1, 0.1], [0.5, 0.1], [0.5, 0.3], [0.1, 0.3]], words, segs, W, H, fpp, floor_codes={"LVT-1", "CPT-2"})
    assert sorted(p["code"] for p in z) == ["CPT-2", "LVT-1"]
    assert all(abs(p["sf"] - 400) < 40 for p in z)   # two halves of an 800 SF room
