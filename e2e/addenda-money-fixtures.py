"""Fictional "Maple Street Clinic" sheets for e2e/addenda-money.mjs (the money path of an addendum). No real drawing,
name or data; drawn with backend/tests/pdf_fixtures.py (no PyMuPDF).

    python e2e/addenda-money-fixtures.py <outdir>

Sheets are 36 x 24 in (2592 x 1728 pt) at 1/8" = 1'-0" (9 pt per foot), with the sheet number in a title block at the
lower right (the free reader reads it). World frame in feet; on A2.1 page_pt = (700, 480) + 9 * (x - 60, y).

clinic_bid_set.pdf   3 sheets: A1.1 FLOOR PLAN, A2.1 ENLARGED PLAN - EXAM SUITE, A2.2 ENLARGED TOILET PLAN.
                     A2.1: rooms 104 EXAM 1 (60..80 x 0..16 ft = 320 SF) and 105 EXAM 2 (80..100 x 0..16 = 320 SF).
addendum_01.pdf      2 pages: a letter-size narrative ("ADDENDUM NO. 1"), then A2.1 with the 104/105 wall moved 6 ft east
                     (x 80 -> 86): 104 = 416 SF, 105 = 224 SF; a revision cloud and delta 1.
asi_01.pdf           2 pages: an ASI No. 001 form, then A2.1 with 105 split again (x 93): the same rooms, for a change after
                     award.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend" / "tests"))
import pdf_fixtures as fitz  # noqa: E402

W, H = 2592.0, 1728.0


def _title_block(pg, number, title, rev=None):
    x0 = W - 330
    pg.draw_rect((x0, 60, W - 30, H - 60), width=1.5)
    pg.insert_text((x0 + 16, 110), "EXAMPLE ARCHITECTS", fontsize=14)
    pg.insert_text((x0 + 16, 140), "MAPLE STREET CLINIC", fontsize=12)
    pg.insert_text((x0 + 16, 200), "REVISIONS", fontsize=9)
    pg.insert_text((x0 + 16, 220), "0  BID SET  2026-11-02", fontsize=8)
    if rev:
        pg.insert_text((x0 + 16, 236), rev, fontsize=8)
    pg.insert_text((x0 + 16, H - 300), "SHEET TITLE:", fontsize=8)
    pg.insert_text((x0 + 16, H - 270), title, fontsize=13)
    pg.insert_text((x0 + 16, H - 200), "SCALE: 1/8\" = 1'-0\"", fontsize=9)
    pg.insert_text((x0 + 16, H - 120), "SHEET NUMBER", fontsize=8)
    pg.insert_text((x0 + 60, H - 70), number, fontsize=44)


def _a21(pg, wall_x=80.0, split=None):
    p = lambda x, y: (700 + 9 * (x - 60), 480 + 9 * y)   # noqa: E731
    for (xa, ya, xb, yb) in ((60, 0, 100, 0), (60, 16, 100, 16), (60, 0, 60, 16), (100, 0, 100, 16)):
        pg.draw_line(p(xa, ya), p(xb, yb), width=4)
    pg.draw_line(p(wall_x, 0), p(wall_x, 16), width=2.5)
    if split:
        pg.draw_line(p(split, 0), p(split, 16), width=2.5)
    pg.insert_text(p(66, 8), "104 EXAM 1", fontsize=10)
    pg.insert_text(p(wall_x + 4, 8), "105 EXAM 2", fontsize=10)
    left, right = wall_x - 60, 100 - wall_x
    pg.insert_text(p(66, -2), f"{int(left)}'-0\"", fontsize=9)
    pg.insert_text(p(wall_x + 4, -2), f"{int(right)}'-0\"", fontsize=9)
    pg.insert_text(p(60, 22), "ENLARGED PLAN - EXAM SUITE   SCALE: 1/8\" = 1'-0\"", fontsize=11)


def _letter(doc, lines):
    pg = doc.new_page(width=612, height=792)
    y = 80
    for ln in lines:
        pg.insert_text((72, y), ln, fontsize=11)
        y += 20


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    bid = fitz.open()
    a11 = bid.new_page(width=W, height=H)
    a11.draw_rect((600, 520, 600 + 9 * 120, 520 + 9 * 40), width=4)
    a11.insert_text((600, 900), "FLOOR PLAN   SCALE: 1/8\" = 1'-0\"", fontsize=11)
    _title_block(a11, "A1.1", "FLOOR PLAN")
    a21 = bid.new_page(width=W, height=H)
    _a21(a21)
    _title_block(a21, "A2.1", "ENLARGED PLAN - EXAM SUITE")
    a22 = bid.new_page(width=W, height=H)
    a22.draw_rect((700, 480, 700 + 9 * 30, 480 + 9 * 20), width=4)
    a22.insert_text((700, 700), "ENLARGED TOILET PLAN   SCALE: 1/8\" = 1'-0\"", fontsize=11)
    _title_block(a22, "A2.2", "ENLARGED TOILET PLAN")
    bid.save(out / "clinic_bid_set.pdf")

    add = fitz.open()
    _letter(add, ["ADDENDUM NO. 1", "MAPLE STREET CLINIC (FICTIONAL)", "DATE: 2026-11-16", "",
                  "ITEM 1 - SHEET A2.1: the wall between 104 EXAM 1 and 105 EXAM 2 moves 6'-0\" east.",
                  "Dimensions 20'-0\" / 20'-0\" become 26'-0\" / 14'-0\"."])
    pg = add.new_page(width=W, height=H)
    _a21(pg, wall_x=86.0)
    pg.draw_bezier((1000, 440), (1040, 400), (1080, 400), (1120, 440), width=1.2)
    pg.insert_text((1130, 440), "1", fontsize=12)
    _title_block(pg, "A2.1", "ENLARGED PLAN - EXAM SUITE", rev="1  ADDENDUM NO. 1  2026-11-16")
    add.save(out / "addendum_01.pdf")

    asi = fitz.open()
    _letter(asi, ["ARCHITECT'S SUPPLEMENTAL INSTRUCTION", "ASI No. 001", "MAPLE STREET CLINIC (FICTIONAL)",
                  "DATE: 2026-12-02", "", "Sheet A2.1: 105 EXAM 2 is split at 93'-0\" (no change to the contract sum intended)."])
    pg = asi.new_page(width=W, height=H)
    _a21(pg, wall_x=86.0, split=93.0)
    _title_block(pg, "A2.1", "ENLARGED PLAN - EXAM SUITE", rev="2  ASI NO. 001  2026-12-02")
    asi.save(out / "asi_01.pdf")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/addenda-money-fx"))
