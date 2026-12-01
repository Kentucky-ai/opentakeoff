"""Fictional site, landscape and paving sheets for the landscaping/paving lane (Pass 2). Nothing here is from a real plan.

  python e2e/landscape-plan.py OUT_DIR      writes OUT_DIR/site-set.pdf and OUT_DIR/expected.json

site-set.pdf is two 36 x 24 in sheets (2592 x 1728 pt), both printed 1" = 20' (3.6 pt per foot):

  C-101 SITE PLAN: an L-shaped paved lot, 200' x 100' less a 40' x 30' notch (18,800 SF), a 600 LF curb, 36 parking
        stalls (20 standard along the top, 14 standard + 2 accessible along the bottom, each marked by a wheel-stop
        symbol: a square with an X; the accessible ones by a diamond), 37 stall divider lines 18' long (684 LF) and a
        180 LF aisle centreline.
  L-101 LANDSCAPE PLAN: a 100' x 60' lawn (6,000 SF) holding two 30' x 20' mulch beds (1,200 SF), 24 + 18 + 9 plants
        of three species (square-X, diamond, triangle symbols), a 185 LF drip-line run and 12 spray heads, and a
        plant schedule (text) that states the same counts.

expected.json holds the figures worked out by hand from those dimensions (feet, SF, LF, EA), never from the app."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "tests"))
import pdf_fixtures as fx  # noqa: E402

FT = 3.6                       # points per foot at 1" = 20'
W, H = 2592, 1728


def pt(x_ft, y_ft, ox, oy):
    return (ox + x_ft * FT, oy + y_ft * FT)


def poly(page, pts, width=1.2, closed=True):
    seq = pts + ([pts[0]] if closed else [])
    for a, b in zip(seq, seq[1:]):
        page.draw_line(a, b, width=width)


def sq_x(page, c, s=14):
    x, y = c
    page.draw_rect(fx.Rect(x - s / 2, y - s / 2, x + s / 2, y + s / 2), width=0.8)
    page.draw_line((x - s / 2, y - s / 2), (x + s / 2, y + s / 2), width=0.8)
    page.draw_line((x + s / 2, y - s / 2), (x - s / 2, y + s / 2), width=0.8)


def diamond(page, c, s=9):
    x, y = c
    poly(page, [(x, y - s), (x + s, y), (x, y + s), (x - s, y)], width=0.9)


def triangle(page, c, s=9):
    x, y = c
    poly(page, [(x, y - s), (x + s, y + s * 0.8), (x - s, y + s * 0.8)], width=0.9)


def plus(page, c, s=5):
    x, y = c
    page.draw_line((x - s, y), (x + s, y), width=0.8)
    page.draw_line((x, y - s), (x, y + s), width=0.8)


def title_block(page, number, title):
    page.draw_rect(fx.Rect(2150, 1450, 2550, 1690), width=1.5)
    page.insert_text((2170, 1500), title, fontsize=22)
    page.insert_text((2170, 1550), number, fontsize=30)
    page.insert_text((2170, 1600), 'SCALE: 1" = 20\'', fontsize=18)
    page.draw_rect(fx.Rect(30, 30, 2562, 1698), width=2)


def site_sheet(doc):
    p = doc.new_page(width=W, height=H)
    title_block(p, "C-101", "SITE PLAN")
    ox, oy = 300, 400
    lot = [(0, 0), (200, 0), (200, 70), (160, 70), (160, 100), (0, 100)]
    poly(p, [pt(x, y, ox, oy) for x, y in lot], width=2.0)                      # paving edge / curb
    std = 0
    for i in range(20):                                                          # top row, 9' stalls, 18' deep
        sq_x(p, pt(5 + 9 * i + 4.5, 9, ox, oy)); std += 1
    for i in range(14):                                                          # bottom row standard
        sq_x(p, pt(5 + 9 * i + 4.5, 91, ox, oy)); std += 1
    diamond(p, pt(131 + 6.5, 91, ox, oy)); diamond(p, pt(144 + 6.5, 91, ox, oy))   # 2 accessible, 13' wide
    for i in range(21):                                                          # top divider lines
        x = 5 + 9 * i
        p.draw_line(pt(x, 0, ox, oy), pt(x, 18, ox, oy), width=0.8)
    for x in [5 + 9 * i for i in range(15)] + [144, 157]:                        # bottom divider lines
        p.draw_line(pt(x, 82, ox, oy), pt(x, 100, ox, oy), width=0.8)
    p.draw_line(pt(10, 50, ox, oy), pt(190, 50, ox, oy), width=1.0, dashes="[8 6] 0")   # aisle centreline 180'
    p.insert_text(pt(60, 56, ox, oy), "ASPHALT PAVING 3 IN ON 6 IN BASE", fontsize=14)
    p.insert_text((300, 900), "STANDARD STALL 9' X 18'   ACCESSIBLE STALL 13' X 18'", fontsize=14)
    return std


def landscape_sheet(doc):
    p = doc.new_page(width=W, height=H)
    title_block(p, "L-101", "LANDSCAPE PLAN")
    ox, oy = 300, 400
    poly(p, [pt(x, y, ox, oy) for x, y in [(0, 0), (100, 0), (100, 60), (0, 60)]], width=2.0)          # lawn 100 x 60
    for x0 in (10, 60):                                                                                  # two beds 30 x 20
        poly(p, [pt(x0 + dx, 20 + dy, ox, oy) for dx, dy in [(0, 0), (30, 0), (30, 20), (0, 20)]], width=1.4)
    plants = 0
    for i in range(24):                                                                                  # species A
        sq_x(p, pt(12 + (i % 12) * 2.4, 22 + (i // 12) * 8, ox, oy), s=10); plants += 1
    for i in range(18):                                                                                  # species B
        diamond(p, pt(62 + (i % 9) * 3, 22 + (i // 9) * 8, ox, oy), s=6)
    for i in range(9):                                                                                   # species C
        triangle(p, pt(62 + i * 3, 38, ox, oy), s=6)
    for i in range(12):                                                                                  # spray heads
        plus(p, pt(5 + i * 8, 52, ox, oy))
    drip = [(0, 70), (80, 70), (80, 115), (20, 115)]                                                     # 80 + 45 + 60 = 185 LF
    poly(p, [pt(x, y, ox, oy) for x, y in drip], width=1.0, closed=False)
    y = 1000
    p.insert_text((1500, y), "PLANT SCHEDULE", fontsize=22)
    rows = [("TAG", "BOTANICAL NAME", "SIZE", "QTY"), ("AR", "ACER RUBRUM", "3 GAL", "24"),
            ("CS", "CORNUS SERICEA", "5 GAL", "18"), ("JH", "JUNIPERUS HORIZONTALIS", "1 GAL", "9")]
    for i, r in enumerate(rows):
        for x, cell in zip((1500, 1620, 1950, 2100), r):
            p.insert_text((x, y + 40 + i * 28), cell, fontsize=15)
    p.insert_text((1500, y + 190), "MULCH: 3 IN SHREDDED HARDWOOD IN BEDS", fontsize=14)
    p.insert_text((1500, y + 215), "SOD: TURF-TYPE TALL FESCUE", fontsize=14)
    return plants


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    doc = fx.open()
    site_sheet(doc)
    landscape_sheet(doc)
    doc.save(out / "site-set.pdf")
    lot_sf = 200 * 100 - 40 * 30
    expected = {
        "scale": "1\" = 20'", "pt_per_ft": FT,
        "paving_sf": lot_sf, "paving_sy": round(lot_sf / 9, 2), "paving_perimeter_lf": 600,
        "asphalt_tons_3in_at_110_lb_cf": round(lot_sf * 0.25 * 110 / 2000, 2),
        "stalls_standard": 34, "stalls_accessible": 2, "stalls_total": 36,
        "stall_divider_lf": 21 * 18 + 17 * 18, "aisle_stripe_lf": 180,
        "lawn_gross_sf": 6000, "mulch_sf": 1200, "sod_net_sf": 4800, "mulch_cy_3in": round(1200 * 0.25 / 27, 2),
        "plants": {"AR": 24, "CS": 18, "JH": 9}, "drip_lf": 185, "spray_heads": 12,
    }
    (out / "expected.json").write_text(json.dumps(expected, indent=2))
    print(json.dumps(expected))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: landscape-plan.py OUT_DIR")
    main(Path(sys.argv[1]))
