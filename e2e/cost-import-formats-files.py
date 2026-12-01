"""Writes the input files of e2e/cost-import-formats.mjs (fictional data) into a folder:

    python e2e/cost-import-formats-files.py /tmp/ui-files

Needs Pillow; the .ods/.xls need LibreOffice (soffice) and are skipped without it."""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import openpyxl
from PIL import Image

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
fixtures = Path(__file__).resolve().parent.parent / "backend/tests/fixtures/cost_imports"

# a Windows "Save as CSV": Windows-1252, accents, fractions, a quoted thousands price
(out / "windows_export.csv").write_bytes(
    "Item,Description,Unit,Price\nA1,Café tile 12x12 ½ in,sf,\"$1,234.50\"\nA2,Señor base 4\" ±,lf,2.50\n".encode("cp1252"))
# the fixture quote photo held upside down and turned a quarter
photo = Image.open(fixtures / "tile_quote_photo.png").convert("RGB")
for degrees in (180, 270):
    photo.rotate(degrees, expand=True).save(out / f"quote_photo_rot{degrees}.png")
(out / "email_quote.txt").write_text(
    "Vendor quote Q-1042\nCarpet tile 24x24 loop - $21.40/sy\nAdhesive 4 gal pail  118.00 ea\n"
    "Rubber base 4\" cove  $1.62 / lf\nThanks, regards\nCall me. 555-0100\nSubtotal 389.02\n")
(out / "labor_journeyman.csv").write_text("Trade,Journeyman Rate,Burden %\nCarpenter,$38.50,32%\nLaborer,27.25,28%\n")

# a price workbook with a cover sheet, a merged title band and group header, a % column formatted past its last value,
# a subtotal, a duplicate code and a second clean sheet
wb = openpyxl.Workbook()
wb.active.title = "Cover"
wb.active["A1"] = "Fictional Supply price list"
ws = wb.create_sheet("Drywall & Framing")
ws.merge_cells("A1:E1"); ws["A1"] = "DRYWALL & FRAMING"
ws.merge_cells("A2:B2"); ws["A2"] = "Product"
ws.merge_cells("C2:E2"); ws["C2"] = "Pricing"
ws.append(["SKU", "Description", "UoM", "Price", "Disc %"])
ws.append(["SECTION: Studs"])
for row in [("ST-248", "2x4x8 stud", "ea", 4.25, 0.05), ("ST-2410", "2x4x10 stud", "ea", 5.4, 0.05),
            ("DW-12", "Drywall 1/2 in 4x8", "sht", 12.5, None), ("DW-58", "Drywall 5/8 in 4x8", "sht", 15.75, None),
            ("MD-5", "Joint compound 5 gal", "pail", 18.75, None)]:
    ws.append(list(row))
ws.append(["", "Subtotal", "", 37.2, None])
ws.append([])
ws.append(["ST-248", "2x4x8 stud (dup)", "ea", 4.5, None])
ws.append(["", "TOTAL", "", 41.7, None])
for r in range(5, 14):
    ws.cell(r, 5).number_format = "0%"
paint = wb.create_sheet("Paint")
paint.append(["Item", "Name", "Unit", "Cost"])
paint.append(["PT-1", "Eggshell paint", "gal", 32.1])
with tempfile.TemporaryDirectory() as tmp:
    source = Path(tmp) / "nasty_merged.xlsx"
    wb.save(source)
    soffice = shutil.which("soffice")
    for ext in ("ods", "xls"):
        if soffice:
            subprocess.run([soffice, "--headless", "--convert-to", ext, "--outdir", tmp, str(source)], check=True,
                           capture_output=True, timeout=120)
            shutil.copy(Path(tmp) / f"nasty_merged.{ext}", out / f"nasty_merged.{ext}")
        else:
            print(f"soffice not found: nasty_merged.{ext} skipped")
print("wrote", out)
