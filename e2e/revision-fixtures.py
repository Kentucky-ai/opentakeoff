"""Fictional revised sheets with KNOWN changes for e2e/revision-known-changes.mjs (no real drawing, name or data).

    python e2e/revision-fixtures.py <outdir>

Sheet A101, 36 x 24 in (2592 x 1728 pt) at 1/8" = 1'-0" (9 pt per foot). Rooms (pt): R1 (200,200)-(560,500),
R2 (560,200)-(920,500), R3 (200,500)-(560,800), R4 (560,500)-(920,800); each 360 x 300 pt = 40 ft x 33.333 ft.

clinic_bid.pdf          the bid issue
clinic_addendum1.pdf    the re-issue, plotted 6 pt right and 3 pt up, with every long wall split in two (a CAD
                        re-export), and exactly these changes:
                          C1  R2's east wall moves 920 -> 1010 pt (the top and bottom runs are extended)
                          C2  a door symbol is added in the R3/R4 partition at (560..596, 640..676)
                          C3  a revision delta triangle is added at (1030..1050, 312..330)
                          C4  a text-only change: the dimension under R3 reads 41'-0" (not linework)
clinic_replot_half.pdf  the re-issue plotted at half size (1296 x 864 pt), no shift, no split
clinic_bid_set.pdf      a two-sheet bid set: A101 (as clinic_bid.pdf) and A102, an enlarged detail
clinic_addendum_set.pdf its addendum: A101 re-issued (as clinic_addendum1.pdf) and A103, a NEW sheet; A102 is not re-issued
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend/tests"))
import pdf_fixtures as fitz   # the test suite's PDF writer (the app's only PyMuPDF import is behind it)

W, H = 2592, 1728
SHIFT = (6.0, -3.0)


def draw(page, bid, shift=(0, 0), split=False, scale=1.0, note=None):
    sx, sy = shift
    P = lambda p: fitz.Point(p[0] * scale + sx, p[1] * scale + sy)

    def line(a, b, w=1.0):
        if split and abs(a[0] - b[0]) + abs(a[1] - b[1]) > 100:
            m = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            page.draw_line(P(a), P(m), width=w)
            page.draw_line(P(m), P(b), width=w)
        else:
            page.draw_line(P(a), P(b), width=w)

    east = 920 if bid else 1010
    for a, b in (((200, 200), (560, 200)), ((560, 200), (east, 200)), ((200, 500), (east, 500)), ((200, 800), (920, 800)),
                 ((200, 200), (200, 800)), ((560, 200), (560, 800)), ((920, 500), (920, 800)), ((east, 200), (east, 500))):
        line(a, b, 2.0)
    page.draw_rect(fitz.Rect(30 * scale + sx, 30 * scale + sy, (W - 30) * scale + sx, (H - 30) * scale + sy), width=2)
    line((2262, 30), (2262, H - 30), 2)
    for x in (200, 560, 920):
        line((x, 120), (x, 140), 0.5)
    if not bid:
        for a, b, w in (((560, 640), (560, 676), 1), ((560, 640), (596, 640), 1), ((596, 640), (596, 676), .5), ((560, 676), (596, 676), .5),
                        ((1030, 330), (1050, 330), 1), ((1050, 330), (1040, 312), 1), ((1040, 312), (1030, 330), 1)):
            line(a, b, w)
    T = lambda x, y, t, fs=14: page.insert_text(fitz.Point(x * scale + sx, y * scale + sy), t, fontsize=fs * scale)
    for x, y, t in ((330, 360, "ROOM 1"), (700, 360, "ROOM 2"), (330, 660, "ROOM 3"), (700, 660, "ROOM 4")):
        T(x, y, t)
    T(330, 840, "40'-0\"" if bid else "41'-0\"")
    T(2300, 1600, "SHEET A101", 24)
    if note:
        T(2300, 1500, note, 12)


def detail(page, title):
    """A second, simple sheet: a frame, a stair-like set of runs and a title (no revision marks)."""
    page.draw_rect(fitz.Rect(30, 30, W - 30, H - 30), width=2)
    for i in range(8):
        page.draw_line(fitz.Point(300 + i * 90, 400 + i * 60), fitz.Point(300 + (i + 1) * 90, 400 + i * 60), width=1.5)
        page.draw_line(fitz.Point(300 + (i + 1) * 90, 400 + i * 60), fitz.Point(300 + (i + 1) * 90, 400 + (i + 1) * 60), width=1.5)
    page.insert_text(fitz.Point(2300, 1600), title, fontsize=24)


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name, kw, size in (("clinic_bid.pdf", dict(bid=True), (W, H)),
                           ("clinic_addendum1.pdf", dict(bid=False, shift=SHIFT, split=True, note="ADDENDUM 1"), (W, H)),
                           ("clinic_replot_half.pdf", dict(bid=False, scale=0.5), (W // 2, H // 2))):
        d = fitz.open()
        draw(d.new_page(width=size[0], height=size[1]), **kw)
        d.save(out / name)
    d = fitz.open()
    draw(d.new_page(width=W, height=H), bid=True)
    detail(d.new_page(width=W, height=H), "SHEET A102")
    d.save(out / "clinic_bid_set.pdf")
    d = fitz.open()
    draw(d.new_page(width=W, height=H), bid=False, shift=SHIFT, split=True, note="ADDENDUM 1")
    detail(d.new_page(width=W, height=H), "SHEET A103")
    d.save(out / "clinic_addendum_set.pdf")
    print("wrote", sorted(p.name for p in out.iterdir()))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
