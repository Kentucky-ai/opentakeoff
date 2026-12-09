"""Write a small fictional plan set with the sheet numbers and titles you choose, for evidence that depends on them
(discipline grouping, sheet order, renames, title rules). Arch D sheets, a title block on the right with SHEET TITLE
and SHEET NUMBER labels the free reader finds, simple room linework and a printed scale.

    backend/.venv/bin/python make_sheet_set.py out.pdf "M-101:MECHANICAL FIRST FLOOR PLAN" "A-101:FIRST FLOOR PLAN" ...
    backend/.venv/bin/python make_sheet_set.py out.pdf --no-titles M-101 M-102     # numbers only

Use it when no shared plan has the shape the change needs. For a visible change, show a real public plan as well when
one fits: a generated set backs a number, it does not stand in for real drawings.
"""
import sys

from reportlab.lib.units import inch
from reportlab.pdfgen import canvas


def main(argv):
    if len(argv) < 3:
        sys.exit(__doc__)
    out, rest = argv[1], argv[2:]
    titles = "--no-titles" not in rest
    sheets = [s.split(":", 1) if ":" in s else (s, "") for s in rest if s != "--no-titles"]
    w, h = 36 * inch, 24 * inch
    c = canvas.Canvas(out, pagesize=(w, h))
    for number, title in sheets:
        c.setLineWidth(2)
        c.rect(0.5 * inch, 0.5 * inch, w - inch, h - inch)
        c.setLineWidth(1)
        for i in range(6):
            c.rect((2 + i * 4.5) * inch, 6 * inch, 4.5 * inch, 10 * inch)
        tb = w - 4.5 * inch
        c.line(tb, 0.5 * inch, tb, h - 0.5 * inch)
        c.setFont("Helvetica", 10)
        c.drawString(tb + 0.2 * inch, 4.2 * inch, "FICTIONAL PROJECT - EVIDENCE SET")
        if titles and title:
            c.drawString(tb + 0.2 * inch, 3.0 * inch, "SHEET TITLE")
            c.setFont("Helvetica-Bold", 14)
            c.drawString(tb + 0.2 * inch, 2.6 * inch, title)
        c.setFont("Helvetica", 10)
        c.drawString(tb + 0.2 * inch, 1.8 * inch, "SHEET NUMBER")
        c.setFont("Helvetica-Bold", 36)
        c.drawString(tb + 0.2 * inch, 1.0 * inch, number)
        c.setFont("Helvetica", 12)
        c.drawString(2 * inch, 4.5 * inch, f"{title or number}  SCALE: 1/4\" = 1'-0\"")
        c.showPage()
    c.save()
    print(f"{out}: {len(sheets)} sheets: {', '.join(n for n, _ in sheets)}")


if __name__ == "__main__":
    main(sys.argv)
