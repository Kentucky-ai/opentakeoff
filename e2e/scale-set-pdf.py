"""A fictional six-sheet set that prints a different scale on every sheet, for e2e/scale-sheets.mjs:
A-101 1/8" = 1'-0", A-102 1/4" = 1'-0", C-101 1" = 20', A-103 1:100, A-104 "NOT TO SCALE", A-105 no scale note.
Each scaled sheet carries eight 40'-0" dimensions drawn to its own scale, so the Plan Indexer's dimension read can confirm it.

  python e2e/scale-set-pdf.py /tmp/scale-set.pdf"""
import sys
from pathlib import Path as _P

sys.path.insert(0, str(_P(__file__).resolve().parents[1] / "backend" / "tests"))
import pdf_fixtures as fitz  # noqa: E402


PAGES = [("A-101", "FIRST FLOOR PLAN", 'SCALE: 1/8" = 1\'-0"', 72 / 8), ("A-102", "SECOND FLOOR PLAN", 'SCALE: 1/4" = 1\'-0"', 72 / 4),
         ("C-101", "GRADING PLAN", "1\" = 20'-0\"", 72 / 20), ("A-103", "ROOF PLAN", "SCALE: 1:100", None),
         ("A-104", "FINISH PLAN", "NOT TO SCALE", None), ("A-105", "LIGHTING PLAN", None, None)]
doc = fitz.open()
for number, title, note, pt_per_ft in PAGES:
    p = doc.new_page(width=2592, height=1728)
    p.insert_text((200, 200), title, fontsize=36)
    if pt_per_ft:
        for k in range(8):
            y, x0, length = 500 + k * 90, 500, 40 * pt_per_ft
            p.draw_line((x0, y), (x0 + length, y), width=1.5)
            p.draw_line((x0, y - 12), (x0, y + 12))
            p.draw_line((x0 + length, y - 12), (x0 + length, y + 12))
            p.insert_text((x0 + length / 2 - 30, y - 8), "40'-0\"", fontsize=20)
    if note:
        p.insert_text((1900, 1500), note, fontsize=24)
    p.insert_text((2200, 1650), number, fontsize=48)
doc.save(sys.argv[1])
