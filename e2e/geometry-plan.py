"""Fictional fixtures for the free geometry tools check (e2e/geometry-free-tools.mjs).

  python e2e/geometry-plan.py OUT_DIR      writes OUT_DIR/set3.pdf and OUT_DIR/rooms.pdf

set3.pdf is three 24 x 36 in sheets at 4.5 pt per foot (1/16" = 1'-0"). Sheet 1: 72 copies of one fixture symbol (a
square with an X and a stem) inside a wall box, 3 look-alike circles with an X, and a 100'-0" dimension string. Sheet 2:
28 copies. Sheet 3 is a SCAN (a picture, no vector lines) of a sheet with 15 copies.
rooms.pdf is one 11 x 17 in sheet at 9 pt per foot: a 20' x 15' room (300 SF), an L-shaped room (240 SF) and two
10' x 10' rooms (100 SF each; one has a 2' x 2' column). Nothing here is from a real plan."""
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "tests"))
import pdf_fixtures as fx  # noqa: E402
import pypdfium2 as pdfium  # noqa: E402
from pypdf import PdfReader, PdfWriter  # noqa: E402
from reportlab.lib.utils import ImageReader  # noqa: E402
from reportlab.pdfgen import canvas as rl  # noqa: E402


def symbol(page, x, y, s=14):
    page.draw_rect(fx.Rect(x, y, x + s, y + s), width=0.8)
    page.draw_line((x, y), (x + s, y + s), width=0.8)
    page.draw_line((x + s, y), (x, y + s), width=0.8)
    page.draw_line((x + s / 2, y + s), (x + s / 2, y + s + 7), width=0.8)


def walls(page, x0, y0, w, h):
    for d in (0, 3):
        page.draw_line((x0, y0 + d), (x0 + w, y0 + d), width=0.8)
        page.draw_line((x0, y0 + h + d), (x0 + w, y0 + h + d), width=0.8)
        page.draw_line((x0 + d, y0), (x0 + d, y0 + h + 3), width=0.8)
        page.draw_line((x0 + w + d, y0), (x0 + w + d, y0 + h + 3), width=0.8)


def make_legend(out: Path) -> None:
    """One example, four copies plus a broken copy, then three copies."""
    doc = fx.open()
    for n, count in enumerate((1, 4, 3)):
        page = doc.new_page(width=1728, height=2592)
        walls(page, 200, 300, 1000, 600)
        for j in range(count):
            symbol(page, 260 + j * 70, 360)
        if n == 1:
            # One of the two diagonals is missing.
            page.draw_rect(fx.Rect(540, 360, 554, 374), width=0.8)
            page.draw_line((540, 360), (554, 374), width=0.8)
            page.draw_line((547, 374), (547, 381), width=0.8)
    doc.save(out)


def make_set3(out: Path) -> None:
    doc = fx.open()
    p1 = doc.new_page(width=1728, height=2592)
    walls(p1, 200, 300, 1000, 600)
    for i in range(12):
        for j in range(6):
            symbol(p1, 260 + i * 70, 360 + j * 70)            # 72
    p1.draw_line((200, 1000), (650, 1000), width=0.6)          # 100'-0" = 450 pt
    for x in (200, 650):
        p1.draw_line((x, 994), (x, 1006), width=0.6)
    p1.insert_text((380, 996), "100'-0\"", fontsize=12)
    for x, y in ((300, 1200), (400, 1200), (500, 1200)):       # look-alikes: a circle with an X
        p1.draw_circle((x + 7, y + 7), 7, width=0.8)
        p1.draw_line((x, y), (x + 14, y + 14), width=0.8)
        p1.draw_line((x + 14, y), (x, y + 14), width=0.8)
    p2 = doc.new_page(width=1728, height=2592)
    walls(p2, 300, 400, 600, 400)
    for i in range(7):
        for j in range(4):
            symbol(p2, 340 + i * 80, 440 + j * 80)            # 28
    vec = out.with_suffix(".vec.pdf")
    doc.save(vec)
    d3 = fx.open()
    p3 = d3.new_page(width=1728, height=2592)
    walls(p3, 300, 400, 600, 400)
    for i in range(5):
        for j in range(3):
            symbol(p3, 340 + i * 80, 440 + j * 80)            # 15
    src = out.with_suffix(".s3.pdf")
    d3.save(src)
    img = pdfium.PdfDocument(str(src))[0].render(scale=1.5).to_pil().convert("L")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    scan = out.with_suffix(".scan.pdf")
    c = rl.Canvas(str(scan), pagesize=(1728, 2592))
    c.drawImage(ImageReader(io.BytesIO(buf.getvalue())), 0, 0, 1728, 2592)
    c.save()
    w = PdfWriter()
    for f in (vec, scan):
        for pg in PdfReader(str(f)).pages:
            w.add_page(pg)
    w.write(str(out))
    for f in (vec, src, scan):
        f.unlink()


def make_rooms(out: Path) -> None:
    FT, T = 9.0, 4.5
    doc = fx.open()
    pg = doc.new_page(width=1224, height=792)

    def ring(pts):
        for i, a in enumerate(pts):
            pg.draw_line(a, pts[(i + 1) % len(pts)], width=0.8)

    def room(x, y, w, h):
        W, H = w * FT, h * FT
        ring([(x, y), (x + W, y), (x + W, y + H), (x, y + H)])
        ring([(x - T, y - T), (x + W + T, y - T), (x + W + T, y + H + T), (x - T, y + H + T)])

    room(100, 100, 20, 15)                                       # 300 SF
    ring([(400, 100), (400 + 12 * FT, 100), (400 + 12 * FT, 100 + 10 * FT), (400 + 20 * FT, 100 + 10 * FT),
          (400 + 20 * FT, 100 + 16 * FT), (400, 100 + 16 * FT)])  # L, 240 SF
    ring([(400 - T, 100 - T), (400 + 12 * FT + T, 100 - T), (400 + 12 * FT + T, 100 + 10 * FT - T),
          (400 + 20 * FT + T, 100 + 10 * FT - T), (400 + 20 * FT + T, 100 + 16 * FT + T), (400 - T, 100 + 16 * FT + T)])
    room(100, 400, 10, 10)                                       # 100 SF with a column
    pg.draw_rect(fx.Rect(100 + 4 * FT, 400 + 4 * FT, 100 + 6 * FT, 400 + 6 * FT), width=0.8)
    room(500, 400, 10, 10)                                       # 100 SF
    doc.save(out)


if __name__ == "__main__":
    d = Path(sys.argv[1])
    d.mkdir(parents=True, exist_ok=True)
    make_set3(d / "set3.pdf")
    make_rooms(d / "rooms.pdf")
    make_legend(d / "legend.pdf")
    print(d / "set3.pdf", d / "rooms.pdf")
