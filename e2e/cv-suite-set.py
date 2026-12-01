"""A fictional four-sheet set for the suite screen's screenshots (e2e/cv-suite-screens.mjs), and what the paid services
would have answered about it, derived from the same coordinates the sheets are drawn with:

  page 1  A101 FIRST FLOOR PLAN   walls, door swings, windows and a storefront, door / window / wall-type tags
  page 2  A601 SCHEDULES          DOOR SCHEDULE (read free by the open-source Doors suite) and WINDOW SCHEDULE
  page 3  A501 WALL TYPES         the wall-type legend
  page 4  08 71 00 DOOR HARDWARE  the hardware sets (read free by the open-source Doors suite)

    python e2e/cv-suite-set.py <out_dir>      -> <out_dir>/Fictional-Clinic.pdf and <out_dir>/seed.json

seed.json holds the Plan Indexer's answers for the set (the sheet graph: the window schedule's cells with their boxes,
the window and wall-type tags on the plan; the record's wall types with their legend boxes) and the window and wall
models' reads of A101, in the app's own stored shape (index/plan_models/<kind>.json). No real project, company or
person; every value is made up."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "tests"))

import pdf_fixtures as fitz  # noqa: E402 - the backend's own PDF writer (tests use it too)

W, H = 1224.0, 792.0
PPF = 9.0                       # 1/8" = 1'-0": PDF points per foot
NAME = "Fictional-Clinic.pdf"
EXT, INT = 6.0, 3.4             # wall thickness, points (8" exterior, ~4.5" interior)
X0, Y0, X1, Y1 = 150.0, 150.0, 1050.0, 600.0     # the building (100 ft x 50 ft)
YMID = 375.0                    # the corridor-side wall between the offices and the open area
DOORS = [  # mark, hinge x, wall y, swing up (+1) / down (-1), hardware set
    ("101", 248.0, YMID, -1), ("102", 473.0, YMID, -1), ("103", 698.0, YMID, -1), ("104", 923.0, YMID, -1),
    ("105", 362.0, Y1, -1), ("106", 812.0, Y1, -1)]
WINDOWS = [  # mark (None: untagged), x0, x1, wall y, kind
    ("W1", 205.0, 259.0, Y0, "window"), ("W1", 430.0, 484.0, Y0, "window"), ("W2", 655.0, 709.0, Y0, "window"),
    ("W2", 880.0, 934.0, Y0, "window"), ("SF1", 450.0, 570.0, Y1, "storefront"), (None, 960.0, 987.0, Y1, "window")]
VWALLS = [375.0, 600.0, 825.0]  # interior walls between the offices (x), from Y0 to YMID
SPLIT_X = 600.0                 # the wall between open office 105 and conference 106, from YMID to Y1


def _wall_h(p, x0, x1, y, t, gaps=()):
    xs = [x0] + [v for g in sorted(gaps) for v in g] + [x1]
    for a, b in zip(xs[0::2], xs[1::2]):
        if b > a:
            p.draw_line((a, y - t / 2), (b, y - t / 2), width=0.7)
            p.draw_line((a, y + t / 2), (b, y + t / 2), width=0.7)


def _wall_v(p, x, y0, y1, t, gaps=()):
    ys = [y0] + [v for g in sorted(gaps) for v in g] + [y1]
    for a, b in zip(ys[0::2], ys[1::2]):
        if b > a:
            p.draw_line((x - t / 2, a), (x - t / 2, b), width=0.7)
            p.draw_line((x + t / 2, a), (x + t / 2, b), width=0.7)


def _door(p, x, y, s, t):
    """A 3'-0" swing: the leaf from the hinge, the arc to the strike jamb."""
    r = 3 * PPF
    yy = y + s * t / 2
    p.draw_line((x, yy), (x, yy + s * r), width=0.35)
    pts = [(x + r * math.cos(math.radians(90 * k / 16)), yy + s * r * math.sin(math.radians(90 * k / 16))) for k in range(17)]
    for a, b in zip(pts, pts[1:]):
        p.draw_line(a, b, width=0.25)


def _text(p, s, x, y, size=8.0):
    p.insert_text((x, y + size), s, fontsize=size)       # (x, y) is the run's top-left
    return [x / W, y / H, (x + 0.52 * size * len(s)) / W, (y + size) / H]


def plan(doc, seed):
    p = doc.new_page(width=W, height=H)
    door_gaps_mid = [(x, x + 3 * PPF) for m, x, y, s in DOORS if y == YMID]
    door_gaps_bot = [(x, x + 3 * PPF) for m, x, y, s in DOORS if y == Y1]
    win_top = [(a, b) for m, a, b, y, k in WINDOWS if y == Y0]
    win_bot = [(a, b) for m, a, b, y, k in WINDOWS if y == Y1]
    _wall_h(p, X0, X1, Y0, EXT, win_top)
    _wall_h(p, X0, X1, Y1, EXT, door_gaps_bot + win_bot)
    _wall_v(p, X0, Y0, Y1, EXT)
    _wall_v(p, X1, Y0, Y1, EXT)
    _wall_h(p, X0 + EXT / 2, X1 - EXT / 2, YMID, INT, door_gaps_mid)
    for x in VWALLS:
        _wall_v(p, x, Y0 + EXT / 2, YMID - INT / 2, INT)
    _wall_v(p, SPLIT_X, YMID + INT / 2, Y1 - EXT / 2, INT)
    for a, b in win_top + win_bot:           # glazing: three lines across the opening
        y = Y0 if (a, b) in win_top else Y1
        for dy in (-EXT / 2, 0, EXT / 2):
            p.draw_line((a, y + dy), (b, y + dy), width=0.3)
    for m, x, y, s in DOORS:
        _door(p, x, y, s, INT if y == YMID else EXT)
    tags = []
    for m, x, y, s in DOORS:                 # door tags beside their swings, on the side they swing into
        _text(p, m, x + 9, y + s * 40 - 4, 7)
    for m, a, b, y, k in WINDOWS:            # window tags outside the wall
        if m:
            box = _text(p, m, (a + b) / 2 - 6, y - 22 if y == Y0 else y + 14, 7)
            tags.append({"sheet": NAME, "text": m, "bbox": box})
    for label, x, y in (("WT-1", 381.0, 255.0), ("WT-2", 606.0, 470.0), ("WT-3", 1000.0, 158.0), ("WT-3", 160.0, 560.0)):
        tags.append({"sheet": NAME, "text": label, "bbox": _text(p, label, x, y, 6.5)})
    for name, x, y in (("OFFICE", 220, 250), ("OFFICE", 445, 250), ("EXAM", 670, 250), ("EXAM", 895, 250),
                       ("WAITING", 330, 470), ("CONFERENCE", 760, 470)):
        _text(p, name, x, y, 8)
    _text(p, "FIRST FLOOR PLAN", 520, 640, 14)
    _text(p, "SCALE: 1/8\" = 1'-0\"", 520, 660, 8)
    _text(p, "A101", 1120, 740, 18)
    seed["graph"]["tags"] += tags


def schedules(doc, seed):
    p = doc.new_page(width=W, height=H)
    _text(p, "DOOR SCHEDULE", 100, 40, 14)
    for s, x, y in (("DOOR", 330, 60), ("FRAME", 520, 60), ("FIRE", 600, 64), ("HARDWARE", 640, 72), ("IDENTITY", 360, 72),
                    ("IDENTITY", 520, 72), ("GLASS", 470, 72), ("RATIN", 600, 72)):
        _text(p, s, x, y)
    for s, x in (("DOOR NO.", 100), ("FROM ROOM", 160), ("TO ROOM", 230), ("W", 300), ("HT", 320), ("TYPE", 350), ("MATL", 380),
                 ("FINISH", 410), ("TYPE", 470), ("TYPE", 500), ("MATL", 530), ("FINISH", 560), ("G", 605), ("SET NO.", 645)):
        _text(p, s, x, 82)
    rows = [["101", "OFFICE", "WAITING", "3'-0\"", "7'-0\"", "F", "HM", "PT-1", "-", "-", "HM", "PT-1", "0", "2"],
            ["102", "OFFICE", "WAITING", "3'-0\"", "7'-0\"", "F", "HM", "PT-1", "-", "-", "HM", "PT-1", "0", "2"],
            ["103", "EXAM", "WAITING", "3'-0\"", "7'-0\"", "F", "HM", "PT-1", "-", "-", "HM", "PT-1", "20 MIN", "3"],
            ["104", "EXAM", "CONFERENCE", "3'-0\"", "7'-0\"", "F", "HM", "PT-1", "-", "-", "HM", "PT-1", "20 MIN", "3"],
            ["105", "WAITING", "EXTERIOR", "3'-0\"", "7'-0\"", "FG", "AL", "CLR", "GL-1", "-", "AL", "CLR", "0", "1"],
            ["106", "CONFERENCE", "EXTERIOR", "3'-0\"", "7'-0\"", "F", "HM", "PT-1", "-", "-", "HM", "PT-1", "0", "4"],
            ["107", "STORAGE", "CONFERENCE", "3'-0\"", "7'-0\"", "F", "HM", "PT-1", "-", "-", "HM", "PT-1", "0", "4"]]
    cols = [100, 160, 230, 296, 318, 350, 380, 410, 470, 500, 530, 560, 602, 655]
    for i, r in enumerate(rows):
        for j, v in enumerate(r):
            if v:
                _text(p, v, cols[j], 96 + i * 10)
    # the window schedule, beside the door schedule (its cells' boxes are the Plan Indexer's table read)
    _text(p, "WINDOW SCHEDULE", 760, 220, 14)
    heads = [("MARK", 760), ("TYPE", 810), ("WIDTH", 890), ("HEIGHT", 940), ("SILL", 990), ("QTY", 1030), ("REMARKS", 1060)]
    for s, x in heads:
        _text(p, s, x, 262)
    wrows = [["W1", "FIXED", "6'-0\"", "4'-0\"", "3'-0\"", "2", "TEMPERED"], ["W2", "CASEMENT", "6'-0\"", "4'-0\"", "3'-0\"", "2", ""],
             ["W3", "AWNING", "3'-0\"", "2'-0\"", "5'-0\"", "1", "OBSCURE"], ["SF1", "STOREFRONT", "13'-4\"", "9'-0\"", "0'-0\"", "1", "ALUM."]]
    table = {"sheet": f"{NAME}#2", "kind": "reference", "title": {"text": "WINDOW SCHEDULE", "sheet": f"{NAME}#2", "bbox": [760 / W, 220 / H, 890 / W, 234 / H]},
             "rows": []}
    for i, r in enumerate(wrows):
        cells = {}
        for (head, x), v in zip(heads, r):
            box = _text(p, v, x, 276 + i * 10) if v else [x / W, (276 + i * 10) / H, (x + 10) / W, (284 + i * 10) / H]
            cells[head] = {"text": v, "bbox": box}
        table["rows"].append({"key": r[0], "sheet": f"{NAME}#2", "cells": cells})
    seed["graph"]["tables"].append(table)
    _text(p, "A601", 1120, 740, 18)


def wall_types(doc, seed):
    p = doc.new_page(width=W, height=H)
    _text(p, "WALL TYPES", 100, 60, 14)
    types = [("WT-1", "3-5/8\" MTL STUD @ 16\" O.C., 1 LAYER 5/8\" GWB EACH SIDE", "interior"),
             ("WT-2", "6\" MTL STUD @ 16\" O.C., 2 LAYERS 5/8\" TYPE X GWB EACH SIDE, 1 HR", None),
             ("WT-3", "8\" CMU, 2\" RIGID INSULATION, 3-5/8\" MTL STUD FURRING, 5/8\" GWB", None)]
    ents = {}
    for i, (label, text, default) in enumerate(types):
        y = 100 + i * 60
        p.draw_rect((100, y, 160, y + 8), width=0.6)                 # the wall's symbol in plan
        lb = _text(p, label, 175, y - 2, 10)
        tb = _text(p, text, 230, y, 8)
        box = [lb[0] - 0.005, lb[1] - 0.004, tb[2] + 0.005, tb[3] + 0.004]
        ents[f"wall_type:{label}"] = {"kind": "wall_type", "key": label, "facts": {
            "label": label, "text": text, "legend_sheet": f"{NAME}#3", "legend_title": "WALL TYPES", "default_for": default},
            "sources": [{"sheet_id": f"{NAME}#3", "bbox_norm": box, "text": label}]}
    _text(p, "INTERIOR WALLS ARE TYPE WT-1 UNLESS NOTED OTHERWISE.", 100, 300, 8)
    _text(p, "A501", 1120, 740, 18)
    seed["record"]["entities"].update(ents)


def spec(doc):
    p = doc.new_page(width=612, height=792)
    for i, line in enumerate(["SECTION 08 71 00", "DOOR HARDWARE", "2.1 HARDWARE SETS",
                              "A. Set 1 (entry, 105): continuous hinge, exit device, closer, threshold.",
                              "B. Set 2 (office, 101, 102): 3 hinges, office lockset, wall stop.",
                              "C. Set 3 (exam, 103, 104): 3 hinges, privacy lockset, closer, kick plate.",
                              "D. Set 4 (conference and storage, 106, 107): 3 hinges, storeroom lockset, closer.", "2.2 PRODUCTS"]):
        _text(p, line, 72, 72 + i * 14, 9)


def model_reads(seed):
    """The window and wall models' reads of A101, in the app's stored shape (plan_models.run)."""
    import plan_models
    fpp = 1 / PPF
    f = lambda x, y: [round(x / W, 6), round(y / H, 6)]  # noqa: E731
    wins = []
    scores = [0.94, 0.91, 0.88, 0.9, 0.83, 0.41]
    for (m, a, b, y, kind), sc in zip(WINDOWS, scores):
        t = EXT / 2 + 1
        wins.append({"box_norm": [round(a / W, 6), round((y - t) / H, 6), round(b / W, 6), round((y + t) / H, 6)],
                     "kind": kind, "score": sc, "width_ft": round((b - a) / PPF, 2)})
    walls = []

    def add(outline_pt, kind, score):
        px = 24.0 / PPF                                   # the wall model's image: 24 px per foot
        outline = [[x * px, y * px] for x, y in outline_pt]
        line = plan_models.centreline(outline)
        xs, ys = [q[0] for q in outline_pt], [q[1] for q in outline_pt]
        length = round(max(max(xs) - min(xs), max(ys) - min(ys)) / PPF, 2)
        line, ok = plan_models.match_length(line, length * 24.0, min(max(xs) - min(xs), max(ys) - min(ys)) * px)
        walls.append({"points_norm": [f(x / px, y / px) for x, y in line], "outline_norm": [f(x, y) for x, y in outline_pt],
                      "kind": kind, "score": score, "length_ft": length,
                      "thickness_in": round(min(max(xs) - min(xs), max(ys) - min(ys)) / PPF * 12, 1), "drawn_ft": length, "length_matched": ok})
    e, i = EXT / 2, INT / 2
    add([[X0 - e, Y0 - e], [X1 + e, Y0 - e], [X1 + e, Y0 + e], [X0 - e, Y0 + e]], "exterior", 0.96)
    add([[X0 - e, Y1 - e], [X1 + e, Y1 - e], [X1 + e, Y1 + e], [X0 - e, Y1 + e]], "exterior", 0.95)
    add([[X0 - e, Y0], [X0 + e, Y0], [X0 + e, Y1], [X0 - e, Y1]], "exterior", 0.95)
    add([[X1 - e, Y0], [X1 + e, Y0], [X1 + e, Y1], [X1 - e, Y1]], "exterior", 0.94)
    add([[X0 + e, YMID - i], [X1 - e, YMID - i], [X1 - e, YMID + i], [X0 + e, YMID + i]], "interior", 0.9)
    for x, sc in zip(VWALLS, (0.88, 0.86, 0.45)):
        add([[x - i, Y0 + e], [x + i, Y0 + e], [x + i, YMID - i], [x - i, YMID - i]], "interior", sc)
    add([[SPLIT_X - i, YMID + i], [SPLIT_X + i, YMID + i], [SPLIT_X + i, Y1 - e], [SPLIT_X - i, Y1 - e]], "interior", 0.87)
    base = {"sheet": NAME, "page_pt": [W, H], "fpp": fpp, "at": 0}
    seed["reads"] = {
        "windows": {"version": plan_models.CACHE_VERSION, "sheets": {NAME: {**base, "model": "window-detector", "model_version": "w8-e08-v1", "windows": wins}}},
        "walls": {"version": plan_models.CACHE_VERSION, "sheets": {NAME: {**base, "model": "wall-detector", "model_version": "r11-v1", "walls": walls}}},
    }


def main(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    seed = {"name": NAME, "graph": {"tables": [], "tags": []}, "record": {"entities": {}}}
    doc = fitz.Document()
    plan(doc, seed)
    schedules(doc, seed)
    wall_types(doc, seed)
    spec(doc)
    doc.save(out / NAME)
    model_reads(seed)
    (out / "seed.json").write_text(json.dumps(seed))
    print(out / NAME)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/cv-suite")
