"""Finish assignment after the floor model's rooms land (2026-10-20): a finish change the plan draws across one room
(Retail Store A3.1), plans keyed by numbered finish groups (Georgetown A-1), and the one floor code a room prints."""
import json
import math

import pytest

import finish_groups
import finish_zones
import main
import plan_index
from test_floor_model import env, ws, SHEET, HDR, fc  # noqa: F401  (fixtures)

W, H = 2000.0, 1000.0           # page points; 1/4" scale: 18 pt per foot
FT_PER_PT = 1 / 18.0


def word(text, x, y, h=0.004, w=0.012):
    return {"text": text, "bbox": [x - w / 2, y - h / 2, x + w / 2, y + h / 2]}


def xmarks(x0, x1, y0, y1, pitch=0.004):
    """An x-mark hatch over a box (page fractions), as short strokes."""
    out, d = [], 1.0 / W
    x = x0 + pitch / 2
    while x < x1:
        y = y0 + pitch / 2
        while y < y1:
            out += [[x - d, y - d * 2, x + d, y + d * 2], [x - d, y + d * 2, x + d, y - d * 2]]
            y += pitch
        x += pitch
    return out


ROOM = [[0.1, 0.1], [0.5, 0.1], [0.5, 0.4], [0.1, 0.4]]


def test_a_room_the_plan_draws_in_two_finishes_is_split_at_the_hatch_edge():
    """Retail Store A3.1: SALES AREA 101 is TILE CT-4 (x marks) and TILE CT-2 (plain), one model room."""
    words = [word("TILE", 0.2, 0.25), word("CT-4", 0.2, 0.256), word("TILE", 0.4, 0.25), word("CT-2", 0.4, 0.256)]
    segs = xmarks(0.1, 0.3, 0.1, 0.4)
    pieces = finish_zones.zones(ROOM, words, segs, W, H, FT_PER_PT)
    assert [p["code"] for p in pieces] == ["CT-4", "CT-2"]
    edge = max(x for x, _y in pieces[0]["verts_norm"])
    assert abs(edge - 0.3) < 0.002                                   # on the hatch's edge, not the strip's
    total = sum(p["sf"] for p in pieces)
    assert total == pytest.approx(0.4 * 0.3 * (W * FT_PER_PT) * (H * FT_PER_PT), rel=0.01)


def test_no_split_without_a_drawn_change_or_without_floor_labels():
    words = [word("TILE", 0.2, 0.25), word("CT-4", 0.2, 0.256), word("TILE", 0.4, 0.25), word("CT-2", 0.4, 0.256)]
    assert finish_zones.zones(ROOM, words, xmarks(0.1, 0.5, 0.1, 0.4), W, H, FT_PER_PT) == []     # same hatch both sides
    walls = [word("PT-1", 0.2, 0.25), word("PT-2", 0.4, 0.25)]                                   # wall paint, no material
    assert finish_zones.zones(ROOM, walls, xmarks(0.1, 0.3, 0.1, 0.4), W, H, FT_PER_PT) == []
    one = [word("TILE", 0.2, 0.25), word("CT-4", 0.2, 0.256)]
    assert finish_zones.zones(ROOM, one, xmarks(0.1, 0.3, 0.1, 0.4), W, H, FT_PER_PT) == []


def test_material_words_with_punctuation_count():
    """Retail Store A3.1: the strips beside the stockroom print PAINTED / CONC. / PT-10."""
    from shapely.geometry import Polygon
    labs = finish_zones.floor_labels(Polygon(ROOM), [word("CONC.", 0.2, 0.25), word("PT-10", 0.2, 0.256)])
    assert [lab["code"] for lab in labs] == ["PT-10"]


def ring_segs(cx, cy, r, n=16):
    pts = [(cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n)) for k in range(n + 1)]
    return [[a[0] / W, a[1] / H, b[0] / W, b[1] / H] for a, b in zip(pts, pts[1:])]


def pv_of(segs, dots):
    """Page vectors: line segments (drawing 0, not filled) plus filled dots (one drawing each)."""
    flat, owner, filled = [], [], {}
    for s in segs:
        flat += s
        owner.append(0)
    for k, (x, y) in enumerate(dots, start=1):
        for s in ring_segs(x, y, 2.0, 6):
            flat += s
            owner.append(k)
        filled[k] = True
    return {"W": W, "H": H, "segs": flat, "widths": [0.5] * len(owner), "seg_drawing": owner, "drawing_filled": filled}


def test_a_finish_group_bubble_gives_the_room_its_leader_points_into_that_groups_floor():
    """Georgetown A-1: FINISH GROUPS legend (4 = LUXURY VINYL FLOORING, 3 = EXISTING TO REMAIN), bubbles with leaders."""
    from shapely.geometry import Polygon
    words = [word("4", 0.05, 0.8, h=0.02, w=0.008), word("FLOORS:", 0.1, 0.8), word("LUXURY", 0.14, 0.8),
             word("VINYL", 0.16, 0.8), word("FLOORING", 0.185, 0.8), word("WALL", 0.1, 0.81), word("BASE:", 0.115, 0.81),
             word("3", 0.05, 0.9, h=0.02, w=0.008), word("FLOORS:", 0.1, 0.9), word("EXISTING", 0.14, 0.9),
             word("TO", 0.16, 0.9), word("REMAIN", 0.18, 0.9),
             word("4", 0.3, 0.2, h=0.02, w=0.008), word("3", 0.6, 0.2, h=0.02, w=0.008)]
    assert finish_groups.legend_floors(words) == {4: "LUXURY VINYL FLOORING", 3: "EXISTING TO REMAIN"}
    r = 0.02 * H * 0.9
    segs = ring_segs(0.3 * W, 0.2 * H, r) + ring_segs(0.6 * W, 0.2 * H, r)
    segs += [[0.3, (0.2 * H + r) / H, 0.3, 0.35]]          # bubble 4's leader down into the corridor, ending in a dot
    segs += [[0.6, (0.2 * H + r) / H, 0.6, 0.35]]          # bubble 3's into the restroom
    segs += [[0.45, 0.02, 0.45, 0.06]]                      # a line ending nowhere near a dot
    pv = pv_of(segs, [(0.3 * W, 0.35 * H), (0.6 * W, 0.35 * H)])
    rooms = {"corridor": Polygon([[0.2, 0.3], [0.4, 0.3], [0.4, 0.4], [0.2, 0.4]]),
             "restroom": Polygon([[0.5, 0.3], [0.7, 0.3], [0.7, 0.4], [0.5, 0.4]]),
             "office": Polygon([[0.2, 0.5], [0.4, 0.5], [0.4, 0.6], [0.2, 0.6]])}
    got = finish_groups.group_rooms(rooms, words, pv)
    assert got == {"corridor": {"group": 4, "floor": "LUXURY VINYL FLOORING"},
                   "restroom": {"group": 3, "floor": "EXISTING TO REMAIN"}}
    # a leader that ends in no dot points nowhere
    assert finish_groups.group_rooms(rooms, words, pv_of(segs, [])) == {}


def _halves(rooms):
    """A stand-in for the plan's zones: the first room split down the middle into CT-4 | CT-2."""
    from shapely.geometry import Polygon
    out = {}
    for r in rooms[:1]:
        geo = main._floor_takeoff_geometry("p1", [r["candidate_id"]])[r["candidate_id"]]
        x0, y0, x1, y1 = geo.bounds
        xm = (x0 + x1) / 2
        out[r["candidate_id"]] = [
            {"code": "CT-4", "verts_norm": [[x0, y0], [xm, y0], [xm, y1], [x0, y1]], "sf": 1.0},
            {"code": "CT-2", "verts_norm": [[xm, y0], [x1, y0], [x1, y1], [xm, y1]], "sf": 1.0}]
        assert Polygon(out[r["candidate_id"]][0]["verts_norm"]).area > 0
    return out


SQ = [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3], [0.1, 0.3], [0.1, 0.1]]
SQ2 = [[0.5, 0.1], [0.7, 0.1], [0.7, 0.3], [0.5, 0.3], [0.5, 0.1]]
SQ3 = [[0.1, 0.5], [0.3, 0.5], [0.3, 0.7], [0.1, 0.7], [0.1, 0.5]]


def test_floor_takeoff_proposes_each_finish_zone_under_its_own_code(env, monkeypatch):
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {"tables": [], "rooms": []})
    monkeypatch.setattr(main, "_finish_zone_rooms", lambda pid, sheet, rooms, floor_codes=None: _halves(rooms))
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQ])}
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR).json()
    by = {p["finish"]: p["rooms"] for p in out["proposed"]}
    assert set(by) == {"CT-4", "CT-2"} and {"CT-4", "CT-2"} <= set(out["conditions_created"])
    assert [s for s in out["split"] if s.get("finish_zones")][0]["kept"] is True
    doc = json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    shapes = [s for s in doc["shapes"] if (s.get("measure_role") or "floor_area") == "floor_area"]
    assert len(shapes) == 2 and all(main._model_floor_proposal(doc, s["origin"]) for s in shapes)   # still the model's


def test_floor_takeoff_reads_finish_groups_and_carries_nothing_to_rooms_no_bubble_names(env, monkeypatch):
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {"tables": [], "rooms": []})
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQ], [SQ2], [SQ3])}

    def groups(pid, sheet, cids):
        geo = main._floor_takeoff_geometry(pid, cids)
        first = min(geo, key=lambda c: geo[c].bounds[0] + geo[c].bounds[1])          # SQ: LVT
        restroom = max(geo, key=lambda c: geo[c].bounds[0])                          # SQ2: existing
        return True, {first: {"group": 4, "floor": "LUXURY VINYL FLOORING"},
                      restroom: {"group": 3, "floor": "EXISTING TO REMAIN"}}
    monkeypatch.setattr(main, "_finish_group_rooms", groups)
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR).json()
    by = {p["finish"]: p["rooms"] for p in out["proposed"]}
    assert by.get("LUXURY VINYL FLOORING") == ["Finish Group 4 (luxury vinyl flooring)"]
    assert by.get("UNASSIGNED FLOOR") == ["untagged"]                     # SQ3: no bubble, not carried the LVT
    assert any(d["room"] == "Finish Group 3" and "existing" in d["why"] for d in out["dropped"])


def test_floor_takeoff_gives_a_room_the_one_floor_code_it_prints(env, monkeypatch):
    client, root, calls = env
    monkeypatch.setattr(plan_index, "graph", lambda d: {"tables": [], "rooms": []})
    calls["status"]["sh_1"] = {"status": "done", "rooms": fc([SQ])}
    reads = []

    def printed(pid, sheet, cids):
        reads.append("printed")
        return {cids[0]: "PT-10"}

    def units(pid, sheet, cids):
        reads.append("units")
        return {}

    monkeypatch.setattr(main, "_printed_floor_codes", printed)
    monkeypatch.setattr(main, "_unit_finish_rooms", units)
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET}, headers=HDR).json()
    by = {p["finish"]: p["rooms"] for p in out["proposed"]}
    assert reads == ["printed", "units"]
    assert by == {"PT-10": ["untagged (PT-10, printed in the room)"]} and "PT-10" in out["conditions_created"]


def _record_with_floor_code(root, sheet, code_label, x, y, family="floor"):
    """A project record that locates one code on the sheet (page fractions), as the indexer writes it."""
    import gzip
    (root / "p1" / "index").mkdir(parents=True, exist_ok=True)
    rec = {"schema": "test", "entities": [
        {"id": "code:FT01W", "kind": "code", "key": "FT01W", "facts": {"family": family, "aliases": [code_label]}},
        {"id": "room:102", "kind": "room", "key": "102", "facts": {}}],
        "links": [{"id": "lnk_1", "from": "code:FT01W", "to": "room:102", "rel": "located_in", "method": "room_region",
                   "source": {"sheet_id": sheet, "bbox_norm": [x - 0.01, y - 0.003, x + 0.01, y + 0.003]}}]}
    (root / "p1" / "index" / "record.json.gz").write_bytes(gzip.compress(json.dumps(rec).encode()))


def _printed_codes_env(monkeypatch, root, words):
    """_printed_floor_codes with the page's words given and one candidate room over ROOM."""
    import floor_model_check
    import sheet_image
    from shapely.geometry import Polygon
    import store
    monkeypatch.setattr(store, "PROJECTS_DIR", root)
    monkeypatch.setattr(main, "_read_annotations", lambda pid: {"sheets": [{"sheet_id": SHEET, "units_per_px": 0.05}]})
    monkeypatch.setattr(floor_model_check, "native_words", lambda d, s: words)
    monkeypatch.setattr(sheet_image, "sheet_page_pt", lambda d, s: (W, H, 0))
    monkeypatch.setattr(main, "_floor_takeoff_geometry", lambda pid, ids: {"c1": Polygon(ROOM)})


def test_a_floor_code_the_record_locates_in_the_room_counts_without_a_material_word(ws, monkeypatch):
    """a coffee shop Goshen A2.0: every room prints "FT-01 (W)" over the base line "FTB-01(W) COVE" and no material word, so
    floor_labels alone found nothing and every room came back UNASSIGNED FLOOR. The record's finish schedule says
    FT-01 (W) is floor and its link puts the printed tag inside room 102."""
    client, root = ws
    _record_with_floor_code(root, SHEET, "FT-01 (W)", 0.3, 0.25)
    _printed_codes_env(monkeypatch, root, [word("FT-01", 0.3, 0.25), word("(W)", 0.31, 0.25), word("FTB-01(W)", 0.3, 0.26)])
    assert main._printed_floor_codes("p1", SHEET, ["c1"]) == {"c1": "FT-01 (W)"}


def test_the_record_and_the_page_spelling_the_same_code_differently_is_still_one_code(ws, monkeypatch):
    client, root = ws
    _record_with_floor_code(root, SHEET, "FT-01 (W)", 0.3, 0.25)
    _printed_codes_env(monkeypatch, root, [word("TILE", 0.2, 0.25), word("FT-01(W).", 0.2, 0.256)])
    assert main._printed_floor_codes("p1", SHEET, ["c1"]) == {"c1": "FT-01 (W)"}


def test_a_code_the_record_locates_outside_the_room_or_in_another_family_does_not_count(ws, monkeypatch):
    client, root = ws
    _record_with_floor_code(root, SHEET, "FT-01 (W)", 0.8, 0.8)              # another room's tag
    _printed_codes_env(monkeypatch, root, [])
    assert main._printed_floor_codes("p1", SHEET, ["c1"]) == {}
    _record_with_floor_code(root, SHEET, "WT-04 (W)", 0.3, 0.25, family="wall")
    from project_record import storage
    storage._CACHE.clear()
    assert main._printed_floor_codes("p1", SHEET, ["c1"]) == {}
