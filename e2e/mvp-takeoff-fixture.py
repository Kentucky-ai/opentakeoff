"""Build a fictional dash/solid comparison PDF in a disposable test directory."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend/tests'))
import pdf_fixtures as fixtures

root = Path(sys.argv[1])
pdf = fixtures.open()
page = pdf.new_page(width=600, height=400)
page.insert_text((40, 40), 'Fictional dash and solid comparison')
for start in [100, 130, 160, 190]:
    page.draw_line((start, 120), (start + 20, 120))
page.draw_line((100, 200), (210, 200))
pdf.save(root / 'dashed.pdf')
