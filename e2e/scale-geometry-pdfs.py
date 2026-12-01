"""Fictional plans for e2e/scale-geometry.mjs: one 40 ft run (and a 20 ft run) drawn at 1/4" = 1'-0", on pages that are
plain, turned (/Rotate 90, 270), UserUnit 2, mediabox-offset, cropped, and cropped + offset + turned; plus an A1 metric
sheet at 1:100 (a 20 m run). Writes the PDFs and expect.json (each run's end points in the page as shown, 0..1).

  python e2e/scale-geometry-pdfs.py /tmp/scale-geometry"""
import json
import math
import sys
from pathlib import Path as _P

sys.path.insert(0, str(_P(__file__).resolve().parents[1] / "backend" / "tests"))
import pdf_fixtures as fitz  # noqa: E402
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.generic import FloatObject, NameObject, NumberObject, RectangleObject

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)


def plain(path):
    d = fitz.open()
    p = d.new_page(width=2592, height=1728)
    x0, y, L = 500, 600, 40 * 0.25 * 72          # a 40 ft run at 1/4" = 1'-0" is 10 in = 720 pt
    p.draw_line((x0, y), (x0 + L, y), width=2)
    p.insert_text((x0 + L / 2 - 40, y - 10), "40'-0\"", fontsize=24)
    p.draw_line((x0 + 500, y + 100), (x0 + 500, y + 100 + 20 * 0.25 * 72), width=2)
    p.insert_text((1700, 1650), 'SCALE: 1/4" = 1\'-0"', fontsize=24)
    d.save(path)


def edit(src, dst, fn):
    w = PdfWriter()
    w.append(PdfReader(src))
    fn(w.pages[0])
    w.write(dst)


plain(out / "plain.pdf")
edit(out / "plain.pdf", out / "rot90.pdf", lambda p: p.__setitem__(NameObject("/Rotate"), NumberObject(90)))
edit(out / "plain.pdf", out / "rot270.pdf", lambda p: p.__setitem__(NameObject("/Rotate"), NumberObject(270)))
d = fitz.open()
p = d.new_page(width=1296, height=864)           # half the points, UserUnit 2: the same 36 x 24 in sheet
p.draw_line((400, 300), (400 + 360, 300), width=1)
p.insert_text((850, 820), 'SCALE: 1/4" = 1\'-0"', fontsize=12)
d.save(out / "uu2_src.pdf")
edit(out / "uu2_src.pdf", out / "uu2.pdf", lambda p: p.__setitem__(NameObject("/UserUnit"), FloatObject(2)))
(out / "uu2_src.pdf").unlink()


def offset(p):
    p.mediabox = RectangleObject([100, 100, 2692, 1828])
    p.cropbox = RectangleObject([100, 100, 2692, 1828])


def crop(p):
    p.cropbox = RectangleObject([100, 100, 2000, 1500])


def cropoff_rot(p):
    p.mediabox = RectangleObject([-50, -50, 2542, 1678])
    p.cropbox = RectangleObject([50, 50, 2000, 1500])
    p[NameObject("/Rotate")] = NumberObject(90)


edit(out / "plain.pdf", out / "offset.pdf", offset)
edit(out / "plain.pdf", out / "crop.pdf", crop)
edit(out / "plain.pdf", out / "cropoff_rot.pdf", cropoff_rot)
d = fitz.open()
p = d.new_page(width=2384, height=1684)         # A1 landscape
L = 20 / 100 * 1000 / 25.4 * 72                   # 20 m at 1:100 = 200 mm
p.draw_line((500, 600), (500 + L, 600), width=1.5)
p.insert_text((1700, 1600), "SCALE 1:100", fontsize=24)
d.save(out / "metric.pdf")

expect = {}
for path in sorted(out.glob("*.pdf")):
    page = fitz.open(path)[0]
    runs = []
    for dr in page.get_drawings():
        for it in dr["items"]:
            if it[0] == "l":
                runs.append((it[1], it[2]))
    runs.sort(key=lambda r: math.dist(*r), reverse=True)
    W, H = page.rect.width, page.rect.height

    def shown(pt):
        q = fitz.Point(pt) * page.rotation_matrix
        return [q.x / W, q.y / H]
    h = runs[0]
    v = [r for r in runs if abs(r[0].x - r[1].x) < 1e-3 and math.dist(*r) > 200]
    expect[path.stem] = {"hline": [shown(h[0]), shown(h[1])], "vline": [shown(v[0][0]), shown(v[0][1])] if v else None,
                         "hft": 20 / 0.3048 if path.stem == "metric" else 40, "vft": 20 if v else None}
(out / "expect.json").write_text(json.dumps(expect))
print(f"wrote {len(expect)} plans and expect.json in {out}")
