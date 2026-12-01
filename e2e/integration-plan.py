"""A fictional one-sheet floor plan for the integration journey (e2e/integration-journey.mjs).

  python e2e/integration-plan.py OUT.pdf

11 x 17 in landscape (1224 x 792 pt), drawn at 1/8" = 1'-0" (9 pt per foot): an 80' x 48' building split into four
rooms by double-line walls, room tags, a 40'-0" dimension string to calibrate against, door swings and the same
fixture symbol (a square with an X and a stem) stamped six times for Symbol Sweep, and a ruled room finish schedule
naming the library's conditions for each room (what the Plan Indexer reads in part B). Nothing here comes from a real plan.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "tests"))
import pdf_fixtures as fx  # noqa: E402

FT = 9.0                       # 1/8" = 1'-0": one foot is 9 points
X0, Y0 = 162.0, 144.0          # the building's top-left corner on the sheet
W_FT, H_FT, WALL = 80, 48, 0.5 # building size and wall thickness in feet


def p(x_ft, y_ft):
    return (X0 + x_ft * FT, Y0 + y_ft * FT)


def wall(page, a, b):
    """A double-line wall from a to b (feet), WALL thick."""
    (ax, ay), (bx, by) = a, b
    if ay == by:
        for d in (0, WALL):
            page.draw_line(p(ax, ay + d), p(bx, by + d), width=0.8)
    else:
        for d in (0, WALL):
            page.draw_line(p(ax + d, ay), p(bx + d, by), width=0.8)


def symbol(page, x_ft, y_ft):
    """The fixture symbol: a 2' square, its diagonals and a 1' stem under it."""
    x, y = p(x_ft, y_ft)
    s = 2 * FT
    page.draw_rect(fx.Rect(x, y, x + s, y + s), width=0.8)
    page.draw_line((x, y), (x + s, y + s), width=0.8)
    page.draw_line((x + s, y), (x, y + s), width=0.8)
    page.draw_line((x + s / 2, y + s), (x + s / 2, y + s + FT), width=0.8)


def main(out):
    doc = fx.open()
    page = doc.new_page(width=1224, height=792)
    # exterior walls
    wall(page, (0, 0), (W_FT, 0)); wall(page, (0, H_FT), (W_FT, H_FT))
    wall(page, (0, 0), (0, H_FT)); wall(page, (W_FT, 0), (W_FT, H_FT))
    # interior: a corridor wall at y=28 with a 4' opening, and rooms split at x=24 and x=56
    wall(page, (0, 28), (36, 28)); wall(page, (40, 28), (W_FT, 28))
    wall(page, (24, 0), (24, 28)); wall(page, (56, 0), (56, 28))
    # door swings into each room off the corridor opening
    for x in (10, 44, 66):
        hx, hy = p(x, 28)
        page.draw_line((hx, hy), (hx, hy - 3 * FT), width=0.6)
        page.draw_bezier((hx, hy - 3 * FT), (hx + 1.7 * FT, hy - 3 * FT), (hx + 3 * FT, hy - 1.7 * FT), (hx + 3 * FT, hy), width=0.4)
    # room tags
    for (x, y, name, num) in ((8, 13, "OFFICE", "101"), (36, 13, "CONFERENCE", "102"), (64, 13, "STORAGE", "103"),
                              (34, 38, "OPEN OFFICE", "104")):
        page.insert_text(p(x, y), name, fontsize=10)
        page.insert_text(p(x + 2, y + 2), num, fontsize=9)
    # the same fixture six times (Symbol Sweep finds the other five from one)
    for (x, y) in ((4, 4), (30, 4), (60, 4), (8, 34), (40, 34), (70, 34)):
        symbol(page, x, y)
    # a 40'-0" dimension string under the building
    a, b = p(0, H_FT + 4), p(40, H_FT + 4)
    page.draw_line(a, b, width=0.6)
    for x in (a[0], b[0]):
        page.draw_line((x, a[1] - 6), (x, a[1] + 6), width=0.6)
    page.insert_text(((a[0] + b[0]) / 2 - 16, a[1] - 4), "40'-0\"", fontsize=9)
    # a ruled room finish schedule, right of the building
    rows = [("ROOM", "NAME", "FLOOR", "BASE"), ("101", "OFFICE", "NG-CT-2424", "NG-RB-4"),
            ("102", "CONFERENCE", "NG-CT-1836", "NG-RB-4"), ("103", "STORAGE", "NG-VCT-12", "NG-RB-4"),
            ("104", "OPEN OFFICE", "NG-LVT-0748", "NG-RB-4")]
    cols = [930, 975, 1060, 1135, 1200]
    top, h = 170, 22
    page.insert_text((cols[0], top - 8), "ROOM FINISH SCHEDULE", fontsize=11)
    for r in range(len(rows) + 1):
        page.draw_line((cols[0], top + r * h), (cols[-1], top + r * h), width=0.8 if r in (0, 1, len(rows)) else 0.5)
    for x in cols:
        page.draw_line((x, top), (x, top + len(rows) * h), width=0.8)
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            page.insert_text((cols[c] + 4, top + r * h + 15), text, fontsize=8)
    # title block
    page.draw_rect(fx.Rect(930, 640, 1200, 770), width=1.0)
    page.insert_text((945, 670), "FICTIONAL TENANT FIT-OUT", fontsize=11)
    page.insert_text((945, 695), "A101  FLOOR PLAN", fontsize=14)
    page.insert_text((945, 720), "SCALE: 1/8\" = 1'-0\"", fontsize=10)
    page.insert_text((945, 745), "Synthetic drawing for automated tests", fontsize=8)
    doc.save(out)


if __name__ == "__main__":
    main(sys.argv[1])
