"""A fictional plan set for the Doors suite (os_read_cli door-docs / door-sheet): a floor plan with door swings and door
tags, a door schedule sheet laid out like the open-source suite's own test (web/test/doorSuite.test.ts scheduleRuns),
and a project manual page listing hardware sets in section 08 71 00. No real project, company or person."""
from __future__ import annotations

import math

F = 9.0          # 1/8" = 1'-0": points per foot
DOORS = [(150, "101"), (550, "102"), (950, None)]       # x of each swing on the plan, and the tag beside it (None: untagged)


def _wall(p, x0, y0, x1, y1):
    if y0 == y1:
        p.draw_line((x0, y0), (x1, y1), width=0.6)
        p.draw_line((x0, y0 + 4.5), (x1, y1 + 4.5), width=0.6)
    else:
        p.draw_line((x0, y0), (x1, y1), width=0.6)
        p.draw_line((x0 + 4.5, y0), (x1 + 4.5, y1), width=0.6)


def _door(p, x, y):
    r = 3 * F
    yy = y + 4.5
    p.draw_line((x, yy), (x, yy + r), width=0.3)
    pts = [(x + r * math.cos(math.radians(90 * k / 16)), yy + r * math.sin(math.radians(90 * k / 16))) for k in range(17)]
    for a, b in zip(pts, pts[1:]):
        p.draw_line(a, b, width=0.25)


def _text(p, s, x, y, size=8):
    p.insert_text((x, y + size), s, fontsize=size)      # (x, y) is the run's top-left, as the readers place runs


def plan_set(path) -> None:
    import pdf_fixtures as fitz
    doc = fitz.Document()
    plan = doc.new_page(width=1224, height=792)
    xs = [100] + [v for x, _ in DOORS for v in (x, x + 3 * F)] + [1100]
    for a, b in zip(xs[0::2], xs[1::2]):
        _wall(plan, a, 300, b, 300)
    _wall(plan, 100, 120, 1100, 120)
    _wall(plan, 100, 480, 1100, 480)
    for x in (100, 1100):
        _wall(plan, x, 120, x, 480)
    for x, tag in DOORS:
        _door(plan, x, 300)
        if tag:
            _text(plan, tag, x + 8, 340, 7)
    _text(plan, "FIRST FLOOR PLAN", 520, 560, 14)
    _text(plan, "A101", 1100, 750, 18)
    sched = doc.new_page(width=1224, height=792)
    _text(sched, "DOOR SCHEDULE", 100, 40, 14)
    for s, x, y in (("DOOR", 330, 60), ("FRAME", 520, 60), ("FIRE", 600, 64), ("HARDWARE", 640, 72), ("IDENTITY", 360, 72),
                    ("IDENTITY", 520, 72), ("GLASS", 470, 72), ("RATIN", 600, 72)):
        _text(sched, s, x, y)
    for s, x in (("DOOR NO.", 100), ("FROM ROOM", 160), ("TO ROOM", 230), ("W", 300), ("HT", 320), ("TYPE", 350), ("MATL", 380),
                 ("FINISH", 410), ("TYPE", 470), ("TYPE", 500), ("MATL", 530), ("FINISH", 560), ("G", 605), ("SET NO.", 645)):
        _text(sched, s, x, 82)
    rows = [["101", "OFFICE", "HALL", "3'-0\"", "7'-0\"", "F", "HM", "PT-1", "-", "-", "HM", "PT-1", "0", "1"],
            ["102", "STORAGE", "HALL", "3'-0\"", "7'-0\"", "F", "HM", "PT-1", "-", "-", "HM", "PT-1", "20 MIN", "2"],
            ["103", "LOUNGE", "HALL", "3'-0\"", "7'-0\"", "F", "HM", "PT-1", "-", "-", "HM", "PT-1", "0", "2"]]
    cols = [100, 160, 230, 296, 318, 350, 380, 410, 470, 500, 530, 560, 602, 655]
    for i, r in enumerate(rows):
        for j, v in enumerate(r):
            if v:
                _text(sched, v, cols[j], 96 + i * 10)
    _text(sched, "A601", 1100, 750, 18)
    spec = doc.new_page(width=612, height=792)
    for i, line in enumerate(["SECTION 08 71 00", "DOOR HARDWARE", "2.1 HARDWARE SETS",
                              "A. Set 1 (office, 101): 3 hinges, office lockset, wall stop.",
                              "B. Set 2 (storage, 102): 3 hinges, storeroom lockset, closer.", "2.2 PRODUCTS"]):
        _text(spec, line, 72, 72 + i * 14, 10)
    doc.save(path)
