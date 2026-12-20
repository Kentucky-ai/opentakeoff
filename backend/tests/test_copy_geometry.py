"""Fictional plan split in the second view. No repeated room numbers."""
import pytest
import floor_model_check as check


def views():
    top = [(0,0,10,12,120), (10,0,14,5,20), (14,0,20,5,30), (14,5,20,12,42),
           (10,5,12,7,4), (12,5,14,7,4), (10,7,12,9,4), (12,7,14,9,4)]
    lower = [(0,0,10,4,40), (0,4,10,12,80), *top[1:4]]
    def rooms(rows, y):
        return [dict(box=[a/50, (b+y)/50, c/50, (d+y)/50], sf=sf) for a,b,c,d,sf in rows]
    return rooms(top, 2), rooms(lower, 26)


@pytest.mark.parametrize("axis", [0,1])
def test_split_room_still_requires_a_copy_choice(axis):
    a,b = views()
    if axis == 0:
        for r in a+b:
            x,y,u,v = r["box"]
            r["box"] = [y,x,v,u]
    result = check.copies_worth_asking([], b[::-1]+a)
    assert [(c["count"], c["sf"]) for c in result] == [(8,228),(5,212)]
    assert result[0]["box"][axis+2] == result[1]["box"][axis]


def test_repeated_fixtures_in_different_plans_or_attached_units_do_not_trigger():
    a,b = views()
    for r in b:
        r['box'][1] -= .24
        r['box'][3] -= .24
    assert not check.copies_worth_asking([], a+b)
    a,b = views()
    b[0]["sf"] *= 4
    assert not check.copies_worth_asking([], a+b)
    assert not check.copies_worth_asking([], a+b[2:])


def test_held_details_neither_hide_the_gap_nor_count_as_rooms():
    a, b = views()
    extra = {"sf": 6, "held": True, "box": [0.1, 0.28, 0.3, 0.6]}
    result = check.copies_worth_asking([], a + b + [extra])
    assert [(c["count"], c["sf"]) for c in result] == [(8, 228), (5, 212)]


def test_a_thin_bridge_needs_matching_rooms_in_the_other_copy():
    from shapely.geometry import Polygon, box
    from shapely.ops import unary_union

    def room(i, geometry):
        return {"index": i, "verts_norm": list(geometry.exterior.coords)[:-1], "area_sf_model": 200}

    first = box(.1, .1, .2, .2)
    second = box(.21, .1, .31, .2)
    bottom = [box(.1, .6, .2, .7), box(.21, .6, .31, .7)]
    copies = [[0, 0, 1, .5], [0, .5, 1, 1]]
    checks = {i: {"verdict": "room", "tags": [{"tag": tag}], "schedule": {"floor": tag}}
              for i, tag in enumerate(["A", "B"])}
    checks[2] = {"verdict": "merged", "tags": [{"tag": "A", "x": .15, "y": .65}, {"tag": "B", "x": .25, "y": .65}]}
    merged = unary_union(bottom + [box(.19, .6, .22, .601)])
    rows = [room(0, first), room(1, second), room(2, merged)]
    result = check.split_copy_bridges(rows, checks, copies, (0, .5))
    assert len(result) == 4 and len({r["index"] for r in result}) == 4
    pieces = [Polygon(r["verts_norm"]) for r in result if r.get("copy_split")]
    assert len(pieces) == 2 and unary_union(pieces).equals(merged)
    assert pieces[0].intersection(pieces[1]).area == 0
    assert not check.split_copy_bridges(rows, checks, copies, (.02, .5))  # misaligned
    assert not check.split_copy_bridges(rows[:2] + [room(2, box(.1, .6, .31, .7))], checks, copies, (0, .5))
    checks[1]["schedule"]["floor"] = "A"
    assert not check.split_copy_bridges(rows, checks, copies, (0, .5))


def test_service_labels_require_one_exact_label_and_no_assigned_room(monkeypatch, tmp_path):
    rows = [{"index": 2, "verts_norm": [[0, 0], [1, 0], [1, 1], [0, 1]]}]
    summary = {"scheduled_rooms": 1, "checks": {2: {"verdict": "untagged"}}}
    seg = {"x0": .3, "x1": .4, "y0": .45, "y1": .5}
    lines = [("UTILITY", seg), ("STORAGE NOTES", seg)]
    monkeypatch.setattr(check, "_room_name_lines", lambda *a: lines)
    assert check.unscheduled_service_rooms(tmp_path, "p", rows, summary) == {2: "UTILITY"}
    lines.append(("STORAGE", seg))
    assert check.unscheduled_service_rooms(tmp_path, "p", rows, summary) == {}
    lines.pop()
    summary["checks"][2]["verdict"] = "room"
    assert check.unscheduled_service_rooms(tmp_path, "p", rows, summary) == {}
