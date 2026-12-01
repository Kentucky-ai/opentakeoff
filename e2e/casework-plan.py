"""A fictional casework plan for the millwork journey (e2e/casework-bid.mjs).

  python e2e/casework-plan.py OUT.pdf EXPECTED.json

11 x 17 in landscape (1224 x 792 pt), 1/4" = 1'-0" (18 pt per foot). Two rooms drawn with double-line walls: a
WORKROOM (34' x 22') with an L of base cabinets (16'-0" north wall, 8'-0" west wall, 24" deep), upper cabinets over the
north run (11'-0", 12" deep, crown trim returned at both ends), a plastic-laminate countertop over the base cabinets
(25-1/2" deep), a sink cutout, three open shelves of 6'-0" on the east wall and twelve cabinet pulls; and a BREAK ROOM
(24' x 22') with one 10'-0" solid-surface counter run, its own sink cutout and a 4" solid-surface backsplash along
every counter run. A 20'-0" dimension string is there to calibrate against. Nothing here comes from a real plan.
EXPECTED.json is the hand check: every quantity worked out from the same dimensions the drawing uses.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "tests"))
import pdf_fixtures as fx  # noqa: E402

FT = 18.0                      # 1/4" = 1'-0": one foot is 18 points
X0, Y0 = 60.0, 120.0           # the workroom's top-left corner on the sheet
WALL = 0.5
DEPTH_BASE, DEPTH_UP, DEPTH_TOP = 2.0, 1.0, 25.5 / 12
BREAK_X = 38.0                 # the break room's left wall, in feet from the workroom corner


def p(x, y):
    return (X0 + x * FT, Y0 + y * FT)


def rect(page, x0, y0, x1, y1, width=0.8, dashes=None):
    a, b = p(x0, y0), p(x1, y1)
    page.draw_rect(fx.Rect(a[0], a[1], b[0], b[1]), width=width, dashes=dashes)


def wall(page, a, b):
    (ax, ay), (bx, by) = a, b
    for d in (0, WALL):
        if ay == by:
            page.draw_line(p(ax, ay + d), p(bx, by + d), width=0.8)
        else:
            page.draw_line(p(ax + d, ay), p(bx + d, by), width=0.8)


def room(page, x, w, h, name, num):
    wall(page, (x, 0), (x + w, 0)); wall(page, (x, h), (x + w, h))
    wall(page, (x, 0), (x, h)); wall(page, (x + w, 0), (x + w, h))
    page.insert_text(p(x + w / 2 - 4, h / 2 + 3), name, fontsize=11)
    page.insert_text(p(x + w / 2 - 1, h / 2 + 5.5), num, fontsize=9)


def main(out, expected_out):
    doc = fx.open()
    page = doc.new_page(width=1224, height=792)
    room(page, 0, 34, 22, "WORKROOM", "101")
    room(page, BREAK_X, 24, 22, "BREAK ROOM", "102")
    # workroom casework: the L of base cabinets (faces at y=2.5 and x=2.5), uppers dashed, countertop outlined
    rect(page, 1, 0.5, 17, 0.5 + DEPTH_BASE)                 # BC-A, 16'-0" along the north wall
    rect(page, 0.5, 0.5 + DEPTH_BASE, 0.5 + DEPTH_BASE, 10.5)  # BC-B, 8'-0" down the west wall (y 2.5..10.5)
    rect(page, 3, 0.5, 14, 0.5 + DEPTH_UP, dashes="[3 2] 0")  # UC, 11'-0" of uppers
    rect(page, 1, 0.5, 17, 0.5 + DEPTH_TOP, width=0.5)       # countertop over BC-A
    rect(page, 0.5, 0.5 + DEPTH_TOP, 0.5 + DEPTH_TOP, 10.5, width=0.5)  # and over BC-B
    rect(page, 8, 0.75, 10.75, 0.75 + 22 / 12, width=0.5)      # sink cutout 33" x 22"
    for i in range(12):                                      # twelve pulls along the fronts
        x, y = (2 + i * 1.3, 2.9) if i < 8 else (1.5, 4 + (i - 8) * 1.8)
        a = p(x, y)
        page.draw_circle(a, 1.6, width=0.6)
        page.draw_circle(a, 0.5, width=0.6)
    for k in range(3):                                       # three 6'-0" open shelves, east wall
        a, b = p(27, 4 + k * 5), p(33, 4 + k * 5)
        page.draw_line(a, b, width=2.2)
    # break room: one solid-surface counter run along its north wall, 10'-0" x 25-1/2", a sink cut
    bx = BREAK_X + 1
    rect(page, bx, 0.5, bx + 10, 0.5 + DEPTH_TOP, width=0.5)
    rect(page, bx + 3.5, 0.75, bx + 6.25, 0.75 + 22 / 12, width=0.5)
    # 20'-0" dimension string below the rooms
    a, b = p(0, 25), p(20, 25)
    page.draw_line(a, b, width=0.6)
    for x in (a[0], b[0]):
        page.draw_line((x, a[1] - 6), (x, a[1] + 6), width=0.6)
    page.insert_text(((a[0] + b[0]) / 2 - 16, a[1] - 4), "20'-0\"", fontsize=9)
    # casework notes (what the Plan Indexer would read; here only for the human)
    notes = ["CW-1  BASE CABINET, PLASTIC LAMINATE, 24\" DEEP", "CW-2  UPPER CABINET, 12\" DEEP, 30\" HIGH",
             "CT-1  PLASTIC LAMINATE COUNTERTOP, 25-1/2\" DEEP", "CT-2  SOLID SURFACE COUNTERTOP, 25-1/2\" DEEP",
             "BS-1  4\" SOLID SURFACE BACKSPLASH AT ALL COUNTERTOPS", "SH-1  OPEN SHELF, 12\" DEEP, 6'-0\" LONG",
             "TR-1  CROWN TRIM AT UPPER CABINETS, RETURNED", "HW-1  4\" PULL, BRUSHED NICKEL"]
    for i, t in enumerate(notes):
        page.insert_text((60, 625 + i * 13), t, fontsize=9)
    page.draw_rect(fx.Rect(930, 640, 1200, 770), width=1.0)
    page.insert_text((945, 670), "FICTIONAL CASEWORK FIT-OUT", fontsize=11)
    page.insert_text((945, 695), "A301  CASEWORK PLAN", fontsize=14)
    page.insert_text((945, 720), "SCALE: 1/4\" = 1'-0\"", fontsize=10)
    page.insert_text((945, 745), "Synthetic drawing for automated tests", fontsize=8)
    doc.save(out)
    cut_sf = 2.75 * (22 / 12)
    ct_a = 16 * DEPTH_TOP                                   # 1' to 17' along the north wall
    ct_b = DEPTH_TOP * (10.5 - (0.5 + DEPTH_TOP))           # the west run below it
    ct2 = 10 * DEPTH_TOP
    splash_lf = 16 + (10.5 - (0.5 + DEPTH_TOP)) + 10
    exp = {
        "scale_ft_per_pt": 1 / FT, "ft_origin_pt": [X0, Y0], "pt_per_ft": FT, "depth_top_ft": DEPTH_TOP, "break_x_ft": BREAK_X,
        "base_lf": {"A": 16, "B": 8, "total": 24},
        "upper_lf": 11,
        "countertop_sf": {"CT-1_A": ct_a, "CT-1_B": round(ct_b, 6), "CT-1_gross": round(ct_a + ct_b, 6), "cut": round(cut_sf, 6),
                          "CT-1_net": round(ct_a + ct_b - cut_sf, 6), "CT-2_gross": ct2, "CT-2_net": round(ct2 - cut_sf, 6)},
        "backsplash_lf": round(splash_lf, 6), "backsplash_height_ft": 4 / 12, "backsplash_sf": round(splash_lf * 4 / 12, 6),
        "shelving_lf": 18, "trim_lf": 13, "toe_kick_lf": 24, "pulls": 12, "sink_cutouts": 2,
    }
    Path(expected_out).write_text(json.dumps(exp, indent=2))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
