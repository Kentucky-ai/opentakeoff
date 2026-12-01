"""A fictional renovation plan for existing-wall-card.mjs: a 40 x 30 ft building in thin double lines (1 pt = 0.1 ft) with
a partition across it and three "EXISTING WALL TO REMAIN" notes, so the framing tool cannot tell new walls from existing."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "tests"))
import pdf_fixtures as fitz  # noqa: E402

doc = fitz.open()
p = doc.new_page(width=1200, height=800)
for x0, y0, x1, y1 in ((100, 200, 500, 200), (100, 500, 500, 500), (100, 200, 100, 500), (500, 200, 500, 500), (300, 200, 300, 500)):
    nx, ny = (0, 2) if y0 == y1 else (2, 0)
    p.draw_line((x0 - nx, y0 - ny), (x1 - nx, y1 - ny), width=0.3)
    p.draw_line((x0 + nx, y0 + ny), (x1 + nx, y1 + ny), width=0.3)
for i in range(3):
    p.insert_text((120, 560 + 14 * i), "EXISTING WALL TO REMAIN", fontsize=7)
p.insert_text((100, 700), "FIRST FLOOR PLAN  SCALE: 1/8\" = 1'-0\"", fontsize=9)
doc.save(sys.argv[1])
