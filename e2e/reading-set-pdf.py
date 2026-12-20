"""A fictional 40-sheet set heavy enough that its read takes a while, for e2e/scale-while-reading.mjs. Sheet n is A-1nn,
titled FLOOR PLAN LEVEL n, and prints SCALE 1/8" = 1'-0", 1/4" = 1'-0" or 3/16" = 1'-0" in turn (n = 1, 2, 3, 4, ...);
each carries random linework and scattered room numbers, so the free reader spends seconds on every page.

  python e2e/reading-set-pdf.py /tmp/reading-set.pdf [pages=40] [lines=15000] [labels=12000]"""
import random
import sys
from pathlib import Path as _P

sys.path.insert(0, str(_P(__file__).resolve().parents[1] / "backend" / "tests"))
import pdf_fixtures as fitz  # noqa: E402

out = sys.argv[1]
pages, lines, labels = (int(sys.argv[i]) if len(sys.argv) > i else d for i, d in ((2, 40), (3, 15000), (4, 12000)))
SCALES = ['SCALE: 1/8" = 1\'-0"', 'SCALE: 1/4" = 1\'-0"', 'SCALE: 3/16" = 1\'-0"']
rnd = random.Random(7)
doc = fitz.open()
for i in range(pages):
    p = doc.new_page(width=2592, height=1728)
    p.insert_text((200, 200), f"FLOOR PLAN LEVEL {i + 1}", fontsize=36)
    p.insert_text((1900, 1500), SCALES[i % 3], fontsize=24)
    p.insert_text((2200, 1650), f"A-{101 + i}", fontsize=48)
    for k in range(lines):
        x, y = rnd.uniform(100, 2400), rnd.uniform(250, 1400)
        p.draw_line((x, y), (x + rnd.uniform(5, 120), y) if k % 2 else (x, y + rnd.uniform(5, 120)), width=0.5)
    for _ in range(labels):
        p.insert_text((rnd.uniform(100, 2400), rnd.uniform(250, 1400)), f"{rnd.randint(100, 999)}", fontsize=6)
doc.save(out)
print(out, pages, "pages")
